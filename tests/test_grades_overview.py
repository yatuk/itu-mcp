"""get_grades_overview and the course mode of estimate_relative_grade, with invented pages and no network."""

from __future__ import annotations

import unittest
from unittest.mock import Mock

from ninova_mcp import grades_overview as go
from ninova_mcp.relative_grading import (
    estimate_method1,
    estimate_method2,
    final_needed_table,
    t_score,
    total_needed_method1,
    total_needed_method2,
)
from ninova_mcp.server import NinovaMcpApp

BASE = "https://ninova.itu.edu.tr"
ZZT_URL = BASE + "/Sinif/7.1"
FIZ_URL = BASE + "/Sinif/8.1"

GRADES_WITH_COLUMNS = """
<html><body><table>
  <tr><th>Sentetik Ogrenci</th><th>Not</th><th>Ağırlık</th><th>Sınıf Ortalaması</th><th>Standart Sapma</th><th>Sıra</th></tr>
  <tr><td>Vize 1</td><td>80,00</td><td>%30</td><td>60,00</td><td>10,00</td><td>5/40</td></tr>
  <tr><td>Proje 1</td><td>90</td><td>%10</td><td>70</td><td>20</td><td></td></tr>
  <tr><td>Proje 2</td><td></td><td></td><td></td><td></td><td></td></tr>
  <tr><td>Bonus Etkinlik</td><td>-</td><td></td><td></td><td></td><td></td></tr>
  <tr><td>Ağırlıklı Ortalamanız</td><td>28,00</td></tr>
</table></body></html>
"""

GRADES_WITH_TEXT = """
<table><tr><th>Sentetik Ogrenci</th><th>Not</th><th>Açıklama</th></tr>
  <tr><td>Midterm</td><td>55</td><td>Sınıf ortalaması: 50,5 Standart sapma: 9,5 Sıralama: 12/80</td></tr>
  <tr><td>Quiz 1</td><td>10</td><td>Iyi</td></tr>
</table>
"""

COURSE_INFO = """
<html><body>
<table><tr><td>ZZT 322E</td><td>Synthetic Architecture</td></tr></table>
<table>
  <tr><th>Değerlendirme Kriterleri</th><th>Adet</th><th>Katkı Payı (%)</th></tr>
  <tr><td>Vize</td><td>1</td><td>30</td></tr>
  <tr><td>Proje 1</td><td>1</td><td>10</td></tr>
  <tr><td>Proje 2</td><td>1</td><td>10</td></tr>
  <tr><td>Proje 3</td><td>1</td><td>10</td></tr>
  <tr><td>Final</td><td>1</td><td>40</td></tr>
  <tr><td>Toplam</td><td></td><td>100</td></tr>
</table>
</body></html>
"""

COURSE_INFO_INLINE = (
    "<table><tr><td>Dönem</td><td>2030-2031 Güz</td></tr>"
    "<tr><td>Değerlendirme Kriterleri</td><td>Vize 1 %25, Vize 2 %25, Final %50</td></tr></table>"
)


def lecture(number: int, status: str, grade: float | None = None) -> dict:
    return {"lecture": number, "attendance": "present", "quiz": {"number": number, "status": status, "grade": grade}}


PHYSICS_ATTENDANCE = {"courses": [{
    "course": "FIZ 102E", "crn": "20001",
    "lectures": [
        lecture(1, "valid", 1.0), lecture(2, "valid", 0.5), lecture(3, "invalid_or_not_attended"),
        lecture(4, "valid", 1.0), lecture(5, "valid", 0.75), lecture(6, "valid", 1.0),
        lecture(7, "valid", 0.25), lecture(8, "valid", 1.0),
    ],
}], "rules": []}
PHYSICS_RESULTS = {"results": [
    {"course": "FIZ 102E", "crn": "20001", "exam": "Midterm Exam", "score": 72.0},
    {"course": "FIZ 101E", "crn": "19999", "exam": "Midterm Exam", "score": 10.0},
]}


class FakeClient:
    base_url = BASE

    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages

    def get_html(self, url: str) -> tuple[str, Mock]:
        if url not in self.pages:
            from ninova_mcp.client import NinovaError

            raise NinovaError(f"Synthetic missing page: {url}")
        return self.pages[url], Mock(url=url)


def make_app(pages: dict[str, str], *, midterms: dict | None = None, assignments: list[str] | None = None) -> NinovaMcpApp:
    app = NinovaMcpApp.__new__(NinovaMcpApp)
    app._client = FakeClient(pages)
    courses = [
        {"code": "ZZT 322E", "title": "Sentetik Mimari", "url": ZZT_URL, "crn": "10001"},
        {"code": "FIZ 102E", "title": "Physics II", "url": FIZ_URL, "crn": "20001"},
    ]
    app.list_courses = Mock(return_value={"courses": courses})
    app.get_course_assignments = Mock(return_value={"assignments": [{"title": t} for t in assignments or []]})
    obs = Mock()
    obs.resolve_semester.return_value = {"akademikDonemId": 11}
    obs.list_registered_courses.return_value = {"statusCode": 0, "kayitSinifResultList": [
        {"sinifId": 501, "crn": "10001", "bransKodu": "ZZT", "dersKodu": "322E", "dersAdiTR": "Sentetik Mimari"},
        {"sinifId": 502, "crn": "20001", "bransKodu": "FIZ", "dersKodu": "102E", "dersAdiTR": "Fizik II"},
    ]}
    obs.get_midterm_grades.side_effect = lambda sid: midterms.get(sid, {"statusCode": 0, "sinifDonemIciNotListesi": []}) \
        if midterms else {"statusCode": 0, "sinifDonemIciNotListesi": []}
    app._obs = obs
    pool = Mock()
    pool.get.side_effect = lambda section: {"attendance": PHYSICS_ATTENDANCE, "exam_results": PHYSICS_RESULTS}[section]
    app._physics_pool = pool
    return app


class NinovaRowTests(unittest.TestCase):
    def test_statistic_columns_are_read_by_header(self) -> None:
        stats = go.ninova_statistics(GRADES_WITH_COLUMNS)
        self.assertEqual(stats["Vize 1"], {"weight": 30.0, "class_mean": 60.0, "std_dev": 10.0, "rank": 5, "class_size": 40})
        self.assertNotIn("Proje 2", stats)

    def test_labelled_values_in_the_description_are_read(self) -> None:
        stats = go.ninova_statistics(GRADES_WITH_TEXT)
        self.assertEqual(stats["Midterm"], {"class_mean": 50.5, "std_dev": 9.5, "rank": 12, "class_size": 80})
        self.assertNotIn("Quiz 1", stats)

    def test_rows_carry_z_score_only_with_mean_and_deviation(self) -> None:
        from ninova_mcp.parsing_course import extract_gradebook

        html = GRADES_WITH_COLUMNS
        rows = go.ninova_rows(extract_gradebook(html, ZZT_URL + "/Notlar", BASE), go.ninova_statistics(html))
        by_title = {row["title"]: row for row in rows}
        self.assertEqual(by_title["Vize 1"]["z_score"], 2.0)
        self.assertEqual(by_title["Vize 1"]["source"], "ninova")
        self.assertIsNone(by_title["Proje 2"]["score"])
        self.assertIsNone(by_title["Proje 2"]["z_score"])
        self.assertEqual(by_title["Proje 2"]["status"], "not_graded_yet")


class ObsRowTests(unittest.TestCase):
    def test_only_notu_is_known_and_nothing_is_invented(self) -> None:
        rows = go.obs_rows({"statusCode": 0, "sinifDonemIciNotListesi": [{"notu": 80}]})
        self.assertEqual(rows[0]["score"], 80.0)
        self.assertEqual(rows[0]["title"], "OBS grade 1")
        for key in ("weight", "class_mean", "std_dev", "rank", "z_score"):
            self.assertIsNone(rows[0][key])

    def test_named_fields_are_found_by_their_words(self) -> None:
        rows = go.obs_rows({"statusCode": 0, "sinifDonemIciNotListesi": [
            {"degerlendirmeOlcutuAdi": "Vize 1", "notu": "75,5", "yuzdesi": 30, "sinifOrtalamasi": 60.5},
        ]})
        self.assertEqual((rows[0]["title"], rows[0]["score"], rows[0]["weight"], rows[0]["class_mean"]),
                         ("Vize 1", 75.5, 30.0, 60.5))

    def test_unknown_payload_gives_no_rows(self) -> None:
        self.assertEqual(go.obs_rows(None), [])
        self.assertEqual(go.obs_rows({"statusCode": 0}), [])


class QuizRuleTests(unittest.TestCase):
    def test_physics_two_counts_the_best_seven_of_eight(self) -> None:
        quiz = go.quiz_component(PHYSICS_ATTENDANCE["courses"][0], go.BEST_QUIZ_COUNTS["FIZ 102"])
        # Grades 1, .5, 0, 1, .75, 1, .25, 1: the 0 is dropped.
        self.assertEqual(quiz["dropped"], [0.0])
        self.assertEqual(quiz["score"], round(5.5 / 7 * 100, 2))
        self.assertEqual(quiz["rule"], {"best_of": 7, "quiz_count": 8})
        self.assertTrue(quiz["complete"])

    def test_without_a_rule_every_quiz_counts_and_pending_ones_are_left_out(self) -> None:
        course = {"lectures": [lecture(1, "valid", 1.0), lecture(2, "invalid_or_not_attended"), lecture(3, "no_data_yet")]}
        quiz = go.quiz_component(course, None)
        self.assertEqual((quiz["score"], quiz["quizzes_counted"], quiz["complete"]), (50.0, 2, False))
        self.assertIsNone(quiz["rule"])

    def test_the_default_rule_is_only_for_physics_two(self) -> None:
        self.assertEqual(go.BEST_QUIZ_COUNTS, {"FIZ 102": 7})

    def test_pool_rows_are_matched_by_crn_and_carry_no_class_statistics(self) -> None:
        rows, quiz = go.pool_rows(PHYSICS_ATTENDANCE, PHYSICS_RESULTS, crn="20001", code="FIZ 102E",
                                  counts=go.BEST_QUIZ_COUNTS)
        self.assertEqual([row["title"] for row in rows], ["Midterm Exam", "Quizzes"])
        self.assertTrue(all(row["source"] == "physics_pool" for row in rows))
        self.assertIsNone(rows[0]["class_mean"])
        self.assertEqual(quiz["rule"]["best_of"], 7)


class CriteriaTests(unittest.TestCase):
    def test_evaluation_table_gives_every_criterion_and_skips_the_total(self) -> None:
        criteria = go.criteria_from_course_info(COURSE_INFO)
        self.assertEqual([(c["title"], c["weight"]) for c in criteria],
                         [("Vize", 30.0), ("Proje 1", 10.0), ("Proje 2", 10.0), ("Proje 3", 10.0), ("Final", 40.0)])

    def test_criteria_written_in_one_cell(self) -> None:
        criteria = go.criteria_from_course_info(COURSE_INFO_INLINE)
        self.assertEqual([(c["title"], c["weight"]) for c in criteria],
                         [("Vize 1", 25.0), ("Vize 2", 25.0), ("Final", 50.0)])

    def test_a_page_without_criteria_gives_none(self) -> None:
        self.assertEqual(go.criteria_from_course_info("<table><tr><td>Dönem</td><td>Güz</td></tr></table>"), [])

    def test_components_list_open_items_with_their_weight(self) -> None:
        rows = [
            go._row("Vize 1", "ninova", 80.0, class_mean=60.0, std_dev=10.0),
            go._row("Proje 1", "ninova", 90.0, class_mean=70.0, std_dev=20.0),
            go._row("Proje 2", "ninova", None),
        ]
        components, source = go.build_components(go.criteria_from_course_info(COURSE_INFO), rows)
        self.assertEqual(source, "ninova_course_info")
        status = {c["title"]: c["status"] for c in components}
        self.assertEqual(status, {"Vize": "graded", "Proje 1": "graded", "Proje 2": "not_graded_yet",
                                  "Proje 3": "not_graded_yet", "Final": "not_graded_yet"})
        totals = go.summary(components)
        self.assertEqual(totals, {"weight_total": 100.0, "graded_weight": 40.0, "open_weight": 60.0,
                                  "points_so_far": 33.0, "average_of_graded": 82.5})

    def test_without_criteria_only_weighted_graded_items_are_components(self) -> None:
        rows = [go._row("Vize 1", "obs", 80.0, weight=30.0), go._row("Quiz", "obs", 50.0)]
        components, source = go.build_components([], rows)
        self.assertEqual((source, [c["title"] for c in components]), ("graded_items", ["Vize 1"]))
        self.assertEqual(go.build_components([], [])[1], None)

    def test_rows_without_score_or_assignment_are_upcoming(self) -> None:
        rows = [go._row("Proje 2", "ninova", None), go._row("Odev 1", "ninova", None), go._row("Vize", "ninova", 70.0)]
        go.mark_upcoming(rows, ["Ödev 1"])
        self.assertTrue(rows[0]["upcoming_assessment"])
        self.assertEqual(rows[1]["matching_assignment"], "Ödev 1")
        self.assertNotIn("upcoming_assessment", rows[1])
        self.assertNotIn("upcoming_assessment", rows[2])

    def test_class_total_statistics_are_weighted_and_labelled_as_an_estimate(self) -> None:
        stats = go.class_total_statistics([
            {"title": "Vize", "weight": 30.0, "class_mean": 60.0, "std_dev": 10.0},
            {"title": "Proje 1", "weight": 10.0, "class_mean": 70.0, "std_dev": 20.0},
            {"title": "Final", "weight": 40.0, "class_mean": None, "std_dev": None},
        ])
        # The open Final takes the exam-like Vize (60, 10), not the project: (30*60+10*70+40*60)/80.
        self.assertEqual((stats["class_mean"], stats["class_std_dev"]), (61.25, 11.25))
        self.assertIn("assumed", stats["assumption"])
        self.assertIsNone(go.class_total_statistics([{"title": "x", "weight": 10, "class_mean": None, "std_dev": None}]))


class FinalNeededTableTests(unittest.TestCase):
    def test_bounds_are_the_inverse_of_the_existing_methods(self) -> None:
        mean, std = 62.5, 12.5
        for letter in ("DD", "DC", "CC", "CB", "BB", "BA", "AA"):
            bound2 = total_needed_method2(letter, mean, std)
            self.assertEqual(estimate_method2(bound2, mean, std)["harf_notu"].rstrip("+"), letter)
            bound1 = total_needed_method1(letter, mean, std)
            self.assertEqual(estimate_method1(t_score(bound1, mean, std), mean)["harf_notu"].rstrip("+"), letter)

    def test_needed_score_and_status(self) -> None:
        table = final_needed_table(points_so_far=33.0, open_weight=60.0, weight_total=100.0,
                                   class_mean=62.5, class_std_dev=12.5)
        rows = {row["letter"]: row for row in table["rows"]}
        self.assertEqual(list(rows), ["DD", "DC", "CC", "CB", "BB", "BA", "AA"])
        # Method 2, CC: total 62.5 -> (62.5 - 33) / 60 * 100.
        self.assertEqual(rows["CC"]["method_2"], {"total_needed": 62.5, "score_needed": 49.17, "status": "reachable"})
        # AA needs 87.5 in total, i.e. 90.83 on the rest.
        self.assertEqual(rows["AA"]["method_2"]["score_needed"], 90.83)
        self.assertEqual(table["class_level_method_1"], "Pekiyi")
        secured = final_needed_table(points_so_far=59.0, open_weight=10.0, weight_total=100.0,
                                     class_mean=50.0, class_std_dev=10.0)
        self.assertEqual(secured["rows"][0]["method_2"]["status"], "already_secured")
        self.assertEqual(secured["rows"][-1]["method_2"]["status"], "not_reachable")

    def test_degenerate_inputs_are_refused(self) -> None:
        with self.assertRaises(ValueError):
            final_needed_table(points_so_far=10, open_weight=0, weight_total=100, class_mean=50, class_std_dev=10)
        with self.assertRaises(ValueError):
            final_needed_table(points_so_far=10, open_weight=50, weight_total=100, class_mean=50, class_std_dev=0)


PAGES = {
    ZZT_URL + "/Notlar": GRADES_WITH_COLUMNS,
    ZZT_URL + "/SinifBilgileri": COURSE_INFO,
    FIZ_URL + "/Notlar": "<table><tr><th>Ogrenci</th><th>Not</th></tr></table>",
    FIZ_URL + "/SinifBilgileri": COURSE_INFO_INLINE,
}


class GradesOverviewToolTests(unittest.TestCase):
    def test_one_course_joins_ninova_obs_and_course_info(self) -> None:
        app = make_app(PAGES, midterms={501: {"statusCode": 0, "sinifDonemIciNotListesi": [{"notu": 80}]}})
        result = app.get_grades_overview(course="ZZT 322E")
        self.assertEqual(result["course_count"], 1)
        entry = result["courses"][0]
        self.assertEqual((entry["code"], entry["crn"], entry["obs_class_id"]), ("ZZT 322E", "10001", 501))
        self.assertEqual({row["source"] for row in entry["assessments"]}, {"ninova", "obs"})
        self.assertEqual(entry["weights_source"], "ninova_course_info")
        self.assertEqual(entry["summary"]["open_weight"], 60.0)
        upcoming = [row["title"] for row in entry["assessments"] if row.get("upcoming_assessment")]
        self.assertEqual(upcoming, ["Proje 2", "Bonus Etkinlik"])
        app._physics_pool.get.assert_not_called()
        self.assertTrue(result["untrusted_external_content"])

    def test_physics_adds_pool_exams_and_the_quiz_component(self) -> None:
        app = make_app(PAGES)
        entry = app.get_grades_overview(course="FIZ 102E")["courses"][0]
        pool = [row for row in entry["assessments"] if row["source"] == "physics_pool"]
        self.assertEqual([row["title"] for row in pool], ["Midterm Exam", "Quizzes"])
        self.assertEqual(entry["quiz_component"]["rule"], {"best_of": 7, "quiz_count": 8})
        self.assertNotIn("exam_results", entry)
        vize1 = next(c for c in entry["components"] if c["title"] == "Vize 1")
        self.assertEqual((vize1["status"], vize1["score"]), ("graded", 72.0))

    def test_every_course_and_a_failed_source_is_named(self) -> None:
        app = make_app(PAGES)
        app._physics_pool.get.side_effect = __import__("ninova_mcp.pool_account", fromlist=["x"]).PoolAccountError("down")
        result = app.get_grades_overview()
        self.assertEqual([entry["code"] for entry in result["courses"]], ["ZZT 322E", "FIZ 102E"])
        self.assertEqual(result["courses"][1]["errors"][0]["source"], "physics_pool")


class EstimateCourseModeTests(unittest.TestCase):
    def test_course_mode_fills_everything_and_returns_the_table(self) -> None:
        app = make_app(PAGES)
        result = app.estimate_relative_grade(course="ZZT 322E")
        self.assertTrue(result["estimate_available"])
        self.assertEqual(result["class_statistics"]["source"], "estimated_from_components")
        self.assertEqual(result["summary"]["points_so_far"], 33.0)
        self.assertEqual([row["letter"] for row in result["final_needed"]], ["DD", "DC", "CC", "CB", "BB", "BA", "AA"])
        self.assertEqual(set(result["open_components"]), {"Proje 2", "Proje 3", "Final"})

    def test_given_class_statistics_are_used(self) -> None:
        app = make_app(PAGES)
        result = app.estimate_relative_grade(course="ZZT 322E", class_mean=50.0, class_std_dev=10.0)
        self.assertEqual(result["class_statistics"]["source"], "arguments")
        cc = next(row for row in result["final_needed"] if row["letter"] == "CC")
        self.assertEqual(cc["method_2"]["score_needed"], round((50 - 33) / 60 * 100, 2))

    def test_no_statistics_means_no_table(self) -> None:
        pages = dict(PAGES)
        pages[ZZT_URL + "/Notlar"] = "<table><tr><th>O</th><th>Not</th></tr><tr><td>Vize</td><td>70</td></tr></table>"
        result = make_app(pages).estimate_relative_grade(course="ZZT 322E")
        self.assertFalse(result["estimate_available"])
        self.assertEqual(result["no_estimate_reason"], "no_class_statistics")
        self.assertNotIn("final_needed", result)

    def test_explicit_mode_still_works_and_modes_do_not_mix(self) -> None:
        app = NinovaMcpApp.__new__(NinovaMcpApp)
        result = app.estimate_relative_grade(class_scores=[30, 35, 40, 50, 55, 60, 70, 75, 80, 90], my_score=70)
        self.assertTrue(result["estimate_available"])
        with self.assertRaises(ValueError):
            app.estimate_relative_grade(class_scores=[50, 60], my_score=55, course="ZZT 322E")
        with self.assertRaises(ValueError):
            app.estimate_relative_grade(my_score=55)
        with self.assertRaises(ValueError):
            app.estimate_relative_grade()


if __name__ == "__main__":
    unittest.main()


class MergeSameGradesTests(unittest.TestCase):
    def test_a_grade_on_both_ninova_and_obs_is_one_row(self) -> None:
        from ninova_mcp.grades_overview import _row, merge_same_grades

        rows = [
            _row("Midterm", "ninova", 47.0),
            _row("Proje2", "ninova", None),
            _row("Midterm", "obs", 47.0, weight=30.0, class_mean=72.98, std_dev=17.95),
            _row("Proje1", "obs", 99.0, weight=10.0),
            _row("Proje1", "ninova", 98.0),
        ]
        merged = merge_same_grades(rows)
        self.assertEqual([(r["title"], r["source"]) for r in merged],
                         [("Proje2", "ninova"), ("Midterm", "obs"), ("Proje1", "obs"), ("Proje1", "ninova")])
        self.assertEqual(merged[1]["also_on"], ["ninova"])
