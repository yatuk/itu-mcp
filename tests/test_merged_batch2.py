"""Batch 2 of the tool consolidation: obs_get, obs_download, portal_get and the draft view.

Each kind is called through a real FastMCP server and must return what the old
tool method returns for the same arguments. A parameter that belongs to
another kind is refused with a message naming the kind.
"""

from __future__ import annotations

import asyncio
import json
import unittest
from copy import deepcopy
from typing import Any
from unittest.mock import MagicMock, patch

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from ninova_mcp.app_obs import _OBS_DOWNLOAD_METHODS, _OBS_GET_METHODS
from ninova_mcp.app_portal import _PORTAL_GET_METHODS
from ninova_mcp.server import NinovaMcpApp, register_tools
from ninova_mcp.tool_metadata.common import INCLUDE_RAW_DESCRIPTIONS
from ninova_mcp.tool_registry import (
    LOCAL_TOOL_NAMES,
    REMOTE_EXCLUDED_TOOLS,
    STATEFUL_TOOL_NAMES,
    TOOLS,
)

ADDED = {"content_notice", "untrusted_external_content"}

# kind -> (arguments for the merged tool, keyword arguments the old method gets)
OBS_GET_CASES: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "profile": ({"include_raw": True}, {"include_raw": True}),
    "programs": ({}, {}),
    "semesters": ({"include_raw": True}, {"include_raw": True}),
    "advisor": ({}, {}),
    "internships": ({}, {}),
    "contacts": ({"include_sensitive": True}, {"include_sensitive": True}),
    "contact_types": ({}, {}),
    "portal_status": ({}, {}),
    "registration_history": ({"limit": 5, "include_time_check": True}, {"limit": 5, "include_time_check": True}),
    "announcements": ({"announcement_id": 7}, {"announcement_id": 7}),
    "course_surveys": ({"semester": "202610", "course": "FIZ 102"}, {"semester": "202610", "course": "FIZ 102"}),
    "academic_calendar": ({"calendar_type": "Lisans"}, {"calendar_type": "Lisans"}),
    "graduation_ceremony": ({"include_guests": True}, {"include_guests": True}),
    "elective_group_courses": ({"group_id": 55}, {"group_id": 55}),
}
PORTAL_GET_CASES: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "campus_card": ({}, {}),
    "cloud_quota": ({"include_accounts": True}, {"include_accounts": True}),
    "scholarships": ({}, {}),
    "dorm_applications": ({}, {}),
    "internship_announcements": ({"sections": ["rules"]}, {"sections": ["rules"]}),
    "campus_events": ({"limit": 3}, {"limit": 3}),
    "notifications": ({"include_all": True}, {"include_all": True}),
    "help_tickets": ({"query": "x", "include_details": True}, {"query": "x", "include_details": True}),
    "help_ticket": ({"ticket_id": "123"}, {"ticket_id": "123"}),
}


def call(app: NinovaMcpApp, name: str, arguments: dict[str, Any]) -> Any:
    server = FastMCP("batch2")
    register_tools(server, app, [name])
    _content, structured = asyncio.run(server.call_tool(name, arguments))
    result = structured["result"]
    return {key: value for key, value in result.items() if key not in ADDED}


def schema(name: str) -> dict[str, Any]:
    server = FastMCP("batch2-schema")
    register_tools(server, NinovaMcpApp.__new__(NinovaMcpApp), [name])
    return {tool.name: tool.inputSchema for tool in asyncio.run(server.list_tools())}[name]


class DispatchCase(unittest.TestCase):
    def check_kinds(self, tool: str, methods: dict[str, str], cases: dict[str, tuple[dict, dict]]) -> None:
        self.assertEqual(set(cases), set(methods))
        for kind, (arguments, expected_kwargs) in cases.items():
            with self.subTest(tool=tool, kind=kind):
                app = NinovaMcpApp()
                old = MagicMock(return_value={"from": methods[kind], "kind": kind})
                setattr(app, methods[kind], old)
                result = call(app, tool, {"kind": kind, **arguments})
                old.assert_called_once_with(**expected_kwargs)
                self.assertEqual(result, {"from": methods[kind], "kind": kind})

    def check_refused(self, tool: str, arguments: dict[str, Any], message: str) -> None:
        with self.assertRaisesRegex(ToolError, message):
            call(NinovaMcpApp(), tool, arguments)


class ObsGetTests(DispatchCase):
    def test_every_kind_reaches_its_old_method(self) -> None:
        self.check_kinds("obs_get", _OBS_GET_METHODS, OBS_GET_CASES)

    def test_parameters_of_another_kind_are_refused(self) -> None:
        self.check_refused("obs_get", {"kind": "programs", "include_sensitive": True}, "include_sensitive.*kind=programs")
        self.check_refused("obs_get", {"kind": "advisor", "limit": 3}, "limit.*kind=advisor")
        self.check_refused("obs_get", {"kind": "announcements", "include_raw": True}, "include_raw.*kind=announcements")
        self.check_refused("obs_get", {"kind": "profile", "group_id": 5}, "group_id.*kind=profile")
        self.check_refused("obs_get", {"kind": "elective_group_courses"}, "group_id is required")

    def test_profile_and_contacts_stay_redacted_through_the_merged_tool(self) -> None:
        payload = {"kisiselBilgiler": {"adSoyad": "Deniz Örnek", "cepTelefonu": "+90 500 000 00 00"},
                   "iletisimBilgiList": [{"iletisimTipiAdiTR": "Cep", "degeri": "+90 500 000 00 01"}]}
        for switch, include in (("0", False), ("0", True), ("1", False)):
            for kind, old in (("profile", "obs_get_profile"), ("contacts", "obs_get_contacts")):
                with self.subTest(kind=kind, switch=switch, include=include), \
                        patch.dict("os.environ", {"NINOVA_ALLOW_SENSITIVE_OUTPUT": switch}):
                    app = NinovaMcpApp()
                    app._client = MagicMock()
                    app._obs = MagicMock()
                    app._obs.get_profile.return_value = deepcopy(payload)
                    app._obs.get_contacts.return_value = deepcopy(payload)
                    merged = call(app, "obs_get", {"kind": kind, "include_sensitive": include})
                    direct = getattr(app, old)(include_sensitive=include)
                    self.assertEqual(merged, direct)
                    rendered = json.dumps(merged, ensure_ascii=False)
                    self.assertNotIn("+90 500", rendered)
                    self.assertEqual(merged["redacted_fields"], ["kisiselBilgiler.cepTelefonu", "iletisimBilgiList: Cep"])

    def test_redaction_parameters_keep_their_descriptions(self) -> None:
        properties = schema("obs_get")["properties"]
        self.assertEqual(properties["include_raw"]["description"], INCLUDE_RAW_DESCRIPTIONS["obs_get"])
        self.assertIs(properties["include_raw"]["default"], False)
        self.assertEqual(
            properties["include_sensitive"]["description"],
            "Include the redacted fields (ID numbers, e-mail, phone, address, birth data). "
            "Ignored unless the operator set NINOVA_ALLOW_SENSITIVE_OUTPUT.",
        )
        self.assertIs(properties["include_sensitive"]["default"], False)
        self.assertEqual(schema("obs_get")["required"], ["kind"])


class ObsDownloadTests(DispatchCase):
    def test_every_kind_reaches_its_old_method(self) -> None:
        self.check_kinds("obs_download", _OBS_DOWNLOAD_METHODS, {
            "transcript": ({"english": True, "output_dir": "obs"}, {"english": True, "output_dir": "obs"}),
            "microcredential": ({"output_dir": "obs"}, {"output_dir": "obs"}),
        })

    def test_english_is_for_the_transcript_only(self) -> None:
        self.check_refused("obs_download", {"kind": "microcredential", "english": True}, "english.*kind=microcredential")

    def test_it_stays_local_and_stateful(self) -> None:
        self.assertIn("obs_download", STATEFUL_TOOL_NAMES)
        self.assertIn("obs_download", REMOTE_EXCLUDED_TOOLS)


class PortalGetTests(DispatchCase):
    def test_every_kind_reaches_its_old_method(self) -> None:
        self.check_kinds("portal_get", _PORTAL_GET_METHODS, PORTAL_GET_CASES)

    def test_parameters_of_another_kind_are_refused(self) -> None:
        self.check_refused("portal_get", {"kind": "campus_card", "limit": 5}, "limit.*kind=campus_card")
        self.check_refused("portal_get", {"kind": "help_tickets", "ticket_id": "1"}, "ticket_id.*kind=help_tickets")
        self.check_refused("portal_get", {"kind": "notifications", "include_sensitive": True}, "include_sensitive.*kind=notifications")
        self.check_refused("portal_get", {"kind": "help_ticket"}, "ticket_id is required")

    def test_help_ticket_sensitive_flag_still_needs_the_operator(self) -> None:
        app = NinovaMcpApp()
        app._help_ticket_rows = MagicMock(return_value=([{"id": "123"}], {}))
        app._read_help_ticket = MagicMock(return_value={"id": "123", "requester": "Deniz Örnek"})
        with patch.dict("os.environ", {"NINOVA_ALLOW_SENSITIVE_OUTPUT": "0"}):
            merged = call(app, "portal_get", {"kind": "help_ticket", "ticket_id": "123", "include_sensitive": True})
            direct = app.get_help_ticket("123", include_sensitive=True)
        self.assertEqual(merged, {key: value for key, value in direct.items() if key not in ADDED})
        self.assertEqual(merged["sensitive_output"], "disabled_by_operator")


class RegistrationDraftViewTests(DispatchCase):
    def test_views(self) -> None:
        app = NinovaMcpApp()
        app._obs = MagicMock()
        app._obs.get_registration_draft.return_value = {"draft": "full"}
        app.obs_get_registration_draft_crns = MagicMock(return_value={"crns": ["10001"]})
        self.assertEqual(call(app, "obs_get_registration_draft", {}), {"draft": "full"})
        self.assertEqual(call(app, "obs_get_registration_draft", {"view": "full"}), {"draft": "full"})
        self.assertEqual(call(app, "obs_get_registration_draft", {"view": "crns"}), {"crns": ["10001"]})
        with self.assertRaises(ToolError):
            call(app, "obs_get_registration_draft", {"view": "other"})


class RegistryTests(unittest.TestCase):
    def test_old_names_are_gone_and_new_ones_published(self) -> None:
        names = set(LOCAL_TOOL_NAMES)
        for name in ("obs_get", "obs_download", "portal_get", "obs_get_registration_draft"):
            self.assertIn(name, names)
        for old in (*_OBS_GET_METHODS.values(), *_OBS_DOWNLOAD_METHODS.values(), *_PORTAL_GET_METHODS.values(),
                    "obs_get_registration_draft_crns"):
            with self.subTest(old=old):
                self.assertNotIn(old, names)
                self.assertNotIn(old, {tool["name"] for tool in TOOLS})
                self.assertTrue(callable(getattr(NinovaMcpApp, old)))
        self.assertNotIn("portal_get", STATEFUL_TOOL_NAMES)
        self.assertNotIn("obs_get", STATEFUL_TOOL_NAMES)


if __name__ == "__main__":
    unittest.main()
