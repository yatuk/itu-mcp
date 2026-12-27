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
        "description": (
            "Test the Ninova session (and the OBS token if OBS is in use) and sign in again only if it no longer "
            "works. renewed tells whether it did. A failure returns authenticated=false with error_code, "
            "retry_after_seconds and old_session_still_valid."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "force": {
                    "type": "boolean",
                    "description": "Sign in now even if the session works or an automatic sign-in must wait.",
                    "default": False,
                },
            },
            "additionalProperties": False,
        },
    },
]
