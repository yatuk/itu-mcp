"""Attendance allowances and the week overview, with invented records and no network."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ninova_mcp import attendance_overview as attendance
from ninova_mcp import week_overview as week
from ninova_mcp.app_overview import OverviewToolsMixin
from ninova_mcp.attendance_rules import CourseAttendanceRule
from ninova_mcp.obs_errors import ObsError

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=week.TURKIYE)


def record(present: int, total: int) -> dict:
    return {"sinifOgrenciYoklama": {"katilim": f"{present} / {total} (%0)", "yoklamaHaftaListe": [{}]}}


def grid(weeks: int = 14, hours: int = 3) -> dict:
    return {"term_start": "2026-09-28", "weeks": [
        {"sessions": [{"present_count": 0, "absent_count": 0, "unmarked_or_absent_count": hours, "future_count": 0}]}
    ] * weeks}


def lectures(*states: str) -> dict:
    return {"crn": "1", "lectures": [
        {"attendance": state, "date": f"2026-12-{10 + index:02d}"} for index, state in enumerate(states)
    ]}


class AllowanceTests(unittest.TestCase):
    def test_limit_uses_the_whole_term_not_the_recorded_part(self) -> None:
        result = attendance.obs_allowance(record(24, 33), grid(), 0.30)
        self.assertEqual((result["term_hours"], result["allowed_hours"], result["missed_hours"]), (42, 12, 9))
        self.assertEqual((result["remaining_hours"], result["remaining_class_days"], result["risk"]), (3, 1, "warning"))
        alone = attendance.obs_allowance(record(24, 33), None, 0.30)
        self.assertEqual((alone["status"], alone["allowance_basis"], alone["risk"]), ("ok", "unknown_term_total", "unknown"))
        self.assertEqual((alone["term_hours"], alone["allowed_hours"], alone["remaining_hours"]), (None, None, None))
        self.assertIn("hesaplanamadı", attendance.describe("Ders", alone, None))

    def test_risk_levels(self) -> None:
        self.assertEqual(attendance.obs_allowance(record(20, 33), grid(), 0.30)["risk"], "critical")
        self.assertEqual(attendance.obs_allowance(record(33, 33), grid(), 0.30)["risk"], "ok")
        self.assertEqual(attendance.obs_allowance(record(27, 30), grid(10, 3), 0.30)["allowed_hours"], 9)

    def test_nothing_entered_is_unknown_not_zero(self) -> None:
        result = attendance.obs_allowance({"resultCode": "SCCYoklamaYok", "sinifOgrenciYoklama": None}, grid(), 0.30)
        self.assertEqual((result["status"], result["risk"]), ("no_attendance_recorded", "unknown"))

    def test_physics_minimum_rule(self) -> None:
        rules = ["Attendance for at least 7 lectures is required."]
        course = lectures(*["present"] * 5, "absent", *["no_data_yet"] * 4)
        result = attendance.physics_allowance(course, rules, date(2026, 12, 18))
        self.assertEqual((result["still_needed"], result["can_still_miss"], result["upcoming_lectures"]), (2, 2, 2))
        short = attendance.physics_allowance(lectures("present", "no_data_yet"), ["En az 7 derse katılım"], date(2026, 12, 1))
        self.assertEqual(short["risk"], "critical")
        self.assertEqual(attendance.physics_allowance(course, [], date(2026, 12, 1))["risk"], "unknown")

    def test_the_stricter_source_decides(self) -> None:
        physics = {"risk": "critical", "minimum_lectures": 7, "still_needed": 3, "present_lectures": 4,
                   "lectures_without_data_yet": 1}
        entry = attendance.course_entry({"dersAdiTR": "Fizik II"}, record(33, 33), grid(), physics, max_absence_ratio=0.3)
        self.assertEqual(entry["risk"], "critical")
        self.assertIn("en az 7", entry["summary"])


class WeekTests(unittest.TestCase):
    def test_items_are_sorted_and_a_failed_source_is_named(self) -> None:
        def broken():
            raise RuntimeError("kapalı")

        result = week.build_week({
            "ninova": lambda: week.deadline_items({"deadlines": [
                {"course": {"title": "Ders"}, "title": "Proje", "submission_end_iso": "2026-12-17T23:59:00+03:00"},
                {"course": {"title": "Ders"}, "title": "Geçmiş", "submission_end_iso": "2026-12-01T23:59:00+03:00"},
            ]}),
            "obs_exams": lambda: week.final_exam_items({"final_calendar": {"finalBilgiList": [
                {"dersAdiTR": "Ders", "baslangicTarihi": "2027-01-02T09:00:00", "bitisTarihi": "2027-01-02T11:00:00",
                 "finalMekanList": [{"binaAdiTR": "Bina", "binaAdiEN": "Building", "derslikAdi": "4104"}]}]}}),
            "physics": lambda: week.physics_quiz_items({"courses": [{"course": "FIZ 102E", "lectures": [
                {"date": "2026-12-16", "time": "14:30-17:29", "quiz": {"number": 7, "status": "no_data_yet"}},
                {"date": "2026-12-15", "time": "14:30-17:29", "quiz": {"number": 6, "status": "valid"}}]}]}),
            "moodle": broken,
        }, days=7, now=NOW)
        self.assertEqual([item["title"] for item in result["items"]], ["Kısa sınav 7", "Proje"])
        self.assertEqual([item["days_left"] for item in result["items"]], [2, 3])
        self.assertEqual(result["sources"]["moodle"], {"status": "error", "error": "kapalı"})
        self.assertEqual(result["next_exams_after_window"][0]["place"], "Bina 4104")

    def test_moodle_times_become_local(self) -> None:
        item = week.moodle_items({"events": [{"name": "Quiz", "due_timestamp": 1797260400}]})[0]
        self.assertTrue(item["starts_at"].endswith("+03:00"))
        self.assertIsNone(week.local_time("yarın"))

    def test_mail_selection(self) -> None:
        def pick(subject, sender="Hoca <hoca@itu.edu.tr>"):
            found = week.important_mail([{"uid": "1", "subject": subject, "from": sender}], ["Fizik II", "FIZ 102E"])
            return found[0]["reason"] if found else None

        self.assertEqual(pick("Vize sınavı hakkında"), "konu: sinav")
        self.assertEqual(pick("[Tumokul] FIZ102E sınav yerleri"), "ders: FIZ 102E")
        self.assertIsNone(pick("[Tumokul] Haftalık bülten ve ödev"))
        self.assertIsNone(pick("Assignment help", "Reklam <news@example.com>"))
        self.assertEqual(pick("Re: Staj", "Firma <ik@example.com>"), "yanıt")
        self.assertIsNone(pick("Yeni giriş", "noreply@itu.edu.tr"))

    def test_term_week(self) -> None:
        self.assertEqual(week.term_week(["2025-09-22", "2026-09-28"], date(2026, 12, 14)), 12)
        self.assertIsNone(week.term_week(["2027-02-01"], date(2026, 12, 14)))


class App(OverviewToolsMixin):
    def __init__(self) -> None:
        self.courses = [
            {"sinifId": 1, "crn": "10", "bransKodu": "FIZ", "dersKodu": "102E", "dersAdiTR": "Fizik II", "dersAdiEN": "Physics II"},
            {"sinifId": 2, "crn": "20", "bransKodu": "ING", "dersKodu": "201A", "dersAdiTR": "İngilizce", "dersAdiEN": "English"},
        ]
        self.obs = SimpleNamespace(
            resolve_semester=lambda _: {"akademikDonemId": 1},
            list_registered_courses=lambda _: {"kayitSinifResultList": self.courses},
            get_attendance=lambda class_id: record(24, 33) if class_id == 1 else record(33, 33),
        )
        pages = {
            "attendance": {"rules": ["At least 7"], "courses": [{"course": "FIZ 102E", "crn": "10", "lectures": []}]},
            "exam_hall": {"exams": []},
        }
        self.physics_pool = SimpleNamespace(get=pages.__getitem__)
        self.mail = object()

    def _today(self):
        return date(2026, 12, 14)

    def list_courses(self):
        return {"courses": [{"crn": "10", "url": "u10"}, {"crn": "20", "url": "u20"}]}

    def get_course_attendance(self, url):
        return grid()

    def get_upcoming_deadlines(self, days):
        return {"deadlines": []}

    def moodle_get_upcoming_events(self, days, limit):
        return {"events": []}

    def get_personal_exam_calendar(self):
        return {"final_calendar": {"finalBilgiList": [
            {"dersAdiTR": "Physics II", "dersKodu": "FIZ 102E", "baslangicTarihi": "2099-01-02T09:00:00"}]}}


class ToolTests(unittest.TestCase):
    def test_attendance_is_sorted_by_risk(self) -> None:
        result = App().get_attendance_overview()
        self.assertEqual([c["course"] for c in result["courses"]], ["Fizik II", "İngilizce"])
        self.assertEqual((result["at_risk_count"], result["term_week"], result["errors"]), (1, 12, []))
        with self.assertRaises(ValueError):
            App().get_attendance_overview(max_absence_ratio=30)

    def test_term_total_is_remembered_while_ninova_is_down(self) -> None:
        def down(*_args):
            raise RuntimeError("Synthetic outage")

        with tempfile.TemporaryDirectory() as folder:
            app = App()
            app.state_dir = Path(folder)
            app.list_courses = down
            unknown = app.get_attendance_overview()
            self.assertEqual({c["obs"]["risk"] for c in unknown["courses"]}, {"unknown"})
            self.assertEqual({c["obs"]["remaining_hours"] for c in unknown["courses"]}, {None})
            del app.list_courses
            app.get_attendance_overview()
            with patch.object(App, "_today", lambda _self: date(2026, 12, 17)):
                app.get_course_attendance = down
                result = app.get_attendance_overview()
                obs = result["courses"][0]["obs"]
                self.assertEqual((obs["allowed_hours"], obs["remaining_hours"], obs["risk"]), (12, 3, "warning"))
                self.assertEqual((obs["allowance_basis"], obs["term_hours_read_on"], obs["term_hours_age_days"]),
                                 ("remembered_term", "2026-12-14", 3))
                self.assertIn("2026-12-14", result["courses"][1]["summary"])
                # Another term with the same CRN does not inherit the total.
                app.obs.resolve_semester = lambda _: {"akademikDonemId": 2}
                other = app.get_attendance_overview()["courses"][0]["obs"]
                self.assertEqual(other["allowance_basis"], "unknown_term_total")

    def test_an_hours_rule_keeps_its_number_without_a_term_total(self) -> None:
        rule = CourseAttendanceRule(code="ZZT 1", max_absent_hours=12)
        result = attendance.obs_allowance(record(24, 33), None, 0.30, course_rule=rule)
        self.assertEqual((result["allowed_hours"], result["remaining_hours"]), (12, 3))

    def test_one_failing_class_does_not_hide_the_others(self) -> None:
        app = App()

        def fail(class_id):
            raise ObsError("yok")

        app.obs.get_attendance = fail
        result = app.get_attendance_overview()
        self.assertEqual({c["risk"] for c in result["courses"]} - {"critical"}, {"unknown"})
        self.assertEqual(len(result["errors"]), 2)

    def test_week_joins_everything_and_respects_the_mail_switch(self) -> None:
        found = {"messages": [{"uid": "5", "mailbox": "INBOX", "subject": "Physics II ödevi", "from": "a@itu.edu.tr"}],
                 "returned_count": 1, "matched_count": 1}
        with patch("ninova_mcp.mail_search.search", return_value=found):
            result = App().get_week_overview()
        self.assertEqual(result["next_exams_after_window"][0]["course"], "Fizik II")
        self.assertEqual(result["important_mail"][0]["uid"], "5")
        self.assertEqual(result["attendance_risks"][0]["course"], "Fizik II")
        self.assertTrue(all(source["status"] == "ok" for source in result["sources"].values()))
        with patch.dict(os.environ, {"NINOVA_DISABLED_TOOLSETS": "mail"}), patch("ninova_mcp.mail_search.search") as search:
            result = App().get_week_overview()
        search.assert_not_called()
        self.assertEqual(result["sources"]["mail"], {"status": "switched_off"})

    def test_week_overview_stays_off_the_remote_server(self) -> None:
        from ninova_mcp.tool_registry import REMOTE_TOOL_NAMES

        self.assertNotIn("get_week_overview", REMOTE_TOOL_NAMES)
        self.assertIn("get_attendance_overview", REMOTE_TOOL_NAMES)


if __name__ == "__main__":
    unittest.main()
