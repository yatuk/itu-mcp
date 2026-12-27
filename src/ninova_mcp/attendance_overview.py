"""How many more classes can be missed, course by course, from every source.

OBS knows which hours were missed but only counts the hours recorded so far,
so an allowance taken from it grows during the term. The Ninova grid knows how
many hours the whole term has. Put together they give the hours still left.
The physics pool site has its own record and its own rule ("at least 7
lectures"), which is authoritative for FIZ courses when available.

Pure functions, no I/O.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from .attendance_rules import (
    AttendanceRulesFile,
    CourseAttendanceRule,
    course_code,
    rule_summary,
)
from .attendance_summary import effective_max_ratio, summarize_obs_attendance

DEFAULT_MAX_ABSENCE_RATIO = 0.30
RISK_ORDER = {"critical": 0, "warning": 1, "ok": 2, "unknown": 3}
_MINIMUM_RE = re.compile(r"(?:at least|en az)\s+(\d{1,2})\b", re.IGNORECASE)


def term_hours(grid: dict[str, Any] | None) -> tuple[int | None, int | None]:
    """``(hours in the term, hours on a usual class day)`` from the Ninova grid.

    Every scheduled session counts, future ones included: the limit is a share
    of the whole term, not of the part already taught.
    """
    if not isinstance(grid, dict):
        return None, None
    sizes: list[int] = []
    for week in grid.get("weeks") or []:
        for session in week.get("sessions") or []:
            size = sum(int(session.get(key) or 0) for key in (
                "present_count", "absent_count", "unmarked_or_absent_count", "future_count",
            ))
            if size:
                sizes.append(size)
    if not sizes:
        return None, None
    return sum(sizes), max(set(sizes), key=sizes.count)


def hours_risk(left: int | None, day_hours: int | None) -> str:
    """``warning`` when one more missed day uses up the allowance."""
    if left is None:
        return "unknown"
    if left < 0:
        return "critical"
    return "warning" if left < 2 * (day_hours or 1) else "ok"


def obs_allowance(
    payload: dict[str, Any] | None,
    grid: dict[str, Any] | None,
    max_absence_ratio: float = DEFAULT_MAX_ABSENCE_RATIO,
    *,
    rules: AttendanceRulesFile | None = None,
    course_rule: CourseAttendanceRule | None = None,
    ignore_before: date | None = None,
    course: dict[str, Any] | None = None,
    remembered: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The missed and remaining hours of one course by the OBS record.

    ``remembered`` is the term total of an earlier Ninova read
    (``TermTotals.recall``), used when the grid gives none. ``status`` is about
    the OBS record; ``allowance_basis`` says what the limit was sized from.
    """
    rules = rules or AttendanceRulesFile()
    rule = course_rule or rules.for_course(course)
    ratio = effective_max_ratio(rule, rules, max_absence_ratio=max_absence_ratio)
    summary = summarize_obs_attendance(
        payload, max_absence_ratio=ratio, course=course, rules=rules, course_rule=rule,
        ignore_before=ignore_before,
    )
    if not summary.get("available"):
        return {"status": summary["status"], "message": summary["message"], "risk": "unknown"}
    total, day_hours = term_hours(grid)
    recorded, absent = summary.get("total_sessions"), summary.get("absent")
    if recorded is None or absent is None:
        return {"status": "unavailable", "message": "Yoklama sayıları okunamadı.", "risk": "unknown"}
    basis = "term"
    if total is None or total < recorded:
        if remembered and remembered["term_hours"] >= recorded:
            total, day_hours, basis = remembered["term_hours"], remembered["hours_per_class_day"], "remembered_term"
        else:
            # The hours recorded so far are not the term: a share of them is
            # not the limit, so no number is claimed.
            total, basis = None, "unknown_term_total"
    limit_kind = "ratio"
    raw_left: int | None
    if rule.max_absent_hours is not None:
        limit_kind, allowed = "max_absent_hours", rule.max_absent_hours
        raw_left = allowed - absent
    elif rule.min_attended_sessions is not None:
        # A minimum of attended sessions cannot be turned into hours from OBS
        # alone (future sessions are not in the record), so no number is
        # claimed; the physics pool record answers this when it is available.
        limit_kind, allowed, raw_left = "min_attended_sessions", None, None
    elif total is None:
        allowed = raw_left = None
    else:
        # A small margin: 0.30 * 10 is 2.9999... in floating point.
        allowed = int(total * ratio + 1e-9)
        raw_left = allowed - absent
    left = max(0, raw_left) if raw_left is not None else None
    if raw_left is None:
        present = summary.get("present") or 0
        risk = "ok" if rule.min_attended_sessions is not None and present >= rule.min_attended_sessions else "unknown"
    else:
        risk = hours_risk(raw_left, day_hours)
    result: dict[str, Any] = {
        "status": "ok",
        "present_hours": summary.get("present"),
        "missed_hours": absent,
        "recorded_hours": recorded,
        "term_hours": total,
        "allowance_basis": basis,
        "limit_kind": limit_kind,
        "allowed_hours": allowed,
        # Never negative: hours past the limit are reported separately.
        "remaining_hours": left,
        "hours_per_class_day": day_hours,
        "remaining_class_days": (left // day_hours) if day_hours and left is not None else None,
        "risk": risk,
        "over_limit": raw_left is not None and raw_left < 0,
    }
    if basis == "remembered_term" and remembered:
        result["term_hours_read_on"] = remembered["read_on"]
        result["term_hours_age_days"] = remembered["age_days"]
    if raw_left is not None and raw_left < 0:
        result["hours_over_limit"] = -raw_left
    if rule.min_attended_sessions is not None:
        result["min_attended_sessions"] = rule.min_attended_sessions
    if summary.get("ignore_before"):
        result["ignore_before"] = summary["ignore_before"]
        result["ignored_add_drop_absences"] = summary["marks"].get("ignored_absent_marks", 0)
    if summary.get("sessions"):
        result["sessions"] = summary["sessions"]
    return result


def physics_allowance(course: dict[str, Any], rules: list[str], today: date) -> dict[str, Any]:
    """The pool site's own rule: a minimum number of attended lectures."""
    lectures = course.get("lectures") or []
    minimum = next((int(m.group(1)) for rule in rules if (m := _MINIMUM_RE.search(rule))), None)
    present = sum(item.get("attendance") in {"present", "exempt"} for item in lectures)
    absent = sum(item.get("attendance") == "absent" for item in lectures)
    open_lectures = [item for item in lectures if item.get("attendance") == "no_data_yet"]
    upcoming = [item for item in open_lectures if (item.get("date") or "") >= today.isoformat()]
    result: dict[str, Any] = {
        "status": "ok",
        "present_lectures": present,
        "missed_lectures": absent,
        "lectures_without_data_yet": len(open_lectures),
        "upcoming_lectures": len(upcoming),
        "next_lecture": upcoming[0].get("date") if upcoming else None,
        "minimum_lectures": minimum,
        "risk": "unknown",
        "sessions": [{"date": item.get("date"), "status": item.get("attendance")} for item in lectures],
    }
    if minimum is None:
        return result
    needed = max(0, minimum - present)
    # A past lecture without data may still turn into an attended one.
    spare = len(open_lectures) - needed
    result.update(
        still_needed=needed,
        can_still_miss=max(0, spare),
        risk="critical" if spare < 0 else "ok" if needed == 0 or spare >= 2 else "warning",
    )
    return result


def physics_is_authoritative(course: dict[str, Any], physics: dict[str, Any] | None) -> bool:
    """The pool record decides for a FIZ course once it holds the rule or any lecture."""
    if not physics or str(course.get("bransKodu") or "").strip().upper() != "FIZ":
        return False
    return physics.get("status") == "ok" and (
        physics.get("minimum_lectures") is not None or bool(physics.get("sessions"))
    )


def _describe_physics(physics: dict[str, Any]) -> str | None:
    minimum = physics.get("minimum_lectures")
    if minimum is None:
        if "present_lectures" not in physics:
            return None
        return f"Fizik havuz: {physics['present_lectures']} derste var, {physics.get('missed_lectures', 0)} devamsızlık."
    if physics.get("still_needed", 0) == 0:
        return f"Fizik havuz: en az {minimum} ders şartı sağlandı."
    return (
        f"Fizik havuz: {physics['present_lectures']} derste var, en az {minimum} gerekiyor. "
        f"Sonucu belli olmayan {physics['lectures_without_data_yet']} dersin en az "
        f"{physics['still_needed']} tanesine katılmış olmak şart."
    )


def describe(
    name: str, obs: dict[str, Any], physics: dict[str, Any] | None, *, attendance_source: str = "obs",
) -> str:
    """One Turkish sentence per source, ready to be shown.

    When the physics pool is the authority only its sentence is shown, so the
    summary never puts an OBS "0 left" next to a pool "ok".
    """
    if attendance_source == "physics_pool" and physics:
        return f"{name}: " + (_describe_physics(physics) or "Fizik havuz kaydı okundu.")
    parts = []
    if obs["status"] == "ok":
        left, days = obs["remaining_hours"], obs["remaining_class_days"]
        if obs.get("limit_kind") == "min_attended_sessions":
            text = (
                f"{obs['missed_hours']} saat devamsızlık; kural en az {obs['min_attended_sessions']} "
                "derse katılmak, kalan hak OBS'ten hesaplanamıyor."
            )
        elif obs["allowed_hours"] is None:
            text = (
                f"{obs['missed_hours']} saat devamsızlık; dönem toplamı Ninova'dan okunamadığı için "
                "sınır ve kalan hak hesaplanamadı."
            )
        else:
            text = f"{obs['missed_hours']} saat devamsızlık, sınır yaklaşık {obs['allowed_hours']} saat. "
            if obs.get("over_limit"):
                text += f"Sınır {obs['hours_over_limit']} saat aşılmış görünüyor."
            elif days is None:
                text += f"Kalan hak {left} saat."
            elif days == 0:
                text += f"Kalan hak {left} saat, tam bir ders günü bile kaçırılamaz."
            else:
                text += f"Kalan hak {left} saat, yaklaşık {days} ders günü."
            if obs["allowance_basis"] == "remembered_term" and obs["limit_kind"] == "ratio":
                text += (
                    f" Dönem toplamı ({obs['term_hours']} saat) Ninova'dan şimdi okunamadı, "
                    f"{obs['term_hours_read_on']} tarihli kayıttan alındı."
                )
        parts.append(text)
    else:
        parts.append(obs["message"])
    if physics:
        physics_text = _describe_physics(physics)
        if physics_text and physics.get("minimum_lectures") is not None:
            parts.append(physics_text)
    return f"{name}: " + " ".join(parts)


def internship_entry(course: dict[str, Any]) -> dict[str, Any]:
    """An internship course has no class attendance: listed, never warned about."""
    name = str(course.get("dersAdiTR") or course.get("dersAdiEN") or "").strip()
    code = course_code(course) or None
    return {
        "course": name or code,
        "code": code,
        "crn": course.get("crn"),
        "skipped": "internship",
        "risk": "unknown",
        "summary": f"{name or code}: staj dersi, devam takibi yok.",
    }


def course_entry(
    course: dict[str, Any],
    payload: dict[str, Any] | None,
    grid: dict[str, Any] | None,
    physics: dict[str, Any] | None,
    *,
    max_absence_ratio: float = DEFAULT_MAX_ABSENCE_RATIO,
    rules: AttendanceRulesFile | None = None,
    course_rule: CourseAttendanceRule | None = None,
    ignore_before: date | None = None,
    remembered: dict[str, Any] | None = None,
) -> dict[str, Any]:
    rules = rules or AttendanceRulesFile()
    rule = course_rule or rules.for_course(course)
    obs = obs_allowance(
        payload, grid, max_absence_ratio, rules=rules, course_rule=rule, ignore_before=ignore_before, course=course,
        remembered=remembered,
    )
    name = str(course.get("dersAdiTR") or course.get("dersAdiEN") or "").strip()
    code = course_code(course)
    if physics is not None and physics_is_authoritative(course, physics):
        source, risk = "physics_pool", physics["risk"]
        remaining = physics.get("can_still_miss")
    else:
        # Without an authoritative pool record the stricter source decides.
        source = "obs"
        risks = [obs["risk"]] + ([physics["risk"]] if physics and physics.get("risk") else [])
        risk = min(risks, key=RISK_ORDER.__getitem__)
        remaining = obs.get("remaining_hours")
    entry: dict[str, Any] = {
        "course": name or code, "code": code or None, "crn": course.get("crn"),
        "attendance_source": source,
        "risk": risk,
        "remaining_absences": remaining,
        "summary": describe(name or code, obs, physics, attendance_source=source),
        "rule": rule_summary(rule, rules, max_absence_ratio=max_absence_ratio),
        "obs": obs,
    }
    if physics:
        entry["physics_pool"] = physics
    return entry
