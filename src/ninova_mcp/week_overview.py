"""One dated list of what is coming, from every system that knows about it.

``build_week`` asks each source separately. A source that fails is named in
``sources`` with its error and the others are still returned, so a missing
deadline is never mistaken for "nothing is due".
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .parsing import normalize_lookup_text

TURKIYE = ZoneInfo("Europe/Istanbul")
MAX_MAIL = 10
MAIL_SCAN = 100
# Folded words; a match makes a mail worth showing.
_MAIL_WORDS = (
    "sinav", "vize", "final", "quiz", "odev", "teslim", "proje", "yoklama", "devamsizlik", "not itiraz",
    "staj", "kayit", "danisman", "mazeret", "butunleme", "son gun", "son tarih", "exam", "midterm",
    "homework", "assignment", "deadline", "attendance", "grade", "internship", "registration",
)
_AUTOMATIC_RE = re.compile(r"no-?reply|noreply|do-?not-?reply|mailer-daemon|notification|bildirim", re.IGNORECASE)
# Mailing list subjects start with the list's name: "[Tumokul] ...".
_LIST_RE = re.compile(r"^\s*(?:(?:re|fwd?|ynt|ilt)\s*:\s*)*\[[^\]]{2,80}\]", re.IGNORECASE)


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def local_time(value: Any) -> datetime | None:
    """An ISO text or a Unix time as Türkiye time. A time without a zone is already local."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, tz=UTC).astimezone(TURKIYE)
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed.astimezone(TURKIYE) if parsed.tzinfo else parsed.replace(tzinfo=TURKIYE)


def _item(kind: str, source: str, course: Any, title: Any, when: datetime | None, **extra: Any) -> dict[str, Any]:
    return {
        "type": kind, "source": source, "course": _text(course) or None, "title": _text(title) or None,
        "starts_at": when.isoformat() if when else None, **extra,
    }


def deadline_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        _item(
            "deadline", "ninova", (row.get("course") or {}).get("title"), row.get("title"),
            local_time(row.get("submission_end_iso")), submitted=bool(row.get("is_fully_uploaded")), url=row.get("url"),
        )
        for row in payload.get("deadlines") or []
    ]


def moodle_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        _item("moodle_event", "moodle", row.get("course"), row.get("name"), local_time(row.get("due_timestamp")),
              url=row.get("url"))
        for row in payload.get("events") or []
    ]


def final_exam_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """``finalBilgiList`` rows; the names of the rooms are taken as OBS sends them."""
    items = []
    for row in (payload.get("final_calendar") or {}).get("finalBilgiList") or []:
        rooms = [
            " ".join(dict.fromkeys(
                _text(value) for key, value in place.items() if isinstance(value, str) and value.strip() and "EN" not in key
            )) if isinstance(place, dict) else str(place)
            for place in row.get("finalMekanList") or []
        ]
        end = local_time(row.get("bitisTarihi"))
        items.append(_item(
            "final_exam", "obs", row.get("dersAdiTR"), "Final", local_time(row.get("baslangicTarihi")),
            ends_at=end.isoformat() if end else None, code=row.get("dersKodu"),
            place=", ".join(dict.fromkeys(_text(room) for room in rooms if room.strip())) or None,
        ))
    return items


def physics_exam_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        _item(
            "exam", "physics_pool", row.get("course"), row.get("exam"),
            local_time(f"{row['date']}T{row.get('start') or '00:00'}") if row.get("date") else None,
            place=_text(" ".join(str(row.get(key) or "") for key in ("campus", "building", "hall"))) or None,
        )
        for row in payload.get("exams") or []
    ]


def physics_quiz_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    items = []
    for course in payload.get("courses") or []:
        for lecture in course.get("lectures") or []:
            quiz = lecture.get("quiz") or {}
            if quiz.get("number") is None or quiz.get("status") != "no_data_yet" or not lecture.get("date"):
                continue
            start = str(lecture.get("time") or "00:00").split("-")[0]
            items.append(_item(
                "quiz", "physics_pool", course.get("course"), f"Kısa sınav {quiz['number']}",
                local_time(f"{lecture['date']}T{start}"),
            ))
    return items


def important_mail(messages: list[dict[str, Any]], course_names: list[str]) -> list[dict[str, Any]]:
    """Mail that looks personal or course related, with the reason it was picked.

    Announcement lists and automatic senders are left out unless the subject
    names one of the student's own courses.
    """
    names = [(name, folded) for name in course_names if len(folded := normalize_lookup_text(name)) >= 5]
    picked = []
    for message in messages:
        subject, sender = str(message.get("subject") or ""), str(message.get("from") or "")
        folded = normalize_lookup_text(subject)
        compact = folded.replace(" ", "")
        courses = [name for name, key in names if key in folded or key.replace(" ", "") in compact]
        bulk = bool(_LIST_RE.match(subject)) or bool(_AUTOMATIC_RE.search(sender))
        words = [word for word in _MAIL_WORDS if re.search(rf"\b{re.escape(word)}", folded)]
        if courses:
            reason = f"ders: {courses[0]}"
        elif bulk:
            continue
        elif re.match(r"\s*(re|ynt)\s*:", subject, re.IGNORECASE):
            reason = "yanıt"
        elif "itu.edu.tr" not in sender.lower():
            # Newsletters use the same words as course mail.
            continue
        else:
            reason = f"konu: {words[0]}" if words else "doğrudan İTÜ adresinden"
        picked.append({
            "uid": message.get("uid"), "mailbox": message.get("mailbox"), "from": sender, "subject": subject,
            "date": message.get("date_iso") or message.get("date"), "unread": message.get("unread"), "reason": reason,
        })
    return picked


def build_week(
    loaders: dict[str, Callable[[], list[dict[str, Any]]]], *, days: int, now: datetime,
) -> dict[str, Any]:
    """Run every dated source and keep what falls between now and ``days`` ahead."""
    now = now.astimezone(TURKIYE)
    last_day = now.date() + timedelta(days=days)
    items: list[dict[str, Any]] = []
    later: list[dict[str, Any]] = []
    sources: dict[str, dict[str, Any]] = {}
    for name, load in loaders.items():
        try:
            found = load()
        except Exception as exc:
            sources[name] = {"status": "error", "error": _text(exc)[:300] or type(exc).__name__}
            continue
        undated = [item for item in found if item["starts_at"] is None]
        ahead = [item for item in found if item["starts_at"] and datetime.fromisoformat(item["starts_at"]) >= now]
        inside = [item for item in ahead if datetime.fromisoformat(item["starts_at"]).date() <= last_day]
        items += inside + undated
        later += [item for item in ahead if item not in inside]
        sources[name] = {"status": "ok", "in_window": len(inside)}
        if undated:
            sources[name]["without_date"] = len(undated)
    for item in items:
        if item["starts_at"]:
            item["days_left"] = (datetime.fromisoformat(item["starts_at"]).date() - now.date()).days
    items.sort(key=lambda item: (item["starts_at"] is None, item["starts_at"] or ""))
    exams = sorted((i for i in later if i["type"] in {"exam", "final_exam"}), key=lambda i: i["starts_at"])
    return {
        "today": now.date().isoformat(),
        "until": last_day.isoformat(),
        "count": len(items),
        "items": items,
        "next_exams_after_window": exams[:3],
        "sources": sources,
    }


def term_week(term_starts: list[str], today: date) -> int | None:
    """The week number of the running term; the newest start not in the future wins."""
    started = []
    for value in term_starts:
        try:
            start = date.fromisoformat(value)
        except ValueError:
            continue
        if start <= today:
            started.append(start)
    if not started:
        return None
    start = max(started)
    week = (today - (start - timedelta(days=start.weekday()))).days // 7 + 1
    return week if week <= 20 else None
