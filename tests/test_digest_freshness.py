"""get_digest over the real tracking code: fresh Ninova data, honest status, new files, the time limit."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ninova_mcp import digest
from ninova_mcp.app_ninova import NinovaCourseToolsMixin
from ninova_mcp.app_tracking import TrackingToolsMixin
from ninova_mcp.interaction import INTERACTIVE_TOOL_NAMES
from ninova_mcp.tracking import load_tracking_state, save_tracking_state

BASE = "https://ninova.itu.edu.tr"
URL = BASE + "/Sinif/9.1"
COURSE = {"code": "ZZT 101", "title": "Sentetik Ders", "url": URL}
MONTHS = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık")


def due(days: int) -> str:
    day = datetime.now(tz=digest.TURKIYE) + timedelta(days=days)
    return f"{day.day:02d} {MONTHS[day.month - 1]} {day.year} 23:59"


def files(*names: str) -> str:
    return "<table><tr><th>Dosyalar</th><th>Boyut</th><th>Tarih</th></tr>" + "".join(
        f'<tr><td><img src="/img/pdf.png"><a href="{URL}/SinifDosyalari?g{name}">{name}</a></td>'
        "<td>1 KB</td><td>1 Eylül 2026</td></tr>" for name in names
    ) + "</table>"


def assignments(*items: tuple[int, str]) -> str:
    return '<table id="gvOdevListesi">' + "".join(
        f'<tr><td><h2><a href="{URL}/Odev/{number}">{title}</a></h2> Teslim Başlangıcı : 01 Ekim 2026 00:00 '
        f"Teslim Bitişi : {due(5)}</td></tr>" for number, title in items
    ) + "</table>"


def detail(text: str) -> str:
    return (
        f"<html><body><h1>Ödev</h1> Teslim Başlangıcı 01 Ekim 2026 00:00 Teslim Bitişi {due(5)} "
        f"Ödev Açıklaması {text} İstenen Dosyalar "
        "<table><tr><th>Açıklama</th><th>Uzantılar</th></tr><tr><td>Rapor</td><td>*.pdf; *.zip</td></tr></table></body></html>"
    )


class Client:
    base_url = BASE

    def __init__(self) -> None:
        self.requested: list[str] = []
        self.error: Exception | None = None
        self.pages = {
            URL + "/Duyurular": (
                f'<div class="duyuruGoruntule"><h2><a href="{URL}/Duyuru/1">İlk</a></h2><div class="icerik">Metin</div>'
                '<div class="tarih"><span class="tarih">01 Ekim 2026 10:00</span></div></div>'
            ),
            URL + "/Odevler": assignments((1, "Project 1")),
            URL + "/Odev/1": detail("Raporu yükleyin."),
            URL + "/Odev/2": detail("Kodu yükleyin."),
            URL + "/SinifDosyalari": files("a.pdf"),
            URL + "/DersDosyalari": files(),
            URL + "/Notlar": "<table><tr><th>Açıklama</th><th>Not</th></tr></table>",
        }

    def get_html(self, url: str):
        self.requested.append(url)
        if self.error is not None:
            raise self.error
        page = self.pages.get(url, "<html><body>Bilinmeyen sayfa</body></html>")
        if isinstance(page, Exception):
            raise page
        return page, SimpleNamespace(url=url)


class App(TrackingToolsMixin, NinovaCourseToolsMixin):
    def __init__(self, directory: Path) -> None:
        self.state_dir = directory
        self.tracking_state_path = directory / "tracking-state.json"
        self.client = Client()
        self.mail = object()
        self.list_courses = Mock(return_value={"courses": [COURSE], "enrollment_coverage": {"status": "complete"}})
        self.attendance_errors: list[dict] = []
        self.obs = SimpleNamespace(
            resolve_semester=lambda _: {"akademikDonemId": 7},
            list_registered_courses=lambda _: {"kayitSinifResultList": [{"crn": "11", "sinifId": 3, "dersAdiTR": "Ders"}]},
            get_letter_grades=lambda _: {"sinifHarfNotuResultList": [{"crn": "11", "harfNotu": "BA"}]},
            get_midterm_grades=lambda _: {"sinifDonemIciNotListesi": []},
        )
        self.moodle_list_courses = lambda classification: {"courses": []}
        self.moodle_get_upcoming_events = lambda days, limit: {"events": []}
        self.obs_get_announcements = lambda limit: {"announcements": []}

    def _registered_rows_for_course_lookup(self):
        return None

    def _registered_now(self):
        return [{"bransKodu": "ZZT", "dersKodu": "101"}]

    def get_attendance_overview(self):
        return {"courses": [], "errors": self.attendance_errors}

    def age(self, hours: float) -> None:
        """Make the stored snapshot look as if it was read ``hours`` ago."""
        state = load_tracking_state(self.tracking_state_path)
        stamp = (datetime.now(tz=UTC) - timedelta(hours=hours)).isoformat()
        state["last_sync_at"] = state["last_full_sync_at"] = stamp
        for entry in state["courses"].values():
            entry["synced_at"] = entry["full_synced_at"] = stamp
        save_tracking_state(self.tracking_state_path, state)


class FreshnessCase(unittest.TestCase):
    def setUp(self) -> None:
        guard = patch("requests.sessions.Session.request", side_effect=AssertionError("Unexpected HTTP"))
        guard.start()
        self.addCleanup(guard.stop)
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("NINOVA_TOOLSETS", "NINOVA_DISABLED_TOOLSETS", "NINOVA_TRACKING_MAX_AGE_SECONDS"):
            os.environ.pop(name, None)
        directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.app = App(Path(directory.name))
        self.notices: list[dict] = []
        search = patch("ninova_mcp.mail_search.search", side_effect=self.search)
        search.start()
        self.addCleanup(search.stop)

    def search(self, _client, **kwargs):
        found = list(self.notices) if kwargs.get("sender") == digest.NINOVA_SENDER else []
        return {"messages": found, "matched_count": len(found), "returned_count": len(found)}

    def notice(self, uid: str, subject: str) -> None:
        self.notices.append({
            "uid": uid, "mailbox": "INBOX", "message_id": f"<{uid}@ninova>", "subject": subject,
            "date_iso": datetime.now(tz=UTC).isoformat(), "from": "Ninova <noreply@itu.edu.tr>",
        })

    def run_digest(self, **kwargs) -> dict:
        return self.app.get_digest(**kwargs)


class FreshDataTests(FreshnessCase):
    def test_a_nine_hour_old_snapshot_is_refreshed_and_the_new_assignment_reported(self) -> None:
        self.app.sync_all_courses()
        self.run_digest()
        self.app.age(9)
        self.app.client.pages[URL + "/Odevler"] = assignments((1, "Project 1"), (2, "Project 2"))
        result = self.run_digest()
        self.assertEqual(result["sources"]["ninova"]["status"], "ok")
        new = result["changes"]["new_assignments"]
        self.assertEqual([(item["title"], item["accepted_extensions"]) for item in new], [("Project 2", [".pdf", ".zip"])])
        rows = result["summary"]["deadlines"]["ninova"]["deadlines"]
        self.assertEqual([row["accepted_extensions"] for row in rows], [[".pdf", ".zip"]] * 2)
        self.assertIn("1 yeni ödev", result["changes"]["headline"])

    def test_a_recent_snapshot_is_not_read_again_unless_asked(self) -> None:
        self.app.sync_all_courses()
        self.run_digest()
        self.app.client.requested.clear()
        self.run_digest()
        self.assertEqual(self.app.client.requested, [])
        self.run_digest(refresh=True)
        self.assertIn(URL + "/Odevler", self.app.client.requested)
        # A quick sync: no front page, message board or class info, and no stored detail page again.
        for path in ("", "/MesajPanosu", "/Yoklama", "/Odev/1"):
            self.assertNotIn(URL + path, self.app.client.requested)

    def test_stored_details_are_no_change_for_the_next_sync(self) -> None:
        self.app.sync_all_courses()
        self.run_digest()
        self.assertEqual(self.app.sync_all_courses()["updates"], [])

    def test_a_mail_newer_than_the_sync_triggers_a_quick_sync(self) -> None:
        self.app.sync_all_courses()
        self.run_digest()
        self.app.client.requested.clear()
        self.app.client.pages[URL + "/Odevler"] = assignments((1, "Project 1"), (2, "Project 2"))
        self.notice("1", "Ayşe Hoca, ZZT 101 dersinde 'Project 2' başlıklı yeni bir ödev verdi.")
        result = self.run_digest()
        self.assertEqual([item["title"] for item in result["changes"]["new_assignments"]], ["Project 2"])
        self.app.client.requested.clear()
        self.run_digest()  # the same mail is older than the sync now
        self.assertEqual(self.app.client.requested, [])

    def test_a_mail_does_not_repeat_a_failed_refresh_at_once(self) -> None:
        self.app.sync_all_courses()
        self.run_digest()
        self.app.list_courses.side_effect = RuntimeError("Synthetic redirect loop")
        self.notice("1", "Ayşe Hoca, ZZT 101 dersinde 'Project 2' başlıklı yeni bir ödev verdi.")
        self.app.list_courses.reset_mock(side_effect=False)
        first, second = self.run_digest(), self.run_digest()
        self.assertEqual(self.app.list_courses.call_count, 1)
        for result in (first, second):
            self.assertEqual(result["sources"]["ninova"]["status"], "error")
            self.assertNotIn("değişiklik yok", result["changes"]["headline"])

    def test_an_edited_assignment_is_read_and_diffed(self) -> None:
        self.app.sync_all_courses()
        self.run_digest()
        self.app.client.pages[URL + "/Odev/1"] = detail("Raporu yükleyin. En fazla 5 sayfa.")
        self.notice("1", "Ayşe Hoca, ZZT 101 dersindeki 'Project 1' başlıklı ödevi düzenledi.")
        result = self.run_digest()
        edited = result["changes"]["edited_assignments"]
        self.assertEqual([(item["title"], item["edited_by"]) for item in edited], [("Project 1", "Ayşe Hoca")])
        self.assertEqual(edited[0]["diff"]["added"], ["En fazla 5 sayfa."])
        self.assertIn("1 düzenlenen ödev", result["changes"]["headline"])
        self.assertEqual(self.run_digest()["changes"]["edited_assignments"], [])

    def test_an_edit_of_a_new_assignment_is_reported_once(self) -> None:
        self.app.sync_all_courses()
        self.run_digest()
        self.app.client.pages[URL + "/Odevler"] = assignments((1, "Project 1"), (2, "Project:2_x"))
        self.notice("1", "Ayşe Hoca, ZZT 101 dersindeki 'Project:2_x' başlıklı ödevi düzenledi.")
        changes = self.run_digest()["changes"]
        self.assertEqual((len(changes["new_assignments"]), changes["edited_assignments"]), (1, []))


class HonestStatusTests(FreshnessCase):
    def test_a_failed_refresh_is_an_error_and_keeps_the_baseline(self) -> None:
        self.app.sync_all_courses()
        read_at = self.run_digest()["digest_at"]
        self.app.age(9)
        self.app.list_courses.side_effect = RuntimeError("Synthetic redirect loop")
        result = self.run_digest()
        source = result["sources"]["ninova"]
        self.assertEqual((source["status"], source["error"]), ("error", "Synthetic redirect loop"))
        self.assertAlmostEqual(source["data_age_minutes"], 540, delta=1)
        self.assertTrue(source["last_read_at"])
        self.assertIn("Ninova, eldeki veri 9 saatlik", result["changes"]["headline"])
        self.assertNotIn("değişiklik yok", result["changes"]["headline"])
        section = result["summary"]["deadlines"]["ninova"]
        self.assertTrue(section["stale"])
        self.assertEqual([row["title"] for row in section["deadlines"]], ["Project 1"])
        stored = digest.load_digest_state(digest.digest_state_path(self.app.state_dir))
        self.assertEqual(stored["source_read_at"]["ninova"], read_at)
        self.assertIn(f"ninova:{URL}/Odev/1", stored["entries"]["assignments"])

    def test_an_unread_scope_is_partial(self) -> None:
        self.app.sync_all_courses()
        self.run_digest()
        self.app.client.pages[URL + "/Notlar"] = RuntimeError("Synthetic outage")
        result = self.run_digest(refresh=True)
        self.assertEqual(result["sources"]["ninova"]["status"], "partial")
        errors = result["summary"]["deadlines"]["ninova"]["errors"]
        self.assertEqual([(item["course"], item["scope"]) for item in errors], [("ZZT 101 Sentetik Ders", "grades")])

    def test_a_ninova_error_in_attendance_is_partial(self) -> None:
        self.app.attendance_errors = [{"source": "ninova", "error": "Synthetic redirect loop"}]
        self.assertEqual(self.run_digest()["sources"]["attendance"]["status"], "partial")


class NewFileTests(FreshnessCase):
    def test_a_new_file_is_reported_once_and_never_on_the_first_read(self) -> None:
        self.app.client.pages[URL + "/SinifDosyalari"] = RuntimeError("Synthetic outage")
        self.app.sync_all_courses()
        self.run_digest()
        self.app.client.pages[URL + "/SinifDosyalari"] = files("a.pdf")
        self.assertEqual(self.run_digest(refresh=True)["changes"]["new_files"], [])
        self.app.client.pages[URL + "/SinifDosyalari"] = files("a.pdf", "cozum.pdf")
        result = self.run_digest(refresh=True)
        self.assertEqual(result["changes"]["new_files"], [{
            "course": "ZZT 101 Sentetik Ders", "folder": "/", "name": "cozum.pdf", "date": "1 Eylül 2026",
            "url": URL + "/SinifDosyalari?gcozum.pdf", "scope": "class_files",
        }])
        self.assertIn("1 yeni dosya", result["changes"]["headline"])
        self.assertEqual(self.run_digest(refresh=True)["changes"]["new_files"], [])

    def test_a_failed_read_keeps_the_file_baseline(self) -> None:
        self.app.sync_all_courses()
        self.run_digest()
        self.app.client.pages[URL + "/SinifDosyalari"] = RuntimeError("Synthetic outage")
        self.assertEqual(self.run_digest(refresh=True)["changes"]["new_files"], [])
        self.app.client.pages[URL + "/SinifDosyalari"] = files("a.pdf", "b.pdf")
        self.assertEqual([item["name"] for item in self.run_digest(refresh=True)["changes"]["new_files"]], ["b.pdf"])

    def test_a_long_list_is_capped_and_counted(self) -> None:
        self.app.sync_all_courses()
        self.run_digest()
        self.app.client.pages[URL + "/SinifDosyalari"] = files("a.pdf", *(f"n{i}.pdf" for i in range(25)))
        changes = self.run_digest(refresh=True)["changes"]
        self.assertEqual((len(changes["new_files"]), changes["new_files_omitted"]), (digest.MAX_NEW_FILES, 5))
        self.assertIn("25 yeni dosya", changes["headline"])


class UpgradeTests(FreshnessCase):
    def test_state_files_of_the_previous_version_cause_no_false_news(self) -> None:
        self.app.client.pages[URL + "/SinifDosyalari"] = files("a.pdf", "b.pdf")
        self.app.sync_all_courses()
        self.run_digest()
        # Back to what version 2.3.0 stored.
        state = load_tracking_state(self.app.tracking_state_path)
        del state["last_full_sync_at"]
        for entry in state["courses"].values():
            del entry["full_synced_at"]
            for item in entry["snapshot"]["overview"]["assignments"]:
                for key in ("description", "source_files", "required_files"):
                    item.pop(key, None)
        save_tracking_state(self.app.tracking_state_path, state)
        self.assertEqual(self.app.get_updates()["status"], "ok")
        path = digest.digest_state_path(self.app.state_dir)
        stored = digest.load_digest_state(path)
        del stored["files"]
        for record in stored["entries"]["assignments"].values():
            for key in ("accepted_extensions", "full_text", "full_hash"):
                record.pop(key, None)
        digest.save_digest_state(path, stored)

        result = self.run_digest(refresh=True)
        self.assertFalse(result["baseline_created"])
        self.assertEqual({key: value for key, value in result["changes"].items() if value and key != "headline"}, {})
        self.assertEqual(result["changes"]["headline"], "Son özetten bu yana değişiklik yok.")


class TimeLimitTests(FreshnessCase):
    def test_a_hanging_source_does_not_hold_back_the_others(self) -> None:
        self.app.sync_all_courses()
        self.run_digest()
        path = digest.digest_state_path(self.app.state_dir)
        before = digest.load_digest_state(path)
        release, finished = threading.Event(), threading.Event()
        letters = self.app.obs.get_letter_grades

        def hanging(term):
            release.wait(10)
            finished.set()
            return letters(term)

        self.app.obs.get_letter_grades = hanging
        self.addCleanup(release.set)
        with patch.object(digest, "TOTAL_SECONDS", 1.0), patch.object(digest, "SOURCE_SECONDS", 0.8):
            started = time.monotonic()
            result = self.run_digest()
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual((result["sources"]["obs_grades"]["status"], result["sources"]["obs_grades"]["error"]), ("error", "timeout"))
        # Later in the same group, so never started.
        self.assertEqual(result["sources"]["attendance"]["error"], "timeout")
        self.assertEqual(result["sources"]["obs_grades"]["last_read_at"], before["source_read_at"]["obs_grades"])
        for name in ("ninova", "moodle_events", "obs_announcements", "mail", "ninova_mail"):
            self.assertEqual(result["sources"][name]["status"], "ok", name)
            self.assertIn("duration_ms", result["sources"][name])
        self.assertGreaterEqual(result["duration_ms"], 900)
        after = path.read_bytes()
        stored = digest.load_digest_state(path)
        self.assertEqual(stored["source_read_at"]["obs_grades"], before["source_read_at"]["obs_grades"])
        self.assertEqual(stored["entries"]["grades"], before["entries"]["grades"])
        # The late thread finishes, and writes nothing.
        release.set()
        self.assertTrue(finished.wait(5))
        time.sleep(0.05)
        self.assertEqual(path.read_bytes(), after)

    def test_a_hanging_ninova_still_shows_the_stored_deadlines(self) -> None:
        self.app.sync_all_courses()
        self.run_digest()
        self.app.age(9)
        release = threading.Event()
        self.addCleanup(release.set)
        self.app.list_courses.side_effect = lambda refresh: release.wait(10)
        with patch.object(digest, "TOTAL_SECONDS", 0.6), patch.object(digest, "SOURCE_SECONDS", 0.5):
            result = self.run_digest()
        source = result["sources"]["ninova"]
        self.assertEqual((source["status"], source["error"]), ("error", "timeout"))
        self.assertAlmostEqual(source["data_age_minutes"], 540, delta=1)
        section = result["summary"]["deadlines"]["ninova"]
        self.assertEqual((section["stale"], len(section["deadlines"])), (True, 1))


class ParallelSyncTests(FreshnessCase):
    def test_results_keep_the_course_order_and_at_most_four_courses_are_read_at_once(self) -> None:
        courses = [{**COURSE, "code": f"ZZT {n}", "url": f"{BASE}/Sinif/9.{n}"} for n in range(1, 8)]
        self.app.list_courses.return_value = {"courses": courses, "enrollment_coverage": {"status": "complete"}}
        lock, running, peak = threading.Lock(), [0], [0]
        original = self.app.client.get_html

        def counted(url: str):
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            time.sleep(0.002 if url.startswith(courses[0]["url"]) else 0.001)
            try:
                return original(url)
            finally:
                with lock:
                    running[0] -= 1

        self.app.client.get_html = counted
        result = self.app.sync_all_courses()
        self.assertEqual([item["course"]["code"] for item in result["courses"]], [item["code"] for item in courses])
        self.assertLessEqual(peak[0], 4)
        self.assertGreater(peak[0], 1)


class InteractiveToolTests(unittest.TestCase):
    def test_the_slow_overviews_do_not_block_the_event_loop(self) -> None:
        self.assertLessEqual({
            "get_digest", "get_upcoming_deadlines", "get_week_overview", "get_attendance_overview", "get_grades_overview",
        }, INTERACTIVE_TOOL_NAMES)


if __name__ == "__main__":
    unittest.main()
