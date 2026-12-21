"""Batch 1 merged tools: each mode returns what its old tool returned.

Every call goes through the MCP tool layer (FastMCP.call_tool), with the old
tool methods replaced by recorders, so the test proves the dispatch and the
published signature, not the old tools' own parsing (they have their own tests).
"""

from __future__ import annotations

import asyncio
import unittest
from typing import Any
from unittest.mock import Mock

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from ninova_mcp.server import NinovaMcpApp, register_tools

NEW_TOOLS = [
    "get_course", "get_dashboard_feed", "page_snapshot", "auth_status",
    "mail_list", "mail_read", "moodle_get_course",
]


def payload(name: str) -> dict[str, Any]:
    return {"from": name, "items": [1, 2]}


class MergedBatch1Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = NinovaMcpApp.__new__(NinovaMcpApp)
        self.server = FastMCP("merged-batch1")
        register_tools(self.server, self.app, NEW_TOOLS)

    def fake(self, name: str) -> Mock:
        mock = Mock(return_value=payload(name))
        setattr(self.app, name, mock)
        return mock

    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        _, structured = asyncio.run(self.server.call_tool(tool, arguments))
        return structured["result"]

    def assert_returns(self, tool: str, arguments: dict[str, Any], old: str) -> Mock:
        mock = self.fake(old)
        result = self.call(tool, arguments)
        for key, value in payload(old).items():
            self.assertEqual(result[key], value)
        mock.assert_called_once()
        return mock

    def assert_refused(self, tool: str, arguments: dict[str, Any], *words: str) -> None:
        with self.assertRaises(ToolError) as raised:
            asyncio.run(self.server.call_tool(tool, arguments))
        for word in words:
            self.assertIn(word, str(raised.exception))

    def test_get_course_every_section(self) -> None:
        cases = {
            "announcements": ("get_course_announcements", {"include_full_text": True, "limit": 7, "compact": True}),
            "assignments": ("get_course_assignments", {"limit": 5, "include_details": False, "compact": True}),
            "attendance": ("get_course_attendance", {}),
            "class_files": ("get_course_class_files", {"recursive": False, "max_depth": 1, "compact": True}),
            "lesson_files": ("get_course_lesson_files", {"recursive": True, "max_depth": 2}),
            "info": ("get_course_info", {}),
            "sections": ("get_course_sections", {}),
            "grades": ("get_course_grades", {}),
            "message_board": ("get_course_message_board", {"include_thread_details": True, "limit": 3}),
            "remote_learning": ("get_course_remote_learning", {}),
            "overview": ("get_course_overview", {
                "refresh": True, "file_max_depth": 2, "include_assignment_details": True, "compact": True,
            }),
        }
        for section, (old, extra) in cases.items():
            with self.subTest(section=section):
                mock = self.assert_returns("get_course", {"course": 30202, "section": section, **extra}, old)
                mock.assert_called_once_with(30202, **extra)

    def test_get_course_leaves_old_defaults_to_the_old_tool(self) -> None:
        mock = self.assert_returns("get_course", {"course": "FIZ 102E", "section": "assignments"}, "get_course_assignments")
        mock.assert_called_once_with("FIZ 102E")

    def test_get_course_refuses_another_sections_parameter(self) -> None:
        self.assert_refused("get_course", {"course": "X", "section": "grades", "limit": 5}, "limit", "grades")
        self.assert_refused("get_course", {"course": "X", "section": "announcements", "refresh": True}, "refresh")

    def test_get_dashboard_feed(self) -> None:
        mock = self.assert_returns(
            "get_dashboard_feed", {"kind": "announcements", "include_full_text": True}, "get_dashboard_announcements",
        )
        mock.assert_called_once_with(limit=20, include_full_text=True)
        mock = self.assert_returns(
            "get_dashboard_feed", {"kind": "assignments", "limit": 4, "include_details": False},
            "get_dashboard_assignments",
        )
        mock.assert_called_once_with(limit=4, include_details=False)
        self.assert_refused("get_dashboard_feed", {"kind": "assignments", "include_full_text": True}, "include_full_text")
        self.assert_refused("get_dashboard_feed", {"kind": "announcements", "include_details": True}, "include_details")

    def test_page_snapshot(self) -> None:
        mock = self.assert_returns("page_snapshot", {"url": "/Sinif/1.2", "mode": "save", "label": "a"}, "snapshot_page")
        mock.assert_called_once_with("/Sinif/1.2", label="a")
        mock = self.assert_returns(
            "page_snapshot", {"url": "/Sinif/1.2", "mode": "diff", "snapshot_path": "s.json"}, "diff_snapshot",
        )
        mock.assert_called_once_with("/Sinif/1.2", snapshot_path="s.json", label=None)
        self.assert_refused("page_snapshot", {"url": "/x", "mode": "save", "snapshot_path": "s.json"}, "snapshot_path")

    def test_auth_status(self) -> None:
        self.assert_returns("auth_status", {}, "_ninova_auth_status")
        self.assert_returns("auth_status", {"service": "ninova"}, "_ninova_auth_status")
        self.assert_returns("auth_status", {"service": "obs"}, "obs_auth_status")
        with self.assertRaises(ToolError):
            asyncio.run(self.server.call_tool("auth_status", {"service": "moodle"}))

    def test_mail_list(self) -> None:
        mock = self.assert_returns("mail_list", {"kind": "sent", "since_days": 0, "limit": 1}, "mail_list_sent")
        mock.assert_called_once_with(since_days=0, limit=1)
        mock = self.assert_returns("mail_list", {"kind": "sent"}, "mail_list_sent")
        mock.assert_called_once_with()
        mock = self.assert_returns("mail_list", {"kind": "folders"}, "mail_list_folders")
        mock.assert_called_once_with()
        self.assert_refused("mail_list", {"kind": "folders", "limit": 3}, "limit", "folders")

    def test_mail_read(self) -> None:
        mock = self.assert_returns("mail_read", {"uid": "12"}, "mail_get_message")
        mock.assert_called_once_with("12", mailbox="INBOX")
        mock = self.assert_returns("mail_read", {"uid": "12", "mailbox": "SENT", "max_chars": 2000}, "mail_get_message")
        mock.assert_called_once_with("12", mailbox="SENT", max_chars=2000)
        mock = self.assert_returns(
            "mail_read", {"uid": "12", "mode": "thread", "max_messages": 3, "max_chars": 900}, "mail_get_thread",
        )
        mock.assert_called_once_with("12", mailbox="INBOX", max_chars=900, max_messages=3)
        self.assert_refused("mail_read", {"uid": "12", "max_messages": 3}, "max_messages", "message")

    def test_moodle_get_course(self) -> None:
        self.app._moodle = Mock()
        self.app._moodle.get_course.return_value = payload("contents")
        result = self.call("moodle_get_course", {"course_id": "123"})
        self.assertEqual(result["from"], "contents")
        self.app._moodle.get_course.assert_called_once_with("123")
        self.app._moodle.get_announcements.return_value = payload("announcements")
        result = self.call("moodle_get_course", {"course_id": "123", "section": "announcements", "limit": 2})
        self.assertEqual(result["from"], "announcements")
        self.app._moodle.get_announcements.assert_called_once_with("123", limit=2)
        self.app._moodle.get_announcements.reset_mock()
        self.call("moodle_get_course", {"course_id": "123", "section": "announcements"})
        self.app._moodle.get_announcements.assert_called_once_with("123", limit=5)
        self.assert_refused("moodle_get_course", {"course_id": "123", "limit": 2}, "limit", "contents")

    def test_selectors_are_published_as_enums(self) -> None:
        tools = {tool.name: tool for tool in asyncio.run(self.server.list_tools())}
        expected = {
            ("get_course", "section"): 11,
            ("get_dashboard_feed", "kind"): 2,
            ("page_snapshot", "mode"): 2,
            ("auth_status", "service"): 2,
            ("mail_list", "kind"): 2,
            ("mail_read", "mode"): 2,
            ("moodle_get_course", "section"): 2,
        }
        for (tool, selector), count in expected.items():
            with self.subTest(tool=tool):
                self.assertEqual(len(tools[tool].inputSchema["properties"][selector]["enum"]), count)


if __name__ == "__main__":
    unittest.main()
