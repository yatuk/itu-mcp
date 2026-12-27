"""Tool metadata: OBS student record."""

from __future__ import annotations

from typing import Any

from .common import include_raw_property

OBS_TOOLS: list[dict[str, Any]] = [
    {
        "name": "obs_get_grade_distribution",
        "title": "OBS Grade Distribution",
        "description": (
            "Read public OBS historical letter-grade counts and percentages for a course, by term. "
            "year is the academic ending year: 2026 means 2025-2026; defaults to the current calendar year. "
            "Optionally select a term_code returned in available_terms. Reports AA, BA, BB and every "
            "other published grade, including plus grades. OBS may combine Turkish and English course "
            "codes; reported_course_codes states the actual aggregate scope. No login required."
        ),
        "inputSchema": {"type": "object", "properties": {
            "course_code": {"type": "string", "description": "Full course code, such as UZB 438E."},
            "year": {"type": "integer", "minimum": 1900, "maximum": 2100, "description": "Academic ending year; 2026 selects 2025-2026."},
            "term_code": {"type": "string", "pattern": "^[0-9]{6}$", "description": "Optional official term code from available_terms; determines year when year is omitted."},
        }, "required": ["course_code"], "additionalProperties": False},
    },
    {
        "name": "obs_list_registered_courses",
        "title": "OBS Registered Courses",
        "description": (
            "List courses registered in OBS for a semester (default: latest). The term is stated once "
            "in semester; a row repeats a term field only when it names another term."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "semester": {
                    "type": "string",
                    "description": "Semester id, code (e.g. 202620), or name fragment (e.g. '2025-2026 Bahar').",
                },
                "include_raw": include_raw_property("obs_list_registered_courses"),
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "obs_get_course_grades",
        "title": "OBS Course Grades",
        "description": (
            "Read the official midterm and/or letter grades for an OBS class (by sinifId or "
            "course code) — the authoritative record. For grades as entered in the Ninova "
            "LMS by the instructor, which can differ before the official record is updated, "
            "use get_course(section='grades') instead. include_distribution=true adds the class's own "
            "letter-grade distribution as OBS shows it on the end-of-term grades page."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "class_id": {"type": "integer", "description": "OBS sinifId."},
                "semester": {"type": ["string", "integer"], "description": "Term code (202610), OBS term id, or term name; used when resolving by course name/code."},
                "course": {
                    "type": ["string", "integer"],
                    "description": "Course code, CRN or name to resolve (e.g. 'EHB 222E', 'ehb222e', 'fizik 2'). Must fit exactly one registered course; the returned class carries matched_by.",
                },
                "include_midterms": {"type": "boolean", "default": True},
                "include_letter": {"type": "boolean", "default": True},
                "include_raw": include_raw_property("obs_get_course_grades"),
                "include_distribution": {
                    "type": "boolean",
                    "default": False,
                    "description": "Also read OBS's letter-grade distribution of this class (class_distribution). Needs course, not class_id.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "obs_get_attendance",
        "title": "OBS Attendance",
        "description": (
            "Read the official attendance record for an OBS class, with a computed "
            "absence-risk summary by default. summary.status is ok, no_attendance_recorded "
            "(the instructor has not entered any attendance for the class yet; this is not zero "
            "absences) or unavailable. For attendance as recorded in the Ninova LMS "
            "by the instructor, use get_course(section='attendance') instead."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "class_id": {
                    "type": "integer",
                    "description": "OBS sinifId.",
                },
                "semester": {
                    "type": "string",
                    "description": "Semester when resolving by course name/code.",
                },
                "course": {
                    "type": ["string", "integer"],
                    "description": "Course code, CRN or name to resolve (e.g. 'EHB 222E', 'ehb222e', 'fizik 2'). Must fit exactly one registered course; the returned class carries matched_by.",
                },
                "include_summary": {
                    "type": "boolean",
                    "default": True,
                    "description": "Include computed absence-risk summary alongside raw attendance data.",
                },
                "max_absence_ratio": {
                    "type": "number",
                    "minimum": 0.0,
                    "maximum": 1.0,
                    "default": 0.30,
                    "description": "Absence ratio used for courses without their own rule in attendance-rules.json (default 0.30 = 30%).",
                },
                "include_raw": include_raw_property("obs_get_attendance"),
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "obs_get_schedule",
        "title": "OBS Schedule",
        "description": (
            "Read the weekly class schedule and the final exam calendar for a semester. "
            "weekly_schedule has one entry per meeting, sorted by day and start time: day, start and "
            "end as HH:MM, course_code, title, crn, building, room and campus. final_calendar is the "
            "OBS final calendar. If OBS sends the schedule in a shape that cannot be read into "
            "meetings, weekly_schedule_status says so and the source rows are returned in schedule."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "semester": {"type": ["string", "integer"], "description": "Term code (202610), OBS term id, or term name (\"2025-2026 Güz\"). Default: latest term."},
                "include_raw": include_raw_property("obs_get_schedule"),
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "obs_get_graduation_remaining",
        "title": "OBS Graduation Remaining",
        "description": (
            "Read 'mezuniyetime ne kaldı', academic status, and debts for a program. "
            "The 'summary' field maps each filled elective slot to the real course that "
            "satisfies it (e.g. BLG 422E → '7th Sems. Elect. Course I (MT)'), lists open "
            "slots and remaining required courses, and tallies credits. In the summary, "
            "credit and slot_credit are the credit of the plan row, counted_credit is what OBS "
            "counted for the course taken against it, and credit_differs is true when the two "
            "differ. The raw 'graduation' payload the summary was built from is returned only "
            "with include_raw=true. For a double major or minor pass program='secondary'; "
            "summary.open_elective_slots carries group ids that obs_get(kind='elective_group_courses') lists."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "program_id": {
                    "type": "integer",
                    "description": "OBS ogrenciProgramId (default: first program).",
                },
                "include_raw": include_raw_property("obs_get_graduation_remaining"),
                "program": {
                    "type": "string",
                    "enum": ["primary", "secondary"],
                    "description": (
                        "Read the primary program or the secondary one (double major or minor) through "
                        "OBS's own primary/secondary endpoints. Returns the summary only, without academic "
                        "status and debts; available=false when there is no such program."
                    ),
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_personal_exam_calendar",
        "title": "Personal Final Exam Calendar",
        "description": (
            "Read the signed-in student's official OBS final calendar. matched_courses names the "
            "registered courses the calendar was read for (all of them, or the ones matching course) "
            "by code, CRN and title."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "semester": {"type": ["string", "integer"], "description": "Term code (202610), OBS term id, or term name (\"2025-2026 Güz\"). Default: latest term."},
                "course": {"type": ["string", "integer"]},
                "include_raw": include_raw_property("get_personal_exam_calendar"),
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_attendance_overview",
        "title": "Attendance Allowance Overview",
        "description": (
            "Show for every registered course how many hours were missed and how many can still be missed, "
            "the riskiest first. Joins the OBS record with the length of the term from the Ninova grid, and adds "
            "the physics pool site's own record and its minimum-lecture rule for FIZ courses. Use it for 'how "
            "many absences do I have left' and 'can I skip this class'. Each course has a ready Turkish "
            "summary and risk (critical, warning, ok, unknown). unknown means no attendance was entered or "
            "the limit could not be calculated, not zero absences. A course's limit comes from attendance-rules.json when it has a rule there "
            "(minimum sessions, maximum hours or a ratio; the entry's rule field says which), otherwise from "
            "max_absence_ratio (30% of the term), which is an assumption: say so. Add/drop weeks are not "
            "counted, internship courses are skipped (skipped: internship) and for FIZ courses the physics pool "
            "record decides (attendance_source). For the "
            "session-by-session record of one course use obs_get_attendance."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "max_absence_ratio": {
                    "type": "number", "exclusiveMinimum": 0, "exclusiveMaximum": 1, "default": 0.30,
                    "description": "Share of the term's hours that may be missed; change it when the course has another rule.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_week_overview",
        "title": "Week Overview",
        "description": (
            "One dated list of what is coming: Ninova deadlines, Moodle events, OBS final exams, physics pool "
            "exams and quizzes, plus attendance risks and important recent mail. Use it for 'what do I have "
            "this week' and weekly summaries instead of calling each source; for 'what changed' use get_digest. items is sorted by date and "
            "carries days_left; next_exams_after_window names the next exams beyond it. sources says for each "
            "system whether it was read: an error there means unknown, never 'nothing is due'. "
            "important_mail is picked by subject and sender with a reason; it can miss mail. Midterms of "
            "other courses are only known when they appear in Ninova, Moodle or mail."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "days": {"type": "integer", "minimum": 1, "maximum": 60, "default": 7},
                "mail_days": {
                    "type": "integer", "minimum": 1, "maximum": 60, "default": 7,
                    "description": "How many past days of mail to look through.",
                },
                "include_attendance": {"type": "boolean", "default": True},
                "include_mail": {"type": "boolean", "default": True},
            },
            "additionalProperties": False,
        },
    },
]

OBS_GET_KINDS: tuple[str, ...] = (
    "profile", "programs", "semesters", "advisor", "internships", "contacts", "contact_types",
    "portal_status", "registration_history", "announcements", "course_surveys", "academic_calendar",
    "graduation_ceremony", "elective_group_courses",
)
# One schema per parameter; app_obs publishes the same descriptions from here.
OBS_GET_PROPERTIES: dict[str, dict[str, Any]] = {
    "kind": {"type": "string", "enum": list(OBS_GET_KINDS), "description": (
        "contact_types: ids for obs_save_contact. portal_status: closed OBS menus; use when an OBS tool fails. "
        "registration_history: add/drop results and refusal reasons. announcements: OBS notices, not course ones. "
        "course_surveys: open evaluation surveys. academic_calendar: signed-in view; public page is get_academic_calendar. "
        "elective_group_courses: plain list; obs_get_elective_group checks sections."
    )},
    "include_sensitive": {
        "type": "boolean",
        "default": False,
        "description": "Include the redacted fields (ID numbers, e-mail, phone, address, birth data). Ignored unless the operator set NINOVA_ALLOW_SENSITIVE_OUTPUT.",
    },
    "include_raw": include_raw_property("obs_get"),
    "limit": {
        "type": "integer", "minimum": 1, "maximum": 100,
        "description": "registration_history (default 20, max 100) and announcements (default 30, max 50).",
    },
    "include_time_check": {
        "type": "boolean", "default": False,
        "description": "registration_history: also read OBS's registration-time check (Takvim/KayitZamaniKontrolu), as OBS sends it.",
    },
    "announcement_id": {"type": "integer", "description": "announcements: return this announcement's full text."},
    "english": {"type": "boolean", "default": False, "description": "announcements: read the English version of the list."},
    "semester": {
        "type": ["string", "integer"],
        "description": "course_surveys, academic_calendar: term code (202610), OBS term id or term name. Default: latest term.",
    },
    "course": {"type": ["string", "integer"], "description": "course_surveys: keep only courses matching this code, CRN or name."},
    "calendar_type": {
        "type": ["string", "integer"],
        "description": "academic_calendar: calendar type id or part of its name (e.g. 'Lisans').",
    },
    "include_guests": {
        "type": "boolean", "default": False,
        "description": "graduation_ceremony: list the guests with names and guest_id. Only when the user asks for the list.",
    },
    "group_id": {"type": "integer", "minimum": 1, "description": "elective_group_courses (required there): OBS course group id (grupId)."},
}
OBS_DOWNLOAD_PROPERTIES: dict[str, dict[str, Any]] = {
    "kind": {"type": "string", "enum": ["transcript", "microcredential"], "description": "Which document to save."},
    "english": {"type": "boolean", "default": False, "description": "transcript only: the English transcript."},
    "output_dir": {"type": "string", "description": "Folder inside the downloads directory; obs/ when omitted."},
}

OBS_READ_TOOLS: list[dict[str, Any]] = [
    {
        "name": "obs_get",
        "title": "OBS Record",
        "description": (
            "Read one part of the student's OBS record, chosen by kind. profile and contacts hide ID numbers, "
            "e-mail, phone, address, birth data and parents' names and name them in redacted_fields; "
            "include_sensitive works only if the operator set NINOVA_ALLOW_SENSITIVE_OUTPUT. "
            "The student's name and number are shown."
        ),
        "inputSchema": {
            "type": "object",
            "properties": OBS_GET_PROPERTIES,
            "required": ["kind"],
            "additionalProperties": False,
        },
    },
    {
        "name": "obs_download",
        "title": "OBS Document PDF",
        "description": (
            "Save an OBS document preview as a PDF under the downloads folder (obs/ by default) and return its "
            "path. kind: transcript (english=true for the English one) or microcredential (fails with OBS's "
            "message when the student has none)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": OBS_DOWNLOAD_PROPERTIES,
            "required": ["kind"],
            "additionalProperties": False,
        },
    },
]
OBS_TOOLS.extend(OBS_READ_TOOLS)
