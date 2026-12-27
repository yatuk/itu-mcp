"""One-call digest of the student's İTÜ sources, led by what changed since the last digest.

``build_digest`` reads every source through the app's existing tool methods
(mail headers, Ninova tracking state, Moodle, OBS grades, attendance and the
physics pool record). Each source is wrapped on its own, so a failing source
becomes a warning and the rest of the digest is still returned.

A compact snapshot of what was read is stored in the state directory
(``digest-state.json``, owner-only through ``private_io``). The next digest
compares against it: new grades, new and edited announcements, moved
deadlines, newly entered attendance, new and edited assignments, new class
files and new Turnitin receipts. Ninova's list page shows only the start of an announcement, so an
edit further down is found through the notification mail Ninova sends
("... başlıklı duyuruyu düzenledi"): the announcement is then read in full and
compared with the full text stored last time. An edited assignment is found
the same way. A source that fails keeps its previous snapshot entries, so a
failure is never reported as everything disappearing, and a source read for
the first time only sets its baseline. The time a source was last read in full
is stored per source, so what arrived while it was failing still shows up in
the next digest that can read it.

Independent sources are read in parallel threads under one time limit, because
clients give up on a call after about a minute. A source that is not finished
by then counts as failed ("timeout"); only the calling thread builds the
answer and writes the state file.
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import time_budget
from .change_summary import parse_since
from .interaction import bind
from .parsing import ninova_datetime_iso
from .private_io import write_private_text
from .tracking import (
    FILE_SCOPES,
    QUICK_SYNC_SCOPES,
    accepted_extensions,
    past_term_courses,
    scope_observation,
    utc_now_iso,
)

DIGEST_STATE_FILENAME = "digest-state.json"
DIGEST_STATE_VERSION = 1
DEFAULT_LOOKBACK_DAYS = 7
MAIL_LIMIT = 15
TURNITIN_LIMIT = 20
MOODLE_COURSE_LIMIT = 10
MOODLE_POSTS_PER_COURSE = 3
MAX_LIST = 30
MAX_DIFF_LINES = 10
MAX_DIFF_LINE_CHARS = 240
MAX_STORED_TEXT = 4000
MAX_NEW_FILES = 20
# What a digest reported is repeated this long as earlier_changes: a client can
# time out before the answer arrives, or another client can ask a little later.
EARLIER_CHANGES_MINUTES = 60
MAX_EARLIER = 5
# The answer is built after TOTAL_SECONDS at the latest. Requests stop a little
# earlier, so a source that was read in part can still hand over what it has.
TOTAL_SECONDS = 40.0
SOURCE_SECONDS = 35.0
# How long Ninova waits for the notification mails before it goes on without them.
NOTICE_WAIT_SECONDS = 10.0
# The order sources are listed in.
SOURCE_NAMES = (
    "ninova", "moodle_events", "moodle_announcements", "obs_announcements", "obs_grades", "attendance",
    "physics_pool", "mail", "turnitin", "ninova_mail",
)
CATEGORIES = ("announcements", "assignments", "grades", "attendance", "turnitin", "ninova_mail")
NINOVA_MAIL_LIMIT = 40
NINOVA_SENDER = "noreply@itu.edu.tr"
TURKIYE = timezone(timedelta(hours=3))

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_TURNITIN_RE = re.compile(r"turnitin", re.IGNORECASE)
# "Çağla Tokyay, ING 201 dersindeki 'REMINDER-...' başlıklı duyuruyu düzenledi."
_NINOVA_EDIT = r"^\s*(?P<who>[^,]+), (?P<code>.+?) dersindeki ['‘’\"](?P<title>.+)['‘’\"] başlıklı {} düzenledi\.?\s*$"
_NINOVA_EDIT_RE = re.compile(_NINOVA_EDIT.format("duyuruyu"))
_NINOVA_ASSIGNMENT_EDIT_RE = re.compile(_NINOVA_EDIT.format("ödevi"))
# A Ninova mail about a course names its code or says "dersi", "dersinde", "dersindeki", "dersine".
_COURSE_NOTICE_RE = re.compile(r"\b[A-ZÇĞİÖŞÜ]{2,4} ?\d{3}[A-Z]{0,2}\b|\bdersi(?:n(?:e|de|deki|in))?\b")
_RECEIPT_RE = re.compile(
    r"digital\s+receipt|dijital\s+makbuz|submission\s+(?:receipt|confirmation)|"
    r"g[öo]nderi(?:m)?\s+(?:onay|makbuz)\w*|teslim\s+(?:onay|makbuz)\w*",
    re.IGNORECASE,
)


# -- pure helpers -------------------------------------------------------------


def text_hash(text: str | None) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


def _segments(text: str | None) -> list[str]:
    """Lines of a text; a one-line text (Ninova collapses whitespace) is split into sentences."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if len(lines) <= 1:
        lines = [part.strip() for part in _SENTENCE_SPLIT_RE.split(lines[0] if lines else "") if part.strip()]
    return lines


def line_diff(old: str | None, new: str | None, *, cap: int = MAX_DIFF_LINES) -> dict[str, Any]:
    """Added and removed lines between two texts, each list capped at ``cap`` lines."""
    old_lines, new_lines = _segments(old), _segments(new)
    old_set, new_set = set(old_lines), set(new_lines)
    removed = [line for line in old_lines if line not in new_set]
    added = [line for line in new_lines if line not in old_set]
    return {
        "added": [line[:MAX_DIFF_LINE_CHARS] for line in added[:cap]],
        "removed": [line[:MAX_DIFF_LINE_CHARS] for line in removed[:cap]],
        "truncated": len(added) > cap or len(removed) > cap,
    }


def turnitin_receipt(message: dict[str, Any]) -> dict[str, Any] | None:
    """A Turnitin digital receipt read from mail headers only, or ``None``.

    The sender or subject must name Turnitin and the subject must call the
    mail a receipt. The submission title is taken from the subject when it
    follows a colon or a dash; otherwise it is only in the body.
    """
    sender = str(message.get("from") or "")
    subject = str(message.get("subject") or "")
    if not (_TURNITIN_RE.search(sender) or _TURNITIN_RE.search(subject)) or not _RECEIPT_RE.search(subject):
        return None
    title = None
    for separator in (":", " - ", " – "):
        if separator in subject:
            candidate = subject.rsplit(separator, 1)[1].strip()
            if candidate and not _RECEIPT_RE.search(candidate) and not _TURNITIN_RE.fullmatch(candidate):
                title = candidate
                break
    return {
        "source": "turnitin",
        "status": "confirmed",
        "title": title,
        "subject": subject,
        "date": message.get("date_iso") or message.get("date"),
        "uid": message.get("uid"),
        "mailbox": message.get("mailbox"),
    }


def ninova_edit_notice(
    message: dict[str, Any], pattern: re.Pattern[str] = _NINOVA_EDIT_RE,
) -> dict[str, Any] | None:
    """An announcement edit read from a Ninova notification mail's subject, or ``None``."""
    if NINOVA_SENDER not in str(message.get("from") or "").lower():
        return None
    match = pattern.match(str(message.get("subject") or ""))
    if match is None:
        return None
    return {
        "course_code": match["code"].strip(), "title": match["title"].strip(), "edited_by": match["who"].strip(),
        "edited_at": message.get("date_iso") or message.get("date"),
    }


def ninova_assignment_edit_notice(message: dict[str, Any]) -> dict[str, Any] | None:
    """The same for an edited assignment."""
    return ninova_edit_notice(message, _NINOVA_ASSIGNMENT_EDIT_RE)


def _moment(value: Any) -> datetime | None:
    try:
        return parse_since(value)
    except ValueError:
        return None


def _mailed_after_sync(messages: list[dict[str, Any]], state: dict[str, Any]) -> bool:
    """Whether Ninova mailed about a course after some tracked course was last read."""
    synced = [_moment(state.get("last_sync_at"))] + [
        _moment(entry.get("synced_at")) for entry in (state.get("courses") or {}).values()
        if not entry.get("past_term_skipped")
    ]
    if synced[0] is None:
        return False  # never synced: Ninova is read anyway
    oldest = min(moment for moment in synced if moment is not None)
    return any(
        NINOVA_SENDER in str(message.get("from") or "").lower()
        and _COURSE_NOTICE_RE.search(str(message.get("subject") or ""))
        and (sent := _moment(message.get("date_iso"))) is not None and sent > oldest
        for message in messages
    )


def _plain(value: Any) -> str:
    return " ".join(str(value or "").split()).casefold()


def _local(value: str | None) -> str | None:
    """``17.12.2026 23:59`` in Türkiye time, for the readable lines."""
    try:
        parsed = parse_since(value)
    except ValueError:
        return value
    return parsed.astimezone(TURKIYE).strftime("%d.%m.%Y %H:%M") if parsed else None


def _empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def compute_changes(
    previous: dict[str, Any] | None,
    current: dict[str, dict[str, dict[str, Any]]],
    *,
    comparable_sources: set[str],
) -> dict[str, Any]:
    """Changes between two snapshots, limited to sources that have a baseline and were read now."""
    before = (previous or {}).get("entries") or {}
    changes: dict[str, Any] = {
        "new_grades": [], "new_announcements": [], "edited_announcements": [],
        "changed_deadlines": [], "new_attendance": [], "new_assignments": [], "edited_assignments": [],
        "new_files": [], "turnitin_receipts": [],
    }
    if previous is None:
        return changes

    def pairs(category: str):
        old_items = before.get(category) or {}
        for key, record in (current.get(category) or {}).items():
            if record.get("source") in comparable_sources:
                yield key, record, old_items.get(key)

    for _key, record, old in pairs("grades"):
        if _empty(record.get("value")):
            continue
        if old is None or _empty(old.get("value")):
            changes["new_grades"].append(_public(record))
        elif str(old.get("value")) != str(record.get("value")):
            changes["new_grades"].append({**_public(record), "previous_value": old.get("value")})

    for _key, record, old in pairs("announcements"):
        if old is None:
            changes["new_announcements"].append(_public(record))
        elif old.get("hash") != record.get("hash"):
            changes["edited_announcements"].append({
                **_public(record), "diff": line_diff(old.get("text"), record.get("text")),
            })

    for _key, record, old in pairs("assignments"):
        if old is None:
            changes["new_assignments"].append(_public(record))
        elif (old.get("due") or None) != (record.get("due") or None):
            changes["changed_deadlines"].append({
                **_public(record), "previous_due": old.get("due"),
                "line": (
                    f"{record.get('course') or ''} – {record.get('title') or ''}: teslim "
                    f"{_local(old.get('due')) or 'yok'} → {_local(record.get('due')) or 'yok'}"
                ).strip(" –"),
            })

    for _key, record, old in pairs("attendance"):
        recorded = record.get("recorded")
        if not isinstance(recorded, (int, float)):
            continue
        earlier = old.get("recorded") if old else 0
        earlier = earlier if isinstance(earlier, (int, float)) else 0
        if recorded > earlier:
            changes["new_attendance"].append({
                **_public(record), "newly_recorded": recorded - earlier,
                "previous_missed": old.get("missed") if old else None,
            })

    for _key, record, old in pairs("turnitin"):
        if old is None:
            changes["turnitin_receipts"].append(_public(record))

    # An edit Ninova mailed about, unless the list page already showed it.
    listed = {
        item.get("url") for key in ("edited_announcements", "new_assignments", "changed_deadlines")
        for item in changes[key] if item.get("url")
    }
    for _key, record, old in pairs("ninova_mail"):
        if old is None and not (record.get("url") and record["url"] in listed):
            edited = "edited_assignments" if record.get("kind") == "assignment" else "edited_announcements"
            changes[edited].append(_public(record))
            if record.get("url"):
                listed.add(record["url"])
    return changes


def new_files(
    before: dict[str, list[str]], current: dict[str, dict[str, dict[str, Any]] | None],
) -> tuple[list[dict[str, Any]], int]:
    """Files that were not in the last complete read of their scope, and how many were left out.

    ``before`` holds only scopes that were read completely once, so the first
    read of a scope reports nothing. ``None`` in ``current`` is a scope that
    was not read completely now.
    """
    found = []
    for scope, records in current.items():
        if records is not None and scope in before:
            known = set(before[scope])
            found += [record for key, record in records.items() if key not in known]
    return found[:MAX_NEW_FILES], max(0, len(found) - MAX_NEW_FILES)


def _public(record: dict[str, Any]) -> dict[str, Any]:
    """A snapshot record without its stored text and hash."""
    return {key: value for key, value in record.items() if key not in {"text", "hash", "full_text", "full_hash"}}


_HEADLINE_LABELS = (
    ("new_grades", "yeni not"),
    ("new_announcements", "yeni duyuru"),
    ("edited_announcements", "düzenlenen duyuru"),
    ("changed_deadlines", "değişen teslim tarihi"),
    ("new_assignments", "yeni ödev"),
    ("edited_assignments", "düzenlenen ödev"),
    ("new_files", "yeni dosya"),
    ("new_attendance", "yeni yoklama girişi"),
    ("turnitin_receipts", "Turnitin teslim makbuzu"),
)


_SOURCE_LABELS = {
    "ninova": "Ninova",
    "moodle_events": "Moodle takvimi",
    "moodle_announcements": "Moodle duyuruları",
    "obs_announcements": "OBS duyuruları",
    "obs_grades": "OBS notları",
    "attendance": "yoklama",
    "physics_pool": "Fizik havuzu",
    "mail": "mail",
    "turnitin": "Turnitin makbuzları",
    "ninova_mail": "Ninova bildirim mailleri",
}


def _change_parts(changes: dict[str, Any]) -> list[str]:
    return [
        f"{len(changes[key]) + int(changes.get(key + '_omitted') or 0)} {label}"
        for key, label in _HEADLINE_LABELS if changes.get(key)
    ]


def earlier_changes(previous: dict[str, Any] | None, now: str) -> list[dict[str, Any]]:
    """What the digests of the last hour reported, newest first."""
    moment = _moment(now)
    kept = []
    for item in (previous or {}).get("reported") or []:
        at = _moment(item.get("digest_at"))
        if moment is not None and at is not None and moment - at <= timedelta(minutes=EARLIER_CHANGES_MINUTES):
            kept.append(item)
    return kept[:MAX_EARLIER]


def _age_text(minutes: int) -> str:
    if minutes < 120:
        return f"{minutes} dakikalık"
    return f"{round(minutes / 60)} saatlik" if minutes < 48 * 60 else f"{round(minutes / 1440)} günlük"


def headline(
    changes: dict[str, Any], *, baseline: bool, sources: dict[str, dict[str, Any]] | None = None,
) -> str:
    """One line on what changed, led by the sources that could not be read."""
    def named(status: str) -> list[str]:
        return [
            _SOURCE_LABELS.get(name, name) + (
                f", eldeki veri {_age_text(item['data_age_minutes'])}" if item.get("data_age_minutes") is not None else ""
            )
            for name, item in (sources or {}).items() if item["status"] == status
        ]

    failed, partial = named("error"), named("partial")
    missing = []
    if failed:
        missing.append(f"{len(failed)} kaynak okunamadı ({', '.join(failed)})")
    if partial:
        missing.append(f"{len(partial)} kaynak eksik okundu ({', '.join(partial)})")
    lead = f"{', '.join(missing)}; değişiklikler eksik olabilir. " if missing else ""
    if baseline:
        return lead + "İlk özet: karşılaştırma için kayıt alındı, değişiklikler bir sonraki çağrıdan itibaren görünür."
    parts = _change_parts(changes)
    if parts:
        return lead + ", ".join(parts)
    if sources and not any(item["status"] in {"ok", "partial"} for item in sources.values()):
        return lead + "Hiçbir kaynak okunamadı."
    if (sources or {}).get("ninova", {}).get("status") == "error":
        return lead + "Ninova'da ne değiştiği bilinmiyor; okunan diğer kaynaklarda yeni bir şey yok."
    return lead + ("Okunan kaynaklarda değişiklik yok." if missing else "Son özetten bu yana değişiklik yok.")


# -- state --------------------------------------------------------------------


def digest_state_path(state_dir: Path) -> Path:
    return Path(state_dir) / DIGEST_STATE_FILENAME


def load_digest_state(path: Path) -> dict[str, Any] | None:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(document, dict) or not isinstance(document.get("entries"), dict):
        return None
    return document


def save_digest_state(path: Path, state: dict[str, Any]) -> None:
    # Grades, announcement texts and mail subjects: owner-only, like tracking state.
    write_private_text(path, json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True))


# -- sources ------------------------------------------------------------------


def _course_label(course: dict[str, Any]) -> str:
    code, title = course.get("code"), course.get("title")
    return " ".join(str(part) for part in (code, title) if part) or str(course.get("url") or "")


def _iso_from_timestamp(value: Any) -> str | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, tz=UTC).isoformat()
    return None


def _data_age_minutes(last_sync_at: str | None) -> int | None:
    moment = _moment(last_sync_at)
    return None if moment is None else max(0, int((datetime.now(tz=UTC) - moment).total_seconds() // 60))


def _deadline_section(deadlines: dict[str, Any], extensions: dict[str, list[str]] | None = None) -> dict[str, Any]:
    section = {
        "status": deadlines.get("status"),
        "stale": deadlines.get("stale"),
        "last_sync_at": deadlines.get("last_sync_at"),
        "count": deadlines.get("count"),
        "deadlines": [],
    }
    for item in (deadlines.get("deadlines") or [])[:MAX_LIST]:
        row = {
            "course": _course_label(item.get("course") or {}), "title": item.get("title"),
            "due": item.get("submission_end_iso"), "is_fully_uploaded": item.get("is_fully_uploaded"),
        }
        accepted = item.get("accepted_extensions") or (extensions or {}).get(str(item.get("url")))
        if accepted:
            row["accepted_extensions"] = accepted
        section["deadlines"].append(row)
    for key in ("message", "excluded_past_term_courses"):
        if deadlines.get(key):
            section[key] = deadlines[key]
    if deadlines.get("refresh"):
        section["refresh"] = {key: deadlines["refresh"].get(key) for key in ("reason", "ok")}
    return section


def _assignments_without_details(state: dict[str, Any], past: dict[str, str]) -> list[str]:
    """Open assignments of the tracked courses whose own page was never read."""
    now = datetime.now(tz=UTC)
    urls = []
    for url, entry in (state.get("courses") or {}).items():
        if url in past or entry.get("past_term_skipped"):
            continue
        for item in ((entry.get("snapshot") or {}).get("overview") or {}).get("assignments") or []:
            due = _moment(item.get("submission_end_iso") or ninova_datetime_iso(item.get("submission_end")))
            if item.get("url") and item.get("required_files") is None and (due is None or due > now):
                urls.append(item["url"])
    return urls


def _ninova_problem(deadlines: dict[str, Any]) -> str | None:
    """Why the stored Ninova data is no answer for now, or ``None``."""
    if deadlines.get("status") == "no_snapshot":
        return (deadlines.get("refresh") or {}).get("error") or "Ninova was never read."
    refresh = deadlines.get("refresh") or {}
    if refresh.get("attempted") and not refresh.get("ok"):
        return refresh.get("error") or "The refresh failed."
    age, limit = deadlines.get("snapshot_age_hours"), deadlines.get("refresh_after_hours")
    if age is not None and limit is not None and age > limit:
        return refresh.get("error") or "The stored data is too old and was not refreshed."
    return None


def _ninova_gaps(deadlines: dict[str, Any], state: dict[str, Any], past: dict[str, str]) -> list[dict[str, Any]]:
    """Courses and scopes that the last sync could not read."""
    gaps = [
        {"course": _course_label(course), "scope": "course", "last_read_at": course.get("synced_at")}
        for course in deadlines.get("stale_courses") or []
    ]
    for url, entry in (state.get("courses") or {}).items():
        if url in past or entry.get("past_term_skipped"):
            continue
        observations = (entry.get("snapshot") or {}).get("coverage") or {}
        gaps += [
            {
                "course": _course_label(entry.get("course") or {"url": url}), "scope": scope,
                "error": observations[scope].get("reason") or observations[scope].get("status"),
                "last_read_at": observations[scope].get("last_complete_at"),
            }
            for scope in QUICK_SYNC_SCOPES
            if scope in observations and observations[scope].get("status") != "complete"
        ]
    if not gaps and deadlines.get("status") not in {None, "ok"}:
        gaps.append({"scope": "courses", "error": deadlines.get("message") or deadlines["status"]})
    return gaps


def _ninova(
    app: Any, *, days: int, refresh: bool, include_past_terms: bool, messages: list[dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    mailed = _mailed_after_sync(messages, app._load_tracking_state_document())
    cooling = getattr(app, "_auto_refresh_is_cooling", None)
    # A failed refresh is not repeated at once, not even for a mail.
    waiting = mailed and not refresh and cooling is not None and cooling()
    deadlines = app.get_upcoming_deadlines(
        days=days, refresh=refresh or (mailed and not waiting), include_past_terms=include_past_terms,
    )
    problem = _ninova_problem(deadlines)
    if problem is None and waiting:
        problem = "Ninova mailed about a change after the last sync; the refresh is paused after a failed one."
    if problem is not None:
        raise _Failed(problem, {**_deadline_section(deadlines), "stale": True}, deadlines.get("last_sync_at"))

    state = app._load_tracking_state_document()
    past = {} if include_past_terms else past_term_courses(state)
    reader = getattr(app, "_read_assignment_details", None)
    without_details = _assignments_without_details(state, past)
    if reader is not None and without_details:
        # Best effort: an assignment whose page fails has no accepted_extensions yet.
        with contextlib.suppress(Exception):
            reader(without_details)
            state = app._load_tracking_state_document()
    entries: dict[str, dict[str, Any]] = {"announcements": {}, "assignments": {}, "grades": {}, "files": {}}
    extensions: dict[str, list[str]] = {}
    for url, entry in (state.get("courses") or {}).items():
        if url in past:
            continue
        label = _course_label(entry.get("course") or {"url": url})
        overview = (entry.get("snapshot") or {}).get("overview") or {}
        for item in overview.get("announcements") or []:
            text = str(item.get("summary") or "")
            entries["announcements"]["ninova:" + (item.get("url") or f"{url}#{item.get('title')}")] = {
                "source": "ninova", "course": label, "title": item.get("title"), "url": item.get("url"),
                "published_at": item.get("published_at_iso") or ninova_datetime_iso(item.get("published_at")),
                "updated_at": item.get("updated_at_iso") or ninova_datetime_iso(item.get("updated_at")),
                "hash": text_hash(text), "text": text[:MAX_STORED_TEXT],
            }
        for item in overview.get("assignments") or []:
            record = {
                "source": "ninova", "course": label, "title": item.get("title"), "url": item.get("url"),
                "due": item.get("submission_end_iso") or ninova_datetime_iso(item.get("submission_end")),
            }
            if accepted_extensions(item):
                record["accepted_extensions"] = extensions[str(item.get("url"))] = accepted_extensions(item)
            if item.get("description") is not None:
                record["full_text"] = item["description"][:MAX_STORED_TEXT]
                record["full_hash"] = text_hash(item["description"])
            entries["assignments"]["ninova:" + (item.get("url") or f"{url}#{item.get('title')}")] = record
        for scope in FILE_SCOPES:
            complete = scope_observation(entry.get("snapshot") or {}, scope).get("status") == "complete"
            entries["files"][f"{url}#{scope}"] = {
                str(item.get("url") or item.get("path")): {
                    "course": label, "folder": item.get("parent_path"), "name": item.get("name"),
                    "date": item.get("date"), "url": item.get("url"), "scope": scope,
                }
                for item in overview.get(scope) or [] if item.get("entry_type") != "folder"
            } if complete else None
        for item in (overview.get("grades") or {}).get("grades") or []:
            if not item.get("title"):
                continue
            entries["grades"][f"ninova:{url}#{item['title']}"] = {
                "source": "ninova", "course": label, "title": item.get("title"), "value": item.get("score"),
            }
    section = _deadline_section(deadlines, extensions)
    gaps = _ninova_gaps(deadlines, state, past)
    if gaps:
        raise _Partial({**section, "errors": gaps[:MAX_LIST]}, entries)
    return section, entries


def _moodle_events(app: Any, *, days: int) -> tuple[dict[str, Any], dict[str, Any]]:
    found = app.moodle_get_upcoming_events(days=days, limit=50)
    events = found.get("events") or []
    assignments = {}
    for event in events:
        key = "moodle:" + str(event.get("url") or f"{event.get('course')}#{event.get('name')}")
        assignments[key] = {
            "source": "moodle_events", "course": event.get("course"), "title": event.get("name"),
            "url": event.get("url"), "due": _iso_from_timestamp(event.get("due_timestamp")),
        }
    section = {
        "count": len(events),
        "events": [_public(record) for record in assignments.values()][:MAX_LIST],
    }
    return section, {"assignments": assignments}


def _moodle_announcements(app: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    courses = (app.moodle_list_courses("inprogress").get("courses") or [])[:MOODLE_COURSE_LIMIT]
    announcements: dict[str, dict[str, Any]] = {}
    errors = []
    for course in courses:
        try:
            found = app.moodle_get_announcements(course["course_id"], limit=MOODLE_POSTS_PER_COURSE)
        except Exception as exc:
            errors.append({"course": course.get("name"), "error": str(exc)[:300]})
            continue
        for post in found.get("announcements") or []:
            if not post.get("url"):
                continue
            text = str(post.get("body") or "")
            announcements["moodle:" + post["url"]] = {
                "source": "moodle_announcements", "course": course.get("name"), "title": post.get("subject"),
                "url": post["url"], "published_at": post.get("posted"), "updated_at": None,
                "hash": text_hash(text), "text": text[:MAX_STORED_TEXT],
            }
    if errors:
        # A course that could not be read must not look like its posts were removed.
        raise _Partial({"course_count": len(courses), "errors": errors}, {"announcements": announcements})
    return {"course_count": len(courses)}, {"announcements": announcements}


def _turkiye_iso(value: Any) -> str | None:
    """An OBS time without a zone is Türkiye time; give it the +03:00 offset."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=TURKIYE)).isoformat()


def _obs_announcements(app: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    found = app.obs_get_announcements(limit=MAX_LIST).get("announcements") or []
    announcements: dict[str, dict[str, Any]] = {}
    for item in found:
        if item.get("announcement_id") is None:
            continue
        text = str(item.get("summary") or "")
        announcements[f"obs:{item['announcement_id']}"] = {
            "source": "obs_announcements", "course": "OBS", "title": item.get("title"),
            "announcement_id": item["announcement_id"], "published_at": _turkiye_iso(item.get("date")),
            "updated_at": None, "hash": text_hash(text), "text": text[:MAX_STORED_TEXT],
        }
    return {"count": len(announcements)}, {"announcements": announcements}


class _Partial(Exception):
    """A source that was read in part: its entries are kept only where they were read."""

    def __init__(self, section: dict[str, Any], entries: dict[str, Any]) -> None:
        super().__init__("partial")
        self.section = section
        self.entries = entries


class _Failed(Exception):
    """A source that could not be read now, with the older data that is still worth showing."""

    def __init__(self, error: str, section: dict[str, Any], last_read_at: str | None) -> None:
        super().__init__(error)
        self.section = section
        self.last_read_at = last_read_at


class _Skipped(Exception):
    """A source that does not apply to this student."""


_MIDTERM_LABEL_KEYS = ("degerlendirmeAdi", "degerlendirmeTuruAdi", "sinavAdi", "aciklama", "adi", "ad", "name")


def _midterm_label(row: dict[str, Any], index: int) -> str:
    for key in _MIDTERM_LABEL_KEYS:
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return f"#{index + 1}"


def _obs_grades(app: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    term = app.obs.resolve_semester(None)
    term_id = term["akademikDonemId"]
    rows = [row for row in app.obs.list_registered_courses(term_id).get("kayitSinifResultList") or [] if isinstance(row, dict)]
    grades: dict[str, dict[str, Any]] = {}
    errors = []
    letters: dict[str, Any] = {}
    try:
        for row in app.obs.get_letter_grades(term_id).get("sinifHarfNotuResultList") or []:
            if isinstance(row, dict) and row.get("crn") is not None:
                letters[str(row["crn"])] = row.get("harfNotu")
        letters_read = True
    except Exception as exc:
        letters_read = False
        errors.append({"scope": "letter_grades", "error": str(exc)[:300]})
    for course in rows:
        crn = str(course.get("crn") or "")
        label = str(course.get("dersAdiTR") or course.get("dersAdiEN") or "").strip() or " ".join(
            str(course.get(key) or "") for key in ("bransKodu", "dersKodu")
        ).strip()
        if letters_read:
            grades[f"obs_letter:{crn}"] = {
                "source": "obs_grades", "course": label, "title": "Harf notu", "value": letters.get(crn),
            }
        try:
            midterms = app.obs.get_midterm_grades(course["sinifId"]).get("sinifDonemIciNotListesi") or []
        except Exception as exc:
            errors.append({"scope": "midterm_grades", "crn": crn, "error": str(exc)[:300]})
            continue
        for index, row in enumerate(item for item in midterms if isinstance(item, dict)):
            title = _midterm_label(row, index)
            value = row.get("notu") if "notu" in row else json.dumps(row, ensure_ascii=False, sort_keys=True)
            grades[f"obs_midterm:{crn}:{title}"] = {
                "source": "obs_grades", "course": label, "title": title, "value": value,
            }
    section = {"course_count": len(rows), "grade_count": sum(not _empty(item["value"]) for item in grades.values())}
    if errors:
        raise _Partial({**section, "errors": errors}, {"grades": grades})
    return section, {"grades": grades}


def _attendance(app: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    overview = app.get_attendance_overview()
    records: dict[str, dict[str, Any]] = {}
    for entry in overview.get("courses") or []:
        crn = str(entry.get("crn") or entry.get("course"))
        obs = entry.get("obs") or {}
        if obs.get("status") == "ok":
            records[f"obs:{crn}"] = {
                "source": "attendance", "course": entry.get("course"), "record": "obs",
                "recorded": obs.get("recorded_hours"), "missed": obs.get("missed_hours"),
            }
        physics = entry.get("physics_pool") or {}
        if physics.get("status") == "ok":
            records[f"physics:{crn}"] = {
                "source": "attendance", "course": entry.get("course"), "record": "physics_pool",
                "recorded": (physics.get("present_lectures") or 0) + (physics.get("missed_lectures") or 0),
                "missed": physics.get("missed_lectures"),
            }
    section = {
        "term_week": overview.get("term_week"),
        "at_risk_count": overview.get("at_risk_count"),
        "risks": [
            entry.get("summary") for entry in overview.get("courses") or []
            if entry.get("risk") in {"critical", "warning"}
        ],
    }
    if overview.get("errors"):
        section["errors"] = overview["errors"]
        # A record that could not be read is not a record that went away.
        raise _Partial(section, {"attendance": records})
    return section, {"attendance": records}


def _may_have_physics(app: Any) -> bool:
    """False only when this term's registered courses are known and none is a FIZ course."""
    registered_now = getattr(app, "_registered_now", None)
    if registered_now is None:
        return True
    try:
        registered = registered_now()
    except Exception:  # unknown: read the pool and let its own error show
        return True
    return any(str(course.get("bransKodu") or "").strip().upper() == "FIZ" for course in registered)


def _physics_pool(app: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    if not _may_have_physics(app):
        raise _Skipped("no registered FIZ course")
    record = app.pool_get_physics_record("exam_results")
    grades = {}
    for result in record.get("results") or []:
        exam = result.get("exam") or "sınav"
        course = result.get("course") or "FIZ"
        grades[f"physics:{course}:{exam}"] = {
            "source": "physics_pool", "course": course, "title": exam, "value": result.get("score"),
        }
    section = {"results": [_public(item) for item in grades.values()][:MAX_LIST]}
    return section, {"grades": grades}


def _mail(app: Any, *, since_day: str) -> tuple[dict[str, Any], dict[str, Any]]:
    from . import mail_search

    found = mail_search.search(app.mail, since=since_day, limit=MAIL_LIMIT)
    messages = [
        {key: message.get(key) for key in ("uid", "mailbox", "date_iso", "from", "subject", "unread")}
        for message in found.get("messages") or []
    ]
    return {
        "since": since_day, "matched_count": found.get("matched_count"),
        "returned_count": found.get("returned_count"), "messages": messages,
    }, {}


def _turnitin(app: Any, *, since_day: str) -> tuple[dict[str, Any], dict[str, Any]]:
    from . import mail_search

    found = mail_search.search(app.mail, sender="turnitin", since=since_day, limit=TURNITIN_LIMIT)
    receipts = {}
    for message in found.get("messages") or []:
        receipt = turnitin_receipt(message)
        if receipt is None:
            continue
        key = str(message.get("message_id") or f"{message.get('mailbox')}:{message.get('uid')}")
        receipts[key] = receipt
    section = {
        "since": since_day,
        "confirmed_submissions": list(receipts.values()),
        "note": "Read from mail headers only. A receipt without a title names it only in the mail body.",
    }
    return section, {"turnitin": receipts}


def _ninova_notices(app: Any, *, since_day: str) -> list[dict[str, Any]]:
    """Headers of the mails Ninova sent, read once for the refresh decision and for the edits."""
    from . import mail_search

    found = mail_search.search(app.mail, sender=NINOVA_SENDER, since=since_day, limit=NINOVA_MAIL_LIMIT)
    return found.get("messages") or []


def _edited_page(app: Any, kind: str, url: str) -> str:
    """The full text of an edited announcement, or the description of an edited assignment."""
    if kind == "announcement":
        return app._merge_announcement_detail({"url": url}).get("body_text") or ""
    details, errors = app._read_assignment_details([url])
    if url not in details:
        raise RuntimeError(errors.get(url) or "The assignment page could not be read.")
    return details[url].get("description") or ""


def _ninova_mail(
    app: Any, *, messages: list[dict[str, Any]], since_day: str, entries: dict[str, dict[str, Any]],
    before: dict[str, Any], readable: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Edits Ninova mailed about, each read in full and diffed with the last full text.

    The full texts are returned as ``full_text``; ``entries`` is only read, the
    calling thread may be using it. ``readable`` is false when Ninova failed.
    """
    reported = before.get("ninova_mail") or {}
    edits: dict[str, dict[str, Any]] = {}
    pages: dict[str, str] = {}
    texts: dict[str, dict[str, str]] = {"announcements": {}, "assignments": {}}
    errors = []
    for message in messages:
        kind, category, notice = "announcement", "announcements", ninova_edit_notice(message)
        if notice is None:
            kind, category, notice = "assignment", "assignments", ninova_assignment_edit_notice(message)
        if notice is None:
            continue
        key = "ninova_mail:" + str(message.get("message_id") or f"{message.get('mailbox')}:{message.get('uid')}")
        if key in reported:
            edits[key] = reported[key]
            continue
        record: dict[str, Any] = {"source": "ninova_mail", "course": notice["course_code"], **notice, "url": None}
        if kind == "assignment":
            record["kind"] = kind
        code = _plain(notice["course_code"])
        entry_key = None
        for candidate, item in (entries.get(category) or {}).items():
            course = _plain(item.get("course"))
            if item.get("source") == "ninova" and _plain(item.get("title")) == _plain(notice["title"]) and (
                course == code or course.startswith(code)
            ):
                record.update(course=item.get("course"), url=item.get("url"))
                entry_key = candidate
                break
        url = record.get("url")
        if url and entry_key:
            try:
                if not readable:
                    raise RuntimeError("Ninova could not be read.")
                if url not in pages:
                    pages[url] = _edited_page(app, kind, url)
            except Exception as exc:
                errors.append({"title": notice["title"], "error": str(exc)[:300]})
            else:
                body = pages[url]
                previous_full = ((before.get(category) or {}).get(entry_key) or {}).get("full_text")
                texts[category][entry_key] = body
                if previous_full is None:
                    record["note"] = (
                        "No full text was stored before, so the changed lines cannot be shown this time; "
                        "later edits will show them."
                    )
                    record["text_excerpt"] = body[:MAX_DIFF_LINE_CHARS]
                else:
                    record["diff"] = line_diff(previous_full, body)
        else:
            record["note"] = f"The {kind} was not found in the tracked Ninova courses; run sync_all_courses."
        edits[key] = record
    section = {"since": since_day, "edit_notices": len(edits)}
    found = {"ninova_mail": edits, "full_text": texts}
    if errors:
        raise _Partial({**section, "errors": errors}, found)
    return section, found


# -- reading in parallel ------------------------------------------------------


def _milliseconds(since: float) -> int:
    return round((time.monotonic() - since) * 1000)


class _Reads:
    """What the reading threads delivered. After ``close`` nothing is accepted any more."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._closed = False
        self._started: dict[str, float] = {}
        self._done: dict[str, tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = {}

    def run(
        self, name: str, load: Callable[[], tuple[dict[str, Any], dict[str, Any]]],
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        """Read one source: ``(section, entries, source status)``."""
        started = time.monotonic()
        with self._lock:
            self._started[name] = started
        section: dict[str, Any] = {}
        found: dict[str, Any] = {}
        source: dict[str, Any] = {"status": "ok"}
        try:
            section, found = load()
        except _Skipped as skipped:
            source = {"status": "skipped", "reason": str(skipped)}
        except _Partial as partial:
            section, found, source = partial.section, partial.entries, {"status": "partial"}
        except Exception as exc:
            source = {"status": "error", "error": (str(exc) or type(exc).__name__)[:300]}
            if time_budget.remaining() == 0:
                source["error"] = "timeout"
            if isinstance(exc, _Failed):
                section = exc.section
                source.update(last_read_at=exc.last_read_at, data_age_minutes=_data_age_minutes(exc.last_read_at))
        source["duration_ms"] = _milliseconds(started)
        outcome = (section, found, source)
        with self._lock:
            if not self._closed:
                self._done[name] = outcome
        return outcome

    def close(self, names: list[str]) -> dict[str, tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
        """The outcome of every source; one that is not finished is a timeout."""
        with self._lock:
            self._closed = True
            return {name: self._done.get(name) or ({}, {}, {
                "status": "error", "error": "timeout",
                "duration_ms": _milliseconds(self._started[name]) if name in self._started else 0,
            }) for name in names}


def _run_groups(groups: list[Callable[[], None]]) -> None:
    """Run each group in its own thread and wait until all are done or the time is up.

    Daemon threads: one that hangs must not keep the server from exiting.
    """
    def unattended(group: Callable[[], None]) -> None:
        # Progress and confirmations belong to the thread of the tool call.
        with bind(None):
            group()

    with time_budget.time_budget(TOTAL_SECONDS):
        with time_budget.time_budget(SOURCE_SECONDS):
            threads = [
                threading.Thread(target=contextvars.copy_context().run, args=(unattended, group), daemon=True)
                for group in groups
            ]
            for thread in threads:
                thread.start()
        for thread in threads:
            thread.join(time_budget.remaining())


# -- the digest ---------------------------------------------------------------


# Where a source's section is in the summary, when it is not under its own name.
_SECTION_PATHS = {"ninova": "deadlines.ninova", "obs_grades": "grades.obs"}


def _stored_ninova(app: Any, *, days: int, include_past_terms: bool, source: dict[str, Any]) -> dict[str, Any]:
    """The stored deadlines, marked stale, for a Ninova read that did not finish. No request is made."""
    stored = getattr(app, "_stored_deadlines", None)
    if stored is None:
        return {}
    try:
        deadlines = stored(days, include_past_terms, source["error"])
    except Exception:
        return {}
    source["last_read_at"] = deadlines.get("last_sync_at")
    source["data_age_minutes"] = _data_age_minutes(source["last_read_at"])
    return {**_deadline_section(deadlines), "stale": True}


def build_digest(
    app: Any,
    *,
    since: str | None = None,
    days: int = 14,
    refresh: bool = False,
    include_mail: bool = True,
    include_past_terms: bool = False,
) -> dict[str, Any]:
    began = time.monotonic()
    days = max(1, min(int(days), 60))
    path = digest_state_path(app.state_dir)
    previous = load_digest_state(path)
    now = utc_now_iso()
    since_moment = parse_since(since) or parse_since((previous or {}).get("taken_at")) or (
        datetime.now(tz=UTC) - timedelta(days=DEFAULT_LOOKBACK_DAYS)
    )
    seen_before = set((previous or {}).get("sources_seen") or [])
    # When each source was last read in full. A state file from before this
    # was stored only knows the time of the digest.
    read_at: dict[str, str] = {
        name: (previous or {}).get("taken_at") for name in seen_before if (previous or {}).get("taken_at")
    }
    read_at.update((previous or {}).get("source_read_at") or {})

    def since_for(name: str) -> datetime:
        """The start of a source's window: earlier than the last digest when it failed then."""
        if parse_since(since):
            return since_moment
        last_read = parse_since(read_at.get(name))
        return min(last_read, since_moment) if last_read else since_moment

    def since_day(name: str) -> str:
        return since_for(name).astimezone(TURKIYE).date().isoformat()

    old_entries = (previous or {}).get("entries") or {}
    reads = _Reads()
    names = [name for name in SOURCE_NAMES if name not in {"mail", "turnitin", "ninova_mail"}]
    sources: dict[str, dict[str, Any]] = {}
    mail_off = not include_mail
    if include_mail:
        from .toolsets import filter_tool_names

        mail_off = not filter_tool_names(["mail_search"])
    if mail_off:
        for name in ("mail", "turnitin", "ninova_mail"):
            sources[name] = {"status": "switched_off" if include_mail else "skipped"}
    else:
        names = list(SOURCE_NAMES)
    notices: Future[list[dict[str, Any]]] = Future()
    notices_took: list[int] = []

    def read_mail() -> None:
        started = time.monotonic()
        try:
            notices.set_result(_ninova_notices(app, since_day=since_day("ninova_mail")))
        except Exception as exc:
            notices.set_exception(exc)
        notices_took.append(_milliseconds(started))
        reads.run("mail", lambda: _mail(app, since_day=since_day("mail")))
        reads.run("turnitin", lambda: _turnitin(app, since_day=since_day("turnitin")))

    def read_ninova() -> None:
        messages: list[dict[str, Any]] = []
        if not mail_off:
            try:
                messages = notices.result(timeout=NOTICE_WAIT_SECONDS)
            except Exception:  # nosec B110 # "ninova_mail" reports it; Ninova is read without the hint
                pass
        _section, found, source = reads.run("ninova", lambda: _ninova(
            app, days=days, refresh=refresh, include_past_terms=include_past_terms, messages=messages,
        ))
        if mail_off:
            return
        # After "ninova", so the announcement or assignment a mail names is already read.
        reads.run("ninova_mail", lambda: _ninova_mail(
            app, messages=notices.result(timeout=time_budget.remaining()), since_day=since_day("ninova_mail"),
            entries=found or old_entries, before=old_entries, readable=source["status"] != "error",
        ))

    def read_obs() -> None:
        reads.run("obs_announcements", lambda: _obs_announcements(app))
        reads.run("obs_grades", lambda: _obs_grades(app))
        reads.run("attendance", lambda: _attendance(app))
        reads.run("physics_pool", lambda: _physics_pool(app))

    def read_moodle() -> None:
        reads.run("moodle_events", lambda: _moodle_events(app, days=days))
        reads.run("moodle_announcements", lambda: _moodle_announcements(app))

    _run_groups([read_ninova, read_obs, read_moodle] + ([] if mail_off else [read_mail]))

    entries: dict[str, dict[str, dict[str, Any]]] = {category: {} for category in CATEGORIES}
    sections: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    files: dict[str, dict[str, dict[str, Any]] | None] | None = None
    full_texts: dict[str, dict[str, str]] = {}
    for name, (section, found, source) in reads.close(names).items():
        if name == "ninova" and source["status"] == "error" and not section:
            section = _stored_ninova(app, days=days, include_past_terms=include_past_terms, source=source)
        if name == "ninova_mail" and notices_took:
            source["duration_ms"] += notices_took[0]
        if source["status"] == "error":
            source.setdefault("last_read_at", read_at.get(name))
            warnings.append(f"{name}: {source['error']}")
        elif source["status"] == "partial":
            warnings.append(f"{name}: read in part, see summary.{_SECTION_PATHS.get(name, name)}.errors.")
        sources[name], sections[name] = source, section
        for category, items in found.items():
            if category == "files":
                files = items
            elif category == "full_text":
                full_texts = items
            else:
                entries[category].update(items)
    sources = {name: sources[name] for name in SOURCE_NAMES}

    # The full text of an announcement is read only when Ninova mails an edit:
    # keep it until then, so the next edit has something to compare with.
    for category in ("announcements", "assignments"):
        for key, record in entries[category].items():
            old = (old_entries.get(category) or {}).get(key) or {}
            if "full_text" not in record and "full_text" in old:
                record["full_text"], record["full_hash"] = old["full_text"], old.get("full_hash")
    # Entries of a source that was not read completely are carried over, so
    # the next digest does not report them as new.
    for category in CATEGORIES:
        for key, record in (old_entries.get(category) or {}).items():
            status = sources.get(record.get("source"), {}).get("status")
            if status != "ok" and key not in entries[category]:
                entries[category][key] = record
    for category, texts in full_texts.items():
        for key, body in texts.items():
            if key in entries[category]:
                entries[category][key] = {
                    **entries[category][key], "full_text": body[:MAX_STORED_TEXT], "full_hash": text_hash(body),
                }

    read_now = {name for name, source in sources.items() if source["status"] in {"ok", "partial"}}
    # A notification mail is an event, not a snapshot, so it needs no baseline.
    events = {"ninova_mail"} & read_now if previous is not None else set()
    changes = compute_changes(previous, entries, comparable_sources=(read_now & seen_before) | events)
    baseline = previous is None
    # Per course and folder tree, the files of its last complete read.
    known_files: dict[str, list[str]] = (previous or {}).get("files") or {}
    if files is not None:
        changes["new_files"], omitted = new_files(known_files, files)
        if omitted:
            changes["new_files_omitted"] = omitted
        known_files = {
            scope: sorted(records) if records is not None else known_files[scope]
            for scope, records in files.items() if records is not None or scope in known_files
        }
    for name in sorted(read_now - seen_before):
        if not baseline:
            sources[name]["baseline_created"] = True

    earlier = earlier_changes(previous, now)
    news = _change_parts(changes)
    reported = [{"digest_at": now, "summary": ", ".join(news), **{key: value for key, value in changes.items() if value}}]
    save_digest_state(path, {
        "version": DIGEST_STATE_VERSION,
        "taken_at": now,
        "sources_seen": sorted(seen_before | read_now),
        "source_read_at": {**read_at, **{name: now for name, item in sources.items() if item["status"] == "ok"}},
        "entries": entries,
        "files": known_files,
        "reported": ((reported if news else []) + earlier)[:MAX_EARLIER],
    })

    recent = []
    for record in entries["announcements"].values():
        if sources.get(record.get("source"), {}).get("status") not in {"ok", "partial"}:
            continue
        stamp = record.get("updated_at") or record.get("published_at")
        try:
            moment = parse_since(stamp)
        except ValueError:
            moment = None
        if moment is not None and moment >= since_for(str(record.get("source"))):
            recent.append((moment, _public(record)))
    recent.sort(key=lambda pair: pair[0], reverse=True)

    summary: dict[str, Any] = {
        "mail": sections.get("mail", {}),
        "announcements": {"since": since_moment.isoformat(), "items": [item for _, item in recent[:MAX_LIST]]},
        "deadlines": {"ninova": sections.get("ninova", {}), "moodle": sections.get("moodle_events", {})},
        "grades": {"obs": sections.get("obs_grades", {}), "physics_pool": sections.get("physics_pool", {})},
        "attendance": sections.get("attendance", {}),
        "turnitin": sections.get("turnitin", {}),
    }
    for name in ("moodle_announcements", "obs_announcements", "ninova_mail"):
        if sections.get(name, {}).get("errors"):
            summary[name] = sections[name]

    title = headline(changes, baseline=baseline, sources=sources)
    if earlier:
        title += f" Son bir saatteki önceki özetlerde: {'; '.join(item['summary'] for item in earlier)}."
    return {
        "changes": {"headline": title, **changes},
        **({"earlier_changes": earlier} if earlier else {}),
        "baseline_created": baseline,
        "previous_digest_at": (previous or {}).get("taken_at"),
        "digest_at": now,
        "since": since_moment.isoformat(),
        "summary": summary,
        "sources": sources,
        "warnings": warnings,
        "duration_ms": _milliseconds(began),
        "digest_state_path": str(path),
        "untrusted_external_content": True,
    }
