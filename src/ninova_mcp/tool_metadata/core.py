"""Tool metadata: login and session diagnostics."""

from __future__ import annotations

from typing import Any

CORE_TOOLS: list[dict[str, Any]] = [
    {
        "name": "auth_status",
        "title": "Authentication Status",
        "description": (
            "Check a login. service: ninova (default; credentials, a fresh Ninova session and the OBS token "
            "summary) or obs (whether an OBS JWT can be obtained, as ok and error)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "service": {"type": "string", "enum": ["ninova", "obs"], "default": "ninova"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "refresh_session",
        "title": "Refresh Ninova Session",
        "description": "Force a new login with NINOVA_USERNAME and NINOVA_PASSWORD.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]
