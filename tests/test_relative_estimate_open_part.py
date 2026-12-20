"""Course mode of estimate_relative_grade: the open part is estimated from exam-like components."""

from __future__ import annotations

import unittest

from ninova_mcp import grades_overview as go
from ninova_mcp.app import NinovaMcpApp

# Live shape of Algoritma Analizi II: no criteria on Ninova, two graded items, 60 points open.
LIVE = [
    {"title": "Midterm", "kind": "midterm", "weight": 30.0, "status": "graded", "score": 47.0,
     "class_mean": 72.98, "std_dev": 17.95},
    {"title": "Proje1", "kind": "project", "weight": 10.0, "status": "graded", "score": 99.0,
     "class_mean": 99.39, "std_dev": 1.81},
]


class OpenPartTests(unittest.TestCase):
    def test_easy_project_does_not_inflate_the_open_exams(self) -> None:
        stats = go.class_total_statistics(LIVE, 100.0)
        self.assertEqual(stats["method"], "exam_components_for_open_part")
        self.assertEqual(stats["exam_components"], ["Midterm"])
        # 30*72.98 + 10*99.39 + 60*72.98, over 100.
        self.assertEqual(stats["class_mean"], 75.62)
        self.assertEqual(stats["class_std_dev"], 16.34)
        self.assertEqual(stats["alternative_class_mean"], 79.58)
        self.assertEqual(stats["class_mean_margin"], 5.0)
        self.assertEqual((stats["class_mean_low"], stats["class_mean_high"]), (70.62, 80.62))
        self.assertIn("exam-like", stats["assumption"])
        self.assertEqual(stats["open_part"][0]["based_on"], "exam_components")

    def test_wide_spread_becomes_the_margin(self) -> None:
        stats = go.class_total_statistics([
            {"title": "Vize", "weight": 30.0, "class_mean": 50.0, "std_dev": 15.0},
            {"title": "Proje 1", "weight": 30.0, "class_mean": 98.0, "std_dev": 2.0},
        ], 100.0)
        self.assertEqual(stats["class_mean"], 64.4)  # (1500 + 2940 + 40*50) / 100
        self.assertEqual(stats["alternative_class_mean"], 74.0)
        self.assertEqual(stats["class_mean_margin"], 9.6)

    def test_open_project_with_known_weight_uses_its_kind(self) -> None:
        stats = go.class_total_statistics([
            {"title": "Vize", "weight": 30.0, "class_mean": 60.0, "std_dev": 10.0},
            {"title": "Proje 1", "weight": 10.0, "class_mean": 90.0, "std_dev": 5.0},
            {"title": "Proje 2", "weight": 10.0, "class_mean": None, "std_dev": None},
            {"title": "Final", "weight": 50.0, "class_mean": None, "std_dev": None},
        ])
        parts = {part["title"]: part for part in stats["open_part"]}
        self.assertEqual(parts["Proje 2"]["based_on"], "same_kind_components")
        self.assertEqual(parts["Proje 2"]["assumed_class_mean"], 90.0)
        self.assertEqual(parts["Final"]["based_on"], "exam_components")
        self.assertEqual(stats["class_mean"], 66.0)  # (1800 + 900 + 900 + 3000) / 100

    def test_without_exams_every_component_is_the_only_source(self) -> None:
        stats = go.class_total_statistics([
            {"title": "Odev 1", "weight": 20.0, "class_mean": 80.0, "std_dev": 10.0},
        ], 100.0)
        self.assertEqual(stats["method"], "all_components_for_open_part")
        self.assertEqual(stats["class_mean"], stats["alternative_class_mean"])
        self.assertEqual(stats["class_mean_margin"], 5.0)

    def test_nothing_open_has_no_range(self) -> None:
        stats = go.class_total_statistics(LIVE)
        self.assertEqual(stats["method"], "graded_components_only")
        self.assertNotIn("class_mean_low", stats)


class CourseModeRangeTests(unittest.TestCase):
    def _app(self, weights_source: str = "graded_items") -> NinovaMcpApp:
        app = NinovaMcpApp.__new__(NinovaMcpApp)
        summary = {"weight_total": 100.0, "graded_weight": 40.0, "open_weight": 60.0,
                   "points_so_far": 24.0, "average_of_graded": 60.0}
        entry = {"code": "BLG 336E", "name": "Algoritma Analizi II", "crn": "1", "weights_source": weights_source,
                 "components": [dict(c) for c in LIVE], "summary": summary, "errors": []}
        app.get_grades_overview = lambda course=None: {"courses": [entry], "errors": []}  # type: ignore[method-assign]
        return app

    def test_needed_scores_come_with_a_range_and_a_turkish_note(self) -> None:
        result = self._app().estimate_relative_grade(course="Algoritma")
        rows = {row["letter"]: row for row in result["final_needed"]}
        cc = rows["CC"]["method_2"]
        self.assertEqual(cc["score_needed"], 86.03)  # (75.62 - 24) / 60 * 100
        self.assertEqual((cc["score_needed_low"], cc["score_needed_high"]), (77.7, 94.37))
        self.assertEqual(rows["BB"]["method_2"]["status"], "not_reachable")
        self.assertEqual(result["class_statistics"]["method"], "exam_components_for_open_part")
        note = result["note_tr"]
        self.assertIn("tahmin", note)
        self.assertIn("Midterm", note)
        self.assertIn("ağırlıkları bilinmiyor", note)

    def test_given_statistics_get_no_range(self) -> None:
        result = self._app().estimate_relative_grade(course="Algoritma", class_mean=60.0, class_std_dev=10.0)
        cc = next(row for row in result["final_needed"] if row["letter"] == "CC")["method_2"]
        self.assertNotIn("score_needed_low", cc)
        self.assertEqual(result["class_statistics"]["source"], "arguments")
        self.assertNotIn("ağırlıkları bilinmiyor", result["note_tr"])


if __name__ == "__main__":
    unittest.main()
