"""Per-course attendance rules, add/drop filtering, internship skip and physics authority."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ninova_mcp import attendance_overview as overview
from ninova_mcp.app_overview import OverviewToolsMixin
from ninova_mcp.attendance_rules import (
    AddDropEnd,
    AttendanceRulesFile,
    CourseAttendanceRule,
    add_drop_end_from_calendar,
    is_internship_course,
    load_attendance_rules,
)
from ninova_mcp.attendance_totals import TermTotals
from ninova_mcp.attendance_summary import session_marks, summarize_obs_attendance
from ninova_mcp.server import NinovaMcpApp

CALENDAR = {"events": [
    {"registration_kind": "add_drop", "end_date": "2026-10-09", "scope": "undergraduate"},
    {"registration_kind": "add_drop", "end_date": "2026-10-20", "scope": "graduate"},
    {"registration_kind": "add_drop", "end_date": "2027-02-26", "scope": "undergraduate"},
]}


def dated(*slots: tuple[str, bool | None], katilim: str | None = None) -> dict:
    record: dict = {"yoklamaHaftaListe": [
        {"haftaNo": index + 1, "yoklamaSaatListesi": [{"saatNo": 1, "katildiMi": flag, "tarih": f"{day}T00:00:00"}]}
        for index, (day, flag) in enumerate(slots)
    ]}
    if katilim:
        record["katilim"] = katilim
    return {"sinifOgrenciYoklama": record}


def rules_with(code: str, **limits) -> AttendanceRulesFile:
    return AttendanceRulesFile(courses={code: CourseAttendanceRule(code=code, **limits)})


class RulesFileTests(unittest.TestCase):
    def test_loads_per_course_limits_from_the_env_path(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "rules.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({
                    "default_max_absence_ratio": 0.25,
                    "ignore_before": "2026-09-20",
                    "courses": {
                        "ing 201a": {"max_absent_hours": 12},
                        "FIZ  102E": {"min_attended_sessions": "7", "ignore_weeks": [1, "2", "x"]},
                        "MAT 201E": {"max_absence_ratio": 4},
                    },
                }, handle)
            with patch.dict(os.environ, {"NINOVA_ATTENDANCE_RULES": path}):
                loaded = load_attendance_rules()
        self.assertEqual(loaded.default_max_absence_ratio, 0.25)
        self.assertEqual(loaded.ignore_before, date(2026, 9, 20))
        self.assertEqual(loaded.courses["ING 201A"].max_absent_hours, 12)
        self.assertEqual(loaded.courses["FIZ 102E"].min_attended_sessions, 7)
        self.assertEqual(loaded.courses["FIZ 102E"].ignore_weeks, (1, 2))
        # An impossible ratio is dropped, so the default applies.
        self.assertIsNone(loaded.courses["MAT 201E"].max_absence_ratio)

    def test_missing_or_broken_file_keeps_the_default(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(load_attendance_rules(folder).courses, {})
            with open(os.path.join(folder, "attendance-rules.json"), "w", encoding="utf-8") as handle:
                handle.write("{not json")
            with patch.dict(os.environ, {"NINOVA_ATTENDANCE_RULES": ""}):
                loaded = load_attendance_rules(folder)
        self.assertEqual(loaded.default_max_absence_ratio, 0.30)

    def test_sample_file_in_docs_loads(self) -> None:
        sample = os.path.join(os.path.dirname(__file__), "..", "docs", "attendance-rules.example.json")
        with patch.dict(os.environ, {"NINOVA_ATTENDANCE_RULES": sample}):
            loaded = load_attendance_rules()
        self.assertEqual(loaded.courses["FIZ 102E"].min_attended_sessions, 7)
        self.assertEqual(loaded.courses["ING 201A"].max_absent_hours, 12)


class LimitTests(unittest.TestCase):
    def test_hours_rule_replaces_the_ratio(self) -> None:
        payload = {"sinifOgrenciYoklama": {"katilim": "30 / 40", "yoklamaHaftaListe": [{}]}}
        course = {"bransKodu": "ING", "dersKodu": "201A"}
        summary = summarize_obs_attendance(payload, course=course, rules=rules_with("ING 201A", max_absent_hours=12))
        self.assertEqual((summary["max_absences_allowed"], summary["remaining_absences"]), (12, 2))
        self.assertEqual(summary["max_absent_hours"], 12)
        default = summarize_obs_attendance(payload, course=course)
        self.assertIsNone(default["max_absences_allowed"])  # 40 recorded hours are not the term

    def test_obs_tool_sizes_the_limit_from_the_remembered_term(self) -> None:
        row = {"sinifId": 5, "crn": "1", "bransKodu": "ZZT", "dersKodu": "322E", "dersAdiTR": "Sentetik", "kredi": 3}
        with tempfile.TemporaryDirectory() as folder:
            app = NinovaMcpApp.__new__(NinovaMcpApp)
            app.state_dir = folder
            app._obs = Mock()
            app._obs.resolve_semester.return_value = {"akademikDonemId": 7}
            app._obs.list_registered_courses.return_value = {"kayitSinifResultList": [row]}
            app._obs.get_attendance.return_value = {
                "sinifOgrenciYoklama": {"katilim": "24 / 33", "yoklamaHaftaListe": [{}]},
            }
            unknown = app.obs_get_attendance(course="ZZT 322E")["summary"]
            self.assertEqual((unknown["max_absences_allowed"], unknown["remaining_absences"], unknown["risk"]),
                             (None, None, "unknown"))
            self.assertEqual(unknown["allowance_basis"], "unknown_term_total")
            self.assertIn("hesaplanamadı", unknown["summary_tr"])
            totals = TermTotals(folder, date(2026, 12, 14))
            totals.remember({"akademikDonemId": 7, "crn": "1"}, 42, 3)
            totals.save()
            known = app.obs_get_attendance(course="ZZT 322E")["summary"]
            self.assertEqual((known["max_absences_allowed"], known["remaining_absences"], known["risk"]),
                             (12, 3, "warning"))
            self.assertEqual((known["allowance_basis"], known["term_hours"], known["term_hours_read_on"]),
                             ("remembered_term", 42, "2026-12-14"))

    def test_remaining_is_never_negative(self) -> None:
        payload = {"sinifOgrenciYoklama": {"katilim": "5 / 10", "yoklamaHaftaListe": [{}]}}
        summary = summarize_obs_attendance(
            payload, course={"bransKodu": "ZZT", "dersKodu": "1"}, rules=rules_with("ZZT 1", max_absent_hours=2),
        )
        self.assertEqual(summary["remaining_absences"], 0)
        self.assertTrue(summary["over_limit"])
        self.assertEqual(summary["absences_over_limit"], 3)
        obs = overview.obs_allowance(payload, None, 0.30, rules=rules_with("ZZT 1", max_absent_hours=2),
                                     course={"bransKodu": "ZZT", "dersKodu": "1"})
        self.assertEqual((obs["remaining_hours"], obs["hours_over_limit"], obs["risk"]), (0, 3, "critical"))

    def test_minimum_sessions_rule_does_not_claim_zero_left(self) -> None:
        payload = {"sinifOgrenciYoklama": {"katilim": "3 / 6", "yoklamaHaftaListe": [{}]}}
        course = {"bransKodu": "FIZ", "dersKodu": "102E"}
        rules = rules_with("FIZ 102E", min_attended_sessions=7)
        summary = summarize_obs_attendance(payload, course=course, rules=rules)
        self.assertIsNone(summary["remaining_absences"])
        self.assertEqual(summary["min_attended_sessions"], 7)
        obs = overview.obs_allowance(payload, None, 0.30, rules=rules, course=course)
        self.assertIsNone(obs["remaining_hours"])
        self.assertNotIn("Kalan hak 0", overview.describe("Fizik II", obs, None))


class AddDropTests(unittest.TestCase):
    def test_only_the_current_terms_period_counts(self) -> None:
        self.assertEqual(add_drop_end_from_calendar(CALENDAR, date(2026, 12, 20)), date(2026, 10, 9))
        self.assertEqual(add_drop_end_from_calendar(CALENDAR, date(2027, 4, 1)), date(2027, 2, 26))
        self.assertIsNone(add_drop_end_from_calendar(CALENDAR, date(2026, 9, 1)))

    def test_absences_in_the_period_are_not_counted(self) -> None:
        payload = dated(("2026-10-05", False), ("2026-10-09", False), ("2026-10-12", False), ("2026-10-19", True),
                        katilim="1 / 4")
        marks = session_marks(payload, ignore_before=date(2026, 10, 9))
        self.assertEqual((marks["absent_marks"], marks["ignored_add_drop_marks"]), (1, 2))
        summary = summarize_obs_attendance(payload, ignore_before=date(2026, 10, 9))
        self.assertEqual(summary["absent"], 1)
        self.assertEqual(summary["ignore_before"], "2026-10-09")
        self.assertEqual([s["status"] for s in summary["sessions"]],
                         ["ignored_add_drop", "ignored_add_drop", "absent", "present"])
        self.assertEqual(summary["sessions"][2]["date"], "2026-10-12")

    def test_rules_file_date_applies_without_a_calendar(self) -> None:
        payload = dated(("2026-10-05", False), ("2026-10-12", False))
        rules = AttendanceRulesFile(ignore_before=date(2026, 10, 6))
        self.assertEqual(summarize_obs_attendance(payload, rules=rules)["absent"], 1)

    def test_ignored_weeks(self) -> None:
        payload = dated(("2026-10-05", False), ("2026-10-12", False))
        summary = summarize_obs_attendance(payload, course={"bransKodu": "EHB", "dersKodu": "222E"},
                                           rules=rules_with("EHB 222E", ignore_weeks=(1,)))
        self.assertEqual(summary["absent"], 1)

    def test_calendar_is_read_once_and_failures_are_soft(self) -> None:
        client = Mock()
        client.get_academic_calendar.return_value = CALENDAR
        end = AddDropEnd(client, date(2026, 12, 20))
        self.assertEqual((end.get(), end.get()), (date(2026, 10, 9), date(2026, 10, 9)))
        client.get_academic_calendar.assert_called_once()
        client.get_academic_calendar.side_effect = OSError("down")
        broken = AddDropEnd(client, date(2026, 12, 20))
        self.assertIsNone(broken.get())
        self.assertEqual(broken.describe()["error"], "down")
        self.assertIsNone(AddDropEnd(None, date(2026, 12, 20)).get())


class NotEnteredTests(unittest.TestCase):
    def test_a_slot_without_a_mark_is_not_an_absence(self) -> None:
        payload = dated(("2026-10-12", False), ("2026-10-19", None), ("2026-10-26", True))
        summary = summarize_obs_attendance(payload)
        self.assertEqual(summary["absent"], 1)
        self.assertEqual(summary["sessions"][1], {"date": "2026-10-19", "week": 2, "hour": 1, "status": "not_entered"})


class InternshipTests(unittest.TestCase):
    def test_detection(self) -> None:
        self.assertTrue(is_internship_course({"bransKodu": "CEN", "dersKodu": "500"}))
        self.assertTrue(is_internship_course({"bransKodu": "ZZT", "dersKodu": "301", "dersAdiTR": "Yaz Stajı"}))
        empty = {"resultCode": "SCCSinifOgrenciYoklamaYok", "sinifOgrenciYoklama": None}
        self.assertTrue(is_internship_course({"bransKodu": "ZZT", "dersKodu": "390", "kredi": 0},
                                             attendance_payload=empty))
        self.assertFalse(is_internship_course({"bransKodu": "BLG", "dersKodu": "501E", "kredi": 3}))
        self.assertFalse(is_internship_course({"bransKodu": "MAT", "dersKodu": "201E", "kredi": 4},
                                              attendance_payload=empty))

    def test_overview_lists_it_as_skipped_without_a_warning(self) -> None:
        class App(OverviewToolsMixin):
            def __init__(self) -> None:
                self.courses = [
                    {"sinifId": 9, "crn": "77", "bransKodu": "CEN", "dersKodu": "500", "dersAdiTR": "Staj", "kredi": 0},
                ]
                self.obs = SimpleNamespace(
                    resolve_semester=lambda _: {"akademikDonemId": 1},
                    list_registered_courses=lambda _: {"kayitSinifResultList": self.courses},
                    get_attendance=lambda _: {"resultCode": "SCCSinifOgrenciYoklamaYok", "sinifOgrenciYoklama": None},
                )
                self.physics_pool = SimpleNamespace(get=lambda _: {})

            def _today(self) -> date:
                return date(2026, 12, 1)

            def list_courses(self) -> dict:
                return {"courses": []}

            def get_course_attendance(self, url: str) -> dict:
                return {}

        result = App().get_attendance_overview()
        entry = result["courses"][0]
        self.assertEqual(entry["skipped"], "internship")
        self.assertNotIn("obs", entry)
        self.assertEqual((result["errors"], result["at_risk_count"]), ([], 0))

    def test_obs_tool_skips_the_summary(self) -> None:
        row = {"sinifId": 5, "crn": "1", "bransKodu": "CEN", "dersKodu": "500", "dersAdiTR": "Staj", "kredi": 0}
        app = NinovaMcpApp.__new__(NinovaMcpApp)
        app._obs = Mock()
        app._obs.resolve_semester.return_value = {"akademikDonemId": 7, "akademikDonemKodu": "203110"}
        app._obs.list_registered_courses.return_value = {"kayitSinifResultList": [row]}
        app._obs.get_attendance.return_value = {"resultCode": "SCCSinifOgrenciYoklamaYok", "sinifOgrenciYoklama": None}
        summary = app.obs_get_attendance(course="CEN 500")["summary"]
        self.assertEqual((summary["status"], summary["skipped"]), ("skipped", "internship"))


class PhysicsAuthorityTests(unittest.TestCase):
    def test_pool_record_decides_for_physics(self) -> None:
        physics = {"status": "ok", "minimum_lectures": 7, "still_needed": 0, "present_lectures": 8,
                   "missed_lectures": 1, "lectures_without_data_yet": 2, "can_still_miss": 2, "risk": "ok",
                   "sessions": [{"date": "2026-10-10", "status": "present"}]}
        # OBS alone would say the limit is used up.
        payload = {"sinifOgrenciYoklama": {"katilim": "2 / 6", "yoklamaHaftaListe": [{}]}}
        entry = overview.course_entry(
            {"dersAdiTR": "Fizik II", "bransKodu": "FIZ", "dersKodu": "102E"}, payload,
            {"weeks": [{"sessions": [{"absent_count": 1}]}] * 6}, physics,
            max_absence_ratio=0.3,
        )
        self.assertEqual(entry["obs"]["risk"], "critical")
        self.assertEqual((entry["attendance_source"], entry["risk"], entry["remaining_absences"]),
                         ("physics_pool", "ok", 2))
        self.assertIn("en az 7 ders şartı sağlandı", entry["summary"])
        self.assertNotIn("saat devamsızlık", entry["summary"])

    def test_obs_is_used_without_a_pool_record(self) -> None:
        payload = {"sinifOgrenciYoklama": {"katilim": "8 / 10", "yoklamaHaftaListe": [{}]}}
        entry = overview.course_entry({"dersAdiTR": "Fizik II", "bransKodu": "FIZ", "dersKodu": "102E"},
                                      payload, None, None)
        self.assertEqual(entry["attendance_source"], "obs")
        self.assertEqual(entry["remaining_absences"], entry["obs"]["remaining_hours"])


if __name__ == "__main__":
    unittest.main()
