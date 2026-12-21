"""İTÜ Kovan client and tools, offline: fake PROPFIND XML and fake OCS JSON."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import patch

import requests

from ninova_mcp import kovan_write
from ninova_mcp.client import NinovaCredentials
from ninova_mcp.env import AUTO_ENV_RESTRICT_ONLY_KEYS, auto_env_allows
from ninova_mcp.kovan_client import KovanAuthError, KovanClient, KovanError, normalize_path, parse_multistatus
from ninova_mcp.tool_registry import (
    KOVAN_DESTRUCTIVE_TOOL_NAMES,
    KOVAN_READ_TOOL_NAMES,
    KOVAN_WRITE_TOOL_NAMES,
    REMOTE_TOOL_NAMES,
    STATEFUL_TOOL_NAMES,
    TOOLS,
)
from ninova_mcp.toolsets import TOOLSETS

USER_ID = "a1b2c3d4-0000-4000-8000-000000000001"
ROOT = f"/remote.php/dav/files/{USER_ID}"


def _entry(path: str, *, folder: bool, size: int = 10, status: str = "HTTP/1.1 200 OK") -> str:
    kind = "<d:resourcetype><d:collection/></d:resourcetype>" if folder else "<d:resourcetype/>"
    length = "" if folder else f"<d:getcontentlength>{size}</d:getcontentlength><d:getcontenttype>text/plain</d:getcontenttype>"
    return (
        f"<d:response><d:href>{ROOT}{path}</d:href><d:propstat><d:prop>"
        f"<d:getlastmodified>Mon, 14 Dec 2026 10:00:00 GMT</d:getlastmodified>"
        f'<d:getetag>"etag{size}"</d:getetag>{kind}{length}<oc:size>{size}</oc:size>'
        f"<oc:fileid>42</oc:fileid><oc:permissions>RDNVW</oc:permissions></d:prop>"
        f"<d:status>{status}</d:status></d:propstat>"
        "<d:propstat><d:prop><d:getcontentlength/></d:prop><d:status>HTTP/1.1 404 Not Found</d:status></d:propstat>"
        "</d:response>"
    )


def _multistatus(*entries: str) -> bytes:
    return (
        '<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" xmlns:s="http://sabredav.org/ns" '
        'xmlns:oc="http://owncloud.org/ns">' + "".join(entries) + "</d:multistatus>"
    ).encode("utf-8")


class FakeResponse:
    def __init__(self, status: int = 200, content: bytes = b"", headers: dict[str, str] | None = None,
                 url: str = "https://kovan.itu.edu.tr/") -> None:
        self.status_code = status
        self.content = content
        self.headers = headers or {}
        self.url = url
        self.closed = False

    def json(self) -> Any:
        return json.loads(self.content)

    def iter_content(self, chunk_size: int = 1) -> Any:
        for start in range(0, len(self.content), chunk_size):
            yield self.content[start:start + chunk_size]

    def close(self) -> None:
        self.closed = True


def _ocs(data: Any, status: int = 200) -> FakeResponse:
    return FakeResponse(status, json.dumps({"ocs": {"meta": {"status": "ok"}, "data": data}}).encode())


class FakeSession(requests.Session):
    """Answers by (method, path); records every request."""

    def __init__(self, tree: dict[str, list[str]] | None = None) -> None:
        super().__init__()
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.tree = tree or {}
        self.files: dict[str, bytes] = {}
        self.handlers: dict[str, Any] = {}

    def request(self, method: str, url: str, **kwargs: Any) -> Any:  # type: ignore[override]
        self.calls.append((method, url, kwargs))
        path = requests.utils.urlparse(url).path
        handler = self.handlers.get(method)
        if handler is not None:
            return handler(method, url, kwargs)
        if path == "/ocs/v2.php/cloud/user":
            return _ocs({"id": USER_ID, "display-name": "Öğrenci", "email": "x@itu.edu.tr", "language": "tr"})
        if path == "/ocs/v2.php/apps/files_sharing/api/v1/shares" and method == "GET":
            return _ocs([
                {"id": "7", "share_type": 3, "path": "/a.txt", "item_type": "file", "permissions": 1,
                 "stime": 1765700000, "expiration": "2026-12-27 00:00:00", "url": "https://kovan.itu.edu.tr/s/abc",
                 "share_with": "$2y$10$hashofthepassword"},
            ])
        if method == "PROPFIND":
            relative = requests.utils.unquote(path)[len(ROOT):] or "/"
            relative = relative.rstrip("/") or "/"
            if relative not in self.tree:
                return FakeResponse(404, b"")
            entries = self.tree[relative]
            if kwargs.get("headers", {}).get("Depth") == "0":
                entries = entries[:1]
            return FakeResponse(207, _multistatus(*entries), url=url)
        if method == "GET":
            relative = requests.utils.unquote(path)[len(ROOT):]
            if relative in self.files:
                return FakeResponse(200, self.files[relative], url=url)
            return FakeResponse(404)
        return FakeResponse(204 if method == "DELETE" else 201, url=url)


def _tree() -> dict[str, list[str]]:
    return {
        "/": [_entry("/", folder=True, size=300), _entry("/Belgeler/", folder=True, size=200),
              _entry("/notlar.txt", folder=False, size=5)],
        "/Belgeler": [_entry("/Belgeler/", folder=True, size=200), _entry("/Belgeler/Rapor.TXT", folder=False, size=11),
                      _entry("/Belgeler/Eski/", folder=True, size=0)],
        "/Belgeler/Eski": [_entry("/Belgeler/Eski/", folder=True, size=0)],
        "/notlar.txt": [_entry("/notlar.txt", folder=False, size=5)],
        "/Belgeler/Rapor.TXT": [_entry("/Belgeler/Rapor.TXT", folder=False, size=11)],
        "/Belgeler/Eski/x": [],
    }


def _client(session: FakeSession | None = None) -> KovanClient:
    return KovanClient(session=session or FakeSession(_tree()), credentials=NinovaCredentials("ogrenci@itu.edu.tr", "pw"))


class PathTests(unittest.TestCase):
    def test_normalizes_and_refuses_escapes(self) -> None:
        self.assertEqual(normalize_path(""), "/")
        self.assertEqual(normalize_path("Belgeler//a/"), "/Belgeler/a")
        for bad in ("../x", "/a/../../b", "a/./b", "a\\b", "https://evil/x", "//host/x", "a\x00b", "a\nb",
                    "a\u202eb", "x" * 2000):
            with self.subTest(bad=bad), self.assertRaises(KovanError):
                normalize_path(bad)

    def test_traversal_never_reaches_the_server(self) -> None:
        session = FakeSession(_tree())
        client = _client(session)
        with self.assertRaises(KovanError):
            client.list("/Belgeler/../../other-user")
        self.assertEqual(session.calls, [])


class ReadTests(unittest.TestCase):
    def test_id_not_username_is_used_in_dav_paths(self) -> None:
        session = FakeSession(_tree())
        client = _client(session)
        client.list("/")
        method, url, kwargs = session.calls[-1]
        self.assertEqual(method, "PROPFIND")
        self.assertIn(f"/remote.php/dav/files/{USER_ID}/", url)
        self.assertNotIn("ogrenci", url)
        self.assertEqual(kwargs["auth"], ("ogrenci", "pw"))
        self.assertTrue(kwargs["verify"])
        # The id is looked up once.
        client.list("/Belgeler")
        self.assertEqual(sum(1 for call in session.calls if "cloud/user" in call[1]), 1)

    def test_list_parses_entries(self) -> None:
        result = _client().list("/Belgeler")
        self.assertEqual(result["item"]["type"], "folder")
        self.assertEqual([e["name"] for e in result["entries"]], ["Eski", "Rapor.TXT"])
        report = result["entries"][1]
        self.assertEqual(report["path"], "/Belgeler/Rapor.TXT")
        self.assertEqual(report["size"], 11)
        self.assertEqual(report["etag"], "etag11")
        self.assertEqual(report["modified"], "2026-12-14T10:00:00Z")

    def test_entries_outside_the_user_root_are_dropped(self) -> None:
        xml = _multistatus(_entry("/a", folder=False)).replace(ROOT.encode(), b"/remote.php/dav/files/other")
        self.assertEqual(parse_multistatus(xml, ROOT), [])

    def test_entity_declarations_are_refused(self) -> None:
        with self.assertRaises(KovanError):
            parse_multistatus(b'<!DOCTYPE x [<!ENTITY a "b">]><x/>', ROOT)

    def test_search_walks_folders_case_insensitively(self) -> None:
        result = _client().search("rapor")
        self.assertEqual([r["path"] for r in result["results"]], ["/Belgeler/Rapor.TXT"])
        self.assertTrue(result["complete"])
        limited = _client().search("es", max_folders=1)
        self.assertFalse(limited["complete"])
        self.assertEqual(limited["stopped_by"], "folder_limit")

    def test_quota_negative_available_is_unknown(self) -> None:
        session = FakeSession()
        quota = (f"<d:response><d:href>{ROOT}/</d:href><d:propstat><d:prop><d:quota-used-bytes>100"
                 "</d:quota-used-bytes><d:quota-available-bytes>-3</d:quota-available-bytes></d:prop>"
                 "<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>")
        session.tree = {"/": [quota]}
        result = _client(session).quota()
        self.assertEqual(result["used_bytes"], 100)
        self.assertIsNone(result["available_bytes"])
        self.assertFalse(result["available_known"])

    def test_shares_hide_the_password_hash(self) -> None:
        shares = _client().list_shares()["shares"]
        self.assertEqual(shares[0]["share_type"], "public_link")
        self.assertTrue(shares[0]["has_password"])
        self.assertNotIn("hashofthepassword", json.dumps(shares))

    def test_401_is_an_auth_error(self) -> None:
        session = FakeSession(_tree())
        session.handlers["GET"] = lambda *a: FakeResponse(401)
        with self.assertRaises(KovanAuthError):
            _client(session).user_id()

    def test_only_the_kovan_host_is_allowed(self) -> None:
        session = FakeSession(_tree())
        with self.assertRaises(KovanError):
            _client(session).request("GET", "https://evil.example/x")
        with self.assertRaises(KovanError):
            _client(session).request("GET", "http://kovan.itu.edu.tr/x")
        self.assertEqual(session.calls, [])

    def test_reads_are_retried_and_writes_are_not(self) -> None:
        session = FakeSession(_tree())
        client = _client(session)
        client.user_id()
        attempts: list[str] = []

        def broken(method: str, url: str, kwargs: dict[str, Any]) -> Any:
            attempts.append(method)
            raise requests.ConnectionError("down")

        session.handlers["PROPFIND"] = broken
        session.handlers["DELETE"] = broken
        with patch("ninova_mcp.http_security._sleep"), self.assertRaises(KovanError):
            client.propfind("/")
        self.assertEqual(attempts.count("PROPFIND"), 3)
        with self.assertRaises(KovanError):
            client.delete("/notlar.txt")
        self.assertEqual(attempts.count("DELETE"), 1)


class AppReadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        from ninova_mcp.app import NinovaMcpApp

        with patch.dict(os.environ, {"NINOVA_STATE_DIR": self.tmp.name}):
            self.app = NinovaMcpApp()
        self.session = FakeSession(_tree())
        self.session.files["/Belgeler/Rapor.TXT"] = b"hello rapor"
        self.app._kovan = _client(self.session)

    def test_read_file_extracts_text(self) -> None:
        result = self.app.kovan_read_file("/Belgeler/Rapor.TXT")
        self.assertTrue(result["ok"])
        self.assertEqual(result["text"], "hello rapor")

    def test_read_refuses_folders(self) -> None:
        with self.assertRaisesRegex(KovanError, "folder"):
            self.app.kovan_read_file("/Belgeler")

    def test_download_stays_in_downloads(self) -> None:
        result = self.app.kovan_download("/Belgeler/Rapor.TXT")
        local = Path(result["local_path"])
        self.assertEqual(local.read_bytes(), b"hello rapor")
        self.assertEqual(local.parent.name, "kovan")
        self.assertEqual(local.parent.parent.name, "downloads")
        second = self.app.kovan_download("/Belgeler/Rapor.TXT")
        self.assertNotEqual(second["local_path"], result["local_path"])


class WriteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        from ninova_mcp.app import NinovaMcpApp

        self.state = Path(self.tmp.name) / "state"
        with patch.dict(os.environ, {"NINOVA_STATE_DIR": str(self.state)}):
            self.app = NinovaMcpApp()
        self.app.state_dir = self.state
        self.session = FakeSession(_tree())
        self.app._kovan = _client(self.session)
        self.downloads = self.state / "downloads"
        self.downloads.mkdir(parents=True, exist_ok=True)
        self.local = self.downloads / "odev.pdf"
        self.local.write_bytes(b"%PDF-1.4 test")

    def _writes(self) -> list[str]:
        return [method for method, _, _ in self.session.calls if method not in {"GET", "PROPFIND"}]

    def test_writes_are_on_by_default_and_switch_off(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NINOVA_KOVAN_WRITES", None)
            self.assertTrue(self.app.kovan_create_folder("/Yeni")["dry_run"])
        with patch.dict(os.environ, {"NINOVA_KOVAN_WRITES": "0"}):
            with self.assertRaisesRegex(KovanError, "NINOVA_KOVAN_WRITES=0"):
                self.app.kovan_delete("/notlar.txt", confirm=True, confirmation_code="x")
        self.assertEqual(self._writes(), [])

    def test_auto_env_may_only_switch_writes_off(self) -> None:
        self.assertIn("NINOVA_KOVAN_WRITES", AUTO_ENV_RESTRICT_ONLY_KEYS)
        self.assertTrue(auto_env_allows("NINOVA_KOVAN_WRITES", "0"))
        self.assertFalse(auto_env_allows("NINOVA_KOVAN_WRITES", "1"))

    def test_preview_then_confirm_with_code(self) -> None:
        preview = self.app.kovan_delete("/notlar.txt")
        self.assertTrue(preview["dry_run"])
        self.assertEqual(preview["goes_to"], "trash_bin")
        self.assertEqual(self._writes(), [])
        done = self.app.kovan_delete("/notlar.txt", confirm=True, confirmation_code=preview["confirmation_code"])
        self.assertTrue(done["done"])
        self.assertIn("trash", done["message"])
        self.assertEqual(self._writes(), ["DELETE"])

    def test_wrong_code_changes_nothing(self) -> None:
        result = self.app.kovan_delete("/notlar.txt", confirm=True, confirmation_code="000000000000")
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "confirmation_code_mismatch")
        other = self.app.kovan_delete("/Belgeler/Rapor.TXT")["confirmation_code"]
        result = self.app.kovan_delete("/notlar.txt", confirm=True, confirmation_code=other)
        self.assertEqual(result["status"], "confirmation_code_mismatch")
        self.assertEqual(self._writes(), [])

    def test_broken_write_is_uncertain_and_sent_once(self) -> None:
        code = self.app.kovan_delete("/notlar.txt")["confirmation_code"]
        sent: list[str] = []

        def broken(method: str, url: str, kwargs: dict[str, Any]) -> Any:
            sent.append(method)
            raise requests.ConnectionError("reset")

        self.session.handlers["DELETE"] = broken
        with patch("ninova_mcp.http_security._sleep") as sleep:
            result = self.app.kovan_delete("/notlar.txt", confirm=True, confirmation_code=code)
        self.assertEqual(result["status"], "uncertain")
        self.assertIsNone(result["done"])
        self.assertEqual(sent, ["DELETE"])
        sleep.assert_not_called()

    def test_upload_checks_local_file_and_existing_target(self) -> None:
        preview = self.app.kovan_upload(str(self.local), "/Belgeler/")
        self.assertEqual(preview["remote_path"], "/Belgeler/odev.pdf")
        self.assertFalse(preview["replaces_existing"])
        done = self.app.kovan_upload(str(self.local), "/Belgeler/", confirm=True,
                                     confirmation_code=preview["confirmation_code"])
        self.assertTrue(done["done"])
        put = [call for call in self.session.calls if call[0] == "PUT"]
        self.assertEqual(len(put), 1)
        self.assertEqual(put[0][2]["headers"]["If-None-Match"], "*")
        self.assertEqual(put[0][2]["data"], b"%PDF-1.4 test")
        with self.assertRaisesRegex(KovanError, "already exists"):
            self.app.kovan_upload(str(self.local), "/notlar.txt")
        self.assertTrue(self.app.kovan_upload(str(self.local), "/notlar.txt", overwrite=True)["replaces_existing"])

    def test_upload_code_changes_with_file_content(self) -> None:
        first = self.app.kovan_upload(str(self.local), "/Belgeler/")["confirmation_code"]
        self.local.write_bytes(b"%PDF-1.4 changed")
        result = self.app.kovan_upload(str(self.local), "/Belgeler/", confirm=True, confirmation_code=first)
        self.assertEqual(result["status"], "confirmation_code_mismatch")

    def test_upload_refuses_hidden_key_and_executable_files(self) -> None:
        for name in (".secret.pdf", "id.pem", "run.exe", "x.env"):
            with self.subTest(name=name):
                path = self.downloads / name
                path.write_bytes(b"x")
                with self.assertRaisesRegex(KovanError, "cannot be uploaded"):
                    self.app.kovan_upload(str(path), "/Belgeler/")
        self.state.mkdir(parents=True, exist_ok=True)
        cookie = self.state / "cookies.json"
        cookie.write_text("{}")
        with self.assertRaises(KovanError):
            self.app.kovan_upload(str(cookie), "/Belgeler/")
        self.assertEqual(self._writes(), [])

    def test_upload_takes_files_only_from_the_downloads_directory(self) -> None:
        outside = Path(self.tmp.name) / "belge.pdf"
        outside.write_bytes(b"%PDF-1.4 private")
        extra = {"NINOVA_EXTRA_READ_DIRS": self.tmp.name, "NINOVA_EXTRA_DOWNLOAD_DIRS": self.tmp.name}
        for raw in (str(outside), "../../belge.pdf", str(self.downloads / ".." / ".." / "belge.pdf")):
            with self.subTest(raw=raw), patch.dict(os.environ, extra):
                with self.assertRaisesRegex(KovanError, "downloads directory"):
                    self.app.kovan_upload(raw, "/Belgeler/")
        link = self.downloads / "link.pdf"
        try:
            link.symlink_to(outside)
        except OSError:
            pass  # Windows without the symlink privilege.
        else:
            with self.assertRaisesRegex(KovanError, "downloads directory"):
                self.app.kovan_upload(str(link), "/Belgeler/")
        self.assertEqual(self._writes(), [])
        self.assertEqual(self.app.kovan_upload("odev.pdf", "/Belgeler/")["remote_path"], "/Belgeler/odev.pdf")

    def test_move_never_replaces(self) -> None:
        with self.assertRaisesRegex(KovanError, "already exists"):
            self.app.kovan_move("/Belgeler/Rapor.TXT", "/notlar.txt")
        preview = self.app.kovan_move("/notlar.txt", "/Belgeler")
        self.assertEqual(preview["destination"], "/Belgeler/notlar.txt")
        self.app.kovan_move("/notlar.txt", "/Belgeler", confirm=True, confirmation_code=preview["confirmation_code"])
        move = [call for call in self.session.calls if call[0] == "MOVE"][0]
        self.assertEqual(move[2]["headers"]["Overwrite"], "F")
        self.assertTrue(move[2]["headers"]["Destination"].startswith(f"https://kovan.itu.edu.tr{ROOT}/Belgeler/"))
        with self.assertRaises(KovanError):
            self.app.kovan_move("/Belgeler", "/Belgeler/Eski")

    def test_share_link_warns_and_never_returns_the_password(self) -> None:
        self.session.handlers["POST"] = lambda m, u, k: _ocs(
            {"id": "9", "share_type": 3, "path": "/notlar.txt", "item_type": "file", "permissions": 1,
             "stime": 1765700000, "expiration": "2026-12-27 00:00:00", "url": "https://kovan.itu.edu.tr/s/xyz",
             "share_with": "$2y$hash"})
        plan = kovan_write.plan_share_link(self.app.kovan, "/notlar.txt", password="gizli-parola", today=date(2026, 12, 20))
        self.assertEqual(plan.preview["expire_date"], "2026-12-27")
        self.assertIn("Anyone who has the link", plan.preview["warning"])
        preview = self.app.kovan_create_share_link("/notlar.txt", password="gizli-parola")
        self.assertNotIn("gizli-parola", json.dumps(preview))
        other = self.app.kovan_create_share_link("/notlar.txt", password="baska-parola")
        self.assertNotEqual(preview["confirmation_code"], other["confirmation_code"])
        done = self.app.kovan_create_share_link("/notlar.txt", password="gizli-parola", confirm=True,
                                                confirmation_code=preview["confirmation_code"])
        self.assertEqual(done["url"], "https://kovan.itu.edu.tr/s/xyz")
        self.assertNotIn("gizli-parola", json.dumps(done))
        self.assertNotIn("$2y$hash", json.dumps(done))
        post = [call for call in self.session.calls if call[0] == "POST"]
        self.assertEqual(len(post), 1)
        self.assertEqual(post[0][2]["data"]["shareType"], "3")
        self.assertEqual(post[0][2]["data"]["permissions"], "1")

    def test_root_cannot_be_deleted_or_shared(self) -> None:
        for call in (lambda: self.app.kovan_delete("/"), lambda: self.app.kovan_create_share_link("/")):
            with self.assertRaises(KovanError):
                call()


class RegistrationTests(unittest.TestCase):
    def test_kovan_tools_are_grouped_local_only_and_annotated(self) -> None:
        names = {tool["name"] for tool in TOOLS if tool["name"].startswith("kovan_")}
        self.assertEqual(names, KOVAN_READ_TOOL_NAMES | KOVAN_WRITE_TOOL_NAMES)
        self.assertEqual(set(TOOLSETS["kovan"][1]), names)
        self.assertFalse(names & set(REMOTE_TOOL_NAMES))
        self.assertTrue(KOVAN_WRITE_TOOL_NAMES <= STATEFUL_TOOL_NAMES)
        self.assertEqual(KOVAN_DESTRUCTIVE_TOOL_NAMES, {"kovan_upload", "kovan_delete", "kovan_create_share_link"})

    def test_registered_annotations(self) -> None:
        from ninova_mcp.app import NinovaMcpApp
        from ninova_mcp.server_build import register_tools

        class FakeMcp:
            def __init__(self) -> None:
                self.registered: dict[str, Any] = {}

            def add_tool(self, fn: object, **kwargs: Any) -> None:
                self.registered[str(kwargs["name"])] = kwargs["annotations"]

        fake = FakeMcp()
        register_tools(fake, NinovaMcpApp(), sorted(KOVAN_READ_TOOL_NAMES | KOVAN_WRITE_TOOL_NAMES))
        self.assertTrue(fake.registered["kovan_browse"].readOnlyHint)
        self.assertTrue(fake.registered["kovan_delete"].destructiveHint)
        self.assertTrue(fake.registered["kovan_create_share_link"].destructiveHint)
        self.assertFalse(fake.registered["kovan_create_folder"].destructiveHint)
        self.assertFalse(fake.registered["kovan_create_folder"].readOnlyHint)

    def test_remote_build_refuses_kovan_writes(self) -> None:
        from ninova_mcp import remote

        with patch.object(remote, "_selected_remote_tool_names", return_value=["auth_status", "kovan_delete"]):
            with self.assertRaisesRegex(RuntimeError, "never be served remotely"):
                remote._build_fastmcp(object(), mount_path="/mcp")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
