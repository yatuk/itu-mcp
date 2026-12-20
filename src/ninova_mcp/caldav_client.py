"""A small CalDAV (RFC 4791) client for writing itu-mcp's own events.

Only what syncing exams and deadlines into one calendar needs: find the
calendar collection (the configured URL may be the calendar itself, a
principal or a calendar home), list events in a time range, and create,
update and delete single event resources with ``If-None-Match`` /
``If-Match`` so a change made meanwhile on the phone is never overwritten
blindly.

Every request goes to an HTTPS URL on an allowlisted host
(``webmail.itu.edu.tr`` unless ``NINOVA_CALDAV_EXTRA_HOSTS`` adds one),
TLS is verified, redirects are checked hop by hop and nothing is retried.
XML answers are parsed with the standard library after refusing any
document type declaration, so entity tricks cannot reach the parser.
"""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET  # nosec B405 # DOCTYPE is refused before parsing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

import requests

from .http_security import UnsafeUrlError, request_with_safe_redirects, require_https_host
from .operator_settings import env_flag

URL_ENV = "NINOVA_CALDAV_URL"
USERNAME_ENV = "NINOVA_CALDAV_USERNAME"
PASSWORD_ENV = "NINOVA_CALDAV_PASSWORD"  # nosec B105 # the variable's name, not a value
EXTRA_HOSTS_ENV = "NINOVA_CALDAV_EXTRA_HOSTS"
WRITES_ENV = "NINOVA_CALDAV_WRITES"
DEFAULT_HOSTS = frozenset({"webmail.itu.edu.tr"})
KEYRING_PREFIX = "caldav:"
TIMEOUT_SECONDS = 30
MAX_RESPONSE_BYTES = 8 * 1024 * 1024

NS_DAV = "DAV:"
NS_CALDAV = "urn:ietf:params:xml:ns:caldav"
_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")
_DOCTYPE_RE = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)


class CalDavError(RuntimeError):
    """A CalDAV request failed or was refused before it was sent."""


class CalDavConflict(CalDavError):
    """The resource changed on the server since it was read (HTTP 412)."""


def _d(tag: str) -> str:
    return f"{{{NS_DAV}}}{tag}"


def _c(tag: str) -> str:
    return f"{{{NS_CALDAV}}}{tag}"


def allowed_hosts(env: Any = None) -> frozenset[str]:
    """``webmail.itu.edu.tr`` and the valid names in ``NINOVA_CALDAV_EXTRA_HOSTS``."""
    env = os.environ if env is None else env
    extra = {item.strip().lower() for item in str(env.get(EXTRA_HOSTS_ENV) or "").split(",")}
    return DEFAULT_HOSTS | {host for host in extra if host and _HOST_RE.fullmatch(host)}


def writes_enabled() -> bool:
    return env_flag(WRITES_ENV, default=True)


@dataclass(frozen=True)
class CalDavConfig:
    url: str
    username: str
    password: str = field(repr=False)
    hosts: frozenset[str] = DEFAULT_HOSTS
    password_source: str = "environment"

    def __repr__(self) -> str:  # never show the password, not even in a traceback
        return f"CalDavConfig(url={self.url!r}, username={self.username!r}, password=***)"


def _keychain_password(username: str) -> str | None:
    from .credentials import KeychainUnavailable, keychain_backend

    try:
        module, _name = keychain_backend()
    except KeychainUnavailable:
        return None
    try:
        return module.get_password("itu-mcp", KEYRING_PREFIX + username) or None
    except Exception:
        return None


def read_config(env: Any = None) -> tuple[CalDavConfig | None, list[str]]:
    """The configuration, or ``None`` and the names of the missing settings.

    The password may also live in the OS keychain under service ``itu-mcp``
    and key ``caldav:<username>``.
    """
    env = os.environ if env is None else env
    url = str(env.get(URL_ENV) or "").strip()
    username = str(env.get(USERNAME_ENV) or "").strip()
    password = str(env.get(PASSWORD_ENV) or "")
    source = "environment"
    if username and not password:
        password = _keychain_password(username) or ""
        source = "keychain"
    missing = [name for name, value in ((URL_ENV, url), (USERNAME_ENV, username), (PASSWORD_ENV, password))
               if not value]
    if missing:
        return None, missing
    return CalDavConfig(url, username, password, allowed_hosts(env), source), []


def check_url(url: str, hosts: frozenset[str]) -> str:
    """The prepared URL if it is HTTPS on an allowlisted host; ``CalDavError`` otherwise."""
    try:
        return require_https_host(url, hosts).url
    except UnsafeUrlError as exc:
        raise CalDavError(
            f"The CalDAV URL was refused: {exc} Allowed hosts: {', '.join(sorted(hosts))} "
            f"(add one with {EXTRA_HOSTS_ENV})."
        ) from exc


@dataclass(frozen=True)
class Calendar:
    url: str
    name: str | None
    components: tuple[str, ...]

    @property
    def supports_events(self) -> bool:
        # A calendar that does not list its components accepts every kind.
        return not self.components or "VEVENT" in self.components

    def public(self) -> dict[str, Any]:
        return {"url": self.url, "name": self.name, "components": list(self.components) or None}


@dataclass(frozen=True)
class Resource:
    url: str
    etag: str | None
    data: str


def _parse_xml(body: bytes) -> ET.Element:
    if _DOCTYPE_RE.search(body):
        raise CalDavError("The CalDAV server sent XML with a document type declaration; it was not read.")
    try:
        return ET.fromstring(body)  # nosec B314 # no DOCTYPE, so no entities
    except ET.ParseError as exc:
        raise CalDavError("The CalDAV server sent XML that could not be read.") from exc


def _href_text(element: ET.Element | None) -> str | None:
    if element is None:
        return None
    href = element.find(_d("href"))
    text = (href.text if href is not None else element.text) or ""
    return text.strip() or None


@dataclass
class _PropResponse:
    href: str
    props: dict[str, ET.Element]


def _multistatus(body: bytes) -> list[_PropResponse]:
    root = _parse_xml(body)
    responses = []
    for response in root.iter(_d("response")):
        href = _href_text(response)
        if not href:
            continue
        props: dict[str, ET.Element] = {}
        for propstat in response.findall(_d("propstat")):
            status = (propstat.findtext(_d("status")) or "").split()
            if len(status) >= 2 and status[1] != "200":
                continue
            prop = propstat.find(_d("prop"))
            for child in prop if prop is not None else ():
                props[child.tag] = child
        responses.append(_PropResponse(href, props))
    return responses


_PROPFIND_SELF = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop>'
    "<d:resourcetype/><d:displayname/><d:current-user-principal/>"
    "<c:calendar-home-set/><c:supported-calendar-component-set/>"
    "</d:prop></d:propfind>"
)
_PROPFIND_HOME = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop>'
    "<c:calendar-home-set/></d:prop></d:propfind>"
)
_PROPFIND_CALENDARS = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop>'
    "<d:resourcetype/><d:displayname/><c:supported-calendar-component-set/>"
    "</d:prop></d:propfind>"
)


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _calendar_query(start: datetime | None, end: datetime | None) -> str:
    time_range = ""
    if start is not None and end is not None:
        time_range = f'<c:time-range start="{_stamp(start)}" end="{_stamp(end)}"/>'
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
        "<d:prop><d:getetag/><c:calendar-data/></d:prop>"
        '<c:filter><c:comp-filter name="VCALENDAR"><c:comp-filter name="VEVENT">'
        f"{time_range}</c:comp-filter></c:comp-filter></c:filter></c:calendar-query>"
    )


def _is_calendar(props: dict[str, ET.Element]) -> bool:
    kind = props.get(_d("resourcetype"))
    return kind is not None and kind.find(_c("calendar")) is not None


def _components(props: dict[str, ET.Element]) -> tuple[str, ...]:
    supported = props.get(_c("supported-calendar-component-set"))
    if supported is None:
        return ()
    return tuple(str(comp.get("name") or "").upper() for comp in supported.findall(_c("comp")) if comp.get("name"))


def _name(props: dict[str, ET.Element]) -> str | None:
    element = props.get(_d("displayname"))
    if element is None:
        return None
    return (element.text or "").strip() or None


class CalDavClient:
    def __init__(self, config: CalDavConfig, session: requests.Session | None = None) -> None:
        self.config = config
        self.base_url = check_url(config.url, config.hosts)
        self.session = session or requests.Session()

    # ------------------------------------------------------------ transport

    def _validate(self, url: str) -> None:
        check_url(url, self.config.hosts)

    def request(
        self, method: str, url: str, *, body: str | None = None, headers: dict[str, str] | None = None,
    ) -> requests.Response:
        """One request, never retried. The password goes only to allowlisted HTTPS hosts."""
        target = urljoin(self.base_url, url)
        self._validate(target)
        try:
            response = request_with_safe_redirects(
                self.session, method, target, validate_url=self._validate,
                body_hosts=self.config.hosts, auth=(self.config.username, self.config.password),
                headers=headers or {}, data=body.encode("utf-8") if body is not None else None,
                timeout=TIMEOUT_SECONDS, verify=True,
            )
        except UnsafeUrlError as exc:
            raise CalDavError(f"A CalDAV address was refused: {exc}") from exc
        except requests.RequestException as exc:
            raise CalDavError(f"The CalDAV server could not be reached ({type(exc).__name__}).") from exc
        if response.status_code == 401:
            raise CalDavError(
                "The CalDAV server refused the username or password. Use the connection password set in "
                f"the webmail calendar's Sync calendar window ({PASSWORD_ENV})."
            )
        content = response.content or b""
        if len(content) > MAX_RESPONSE_BYTES:
            raise CalDavError("The CalDAV answer is too large and was not read.")
        return response

    def _xml(self, method: str, url: str, body: str, depth: str) -> list[_PropResponse]:
        response = self.request(method, url, body=body, headers={
            "Depth": depth, "Content-Type": "application/xml; charset=utf-8",
        })
        if response.status_code != 207:
            raise CalDavError(f"The CalDAV server answered {method} with HTTP {response.status_code}.")
        return _multistatus(response.content or b"")

    def absolute(self, href: str) -> str:
        return urljoin(self.base_url, href)

    # ------------------------------------------------------------ discovery

    def discover(self) -> list[Calendar]:
        """Calendars at the configured URL: the URL itself or the calendars of its home."""
        found = self._xml("PROPFIND", self.base_url, _PROPFIND_SELF, "0")
        props = found[0].props if found else {}
        if _is_calendar(props):
            return [Calendar(self.base_url, _name(props), _components(props))]
        home = _href_text(props.get(_c("calendar-home-set")))
        if home is None:
            principal = _href_text(props.get(_d("current-user-principal")))
            if principal is not None and self.absolute(principal) != self.base_url:
                answer = self._xml("PROPFIND", self.absolute(principal), _PROPFIND_HOME, "0")
                home = _href_text(answer[0].props.get(_c("calendar-home-set"))) if answer else None
        home_url = self.absolute(home) if home else self.base_url
        calendars = []
        for item in self._xml("PROPFIND", home_url, _PROPFIND_CALENDARS, "1"):
            if _is_calendar(item.props):
                calendars.append(Calendar(self.absolute(item.href), _name(item.props), _components(item.props)))
        return calendars

    # ------------------------------------------------------------ events

    def events(self, calendar_url: str, start: datetime | None = None, end: datetime | None = None) -> list[Resource]:
        """Event resources of the calendar, in ``[start, end)`` when both are given."""
        resources = []
        for item in self._xml("REPORT", calendar_url, _calendar_query(start, end), "1"):
            data_element = item.props.get(_c("calendar-data"))
            etag_element = item.props.get(_d("getetag"))
            if data_element is None or not (data_element.text or "").strip():
                continue
            etag = ((etag_element.text or "").strip() or None) if etag_element is not None else None
            resources.append(Resource(self.absolute(item.href), etag, data_element.text or ""))
        return resources

    def put(self, url: str, ics: str, *, etag: str | None = None) -> str | None:
        """Create (no ``etag``) or replace (``If-Match``) one event. Returns the new ETag if sent."""
        headers = {"Content-Type": "text/calendar; charset=utf-8"}
        if etag is None:
            headers["If-None-Match"] = "*"
        else:
            headers["If-Match"] = etag
        response = self.request("PUT", url, body=ics, headers=headers)
        if response.status_code == 412:
            raise CalDavConflict("The event changed on the server meanwhile; it was left as it is.")
        if response.status_code not in (200, 201, 204):
            raise CalDavError(f"The CalDAV server answered PUT with HTTP {response.status_code}.")
        return response.headers.get("ETag")

    def delete(self, url: str, *, etag: str | None) -> bool:
        """Delete one event. ``False`` when it was already gone."""
        headers = {"If-Match": etag} if etag else {}
        response = self.request("DELETE", url, headers=headers)
        if response.status_code == 412:
            raise CalDavConflict("The event changed on the server meanwhile; it was not deleted.")
        if response.status_code == 404:
            return False
        if response.status_code not in (200, 204):
            raise CalDavError(f"The CalDAV server answered DELETE with HTTP {response.status_code}.")
        return True


def same_collection(resource_url: str, calendar_url: str) -> bool:
    """Whether a resource URL lies directly inside the calendar collection."""
    resource, calendar = urlsplit(resource_url), urlsplit(calendar_url)
    if (resource.scheme, resource.netloc.lower()) != (calendar.scheme, calendar.netloc.lower()):
        return False
    parent = unquote(calendar.path).rstrip("/") + "/"
    path = unquote(resource.path)
    return path.startswith(parent) and "/" not in path[len(parent):]
