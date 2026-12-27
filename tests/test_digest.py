"""get_digest: one call over every source, led by what changed since the previous digest."""

from __future__ import annotations

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ninova_mcp import digest
from ninova_mcp.parsing_course import extract_announcements_list, sort_announcements
from ninova_mcp.private_io import write_private_text

BASE = "https://ninova.itu.edu.tr"
COURSE = {"code": "ZZT 101", "title": "Sentetik Ders", "url": f"{BASE}/Sinif/9.1"}


def tracking_state() -> dict:
    return {
        "version": 2, "last_sync_at": "2030-12-01T08:00:00+00:00", "updates": [],
        "courses": {
            COURSE["url"]: {
                "course": COURSE, "synced_at": "2030-12-01T08:00:00+00:00",
                "snapshot": {
                    "course": COURSE,
                    "overview": {
                        "info": {"class_meta": {"Dönem": "2030-2031 Güz Dönemi"}},
                        "announcements": [{
                            "title": "Proje duyurusu", "url": COURSE["url"] + "/Duyuru/1",
                            "published_at_iso": "2030-12-01T09:00:00+03:00",
                            "summary": "Proje 2 teslimi 17 Aralık. Gruplar ikişer kişi.",
                        }],
                        "assignments": [{
                            "title": "Project 2", "url": COURSE["url"] + "/Odev/2",
                            "submission_end_iso": "2030-12-17T23:59:00+03:00",
                        }],
                        "grades": {"grades": [{"title": "Vize", "score": None}]},
                    },
                },
            },
        },
    }


class FakeApp:
    """The app methods the digest calls, backed by editable synthetic data."""

    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.tracking = tracking_state()
        self.letters = [{"crn": "11", "harfNotu": None}]
        self.midterms = {"sinifDonemIciNotListesi": [{"notu": 70}]}
        self.recorded = 6
        self.moodle_events = [{"name": "Quiz 1", "course": "MAT 101", "url": "https://moodle/q1", "due_timestamp": 1924000000}]
        self.mail = object()
        self.obs_fails = False
        self.obs = SimpleNamespace(
            resolve_semester=lambda _: {"akademikDonemId": 7},
            list_registered_courses=lambda _: {"kayitSinifResultList": [
                {"crn": "11", "sinifId": 3, "dersAdiTR": "Sentetik Ders"},
            ]},
            get_letter_grades=self._letters,
            get_midterm_grades=lambda _: copy.deepcopy(self.midterms),
        )

    def _letters(self, _term):
        if self.obs_fails:
            raise RuntimeError("Synthetic OBS outage")
        return {"sinifHarfNotuResultList": copy.deepcopy(self.letters)}

    def get_upcoming_deadlines(self, days, refresh, include_past_terms):
        return {"status": "ok", "stale": False, "count": 0, "deadlines": [], "last_sync_at": self.tracking["last_sync_at"]}

    def _load_tracking_state_document(self):
        return copy.deepcopy(self.tracking)

    def moodle_get_upcoming_events(self, days, limit):
        return {"events": copy.deepcopy(self.moodle_events)}

    def moodle_list_courses(self, classification):
        return {"courses": [{"course_id": 5, "name": "MAT 101"}]}

    def moodle_get_announcements(self, course_id, limit):
        return {"announcements": [{"subject": "Hoş geldiniz", "url": "https://moodle/d1", "body": "Merhaba.", "posted": "2030-11-01T10:00:00+03:00"}]}

    def get_attendance_overview(self):
        return {"term_week": 12, "at_risk_count": 0, "errors": [], "courses": [{
            "course": "Sentetik Ders", "crn": "11", "risk": "ok", "summary": "ok",
            "obs": {"status": "ok", "recorded_hours": self.recorded, "missed_hours": 0},
        }]}

    def pool_get_physics_record(self, section):
        raise RuntimeError("No physics course")

    def ninova(self) -> dict:
        return self.tracking["courses"][COURSE["url"]]["snapshot"]["overview"]


def mail_results(turnitin: list[dict]):
    def search(client, **kwargs):
        messages = turnitin if kwargs.get("sender") == "turnitin" else [
            {"uid": "1", "mailbox": "INBOX", "date_iso": "2030-12-02T10:00:00+03:00", "from": "a@itu.edu.tr", "subject": "Merhaba"},
        ]
        return {"messages": messages, "matched_count": len(messages), "returned_count": len(messages)}
    return search


RECEIPT = {
    "uid": "9", "mailbox": "INBOX", "message_id": "<r1@turnitin>", "date_iso": "2030-12-05T21:00:00+03:00",
    "from": "Turnitin No Reply <noreply@turnitin.com>", "subject": "This is your Turnitin Digital Receipt: Project 2",
}


class DigestCase(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("NINOVA_TOOLSETS", "NINOVA_DISABLED_TOOLSETS"):
            os.environ.pop(name, None)
        self.app = FakeApp(Path(directory.name))
        self.turnitin: list[dict] = []

    def run_digest(self, **kwargs) -> dict:
        with patch("ninova_mcp.mail_search.search", side_effect=mail_results(self.turnitin)):
            return digest.build_digest(self.app, **kwargs)


class DigestChangeTests(DigestCase):
    def test_first_digest_only_stores_a_baseline(self) -> None:
        result = self.run_digest()
        self.assertTrue(result["baseline_created"])
        self.assertEqual(list(result)[0], "changes")
        self.assertTrue(all(value == [] for key, value in result["changes"].items() if key != "headline"))
        self.assertTrue(Path(result["digest_state_path"]).exists())
        self.assertEqual(result["sources"]["ninova"]["status"], "ok")
        self.assertIsInstance(result["sources"]["ninova"]["duration_ms"], int)
        self.assertEqual(result["sources"]["physics_pool"]["status"], "error")
        self.assertTrue(any("physics_pool" in warning for warning in result["warnings"]))
        self.assertEqual(result["summary"]["mail"]["messages"][0]["subject"], "Merhaba")

    def test_second_digest_reports_every_kind_of_change(self) -> None:
        self.run_digest()
        overview = self.app.ninova()
        overview["grades"]["grades"][0]["score"] = "85"
        overview["announcements"][0]["summary"] = "Proje 2 teslimi 25 Aralık. Gruplar ikişer kişi."
        overview["announcements"].append({
            "title": "Yeni duyuru", "url": COURSE["url"] + "/Duyuru/2",
            "published_at_iso": "2099-12-06T09:00:00+03:00", "summary": "Ek ders.",
        })
        overview["assignments"][0]["submission_end_iso"] = "2030-12-25T23:59:00+03:00"
        overview["assignments"].append({"title": "Project 3", "url": COURSE["url"] + "/Odev/3", "submission_end_iso": None})
        self.app.letters = [{"crn": "11", "harfNotu": "BA"}]
        self.app.recorded = 9
        self.turnitin.append(RECEIPT)

        result = self.run_digest()
        changes = result["changes"]
        self.assertFalse(result["baseline_created"])
        self.assertEqual({item["value"] for item in changes["new_grades"]}, {"85", "BA"})
        self.assertEqual([item["title"] for item in changes["new_announcements"]], ["Yeni duyuru"])
        edited = changes["edited_announcements"][0]
        self.assertEqual(edited["diff"]["added"], ["Proje 2 teslimi 25 Aralık."])
        self.assertEqual(edited["diff"]["removed"], ["Proje 2 teslimi 17 Aralık."])
        self.assertNotIn("text", edited)
        moved = changes["changed_deadlines"][0]
        self.assertEqual((moved["previous_due"], moved["due"]), ("2030-12-17T23:59:00+03:00", "2030-12-25T23:59:00+03:00"))
        self.assertIn("17.12.2030 23:59 → 25.12.2030 23:59", moved["line"])
        self.assertEqual([item["title"] for item in changes["new_assignments"]], ["Project 3"])
        self.assertEqual(changes["new_attendance"][0]["newly_recorded"], 3)
        self.assertEqual(changes["turnitin_receipts"][0]["title"], "Project 2")
        self.assertEqual(result["summary"]["turnitin"]["confirmed_submissions"][0]["status"], "confirmed")
        self.assertIn("yeni not", changes["headline"])
        self.assertEqual(result["summary"]["announcements"]["items"][0]["title"], "Yeni duyuru")

    def test_a_failing_source_is_a_warning_and_keeps_its_entries(self) -> None:
        self.app.letters = [{"crn": "11", "harfNotu": "BA"}]
        self.run_digest()
        self.app.obs_fails = True
        self.app.recorded = 8
        failed = self.run_digest()
        self.assertEqual(failed["sources"]["obs_grades"]["status"], "partial")
        self.assertEqual(failed["changes"]["new_attendance"][0]["newly_recorded"], 2)
        self.app.obs_fails = False
        recovered = self.run_digest()
        # The letter grade entry was carried over, so recovery is not "everything new".
        self.assertEqual(recovered["changes"]["new_grades"], [])

    def test_a_source_that_raises_does_not_stop_the_others(self) -> None:
        self.app.get_attendance_overview = lambda: (_ for _ in ()).throw(RuntimeError("Synthetic outage"))
        result = self.run_digest()
        self.assertEqual(result["sources"]["attendance"]["status"], "error")
        self.assertEqual(result["sources"]["ninova"]["status"], "ok")

    def test_a_failed_source_leads_the_headline(self) -> None:
        self.app.pool_get_physics_record = lambda section: {"results": []}
        self.app.obs_get_announcements = lambda limit: {"announcements": []}
        self.run_digest()
        self.assertEqual(self.run_digest()["changes"]["headline"], "Son özetten bu yana değişiklik yok.")
        self.app.get_attendance_overview = lambda: (_ for _ in ()).throw(RuntimeError("Synthetic outage"))
        self.app.obs_fails = True
        self.assertEqual(
            self.run_digest()["changes"]["headline"],
            "1 kaynak okunamadı (yoklama), 1 kaynak eksik okundu (OBS notları); değişiklikler eksik olabilir. "
            "Okunan kaynaklarda değişiklik yok.",
        )

    def test_a_grade_entered_while_obs_fails_is_new_in_the_next_good_digest(self) -> None:
        self.run_digest()
        resolve = self.app.obs.resolve_semester
        self.app.obs.resolve_semester = lambda _: (_ for _ in ()).throw(RuntimeError("Could not obtain OBS JWT"))
        self.app.letters = [{"crn": "11", "harfNotu": "BA"}]
        failed = self.run_digest()
        self.assertEqual(failed["sources"]["obs_grades"]["status"], "error")
        self.assertEqual(failed["changes"]["new_grades"], [])
        self.app.obs.resolve_semester = resolve
        self.assertEqual([item["value"] for item in self.run_digest()["changes"]["new_grades"]], ["BA"])
        self.assertEqual(self.run_digest()["changes"]["new_grades"], [])

    def test_attendance_obs_could_not_read_is_not_new_afterwards(self) -> None:
        self.run_digest()
        good = self.app.get_attendance_overview
        self.app.get_attendance_overview = lambda: {
            "courses": [{"course": "Sentetik Ders", "crn": "11", "obs": {"status": "unavailable"}}],
            "errors": [{"source": "obs", "crn": "11", "error": "Could not obtain OBS JWT"}],
        }
        self.assertEqual(self.run_digest()["sources"]["attendance"]["status"], "partial")
        self.app.get_attendance_overview = good
        self.assertEqual(self.run_digest()["changes"]["new_attendance"], [])
        # Any error is said: a sign-in problem must not look like a complete read.
        self.app.get_attendance_overview = lambda: {**good(), "errors": [{"source": "ninova", "error": "x"}]}
        failed = self.run_digest()
        self.assertEqual(failed["sources"]["attendance"]["status"], "partial")
        self.assertIn("eksik okundu (yoklama)", failed["changes"]["headline"])

    def test_a_failed_source_keeps_its_window_open(self) -> None:
        days: list[str] = []

        def search(client, **kwargs):
            if kwargs.get("sender") is None:  # the mail source; Turnitin and Ninova search by sender
                days.append(kwargs["since"])
                if self.mail_fails:
                    raise RuntimeError("Synthetic mail outage")
            return {"messages": [], "matched_count": 0, "returned_count": 0}

        def at(moment: str, *, fails: bool) -> dict:
            self.mail_fails = fails
            with patch("ninova_mcp.mail_search.search", side_effect=search), patch(
                "ninova_mcp.digest.utc_now_iso", return_value=moment,
            ):
                return digest.build_digest(self.app)

        at("2030-12-01T09:00:00+00:00", fails=False)
        failed = at("2030-12-05T09:00:00+00:00", fails=True)
        self.assertEqual(failed["sources"]["mail"]["last_read_at"], "2030-12-01T09:00:00+00:00")
        at("2030-12-08T09:00:00+00:00", fails=False)
        at("2030-12-09T09:00:00+00:00", fails=False)
        self.assertEqual(days[1:], ["2030-12-01", "2030-12-01", "2030-12-08"])

    def test_an_edit_ninova_mailed_about_is_read_in_full_and_diffed(self) -> None:
        url = COURSE["url"] + "/Duyuru/1"
        bodies = ["Proje 2 teslimi 17 Aralık. Gruplar ikişer kişi.", "Proje 2 teslimi 17 Aralık. Gruplar ikişer kişi. Rapor en fazla 5 sayfa."]
        self.app._merge_announcement_detail = lambda item: {**item, "body_text": bodies[0]}
        notices: list[dict] = []

        def search(client, **kwargs):
            if kwargs.get("sender") == digest.NINOVA_SENDER:
                return {"messages": list(notices), "matched_count": len(notices), "returned_count": len(notices)}
            return {"messages": [], "matched_count": 0, "returned_count": 0}

        def run() -> dict:
            with patch("ninova_mcp.mail_search.search", side_effect=search):
                return digest.build_digest(self.app)

        def notice(uid: str) -> dict:
            return {
                "uid": uid, "mailbox": "INBOX", "message_id": f"<{uid}@ninova>", "date_iso": "2030-12-05T09:11:00+03:00",
                "from": "İTÜ/Ninova e-Öğrenim Sistemi <noreply@itu.edu.tr>",
                "subject": "Ayşe Hoca, ZZT 101 dersindeki 'Proje duyurusu' başlıklı duyuruyu düzenledi.",
            }

        run()
        # The list page still shows the same opening lines, so only the mail tells.
        notices.append(notice("1"))
        first = run()
        edit = first["changes"]["edited_announcements"]
        self.assertEqual([(item["source"], item["url"], item["edited_by"]) for item in edit], [("ninova_mail", url, "Ayşe Hoca")])
        self.assertIn("No full text was stored before", edit[0]["note"])
        self.assertIn("1 düzenlenen duyuru", first["changes"]["headline"])
        # The same mail is not reported again.
        self.assertEqual(run()["changes"]["edited_announcements"], [])
        # The next edit is diffed against the full text stored this time.
        self.app._merge_announcement_detail = lambda item: {**item, "body_text": bodies[1]}
        notices.append(notice("2"))
        second = run()["changes"]["edited_announcements"]
        self.assertEqual(second[0]["diff"]["added"], ["Rapor en fazla 5 sayfa."])
        self.assertNotIn("full_text", second[0])

    def test_only_ninova_edit_subjects_count(self) -> None:
        base = {"from": "İTÜ/Ninova e-Öğrenim Sistemi <noreply@itu.edu.tr>", "date_iso": "2030-12-05T09:11:00+03:00"}
        self.assertEqual(
            digest.ninova_edit_notice({**base, "subject": "Çağla Tokyay, ING 201 dersindeki 'REMINDER-Final Class Rescheduled to Monday, 28 December' başlıklı duyuruyu düzenledi."}),
            {"course_code": "ING 201", "title": "REMINDER-Final Class Rescheduled to Monday, 28 December",
             "edited_by": "Çağla Tokyay", "edited_at": "2030-12-05T09:11:00+03:00"},
        )
        for subject in ("Mehmet Ali Sarıkaya, CEN 336E dersindeki 'Project3' başlıklı ödevi düzenledi.", "Merhaba"):
            self.assertIsNone(digest.ninova_edit_notice({**base, "subject": subject}))
        fake = {"from": "someone@example.com", "subject": "X, ZZT 101 dersindeki 'Proje' başlıklı duyuruyu düzenledi."}
        self.assertIsNone(digest.ninova_edit_notice(fake))

    def test_what_was_just_reported_is_repeated_for_an_hour(self) -> None:
        def at(moment: str) -> dict:
            with patch("ninova_mcp.digest.utc_now_iso", return_value=moment):
                return self.run_digest()

        at("2030-12-01T09:00:00+00:00")
        self.app.letters = [{"crn": "11", "harfNotu": "BA"}]
        first = at("2030-12-01T09:10:00+00:00")
        self.assertEqual(len(first["changes"]["new_grades"]), 1)
        self.assertNotIn("earlier_changes", first)
        # The client timed out and asks again: the grade is not new, but it is not lost.
        again = at("2030-12-01T09:12:00+00:00")
        self.assertEqual(again["changes"]["new_grades"], [])
        self.assertEqual([item["value"] for item in again["earlier_changes"][0]["new_grades"]], ["BA"])
        self.assertIn("Son bir saatteki önceki özetlerde: 1 yeni not.", again["changes"]["headline"])
        self.assertNotIn("earlier_changes", at("2030-12-01T10:11:00+00:00"))

    def test_mail_switch_is_respected(self) -> None:
        with patch.dict(os.environ, {"NINOVA_DISABLED_TOOLSETS": "mail"}), patch("ninova_mcp.mail_search.search") as search:
            result = digest.build_digest(self.app)
        search.assert_not_called()
        self.assertEqual(result["sources"]["mail"], {"status": "switched_off"})

    def test_snapshot_is_written_with_the_private_helper(self) -> None:
        self.assertIs(digest.write_private_text, write_private_text)
        with patch("ninova_mcp.digest.write_private_text") as writer:
            self.run_digest()
        writer.assert_called_once()
        self.assertEqual(writer.call_args.args[0].name, digest.DIGEST_STATE_FILENAME)
        stored = json.loads(writer.call_args.args[1])
        self.assertIn("Proje 2", stored["entries"]["announcements"]["ninova:" + COURSE["url"] + "/Duyuru/1"]["text"])


class DigestHelperTests(unittest.TestCase):
    def test_line_diff_is_capped(self) -> None:
        old = "\n".join(f"line {i}" for i in range(30))
        new = "\n".join(f"row {i}" for i in range(30))
        diff = digest.line_diff(old, new, cap=5)
        self.assertEqual(len(diff["added"]), 5)
        self.assertEqual(len(diff["removed"]), 5)
        self.assertTrue(diff["truncated"])

    def test_turnitin_receipts_need_sender_and_receipt_subject(self) -> None:
        self.assertEqual(digest.turnitin_receipt(RECEIPT)["title"], "Project 2")
        plain = dict(RECEIPT, subject="Turnitin Digital Receipt")
        self.assertIsNone(digest.turnitin_receipt(plain)["title"])
        self.assertIsNone(digest.turnitin_receipt(dict(RECEIPT, subject="Turnitin class enrolment")))
        self.assertIsNone(digest.turnitin_receipt(dict(RECEIPT, **{"from": "hoca@itu.edu.tr"}, subject="Digital receipt")))


def card(title: str, number: int, published: str, extra: str = "") -> str:
    return (
        f'<div class="duyuruGoruntule"><h2><a href="/Sinif/9.1/Duyuru/{number}">{title}</a></h2>'
        f'<div class="icerik">Metin {number}</div>'
        f'<div class="tarih"><span class="tarih">{published}</span>{extra}<span class="tarih">Hoca</span></div></div>'
    )


class AnnouncementEditDateTests(unittest.TestCase):
    def test_labelled_edit_date_is_read_and_sorts_first(self) -> None:
        html = "<html><body>" + card("Eski", 1, "01 Ekim 2030 10:00") + card(
            "Guncel", 2, "20 Eylül 2030 10:00", "<span>Güncellenme Tarihi: 05 Ekim 2030 09:00</span>",
        ) + "</body></html>"
        items = extract_announcements_list(html, BASE + "/Sinif/9.1/Duyurular", BASE)
        self.assertEqual([item["title"] for item in items], ["Guncel", "Eski"])
        self.assertEqual(items[0]["updated_at"], "05 Ekim 2030 09:00")
        self.assertTrue(items[0]["updated_at_iso"].startswith("2030-10-05T09:00"))
        self.assertNotIn("updated_at", items[1])

    def test_without_edit_dates_the_page_order_is_kept(self) -> None:
        html = "<html><body>" + card("A", 1, "01 Ekim 2030 10:00") + card("B", 2, "05 Ekim 2030 10:00") + "</body></html>"
        items = extract_announcements_list(html, BASE + "/Sinif/9.1/Duyurular", BASE)
        self.assertEqual([item["title"] for item in items], ["A", "B"])

    def test_sort_falls_back_to_publication_date(self) -> None:
        items = sort_announcements([
            {"title": "undated"},
            {"title": "old", "published_at_iso": "2030-10-01T10:00:00+03:00"},
            {"title": "edited", "published_at_iso": "2030-09-01T10:00:00+03:00", "updated_at_iso": "2030-10-03T10:00:00+03:00"},
        ])
        self.assertEqual([item["title"] for item in items], ["edited", "old", "undated"])


class DigestRegistrationTests(unittest.TestCase):
    def test_digest_is_local_only_and_stateful(self) -> None:
        from ninova_mcp.tool_registry import REMOTE_TOOL_NAMES, STATEFUL_TOOL_NAMES

        self.assertNotIn("get_digest", REMOTE_TOOL_NAMES)
        self.assertIn("get_digest", STATEFUL_TOOL_NAMES)
        # It changes nothing at İTÜ: clients may run it without asking.
        from ninova_mcp.tool_registry import DESTRUCTIVE_TOOL_NAMES, OWN_MEMORY_TOOL_NAMES

        self.assertIn("get_digest", OWN_MEMORY_TOOL_NAMES)
        self.assertFalse(OWN_MEMORY_TOOL_NAMES & DESTRUCTIVE_TOOL_NAMES)


if __name__ == "__main__":
    unittest.main()


class PhysicsPoolSkipTests(unittest.TestCase):
    def test_no_registered_physics_course_skips_the_pool(self) -> None:
        app = SimpleNamespace(_registered_now=lambda: [{"bransKodu": "BLG", "dersKodu": "336E"}])
        self.assertFalse(digest._may_have_physics(app))

    def test_a_physics_course_or_an_unknown_list_reads_the_pool(self) -> None:
        self.assertTrue(digest._may_have_physics(SimpleNamespace(_registered_now=lambda: [{"bransKodu": "FIZ"}])))
        self.assertTrue(digest._may_have_physics(SimpleNamespace()))

        def broken():
            raise RuntimeError("OBS down")

        self.assertTrue(digest._may_have_physics(SimpleNamespace(_registered_now=broken)))
