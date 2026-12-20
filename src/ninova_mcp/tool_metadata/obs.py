"""Tool metadata: OBS student record."""

from __future__ import annotations

from typing import Any

from .common import include_raw_property

OBS_TOOLS: list[dict[str, Any]] = [
    {
        "name": "obs_get_profile",
        "title": "OBS Profile",
        "description": "Read OBS personal/program profile. The student's name and student number are shown. National ID and passport numbers, e-mail addresses, phone numbers, address fields, birth date and place, and parents' names are redacted, and redacted_fields names the hidden fields. include_sensitive=true has an effect only when the operator set NINOVA_ALLOW_SENSITIVE_OUTPUT.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_sensitive": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include the redacted fields (ID numbers, e-mail, phone, address, birth data). Ignored unless the operator set NINOVA_ALLOW_SENSITIVE_OUTPUT.",
                },
                "include_raw": include_raw_property("obs_get_profile"),
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "obs_list_programs",
        "title": "OBS Programs",
        "description": "List the student's OBS academic programs (e.g. undergraduate major).",
        "inputSchema": {
            "type": "object",
            "properties": {"include_raw": include_raw_property("obs_list_programs")},
            "additionalProperties": False,
        },
    },
    {
        "name": "obs_list_semesters",
        "title": "OBS Semesters",
        "description": "List academic semesters available in OBS for the student.",
        "inputSchema": {
            "type": "object",
            "properties": {"include_raw": include_raw_property("obs_list_semesters")},
            "additionalProperties": False,
        },
    },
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
        "name": "obs_get_advisor",
        "title": "OBS Advisor",
        "description": "Read academic advisor information from OBS.",
        "inputSchema": {
            "type": "object",
            "properties": {"include_raw": include_raw_property("obs_get_advisor")},
            "additionalProperties": False,
        },
    },
    {
        "name": "obs_get_internships",
        "title": "OBS Internships",
        "description": "Read internship records from OBS.",
        "inputSchema": {
            "type": "object",
            "properties": {"include_raw": include_raw_property("obs_get_internships")},
            "additionalProperties": False,
        },
    },
    {
        "name": "obs_get_contacts",
        "title": "OBS Contacts",
        "description": "Read contact records from OBS. Phone numbers, e-mail addresses and postal addresses are redacted by default, and redacted_fields names the hidden rows. include_sensitive=true has an effect only when the operator set NINOVA_ALLOW_SENSITIVE_OUTPUT.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_sensitive": {"type": "boolean", "default": False},
                "include_raw": include_raw_property("obs_get_contacts"),
            },
            "additionalProperties": False,
        },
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
            "use get_course_grades instead. include_distribution=true adds the class's own "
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
            "by the instructor, use get_course_attendance instead."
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
            "summary.open_elective_slots carries group ids that obs_get_elective_group_courses lists."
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
        "name": "obs_download_transcript",
        "title": "OBS Transcript PDF",
        "description": "Download OBS transcript preview PDF to the local state downloads folder.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "english": {"type": "boolean", "default": False},
                "output_dir": {"type": "string"},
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
            "summary and risk (critical, warning, ok, unknown). unknown means no attendance was entered, not "
            "zero absences. A course's limit comes from attendance-rules.json when it has a rule there "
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

OBS_READ_TOOLS: list[dict[str, Any]] = [
    {
        "name": "obs_get_registration_history",
        "title": "OBS Add/Drop History",
        "description": (
            "Read the student's OBS add/drop request history (Ders Kayıt İşlem Geçmişi), newest first. "
            "Each request has its time, the CRNs asked to add and drop, and per CRN ok=true/false; a refused "
            "CRN carries OBS's result_code and its meaning in reason. Use it for 'did my registration go "
            "through' and 'why was CRN x refused'. include_time_check adds OBS's registration-time check."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                "include_time_check": {
                    "type": "boolean", "default": False,
                    "description": "Also read OBS's registration-time check (Takvim/KayitZamaniKontrolu), as OBS sends it.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "obs_get_announcements",
        "title": "OBS Announcements",
        "description": (
            "Read the announcements OBS shows on its own pages (registration, graduation, system notices), "
            "newest first, with a plain-text summary. Pass announcement_id for the full text of one. These "
            "are OBS notices, not course announcements: for those use Ninova and Moodle tools or get_digest."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "announcement_id": {"type": "integer", "description": "announcement_id from the list; returns that announcement's full text."},
                "english": {"type": "boolean", "default": False, "description": "Read the English version of the list."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 30},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "obs_get_course_surveys",
        "title": "OBS Course Surveys",
        "description": (
            "Show which registered courses of a term have an open course evaluation survey (ders "
            "değerlendirme anketi) in OBS, with the survey link. OBS does not say whether a survey was "
            "already filled in; survey_open only means a link is listed."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "semester": {"type": ["string", "integer"], "description": "Term code (202610), OBS term id, or term name. Default: latest term."},
                "course": {"type": ["string", "integer"], "description": "Optional course code, CRN or name to keep only matching courses."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "obs_get_academic_calendar",
        "title": "OBS Academic Calendar",
        "description": (
            "Read the academic calendar OBS shows to the signed-in student: the calendar types "
            "(undergraduate, graduate, ...), the terms of the chosen type and the dated events of one term "
            "(registration, add/drop, exams, holidays). Defaults: the first type and the newest term OBS "
            "lists. The public calendar page is get_academic_calendar."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "calendar_type": {"type": ["string", "integer"], "description": "Calendar type id or part of its name (e.g. 'Lisans')."},
                "semester": {"type": ["string", "integer"], "description": "Term id, term code or term name among the type's terms."},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "obs_get_portal_status",
        "title": "OBS Portal Status",
        "description": (
            "Say which OBS menus are closed for the student right now (for example course registration "
            "outside its window), with the itu-mcp tool that reads the same data, plus extra process links "
            "OBS grants and the student's roles (role and program level only). Use it when an OBS tool "
            "fails or to check whether registration pages are open."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "obs_get_graduation_ceremony",
        "title": "OBS Graduation Ceremony",
        "description": (
            "Read the graduation ceremony application in OBS: whether one is open, the application and "
            "ticket windows, the student's attendance answer, the places (place_options carry the place_id "
            "obs_add_ceremony_guest takes) and how many guests are registered. Guest names and guest_ids "
            "are shown only with include_guests=true; set it only when the user asks for the guest list."
        ),
        "inputSchema": {"type": "object", "properties": {
            "include_guests": {
                "type": "boolean", "default": False,
                "description": "List the guests with names and guest_id. Only when the user asks for the list.",
            },
        }, "additionalProperties": False},
    },
    {
        "name": "obs_get_elective_group_courses",
        "title": "OBS Elective Group Courses",
        "description": (
            "List the courses of one elective course group as OBS's graduation page shows them: code, name, "
            "credit, ECTS and theory/practice/lab hours. group_id comes from the graduation plan. A plain "
            "read; obs_get_elective_group also checks every section against the student record."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"group_id": {"type": "integer", "minimum": 1, "description": "OBS course group id (grupId)."}},
            "required": ["group_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "obs_download_microcredential",
        "title": "OBS Microcredential PDF",
        "description": (
            "Save the OBS microcredential (mikrokredi) document preview as a PDF under the downloads "
            "folder (obs/ by default) and return its path. Fails with OBS's message when the student has none."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"output_dir": {"type": "string"}},
            "additionalProperties": False,
        },
    },
]
OBS_TOOLS.extend(OBS_READ_TOOLS)
