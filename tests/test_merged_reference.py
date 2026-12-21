"""Merged reference tools: archive, campus, akademi, parttime, hocametre, Kovan reads.

Each mode is called through the MCP protocol and must return what the tool it
replaced returned. The old methods are replaced by recorders so the test sees
which one a mode reaches and with which arguments.
"""

from __future__ import annotations

import asyncio
import unittest
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from ninova_mcp.server import NinovaMcpApp
from ninova_mcp.server_build import register_tools
from ninova_mcp.tool_registry import (
    KOVAN_READ_TOOL_NAMES,
    LOCAL_TOOL_NAMES,
    REMOTE_EXCLUDED_TOOLS,
    REMOTE_TOOL_NAMES,
)
from ninova_mcp.toolsets import TOOLSETS

NEW_TOOLS = [
    "archive_meta", "archive_course", "archive_sections", "archive_find", "campus_info",
    "akademi", "parttime", "hocametre_instructors", "kovan_browse", "kovan_info",
]
OLD_TOOLS = [
    "archive_list_terms", "archive_status", "archive_list_branches", "archive_course_history",
    "archive_who_taught", "archive_fill_rate", "archive_grade_distribution", "archive_course_catalog",
    "archive_course_unlocks", "archive_compare_terms", "archive_term_sections", "archive_search_sections",
    "archive_exam_schedule", "archive_search_courses", "archive_instructor_courses",
    "get_shuttle_schedule", "search_campus_locations", "get_sports_facility_hours",
    "akademi_search_people", "akademi_get_profile", "akademi_stats",
    "parttime_list_announcements", "parttime_get_rules", "parttime_list_units",
    "hocametre_search_instructors", "hocametre_get_instructor", "hocametre_lookup_instructors",
    "kovan_list", "kovan_search", "kovan_get_quota", "kovan_list_shares",
]


def _recorder(name: str) -> Any:
    def call(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"old_tool": name, "args": list(args), "kwargs": kwargs}
    return call


def make_app() -> NinovaMcpApp:
    app = NinovaMcpApp.__new__(NinovaMcpApp)
    for name in OLD_TOOLS:
        setattr(app, name, _recorder(name))
    return app


def call(app: NinovaMcpApp, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        mcp = FastMCP("merged-reference")
        register_tools(mcp, app, [tool])
        _content, data = await mcp.call_tool(tool, arguments)
        return data.get("result", data)

    return asyncio.run(run())


class Cases(unittest.TestCase):
    def check(self, tool: str, arguments: dict[str, Any], old: str, args: list[Any], kwargs: dict[str, Any]) -> None:
        result = call(make_app(), tool, arguments)
        self.assertEqual(result["old_tool"], old)
        self.assertEqual(result["args"], args)
        self.assertEqual(result["kwargs"], kwargs)

    def refuse(self, tool: str, arguments: dict[str, Any], *fragments: str) -> None:
        with self.assertRaises(ToolError) as caught:
            call(make_app(), tool, arguments)
        for fragment in fragments:
            self.assertIn(fragment, str(caught.exception))


class RegistrationTests(unittest.TestCase):
    def test_new_tools_replace_old_ones(self) -> None:
        for name in NEW_TOOLS:
            self.assertIn(name, LOCAL_TOOL_NAMES)
        for name in OLD_TOOLS:
            self.assertNotIn(name, LOCAL_TOOL_NAMES)
            self.assertFalse(any(name in group[1] for group in TOOLSETS.values()), name)

    def test_kovan_reads_stay_remote_excluded(self) -> None:
        for name in ("kovan_browse", "kovan_info"):
            self.assertIn(name, KOVAN_READ_TOOL_NAMES)
            self.assertIn(name, REMOTE_EXCLUDED_TOOLS)
            self.assertNotIn(name, REMOTE_TOOL_NAMES)
        self.assertIn("hocametre_instructors", REMOTE_EXCLUDED_TOOLS)

    def test_archive_description_keeps_the_coverage_note(self) -> None:
        from ninova_mcp.tool_compact import shorten_description
        from ninova_mcp.tool_registry import TOOLS

        for tool in TOOLS:
            if tool["name"] in ("archive_course", "archive_sections", "archive_find"):
                self.assertIn("coverage", shorten_description(tool["description"]), tool["name"])


class ArchiveTests(Cases):
    def test_meta_modes(self) -> None:
        self.check("archive_meta", {"kind": "terms"}, "archive_list_terms", [], {})
        self.check("archive_meta", {"kind": "status"}, "archive_status", [], {})
        self.check("archive_meta", {"kind": "branches", "term": 202610}, "archive_list_branches", [202610], {})

    def test_meta_refusals(self) -> None:
        self.refuse("archive_meta", {"kind": "terms", "term": "2025-2026-guz"}, "term", "terms")
        self.refuse("archive_meta", {"kind": "branches"}, "term is required", "branches")

    def test_course_views(self) -> None:
        code = {"course_code": "BLG 223E"}
        self.check("archive_course", {"view": "history", **code}, "archive_course_history", ["BLG 223E"], {"limit_terms": 10})
        self.check("archive_course", {"view": "history", **code, "limit_terms": 3}, "archive_course_history", ["BLG 223E"], {"limit_terms": 3})
        self.check("archive_course", {"view": "instructors", **code}, "archive_who_taught", ["BLG 223E"], {"limit_terms": None})
        self.check("archive_course", {"view": "fill_rate", "crn": 12345}, "archive_fill_rate", [], {"crn": 12345, "course_code": None, "term": None})
        self.check("archive_course", {"view": "fill_rate", **code, "term": "2025-2026-guz"}, "archive_fill_rate", [], {"crn": None, "course_code": "BLG 223E", "term": "2025-2026-guz"})
        self.check(
            "archive_course", {"view": "grades", **code}, "archive_grade_distribution", ["BLG 223E"],
            {"term": None, "include_percentages": False, "limit_terms": 6},
        )
        self.check(
            "archive_course", {"view": "grades", **code, "include_percentages": True, "limit_terms": 2, "term": 202610},
            "archive_grade_distribution", ["BLG 223E"], {"term": 202610, "include_percentages": True, "limit_terms": 2},
        )
        self.check("archive_course", {"view": "catalog", **code}, "archive_course_catalog", ["BLG 223E"], {})
        self.check("archive_course", {"view": "unlocks", **code}, "archive_course_unlocks", ["BLG 223E"], {})
        self.check(
            "archive_course", {"view": "compare", **code, "term_a": "2024-2025-guz", "term_b": 202610},
            "archive_compare_terms", ["BLG 223E", "2024-2025-guz", 202610], {},
        )

    def test_course_refusals(self) -> None:
        self.refuse("archive_course", {"view": "catalog", "course_code": "BLG 223E", "term": "2025-2026-guz"}, "term", "catalog")
        self.refuse("archive_course", {"view": "history", "course_code": "BLG 223E", "crn": 1}, "crn", "history")
        self.refuse("archive_course", {"view": "grades", "course_code": "BLG 223E", "term_a": "x"}, "term_a", "grades")
        self.refuse("archive_course", {"view": "history"}, "course_code is required")
        self.refuse("archive_course", {"view": "compare", "course_code": "BLG 223E"}, "term_a", "compare")

    def test_sections_modes(self) -> None:
        self.check(
            "archive_sections", {"mode": "term", "term": "2025-2026-guz", "branch": "BLG", "instructor": "x"},
            "archive_term_sections", ["2025-2026-guz"],
            {"branch": "BLG", "course_code": None, "instructor": "x", "limit": 40},
        )
        self.check(
            "archive_sections", {"mode": "search", "course_name": "yazılım", "day": "Sal"},
            "archive_search_sections", [],
            {"term": None, "course_code": None, "course_name": "yazılım", "instructor": None, "day": "Sal", "limit": 40},
        )
        self.check(
            "archive_sections", {"mode": "exams", "term": 202610, "branch": "BLG"},
            "archive_exam_schedule", [202610], {"branch": "BLG", "course_code": None, "limit": 100},
        )

    def test_sections_refusals(self) -> None:
        self.refuse("archive_sections", {"mode": "term", "term": "2025-2026-guz", "day": "Sal"}, "day", "term")
        self.refuse("archive_sections", {"mode": "exams", "term": "2025-2026-guz", "instructor": "x"}, "instructor", "exams")
        self.refuse("archive_sections", {"mode": "search", "branch": "BLG"}, "branch", "search")
        self.refuse("archive_sections", {"mode": "exams"}, "term is required")

    def test_find_kinds(self) -> None:
        self.check("archive_find", {"kind": "courses", "query": "yazilim"}, "archive_search_courses", ["yazilim"], {"limit": 20})
        self.check("archive_find", {"kind": "instructor", "query": "Şahin", "limit": 5}, "archive_instructor_courses", ["Şahin"], {"limit": 5})


class SiteTests(Cases):
    def test_campus_info(self) -> None:
        self.check("campus_info", {"kind": "shuttle", "route": "ring"}, "get_shuttle_schedule", [], {"route": "ring", "day_type": None})
        self.check("campus_info", {"kind": "locations", "query": "BBB"}, "search_campus_locations", ["BBB"], {})
        self.check("campus_info", {"kind": "sports", "facility": "yüzme"}, "get_sports_facility_hours", ["yüzme"], {})
        self.refuse("campus_info", {"kind": "sports", "route": "ring"}, "route", "sports")
        self.refuse("campus_info", {"kind": "shuttle", "query": "BBB"}, "query", "shuttle")

    def test_akademi(self) -> None:
        self.check("akademi", {"mode": "search", "query": "ali", "faculty": "bilgisayar"}, "akademi_search_people", ["ali"], {"faculty": "bilgisayar", "limit": 20})
        self.check("akademi", {"mode": "search", "faculty": "bilgisayar"}, "akademi_search_people", [""], {"faculty": "bilgisayar", "limit": 20})
        self.check("akademi", {"mode": "profile", "username_or_url": "abc"}, "akademi_get_profile", ["abc"], {"include_courses": True})
        self.check("akademi", {"mode": "stats"}, "akademi_stats", [], {})
        self.refuse("akademi", {"mode": "stats", "query": "ali"}, "query", "stats")
        self.refuse("akademi", {"mode": "profile", "username_or_url": "abc", "limit": 3}, "limit", "profile")
        self.refuse("akademi", {"mode": "profile"}, "username_or_url is required")

    def test_parttime(self) -> None:
        self.check("parttime", {"kind": "announcements"}, "parttime_list_announcements", [], {"limit": 30})
        self.check("parttime", {"kind": "rules"}, "parttime_get_rules", [], {})
        self.check("parttime", {"kind": "units", "query": "kütüphane"}, "parttime_list_units", ["kütüphane"], {})
        self.refuse("parttime", {"kind": "rules", "limit": 5}, "limit", "rules")
        self.refuse("parttime", {"kind": "announcements", "query": "x"}, "query", "announcements")

    def test_hocametre_instructors(self) -> None:
        self.check("hocametre_instructors", {"mode": "search", "query": "ahmet"}, "hocametre_search_instructors", ["ahmet"], {"limit": 10})
        self.check(
            "hocametre_instructors", {"mode": "profile", "slug": "ahmet-x"}, "hocametre_get_instructor", ["ahmet-x"],
            {"include_comments": True, "comment_limit": 5},
        )
        self.check(
            "hocametre_instructors", {"mode": "lookup", "names": ["Ahmet X"]}, "hocametre_lookup_instructors", [["Ahmet X"]],
            {"include_comments": False, "comment_limit": 3},
        )
        self.refuse("hocametre_instructors", {"mode": "search", "query": "ahmet", "slug": "a"}, "slug", "search")
        self.refuse("hocametre_instructors", {"mode": "lookup", "names": ["Ahmet X"], "limit": 2}, "limit", "lookup")
        self.refuse("hocametre_instructors", {"mode": "profile"}, "slug is required")

    def test_kovan_reads(self) -> None:
        self.check("kovan_browse", {"mode": "list"}, "kovan_list", ["/"], {"depth": 1})
        self.check("kovan_browse", {"mode": "list", "path": "/Belgeler", "depth": 0}, "kovan_list", ["/Belgeler"], {"depth": 0})
        self.check("kovan_browse", {"mode": "search", "query": "rapor", "path": "/Belgeler"}, "kovan_search", ["rapor", "/Belgeler"], {})
        self.refuse("kovan_browse", {"mode": "search", "query": "rapor", "depth": 0}, "depth", "search")
        self.refuse("kovan_browse", {"mode": "list", "query": "rapor"}, "query", "list")
        self.check("kovan_info", {"kind": "quota"}, "kovan_get_quota", [], {})
        self.check("kovan_info", {"kind": "shares"}, "kovan_list_shares", [], {})


if __name__ == "__main__":
    unittest.main()
