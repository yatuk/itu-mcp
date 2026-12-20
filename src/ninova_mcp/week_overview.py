"""One dated list of what is coming, from every system that knows about it.

``build_week`` asks each source separately. A source that fails is named in
``sources`` with its error and the others are still returned, so a missing
deadline is never mistaken for "nothing is due".
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection
from datetime import UTC, date, datetime, time, timedelta
from email.utils import parseaddr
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
_COURSE_CODE_RE = re.compile(r"\b([A-ZÇĞİÖŞÜ]{2,4})\s?(\d{3}[A-Z]{0,2})\b")
# Place texts that mean "not decided yet", folded.
_UNDECIDED_PLACE = ("aciklanacak", "to be announced", "belirlenecek")
_ONLINE_PLACE = ("online", "cevrimici", "uzaktan", "zoom", "teams")
_MONTHS = {
    "ocak": 1, "subat": 2, "mart": 3, "nisan": 4, "mayis": 5, "haziran": 6, "temmuz": 7, "agustos": 8,
    "eylul": 9, "ekim": 10, "kasim": 11, "aralik": 12, "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}
_NUMERIC_DATE_RE = re.compile(r"\b(\d{1,2})[./](\d{1,2})[./](\d{4})\b")
_NAMED_DATE_RE = re.compile(rf"\b(\d{{1,2}})\s+({'|'.join(_MONTHS)})\b(?:\s+(\d{{4}}))?")
# "November 26, 2026": month first, as English announcements write it.
_MONTH_FIRST_DATE_RE = re.compile(rf"\b({'|'.join(_MONTHS)})\s+(\d{{1,2}})\b(?:,?\s+(\d{{4}}))?")
# "09:00-10:30", "09:00 – 10:30", "from 09:00 to 10:30", "09.00 ile 10.30 arası".
_TIME_RANGE_RE = re.compile(
    r"(?<![\d.:])([01]?\d|2[0-3])[:.]([0-5]\d)\s*(?:[-–—]|(?i:to|until|ile))\s*"
    r"([01]?\d|2[0-3])[:.]([0-5]\d)(?![\d.:])"
)
# "the İnşaat (INB) Building", "EEB binası": the building a bare room number belongs to.
_BUILDING_RE = re.compile(r"\(([A-ZÇĞİÖŞÜ]{2,5})\)\s*(?i:building|bina)|\b([A-ZÇĞİÖŞÜ]{2,5})\s+(?i:building|binas)")
# "INB B102", "EEB D-101": a building code and a room that starts with a letter.
_ROOM_RE = re.compile(r"\b([A-ZÇĞİÖŞÜ]{2,5})[ -]?([A-Z]{1,2}-?\d{1,4}[A-Z]?)\b")
# "Sınav yeri: EEB 5202": any room right after a word that names a place.
_NAMED_ROOM_RE = re.compile(
    r"\b(?i:salon|derslik|s[ıi]n[ıi]f|yeri?|room|classroom|hall|place|location)\w*\s*(?:[:\-]|(?i:is|will be))?\s*"
    r"([A-ZÇĞİÖŞÜ]{1,5}[ -]?[A-Z]{0,2}-?\d{2,4}[A-Z]?)\b"
)
# source name -> what is missing when it could not be read, in the student's words.
_SOURCE_LOSS = {
    "obs_registration": "OBS kayıtlı dersler okunamadı: ders adları ve yoklama riskleri eksik olabilir.",
    "ninova": "Ninova okunamadı: ödev teslim tarihleri eksik olabilir.",
    "moodle": "Moodle okunamadı: Moodle etkinlikleri ve quizleri eksik olabilir.",
    "obs_exams": "OBS sınav takvimi okunamadı: final sınavları eksik olabilir.",
    "physics_pool_exams": "Fizik havuzu sınav sayfası okunamadı: fizik sınavları eksik olabilir.",
    "physics_pool_quizzes": "Fizik havuzu yoklama sayfası okunamadı: fizik quizleri eksik olabilir.",
    "attendance": "Yoklama bilgisi okunamadı: devamsızlık riskleri eksik olabilir.",
    "mail": "İTÜ maili okunamadı: önemli mailler eksik olabilir.",
    "ninova_announcements": "Ninova duyuruları okunamadı: sınav yeri ve saati yalnız OBS'ye göre verildi.",
}
_PHYSICS_BOTH = "Fizik havuzu okunamadı: quiz ve sınavlar eksik olabilir."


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


def _place_mode(place: str | None) -> dict[str, bool | None]:
    """``online`` and ``attendance_required`` of an exam, read from its place; ``None`` when not known."""
    folded = normalize_lookup_text(place)
    if not folded or any(word in folded for word in _UNDECIDED_PLACE):
        return {"online": None, "attendance_required": None}
    if any(re.search(rf"\b{word}\b", folded) for word in _ONLINE_PLACE):
        return {"online": True, "attendance_required": None}
    # A named room means sitting the exam there.
    return {"online": False, "attendance_required": True}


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
        place = ", ".join(dict.fromkeys(_text(room) for room in rooms if room.strip())) or None
        items.append(_item(
            "final_exam", "obs", row.get("dersAdiTR") or row.get("dersAdiEN"), "Final",
            local_time(row.get("baslangicTarihi")),
            ends_at=end.isoformat() if end else None, code=row.get("dersKodu"), place=place, **_place_mode(place),
        ))
    return items


def physics_exam_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    items = []
    for row in payload.get("exams") or []:
        place = _text(" ".join(str(row.get(key) or "") for key in ("campus", "building", "hall"))) or None
        mode = _place_mode(place) if row.get("hall") else {"online": None, "attendance_required": None}
        items.append(_item(
            "exam", "physics_pool", row.get("course"), row.get("exam"),
            local_time(f"{row['date']}T{row.get('start') or '00:00'}") if row.get("date") else None,
            place=place, **mode,
        ))
    return items


def physics_quiz_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    items = []
    for course in payload.get("courses") or []:
        for lecture in course.get("lectures") or []:
            quiz = lecture.get("quiz") or {}
            if quiz.get("number") is None or quiz.get("status") != "no_data_yet" or not lecture.get("date"):
                continue
            start = str(lecture.get("time") or "00:00").split("-")[0]
            # The pool marks a quiz that needs no attendance with "*"; those are
            # the online quizzes, the others are written in the lecture.
            required = quiz.get("attendance_required")
            items.append(_item(
                "quiz", "physics_pool", course.get("course"), f"Kısa sınav {quiz['number']}",
                local_time(f"{lecture['date']}T{start}"),
                online=(not required) if isinstance(required, bool) else None,
                attendance_required=required if isinstance(required, bool) else None,
            ))
    return items


def important_mail(
    messages: list[dict[str, Any]], course_names: list[str], own_addresses: Collection[str] = (),
) -> list[dict[str, Any]]:
    """Mail that looks personal or course related, with the reason it was picked.

    Announcement lists and automatic senders are left out unless the subject
    names one of the student's own courses. Mail the student sent from one of
    ``own_addresses`` (tests, notes to self) is never picked.
    """
    names = [(name, folded) for name in course_names if len(folded := normalize_lookup_text(name)) >= 5]
    own = {address.strip().casefold() for address in own_addresses if "@" in address}
    picked = []
    for message in messages:
        subject, sender = str(message.get("subject") or ""), str(message.get("from") or "")
        if parseaddr(sender)[1].strip().casefold() in own:
            continue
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


def source_warnings(sources: dict[str, dict[str, Any]]) -> list[str]:
    """One plain sentence per source that failed, saying which items may be missing."""
    failed = [name for name, source in sources.items() if source.get("status") in {"error", "partial"}]
    warnings = []
    physics = {"physics_pool_exams", "physics_pool_quizzes"}
    if physics <= set(failed):
        warnings.append(_PHYSICS_BOTH)
        failed = [name for name in failed if name not in physics]
    for name in failed:
        if name == "attendance" and sources[name]["status"] == "partial":
            warnings.append("Yoklama bilgisinin bir kısmı okunamadı: bazı derslerin devamsızlık riski eksik olabilir.")
        else:
            warnings.append(_SOURCE_LOSS.get(name, f"{name} okunamadı: bu kaynaktaki tarihler eksik olabilir."))
    return warnings


def _course_code(brans: Any, number: Any) -> str | None:
    brans, number = _text(brans), _text(number)
    if brans and number.upper().startswith(brans.upper()):
        return number
    return f"{brans} {number}".strip() or None


def code_key(code: Any) -> str:
    return normalize_lookup_text(str(code or "")).replace(" ", "")


def course_code_in(text: Any) -> str | None:
    """The first course code such as "FIZ 102E" in a text."""
    match = _COURSE_CODE_RE.search(str(text or ""))
    return f"{match.group(1)} {match.group(2)}" if match else None


def name_courses(items: list[dict[str, Any]], registered: list[dict[str, Any]]) -> None:
    """Put the course name in ``course``, Turkish when known, and its code in ``course_code``.

    The sources name a course by code, by its English name or by its Turkish
    name; the registered courses join them. A course not found there keeps
    the name its source gave.
    """
    by_code: dict[str, tuple[str | None, str | None]] = {}
    by_name: dict[str, tuple[str | None, str | None]] = {}
    for course in registered:
        code = _course_code(course.get("bransKodu"), course.get("dersKodu"))
        entry = (_text(course.get("dersAdiTR")) or _text(course.get("dersAdiEN")) or None, code)
        if code:
            by_code[code_key(code)] = entry
        for key in ("dersAdiTR", "dersAdiEN"):
            if _text(course.get(key)):
                by_name[normalize_lookup_text(_text(course.get(key)))] = entry
    for item in items:
        code = _text(item.get("code")) or course_code_in(item.get("course"))
        entry = by_code.get(code_key(code)) if code else None
        if entry is None and item.get("course"):
            entry = by_name.get(normalize_lookup_text(item["course"]))
        name, known_code = entry or (None, None)
        if name:
            item["course"] = name
        item["course_code"] = known_code or code or None


def course_labels(registered: list[dict[str, Any]]) -> dict[str, set[str]]:
    """Folded names and codes of each registered course, keyed by its folded code."""
    labels: dict[str, set[str]] = {}
    for course in registered:
        code = _course_code(course.get("bransKodu"), course.get("dersKodu"))
        if not code:
            continue
        names = {normalize_lookup_text(_text(course.get(key))) for key in ("dersAdiTR", "dersAdiEN")}
        labels[code_key(code)] = {name for name in names | {normalize_lookup_text(code)} if len(name) >= 5}
    return labels


def _dates_in(text: str, year: int) -> set[date]:
    found: set[date] = set()
    for day, month, full_year in _NUMERIC_DATE_RE.findall(text):
        try:
            found.add(date(int(full_year), int(month), int(day)))
        except ValueError:
            continue
    folded = normalize_lookup_text(text)
    for day, month, full_year in _NAMED_DATE_RE.findall(folded):
        try:
            found.add(date(int(full_year) if full_year else year, _MONTHS[month], int(day)))
        except ValueError:
            continue
    for month, day, full_year in _MONTH_FIRST_DATE_RE.findall(folded):
        try:
            found.add(date(int(full_year) if full_year else year, _MONTHS[month], int(day)))
        except ValueError:
            continue
    return found


def announced_exam_info(text: str, exam_day: date, course_code: str | None) -> dict[str, str]:
    """Room and time an announcement gives for an exam on ``exam_day``.

    Conservative: the text must name that day and no other, and a time is
    taken only when it is the one explicit range such as "09:00-10:30".
    """
    if _dates_in(text, exam_day.year) != {exam_day}:
        return {}
    info: dict[str, str] = {}
    times = {
        f"{int(a):02d}:{b}-{int(c):02d}:{d}" for a, b, c, d in _TIME_RANGE_RE.findall(text)
        if (int(a), int(b)) < (int(c), int(d))
    }
    if len(times) == 1:
        info["announced_time"] = times.pop()
    own_code = code_key(course_code)
    rooms = [f"{building} {room}" for building, room in _ROOM_RE.findall(text)]
    rooms += [_text(room) for room in _NAMED_ROOM_RE.findall(text)]
    building = next((a or b for a, b in _BUILDING_RE.findall(text)), None)
    if building:
        # A bare "B102" next to "(INB) Building" is the room INB B102.
        rooms = [f"{building} {room}" if re.fullmatch(r"[A-Z]{1,2}-?\d{1,4}[A-Z]?", room) else room for room in rooms]
    rooms = [room for room in dict.fromkeys(rooms) if code_key(room) != own_code and not _COURSE_CODE_RE.fullmatch(room)]
    if rooms:
        info["announced_place"] = ", ".join(rooms[:3])
    return info


def announcement_matches_course(announcement: dict[str, Any], labels: set[str]) -> bool:
    folded = normalize_lookup_text(f"{announcement.get('course_title') or ''} {announcement.get('class_name') or ''}")
    compact = folded.replace(" ", "")
    return any(label in folded or label.replace(" ", "") in compact for label in labels)


def merge_announced_exams(
    items: list[dict[str, Any]], announcements: list[dict[str, Any]], labels: dict[str, set[str]],
) -> int:
    """Add the room and time a course announcement gives to its exam items; returns how many changed.

    The announcement must belong to the same course and name the exam's day.
    Its room and time are kept as ``announced_place`` and ``announced_time``
    and are preferred in ``place``, ``starts_at`` and ``ends_at``; what the
    official source said stays in ``official_place`` and ``official_starts_at``.
    The newest matching announcement wins (Ninova lists the newest first).
    """
    changed = 0
    for item in items:
        if item["type"] not in {"exam", "final_exam"} or not item.get("starts_at"):
            continue
        course_set = labels.get(code_key(item.get("course_code")))
        if not course_set:
            continue
        start = datetime.fromisoformat(item["starts_at"])
        for announcement in announcements:
            if not announcement_matches_course(announcement, course_set):
                continue
            text = " ".join(
                _text(announcement.get(key)) for key in ("title", "summary", "body_text") if announcement.get(key)
            )
            info = announced_exam_info(text, start.date(), item.get("course_code"))
            if not info:
                continue
            item.update(info, announced_source=_text(announcement.get("title")) or None)
            if "announced_place" in info:
                item["official_place"] = item.get("place")
                item["place"] = info["announced_place"]
                item.update(online=False, attendance_required=True)
            if "announced_time" in info:
                begin, end = (time.fromisoformat(part) for part in info["announced_time"].split("-"))
                item["official_starts_at"], item["official_ends_at"] = item["starts_at"], item.get("ends_at")
                item["starts_at"] = datetime.combine(start.date(), begin, tzinfo=TURKIYE).isoformat()
                item["ends_at"] = datetime.combine(start.date(), end, tzinfo=TURKIYE).isoformat()
            changed += 1
            break
    return changed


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
