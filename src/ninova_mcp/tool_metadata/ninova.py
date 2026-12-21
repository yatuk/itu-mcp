"""Tool metadata: Ninova courses, file listings and assignment upload."""

from __future__ import annotations

from typing import Any

from .common import include_raw_property

NINOVA_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_dashboard",
        "title": "Get Dashboard",
        "description": (
            "Read the Ninova dashboard and summarize courses, recent announcements, assignments, and messages. "
            "This is Ninova only; for an overall 'güncel' answer use get_digest. "
            "Each course row is one enrolled section: section and crn tell two sections of one course apart, "
            "and code_uncertain marks a code that could not be read reliably. Dashboard dates have no year: "
            "date_iso is inferred from today's date (date_year_inferred). A start/end window is split in "
            "date_ranges (start, end, raw) without ISO values. The page's link list and headings are "
            "left out by default (link_count says how many links there are); include_raw=true adds them."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "compact": {
                    "type": "boolean",
                    "default": False,
                    "description": "Shrink large fields for smaller LLM context.",
                },
                "include_raw": include_raw_property("get_dashboard"),
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "list_courses",
        "title": "List Courses",
        "description": "List all discovered Ninova courses from the dashboard (TTL-cached).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "refresh": {
                    "type": "boolean",
                    "default": False,
                    "description": "Bypass the course list cache and re-fetch the dashboard.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_course",
        "title": "Get Course Section",
        "description": (
            "Read one section of a Ninova course. section: announcements, assignments (detail pages "
            "unless include_details=false), attendance, class_files ('SÄ±nÄ±f DosyalarÄ±'), lesson_files "
            "('Ders DosyalarÄ±'), info ('SÄ±nÄ±f Bilgileri'), sections (course routes), grades, message_board, "
            "remote_learning, overview (all of them; from the stored snapshot unless refresh=true, "
            "stale=true means older than the limit). grades and attendance are the LMS copies: "
            "for official ones use obs_get_course_grades or obs_get_attendance instead. In attendance only "
            "total_absent_marks are absences; never report unmarked or future marks as absences, and say the "
            "count is uncertain when absence_counts_reliable is false. A parameter another section uses is refused."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "course": {
                    "type": ["string", "integer"],
                    "description": (
                        "Course code, CRN, title, course path or URL; loose names (fizik 2) work when one "
                        "course fits, and course.matched_by says when the match was not exact."
                    ),
                },
                "section": {
                    "type": "string",
                    "enum": [
                        "announcements", "assignments", "attendance", "class_files", "lesson_files", "info",
                        "sections", "grades", "message_board", "remote_learning", "overview",
                    ],
                },
                "include_full_text": {"type": "boolean", "description": "announcements: fetch each full text."},
                "limit": {
                    "type": "integer", "minimum": 1, "maximum": 200,
                    "description": "announcements, message_board (50) or assignments (100).",
                },
                "compact": {
                    "type": "boolean",
                    "description": "announcements, assignments, files, overview: shrink large fields.",
                },
                "recursive": {"type": "boolean", "description": "class_files, lesson_files (true)."},
                "max_depth": {
                    "type": "integer", "minimum": 0, "maximum": 8,
                    "description": "class_files, lesson_files (3).",
                },
                "include_details": {
                    "type": "boolean", "description": "assignments: fetch detail and upload pages (true).",
                },
                "include_thread_details": {
                    "type": "boolean", "description": "message_board: fetch each topic's posts.",
                },
                "refresh": {"type": "boolean", "description": "overview: live data instead of the stored snapshot."},
                "file_max_depth": {"type": "integer", "minimum": 0, "maximum": 8, "description": "overview (3)."},
                "include_assignment_details": {
                    "type": "boolean", "description": "overview: fetch assignment detail pages.",
                },
            },
            "required": ["course", "section"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_dashboard_feed",
        "title": "Get Dashboard Feed",
        "description": (
            "Read the Ninova dashboard's aggregated page across all courses. kind: announcements "
            "(include_full_text fetches each body) or assignments (detail pages unless include_details=false)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["announcements", "assignments"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 20},
                "include_full_text": {"type": "boolean", "description": "announcements: fetch each full text."},
                "include_details": {
                    "type": "boolean", "description": "assignments: fetch detail and upload pages (true).",
                },
            },
            "required": ["kind"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_assignment_upload_slots",
        "title": "Get Assignment Upload Slots",
        "description": (
            "List the file slots on an assignment's 'Ödevi Yükle / OdevGonder' page, "
            "including which slots are already filled and allowed extensions."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "course": {
                    "type": ["string", "integer"],
                    "description": "Course code/title/URL (required with assignment if upload_url omitted).",
                },
                "assignment": {
                    "type": "string",
                    "description": "Assignment title or URL (required with course if upload_url omitted).",
                },
                "upload_url": {
                    "type": "string",
                    "description": "Direct OdevGonder (or Odev detail) URL.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "submit_assignment",
        "title": "Submit Assignment File",
        "description": (
            "Upload a local file to one Ninova assignment slot via the official "
            "multipart form. Requires confirm=true to actually post; without it, "
            "returns a dry-run preview only. Ask the user before confirming. "
            "After a real upload read `status`: `uploaded` means the chosen slot was seen to hold "
            "the new file; `not_confirmed` means the POST went through but the slot does not show "
            "it, so tell the user to check Ninova manually and never report it as submitted; "
            "`failed` means Ninova answered with an error or its login page. `ok` is true only "
            "for `uploaded`; relay `message`, which says what was seen."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "Absolute path to the local file to upload.",
                },
                "course": {
                    "type": ["string", "integer"],
                    "description": "Course code/title/URL (with assignment) if upload_url omitted.",
                },
                "assignment": {
                    "type": "string",
                    "description": "Assignment title or URL (with course) if upload_url omitted.",
                },
                "upload_url": {
                    "type": "string",
                    "description": "Direct OdevGonder URL.",
                },
                "slot_index": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "1-based upload slot index from get_assignment_upload_slots.",
                },
                "slot_description": {
                    "type": "string",
                    "description": "Fuzzy match against the slot description (e.g. 'Internship Report').",
                },
                "confirm": {
                    "type": "boolean",
                    "default": False,
                    "description": "Must be true to perform the real upload.",
                },
                "allow_replace": {
                    "type": "boolean",
                    "default": False,
                    "description": "Allow overwriting a slot that already has a file.",
                },
            },
            "required": ["file_path"],
            "additionalProperties": False,
        },
    },
]
