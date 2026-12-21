"""Tool metadata: campus life."""

from __future__ import annotations

from typing import Any

CAMPUS_TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_itu_directory",
        "title": "Search İTÜ Directory",
        "description": (
            "Search the official public İTÜ directory using its CSRF-protected form. identity_type "
            "is applied by the directory itself, so a person registered under another type is not "
            "returned: when a filtered search is empty (no_results=true), repeat it with 'all'."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "first_name": {"type": "string", "minLength": 3},
                "last_name": {"type": "string", "minLength": 2},
                "identity_type": {"type": "string", "enum": ["all", "administrative", "academic", "student"], "default": "all"},
                "include_details": {"type": "boolean", "default": False},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
            },
            "required": ["first_name", "last_name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "campus_info",
        "title": "İTÜ Campus Info",
        "description": (
            "Public campus info: kind='shuttle' reads the official SKS ring/shuttle timetables and stop lists of the Ayazağa campus (weekday and weekend; 'validity_note' is the page's own date sentence); kind='locations' searches the official OBS building code list used in course schedules (buildings, sub_locations, pseudo_entries; teaching buildings and sports areas only, no addresses); kind='sports' reads weekday/weekend opening hours of sports facilities (closed_days, note)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["shuttle", "locations", "sports"]},
                "route": {"type": "string", "description": "shuttle only: route name filter."},
                "day_type": {"type": "string", "description": "shuttle only: page text filter, e.g. hafta içi/hafta sonu."},
                "query": {"type": "string", "description": "locations only: building code or part of a name, case and accents ignored (e.g. 'BBB', 'bilgisayar')."},
                "facility": {"type": "string", "description": "sports only: facility name filter."},
            },
            "required": ["kind"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_itu_announcements",
        "title": "İTÜ Announcements",
        "description": (
            "Aggregate official announcements from İTÜ (www.itu.edu.tr), ÖDEK, İKM, SKS and Erasmus "
            "sources, newest first across sources. 'published_at' is the source's own text and "
            "'published_at_iso' the same date in ISO form; undated items come last. When limit is "
            "smaller than what the sources offer, every source first gets an equal share (see "
            "selection_note); ask for one source to read it in full. 'empty_sources' names sources "
            "that answered with no items, 'source_errors' those that failed. A summary cut short "
            "ends with '…' and has summary_truncated=true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "sources": {"type": "array", "items": {"type": "string", "enum": ["itu", "odek", "ikm", "sks", "erasmus"]}, "uniqueItems": True},
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 30},
            },
            "additionalProperties": False,
        },
    },
]
