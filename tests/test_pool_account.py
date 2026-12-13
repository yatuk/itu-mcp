"""Physics pool student area, with invented pages and no network."""

from __future__ import annotations

import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ninova_mcp import pool_account
from ninova_mcp.app_base import AppBase
from ninova_mcp.pool_account import PhysicsPoolClient, PoolAccountAuthError, PoolAccountError

NUMBER = "150000001"
LOGIN = '<form method="post"><input name="itu_username"><input name="student_number"></form>'
SHELL = '<div class="student-number">No: <strong>' + NUMBER + '</strong></div><div class="content">{}</div>'
PAGES = {
    "exam_info.php": """
<div class="inner_headers">EXAM RULES</div>
<div class="inner_headers">FIZ101E (CRN: 11111) - Midterm Exam</div>
<div class="exam-table-block-inner"><table><tr class="exam-row"><td>Ayazağa</td><td>FEB</td><td>D101</td>
<td>3</td><td>9</td><td> 05.12.2026 Saturday </td><td>13:00</td><td>15:00</td></tr></table></div>""",
    "exam_result.php": """
<div class="inner_headers">FIZ101E (Section: 11111) – Midterm Exam</div>
<div class="exam-result-table-block"><div class="exam-result-summary">
<span>Type: <strong>B</strong></span>
<span><span class="legend-box legend-correct"></span>Correct: <strong>2</strong></span>
<span><span class="legend-box legend-wrong"></span>Wrong: <strong>1</strong></span>
<span><span class="legend-box legend-empty"></span>Empty: <strong>0</strong></span>
<span>Net: <strong>1.75</strong></span><span>Score (100): <strong>58.33</strong></span></div>
<table class="exam-result-table"><tbody><tr><td>Marked</td><td>A</td><td></td></tr>
<tr><td>Key</td><td>A</td><td>C</td></tr></tbody></table></div>""",
    "attendance.php": """
<div class="attendance-legend-text"><div class="legend-item">- At least 7 lectures.</div></div>
<div class="inner_headers">FIZ101E (Section: 11111)</div>
<table class="attendance-result-table"><thead><tr><th>Lecture</th>
<th colspan="2" title="28.09.2026, Monday, 14:30–17:29">1</th><th title="05.10.2026, Monday, 14:30–17:29">2</th></tr></thead>
<tbody><tr><td>Attendance</td><td class="attendance-present"></td><td class="attendance-absent"></td><td class="attendance-nodata"></td></tr>
<tr class="quiz-no"><td>Quiz No</td><td class="quiz-no-cell">1</td><td class="quiz-notgiven"></td><td class="quiz-no-cell">2<span>*</span></td></tr>
<tr><td>Quiz Grade</td><td class="quiz-valid quiz-grade">0.50</td><td class="quiz-notgiven quiz-grade"></td><td class="quiz-nodata quiz-grade"></td></tr>
</tbody></table>""",
    "exam_archive.php": """
<div class="exam-archive-course-header">FIZ101E</div>
<div class="exam-archive-grid-suggested"><div class="exam-archive-file"><a href="/docs/s/ch1.pdf">Chapter 1</a></div></div>
<div class="exam-archive-grid-archive"><div class="exam-archive-file"><a href="/docs/a/Midterm Exam 1.pdf">Midterm 1</a></div>
<div class="exam-archive-file"><a href="https://evil.example.com/x.pdf">x</a></div></div>""",
    "report.php": "<p>No objections yet.</p>",
}


class FakeSite:
    def __init__(self, accept: bool = True) -> None:
        self.accept = accept
        self.signed_in = False
        self.calls: list[tuple[str, str, dict]] = []

    def __call__(self, session, method, url, *, validate_url, **kwargs):
        validate_url(url)
        self.calls.append((method, url, kwargs))
        page = url.rsplit("/", 1)[1]
        if method == "POST":
            self.signed_in = self.accept
            if not self.accept:
                return self.reply(f'<div class="login-error">No record for {NUMBER}</div>{LOGIN}', url)
            page = "exam_info.php"
        if page == "login.php" or not self.signed_in:
            return self.reply(LOGIN, pool_account.LOGIN_URL)
        return self.reply(SHELL.format(PAGES[page]), pool_account.STUDENT_URL + page)

    @staticmethod
    def reply(text, url):
        return SimpleNamespace(text=text, url=url, status_code=200)

    def logins(self) -> int:
        return sum(method == "POST" for method, _, _ in self.calls)


class PhysicsPoolTests(unittest.TestCase):
    def client(self, site: FakeSite, number: str = NUMBER) -> PhysicsPoolClient:
        patcher = patch.object(pool_account, "request_with_safe_redirects", site)
        patcher.start()
        self.addCleanup(patcher.stop)
        return PhysicsPoolClient(student_number=lambda: number, username="student@itu.edu.tr")

    def test_login_sends_plain_username_and_number_to_the_site_only(self) -> None:
        site = FakeSite()
        self.client(site).get("exam_hall")
        method, url, kwargs = next(call for call in site.calls if call[0] == "POST")
        self.assertEqual(url, "https://fizikhavuz.itu.edu.tr/student/login.php")
        self.assertEqual(kwargs["data"], {"itu_username": "student", "student_number": NUMBER})
        self.assertEqual(kwargs["body_hosts"], {"fizikhavuz.itu.edu.tr"})

    def test_exam_hall(self) -> None:
        exams = self.client(FakeSite()).get("exam_hall")["exams"]
        self.assertEqual(len(exams), 1)
        self.assertEqual(exams[0]["course"], "FIZ 101E")
        self.assertEqual((exams[0]["crn"], exams[0]["exam"], exams[0]["hall"]), ("11111", "Midterm Exam", "D101"))
        self.assertEqual((exams[0]["date"], exams[0]["start"]), ("2026-12-05", "13:00"))

    def test_exam_results(self) -> None:
        result = self.client(FakeSite()).get("exam_results")["results"][0]
        self.assertEqual((result["booklet"], result["correct"], result["wrong"], result["empty"]), ("B", 2, 1, 0))
        self.assertEqual((result["net"], result["score"], result["exam"]), (1.75, 58.33, "Midterm Exam"))
        self.assertEqual(result["answers"][1], {"question": 2, "marked": None, "key": "C"})

    def test_attendance_follows_lectures_with_two_sessions(self) -> None:
        data = self.client(FakeSite()).get("attendance")
        course = data["courses"][0]
        self.assertEqual([x["lecture"] for x in course["lectures"]], [1, 1, 2])
        self.assertEqual([x["attendance"] for x in course["lectures"]], ["present", "absent", "no_data_yet"])
        self.assertEqual((course["present"], course["absent"], course["valid_quiz_total"]), (1, 1, 0.5))
        self.assertNotIn("quiz", course["lectures"][1])
        self.assertEqual(course["lectures"][2]["quiz"],
                         {"number": 2, "attendance_required": False, "status": "no_data_yet", "grade": None})
        self.assertEqual(data["rules"], ["At least 7 lectures."])

    def test_resources_encode_spaces_and_skip_other_hosts(self) -> None:
        documents = self.client(FakeSite()).get("resources")["documents"]
        self.assertEqual([d["kind"] for d in documents], ["suggested_problems", "past_exam"])
        self.assertEqual(documents[1]["url"], "https://fizikhavuz.itu.edu.tr/docs/a/Midterm%20Exam%201.pdf")

    def test_objections_are_read_as_text_when_empty(self) -> None:
        self.assertEqual(self.client(FakeSite()).get("objections"), {"rows": [], "text": "No objections yet."})

    def test_empty_page_keeps_its_text(self) -> None:
        with patch.dict(PAGES, {"exam_result.php": "<p>Not published.</p>"}):
            data = self.client(FakeSite()).get("exam_results")
        self.assertEqual(data, {"results": [], "page_text": "Not published."})

    def test_student_number_never_appears_in_results_or_errors(self) -> None:
        client = self.client(FakeSite())
        self.assertNotIn(NUMBER, json.dumps([client.get(section) for section in pool_account.SECTIONS]))
        with self.assertRaises(PoolAccountAuthError) as caught:
            self.client(FakeSite(accept=False)).get("attendance")
        self.assertIn("No record for ***", str(caught.exception))

    def test_expired_session_signs_in_again_and_results_are_cached(self) -> None:
        site = FakeSite()
        client = self.client(site)
        client.get("exam_hall")
        client.get("exam_hall")
        self.assertEqual((site.logins(), len(site.calls)), (1, 3))
        site.signed_in = False
        client.get("attendance")
        self.assertEqual(site.logins(), 2)

    def test_missing_number_or_unknown_section_sends_nothing(self) -> None:
        site = FakeSite()
        with self.assertRaisesRegex(PoolAccountAuthError, "NINOVA_OBS_STUDENT_NUMBER"):
            self.client(site, number="").get("attendance")
        with self.assertRaises(PoolAccountError):
            self.client(site).get("../admin")
        self.assertEqual(site.calls, [])

    def test_only_the_physics_host_is_allowed(self) -> None:
        for url in ("http://fizikhavuz.itu.edu.tr/student/", "https://kimyahavuz.itu.edu.tr/student/"):
            with self.assertRaises(PoolAccountError):
                pool_account._validate_url(url)

    def test_student_number_comes_from_the_setting_then_obs(self) -> None:
        def app(*numbers):
            rows = [{"ogrenciNo": number} for number in numbers]
            return SimpleNamespace(obs=SimpleNamespace(list_programs=lambda: {"ogrenciProgramBilgiListesi": rows}))

        with patch.dict(os.environ, {"NINOVA_OBS_STUDENT_NUMBER": ""}):
            self.assertEqual(AppBase._student_number(app(NUMBER, NUMBER)), NUMBER)
            self.assertEqual(AppBase._student_number(app(NUMBER, "150000002")), "")
        with patch.dict(os.environ, {"NINOVA_OBS_STUDENT_NUMBER": "150000009"}):
            self.assertEqual(AppBase._student_number(app(NUMBER)), "150000009")


if __name__ == "__main__":
    unittest.main()
