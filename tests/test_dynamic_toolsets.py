"""Dynamic toolsets: list the groups and turn an off group on while the server runs.

Driven through the SDK's in-memory client session, so the tools/list_changed
notification and the advertised capability are checked end to end.
"""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from mcp import types
from mcp.shared.memory import create_connected_server_and_client_session

from ninova_mcp.remote import _selected_remote_tool_names
from ninova_mcp.server import NinovaMcpApp, build_stdio_server
from ninova_mcp.tool_registry import REMOTE_EXCLUDED_TOOLS, STATEFUL_TOOL_NAMES
from ninova_mcp.toolsets import (
    CORE_TOOL_NAMES,
    DEFAULT_TOOLSETS,
    TOOLSET_NAMES,
    TOOLSETS,
    ToolsetError,
    enabled_toolsets,
)

_CLEARED = ("NINOVA_TOOLSETS", "NINOVA_DISABLED_TOOLSETS")


class Session:
    """Result of one scripted client session."""

    def __init__(self) -> None:
        self.capabilities: types.ServerCapabilities | None = None
        self.tools_before: list[str] = []
        self.tools_after: list[str] = []
        self.results: list[types.CallToolResult] = []
        self.notifications: list[Any] = []


def run_session(server: Any, calls: list[tuple[str, dict[str, Any]]]) -> Session:
    out = Session()

    async def on_message(message: Any) -> None:
        if isinstance(message, types.ServerNotification):
            out.notifications.append(message.root)

    async def main() -> None:
        async with create_connected_server_and_client_session(
            server, message_handler=on_message, raise_exceptions=True,
        ) as client:
            out.capabilities = client.get_server_capabilities()
            out.tools_before = [tool.name for tool in (await client.list_tools()).tools]
            for name, arguments in calls:
                out.results.append(await client.call_tool(name, arguments))
            # A round trip so a notification sent during the call is delivered.
            out.tools_after = [tool.name for tool in (await client.list_tools()).tools]

    asyncio.run(main())
    return out


def payload(result: types.CallToolResult) -> dict[str, Any]:
    assert not result.isError, result.content
    return json.loads(result.content[0].text)


class DynamicToolsetsTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        patcher = patch.dict(
            os.environ,
            {"NINOVA_ENV_FILE": str(Path(directory.name) / "missing.env")},
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in _CLEARED:
            os.environ.pop(key, None)

    def test_tools_are_core_local_only_and_enable_is_stateful(self) -> None:
        self.assertLessEqual({"list_toolsets", "enable_toolset"}, CORE_TOOL_NAMES)
        self.assertLessEqual({"list_toolsets", "enable_toolset"}, REMOTE_EXCLUDED_TOOLS)
        self.assertIn("enable_toolset", STATEFUL_TOOL_NAMES)
        self.assertNotIn("list_toolsets", STATEFUL_TOOL_NAMES)
        os.environ["NINOVA_TOOLSETS"] = "all"
        remote = set(_selected_remote_tool_names())
        self.assertFalse({"list_toolsets", "enable_toolset"} & remote)

    def test_list_shows_enabled_flags_under_default_env(self) -> None:
        session = run_session(build_stdio_server(), [("list_toolsets", {})])
        listing = payload(session.results[0])["toolsets"]
        self.assertEqual([item["name"] for item in listing], list(TOOLSET_NAMES))
        for item in listing:
            with self.subTest(toolset=item["name"]):
                expected = item["name"] in DEFAULT_TOOLSETS
                self.assertEqual(item["enabled"], expected)
                self.assertEqual(item["can_enable"], not expected)
                self.assertEqual(item["tool_count"], len(TOOLSETS[item["name"]][1]))
                self.assertTrue(item["example_tools"])
                self.assertTrue(item["description"])

    def test_list_marks_denied_groups_as_not_enableable(self) -> None:
        os.environ["NINOVA_DISABLED_TOOLSETS"] = "kovan"
        session = run_session(build_stdio_server(), [("list_toolsets", {})])
        kovan = next(i for i in payload(session.results[0])["toolsets"] if i["name"] == "kovan")
        self.assertFalse(kovan["enabled"])
        self.assertFalse(kovan["can_enable"])

    def test_enable_adds_tools_and_sends_list_changed(self) -> None:
        library = set(TOOLSETS["library"][1])
        session = run_session(build_stdio_server(), [("enable_toolset", {"name": "Library"})])
        self.assertTrue(session.capabilities.tools.listChanged)
        self.assertFalse(library & set(session.tools_before))
        result = payload(session.results[0])
        self.assertEqual(result["toolset"], "library")
        self.assertEqual(set(result["tools_added"]), library)
        self.assertFalse(result["already_enabled"])
        self.assertTrue(result["list_changed_sent"])
        self.assertEqual(result["persistent_setting"], "NINOVA_TOOLSETS=default,library")
        self.assertIn("persistent_setting", result["note"])
        self.assertIn("restart the client", result["note"])
        self.assertLessEqual(library, set(session.tools_after))
        changed = [n for n in session.notifications if isinstance(n, types.ToolListChangedNotification)]
        self.assertEqual(len(changed), 1)

    def test_enabled_tool_is_callable_and_listed_afterwards(self) -> None:
        session = run_session(
            build_stdio_server(),
            [("enable_toolset", {"name": "library"}), ("list_toolsets", {})],
        )
        library = next(i for i in payload(session.results[1])["toolsets"] if i["name"] == "library")
        self.assertTrue(library["enabled"])
        self.assertFalse(library["can_enable"])

    def test_enabling_an_on_group_adds_nothing_and_sends_nothing(self) -> None:
        session = run_session(build_stdio_server(), [("enable_toolset", {"name": "ninova"})])
        result = payload(session.results[0])
        self.assertTrue(result["already_enabled"])
        self.assertEqual(result["tools_added"], [])
        self.assertNotIn("list_changed_sent", result)
        self.assertFalse(
            [n for n in session.notifications if isinstance(n, types.ToolListChangedNotification)]
        )
        self.assertEqual(session.tools_before, session.tools_after)

    def test_persistent_setting_holds_everything_enabled_so_far(self) -> None:
        calls = [("enable_toolset", {"name": "library"}), ("enable_toolset", {"name": "kovan"}),
                 ("enable_toolset", {"name": "kovan"})]
        second, again = (payload(r) for r in run_session(build_stdio_server(), calls).results[1:])
        name, value = second["persistent_setting"].split("=")
        self.assertEqual(name, "NINOVA_TOOLSETS")
        self.assertEqual(set(enabled_toolsets({name: value})), {*DEFAULT_TOOLSETS, "library", "kovan"})
        self.assertTrue(again["already_enabled"])
        self.assertEqual(again["persistent_setting"], second["persistent_setting"])
        os.environ["NINOVA_TOOLSETS"] = "ninova"
        narrow = payload(run_session(build_stdio_server(), calls[:1]).results[0])
        self.assertEqual(narrow["persistent_setting"], "NINOVA_TOOLSETS=core,ninova,library")

    def test_denied_group_is_refused(self) -> None:
        os.environ["NINOVA_DISABLED_TOOLSETS"] = "kovan"
        session = run_session(build_stdio_server(), [("enable_toolset", {"name": "kovan"})])
        result = session.results[0]
        self.assertTrue(result.isError)
        self.assertIn("NINOVA_DISABLED_TOOLSETS", result.content[0].text)
        self.assertFalse(set(TOOLSETS["kovan"][1]) & set(session.tools_after))
        self.assertFalse(
            [n for n in session.notifications if isinstance(n, types.ToolListChangedNotification)]
        )

    def test_unknown_name_lists_valid_names(self) -> None:
        app = NinovaMcpApp()
        build_stdio_server(app)
        with self.assertRaises(ToolsetError) as caught:
            app.enable_toolset("nope")
        self.assertIn("Valid toolsets:", str(caught.exception))
        self.assertIn("library", str(caught.exception))

    def test_unknown_name_over_the_protocol_is_an_error(self) -> None:
        session = run_session(build_stdio_server(), [("enable_toolset", {"name": "nope"})])
        # The input schema's enum or the tool itself rejects it; either way an error.
        self.assertTrue(session.results[0].isError)

    def test_without_a_running_server_enabling_is_refused(self) -> None:
        app = NinovaMcpApp()
        with self.assertRaises(ToolsetError):
            app.enable_toolset("library")
        with self.assertRaises(ToolsetError) as caught:
            app.enable_toolset("nope")
        self.assertIn("Valid toolsets:", str(caught.exception))
        listing = {i["name"]: i["enabled"] for i in app.list_toolsets()["toolsets"]}
        self.assertTrue(listing["core"])
        self.assertFalse(listing["library"])


if __name__ == "__main__":
    unittest.main()
