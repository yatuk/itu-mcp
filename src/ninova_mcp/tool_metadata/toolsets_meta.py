"""Tool metadata: listing tool groups and turning one on while the server runs."""

from __future__ import annotations

from typing import Any

from ..toolsets import TOOLSET_NAMES

TOOLSET_TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_toolsets",
        "title": "List Toolsets",
        "description": (
            "List every tool group with its description, tool count, example tools and "
            "whether it is on. Use it when a needed tool is missing."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "enable_toolset",
        "title": "Enable Toolset",
        "description": (
            "Turn an off tool group on for this session and return the tools added. "
            "Write tools keep their own switches. Groups the operator disabled stay off."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Group name from list_toolsets.",
                    "enum": list(TOOLSET_NAMES),
                },
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
]
