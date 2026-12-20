"""Past or archived Ninova classes are skipped from the first sync on when OBS registration can be read."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from ninova_mcp.server import NinovaMcpApp
from ninova_mcp.tracking import load_tracking_state, unregistered_courses

from test_past_term_courses import BASE, snapshot

CURRENT = {"code": "ZZT 101", "title": "Sentetik Ders", "url": f"{BASE}/Sinif/9.1", "crn": "31001"}
OLD = {"code": "ZZT 500", "title": "Sentetik Staj", "url": f"{BASE}/Sinif/9.2", "crn": "21002"}
REGISTERED = [{"crn": "31001", "bransKodu": "ZZT", "dersKodu": "101"}]


class UnregisteredCoursesTests(unittest.TestCase):
    def test_crn_or_code_match_keeps_a_course(self) -> None:
        other_section = {**CURRENT, "url": f"{BASE}/Sinif/9.3", "crn": "39999"}
        unknown = {"code": None, "code_uncertain": True, "title": "?", "url": f"{BASE}/Sinif/9.4"}
        courses = [CURRENT, OLD, other_section, unknown]
        self.assertEqual(unregistered_courses(courses, REGISTERED), {OLD["url"]})

    def test_unreadable_or_empty_registration_excludes_nothing(self) -> None:
        self.assertEqual(unregistered_courses([CURRENT, OLD], None), set())
        self.assertEqual(unregistered_courses([CURRENT, OLD], []), set())


class SyncTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("NINOVA_TRACKING_MAX_AGE_SECONDS", None)
        self.app = NinovaMcpApp.__new__(NinovaMcpApp)
        self.app.tracking_state_path = Path(directory.name) / "tracking-state.json"
        self.app.list_courses = Mock(return_value={
            "courses": [CURRENT, OLD], "enrollment_coverage": {"status": "complete"},
        })
        self.app._collect_course_snapshot = Mock(side_effect=lambda course, **kwargs: snapshot(course, None))
        self.app._registered_rows_for_course_lookup = Mock(return_value=REGISTERED)

    def read_urls(self) -> list[str]:
        return [call.args[0]["url"] for call in self.app._collect_course_snapshot.call_args_list]

    def test_first_sync_skips_a_class_obs_does_not_list(self) -> None:
        result = self.app.sync_all_courses()
        self.assertEqual(self.read_urls(), [CURRENT["url"]])
        self.assertEqual(result["skipped_past_term_courses"][0]["signal"], "obs_registration")
        self.assertEqual(result["obs_registration_check"], "used")
        state = load_tracking_state(self.app.tracking_state_path)
        self.assertNotIn(OLD["url"], state["courses"])
        self.assertIn(OLD["url"], state["skipped_courses"])
        # The skipped class is not reported as missing from the snapshot.
        self.app._course_cache = Mock()
        self.app._course_cache.get.return_value = [CURRENT, OLD]
        self.assertFalse(self.app._tracked_course_set_check(state)["differs"])

    def test_include_past_terms_reads_everything(self) -> None:
        self.app.sync_all_courses(include_past_terms=True)
        self.assertEqual(self.read_urls(), [CURRENT["url"], OLD["url"]])
        self.app._registered_rows_for_course_lookup.assert_not_called()
        state = load_tracking_state(self.app.tracking_state_path)
        self.assertEqual(state["skipped_courses"], {})

    def test_unreadable_obs_falls_back_to_reading_everything(self) -> None:
        self.app._registered_rows_for_course_lookup = Mock(side_effect=RuntimeError("down"))
        result = self.app.sync_all_courses()
        self.assertEqual(self.read_urls(), [CURRENT["url"], OLD["url"]])
        self.assertEqual(result["obs_registration_check"], "unavailable")

    def test_a_stored_class_obs_drops_is_left_out_of_deadlines(self) -> None:
        self.app._registered_rows_for_course_lookup = Mock(return_value=None)
        self.app.sync_all_courses()
        self.app._registered_rows_for_course_lookup = Mock(return_value=REGISTERED)
        self.app.sync_all_courses()
        state = load_tracking_state(self.app.tracking_state_path)
        self.assertEqual(state["courses"][OLD["url"]]["past_term_skipped"]["signal"], "obs_registration")
        result = self.app.get_upcoming_deadlines()
        self.assertEqual([item["course"]["url"] for item in result["deadlines"]], [CURRENT["url"]])
        self.assertEqual(result["excluded_past_term_courses"][0]["url"], OLD["url"])
        self.assertEqual(len(self.app.get_upcoming_deadlines(include_past_terms=True)["deadlines"]), 2)


if __name__ == "__main__":
    unittest.main()
