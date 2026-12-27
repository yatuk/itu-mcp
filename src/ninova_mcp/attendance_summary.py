"""Compute human-friendly attendance / absence summaries from OBS payloads."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from .attendance_rules import AttendanceRulesFile, CourseAttendanceRule, course_code

_SESSION_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_SESSION_DATE_TR_RE = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})")


def _parse_ratio_percent(value: str | None) -> float | None:
    if not value:
        return None
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*%", value)
    if not match:
        return None
    return float(match.group(1).replace(",", "."))


def _parse_katilim_fraction(value: str | None) -> tuple[int | None, int | None, float | None]:
    """Parse strings like '30 / 42 (%71.4)'."""
    if not value:
        return None, None, None
    match = re.search(
        r"(\d+)\s*/\s*(\d+)(?:\s*\(\s*%?\s*(\d+(?:[.,]\d+)?)\s*%?\s*\))?",
        value,
    )
    if not match:
        return None, None, _parse_ratio_percent(value)
    present = int(match.group(1))
    total = int(match.group(2))
    pct = float(match.group(3).replace(",", ".")) if match.group(3) else (
        (present / total * 100.0) if total else None
    )
    return present, total, pct


def _parse_session_date(value: Any) -> date | None:
    """An ISO (``2026-10-05T00:00:00``) or Turkish (``05.10.2026``) date, else None."""
    if not isinstance(value, str):
        return None
    try:
        if match := _SESSION_DATE_RE.search(value):
            return date.fromisoformat(match.group(1))
        if match := _SESSION_DATE_TR_RE.search(value):
            return date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
    except ValueError:
        return None
    return None


def _first_date(*records: dict[str, Any]) -> date | None:
    for record in records:
        for key in ("tarih", "yoklamaTarihi", "dersTarihi", "tarihStr"):
            if parsed := _parse_session_date(record.get(key)):
                return parsed
    return None


def _session_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Every OBS attendance slot, with its week number and date when OBS gives one.

    Slots sit either under ``yoklamaSinifZamanListe`` (one entry per class day)
    or straight under the week; both shapes are read.
    """
    root = payload.get("sinifOgrenciYoklama") if isinstance(payload, dict) else None
    if not isinstance(root, dict):
        return []
    rows: list[dict[str, Any]] = []
    for week in root.get("yoklamaHaftaListe") or []:
        if not isinstance(week, dict):
            continue
        days = week.get("yoklamaSinifZamanListe") or [week]
        for day in days:
            if not isinstance(day, dict):
                continue
            for slot in day.get("yoklamaSaatListesi") or []:
                if not isinstance(slot, dict):
                    continue
                rows.append({
                    "week": week.get("haftaNo"),
                    "date": _first_date(slot, day, week),
                    "flag": slot.get("katildiMi"),
                    "hour": slot.get("saatNo"),
                })
    return rows


def _ignored(row: dict[str, Any], *, ignore_before: date | None, ignore_weeks: tuple[int, ...]) -> bool:
    """A slot in the add-drop period (on or before its end date, or in an ignored week)."""
    session_date = row.get("date")
    if ignore_before is not None and session_date is not None and session_date <= ignore_before:
        return True
    try:
        return bool(ignore_weeks) and int(row.get("week")) in ignore_weeks
    except (TypeError, ValueError):
        return False


def _weeks_recorded(payload: dict[str, Any] | None) -> int:
    root = payload.get("sinifOgrenciYoklama") if isinstance(payload, dict) else None
    return len(root.get("yoklamaHaftaListe") or []) if isinstance(root, dict) else 0


def session_marks(
    attendance_payload: dict[str, Any] | None,
    *,
    ignore_before: date | None = None,
    ignore_weeks: tuple[int, ...] = (),
) -> dict[str, Any]:
    """Count present / absent / not-entered OBS slots and list them by date.

    A slot whose ``katildiMi`` is neither true nor false has not been entered
    yet; it is ``not_entered``, never an absence. Slots in the add-drop period
    are listed as ``ignored_add_drop`` and kept out of the counts.
    """
    present = absent = not_entered = ignored = ignored_absent = 0
    sessions: list[dict[str, Any]] = []
    rows = _session_rows(attendance_payload or {})
    for row in rows:
        flag = row["flag"]
        if _ignored(row, ignore_before=ignore_before, ignore_weeks=ignore_weeks):
            status = "ignored_add_drop"
            ignored += 1
            ignored_absent += flag is False
        elif flag is True:
            status, present = "present", present + 1
        elif flag is False:
            status, absent = "absent", absent + 1
        else:
            status, not_entered = "not_entered", not_entered + 1
        sessions.append({
            "date": row["date"].isoformat() if row["date"] else None,
            "week": row["week"],
            "hour": row["hour"],
            "status": status,
        })
    return {
        "present_marks": present,
        "absent_marks": absent,
        "unknown_marks": not_entered,
        "weeks_recorded": _weeks_recorded(attendance_payload),
        "session_marks": present + absent + not_entered,
        "ignored_add_drop_marks": ignored,
        "ignored_absent_marks": ignored_absent,
        "sessions": sessions,
    }


def _count_marks(payload: dict[str, Any]) -> dict[str, Any]:
    marks = session_marks(payload)
    marks.pop("sessions")
    return marks


def course_reference(course: dict[str, Any] | None) -> dict[str, Any] | None:
    """A short pointer to the class; the full record is already in the tool's ``class`` field."""
    if not isinstance(course, dict):
        return None
    reference = {
        "sinifId": course.get("sinifId"),
        "crn": course.get("crn"),
        "code": course_code(course) or None,
        "title": course.get("dersAdiTR") or course.get("dersAdiEN"),
    }
    return {key: value for key, value in reference.items() if value not in (None, "")}


def _nothing_recorded(payload: dict[str, Any]) -> bool:
    """OBS answers a class without any attendance entry with a ``...YoklamaYok`` code."""
    root = payload.get("sinifOgrenciYoklama")
    code = str(payload.get("resultCode") or "")
    if root is None:
        return code.endswith("YoklamaYok")
    return (
        isinstance(root, dict)
        and not (root.get("yoklamaHaftaListe") or [])
        and not root.get("katilim")
        and code.endswith("YoklamaYok")
    )


def effective_max_ratio(
    rule: CourseAttendanceRule,
    defaults: AttendanceRulesFile,
    *,
    max_absence_ratio: float | None,
) -> float:
    """The course's own ratio, else the caller's, else the rules file default."""
    if rule.max_absence_ratio is not None:
        return rule.max_absence_ratio
    if max_absence_ratio is not None and 0 < max_absence_ratio < 1:
        return max_absence_ratio
    return defaults.default_max_absence_ratio


def _latest(*dates: date | None) -> date | None:
    known = [value for value in dates if value is not None]
    return max(known) if known else None


def summarize_obs_attendance(
    attendance_payload: dict[str, Any] | None,
    *,
    max_absence_ratio: float = 0.30,
    course: dict[str, Any] | None = None,
    rules: AttendanceRulesFile | None = None,
    course_rule: CourseAttendanceRule | None = None,
    ignore_before: date | None = None,
    remembered: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a short absence-risk summary.

    A ratio is a share of the whole term, which OBS does not state: it is
    applied only to ``remembered`` (``TermTotals.recall``), never to the hours
    recorded so far. ``allowance_basis`` says which case it was.

    ITU practice often treats roughly 30% absence as the FF boundary for many
    courses. A course's own rule from attendance-rules.json (a ratio, a number
    of hours, or a minimum of attended sessions) replaces that default.
    """
    defaults = rules or AttendanceRulesFile()
    rule = course_rule or defaults.for_course(course)
    ratio = effective_max_ratio(rule, defaults, max_absence_ratio=max_absence_ratio)
    if ratio <= 0 or ratio >= 1:
        ratio = 0.30
    effective_ignore = _latest(ignore_before, defaults.effective_ignore_before(rule))

    reference = course_reference(course)
    if not attendance_payload:
        return {
            "available": False,
            "status": "unavailable",
            "message": "Yoklama verisi alınamadı.",
            "course": reference,
        }

    root = attendance_payload.get("sinifOgrenciYoklama")
    if _nothing_recorded(attendance_payload):
        return {
            "available": False,
            "status": "no_attendance_recorded",
            "message": "Bu sınıf için henüz yoklama girilmemiş.",
            "result_code": attendance_payload.get("resultCode"),
            "course": reference,
        }
    if root is None:
        # OBS sends its generic success text with an empty record, so that
        # text is not repeated as if it described the attendance.
        return {
            "available": False,
            "status": "unavailable",
            "message": "OBS bu sınıf için yoklama kaydı döndürmedi.",
            "result_code": attendance_payload.get("resultCode"),
            "course": reference,
        }

    marks = session_marks(attendance_payload, ignore_before=effective_ignore, ignore_weeks=rule.ignore_weeks)
    sessions = marks.pop("sessions")
    present_str = root.get("katilim") if isinstance(root, dict) else None
    genel = root.get("genelKatilim") if isinstance(root, dict) else None
    present, total, attend_pct = _parse_katilim_fraction(
        present_str if isinstance(present_str, str) else None
    )
    # OBS's own fraction counts the add/drop period; the slot counts already leave it out.
    taken_back = marks["ignored_absent_marks"] if present is not None else 0
    if present is None and marks["present_marks"] + marks["absent_marks"]:
        # Slots not entered yet are neither attended nor missed.
        present = marks["present_marks"]
        total = marks["present_marks"] + marks["absent_marks"]
    if attend_pct is None and present is not None and total:
        attend_pct = present / total * 100.0

    absent = marks["absent_marks"]
    if total is not None and present is not None and total >= present:
        # Prefer fraction-derived absence when consistent.
        absent = max(0, total - present - taken_back)

    absence_pct = round(absent / total * 100.0, 2) if total else None

    if remembered and remembered["term_hours"] < (total or 0):
        remembered = None
    term_hours = remembered["term_hours"] if remembered else None
    max_absent_allowed: int | None = None
    if rule.max_absent_hours is not None:
        max_absent_allowed = rule.max_absent_hours
    elif rule.min_attended_sessions is None and term_hours:
        # A small margin: 0.30 * 10 is 2.9999... in floating point.
        max_absent_allowed = int(term_hours * ratio + 1e-9)

    remaining_absences: int | None = None
    over_limit: bool | None = None
    absences_over_limit: int | None = None
    if max_absent_allowed is not None:
        # Never negative: the hours past the limit are reported separately.
        remaining_absences = max(0, max_absent_allowed - absent)
        over_limit = absent > max_absent_allowed
        absences_over_limit = max(0, absent - max_absent_allowed) or None

    if over_limit:
        risk, risk_tr = "critical", "kritik"
    elif remaining_absences is not None and total:
        # One more missed day uses up the allowance (as in the overview), or
        # the last ~5% of the hours when the length of a day is not known.
        day_hours = remembered["hours_per_class_day"] if remembered else None
        if remaining_absences < 2 * day_hours if day_hours else remaining_absences <= max(1, int(0.05 * total)):
            risk, risk_tr = "warning", "dikkat"
        else:
            risk, risk_tr = "ok", "uygun"
    elif rule.min_attended_sessions is not None and (present or 0) >= rule.min_attended_sessions:
        risk, risk_tr = "ok", "uygun"
    else:
        risk, risk_tr = "unknown", "bilinmiyor"

    summary_tr = ""
    if present is not None and total is not None:
        summary_tr = (
            f"{present}/{total} oturuma katildin "
            f"(devamsizlik %{absence_pct if absence_pct is not None else '?'}). "
        )
        if rule.min_attended_sessions is not None:
            summary_tr += (
                f"Kural en az {rule.min_attended_sessions} oturuma katilmak; "
                "kalan hak OBS kaydindan hesaplanamiyor."
            )
        elif max_absent_allowed is not None:
            limit = (
                f"{rule.max_absent_hours} saat sinirina"
                if rule.max_absent_hours is not None
                else f"Yaklasik %{int(ratio * 100)} sinirina"
            )
            summary_tr += f"{limit} gore en fazla {max_absent_allowed} devamsizlik; kalan hak {remaining_absences}."
            if remembered and rule.max_absent_hours is None:
                summary_tr += f" Dönem toplamı ({term_hours} saat) {remembered['read_on']} tarihli kayıttan alındı."
            if over_limit:
                summary_tr += " Sinir asilmis olabilir; hocanin kurali dogrula."
        else:
            summary_tr += "Dönem toplamı bilinmediği için sınır ve kalan hak hesaplanamadı."
        if genel:
            summary_tr += f" Genel katilim: {genel}."

    if rule.min_attended_sessions is not None:
        rule_text = f"en az {rule.min_attended_sessions} oturum kuralini"
    elif rule.max_absent_hours is not None:
        rule_text = f"en fazla {rule.max_absent_hours} saat kuralini"
    elif rule.max_absence_ratio is not None:
        rule_text = f"dersin %{int(ratio * 100)} kuralini"
    else:
        rule_text = f"varsayilan %{int(ratio * 100)} kurali"

    result: dict[str, Any] = {
        "available": True,
        "status": "ok",
        "course": reference,
        "raw_labels": {
            "katilim": present_str,
            "genel_katilim": genel,
        },
        "present": present,
        "absent": absent,
        "total_sessions": total,
        "attendance_percent": round(attend_pct, 2) if attend_pct is not None else None,
        "absence_percent": absence_pct,
        "max_absence_ratio_assumed": ratio,
        "max_absences_allowed": max_absent_allowed,
        "remaining_absences": remaining_absences,
        "term_hours": term_hours,
        "allowance_basis": "remembered_term" if remembered else "unknown_term_total",
        "over_limit": over_limit,
        "risk": risk,
        "risk_tr": risk_tr,
        "marks": marks,
        "summary_tr": summary_tr,
        "disclaimer_tr": f"Devamsizlik siniri derse gore degisebilir; bu ozet {rule_text} kullanir.",
    }
    if remembered:
        result["term_hours_read_on"] = remembered["read_on"]
        result["term_hours_age_days"] = remembered["age_days"]
    if absences_over_limit:
        result["absences_over_limit"] = absences_over_limit
    if rule.min_attended_sessions is not None:
        result["min_attended_sessions"] = rule.min_attended_sessions
    if rule.max_absent_hours is not None:
        result["max_absent_hours"] = rule.max_absent_hours
    if effective_ignore is not None:
        result["ignore_before"] = effective_ignore.isoformat()
    if any(session["date"] for session in sessions):
        # Dated sessions only: undated slots add nothing a caller can act on.
        result["sessions"] = sessions
    return result
