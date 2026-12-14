"""How many more classes can be missed, course by course, from every source.

OBS knows which hours were missed but only counts the hours recorded so far,
so an allowance taken from it grows during the term. The Ninova grid knows how
many hours the whole term has. Put together they give the hours still left.
The physics pool site has its own record and its own rule ("at least 7
lectures"), which is reported next to the OBS count and never mixed into it:
the two are kept by different people and can disagree.

Pure functions, no I/O.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from .attendance_summary import summarize_obs_attendance

DEFAULT_MAX_ABSENCE_RATIO = 0.30
RISK_ORDER = {"critical": 0, "warning": 1, "ok": 2, "unknown": 3}
_MINIMUM_RE = re.compile(r"(?:at least|en az)\s+(\d{1,2})\b", re.IGNORECASE)


def term_hours(grid: dict[str, Any] | None) -> tuple[int | None, int | None]:
    """``(hours in the term, hours on a usual class day)`` from the Ninova grid."""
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
    payload: dict[str, Any] | None, grid: dict[str, Any] | None, max_absence_ratio: float,
) -> dict[str, Any]:
    """The missed and remaining hours of one course by the OBS record."""
    summary = summarize_obs_attendance(payload, max_absence_ratio=max_absence_ratio)
    if not summary.get("available"):
        return {"status": summary["status"], "message": summary["message"], "risk": "unknown"}
    total, day_hours = term_hours(grid)
    recorded, absent = summary.get("total_sessions"), summary.get("absent")
    if recorded is None or absent is None:
        return {"status": "unavailable", "message": "Yoklama sayıları okunamadı.", "risk": "unknown"}
    basis = "term"
    if total is None or total < recorded:
        # Without the grid only the hours recorded so far are known, and the
        # allowance is lower than it will be at the end of the term.
        total, basis = recorded, "recorded_so_far"
    # A small margin: 0.30 * 10 is 2.9999... in floating point.
    allowed = int(total * max_absence_ratio + 1e-9)
    left = allowed - absent
    result: dict[str, Any] = {
        "status": "ok",
        "present_hours": summary.get("present"),
        "missed_hours": absent,
        "recorded_hours": recorded,
        "term_hours": total,
        "allowance_basis": basis,
        "allowed_hours": allowed,
        "remaining_hours": left,
        "hours_per_class_day": day_hours,
        "remaining_class_days": max(0, left) // day_hours if day_hours else None,
        "risk": hours_risk(left, day_hours),
    }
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


def describe(name: str, obs: dict[str, Any], physics: dict[str, Any] | None) -> str:
    """One Turkish sentence per source, ready to be shown."""
    parts = []
    if obs["status"] == "ok":
        left, days = obs["remaining_hours"], obs["remaining_class_days"]
        text = f"{obs['missed_hours']} saat devamsızlık, sınır yaklaşık {obs['allowed_hours']} saat. "
        if left < 0:
            text += f"Sınır {-left} saat aşılmış görünüyor."
        elif days is None:
            text += f"Kalan hak {left} saat."
        elif days == 0:
            text += f"Kalan hak {left} saat, tam bir ders günü bile kaçırılamaz."
        else:
            text += f"Kalan hak {left} saat, yaklaşık {days} ders günü."
        if obs["allowance_basis"] == "recorded_so_far":
            text += " Dönem toplamı okunamadı, hak yalnızca işlenen saatlere göre hesaplandı."
        parts.append(text)
    else:
        parts.append(obs["message"])
    if physics and physics.get("minimum_lectures") is not None:
        if physics["still_needed"] == 0:
            parts.append(f"Fizik havuz: en az {physics['minimum_lectures']} ders şartı sağlandı.")
        else:
            parts.append(
                f"Fizik havuz: {physics['present_lectures']} derste var, en az {physics['minimum_lectures']} gerekiyor. "
                f"Sonucu belli olmayan {physics['lectures_without_data_yet']} dersin en az "
                f"{physics['still_needed']} tanesine katılmış olmak şart."
            )
    return f"{name}: " + " ".join(parts)


def course_entry(
    course: dict[str, Any], payload: dict[str, Any] | None, grid: dict[str, Any] | None,
    physics: dict[str, Any] | None, *, max_absence_ratio: float,
) -> dict[str, Any]:
    obs = obs_allowance(payload, grid, max_absence_ratio)
    risks = [obs["risk"]] + ([physics["risk"]] if physics else [])
    name = str(course.get("dersAdiTR") or course.get("dersAdiEN") or "").strip()
    code = " ".join(str(course.get(key) or "").strip() for key in ("bransKodu", "dersKodu")).strip()
    entry: dict[str, Any] = {
        "course": name or code, "code": code or None, "crn": course.get("crn"),
        # The stricter source decides.
        "risk": min(risks, key=RISK_ORDER.__getitem__),
        "summary": describe(name or code, obs, physics),
        "obs": obs,
    }
    if physics:
        entry["physics_pool"] = physics
    return entry
