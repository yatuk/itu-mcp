"""Per-course attendance limits loaded from ~/.ninova_state/attendance-rules.json."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from .parsing import normalize_lookup_text

DEFAULT_MAX_ABSENCE_RATIO = 0.30
RULES_ENV = "NINOVA_ATTENDANCE_RULES"
RULES_FILENAME = "attendance-rules.json"

# İTÜ lists the compulsory internships as "<branch> 500" (CEN 500 and the
# like) and some programmes under an STJ branch code.
_INTERNSHIP_CODE = re.compile(r"^(?:STJ\s*\d+[A-Z]?|[A-Z]{2,4}\s*500[A-Z]?)$", re.IGNORECASE)


@dataclass
class CourseAttendanceRule:
    """One course's attendance policy; unset fields fall back to the default ratio."""

    code: str
    max_absence_ratio: float | None = None
    max_absent_hours: int | None = None
    min_attended_sessions: int | None = None
    ignore_before: date | None = None
    ignore_weeks: tuple[int, ...] = ()


@dataclass
class AttendanceRulesFile:
    default_max_absence_ratio: float = DEFAULT_MAX_ABSENCE_RATIO
    ignore_before: date | None = None
    courses: dict[str, CourseAttendanceRule] = field(default_factory=dict)

    def for_course(self, course: dict[str, Any] | None) -> CourseAttendanceRule:
        code = course_code(course)
        if code in self.courses:
            return self.courses[code]
        return CourseAttendanceRule(code=code or "")

    def effective_ignore_before(self, course_rule: CourseAttendanceRule) -> date | None:
        return course_rule.ignore_before or self.ignore_before


def course_code(course: dict[str, Any] | None) -> str:
    if not isinstance(course, dict):
        return ""
    return " ".join(str(course.get(key) or "").strip() for key in ("bransKodu", "dersKodu")).strip().upper()


def rules_path(state_dir: str | Path | None = None) -> Path:
    override = os.getenv(RULES_ENV)
    if override and str(override).strip():
        return Path(override).expanduser().resolve()
    root = Path(state_dir or os.getenv("NINOVA_STATE_DIR") or (Path.home() / ".ninova_state"))
    return root.expanduser().resolve() / RULES_FILENAME


def _parse_date(value: Any) -> date | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _parse_ratio(value: Any) -> float | None:
    if value is None:
        return None
    try:
        ratio = float(value)
    except (TypeError, ValueError):
        return None
    if 0 < ratio < 1:
        return ratio
    return None


def _parse_count(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    text = str(value or "").strip()
    return int(text) if text.isdigit() else None


def _normalize_rules_key(key: str) -> str:
    return re.sub(r"\s+", " ", key.strip().upper())


def load_attendance_rules(state_dir: str | Path | None = None) -> AttendanceRulesFile:
    """Read rules from disk; missing or invalid files keep the 30% default only."""
    path = rules_path(state_dir)
    result = AttendanceRulesFile()
    if not path.is_file():
        return result
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return result
    if not isinstance(payload, dict):
        return result
    default_ratio = _parse_ratio(payload.get("default_max_absence_ratio"))
    if default_ratio is not None:
        result.default_max_absence_ratio = default_ratio
    result.ignore_before = _parse_date(payload.get("ignore_before"))
    raw_courses = payload.get("courses")
    if not isinstance(raw_courses, dict):
        return result
    for key, row in raw_courses.items():
        if not isinstance(row, dict):
            continue
        code = _normalize_rules_key(str(key))
        ignore_weeks: list[int] = []
        for item in row.get("ignore_weeks") or []:
            try:
                ignore_weeks.append(int(item))
            except (TypeError, ValueError):
                continue
        rule = CourseAttendanceRule(
            code=code,
            max_absence_ratio=_parse_ratio(row.get("max_absence_ratio")),
            max_absent_hours=_parse_count(row.get("max_absent_hours")),
            min_attended_sessions=_parse_count(row.get("min_attended_sessions")),
            ignore_before=_parse_date(row.get("ignore_before")),
            ignore_weeks=tuple(sorted(set(ignore_weeks))),
        )
        result.courses[code] = rule
    return result


def add_drop_end_from_calendar(calendar: dict[str, Any] | None, today: date | None = None) -> date | None:
    """End of the current term's undergraduate add/drop period, from an academic calendar payload.

    The calendar covers a whole academic year, so a later term's add/drop is
    there too; only periods that have already ended by ``today`` count.
    """
    if not isinstance(calendar, dict):
        return None
    ends: list[date] = []
    for event in calendar.get("events") or []:
        if not isinstance(event, dict):
            continue
        if event.get("registration_kind") != "add_drop":
            continue
        if event.get("scope") == "graduate":
            continue
        parsed = _parse_date(event.get("end_date"))
        if parsed is not None and (today is None or parsed <= today):
            ends.append(parsed)
    return max(ends) if ends else None


class AddDropEnd:
    """The add/drop end date from the academic calendar, read once and only when needed.

    The calendar is a public page; reading it fails softly, and a failure only
    means add/drop sessions are not filtered (the rules file can still set
    ``ignore_before``).
    """

    def __init__(self, calendar_client: Any, today: date) -> None:
        self._client = calendar_client
        self._today = today
        self._read = False
        self.value: date | None = None
        self.error: str | None = None

    def get(self) -> date | None:
        if not self._read:
            self._read = True
            reader = getattr(self._client, "get_academic_calendar", None)
            if callable(reader):
                try:
                    self.value = add_drop_end_from_calendar(reader(), self._today)
                except Exception as exc:  # an optional public read
                    self.error = str(exc)[:300]
        return self.value

    def describe(self) -> dict[str, Any]:
        return {
            "end": self.value.isoformat() if self.value else None,
            "source": "academic_calendar" if self.value else None,
            "error": self.error,
        }


def has_dated_sessions(attendance_payload: dict[str, Any] | None) -> bool:
    """Whether any OBS slot carries a date, the only case add/drop filtering can apply to."""
    from .attendance_summary import _session_rows

    return isinstance(attendance_payload, dict) and any(row["date"] for row in _session_rows(attendance_payload))


def is_internship_course(
    course: dict[str, Any],
    *,
    attendance_payload: dict[str, Any] | None = None,
) -> bool:
    """Internship / staj classes have no class attendance to track."""
    code = course_code(course)
    if code and _INTERNSHIP_CODE.match(code):
        return True
    for key in ("dersTipiAdiTR", "dersTipiAdiEN", "dersAdiTR", "dersAdiEN"):
        text = normalize_lookup_text(str(course.get(key) or ""))
        if "staj" in text or "internship" in text:
            return True
    credit = course.get("kredi")
    if credit is None:
        credit = course.get("kredisiDec")
    try:
        credit_value = float(credit)
    except (TypeError, ValueError):
        credit_value = None
    if credit_value == 0 and attendance_payload is not None:
        from .attendance_summary import _session_rows

        if not _session_rows(attendance_payload):
            return True
    return False


def rule_summary(
    rule: CourseAttendanceRule, defaults: AttendanceRulesFile, *, max_absence_ratio: float | None = None,
) -> dict[str, Any]:
    """Serialize which limits apply for tool output."""
    payload: dict[str, Any] = {"code": rule.code or None}
    if rule.min_attended_sessions is not None:
        payload["min_attended_sessions"] = rule.min_attended_sessions
    if rule.max_absent_hours is not None:
        payload["max_absent_hours"] = rule.max_absent_hours
    if rule.min_attended_sessions is None and rule.max_absent_hours is None:
        if rule.max_absence_ratio is not None:
            payload["max_absence_ratio"] = rule.max_absence_ratio
        elif max_absence_ratio is not None and 0 < max_absence_ratio < 1:
            payload["max_absence_ratio"] = max_absence_ratio
        else:
            payload["max_absence_ratio"] = defaults.default_max_absence_ratio
    payload["source"] = "rules_file" if rule.code in defaults.courses else "default"
    ignore_before = defaults.effective_ignore_before(rule)
    if ignore_before is not None:
        payload["ignore_before"] = ignore_before.isoformat()
    if rule.ignore_weeks:
        payload["ignore_weeks"] = list(rule.ignore_weeks)
    return payload