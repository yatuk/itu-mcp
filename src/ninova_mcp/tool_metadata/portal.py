"""Tool metadata: İTÜ Portal."""

from __future__ import annotations

from typing import Any

PORTAL_GET_KINDS: tuple[str, ...] = (
    "campus_card", "cloud_quota", "scholarships", "dorm_applications", "internship_announcements",
    "campus_events", "notifications", "help_tickets", "help_ticket",
)
# One schema per parameter; app_portal publishes the same descriptions from here.
PORTAL_GET_PROPERTIES: dict[str, dict[str, Any]] = {
    "kind": {"type": "string", "enum": list(PORTAL_GET_KINDS), "description": (
        "campus_card: balance, transactions. cloud_quota: mail and cloud storage. internship_announcements: faculty "
        "notices, own internships, rules. campus_events: list, or one by event_id. notifications: recent, with "
        "unread_count and is_read; include_all=true for all, notification_id for the body. help_tickets: list with "
        "list_date; include_details=true fills not_in_list_view fields."
    )},
    "include_accounts": {"type": "boolean", "default": False, "description": "cloud_quota: also read whether the Kovan and Skype accounts are active (one more Portal request)."},
    "sections": {
        "type": "array",
        "items": {"type": "string", "enum": ["announcements", "info", "rules"]},
        "description": "internship_announcements: sections to read; all three when omitted (one page each).",
    },
    "event_id": {"type": "string", "pattern": "^[0-9]{1,10}$", "description": "campus_events: numeric id of a listed event; reads its public page."},
    "notification_id": {"type": "string", "description": "notifications: id of one listed notification; returns its content as plain text, cut at 8000 characters."},
    "include_all": {"type": "boolean", "default": False, "description": "notifications: read every notification instead of only the recent ones shown on the Portal home page."},
    "query": {"type": "string", "description": "help_tickets: match ticket ID, title or status."},
    "include_details": {"type": "boolean", "default": False, "description": "help_tickets: also open each selected ticket page for unit, category, created_at, updated_at and has_reply (one request per ticket)."},
    "ticket_id": {"type": "string", "pattern": "^[0-9]{1,20}$", "description": "help_ticket (required there): numeric ID of one of your own tickets, from kind=help_tickets."},
    "include_sensitive": {"type": "boolean", "default": False, "description": "help_ticket: show the real names of the requester and staff instead of role labels. Ignored unless the operator set NINOVA_ALLOW_SENSITIVE_OUTPUT."},
    "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Maximum rows: campus_events (default 10, max 50), notifications (20 when omitted; a value larger than the recent list reads the whole list), help_tickets (default 20)."},
}

PORTAL_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_cafeteria_menu",
        "title": "Cafeteria Menu",
        "description": "Read a dated lunch/dinner or vegan menu from the İTÜ Portal (requires login), including calories and allergens.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "YYYY-MM-DD or DD.MM.YYYY; default today."},
                "meal": {"type": "string", "description": "lunch/öğle or dinner/akşam."},
                "vegan": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "portal_get",
        "title": "Portal Records",
        "description": (
            "Read one İTÜ Portal record, chosen by kind (requires login; read-only). Status unavailable means the "
            "read failed, not an empty list. "
            "Notifications: unread_count, is_read; include_all=true reads all, notification_id one body. "
            "Help tickets: list_date is the list's one date; include_details=true fills the fields named in "
            "not_in_list_view."
        ),
        "inputSchema": {
            "type": "object",
            "properties": PORTAL_GET_PROPERTIES,
            "required": ["kind"],
            "additionalProperties": False,
        },
    },
]
