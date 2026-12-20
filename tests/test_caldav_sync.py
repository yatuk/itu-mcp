"""CalDAV sync against an in-memory fake server. No network is used."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

from ninova_mcp import caldav_sync
from ninova_mcp.caldav_client import CalDavClient, CalDavConfig
from ninova_mcp.caldav_sync import TURKIYE, CalDavToolsMixin, desired_event, make_uid

HOST = "https://webmail.itu.edu.tr"
PRINCIPAL = "/dav/principals/ogrenci/"
HOME = "/dav/calendars/ogrenci/"
CALENDAR = "/dav/calendars/ogrenci/itu/"


class FakeResponse:
    def __init__(self, status: int, body: str = "", headers: dict[str, str] | None = None, url: str = "") -> None:
        self.status_code = status
        self.content = body.encode("utf-8")
        self.headers = headers or {}
        self.url = url
        self.history: list[Any] = []

    def close(self) -> None:
        pass


def _multistatus(responses: list[str]) -> str:
    return ('<?xml version="1.0"?><d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
            + "".join(responses) + "</d:multistatus>")


def _response(href: str, props: str) -> str:
    return (f"<d:response><d:href>{href}</d:href><d:propstat><d:prop>{props}</d:prop>"
            "<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>")


_CAL_PROPS = ('<d:resourcetype><d:collection/><c:calendar/></d:resourcetype><d:displayname>İTÜ</d:displayname>'
              '<c:supported-calendar-component-set><c:comp name="VEVENT"/></c:supported-calendar-component-set>')


class FakeCalDav:
    """Enough of a CalDAV server: PROPFIND, REPORT, PUT and DELETE with ETags."""

    def __init__(self) -> None:
        self.events: dict[str, tuple[str, str]] = {}  # path -> (etag, data)
        self.log: list[tuple[str, str, dict[str, str]]] = []
        self.counter = 0

    def add(self, path: str, data: str) -> None:
        self.counter += 1
        self.events[path] = (f'"e{self.counter}"', data)

    def request(self, method: str, url: str, allow_redirects: bool = False, **kwargs: Any) -> FakeResponse:
        headers = dict(kwargs.get("headers") or {})
        assert kwargs.get("verify") is True
        assert kwargs.get("auth") == ("ogrenci", "gizli")
        self.log.append((method, url, headers))
        path = urlsplit(url).path
        body = (kwargs.get("data") or b"").decode("utf-8")
        if method == "PROPFIND":
            depth = headers.get("Depth")
            if path == PRINCIPAL:
                return FakeResponse(207, _multistatus([_response(path, (
                    f"<d:resourcetype><d:principal/></d:resourcetype><d:current-user-principal><d:href>{PRINCIPAL}"
                    f"</d:href></d:current-user-principal><c:calendar-home-set><d:href>{HOME}</d:href>"
                    "</c:calendar-home-set>"))]), url=url)
            if path == HOME and depth == "1":
                return FakeResponse(207, _multistatus([
                    _response(HOME, "<d:resourcetype><d:collection/></d:resourcetype>"),
                    _response(HOME + "inbox/", "<d:resourcetype><d:collection/><c:schedule-inbox/></d:resourcetype>"),
                    _response(CALENDAR, _CAL_PROPS),
                ]), url=url)
            if path == CALENDAR:
                return FakeResponse(207, _multistatus([_response(CALENDAR, _CAL_PROPS)]), url=url)
            return FakeResponse(404, url=url)
        if method == "REPORT":
            assert path == CALENDAR and "calendar-query" in body
            return FakeResponse(207, _multistatus([
                _response(href, f"<d:getetag>{escape(etag)}</d:getetag><c:calendar-data>{escape(data)}</c:calendar-data>")
                for href, (etag, data) in self.events.items()
            ]), url=url)
        if method == "PUT":
            existing = self.events.get(path)
            if headers.get("If-None-Match") == "*" and existing is not None:
                return FakeResponse(412, url=url)
            if "If-Match" in headers and (existing is None or existing[0] != headers["If-Match"]):
                return FakeResponse(412, url=url)
            self.add(path, body)
            return FakeResponse(201 if existing is None else 204, headers={"ETag": self.events[path][0]}, url=url)
        if method == "DELETE":
            existing = self.events.get(path)
            if existing is None:
                return FakeResponse(404, url=url)
            if headers.get("If-Match") and existing[0] != headers["If-Match"]:
                return FakeResponse(412, url=url)
            del self.events[path]
            return FakeResponse(204, url=url)
        return FakeResponse(405, url=url)

    def writes(self) -> list[tuple[str, str, dict[str, str]]]:
        return [entry for entry in self.log if entry[0] in {"PUT", "DELETE"}]


def _soon(days: int, hour: int = 10) -> str:
    moment = (datetime.now(tz=TURKIYE) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return moment.isoformat()


def _overview(items: list[dict[str, Any]], **statuses: str) -> dict[str, Any]:
    sources = {name: {"status": "ok"} for name in ("ninova", "moodle", "obs_exams", "obs_registration")}
    sources.update({name: {"status": status} for name, status in statuses.items()})
    return {"items": items, "sources": sources, "warnings": []}


DEADLINE = {"type": "deadline", "source": "ninova", "course": "Algoritma Analizi II", "title": "Proje 2",
            "starts_at": _soon(3, 23), "submitted": False, "course_code": "CEN 336E"}
FINAL = {"type": "final_exam", "source": "obs", "course": "Fizik II", "title": "Final", "starts_at": _soon(10, 9),
         "ends_at": None, "place": "FEB 1101", "course_code": "FIZ 102E"}


class App(CalDavToolsMixin):
    def __init__(self, state_dir: Path, server: FakeCalDav, items: list[dict[str, Any]]) -> None:
        self.state_dir = state_dir
        self._caldav_session = server
        self.overview = _overview(items)

    def get_week_overview(self, **_kwargs: Any) -> dict[str, Any]:
        return self.overview


ENV = {
    "NINOVA_CALDAV_URL": HOST + PRINCIPAL,
    "NINOVA_CALDAV_USERNAME": "ogrenci",
    "NINOVA_CALDAV_PASSWORD": "gizli",
    "NINOVA_KEYRING": "0",
}
_CLEARED = ("NINOVA_CALDAV_WRITES", "NINOVA_CALDAV_EXTRA_HOSTS", "NINOVA_REQUIRE_ELICITATION")


class CalDavSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, ENV)
        env.start()
        self.addCleanup(env.stop)
        for key in _CLEARED:
            os.environ.pop(key, None)
        self.server = FakeCalDav()
        self.app = App(Path(self.tmp.name), self.server, [dict(DEADLINE), dict(FINAL)])

    def sync(self, **kwargs: Any) -> dict[str, Any]:
        preview = self.app.calendar_caldav_sync(**kwargs)
        if preview.get("status") != "preview":
            return preview
        return self.app.calendar_caldav_sync(confirm=True, confirmation_code=preview["confirmation_code"], **kwargs)

    # ------------------------------------------------------------ discovery

    def test_discovery_from_principal_finds_the_calendar_collection(self) -> None:
        client = CalDavClient(CalDavConfig(HOST + PRINCIPAL, "ogrenci", "gizli"), session=self.server)  # type: ignore[arg-type]
        calendars = client.discover()
        self.assertEqual([calendar.url for calendar in calendars], [HOST + CALENDAR])
        self.assertEqual(calendars[0].name, "İTÜ")
        self.assertEqual(calendars[0].components, ("VEVENT",))

    def test_calendar_url_is_used_directly(self) -> None:
        client = CalDavClient(CalDavConfig(HOST + CALENDAR, "ogrenci", "gizli"), session=self.server)  # type: ignore[arg-type]
        self.assertEqual([calendar.url for calendar in client.discover()], [HOST + CALENDAR])
        self.assertEqual([entry[0] for entry in self.server.log], ["PROPFIND"])

    def test_status_reports_calendar_and_counts(self) -> None:
        self.server.add(CALENDAR + "own.ics", _foreign("own-1@example.com"))
        status = self.app.calendar_caldav_status()
        self.assertTrue(status["ok"])
        self.assertEqual(status["calendar"]["url"], HOST + CALENDAR)
        self.assertEqual((status["itu_mcp_event_count"], status["other_event_count"]), (0, 1))
        self.assertNotIn("gizli", repr(status))

    # ------------------------------------------------------------ sync

    def test_preview_writes_nothing_and_apply_creates_events(self) -> None:
        preview = self.app.calendar_caldav_sync()
        self.assertEqual(preview["status"], "preview")
        self.assertEqual(len(preview["create"]), 2)
        self.assertEqual(self.server.writes(), [])

        applied = self.app.calendar_caldav_sync(confirm=True, confirmation_code=preview["confirmation_code"])
        self.assertEqual((applied["status"], applied["created"]), ("applied", 2))
        puts = self.server.writes()
        self.assertTrue(all(headers.get("If-None-Match") == "*" for _m, _u, headers in puts))
        data = "\n".join(event[1] for event in self.server.events.values())
        self.assertIn("SUMMARY:Algoritma Analizi II – Proje 2", data)
        self.assertIn("COLOR:gold", data)
        self.assertIn("COLOR:tomato", data)
        self.assertIn("TRIGGER;RELATED=END:-P1D", data)
        self.assertIn("Süre bilinmiyor", data.replace("\r\n ", ""))
        self.assertNotIn("METHOD:", data)
        self.assertTrue((Path(self.tmp.name) / caldav_sync.STATE_FILE).is_file())

    def test_resync_without_changes_sends_no_put(self) -> None:
        self.sync()
        before = len(self.server.writes())
        again = self.app.calendar_caldav_sync()
        self.assertEqual(again["status"], "up_to_date")
        self.assertEqual(again["unchanged_count"], 2)
        self.assertEqual(len(self.server.writes()), before)

    def test_changed_item_is_updated_with_if_match(self) -> None:
        self.sync()
        uid = make_uid("ninova", "Algoritma Analizi II", "odev", "Proje 2")
        path = next(path for path, (_etag, data) in self.server.events.items() if uid in data)
        old_etag = self.server.events[path][0]
        self.app.overview["items"][0]["starts_at"] = _soon(4, 23)
        result = self.sync()
        self.assertEqual((result["updated"], result["created"]), (1, 0))
        method, url, headers = self.server.writes()[-1]
        self.assertEqual((method, urlsplit(url).path, headers.get("If-Match")), ("PUT", path, old_etag))

    def test_foreign_events_are_never_touched(self) -> None:
        self.server.add(CALENDAR + "own.ics", _foreign("own-1@example.com", days=3))
        # Same domain as itu-mcp's .ics export: not one of the CalDAV sync's own UIDs either.
        self.server.add(CALENDAR + "export.ics", _foreign("0123456789abcdef0123456789abcdef@itu-mcp", days=4))
        self.sync()
        self.app.overview["items"] = []
        result = self.sync()
        self.assertEqual(result["status"], "applied")
        self.assertEqual(result["deleted"], 2)
        removed = self.app.calendar_caldav_remove_all()
        self.assertEqual(removed["status"], "nothing_to_remove")
        self.assertEqual(set(self.server.events), {CALENDAR + "own.ics", CALENDAR + "export.ics"})
        touched = {urlsplit(url).path for _m, url, _h in self.server.writes()}
        self.assertFalse(touched & {CALENDAR + "own.ics", CALENDAR + "export.ics"})

    def test_failed_source_keeps_its_events(self) -> None:
        self.sync()
        self.app.overview = _overview([dict(FINAL)], ninova="error")
        result = self.app.calendar_caldav_sync()
        self.assertEqual(result["status"], "up_to_date")
        self.assertEqual(len(result["kept_not_deleted"]), 1)

    def test_remove_all_deletes_only_itu_mcp_events(self) -> None:
        self.server.add(CALENDAR + "own.ics", _foreign("own-1@example.com"))
        self.sync()
        preview = self.app.calendar_caldav_remove_all()
        self.assertEqual(len(preview["delete"]), 2)
        done = self.app.calendar_caldav_remove_all(confirm=True, confirmation_code=preview["confirmation_code"])
        self.assertEqual(done["deleted"], 2)
        self.assertEqual(list(self.server.events), [CALENDAR + "own.ics"])
        self.assertTrue(all(headers.get("If-Match") for m, _u, headers in self.server.writes() if m == "DELETE"))

    # ------------------------------------------------------------ refusals

    def test_wrong_code_is_refused(self) -> None:
        result = self.app.calendar_caldav_sync(confirm=True, confirmation_code="nope")
        self.assertEqual(result["status"], "confirmation_code_mismatch")
        self.assertEqual(self.server.writes(), [])
        removed = self.app.calendar_caldav_remove_all(confirm=True)
        self.assertEqual(removed["status"], "nothing_to_remove")

    def test_writes_opt_out(self) -> None:
        preview = self.app.calendar_caldav_sync()
        os.environ["NINOVA_CALDAV_WRITES"] = "0"
        result = self.app.calendar_caldav_sync(confirm=True, confirmation_code=preview["confirmation_code"])
        self.assertEqual(result["status"], "writes_disabled")
        self.assertEqual(self.app.calendar_caldav_remove_all(confirm=True)["status"], "writes_disabled")
        self.assertEqual(self.server.writes(), [])

    def test_not_configured_answer(self) -> None:
        os.environ.pop("NINOVA_CALDAV_URL")
        os.environ.pop("NINOVA_CALDAV_PASSWORD")
        for result in (self.app.calendar_caldav_status(), self.app.calendar_caldav_sync(),
                       self.app.calendar_caldav_remove_all()):
            self.assertEqual(result["status"], "not_configured")
            self.assertIn("NINOVA_CALDAV_URL", result["missing"])
            self.assertTrue(any("Add CalDAV Account" in step for step in result["setup_steps"]))
        self.assertEqual(self.server.log, [])

    def test_host_outside_allowlist_is_refused_before_any_request(self) -> None:
        for url in ("https://evil.example.com/dav/", "http://webmail.itu.edu.tr/dav/",
                    "https://webmail.itu.edu.tr.evil.example/dav/"):
            os.environ["NINOVA_CALDAV_URL"] = url
            for result in (self.app.calendar_caldav_status(), self.app.calendar_caldav_sync()):
                self.assertEqual(result["status"], "error")
                self.assertIn("refused", result["message"])
        self.assertEqual(self.server.log, [])

    def test_extra_host_is_allowed_when_named(self) -> None:
        os.environ["NINOVA_CALDAV_URL"] = "https://cal.example.org" + CALENDAR
        os.environ["NINOVA_CALDAV_EXTRA_HOSTS"] = "cal.example.org"
        self.assertEqual(self.app.calendar_caldav_status()["status"], "ok")

    def test_xml_with_doctype_is_not_parsed(self) -> None:
        from ninova_mcp.caldav_client import CalDavError, _multistatus

        with self.assertRaises(CalDavError):
            _multistatus(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><x/>')


class EventShapeTests(unittest.TestCase):
    def test_deadline_is_thirty_minutes_ending_at_due_time(self) -> None:
        event = desired_event(dict(DEADLINE))
        assert event is not None
        self.assertEqual(event.end - event.start, timedelta(minutes=30))
        self.assertEqual(event.end.isoformat(), DEADLINE["starts_at"][:19])
        self.assertEqual(event.kind, "odev")
        self.assertRegex(event.uid, caldav_sync.UID_RE)

    def test_kinds_and_known_exam_end(self) -> None:
        quiz = desired_event({"type": "quiz", "course": "Fizik II", "title": "Kısa sınav 3", "starts_at": _soon(2)})
        sunum = desired_event({"type": "deadline", "course": "X", "title": "Proje sunumu", "starts_at": _soon(2)})
        final = desired_event({**FINAL, "ends_at": _soon(10, 11)})
        assert quiz and sunum and final
        self.assertEqual((quiz.kind, sunum.kind, final.kind), ("quiz", "sunum", "sinav"))
        self.assertEqual(final.end - final.start, timedelta(hours=2))
        self.assertNotIn("Süre bilinmiyor", final.description)

    def test_kind_filter_validation(self) -> None:
        self.assertEqual(caldav_sync.normalize_kinds(["Sınav", "ödev"]), {"sinav", "odev"})
        with self.assertRaises(ValueError):
            caldav_sync.normalize_kinds(["party"])


def _foreign(uid: str, days: int = 2) -> str:
    start = (datetime.now(tz=TURKIYE) + timedelta(days=days)).strftime("%Y%m%dT100000")
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\n"
            f"UID:{uid}\r\nDTSTART;TZID=Europe/Istanbul:{start}\r\nSUMMARY:Kendi etkinliğim\r\n"
            "END:VEVENT\r\nEND:VCALENDAR\r\n")


if __name__ == "__main__":
    unittest.main()
