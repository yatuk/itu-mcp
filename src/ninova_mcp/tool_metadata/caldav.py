"""Tool metadata: writing exams and deadlines into a CalDAV calendar (İTÜ webmail)."""

from __future__ import annotations

from typing import Any

_CONFIRM = {
    "type": "boolean",
    "default": False,
    "description": "false (default): preview only. true: apply, together with the confirmation_code of the preview "
                   "the user approved.",
}
_CODE = {
    "type": "string",
    "description": "The confirmation_code returned by the preview. Needed with confirm=true.",
}

CALDAV_TOOLS: list[dict[str, Any]] = [
    {
        "name": "calendar_caldav_status",
        "title": "CalDAV Calendar Status",
        "description": (
            "Check the CalDAV calendar itu-mcp writes exams and deadlines into (the İTÜ webmail calendar, "
            "which the student can add to the iPhone as a CalDAV account). Returns whether it is configured, "
            "the calendars found at the URL, the one used, and how many events itu-mcp wrote there. Without "
            "configuration it returns status not_configured with the setup steps. Read only."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "calendar_caldav_sync",
        "title": "Sync Exams and Deadlines to CalDAV",
        "description": (
            "Write the student's exams, quizzes, assignment deadlines and presentations of the next days into "
            "the configured CalDAV calendar (İTÜ webmail; shows on the iPhone when that calendar is added as a "
            "CalDAV account). Use it when the user says 'takvimim' or asks to put exams/deadlines in their "
            "phone calendar. Events come from the same sources as get_week_overview (Ninova, Moodle, OBS "
            "finals, physics pool). Titles are 'Ders adı – Etkinlik'; colour and category by kind (sınav red, "
            "quiz orange, ödev yellow, sunum purple). A deadline is a 30-minute event ending at the due time "
            "with a reminder one day before. Two steps: the first call returns the plan (create, update, "
            "delete) and a confirmation_code; show it to the user and call again with confirm=true and that "
            "code after they approve. Syncing again updates events instead of duplicating them. Only events "
            "itu-mcp wrote are ever changed or deleted, never the user's own; an event whose source failed "
            "to load is kept. Answers not_configured with setup steps when no calendar is set up."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "days": {"type": "integer", "default": 60, "minimum": 1, "maximum": 60,
                         "description": "How many days ahead to sync (1-60, default 60)."},
                "kinds": {
                    "type": ["array", "null"],
                    "items": {"type": "string", "enum": ["sinav", "quiz", "odev", "sunum"]},
                    "description": "Only these kinds (sinav, quiz, odev, sunum); omit for all. With a filter "
                                   "nothing is deleted.",
                },
                "confirm": _CONFIRM,
                "confirmation_code": _CODE,
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "calendar_caldav_remove_all",
        "title": "Remove itu-mcp Events from CalDAV",
        "description": (
            "Delete every event itu-mcp wrote into the configured CalDAV calendar, recognised by its itu-mcp "
            "UID; the user's own events are never touched. First call previews the list and returns a "
            "confirmation_code; call again with confirm=true and that code after the user approves. "
            "Deleted events cannot be restored, but a new sync writes them again."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"confirm": _CONFIRM, "confirmation_code": _CODE},
            "additionalProperties": False,
        },
    },
]
