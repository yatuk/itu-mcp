"""Client for İTÜ Kovan (kovan.itu.edu.tr), the university's file cloud.

Kovan is an old ownCloud/Nextcloud-style server (status.php reports 11.1.0).
It takes HTTP Basic authentication with the plain İTÜ username (the part
before ``@``) and the İTÜ password, so:

- the password is only ever sent to ``kovan.itu.edu.tr`` over verified TLS:
  every request and every redirect hop is checked against that one host,
- reads (GET, PROPFIND) are tried again after a network error or a gateway
  error; a write is sent exactly once,
- every remote path goes through ``normalize_path``, which refuses ``..``,
  ``.``, backslashes, URLs and control characters.

WebDAV paths use the account id that the OCS ``cloud/user`` endpoint returns,
which is not the username. It is looked up once per client.

The server answers WebDAV SEARCH with 501, so ``search`` walks the folders
with Depth 1 PROPFIND requests, within fixed limits.
"""

from __future__ import annotations

import threading
import time
import unicodedata
import xml.etree.ElementTree as ET  # nosec B405 # parsing answers of one allowlisted host
from datetime import timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import requests

from .client import DEFAULT_HEADERS, DEFAULT_TIMEOUT, NinovaAuthError, NinovaCredentials, NinovaError
from .http_security import request_with_safe_redirects, require_https_host, retry_transient_get

KOVAN_HOST = "kovan.itu.edu.tr"
KOVAN_BASE_URL = f"https://{KOVAN_HOST}"
DAV = "{DAV:}"
OC = "{http://owncloud.org/ns}"
MAX_PATH_CHARS = 1024
MAX_LIST_ENTRIES = 500
SEARCH_MAX_FOLDERS = 60
SEARCH_MAX_RESULTS = 50
SEARCH_MAX_DEPTH = 8
MAX_XML_BYTES = 8 * 1024 * 1024
READ_METHODS = frozenset({"GET", "PROPFIND", "HEAD"})
_OCS_HEADERS = {"OCS-APIRequest": "true", "Accept": "application/json"}
_PROPFIND_BODY = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns"><d:prop>'
    "<d:getlastmodified/><d:getetag/><d:getcontenttype/><d:resourcetype/>"
    "<d:getcontentlength/><oc:size/><oc:fileid/><oc:permissions/>"
    "</d:prop></d:propfind>"
)
_QUOTA_BODY = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<d:propfind xmlns:d="DAV:"><d:prop>'
    "<d:quota-used-bytes/><d:quota-available-bytes/>"
    "</d:prop></d:propfind>"
)
SHARE_TYPES = {0: "user", 1: "group", 3: "public_link", 6: "federated"}


class KovanError(NinovaError):
    """İTÜ Kovan request, path or answer error."""


class KovanAuthError(KovanError, NinovaAuthError):
    """Kovan rejected the İTÜ username or password."""


class KovanTransportError(KovanError):
    """The connection failed; for a write it is unknown whether it happened."""


def _validate_url(url: str) -> None:
    try:
        require_https_host(url, {KOVAN_HOST})
    except ValueError as exc:
        raise KovanError("Only https://kovan.itu.edu.tr URLs are allowed.") from exc


def kovan_username(raw: str) -> str:
    """Kovan signs in with the plain username, not the e-mail address."""
    return raw.split("@", 1)[0].strip()


def normalize_path(raw: Any, *, what: str = "path") -> str:
    """Return ``raw`` as ``/a/b`` inside the user's files, or raise.

    Paths are always relative to the user's Kovan root; a leading ``/`` is
    optional. ``.`` and ``..`` segments, backslashes, URLs, control and
    invisible format characters are refused rather than cleaned up.
    """
    text = "" if raw is None else str(raw)
    text = text.strip()
    if len(text) > MAX_PATH_CHARS:
        raise KovanError(f"{what} is longer than {MAX_PATH_CHARS} characters.")
    if any(unicodedata.category(char) in {"Cc", "Cf", "Cs", "Co"} for char in text):
        raise KovanError(f"{what} contains a control or invisible character.")
    if "\\" in text:
        raise KovanError(f"{what} must use '/' as the separator, not '\\'.")
    if "://" in text or text.startswith("//"):
        raise KovanError(f"{what} must be a path inside Kovan, not a URL.")
    parts = [part for part in text.split("/") if part]
    for part in parts:
        if part in {".", ".."}:
            raise KovanError(f"{what} must not contain '.' or '..' segments.")
        if part != part.strip():
            raise KovanError(f"{what} has a name that starts or ends with a space.")
    return "/" + "/".join(parts)


def _int(value: str | None) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _iso(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return parsedate_to_datetime(value).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (TypeError, ValueError):
        return None


def parse_multistatus(content: bytes, dav_root: str) -> list[dict[str, Any]]:
    """Entries of a PROPFIND answer, with paths relative to ``dav_root``.

    ``dav_root`` is the URL path of the user's files collection, for example
    ``/remote.php/dav/files/<id>``. A response outside it is skipped.
    """
    if len(content) > MAX_XML_BYTES:
        raise KovanError("Kovan answered with an unexpectedly large listing.")
    if b"<!DOCTYPE" in content or b"<!ENTITY" in content:
        raise KovanError("Kovan answered with XML this client does not accept.")
    try:
        root = ET.fromstring(content)  # nosec B314 # DTDs refused above
    except ET.ParseError as exc:
        raise KovanError("Kovan answered with XML that could not be read.") from exc
    root_path = unquote(dav_root).rstrip("/")
    entries: list[dict[str, Any]] = []
    for response in root.findall(f"{DAV}response"):
        href = unquote(urlsplit(response.findtext(f"{DAV}href") or "").path)
        if href.rstrip("/") != root_path and not href.startswith(root_path + "/"):
            continue
        props: dict[str, Any] = {}
        for propstat in response.findall(f"{DAV}propstat"):
            status = propstat.findtext(f"{DAV}status") or ""
            if " 200 " not in f"{status} ":
                continue
            prop = propstat.find(f"{DAV}prop")
            for child in list(prop) if prop is not None else []:
                props[child.tag] = child
        resourcetype = props.get(f"{DAV}resourcetype")
        is_folder = resourcetype is not None and resourcetype.find(f"{DAV}collection") is not None
        relative = href[len(root_path):].strip("/")
        path = "/" + relative

        def text(tag: str) -> str | None:
            node = props.get(tag)
            return node.text if node is not None else None

        size = _int(text(f"{OC}size"))
        if size is None:
            size = _int(text(f"{DAV}getcontentlength"))
        entry: dict[str, Any] = {
            "name": relative.rsplit("/", 1)[-1] if relative else "",
            "path": path,
            "type": "folder" if is_folder else "file",
            "size": size,
            "modified": _iso(text(f"{DAV}getlastmodified")),
            "etag": (text(f"{DAV}getetag") or "").strip('"') or None,
        }
        if not is_folder:
            entry["content_type"] = text(f"{DAV}getcontenttype")
        fileid = text(f"{OC}fileid")
        if fileid:
            entry["file_id"] = fileid
        permissions = text(f"{OC}permissions")
        if permissions is not None:
            entry["permissions"] = permissions
        used = _int(text(f"{DAV}quota-used-bytes"))
        if used is not None:
            entry["quota_used_bytes"] = used
        available = _int(text(f"{DAV}quota-available-bytes"))
        if available is not None:
            entry["quota_available_bytes"] = available
        entries.append(entry)
    return entries


class KovanClient:
    def __init__(
        self,
        *,
        session: requests.Session | None = None,
        credentials: NinovaCredentials | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self.base_url = KOVAN_BASE_URL
        self._credentials = credentials
        self.session = session or requests.Session()
        self.session.headers.update(DEFAULT_HEADERS)
        self.timeout = timeout
        self._user_id: str | None = None
        self._display_name: str | None = None
        self._lock = threading.RLock()

    # -- transport ---------------------------------------------------------

    @property
    def credentials(self) -> NinovaCredentials:
        if self._credentials is None:
            self._credentials = NinovaCredentials.from_env()
        return self._credentials

    def _auth(self) -> tuple[str, str]:
        creds = self.credentials
        return kovan_username(creds.username), creds.password

    def request(self, method: str, url: str, *, retry: bool | None = None, **kwargs: Any) -> requests.Response:
        """Send one request to Kovan. Reads are retried after a transient
        failure unless ``retry`` is false; a write is never retried."""
        method = method.upper()
        _validate_url(url)
        retry = method in READ_METHODS if retry is None else (retry and method in READ_METHODS)
        kwargs.setdefault("timeout", self.timeout)
        kwargs["auth"] = self._auth()
        kwargs["verify"] = True

        def send() -> requests.Response:
            return request_with_safe_redirects(
                self.session, method, url, validate_url=_validate_url, body_hosts={KOVAN_HOST}, **kwargs,
            )

        try:
            # retry_transient_get only repeats a "GET"; PROPFIND and HEAD are
            # reads too, so they are handed over under that name.
            response = retry_transient_get(send, "GET") if retry else send()
        except KovanError:
            raise
        except requests.RequestException as exc:
            raise KovanTransportError(f"Kovan request failed: {exc.__class__.__name__}") from exc
        if response.status_code == 401:
            response.close()
            raise KovanAuthError("Kovan rejected the İTÜ username or password.")
        return response

    def _ocs(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = {**_OCS_HEADERS, **kwargs.pop("headers", {})}
        response = self.request(method, f"{self.base_url}{path}", headers=headers, **kwargs)
        try:
            payload = response.json()
        except ValueError as exc:
            raise KovanError(f"Kovan OCS answered HTTP {response.status_code} without JSON.") from exc
        ocs = payload.get("ocs") if isinstance(payload, dict) else None
        meta = ocs.get("meta", {}) if isinstance(ocs, dict) else {}
        if not isinstance(ocs, dict) or response.status_code >= 400 or meta.get("status") == "failure":
            message = str(meta.get("message") or "").strip()[:200]
            raise KovanError(f"Kovan OCS error (HTTP {response.status_code}){': ' + message if message else ''}.")
        return ocs.get("data")

    # -- identity ----------------------------------------------------------

    def user_id(self) -> str:
        """The WebDAV account id, looked up once. It is not the username."""
        with self._lock:
            if self._user_id is None:
                data = self._ocs("GET", "/ocs/v2.php/cloud/user?format=json")
                user_id = str((data or {}).get("id") or "").strip() if isinstance(data, dict) else ""
                if not user_id or "/" in user_id or any(ord(ch) < 32 for ch in user_id):
                    raise KovanError("Kovan did not return a usable account id.")
                self._user_id = user_id
                self._display_name = str(data.get("display-name") or "") or None
            return self._user_id

    def dav_root(self) -> str:
        return f"/remote.php/dav/files/{quote(self.user_id(), safe='')}"

    def dav_url(self, path: str) -> str:
        normalized = normalize_path(path)
        return f"{self.base_url}{self.dav_root()}{quote(normalized, safe='/')}"

    # -- reads -------------------------------------------------------------

    def propfind(self, path: str, depth: int = 1, body: str = _PROPFIND_BODY) -> list[dict[str, Any]]:
        if depth not in (0, 1):
            raise KovanError("depth must be 0 or 1.")
        response = self.request(
            "PROPFIND", self.dav_url(path), data=body.encode("utf-8"),
            headers={"Depth": str(depth), "Content-Type": "application/xml; charset=utf-8"},
        )
        if response.status_code == 404:
            raise KovanError(f"Not found on Kovan: {normalize_path(path)}")
        if response.status_code != 207:
            raise KovanError(f"Kovan PROPFIND answered HTTP {response.status_code}.")
        return parse_multistatus(response.content, self.dav_root())

    def stat(self, path: str) -> dict[str, Any] | None:
        """The entry at ``path``, or None when nothing is there."""
        try:
            entries = self.propfind(path, depth=0)
        except KovanError as exc:
            if str(exc).startswith("Not found on Kovan"):
                return None
            raise
        return entries[0] if entries else None

    def list(self, path: str = "/", depth: int = 1) -> dict[str, Any]:
        normalized = normalize_path(path)
        entries = self.propfind(normalized, depth=depth)
        own = next((entry for entry in entries if entry["path"] == normalized), None)
        children = [entry for entry in entries if entry is not own]
        children.sort(key=lambda entry: (entry["type"] != "folder", entry["name"].casefold()))
        truncated = len(children) > MAX_LIST_ENTRIES
        return {
            "path": normalized,
            "item": own,
            "entries": children[:MAX_LIST_ENTRIES],
            "count": len(children),
            "truncated": truncated,
        }

    def search(
        self, query: str, path: str = "/", *, max_results: int = SEARCH_MAX_RESULTS,
        max_folders: int = SEARCH_MAX_FOLDERS, max_depth: int = SEARCH_MAX_DEPTH,
    ) -> dict[str, Any]:
        needle = " ".join(str(query or "").split()).casefold()
        if len(needle) < 2:
            raise KovanError("query needs at least 2 characters.")
        start = normalize_path(path)
        queue: list[tuple[str, int]] = [(start, 0)]
        results: list[dict[str, Any]] = []
        visited = 0
        stopped_by: str | None = None
        while queue:
            if visited >= max_folders:
                stopped_by = "folder_limit"
                break
            folder, level = queue.pop(0)
            visited += 1
            for entry in self.propfind(folder, depth=1):
                if entry["path"] == folder:
                    continue
                if needle in entry["name"].casefold():
                    results.append(entry)
                    if len(results) >= max_results:
                        stopped_by = "result_limit"
                        break
                if entry["type"] == "folder":
                    if level + 1 < max_depth:
                        queue.append((entry["path"], level + 1))
                    elif stopped_by is None:
                        stopped_by = "depth_limit"
            if stopped_by == "result_limit":
                break
        return {
            "query": query,
            "path": start,
            "method": "recursive_propfind",
            "results": results,
            "count": len(results),
            "folders_searched": visited,
            "complete": stopped_by is None and not queue,
            "stopped_by": stopped_by if (stopped_by or queue) else None,
        }

    def quota(self) -> dict[str, Any]:
        entries = self.propfind("/", depth=0, body=_QUOTA_BODY)
        root = entries[0] if entries else {}
        used = root.get("quota_used_bytes")
        available = root.get("quota_available_bytes")
        # A negative value means unknown, unlimited or not computed yet.
        known = available is not None and available >= 0
        result: dict[str, Any] = {
            "used_bytes": used,
            "available_bytes": available if known else None,
            "available_known": known,
        }
        if known and used is not None:
            total = used + available
            result["total_bytes"] = total
            result["used_percent"] = round(100 * used / total, 1) if total else None
        return result

    def open_file(self, path: str) -> requests.Response:
        response = self.request("GET", self.dav_url(path), stream=True)
        if response.status_code == 404:
            response.close()
            raise KovanError(f"Not found on Kovan: {normalize_path(path)}")
        if response.status_code != 200:
            response.close()
            raise KovanError(f"Kovan answered HTTP {response.status_code} for the file.")
        return response

    def read_bytes(self, path: str, max_bytes: int) -> bytes:
        response = self.open_file(path)
        chunks: list[bytes] = []
        total = 0
        try:
            for chunk in response.iter_content(chunk_size=64 * 1024):
                total += len(chunk)
                if total > max_bytes:
                    raise KovanError(f"The file is larger than {max_bytes // (1024 * 1024)} MiB.")
                chunks.append(chunk)
        finally:
            response.close()
        return b"".join(chunks)

    def list_shares(self) -> dict[str, Any]:
        data = self._ocs("GET", "/ocs/v2.php/apps/files_sharing/api/v1/shares?format=json")
        shares = [_share_view(item) for item in data or [] if isinstance(item, dict)]
        return {"shares": shares, "count": len(shares)}

    # -- writes (sent once, never retried) ----------------------------------

    def upload(self, path: str, data: bytes, *, overwrite: bool) -> requests.Response:
        headers = {"Content-Type": "application/octet-stream"}
        if not overwrite:
            headers["If-None-Match"] = "*"
        return self.request("PUT", self.dav_url(path), data=data, headers=headers, retry=False)

    def create_folder(self, path: str) -> requests.Response:
        return self.request("MKCOL", self.dav_url(path), retry=False)

    def move(self, source: str, destination: str) -> requests.Response:
        return self.request(
            "MOVE", self.dav_url(source), retry=False,
            headers={"Destination": self.dav_url(destination), "Overwrite": "F"},
        )

    def delete(self, path: str) -> requests.Response:
        return self.request("DELETE", self.dav_url(path), retry=False)

    def create_public_link(self, path: str, *, expire_date: str, password: str | None) -> dict[str, Any]:
        form = {"path": normalize_path(path), "shareType": "3", "permissions": "1", "expireDate": expire_date}
        if password:
            form["password"] = password
        data = self._ocs("POST", "/ocs/v2.php/apps/files_sharing/api/v1/shares?format=json", data=form, retry=False)
        if not isinstance(data, dict):
            raise KovanError("Kovan created no share or answered in an unexpected shape.")
        return _share_view(data)


def _share_view(item: dict[str, Any]) -> dict[str, Any]:
    """One share without secrets: for a link share ``share_with`` can hold
    the hashed password, so only whether there is one is kept."""
    share_type = _int(item.get("share_type"))
    view: dict[str, Any] = {
        "id": str(item.get("id") or ""),
        "share_type": SHARE_TYPES.get(share_type or -1, str(share_type)),
        "path": item.get("path"),
        "item_type": item.get("item_type"),
        "permissions": _int(item.get("permissions")),
        "created": (
            time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(item["stime"])))
            if _int(item.get("stime")) is not None else None
        ),
        "expiration": item.get("expiration") or None,
        "name": item.get("name") or None,
    }
    if share_type == 3:
        view["url"] = item.get("url") or None
        view["has_password"] = bool(item.get("share_with"))
    else:
        view["share_with"] = item.get("share_with_displayname") or item.get("share_with")
    return view
