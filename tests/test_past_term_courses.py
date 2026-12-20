"""Courses of a past term (old internship classes) are left out of syncs and deadlines by default."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from ninova_mcp.server import NinovaMcpApp
from ninova_mcp.tracking import (
    SNAPSHOT_SCOPES,
    load_tracking_state,
    past_term_courses,
    save_tracking_state,
    snapshot_freshness,
)

BASE = "https://ninova.itu.edu.tr"
NOW = datetime.now(tz=UTC)
CURRENT = {"code": "ZZT 101", "title": "Sentetik Ders", "url": f"{BASE}/Sinif/9.1"}
OLD = {"code": "ZZT 500", "title": "Sentetik Staj", "url": f"{BASE}/Sinif/9.2"}
TERMS = {CURRENT["url"]: "2030-2031 Güz Dönemi", OLD["url"]: "2029-2030 Yaz Dönemi"}


def snapshot(course: dict, term: str | None) -> dict:
    due = (NOW + timedelta(days=3)).astimezone().replace(microsecond=0).isoformat()
    return {
        "course": course, "captured_at": NOW.isoformat(), "errors": [],
        "coverage": {scope: {"status": "complete"} for scope in SNAPSHOT_SCOPES},
        "overview": {
            "sections": [], "info": {"class_meta": {"Dönem": term} if term else {}},
            "announcements": [],
            "assignments": [{
                "title": f"Odev {course['code']}", "url": course["url"] + "/Odev/1", "submission_end_iso": due,
                "requested_file_count": 1, "uploaded_file_count": 0,
            }],
            "class_files": [], "lesson_files": [], "grades": {"grades": []},
            "message_board": {"topics": []}, "attendance": {"weeks": []},
            "remote_learning": {"active_sessions": [], "past_sessions": []},
        },
    }


class PastTermTests(unittest.TestCase):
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
        self.app._collect_course_snapshot = Mock(
            side_effect=lambda course, **kwargs: snapshot(course, TERMS[course["url"]])
        )

    def read_urls(self) -> list[str]:
        return [call.args[0]["url"] for call in self.app._collect_course_snapshot.call_args_list]

    def test_first_sync_reads_everything_then_past_terms_are_skipped(self) -> None:
        self.app.sync_all_courses()
        self.assertEqual(self.read_urls(), [CURRENT["url"], OLD["url"]])
        self.app._collect_course_snapshot.reset_mock()

        result = self.app.sync_all_courses()
        self.assertEqual(self.read_urls(), [CURRENT["url"]])
        self.assertEqual(result["skipped_past_term_courses"][0]["term"], "2029-2030-yaz")
        self.assertEqual(result["errors"], [])
        state = load_tracking_state(self.app.tracking_state_path)
        self.assertIn(OLD["url"], state["courses"])
        self.assertTrue(state["courses"][OLD["url"]]["past_term_skipped"])

        self.app._collect_course_snapshot.reset_mock()
        self.app.sync_all_courses(include_past_terms=True)
        self.assertEqual(self.read_urls(), [CURRENT["url"], OLD["url"]])
        state = load_tracking_state(self.app.tracking_state_path)
        self.assertNotIn("past_term_skipped", state["courses"][OLD["url"]])

    def test_deadlines_leave_past_terms_out_unless_asked(self) -> None:
        self.app.sync_all_courses()
        result = self.app.get_upcoming_deadlines()
        self.assertEqual([item["course"]["url"] for item in result["deadlines"]], [CURRENT["url"]])
        self.assertEqual(result["excluded_past_term_courses"][0]["url"], OLD["url"])
        included = self.app.get_upcoming_deadlines(include_past_terms=True)
        self.assertEqual(len(included["deadlines"]), 2)
        self.assertNotIn("excluded_past_term_courses", included)

    def test_a_skipped_course_does_not_make_the_snapshot_stale(self) -> None:
        old_stamp = (NOW - timedelta(days=60)).isoformat()
        save_tracking_state(self.app.tracking_state_path, {
            "version": 2, "last_sync_at": NOW.isoformat(), "updates": [],
            "courses": {
                CURRENT["url"]: {"course": CURRENT, "synced_at": NOW.isoformat(), "snapshot": snapshot(CURRENT, TERMS[CURRENT["url"]])},
                OLD["url"]: {
                    "course": OLD, "synced_at": old_stamp, "snapshot": snapshot(OLD, TERMS[OLD["url"]]),
                    "past_term_skipped": {"term": "2029-2030-yaz", "at": NOW.isoformat()},
                },
            },
        })
        state = load_tracking_state(self.app.tracking_state_path)
        self.assertFalse(snapshot_freshness(state, max_age_seconds=3600)["stale"])

    def test_unknown_terms_are_never_counted_as_past(self) -> None:
        state = {"courses": {
            CURRENT["url"]: {"snapshot": snapshot(CURRENT, "2030-2031 Güz Dönemi")},
            OLD["url"]: {"snapshot": snapshot(OLD, None)},
        }}
        self.assertEqual(past_term_courses(state), {})
        state["courses"][OLD["url"]] = {"snapshot": snapshot(OLD, "not a term")}
        self.assertEqual(past_term_courses(state), {})
        state["courses"][OLD["url"]] = {"snapshot": snapshot(OLD, "2030-2031 Bahar Dönemi")}
        self.assertEqual(past_term_courses(state), {CURRENT["url"]: "2030-2031-guz"})


if __name__ == "__main__":
    unittest.main()
