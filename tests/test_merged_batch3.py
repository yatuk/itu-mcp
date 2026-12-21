"""Merged planning/public/library tools: each mode returns its old tool's result.

Every call goes through the MCP layer (register_tools + call_tool) with the
old method replaced by a mock, so the test proves the selector, the argument
mapping (old defaults included) and that the old result comes back unchanged.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from typing import Any
from unittest.mock import patch

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from ninova_mcp.server import NinovaMcpApp, register_tools

# (tool, arguments, old method, expected call args, expected call kwargs)
CASES: list[tuple[str, dict[str, Any], str, tuple[Any, ...], dict[str, Any]]] = [
    ("gpa", {"mode": "term", "semester": "202520"}, "obs_calculate_gpa", (),
     {"semester": "202520", "projected_grades": None, "include_official": True}),
    ("gpa", {"mode": "simulate", "default_grade": "BB", "target_gpa": 2.5}, "obs_simulate_cumulative_gpa", (),
     {"projected_grades": None, "default_grade": "BB", "extra_courses": None, "semester": None, "target_gpa": 2.5}),
    ("gpa", {"mode": "target", "current_gpa": 2.0, "current_credits": 60, "target_gpa": 2.5, "future_credits": 18},
     "calculate_target_gpa", (),
     {"current_gpa": 2.0, "current_credits": 60, "target_gpa": 2.5, "future_credits": 18, "retakes": None}),
    ("degree_plan", {"mode": "faculties"}, "list_degree_faculties", (), {}),
    ("degree_plan", {"mode": "programs", "faculty_id": 12}, "list_degree_programs", (12, "lisans"), {}),
    ("degree_plan", {"mode": "plan", "faculty_id": 12, "program_code": "BLG"}, "build_degree_plan", (12, "BLG"),
     {"plan_type": "lisans", "plan_id": None, "latest": True}),
    ("course_prerequisites", {"mode": "graph", "course_code": "BLG 223E"}, "obs_get_course_prerequisites",
     ("BLG 223E",), {"direction": "prerequisites", "max_depth": 1}),
    ("course_prerequisites", {"mode": "page", "brans_kodu": "BLG", "ders_no": 4901},
     "get_public_course_prerequisites", ("BLG", 4901), {}),
    ("course_prerequisites", {"mode": "page", "course_code": "blg223e"},
     "get_public_course_prerequisites", ("BLG", "223E"), {}),
    ("seat_watch", {"action": "add", "crns": ["12469"], "department_code": "BLG"}, "watch_course_sections",
     (["12469"],), {"department_code": "BLG", "program_type": None}),
    ("seat_watch", {"action": "remove", "stale_only": True}, "unwatch_course_sections", (),
     {"crns": None, "stale_only": True, "clear_all": False}),
    ("seat_watch_status", {"mode": "list"}, "list_watched_course_sections", (), {}),
    ("seat_watch_status", {"mode": "check"}, "check_watched_course_sections", (), {}),
    ("export_ics", {"kind": "course", "crns": ["12469"], "department_codes": ["BLG"]},
     "export_course_schedule_ics", (["12469"], ["BLG"]), {"program_type": "LS", "term_start": None, "term_end": None}),
    ("export_ics", {"kind": "exam", "course_codes": ["BLG 223E"]}, "export_exam_schedule_ics", (["BLG 223E"],), {}),
    ("library_item", {"mode": "record", "record_id": "SD_ILS:1"}, "library_get_item", ("SD_ILS:1",), {}),
    ("library_item", {"mode": "availability", "record_id": "SD_ILS:1"}, "library_check_availability",
     ("SD_ILS:1",), {}),
    ("library_account", {"kind": "account"}, "library_get_account", (), {}),
    ("library_account", {"kind": "loans"}, "library_list_loans", (), {}),
]

# (tool, arguments) where a parameter belongs to another mode, or a needed one is missing.
WRONG: list[tuple[str, dict[str, Any], str]] = [
    ("gpa", {"mode": "term", "current_gpa": 2.0}, "current_gpa"),
    ("gpa", {"mode": "simulate", "include_official": False}, "include_official"),
    ("gpa", {"mode": "target", "semester": "202520"}, "semester"),
    ("gpa", {"mode": "target", "current_gpa": 2.0}, "current_credits"),
    ("degree_plan", {"mode": "faculties", "faculty_id": 12}, "faculty_id"),
    ("degree_plan", {"mode": "programs", "program_code": "BLG", "faculty_id": 12}, "program_code"),
    ("degree_plan", {"mode": "plan", "faculty_id": 12}, "program_code"),
    ("course_prerequisites", {"mode": "graph", "course_code": "BLG 223E", "ders_no": "223E"}, "ders_no"),
    ("course_prerequisites", {"mode": "page", "course_code": "BLG 223E", "direction": "both"}, "direction"),
    ("seat_watch", {"action": "add", "crns": ["12469"], "clear_all": True}, "clear_all"),
    ("seat_watch", {"action": "remove", "crns": ["12469"], "department_code": "BLG"}, "department_code"),
    ("seat_watch", {"action": "add"}, "crns"),
    ("export_ics", {"kind": "exam", "course_codes": ["BLG 223E"], "crns": ["12469"]}, "crns"),
    ("export_ics", {"kind": "course", "crns": ["12469"], "department_codes": ["BLG"], "course_codes": ["X"]},
     "course_codes"),
]


class MergedBatch3Tests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, {"NINOVA_STATE_DIR": temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.app = NinovaMcpApp()

    def server(self, name: str) -> FastMCP:
        server = FastMCP("merged-batch3")
        register_tools(server, self.app, [name])
        return server

    def test_each_mode_returns_the_old_tool_result(self) -> None:
        for tool, arguments, old, args, kwargs in CASES:
            with self.subTest(tool=tool, arguments=arguments):
                old_result = {"from": old, "rows": [1, 2]}
                with patch.object(self.app, old, return_value=old_result) as mock:
                    _, structured = asyncio.run(self.server(tool).call_tool(tool, arguments))
                mock.assert_called_once_with(*args, **kwargs)
                # The registration marks the result in place; the payload is the old dict itself.
                self.assertEqual(structured["result"], old_result)
                self.assertEqual(structured["result"]["from"], old)

    def test_a_parameter_of_another_mode_is_refused(self) -> None:
        for tool, arguments, name in WRONG:
            with self.subTest(tool=tool, arguments=arguments):
                with self.assertRaisesRegex(ToolError, name):
                    asyncio.run(self.server(tool).call_tool(tool, arguments))
                selector = {key: arguments[key] for key in ("mode", "kind", "action") if key in arguments}
                rest = {key: value for key, value in arguments.items() if key not in selector}
                with self.assertRaisesRegex(ValueError, name):
                    getattr(self.app, tool)(*selector.values(), **rest)

    def test_unknown_selector_is_refused_by_the_schema(self) -> None:
        for tool, selector in (
            ("gpa", "mode"), ("degree_plan", "mode"), ("course_prerequisites", "mode"),
            ("seat_watch", "action"), ("seat_watch_status", "mode"), ("export_ics", "kind"),
            ("library_account", "kind"),
        ):
            with self.subTest(tool=tool), self.assertRaises(ToolError):
                asyncio.run(self.server(tool).call_tool(tool, {selector: "nope"}))
        with self.assertRaisesRegex(ValueError, "mode must be one of"):
            self.app.library_item("nope", "SD_ILS:1")

    def test_gpa_keeps_numeric_validation(self) -> None:
        server = self.server("gpa")
        for bad in ({"current_gpa": 4.5}, {"current_credits": -1}, {"future_credits": 0}, {"target_gpa": -0.1}):
            arguments = {"mode": "target", "current_gpa": 2.0, "current_credits": 60, "target_gpa": 2.5,
                         "future_credits": 18, **bad}
            with self.subTest(bad=bad), patch.object(self.app, "calculate_target_gpa") as mock:
                with self.assertRaises(ToolError):
                    asyncio.run(server.call_tool("gpa", arguments))
                mock.assert_not_called()
        schema = asyncio.run(server.list_tools())[0].inputSchema["properties"]
        current = next(option for option in schema["current_gpa"]["anyOf"] if option.get("type") == "number")
        self.assertEqual((current["minimum"], current["maximum"]), (0, 4))


if __name__ == "__main__":
    unittest.main()
