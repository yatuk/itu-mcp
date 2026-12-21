"""Tool metadata: GPA and degree planning."""

from __future__ import annotations

from typing import Any

from .common import include_raw_property
from .gpa_simulation import DEFAULT_GRADE_DESCRIPTION, EXTRA_COURSES_DESCRIPTION

# Parameter descriptions are shared with the published signature in
# ``app_planning`` so the schema a client sees and this entry say the same.
TARGET_CURRENT_GPA_DESCRIPTION = "Current cumulative GPA (GANO) on the 4.00 scale, e.g. 2.35."
TARGET_CURRENT_CREDITS_DESCRIPTION = (
    "Credits that count in the current GPA, e.g. 101. Not ECTS and not the credits completed."
)
TARGET_TARGET_GPA_DESCRIPTION = "Cumulative GPA to reach, e.g. 2.5."
TARGET_FUTURE_CREDITS_DESCRIPTION = (
    "Total credits of the courses still to be taken, retakes included, e.g. 18."
)
TARGET_RETAKES_DESCRIPTION = (
    "The part of future_credits that repeats a course already counted in the current GPA, "
    'e.g. [{"credit": 3, "old_grade": "FF"}, {"credit": 4, "old_grade": "DD"}]. A retake '
    "replaces its old grade and adds no credit. Omit it only when no course is a retake."
)
TARGET_RETAKE_CREDIT_DESCRIPTION = "Credit of the retaken course, e.g. 3 or 3.5."
TARGET_RETAKE_OLD_GRADE_DESCRIPTION = (
    'Grade of the course that counts in the GPA now, e.g. "FF". One of: AA, BA+, BA, BB+, BB, '
    "CB+, CB, CC+, CC, DC+, DC, DD+, DD, FD, FF, VF."
)

GPA_MODE_DESCRIPTION = (
    "term: one term's GPA from OBS vs the official record; simulate: cumulative GPA after a "
    "term from the OBS record; target: arithmetic from supplied numbers, no login."
)
GPA_SEMESTER_DESCRIPTION = (
    'term, simulate: term code, OBS term id or name, e.g. 202410, "202410" or "2024-2025 Güz". '
    "Default: latest."
)
GPA_DEFAULT_GRADE_DESCRIPTION = "simulate: " + DEFAULT_GRADE_DESCRIPTION
GPA_EXTRA_COURSES_DESCRIPTION = "simulate: " + EXTRA_COURSES_DESCRIPTION
GPA_PROJECTED_GRADES_DESCRIPTION = (
    "term, simulate: what-if letter grades keyed by course code or CRN, "
    'e.g. {"BLG 223E": "AA", "21547": "BB"}. Unmatched keys are reported.'
)
GPA_INCLUDE_OFFICIAL_DESCRIPTION = "term: compare with the official OBS term average. Default: true."
GPA_TARGET_GPA_DESCRIPTION = (
    "simulate: cumulative GPA to reach after the term, e.g. 2.5 (adds a target block). "
    "target: cumulative GPA to reach, required."
)
DEGREE_PLAN_MODE_DESCRIPTION = (
    "faculties: faculty ids; programs: program codes of faculty_id; plan: the semester-by-semester curriculum."
)

_GPA_TOOL: dict[str, Any] = {
    "name": "gpa",
    "title": "GPA",
    "description": (
        "GPA in three modes. term: a term GPA estimate from OBS registered courses compared with the "
        "official term record; report preferred_term_gpa, and check projection_status and "
        "unmatched_projected_keys before a what-if. Not cumulative GANO. "
        "simulate: cumulative GPA (GANO) after a term from the student's own OBS record, retakes "
        "counted; with target_gpa it gives the grade needed. "
        "target: quick arithmetic from four supplied numbers, no login; it cannot see retakes "
        "unless they are given in retakes, so when logged in prefer simulate with target_gpa. "
        "Read-only estimates, not official results."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "mode": {"type": "string", "enum": ["term", "simulate", "target"], "description": GPA_MODE_DESCRIPTION},
            "semester": {"type": ["string", "integer", "number"], "description": GPA_SEMESTER_DESCRIPTION},
            "projected_grades": {
                "type": "object",
                "additionalProperties": {"type": "string"},
                "description": GPA_PROJECTED_GRADES_DESCRIPTION,
            },
            "include_official": {"type": "boolean", "description": GPA_INCLUDE_OFFICIAL_DESCRIPTION},
            "default_grade": {"type": "string", "description": GPA_DEFAULT_GRADE_DESCRIPTION},
            "extra_courses": {
                "type": "array",
                "description": GPA_EXTRA_COURSES_DESCRIPTION,
                "items": {
                    "type": "object",
                    "properties": {
                        "code": {"type": "string"},
                        "grade": {"type": "string"},
                        "credit": {"type": "number", "minimum": 0},
                        "replaces": {"type": "string"},
                    },
                    "required": ["code", "grade"],
                    "additionalProperties": False,
                },
            },
            "target_gpa": {"type": "number", "minimum": 0, "maximum": 4, "description": GPA_TARGET_GPA_DESCRIPTION},
            "current_gpa": {
                "type": "number", "minimum": 0, "maximum": 4,
                "description": "target: " + TARGET_CURRENT_GPA_DESCRIPTION,
            },
            "current_credits": {
                "type": "number", "minimum": 0,
                "description": "target: " + TARGET_CURRENT_CREDITS_DESCRIPTION,
            },
            "future_credits": {
                "type": "number", "exclusiveMinimum": 0,
                "description": "target: " + TARGET_FUTURE_CREDITS_DESCRIPTION,
            },
            "retakes": {
                "type": "array",
                "description": "target: " + TARGET_RETAKES_DESCRIPTION,
                "items": {
                    "type": "object",
                    "properties": {
                        "credit": {"type": "number", "exclusiveMinimum": 0},
                        "old_grade": {"type": "string"},
                    },
                    "required": ["credit", "old_grade"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["mode"],
        "additionalProperties": False,
    },
}

_DEGREE_PLAN_TOOL: dict[str, Any] = {
    "name": "degree_plan",
    "title": "Degree Plan",
    "description": (
        "Public OBS degree plans, no login. faculties: faculty ids; programs: program codes of a "
        "faculty; plan: the official semester-by-semester curriculum (latest by default), courses "
        "under plan.semesters[].courses; a range such as '4 / 5' gives ects=null with ects_min, "
        "ects_max and ects_raw."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "mode": {"type": "string", "enum": ["faculties", "programs", "plan"], "description": DEGREE_PLAN_MODE_DESCRIPTION},
            "faculty_id": {"type": "integer", "minimum": 1},
            "program_code": {"type": "string"},
            "plan_type": {"type": "string", "description": "Default: lisans."},
            "plan_id": {"type": "integer", "minimum": 1},
            "latest": {"type": "boolean", "description": "Default: true."},
        },
        "required": ["mode"],
        "additionalProperties": False,
    },
}

PLANNING_TOOLS: list[dict[str, Any]] = [
    _GPA_TOOL,
    {
        "name": "estimate_relative_grade",
        "title": "Estimate Relative Grade",
        "description": (
            "Estimate a likely letter grade from raw class scores under İTÜ's relative-"
            "grading (bağıl değerlendirme) rules, using both official methods: Method 1 "
            "(T-score against Table 1, an EXAMPLE class-level table from the regulation — "
            "the actual instructor may use different T-score cutoffs) and Method 2 (mean ± "
            "standard-deviation multiples, Table 2, a fixed formula with no table lookup). "
            "This is an estimate for planning purposes only, not the official grade. "
            "Scores must be finite numbers from 0 to 100; anything else is rejected with the "
            "offending value. No letter is estimated when fewer than 10 scores are counted or "
            "when all scores are equal: estimate_available is false, no_estimate_reason says "
            "why, and the mean and standard deviation are still returned. my_score is added to "
            "the list unless the same value is already in it (reported as my_score_included). "
            "class_scores must be every student's raw 0-100 score who counts toward the "
            "relative-grading average (VF students are excluded from that average per the "
            "regulation and must not be included here). Course mode: pass only course and the "
            "weights, current scores and class statistics are read like get_grades_overview; the "
            "result's final_needed gives, for DD, DC, CC, CB, BB, BA and AA, the score needed on "
            "every open assessment (the final and anything else not graded) under both methods, "
            "with status reachable, already_secured or not_reachable. The class mean and standard "
            "deviation of the total are estimated from the graded components unless class_mean "
            "and class_std_dev are given; class_statistics says which. When estimated, the class's "
            "result on the open part comes from its exam-like components (midterm, final, quiz) "
            "when any is graded, so near-100 project means do not inflate it; project or homework "
            "means apply only to open items of the same kind. class_statistics gives method, "
            "assumption and class_mean_low/class_mean_high (mean ± the larger of 5 points and the "
            "gap to the all-component estimate), and each final_needed entry adds "
            "score_needed_low and score_needed_high for that range. note_tr is a short Turkish note "
            "for the student on what the estimate rests on."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "class_scores": {
                    "type": "array",
                    "items": {"type": "number", "minimum": 0, "maximum": 100},
                    "minItems": 2,
                    "description": (
                        "Raw 0-100 scores of every student counted toward the class "
                        "average (exclude VF students)."
                    ),
                },
                "my_score": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 100,
                    "description": "Your own raw 0-100 score.",
                },
                "my_score_included": {
                    "type": "boolean",
                    "description": (
                        "true: my_score is already in class_scores; false: add it even if a classmate "
                        "has the same score; omitted: counted as included when the value is in the list."
                    ),
                },
                "course": {
                    "type": "string",
                    "description": (
                        "Course code, name or CRN for course mode; omit class_scores and my_score then."
                    ),
                },
                "class_mean": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 100,
                    "description": "Course mode: class mean of the course total, if known (with class_std_dev).",
                },
                "class_std_dev": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "description": "Course mode: standard deviation of the course total, if known (with class_mean).",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "check_course_conflicts",
        "title": "Check Course Conflicts",
        "description": (
            "Check for schedule time conflicts between courses by CRN. "
            "Uses the public course schedule to look up session day/time/room. "
            "Give only the CRNs: the department of each CRN is found from the course archive "
            "(no login) and, for what is left, from the student's registered courses when "
            "logged in. Read status: ok, partial (missing_crns were not checked), not_found, "
            "or departments_required (pass department_codes)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "crns": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of CRNs to check (e.g. ['30334', '30473']).",
                },
                "program_type": {
                    "type": "string",
                    "default": "LS",
                    "description": "Program type (default: 'LS' / Lisans).",
                },
                "department_code": {
                    "type": "string",
                    "description": (
                        "Optional single department to scan, e.g. 'MAT'. Omit it to let the "
                        "tool find the departments of the CRNs."
                    ),
                },
                "department_codes": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 25,
                    "description": (
                        "Optional departments to scan, e.g. ['MAT', 'FIZ']; overrides "
                        "department_code. Omit it to let the tool find them."
                    ),
                },
            },
            "required": ["crns"],
            "additionalProperties": False,
        },
    },
    _DEGREE_PLAN_TOOL,
    {
        "name": "explain_course_eligibility",
        "title": "Explain Course Eligibility",
        "description": (
            "Explain whether a course's prerequisites are satisfied, using the official "
            "OBS branch prerequisite table (full Ve/Veya expression, per-course minimum "
            "grades, and credit requirement). Supports 3- and 4-digit codes including "
            "capstone courses like CEN 4901E. 'prerequisite_status' distinguishes "
            "'no_prerequisites' (proven absent from the official table) from 'unknown' "
            "(table unreadable) — never read an empty result as 'no prerequisites'. "
            "'cross_check' additionally diffs the result against an independent community "
            "dataset (third-party, not official); OBS stays authoritative and a disagreement "
            "is reported, never silently resolved either way. 'archive_seasonality', when "
            "the archive has the course, flags courses that only open in one term of the "
            "year (e.g. eligible now, but only ever offered in Güz) — check it even when "
            "eligibility alone looks fine. With use_obs_history=true, prerequisites the student "
            "is taking this term are listed in in_progress_prerequisites and "
            "eligible_if_in_progress_passed says what the answer becomes once they are passed; "
            "report that instead of a bare 'not eligible'. In missing_courses the alternatives of "
            "one OR group are a single entry ('A VEYA B'): one of them is enough. "
            "requirement is the whole rule as text with its minimum grades, and prerequisite_grades "
            "holds the student's grade in each prerequisite course already completed. The full "
            "completed-course history and the rule tree are returned only with include_raw=true."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "course_code": {
                    "type": "string",
                    "description": "Course code, e.g. 'BLG 223E' or 'CEN 4901E'.",
                },
                "completed_courses": {
                    "type": "array",
                    "items": {"type": "string"},
                    "uniqueItems": True,
                    "description": (
                        "Completed courses. Append a grade as 'CODE:GRADE' (e.g. "
                        "'CEN 4901E:BB') so minimum-grade rules can be checked; without "
                        "one, a course with a minimum-grade requirement cannot be proven."
                    ),
                },
                "use_obs_history": {
                    "type": "boolean",
                    "default": False,
                    "description": "Fill completed courses, grades, and credit total from OBS.",
                },
                "completed_credits": {"type": "number", "minimum": 0},
                "class_year": {"type": "integer", "minimum": 1},
                "program_type": {"type": "string", "default": "LS"},
                "include_raw": include_raw_property("explain_course_eligibility"),
            },
            "required": ["course_code"],
            "additionalProperties": False,
        },
    },
    {
        "name": "plan_remaining_courses",
        "title": "Plan Remaining Courses",
        "description": (
            "Combine obs_get_graduation_remaining's remaining required courses with archive "
            "seasonality and who_taught history for each, producing a one-line scheduling "
            "recommendation per course (e.g. 'only offered in Güz, usually taught by X, "
            "average fill 0.95 — plan for Güz'). Replaces manually calling "
            "archive_course(view='history') once per remaining course. The result keeps three things "
            "apart: in_progress (required courses the student is registered in this term, with "
            "CRN; do not present them as untaken; once passed they leave the remaining list), "
            "plans and unresolved_courses (still to plan), and open_elective_slots with their "
            "credits. A course in other_registered_courses may be filling one of the open "
            "elective slots: OBS does not show that until its grade is entered."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "program_id": {"type": "integer", "minimum": 1},
                "limit_terms": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 30,
                    "default": 6,
                    "description": "How many recent terms of instructor history to consider per course.",
                },
            },
            "additionalProperties": False,
        },
    },
]
