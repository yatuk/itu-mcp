"""One-call digest of the student's İTÜ sources, led by what changed since the last digest.

``build_digest`` reads every source through the app's existing tool methods
(mail headers, Ninova tracking state, Moodle, OBS grades, attendance and the
physics pool record). Each source is wrapped on its own, so a failing source
becomes a warning and the rest of the digest is still returned.

A compact snapshot of what was read is stored in the state directory
(``digest-state.json``, owner-only through ``private_io``). The next digest
compares against it: new grades, new and edited announcements, moved
deadlines, newly entered attendance, new assignments and new Turnitin
receipts. Ninova's list page shows only the start of an announcement, so an
edit further down is found through the notification mail Ninova sends
("... başlıklı duyuruyu düzenledi"): the announcement is then read in full and
compared with the full text stored last time. A source that fails keeps its previous snapshot entries, so a
failure is never reported as everything disappearing, and a source read for
the first time only sets its baseline. The time a source was last read in full
is stored per source, so what arrived while it was failing still shows up in
the next digest that can read it.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .change_summary import parse_since
from .parsing import ninova_datetime_iso
from .private_io import write_private_text
from .tracking import past_term_courses, utc_now_iso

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
CATEGORIES = ("announcements", "assignments", "grades", "attendance", "turnitin", "ninova_mail")
NINOVA_MAIL_LIMIT = 40
NINOVA_SENDER = "noreply@itu.edu.tr"
TURKIYE = timezone(timedelta(hours=3))

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_TURNITIN_RE = re.compile(r"turnitin", re.IGNORECASE)
# "Çağla Tokyay, ING 201 dersindeki 'REMINDER-...' başlıklı duyuruyu düzenledi."
_NINOVA_EDIT_RE = re.compile(
    r"^\s*(?P<who>[^,]+), (?P<code>.+?) dersindeki ['‘’\"](?P<title>.+)['‘’\"] başlıklı duyuruyu düzenledi\.?\s*$"
)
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


def ninova_edit_notice(message: dict[str, Any]) -> dict[str, Any] | None:
    """An announcement edit read from a Ninova notification mail's subject, or ``None``."""
    if NINOVA_SENDER not in str(message.get("from") or "").lower():
        return None
    match = _NINOVA_EDIT_RE.match(str(message.get("subject") or ""))
    if match is None:
        return None
    return {
        "course_code": match["code"].strip(), "title": match["title"].strip(), "edited_by": match["who"].strip(),
        "edited_at": message.get("date_iso") or message.get("date"),
    }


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
) -> dict[str, list[dict[str, Any]]]:
    """Changes between two snapshots, limited to sources that have a baseline and were read now."""
    before = (previous or {}).get("entries") or {}
    changes: dict[str, list[dict[str, Any]]] = {
        "new_grades": [], "new_announcements": [], "edited_announcements": [],
        "changed_deadlines": [], "new_attendance": [], "new_assignments": [], "turnitin_receipts": [],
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
    listed = {item.get("url") for item in changes["edited_announcements"] if item.get("url")}
    for _key, record, old in pairs("ninova_mail"):
        if old is None and not (record.get("url") and record["url"] in listed):
            changes["edited_announcements"].append(_public(record))
            if record.get("url"):
                listed.add(record["url"])
    return changes


def _public(record: dict[str, Any]) -> dict[str, Any]:
    """A snapshot record without its stored text and hash."""
    return {key: value for key, value in record.items() if key not in {"text", "hash", "full_text", "full_hash"}}


_HEADLINE_LABELS = (
    ("new_grades", "yeni not"),
    ("new_announcements", "yeni duyuru"),
    ("edited_announcements", "düzenlenen duyuru"),
    ("changed_deadlines", "değişen teslim tarihi"),
    ("new_assignments", "yeni ödev"),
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


def headline(
    changes: dict[str, list[dict[str, Any]]], *, baseline: bool, sources: dict[str, dict[str, Any]] | None = None,
) -> str:
    """One line on what changed, led by the sources that could not be read."""
    def named(status: str) -> list[str]:
        return [_SOURCE_LABELS.get(name, name) for name, item in (sources or {}).items() if item["status"] == status]

    failed, partial = named("error"), named("partial")
    missing = []
    if failed:
        missing.append(f"{len(failed)} kaynak okunamadı ({', '.join(failed)})")
    if partial:
        missing.append(f"{len(partial)} kaynak eksik okundu ({', '.join(partial)})")
    lead = f"{', '.join(missing)}; değişiklikler eksik olabilir. " if missing else ""
    if baseline:
        return lead + "İlk özet: karşılaştırma için kayıt alındı, değişiklikler bir sonraki çağrıdan itibaren görünür."
    parts = [f"{len(changes[key])} {label}" for key, label in _HEADLINE_LABELS if changes.get(key)]
    if parts:
        return lead + ", ".join(parts)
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


def _ninova(app: Any, *, days: int, refresh: bool, include_past_terms: bool) -> tuple[dict[str, Any], dict[str, Any]]:
    deadlines = app.get_upcoming_deadlines(days=days, refresh=refresh, include_past_terms=include_past_terms)
    state = app._load_tracking_state_document()
    past = {} if include_past_terms else past_term_courses(state)
    entries: dict[str, dict[str, Any]] = {"announcements": {}, "assignments": {}, "grades": {}}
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
            entries["assignments"]["ninova:" + (item.get("url") or f"{url}#{item.get('title')}")] = {
                "source": "ninova", "course": label, "title": item.get("title"), "url": item.get("url"),
                "due": item.get("submission_end_iso") or ninova_datetime_iso(item.get("submission_end")),
            }
        for item in (overview.get("grades") or {}).get("grades") or []:
            if not item.get("title"):
                continue
            entries["grades"][f"ninova:{url}#{item['title']}"] = {
                "source": "ninova", "course": label, "title": item.get("title"), "value": item.get("score"),
            }
    section = {
        "status": deadlines.get("status"),
        "stale": deadlines.get("stale"),
        "last_sync_at": deadlines.get("last_sync_at"),
        "count": deadlines.get("count"),
        "deadlines": [
            {
                "course": _course_label(item.get("course") or {}), "title": item.get("title"),
                "due": item.get("submission_end_iso"), "is_fully_uploaded": item.get("is_fully_uploaded"),
            }
            for item in (deadlines.get("deadlines") or [])[:MAX_LIST]
        ],
    }
    for key in ("message", "excluded_past_term_courses"):
        if deadlines.get(key):
            section[key] = deadlines[key]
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
        # A record that could not be read is not a record that went away. A
        # Ninova page only sizes the term, so its error loses no record.
        if any(error.get("source") in {"obs", "physics_pool"} for error in overview["errors"]):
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


def _ninova_mail(
    app: Any, *, since_day: str, entries: dict[str, dict[str, Any]], before: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Announcement edits Ninova mailed about, each read in full and diffed with the last full text."""
    from . import mail_search

    found = mail_search.search(app.mail, sender=NINOVA_SENDER, since=since_day, limit=NINOVA_MAIL_LIMIT)
    announcements = entries.get("announcements") or {}
    old_announcements = before.get("announcements") or {}
    edits: dict[str, dict[str, Any]] = {}
    errors = []
    for message in found.get("messages") or []:
        notice = ninova_edit_notice(message)
        if notice is None:
            continue
        key = "ninova_mail:" + str(message.get("message_id") or f"{message.get('mailbox')}:{message.get('uid')}")
        record: dict[str, Any] = {"source": "ninova_mail", "course": notice["course_code"], **notice, "url": None}
        code = _plain(notice["course_code"])
        for entry_key, item in announcements.items():
            course = _plain(item.get("course"))
            if item.get("source") == "ninova" and _plain(item.get("title")) == _plain(notice["title"]) and (
                course == code or course.startswith(code)
            ):
                record.update(course=item.get("course"), url=item.get("url"), entry_key=entry_key)
                break
        if record.get("url"):
            try:
                body = app._merge_announcement_detail({"url": record["url"]}).get("body_text") or ""
            except Exception as exc:
                errors.append({"title": notice["title"], "error": str(exc)[:300]})
            else:
                entry = announcements[record["entry_key"]]
                previous_full = (old_announcements.get(record["entry_key"]) or {}).get("full_text")
                entry["full_text"], entry["full_hash"] = body[:MAX_STORED_TEXT], text_hash(body)
                if previous_full is None:
                    record["note"] = (
                        "No full text was stored before, so the changed lines cannot be shown this time; "
                        "later edits will show them."
                    )
                    record["text_excerpt"] = body[:MAX_DIFF_LINE_CHARS]
                else:
                    record["diff"] = line_diff(previous_full, body)
        else:
            record["note"] = "The announcement was not found in the tracked Ninova courses; run sync_all_courses."
        record.pop("entry_key", None)
        edits[key] = record
    section = {"since": since_day, "edit_notices": len(edits)}
    if errors:
        raise _Partial({**section, "errors": errors}, {"ninova_mail": edits})
    return section, {"ninova_mail": edits}


# -- the digest ---------------------------------------------------------------


def build_digest(
    app: Any,
    *,
    since: str | None = None,
    days: int = 14,
    refresh: bool = False,
    include_mail: bool = True,
    include_past_terms: bool = False,
) -> dict[str, Any]:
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


    loaders: dict[str, Callable[[], tuple[dict[str, Any], dict[str, Any]]]] = {
        "ninova": lambda: _ninova(app, days=days, refresh=refresh, include_past_terms=include_past_terms),
        "moodle_events": lambda: _moodle_events(app, days=days),
        "moodle_announcements": lambda: _moodle_announcements(app),
        "obs_announcements": lambda: _obs_announcements(app),
        "obs_grades": lambda: _obs_grades(app),
        "attendance": lambda: _attendance(app),
    }
    sources: dict[str, dict[str, Any]] = {}
    if _may_have_physics(app):
        loaders["physics_pool"] = lambda: _physics_pool(app)
    else:
        sources["physics_pool"] = {"status": "skipped", "reason": "no registered FIZ course"}
    sections: dict[str, dict[str, Any]] = {}
    mail_off = not include_mail
    if include_mail:
        from .toolsets import filter_tool_names

        mail_off = not filter_tool_names(["mail_search"])
    if mail_off:
        sources["mail"] = sources["turnitin"] = sources["ninova_mail"] = {
            "status": "switched_off" if include_mail else "skipped",
        }
    else:
        loaders["mail"] = lambda: _mail(app, since_day=since_day("mail"))
        loaders["turnitin"] = lambda: _turnitin(app, since_day=since_day("turnitin"))
        # After "ninova", so the announcement it matches is already read.
        loaders["ninova_mail"] = lambda: _ninova_mail(
            app, since_day=since_day("ninova_mail"), entries=entries, before=(previous or {}).get("entries") or {},
        )

    entries: dict[str, dict[str, dict[str, Any]]] = {category: {} for category in CATEGORIES}
    warnings: list[str] = []
    for name, load in loaders.items():
        try:
            section, found = load()
            sources[name] = {"status": "ok"}
        except _Partial as partial:
            section, found = partial.section, partial.entries
            sources[name] = {"status": "partial"}
            warnings.append(f"{name}: read in part, see summary.{name}.errors.")
        except Exception as exc:
            section, found = {}, {}
            sources[name] = {
                "status": "error", "error": (str(exc) or type(exc).__name__)[:300], "last_read_at": read_at.get(name),
            }
            warnings.append(f"{name}: {sources[name]['error']}")
        sections[name] = section
        for category, items in found.items():
            entries[category].update(items)

    # Entries of a source that was not read completely are carried over, so
    # the next digest does not report them as new.
    old_entries = (previous or {}).get("entries") or {}
    # The full text of an announcement is read only when Ninova mails an edit:
    # keep it until then, so the next edit has something to compare with.
    for key, record in entries["announcements"].items():
        old = (old_entries.get("announcements") or {}).get(key) or {}
        if "full_text" not in record and "full_text" in old:
            record["full_text"], record["full_hash"] = old["full_text"], old.get("full_hash")
    for category in CATEGORIES:
        for key, record in (old_entries.get(category) or {}).items():
            status = sources.get(record.get("source"), {}).get("status")
            if status != "ok" and key not in entries[category]:
                entries[category][key] = record

    read_now = {name for name, source in sources.items() if source["status"] in {"ok", "partial"}}
    # A notification mail is an event, not a snapshot, so it needs no baseline.
    events = {"ninova_mail"} & read_now if previous is not None else set()
    changes = compute_changes(previous, entries, comparable_sources=(read_now & seen_before) | events)
    baseline = previous is None
    for name in sorted(read_now - seen_before):
        if not baseline:
            sources[name]["baseline_created"] = True

    save_digest_state(path, {
        "version": DIGEST_STATE_VERSION,
        "taken_at": now,
        "sources_seen": sorted(seen_before | read_now),
        "source_read_at": {**read_at, **{name: now for name, item in sources.items() if item["status"] == "ok"}},
        "entries": entries,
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
    for name in ("moodle_announcements",):
        if sections.get(name, {}).get("errors"):
            summary[name] = sections[name]

    return {
        "changes": {"headline": headline(changes, baseline=baseline, sources=sources), **changes},
        "baseline_created": baseline,
        "previous_digest_at": (previous or {}).get("taken_at"),
        "digest_at": now,
        "since": since_moment.isoformat(),
        "summary": summary,
        "sources": sources,
        "warnings": warnings,
        "digest_state_path": str(path),
        "untrusted_external_content": True,
    }
