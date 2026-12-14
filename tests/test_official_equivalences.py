"""The official OBS equivalence table inside the GPA simulation and the course plan."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from ninova_mcp.app_planning import match_courses_in_progress
from ninova_mcp.gpa_simulation import _read_registered, simulate_cumulative_gpa
from ninova_mcp.official_equivalences import OfficialEquivalences, load_student_table

from test_cumulative_gpa_simulation import (
    BASE_REGISTERED,
    BASE_STATUS,
    TERM,
    base_graduation,
    course,
    registered_row,
    unused,
)


def table(*groups: tuple[str, ...]) -> OfficialEquivalences:
    return OfficialEquivalences(lambda: {"plan": {"name": "Plan"}, "equivalences": [
        {"code": first, "equivalents": [{"code": code} for code in rest]} for first, *rest in groups
    ]})


class TableTests(unittest.TestCase):
    def test_codes_of_one_row_are_the_same_course(self) -> None:
        official = table(("ABC 201", "XYZ 301E", "QRS 5012"))
        self.assertEqual(official.status, "not_needed")
        self.assertTrue(official.same("ABC 201E", "XYZ 301"))
        self.assertTrue(official.same("XYZ 301", "QRS 5012"))
        self.assertFalse(official.same("ABC 201", "ABC 202"))
        self.assertFalse(official.same("", "ABC 201"))
        self.assertEqual(official.report(), {"status": "read", "plan": "Plan"})

    def test_failure_is_remembered_and_never_raised(self) -> None:
        calls = []

        def load():
            calls.append(1)
            raise OSError("down")

        official = OfficialEquivalences(load)
        self.assertFalse(official.same("ABC 201", "XYZ 301"))
        self.assertFalse(official.same("ABC 201", "XYZ 301"))
        self.assertEqual((official.status, len(calls)), ("unavailable", 1))

    def test_table_of_the_current_program_is_loaded(self) -> None:
        obs = SimpleNamespace(default_program_id=lambda: 2, list_programs=lambda: {"ogrenciProgramBilgiListesi": [
            {"ogrenciProgramId": 1, "programAdi": "Eski"}, {"ogrenciProgramId": 2, "programAdi": "Yeni"}]})
        asked = []
        public = SimpleNamespace(get_equivalences=lambda name: asked.append(name) or {"equivalences": []})
        load_student_table(obs, lambda: public)
        self.assertEqual(asked, ["Yeni"])


class SimulationTests(unittest.TestCase):
    def setUp(self) -> None:
        # A failed course that is now taken under a new code, a new name and other credits.
        self.graduation = base_graduation()
        self.graduation["mezuniyetimeNeKaldiBilgi"]["unusedSinifOgrenciList"].append(
            unused("OLD 301", "Sprocket Design", 4, "FF", "202510"))
        self.registered = {"statusCode": 0, "kayitSinifResultList": [
            registered_row("NEW", "301E", "31003", "Advanced Doohickeys")]}

    def run_with(self, official):
        return simulate_cumulative_gpa(
            self.graduation, BASE_STATUS, self.registered, term_code=TERM, default_grade="BB", official=official,
        )

    def test_table_finds_a_retake_that_name_and_credit_miss(self) -> None:
        before = course(self.run_with(None), "NEW 301E")
        self.assertEqual(before["effect"], "new")
        result = self.run_with(table(("NEW 301", "OLD 301")))
        self.assertIn("replaces OLD 301 FF", course(result, "NEW 301E")["effect"])
        self.assertEqual(result["equivalences"][-1]["basis"], "official_obs_table")

    def test_an_unreadable_table_changes_nothing(self) -> None:
        def down():
            raise OSError

        self.assertEqual(self.run_with(OfficialEquivalences(down))["projected"], self.run_with(None)["projected"])

    def test_past_pairs_say_whether_the_table_lists_them(self) -> None:
        for other, listed in (("XYZ 105", True), ("ABC 999", False)):
            pairs = simulate_cumulative_gpa(
                base_graduation(), BASE_STATUS, BASE_REGISTERED, term_code=TERM, official=table(("QRS 105", other)),
            )["equivalences"]
            self.assertIs(pairs[0]["in_official_table"], listed)


class PlanTests(unittest.TestCase):
    REMAINING = [{"course_code": "OLD 301", "course_name": "Sprocket Design", "credit": 4}]
    REGISTERED = _read_registered({"kayitSinifResultList": [registered_row("NEW", "301E", "1", "Advanced Doohickeys")]})

    def test_remaining_course_taken_under_another_code(self) -> None:
        matches, others = match_courses_in_progress(self.REMAINING, self.REGISTERED, table(("OLD 301", "NEW 301")))
        self.assertEqual((matches[0]["matched_by"], matches[0]["registered_as"]), ("official_obs_table", "NEW 301E"))
        self.assertEqual(others, [])
        self.assertEqual(match_courses_in_progress(self.REMAINING, self.REGISTERED)[0], {})

    def test_two_candidates_are_not_guessed(self) -> None:
        remaining = self.REMAINING + [{"course_code": "OLD 302", "course_name": "X", "credit": 4}]
        matches, _ = match_courses_in_progress(remaining, self.REGISTERED, table(("NEW 301", "OLD 301", "OLD 302")))
        self.assertEqual(matches, {})


if __name__ == "__main__":
    unittest.main()
