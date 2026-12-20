"""One course resolver for every Ninova course tool.

A course can be named by its code (``FIZ 102E``, ``fiz102e``), a CRN, a
Ninova class id (``258697`` or ``7.258697`` from ``/Sinif/7.258697``), its
Turkish or English name, or a section label. The Ninova course list is
matched first. When it has no candidate, the student's registered OBS
courses add their aliases (code, CRN, Turkish and English names): an OBS
course that is also on Ninova resolves to that Ninova class, and a
registered course without a Ninova class raises ``CourseNotOnNinova`` so the
tools can answer with an empty result instead of an error.

Matching never chooses between two candidates: an ambiguous reference is an
error that lists every candidate.
"""

from __future__ import annotations

import difflib
import re
from typing import Any, Callable, Sequence

from .client import NinovaError
from .course_matching import EXACT_TIERS, match_courses, split_code
from .parsing import normalize_lookup_text

_SINIF_PATH_RE = re.compile(r"/Sinif/(\d+)\.(\d+)")

ObsRowsLoader = Callable[[], "list[dict[str, Any]] | None"]


class CourseNotOnNinova(NinovaError):
    """The course is registered in OBS but has no Ninova class."""

    def __init__(self, course: dict[str, Any], requested: str) -> None:
        self.course = course
        self.requested = requested
        super().__init__(
            f"{course.get('code') or requested} ({course.get('name') or '?'}) is registered in OBS "
            "but has no Ninova class."
        )


def not_on_ninova_result(error: CourseNotOnNinova) -> dict[str, Any]:
    """The answer a Ninova course tool gives for a course that is not on Ninova."""
    return {
        "available_on_ninova": False,
        "course": error.course,
        "items": [],
        "note": (
            "This course is registered in OBS but has no Ninova class, so Ninova has nothing "
            "to show for it. Its OBS tools (grades, attendance) may still have data."
        ),
    }


def ninova_ids(item: dict[str, Any]) -> tuple[str, ...]:
    """Class id, course id and ``<course>.<class>`` pair of a Ninova course URL."""
    match = _SINIF_PATH_RE.search(str(item.get("url") or ""))
    if not match:
        return ()
    course_id, class_id = match.group(1), match.group(2)
    return class_id, course_id, f"{course_id}.{class_id}"


def crn_of_course(item: dict[str, Any]) -> str | None:
    if item.get("crn"):
        return str(item["crn"])
    # Course lists cached or stored before the crn field existed.
    match = re.search(r"\bCRN\s*:?\s*(\d{3,6})\b", str(item.get("context") or ""), re.I)
    return match.group(1) if match else None


def describe_course(item: dict[str, Any]) -> str:
    """One candidate of an ambiguous reference, with what tells it apart from the others."""
    details = [str(item.get("title") or "?")]
    section = item.get("section")
    crn = crn_of_course(item)
    if section and not (crn and crn in str(section)):
        details.append(f"section {section}")
    if crn:
        details.append(f"CRN {crn}")
    details.append(item["url"])
    return f"{item.get('code') or '?'} ({'; '.join(details)})"


def course_label(item: dict[str, Any]) -> str:
    if item.get("code") and item.get("title"):
        return f"{item.get('code')} ({item['title']})"
    return str(item.get("code") or item.get("title") or item["url"])


def available_courses_hint(courses: list[dict[str, Any]]) -> str:
    available = ", ".join(course_label(item) for item in courses[:12])
    return f" Available courses: {available}." if available else " Course list is empty."


def obs_code(row: dict[str, Any]) -> str:
    return f"{row.get('bransKodu') or ''} {row.get('dersKodu') or ''}".strip()


def obs_course_reference(row: dict[str, Any]) -> dict[str, Any]:
    """The fields of a registered OBS course that identify it, Turkish name first."""
    reference = {
        "code": obs_code(row) or None,
        "name": row.get("dersAdiTR") or row.get("dersAdiEN") or None,
        "name_en": row.get("dersAdiEN") or None,
        "crn": str(row.get("crn")) if row.get("crn") else None,
        "obs_class_id": row.get("sinifId"),
    }
    return {key: value for key, value in reference.items() if value is not None}


def match_ninova(reference: str, courses: Sequence[dict[str, Any]]) -> tuple[str | None, list[dict[str, Any]]]:
    return match_courses(
        reference,
        courses,
        codes=lambda item: (item.get("code"), item.get("title")),
        names=lambda item: (item.get("title"),),
        crn=crn_of_course,
        partial_text=lambda item: (item.get("code"), item.get("title"), item.get("context"), item.get("section")),
        ids=ninova_ids,
    )


def match_obs(reference: str, rows: Sequence[dict[str, Any]]) -> tuple[str | None, list[dict[str, Any]]]:
    """Match a reference against registered OBS courses (code, CRN, Turkish and English names)."""
    return match_courses(
        reference,
        rows,
        codes=lambda row: (obs_code(row),),
        names=lambda row: (row.get("dersAdiTR"), row.get("dersAdiEN")),
        crn=lambda row: str(row.get("crn") or "") or None,
        partial_text=lambda row: (" ".join(
            str(row.get(key) or "") for key in ("bransKodu", "dersKodu", "dersAdiTR", "dersAdiEN", "crn")
        ),),
    )


def ninova_courses_of_obs_row(row: dict[str, Any], courses: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The Ninova classes of one registered OBS course: by CRN, else by code."""
    crn = str(row.get("crn") or "").strip()
    if crn:
        by_crn = [item for item in courses if crn_of_course(item) == crn]
        if by_crn:
            return by_crn
    code = obs_code(row)
    if not split_code(code):
        return []
    _tier, found = match_courses(
        code,
        courses,
        codes=lambda item: (item.get("code"),),
        names=lambda item: (),
        crn=lambda item: None,
    )
    return found


def close_matches(reference: str, courses: Sequence[dict[str, Any]], rows: Sequence[dict[str, Any]]) -> list[str]:
    """Labels of courses whose code or name is close to a reference that matched nothing."""
    target = normalize_lookup_text(reference).strip()
    target_code = split_code(reference)
    labels: dict[str, list[str]] = {}
    for item in courses:
        labels[course_label(item)] = [str(item.get("code") or ""), str(item.get("title") or "")]
    for row in rows:
        label = f"{obs_code(row)} ({row.get('dersAdiTR') or row.get('dersAdiEN') or '?'})"
        labels.setdefault(label, [obs_code(row), str(row.get("dersAdiTR") or ""), str(row.get("dersAdiEN") or "")])
    found: list[str] = []
    for label, keys in labels.items():
        for key in keys:
            if not key:
                continue
            key_code = split_code(key)
            same_branch_number = bool(
                target_code and key_code and target_code[0] == key_code[0] and target_code[1] == key_code[1]
            )
            ratio = difflib.SequenceMatcher(None, target, normalize_lookup_text(key)).ratio()
            if same_branch_number or ratio >= 0.75:
                found.append(label)
                break
    return found[:8]


def _ambiguous(reference: str, found: list[dict[str, Any]]) -> NinovaError:
    options = "; ".join(describe_course(item) for item in found[:8])
    return NinovaError(
        f"Ambiguous course reference: {reference}. Matches: {options}. "
        "Pass the URL of the one you mean."
    )


def resolve_course(
    reference: str,
    courses: list[dict[str, Any]],
    obs_rows: ObsRowsLoader | None = None,
) -> dict[str, Any]:
    """Find one Ninova course for a reference, or raise.

    The Ninova course list decides first; the first matching tier wins and
    two candidates are an error. Only when Ninova has no candidate are the
    registered OBS courses read (``obs_rows`` returns ``None`` when OBS cannot
    be read). Any match other than an exact code or full name is reported in
    ``matched_by`` with the ``requested`` reference.
    """
    tier, found = match_ninova(reference, courses)
    if len(found) > 1:
        raise _ambiguous(reference, found)
    if found:
        if tier in EXACT_TIERS:
            return found[0]
        # A tolerant match is never silent: the caller sees what was matched and how.
        return {**found[0], "matched_by": tier, "requested": reference}

    rows = (obs_rows() if obs_rows is not None else None) or []
    if rows:
        obs_tier, obs_found = match_obs(reference, rows)
        if len(obs_found) > 1:
            options = "; ".join(
                f"{obs_code(row)} ({row.get('dersAdiTR') or row.get('dersAdiEN') or '?'}; CRN {row.get('crn')})"
                for row in obs_found[:8]
            )
            raise NinovaError(f"Ambiguous course reference: {reference}. OBS matches: {options}.")
        if obs_found:
            row = obs_found[0]
            linked = ninova_courses_of_obs_row(row, courses)
            if len(linked) > 1:
                raise _ambiguous(reference, linked)
            if not linked:
                raise CourseNotOnNinova(obs_course_reference(row), reference)
            return {**linked[0], "matched_by": f"obs_{obs_tier}", "requested": reference}

    close = close_matches(reference, courses, rows)
    hint = f" Close matches: {', '.join(close)}." if close else ""
    raise NinovaError(f"Course not found: {reference}.{hint}{available_courses_hint(courses)}")


def course_display_name(
    code: str | None,
    *,
    courses: Sequence[dict[str, Any]] = (),
    obs_rows: Sequence[dict[str, Any]] = (),
    crn: str | None = None,
) -> str | None:
    """The name to show for a course, Turkish when known.

    Order: the Turkish OBS name of the CRN, the Turkish OBS name of the exact
    code, the Ninova title of the exact code, the English OBS name. ``None``
    when no source knows the course.
    """
    crn_text = str(crn or "").strip()
    if crn_text:
        for row in obs_rows:
            if str(row.get("crn") or "").strip() == crn_text and row.get("dersAdiTR"):
                return str(row["dersAdiTR"])
    target = split_code(code)
    if target is None:
        return None
    same = [row for row in obs_rows if split_code(obs_code(row)) == target]
    for row in same:
        if row.get("dersAdiTR"):
            return str(row["dersAdiTR"])
    for item in courses:
        if split_code(item.get("code")) == target and item.get("title"):
            return str(item["title"])
    for row in same:
        if row.get("dersAdiEN"):
            return str(row["dersAdiEN"])
    return None
