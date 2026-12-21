"""Tool metadata: course archive history."""

from __future__ import annotations

from typing import Any

# Same wording as ``archive_tools.TERM_ARGUMENT_HELP``; kept here so this
# metadata module imports nothing from the tool modules.
_TERM = (
    "Term: archive slug '2025-2026-guz', OBS term id 202610 (string or integer), or label "
    "'2025-2026 Güz Dönemi' / '2025-2026 Fall'."
)

# Said once per history tool instead of in a note on every result.
_CAPTURE = (
    "Placeholder counts: a term in enrolment_not_captured_terms has 0 enrolled in every "
    "section of the whole term (dump taken before registration opened), so its enrolled "
    "and fill_ratio are null: unknown, not zero. A term in capacity_not_captured_terms "
    "also has 0 capacity everywhere: its capacity is null too. Such terms are left out of "
    "every average and carry a one-line data_quality. A single 0 in a captured term is "
    "real. capture_basis is 'term' when the decision rests on term-wide totals, 'branch' "
    "when the totals of the terms in capture_basis_branch_terms could not be read and "
    "only the course's branch file decided. "
)

ARCHIVE_HISTORY_TOOLS: list[dict[str, Any]] = [
    {
        "name": "archive_meta",
        "title": "Archive: Terms, Status, Branches",
        "description": (
            "List archive terms, show the scraper status, or list the branches of one term. "
            "kind='terms': every term held in the İTÜ ders arşivi (2016-2017 onward), including terms "
            "OBS no longer publishes (OBS publishes only the active term) and terms not yet active; "
            "kind='status': when the scraper last ran and how old the data is (an old date is expected: "
            "that is not an error, see data_age_days); kind='branches': branches of one term's dump with section and course counts "
            "and study levels (term required). Every archive tool that takes a term accepts the slug "
            "('2025-2026-guz'), the OBS term id (202610) or the label ('2025-2026 Güz Dönemi'). Section "
            "counts of two terms are not comparable when 'coverage_may_differ' names one of them. A term "
            "carries 'enrolment_not_captured' / 'capacity_not_captured' only when the index itself holds "
            "that term's totals; for another term call archive_sections, which reports both flags."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["terms", "status", "branches"]},
                "term": {"type": ["string", "integer"], "description": _TERM + " Only for kind='branches' (required there)."},
            },
            "required": ["kind"],
            "additionalProperties": False,
        },
    },
    {
        "name": "archive_course",
        "title": "Archive: Course Data",
        "description": (
            "Archive data for one course by view; always report 'coverage'. "
            "history: terms, sections, instructors, season pattern; instructors: who taught it; "
            "fill_rate: capacity vs enrolment (course_code or crn); grades: letter grade counts; "
            "catalog: names, credits, outcomes; unlocks: courses that list it as a prerequisite; "
            "compare: two terms diffed. An empty result can mean never captured, not that nothing exists. "
            "Read seasonality.pattern before claiming a season: insufficient_data means the archive cannot "
            "tell. " + _CAPTURE +
            "A course whose department code changed keeps its earlier terms under the old code "
            "(CEN 411E ran as BLG 411E): same_course_other_codes lists such codes, never merged; call again "
            "with that code for the earlier history. grades: the most recent 6 terms by default "
            "(raise limit_terms or pass term for the rest; 'total_term_count', 'truncated'), percentages "
            "only with include_percentages (shares of 'counted_total'), a label absent from a term was not "
            "published and is not zero, 'coverage' 'branch_grades_missing' means no grades file was ever "
            "recorded; only the exact code is used, a Turkish/English sibling ('BLG 212' vs 'BLG 212E') is "
            "listed under 'related_codes', never merged, and 'same_counts_as' marks terms stored with "
            "identical numbers under both codes (do not add them up). unlocks is the direct next "
            "level only; Ve/Veya alternatives and minimum letter grades are not expressed: call "
            "explain_course_eligibility (the 'rule_tool') for the real rule. compare reads 'comparable', 'coverage_differs', 'enrolment_comparison' and "
            "'capacity_comparison' before quoting a number."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "view": {
                    "type": "string",
                    "enum": ["history", "instructors", "fill_rate", "grades", "catalog", "unlocks", "compare"],
                },
                "course_code": {"type": "string", "description": "Course code, e.g. 'BLG 102E'. Required except for fill_rate with a crn."},
                "term": {"type": ["string", "integer"], "description": "fill_rate, grades only. " + _TERM},
                "limit_terms": {"type": "integer", "minimum": 1, "maximum": 30, "description": "history (default 10), instructors (default all), grades (default 6)."},
                "include_percentages": {"type": "boolean", "description": "grades only."},
                "crn": {"type": ["string", "integer"], "description": "fill_rate only: section CRN."},
                "term_a": {"type": ["string", "integer"], "description": "compare only (required). " + _TERM},
                "term_b": {"type": ["string", "integer"], "description": "compare only (required). " + _TERM},
            },
            "required": ["view"],
            "additionalProperties": False,
        },
    },
    {
        "name": "archive_sections",
        "title": "Archive: Sections",
        "description": (
            "Read archived sections of a term; always report 'coverage'. "
            "mode='term': one term filtered by branch, course_code or instructor (term required); "
            "mode='search': one whole term across all branches by course code, name, instructor or day, "
            "defaulting to the current term; mode='exams': the final exam schedule recorded for a term "
            "(term required; most terms have none). The archive holds terms OBS has not published yet, so "
            "upcoming offerings can be checked. Always report 'coverage'. A null instructor means none was "
            "announced. enrolment_not_captured: no section of the term has an enrolled student in the dump "
            "(taken before registration opened), so enrolled and fill_ratio are null, unknown and not "
            "zero; capacity_not_captured: capacity is null too; data_quality names what is missing; a "
            "single 0 in a captured term is real. For the live exam schedule use get_public_exam_schedule."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["term", "search", "exams"]},
                "term": {"type": ["string", "integer"], "description": "Required for term and exams; default current term for search. " + _TERM},
                "branch": {"type": "string", "description": "term, exams only. Branch code, e.g. 'BLG'; for term several separated by commas (at most 10)."},
                "course_code": {"type": "string", "description": "Course code or fragment (exams: exact code)."},
                "course_name": {"type": "string", "description": "search only: course name fragment."},
                "instructor": {"type": "string", "description": "term, search only: instructor name fragment."},
                "day": {"type": "string", "description": "search only: 'Salı', 'Sal', 'Tuesday', 'Tue'."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500, "description": "Default 40 (term, search) or 100 (exams)."},
            },
            "required": ["mode"],
            "additionalProperties": False,
        },
    },
    {
        "name": "archive_find",
        "title": "Archive: Find Courses or Instructor",
        "description": (
            "Search the archive by course or instructor; always report 'coverage'. "
            "kind='courses': the full course index by code or name fragment across every term ever seen "
            "(find the exact code archive_course needs); matching ignores case, accents and spacing, and "
            "the index holds one name per course in its language of instruction; "
            "kind='instructor': the courses one instructor taught across archived terms, newest first "
            "(candidate matches when the name is ambiguous). Always report 'coverage'."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["courses", "instructor"]},
                "query": {"type": "string", "description": "Course code or name fragment, or instructor name or fragment."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Default 20 (courses) or 40 (instructor)."},
            },
            "required": ["kind", "query"],
            "additionalProperties": False,
        },
    },
]
