"""Week overview: failed sources are said in words, announced exam rooms, item fields. No network."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from ninova_mcp import week_overview as week
from ninova_mcp.app_overview import OverviewToolsMixin
from ninova_mcp.pool_account import PoolAccountError

TODAY = datetime.now(tz=week.TURKIYE).date()
EXAM_DAY = TODAY + timedelta(days=3)


def dotted(day: date) -> str:
    return f"{day.day:02d}.{day.month:02d}.{day.year}"


REGISTERED = [
    {"sinifId": 1, "crn": "10", "bransKodu": "FIZ", "dersKodu": "102E", "dersAdiTR": "Fizik II", "dersAdiEN": "Physics II"},
    {"sinifId": 2, "crn": "30", "bransKodu": "BLG", "dersKodu": "222E", "dersAdiTR": "Bilgisayar Mimarisi",
     "dersAdiEN": "Computer Architecture"},
]


class App(OverviewToolsMixin):
    def __init__(self) -> None:
        self.obs = SimpleNamespace(
            resolve_semester=lambda _: {"akademikDonemId": 1},
            list_registered_courses=lambda _: {"kayitSinifResultList": REGISTERED},
        )
        self.pages: dict = {
            "attendance": {"rules": [], "courses": [{"course": "FIZ 102E", "crn": "10", "lectures": [
                {"date": (TODAY + timedelta(days=2)).isoformat(), "time": "14:30-17:29",
                 "quiz": {"number": 8, "status": "no_data_yet", "attendance_required": False}},
            ]}]},
            "exam_hall": {"exams": []},
        }
        self.physics_pool = SimpleNamespace(get=self._pool)
        self.mail = SimpleNamespace(username="ogrenci")
        self.announcements: list = []
        self.details_opened: list = []

    def _pool(self, section):
        page = self.pages[section]
        if isinstance(page, Exception):
            raise page
        return page

    def _today(self):
        return TODAY

    def _attendance_overview(self, registered, ratio):
        return {"term_week": 12, "courses": [], "errors": []}

    def get_upcoming_deadlines(self, days):
        return {"deadlines": []}

    def moodle_get_upcoming_events(self, days, limit):
        return {"events": []}

    def get_personal_exam_calendar(self):
        return {"final_calendar": {"finalBilgiList": [{
            "dersAdiTR": "Computer Architecture", "dersKodu": "BLG 222E",
            "baslangicTarihi": f"{EXAM_DAY.isoformat()}T09:00:00", "bitisTarihi": f"{EXAM_DAY.isoformat()}T11:00:00",
            "finalMekanList": [{"binaAdiTR": "İlgili Bölümce Açıklanacak"}],
        }]}}

    def get_dashboard_announcements(self, limit=20):
        return {"announcements": self.announcements}

    def _merge_announcement_detail(self, announcement):
        self.details_opened.append(announcement["url"])
        return announcement


def run(app: App, messages: list | None = None) -> dict:
    found = {"messages": messages or [], "returned_count": len(messages or []), "matched_count": len(messages or [])}
    with patch("ninova_mcp.mail_search.search", return_value=found):
        return app.get_week_overview()


class FailedSourceTests(unittest.TestCase):
    def test_everything_read_is_complete(self) -> None:
        result = run(App())
        self.assertEqual((result["warnings"], result["complete"]), ([], True))
        self.assertEqual(result["sources"]["obs_registration"], {"status": "ok"})

    def test_old_ninova_data_is_a_warning_and_still_listed(self) -> None:
        app = App()
        app.get_upcoming_deadlines = lambda days: {
            "stale": True, "message": "The refresh failed.", "last_sync_at": "2030-12-01T08:00:00+00:00", "deadlines": [],
        }
        result = run(app)
        self.assertFalse(result["complete"])
        self.assertEqual(result["sources"]["ninova"]["status"], "error")
        self.assertEqual(result["sources"]["ninova"]["last_read_at"], "2030-12-01T08:00:00+00:00")
        self.assertEqual(len(result["warnings"]), 1)

    def test_a_failed_physics_pool_is_said_in_words(self) -> None:
        app = App()
        app.pages["attendance"] = PoolAccountError("Physics pool site request failed: ConnectionError")
        app.pages["exam_hall"] = PoolAccountError("Physics pool site request failed: ConnectionError")
        result = run(app)
        self.assertFalse(result["complete"])
        self.assertEqual(result["warnings"], ["Fizik havuzu okunamadı: quiz ve sınavlar eksik olabilir."])
        self.assertEqual(result["sources"]["physics_pool_quizzes"]["status"], "error")
        self.assertNotIn("quiz", {item["type"] for item in result["items"]})

    def test_one_warning_per_failed_source(self) -> None:
        app = App()
        app.pages["attendance"] = PoolAccountError("down")

        def no_moodle(days, limit):
            raise RuntimeError("")

        app.moodle_get_upcoming_events = no_moodle
        result = run(app)
        self.assertEqual(result["warnings"], [
            "Moodle okunamadı: Moodle etkinlikleri ve quizleri eksik olabilir.",
            "Fizik havuzu yoklama sayfası okunamadı: fizik quizleri eksik olabilir.",
        ])
        self.assertEqual(result["sources"]["moodle"]["error"], "RuntimeError")

    def test_attendance_that_raises_does_not_sink_the_overview(self) -> None:
        app = App()

        def broken(registered, ratio):
            raise RuntimeError("OBS JWT")

        app._attendance_overview = broken
        result = run(app)
        self.assertEqual(result["sources"]["attendance"], {"status": "error", "error": "OBS JWT"})
        self.assertIn("Yoklama bilgisi okunamadı: devamsızlık riskleri eksik olabilir.", result["warnings"])

    def test_registration_failure_is_named_and_still_checks_physics(self) -> None:
        app = App()

        def fail(_):
            raise RuntimeError("")

        app.obs.resolve_semester = fail
        result = run(app)
        self.assertEqual(result["sources"]["obs_registration"], {"status": "error", "error": "RuntimeError"})
        self.assertIn("physics_pool_quizzes", result["sources"])
        self.assertFalse(result["complete"])
        self.assertIn("OBS kayıtlı dersler okunamadı: ders adları ve yoklama riskleri eksik olabilir.", result["warnings"])

    def test_partial_attendance_is_a_warning(self) -> None:
        sources = {"attendance": {"status": "partial"}, "x": {"status": "error"}, "mail": {"status": "switched_off"}}
        self.assertEqual(week.source_warnings(sources), [
            "Yoklama bilgisinin bir kısmı okunamadı: bazı derslerin devamsızlık riski eksik olabilir.",
            "x okunamadı: bu kaynaktaki tarihler eksik olabilir.",
        ])


class ItemFieldTests(unittest.TestCase):
    def test_course_name_is_turkish_and_code_is_separate(self) -> None:
        result = run(App())
        final = next(item for item in result["items"] if item["type"] == "final_exam")
        self.assertEqual((final["course"], final["course_code"]), ("Bilgisayar Mimarisi", "BLG 222E"))
        quiz = next(item for item in result["items"] if item["type"] == "quiz")
        self.assertEqual((quiz["course"], quiz["course_code"]), ("Fizik II", "FIZ 102E"))

    def test_name_courses_reads_a_code_inside_a_title(self) -> None:
        items = [{"course": "BLG 222E Computer Architecture"}, {"course": "Computer Architecture"}, {"course": "Tarih"},
                 {"course": "MAT 103 Matematik"}]
        week.name_courses(items, REGISTERED)
        self.assertEqual([(i["course"], i["course_code"]) for i in items], [
            ("Bilgisayar Mimarisi", "BLG 222E"), ("Bilgisayar Mimarisi", "BLG 222E"), ("Tarih", None),
            ("MAT 103 Matematik", "MAT 103"),
        ])

    def test_online_and_attendance_fields(self) -> None:
        result = run(App())
        quiz = next(item for item in result["items"] if item["type"] == "quiz")
        self.assertEqual((quiz["online"], quiz["attendance_required"]), (True, False))
        final = next(item for item in result["items"] if item["type"] == "final_exam")
        self.assertEqual((final["online"], final["attendance_required"]), (None, None))
        in_class = week.physics_quiz_items({"courses": [{"course": "FIZ 102E", "lectures": [
            {"date": "2026-12-16", "time": "14:30-17:29", "quiz": {"number": 7, "status": "no_data_yet",
                                                                   "attendance_required": True}},
            {"date": "2026-12-17", "quiz": {"number": 9, "status": "no_data_yet"}}]}]})
        self.assertEqual([(i["online"], i["attendance_required"]) for i in in_class], [(False, True), (None, None)])
        exams = week.physics_exam_items({"exams": [
            {"course": "FIZ 102E", "exam": "Final", "date": "2027-01-05", "building": "MED", "hall": "A11"},
            {"course": "FIZ 102E", "exam": "Vize", "date": "2027-01-06"},
        ]})
        self.assertEqual([(i["online"], i["attendance_required"]) for i in exams], [(False, True), (None, None)])
        online = week.final_exam_items({"final_calendar": {"finalBilgiList": [
            {"dersAdiTR": "Ders", "baslangicTarihi": "2027-01-02T09:00:00", "finalMekanList": [{"binaAdiTR": "Online"}]}]}})
        self.assertEqual((online[0]["online"], online[0]["attendance_required"]), (True, None))


class AnnouncedExamTests(unittest.TestCase):
    def announcement(self, text: str, course: str = "BLG 222E Computer Architecture") -> dict:
        return {"title": "Final sınavı", "url": "https://ninova.itu.edu.tr/Sinif/1/Duyuru/2", "course_title": course,
                "summary": text}

    def test_room_and_time_from_the_course_announcement(self) -> None:
        app = App()
        app.announcements = [
            self.announcement(f"Final {dotted(EXAM_DAY)} tarihinde INB B102 salonunda 09:00-10:30 arası yapılacak."),
        ]
        result = run(app)
        final = next(item for item in result["items"] if item["type"] == "final_exam")
        self.assertEqual((final["announced_place"], final["announced_time"]), ("INB B102", "09:00-10:30"))
        self.assertEqual((final["place"], final["official_place"]), ("INB B102", "İlgili Bölümce Açıklanacak"))
        self.assertEqual(final["announced_source"], "Final sınavı")
        self.assertTrue(final["starts_at"].startswith(f"{EXAM_DAY.isoformat()}T09:00"))
        self.assertTrue(final["ends_at"].startswith(f"{EXAM_DAY.isoformat()}T10:30"))
        self.assertTrue(final["official_ends_at"].startswith(f"{EXAM_DAY.isoformat()}T11:00"))
        self.assertEqual((final["online"], final["attendance_required"]), (False, True))
        self.assertEqual(result["sources"]["ninova_announcements"]["exams_updated"], 1)
        self.assertEqual(len(app.details_opened), 1)

    def test_other_course_other_day_or_two_days_change_nothing(self) -> None:
        texts = [
            (f"Final {dotted(EXAM_DAY)} INB B102 09:00-10:30", "FIZ 102E Physics II"),
            (f"Final {dotted(EXAM_DAY + timedelta(days=1))} INB B102 09:00-10:30", "BLG 222E"),
            (f"Vize {dotted(EXAM_DAY)}, telafi {dotted(EXAM_DAY + timedelta(days=7))} INB B102", "BLG 222E"),
            ("Final INB B102 09:00-10:30", "BLG 222E"),
        ]
        for text, course in texts:
            with self.subTest(text=text):
                app = App()
                app.announcements = [self.announcement(text, course)]
                final = next(item for item in run(app)["items"] if item["type"] == "final_exam")
                self.assertNotIn("announced_place", final)
                self.assertEqual(final["place"], "İlgili Bölümce Açıklanacak")

    def test_announcement_parsing(self) -> None:
        day = date(2027, 1, 5)
        self.assertEqual(week.announced_exam_info("5 Ocak sınavı. Sınav yeri: EEB 5202", day, "BLG 222E"),
                         {"announced_place": "EEB 5202"})
        self.assertEqual(week.announced_exam_info("BLG 222E final 05/01/2027 13.30 - 15.30", day, "BLG 222E"),
                         {"announced_time": "13:30-15:30"})
        self.assertEqual(week.announced_exam_info("05.01.2027 09:00-11:00 ya da 13:00-15:00", day, None), {})
        # A room number without a building or a place word is not taken.
        self.assertEqual(week.announced_exam_info("5 Ocak, 5202 numaralı sınıf", day, None), {})

    def test_failed_announcements_are_a_warning_and_keep_the_obs_place(self) -> None:
        app = App()

        def broken(limit=20):
            raise RuntimeError("Ninova down")

        app.get_dashboard_announcements = broken
        result = run(app)
        self.assertEqual(result["sources"]["ninova_announcements"]["status"], "error")
        self.assertIn("Ninova duyuruları okunamadı: sınav yeri ve saati yalnız OBS'ye göre verildi.", result["warnings"])

    def test_no_exam_in_the_window_reads_no_announcements(self) -> None:
        app = App()
        app.get_personal_exam_calendar = lambda: {"final_calendar": {"finalBilgiList": []}}
        result = run(app)
        self.assertNotIn("ninova_announcements", result["sources"])


class OwnMailTests(unittest.TestCase):
    def test_mail_from_the_student_is_not_important(self) -> None:
        messages = [
            {"uid": "1", "subject": "itu-mcp deneme ödev", "from": "Öğrenci <OGRENCI@itu.edu.tr>"},
            {"uid": "2", "subject": "Ödev teslimi", "from": "Hoca <hoca@itu.edu.tr>"},
        ]
        result = run(App(), messages)
        self.assertEqual([mail["uid"] for mail in result["important_mail"]], ["2"])
        self.assertEqual(len(week.important_mail(messages, [])), 2)


if __name__ == "__main__":
    unittest.main()


class AnnouncementShapesSeenLiveTests(unittest.TestCase):
    """Wordings taken from real Ninova exam announcements (shortened)."""

    def test_english_final_with_building_in_brackets(self) -> None:
        from datetime import date

        text = ("The final exam will be held on Wednesday, 6 January 2027, from 09:00 to 10:30 in the "
                "İnşaat (INB) Building. The exam room is B102. Be there 20 minutes early (08:40).")
        self.assertEqual(week.announced_exam_info(text, date(2027, 1, 6), "ING 201A"),
                         {"announced_time": "09:00-10:30", "announced_place": "INB B102"})

    def test_month_first_date_and_location_label(self) -> None:
        from datetime import date

        text = "Midterm Exam: Date: Thursday, November 26, 2026 Time: 13:30 – 15:30 (120 minutes) Location: EEB 5301"
        self.assertEqual(week.announced_exam_info(text, date(2026, 11, 26), "CEN 336E"),
                         {"announced_time": "13:30-15:30", "announced_place": "EEB 5301"})
