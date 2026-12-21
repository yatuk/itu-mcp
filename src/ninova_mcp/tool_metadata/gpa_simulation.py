"""Tool metadata: cumulative GPA simulation."""

from __future__ import annotations

from typing import Any

_GRADES = "AA, BA+, BA, BB+, BB, CB+, CB, CC+, CC, DC+, DC, DD+, DD, FD, FF, VF"

# Parameter descriptions are shared with the method signature in
# ``app_gpa_simulation`` so the published schema and this entry say the same.
PROJECTED_GRADES_DESCRIPTION = (
    "Letter grade per currently registered course, keyed by course code or CRN, "
    'e.g. {"CEN 411E": "BB", "15570": "BA"}. '
    f"Grades: {_GRADES}. A key that matches no registered course is reported, not ignored."
)
DEFAULT_GRADE_DESCRIPTION = (
    "Letter grade for every registered course that projected_grades does not name, "
    'e.g. "BB" for "BB in everything". Without it, unnamed courses are left out and listed.'
)
EXTRA_COURSES_DESCRIPTION = (
    "Hypothetical courses that are not registered now, applied after the projected term, "
    'e.g. [{"code": "MAT 271E", "grade": "CC", "credit": 3}]. A code already in the record '
    "replaces its earlier grade."
)
SEMESTER_DESCRIPTION = (
    "Term whose registered courses are projected: term code, OBS term id or name, "
    'e.g. "202610", 202610 or "2025-2026 Bahar". Default: the latest term.'
)
TARGET_GPA_DESCRIPTION = (
    "Cumulative GPA to reach after this term, e.g. 2.5. Adds a target block: the lowest single "
    "letter grade that reaches it when given to every registered course not named in "
    "projected_grades, or that it is out of reach even with AA, with the maximum reachable."
)
EXTRA_CODE_DESCRIPTION = 'Course code, e.g. "MAT 271E".'
EXTRA_GRADE_DESCRIPTION = f'Letter grade, e.g. "CC". One of: {_GRADES}.'
EXTRA_CREDIT_DESCRIPTION = (
    "Credit of the course, e.g. 3 or 3.5. Needed only when the course is not in the student's record or plan."
)
EXTRA_REPLACES_DESCRIPTION = (
    'Code of an earlier course this one replaces under a different code, e.g. "BLG 335E".'
)

# Published through the merged ``gpa`` tool (mode=simulate) in ``planning``.
GPA_SIMULATION_TOOLS: list[dict[str, Any]] = []
