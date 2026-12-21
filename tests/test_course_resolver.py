"""One course resolver: codes, CRNs, Ninova class ids, names and OBS aliases (synthetic data)."""

from __future__ import annotations

import asyncio
import unittest
from unittest.mock import Mock

from mcp.server.fastmcp import FastMCP

from ninova_mcp.client import NinovaError
from ninova_mcp.course_resolver import (
    CourseNotOnNinova,
    course_display_name,
    resolve_course,
)
from ninova_mcp.server import NinovaMcpApp, register_tools

BASE = "https://ninova.itu.edu.tr"


def ninova_course(code: str, title: str, course_id: int, class_id: int, crn: str | None = None) -> dict:
    return {
        "code": code, "title": title, "url": f"{BASE}/Sinif/{course_id}.{class_id}",
        "context": f"{code} CRN: {crn}" if crn else code, "section": f"CRN: {crn}" if crn else None, "crn": crn,
    }


def obs_row(class_id: int, branch: str, number: str, name_tr: str, name_en: str, crn: str) -> dict:
    return {"sinifId": class_id, "bransKodu": branch, "dersKodu": number,
            "dersAdiTR": name_tr, "dersAdiEN": name_en, "crn": crn}


PHYSICS = ninova_course("ZZF 102E", "Sentetik Fizik II", 41001, 258697, crn="30202")
ARCH = ninova_course("ZZB 322E", "Synthetic Computer Architecture", 41002, 258700)
COURSES = [PHYSICS, ARCH]

OBS_PHYSICS = obs_row(1, "ZZF", "102E", "Sentetik Fizik II", "Synthetic Physics II", "30202")
OBS_ARCH = obs_row(2, "ZZB", "322E", "Sentetik Bilgisayar Mimarisi", "Synthetic Computer Architecture", "30300")
OBS_SOFTWARE = obs_row(3, "ZZB", "411E", "Sentetik Yazılım Mühendisliği", "Synthetic Software Engineering", "30411")
OBS_ROWS = [OBS_PHYSICS, OBS_ARCH, OBS_SOFTWARE]


def rows() -> list[dict]:
    return OBS_ROWS


class ResolverTests(unittest.TestCase):
    def test_every_form_of_one_course_resolves_to_the_same_class(self) -> None:
        for reference in ("ZZF 102E", "ZZF102E", "zzf 102 e", "30202", "258697", "41001.258697",
                          "Sentetik Fizik II", "sentetik fizik 2", "SENTETİK FİZİK II"):
            with self.subTest(reference=reference):
                self.assertEqual(resolve_course(reference, COURSES, rows)["url"], PHYSICS["url"])

    def test_class_id_match_says_so(self) -> None:
        resolved = resolve_course("258697", COURSES)
        self.assertEqual(resolved["matched_by"], "class_id")
        self.assertEqual(resolved["requested"], "258697")

    def test_shared_ninova_course_id_of_two_sections_is_ambiguous(self) -> None:
        other = ninova_course("ZZF 102E", "Sentetik Fizik II", 41001, 258698, crn="30203")
        with self.assertRaisesRegex(NinovaError, "Ambiguous.*258697.*258698"):
            resolve_course("41001", [PHYSICS, other])

    def test_number_that_is_a_crn_and_another_class_id_is_ambiguous(self) -> None:
        clash = ninova_course("ZZT 101", "Sentetik Giriş", 9, 30202)
        with self.assertRaises(NinovaError) as caught:
            resolve_course("30202", [PHYSICS, clash])
        self.assertIn("Ambiguous", str(caught.exception))
        self.assertIn(PHYSICS["url"], str(caught.exception))
        self.assertIn(clash["url"], str(caught.exception))

    def test_english_name_known_only_to_obs_reaches_the_ninova_class(self) -> None:
        physics_en = resolve_course("Synthetic Physics II", COURSES, rows)
        self.assertEqual(physics_en["url"], PHYSICS["url"])
        self.assertTrue(physics_en["matched_by"].startswith("obs_"))
        turkish = resolve_course("sentetik bilgisayar mimarisi", COURSES, rows)
        self.assertEqual(turkish["url"], ARCH["url"])
        self.assertEqual(turkish["matched_by"], "obs_name")

    def test_registered_course_without_a_ninova_class_is_not_an_unknown_course(self) -> None:
        for reference in ("ZZB 411E", "Synthetic Software Engineering", "30411", "yazilim muhendisligi"):
            with self.subTest(reference=reference):
                with self.assertRaises(CourseNotOnNinova) as caught:
                    resolve_course(reference, COURSES, rows)
                self.assertEqual(caught.exception.course["code"], "ZZB 411E")
                self.assertEqual(caught.exception.course["name"], "Sentetik Yazılım Mühendisliği")

    def test_unknown_course_lists_close_matches(self) -> None:
        with self.assertRaisesRegex(NinovaError, r"Course not found: ZZF 102A\. Close matches: ZZF 102E \(A\), ZZF 102EL \(B\)\."):
            resolve_course("ZZF 102A", [ninova_course("ZZF 102E", "A", 1, 1), ninova_course("ZZF 102EL", "B", 1, 2)])
        with self.assertRaisesRegex(NinovaError, "Close matches: .*Sentetik Fizik II"):
            resolve_course("Sentetik Fizk", COURSES, rows)

    def test_unknown_course_without_obs_keeps_the_plain_message(self) -> None:
        with self.assertRaisesRegex(NinovaError, r"^Course not found: YYY 999\. Available courses:"):
            resolve_course("YYY 999", COURSES, lambda: None)

    def test_ambiguous_obs_reference_lists_the_candidates(self) -> None:
        with self.assertRaises(NinovaError) as caught:
            resolve_course("Synthetic", COURSES[:0], rows)
        message = str(caught.exception)
        self.assertIn("Ambiguous", message)
        self.assertIn("ZZB 411E", message)
        self.assertIn("CRN 30202", message)

    def test_obs_is_not_read_when_ninova_matches(self) -> None:
        loader = Mock(return_value=OBS_ROWS)
        resolve_course("ZZF 102E", COURSES, loader)
        loader.assert_not_called()


class DisplayNameTests(unittest.TestCase):
    def test_turkish_obs_name_comes_first(self) -> None:
        self.assertEqual(course_display_name("ZZB322E", courses=COURSES, obs_rows=OBS_ROWS),
                         "Sentetik Bilgisayar Mimarisi")
        self.assertEqual(course_display_name(None, obs_rows=OBS_ROWS, crn="30411"),
                         "Sentetik Yazılım Mühendisliği")

    def test_ninova_title_then_english_name(self) -> None:
        self.assertEqual(course_display_name("ZZB 322E", courses=COURSES), ARCH["title"])
        english_only = [{**OBS_SOFTWARE, "dersAdiTR": None}]
        self.assertEqual(course_display_name("ZZB 411E", obs_rows=english_only), "Synthetic Software Engineering")
        self.assertIsNone(course_display_name("YYY 999", courses=COURSES, obs_rows=OBS_ROWS))


class AppToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = NinovaMcpApp.__new__(NinovaMcpApp)
        self.app.list_courses = Mock(return_value={"courses": COURSES})
        self.app._obs = Mock()
        self.app._obs.resolve_semester.return_value = {"akademikDonemId": 77}
        self.app._obs.list_registered_courses.return_value = {"kayitSinifResultList": OBS_ROWS}
        self.app._client = Mock(base_url=BASE)
        self.app._client.get_html.return_value = ("<html><body></body></html>", Mock(url=PHYSICS["url"]))

    def test_class_id_reaches_the_course_tools(self) -> None:
        result = self.app.get_course_sections("258697")
        self.assertEqual(result["course"]["url"], PHYSICS["url"])
        self.assertEqual(self.app._client.get_html.call_args.args[0], PHYSICS["url"])

    def test_course_not_on_ninova_gives_an_empty_answer(self) -> None:
        for tool in ("get_course_announcements", "get_course_assignments", "get_course_info",
                     "get_course_sections", "get_course_grades", "get_course_message_board",
                     "get_course_attendance", "get_course_remote_learning",
                     "get_course_class_files", "get_course_lesson_files"):
            with self.subTest(tool=tool):
                result = getattr(self.app, tool)("Synthetic Software Engineering")
                self.assertIs(result["available_on_ninova"], False)
                self.assertEqual(result["items"], [])
                self.assertEqual(result["course"]["code"], "ZZB 411E")
                self.assertIn("note", result)
        self.app._client.get_html.assert_not_called()

    def test_upload_target_still_refuses_a_course_not_on_ninova(self) -> None:
        with self.assertRaises(CourseNotOnNinova):
            self.app._resolve_assignment_upload_url(course="ZZB 411E", assignment="Ödev", upload_url=None)

    def test_obs_failure_leaves_the_ninova_only_error(self) -> None:
        self.app._obs.resolve_semester.side_effect = RuntimeError("synthetic outage")
        with self.assertRaisesRegex(NinovaError, "^Course not found: ZZB 411E"):
            self.app._resolve_course("ZZB 411E")

    def test_no_obs_read_without_an_obs_client_or_ninova_login(self) -> None:
        app = NinovaMcpApp.__new__(NinovaMcpApp)
        app.list_courses = Mock(return_value={"courses": COURSES})
        self.assertIsNone(app._registered_rows_for_course_lookup())

    def test_decorated_tools_keep_their_published_parameters(self) -> None:
        server = FastMCP("resolver-schema")
        # get_course carries the class_files parameters of the old get_course_class_files.
        register_tools(server, NinovaMcpApp.__new__(NinovaMcpApp), ["get_course"])
        tool = asyncio.run(server.list_tools())[0]
        self.assertLessEqual({"course", "recursive", "max_depth", "compact"}, set(tool.inputSchema["properties"]))


class ObsScheduleTitleTests(unittest.TestCase):
    def test_english_only_meeting_title_becomes_turkish(self) -> None:
        app = NinovaMcpApp.__new__(NinovaMcpApp)
        app._obs = Mock()
        app._obs.list_registered_courses.return_value = {"kayitSinifResultList": OBS_ROWS}
        meetings = [
            {"course_code": "ZZB 411E", "title": "Synthetic Software Engineering", "crn": "30411"},
            {"course_code": "ZZF 102E", "title": "Sentetik Fizik II", "crn": "30202"},
            {"course_code": "QQQ 100", "title": "Unknown Course", "crn": None},
        ]
        app._turkish_meeting_titles(meetings, {"akademikDonemId": 77})
        self.assertEqual([m["title"] for m in meetings],
                         ["Sentetik Yazılım Mühendisliği", "Sentetik Fizik II", "Unknown Course"])

    def test_unreadable_registered_list_changes_nothing(self) -> None:
        app = NinovaMcpApp.__new__(NinovaMcpApp)
        app._obs = Mock()
        app._obs.list_registered_courses.side_effect = RuntimeError("synthetic outage")
        meetings = [{"course_code": "ZZB 411E", "title": "Synthetic Software Engineering", "crn": "30411"}]
        app._turkish_meeting_titles(meetings, {"akademikDonemId": 77})
        self.assertEqual(meetings[0]["title"], "Synthetic Software Engineering")


if __name__ == "__main__":
    unittest.main()
