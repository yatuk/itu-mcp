from __future__ import annotations

import copy
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .parsing_assignments import _allowed_extensions
from .private_io import write_private_text


TRACKING_STATE_VERSION = 2
MAX_UPDATE_HISTORY = 2000
# A stored snapshot older than this is reported as stale. Twelve hours keeps a
# same-day answer cheap and still catches an assignment announced overnight.
DEFAULT_TRACKING_MAX_AGE_SECONDS = 12 * 3600.0
# Deadlines and the digest refresh themselves with a quick sync past this age.
QUICK_SYNC_MAX_AGE_SECONDS = 30 * 60.0

# Metadata follows the fields in overview. Different entity types may share
# one read, for example the active/past session lists.
ENTITY_SCOPES = {
    "announcements": "announcements", "assignments": "assignments",
    "class_files": "class_files", "lesson_files": "lesson_files",
    "grades": "grades", "message_topics": "message_board",
    "attendance_weeks": "attendance", "active_remote_sessions": "remote_learning",
    "past_remote_sessions": "remote_learning", "course_info": "info",
}
SNAPSHOT_SCOPES = tuple(dict.fromkeys((*ENTITY_SCOPES.values(), "sections")))
# What a quick sync reads. Every other scope keeps its data and its coverage,
# and its age is the age of the last full sync.
QUICK_SYNC_SCOPES = ("announcements", "assignments", "grades", "class_files", "lesson_files")
FILE_SCOPES = ("class_files", "lesson_files")
NOT_SELECTED = "not_read_by_quick_sync"


def utc_now_iso() -> str:
    return datetime.now(tz=UTC).isoformat()


def _age_hours(stamp: Any, now: datetime) -> float | None:
    if not isinstance(stamp, str) or not stamp.strip():
        return None
    try:
        parsed = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return round(max(0.0, (now - parsed).total_seconds()) / 3600, 2)


def full_sync_time(record: dict[str, Any], stamp: str = "synced_at") -> str | None:
    """When every scope was last read: a course entry's, or the whole state's with ``last_sync_at``.

    A record written before quick syncs existed has no separate time; its only
    sync was a full one.
    """
    key = "last_full_sync_at" if stamp == "last_sync_at" else "full_synced_at"
    return record.get(key, record.get(stamp))


def accepted_extensions(assignment: dict[str, Any]) -> list[str]:
    """File types an assignment accepts, from its stored detail page; empty when not known."""
    return list(dict.fromkeys(
        extension for item in assignment.get("required_files") or []
        for extension in _allowed_extensions(item.get("extensions"))
    ))


def course_reference(course: dict[str, Any]) -> dict[str, Any]:
    """The few fields that identify a tracked course in a status block."""
    return {key: course.get(key) for key in ("code", "title", "section", "url") if course.get(key)}


_SEASON_ORDER = {"guz": 0, "bahar": 1, "yaz": 2}


def course_term(entry: dict[str, Any]) -> str | None:
    """Term slug (``2025-2026-guz``) of a tracked course, from its stored class info.

    Ninova's class information page names the term ("Dönem"). A course whose
    info was never read, or whose term cannot be parsed, has no known term.
    """
    snapshot = entry.get("snapshot") or {}
    info = (snapshot.get("overview") or {}).get("info") or {}
    label = (info.get("class_meta") or {}).get("Dönem")
    if not isinstance(label, str) or not label.strip():
        return None
    from .archive import parse_term

    try:
        return parse_term(label)
    except ValueError:
        return None


def _term_order(slug: str) -> tuple[int, int]:
    parts = slug.split("-")
    return int(parts[0]), _SEASON_ORDER.get(parts[-1], 9)


def past_term_courses(state: dict[str, Any]) -> dict[str, str]:
    """``{course url: term}`` of tracked courses that belong to an older term.

    The newest term named by any tracked course is taken as the current one;
    a course of an earlier term (an old internship class, for example) is a
    past-term course. A course whose term is unknown is never counted as
    past: nothing is excluded on a guess.
    """
    terms = {url: term for url, entry in (state.get("courses") or {}).items() if (term := course_term(entry))}
    if not terms:
        return {}
    newest = max(_term_order(term) for term in terms.values())
    return {url: term for url, term in terms.items() if _term_order(term) < newest}


def _compact_code(value: Any) -> str:
    return "".join(str(value or "").split()).upper()


def unregistered_courses(courses: list[dict[str, Any]], registered_rows: list[dict[str, Any]] | None) -> set[str]:
    """URLs of Ninova classes that OBS does not list among this term's registered courses.

    A class counts as past or archived only when OBS could be read and listed
    at least one course, the class names a CRN or a code, and neither its CRN
    nor its code is registered this term. A class without either is kept.
    """
    if not registered_rows:
        return set()
    crns = {str(row.get("crn") or "").strip() for row in registered_rows} - {""}
    codes = {_compact_code(f"{row.get('bransKodu') or ''}{row.get('dersKodu') or ''}") for row in registered_rows} - {""}
    past: set[str] = set()
    for course in courses:
        crn = str(course.get("crn") or "").strip()
        code = "" if course.get("code_uncertain") else _compact_code(course.get("code"))
        if not (crn or code) or crn in crns or code in codes:
            continue
        past.add(course["url"])
    return past


def snapshot_freshness(
    state: dict[str, Any],
    *,
    max_age_seconds: float,
    now: datetime | None = None,
    full: bool = False,
) -> dict[str, Any]:
    """Describe how old the stored tracking state is.

    ``full`` judges the scopes a quick sync does not read, by the last full sync.

    ``stale`` is true when there has been no sync, when the last sync is older
    than ``max_age_seconds``, or when any tracked course was last read longer
    ago than that (a failed or limited sync leaves such courses behind).
    """
    moment = now or datetime.now(tz=UTC)
    limit_hours = max_age_seconds / 3600
    last_sync = full_sync_time(state, "last_sync_at") if full else state.get("last_sync_at")
    age = _age_hours(last_sync, moment)
    stale_courses: list[dict[str, Any]] = []
    for entry in (state.get("courses") or {}).values():
        if entry.get("past_term_skipped"):
            # Deliberately not reread by sync_all_courses: its age is expected.
            continue
        synced_at = full_sync_time(entry) if full else entry.get("synced_at")
        course_age = _age_hours(synced_at, moment)
        if course_age is None or course_age > limit_hours:
            stale_courses.append({
                **course_reference(entry.get("course") or {}),
                "synced_at": synced_at,
                "age_hours": course_age,
            })
    snapshot_stale = age is None or age > limit_hours
    return {
        "status": "no_snapshot" if age is None and not state.get("last_sync_at") else "stale_snapshot" if snapshot_stale or stale_courses else "ok",
        "stale": snapshot_stale or bool(stale_courses),
        "snapshot_stale": snapshot_stale,
        "snapshot_age_hours": age,
        "stale_after_hours": round(limit_hours, 2),
        "last_sync_at": last_sync,
        "stale_courses": stale_courses,
    }


def load_tracking_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {
            "version": TRACKING_STATE_VERSION,
            "last_sync_at": None,
            "last_full_sync_at": None,
            "courses": {},
            "updates": [],
        }

    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        # A write killed mid-flight (crash, kill -9) can leave a truncated
        # file. Treating that the same as "no tracking state yet" matches
        # session_store.load_session's handling of the same failure mode,
        # and is safer than hard-failing every subsequent sync/get_updates
        # call until someone manually deletes the file.
        return {
            "version": TRACKING_STATE_VERSION,
            "last_sync_at": None,
            "last_full_sync_at": None,
            "courses": {},
            "updates": [],
        }
    return {
        "version": document.get("version", TRACKING_STATE_VERSION),
        "last_sync_at": document.get("last_sync_at"),
        "last_full_sync_at": full_sync_time(document, "last_sync_at"),
        "courses": document.get("courses", {}),
        "updates": document.get("updates", []),
        "enrollment_coverage": document.get("enrollment_coverage", {"status": "unknown"}),
        "skipped_courses": document.get("skipped_courses", {}),
    }


def save_tracking_state(path: Path, state: dict[str, Any]) -> None:
    # Write-then-rename so a crash mid-write leaves the old file intact
    # instead of a truncated one load_tracking_state would otherwise choke
    # on. The file names courses, grades and deadlines, so it is written
    # owner-only as well (private_io).
    write_private_text(path, json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True))


def _stable_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _filled(item: dict[str, Any]) -> dict[str, Any]:
    """A record without its unknown fields: a missing key and ``None`` say the same."""
    return {key: value for key, value in item.items() if value is not None}


def _make_update_id(
    *,
    course_url: str,
    entity_type: str,
    action: str,
    entity_id: str,
    before: Any,
    after: Any,
) -> str:
    digest = hashlib.sha1(
        "|".join(
            [
                course_url,
                entity_type,
                action,
                entity_id,
                _stable_json(before),
                _stable_json(after),
            ]
        ).encode("utf-8"),
        usedforsecurity=False,
    ).hexdigest()
    return digest[:16]


def _entity_summary(entity_type: str, action: str, payload: dict[str, Any]) -> str:
    label = (
        payload.get("title")
        or payload.get("name")
        or payload.get("week")
        or payload.get("path")
        or payload.get("description")
        or payload.get("url")
        or entity_type
    )
    return f"{entity_type}:{action}:{label}"


def _normalize_collection(items: list[dict[str, Any]], *, key_fields: list[str]) -> dict[str, dict[str, Any]]:
    normalized: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(items, start=1):
        entity_id = None
        for key in key_fields:
            candidate = item.get(key)
            if isinstance(candidate, str) and candidate.strip():
                entity_id = candidate.strip()
                break
        if entity_id is None:
            entity_id = f"item-{index}"
        normalized[entity_id] = item
    return normalized


def snapshot_entities(snapshot: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    overview = snapshot["overview"]
    return {
        "announcements": _normalize_collection(overview["announcements"], key_fields=["url", "title"]),
        "assignments": _normalize_collection(overview["assignments"], key_fields=["url", "title"]),
        "class_files": _normalize_collection(overview["class_files"], key_fields=["url", "path", "name"]),
        "lesson_files": _normalize_collection(overview["lesson_files"], key_fields=["url", "path", "name"]),
        "grades": _normalize_collection(overview["grades"]["grades"], key_fields=["title"]),
        "message_topics": _normalize_collection(overview["message_board"]["topics"], key_fields=["url", "title"]),
        # ``not_entered`` follows from the marks of the later weeks; comparing it
        # would report old weeks as changed whenever a new week is entered.
        "attendance_weeks": _normalize_collection(
            [{key: value for key, value in week.items() if key != "not_entered"} for week in overview["attendance"]["weeks"]],
            key_fields=["week"],
        ),
        "active_remote_sessions": _normalize_collection(
            overview["remote_learning"]["active_sessions"],
            key_fields=["url", "Ad", "Başlık", "text"],
        ),
        "past_remote_sessions": _normalize_collection(
            overview["remote_learning"]["past_sessions"],
            key_fields=["url", "Ad", "Başlık", "text"],
        ),
        "course_info": {
            "course_info": {
                "identity": overview["info"].get("identity"),
                "class_meta": overview["info"].get("class_meta"),
                "course_details": overview["info"].get("course_details"),
                "weekly_schedule": overview["info"].get("weekly_schedule"),
            }
        },
    }


def scope_observation(snapshot: dict[str, Any], scope: str) -> dict[str, Any]:
    """Missing metadata is unknown, including snapshots written by version 1."""
    return (snapshot.get("coverage") or {}).get(scope) or {"status": "unknown", "reason": "legacy_or_missing_coverage"}


def has_complete_baseline(observation: dict[str, Any]) -> bool:
    return observation.get("status") == "complete" or observation.get("baseline_complete") is True or bool(observation.get("last_complete_at"))


def merge_course_snapshot(previous: dict[str, Any] | None, current: dict[str, Any]) -> dict[str, Any]:
    """Keep last-known data whenever the corresponding current read is incomplete.

    The latest attempt's status remains visible alongside last_complete_at. A
    first complete observation after an unknown/legacy baseline is accepted
    silently by diff_course_snapshots; it does not claim historical changes.
    """
    merged = copy.deepcopy(current)
    merged["coverage"] = {}
    for scope in SNAPSHOT_SCOPES:
        observation = copy.deepcopy(scope_observation(current, scope))
        if observation.get("reason") == NOT_SELECTED and previous is not None:
            # Not attempted: neither the data nor what is known about its last read changes.
            if scope in previous.get("overview", {}):
                merged["overview"][scope] = copy.deepcopy(previous["overview"][scope])
            merged["coverage"][scope] = copy.deepcopy(scope_observation(previous, scope))
            continue
        if observation["status"] == "complete":
            observation["baseline_complete"] = True
            observation["last_complete_at"] = current.get("captured_at") or utc_now_iso()
            if scope == "assignments" and previous is not None and observation.get("details_included") is False:
                old_items = {item.get("url"): item for item in previous.get("overview", {}).get("assignments", []) if item.get("url")}
                for item in merged["overview"].get("assignments", []):
                    old_item = old_items.get(item.get("url"), {})
                    for key in ("description", "source_files", "required_files", "upload_items", "upload_url"):
                        if item.get(key) is None and old_item.get(key) is not None:
                            item[key] = copy.deepcopy(old_item[key])
                            observation["details_retained"] = True
                if observation.get("details_retained"):
                    old = scope_observation(previous, scope)
                    observation["details_last_observed_at"] = old.get("details_last_observed_at") or previous.get("captured_at")
            elif scope == "assignments" and observation.get("details_included"):
                observation["details_last_observed_at"] = current.get("captured_at")
        elif previous is not None:
            old = scope_observation(previous, scope)
            if scope in previous.get("overview", {}):
                merged["overview"][scope] = copy.deepcopy(previous["overview"][scope])
                observation["data_retained"] = True
            if has_complete_baseline(old):
                observation["baseline_complete"] = True
                observation["last_complete_at"] = old.get("last_complete_at") or previous.get("captured_at")
        merged["coverage"][scope] = observation
    merged["snapshot_complete"] = all(item["status"] == "complete" for item in merged["coverage"].values())
    return merged


def diff_course_snapshots(
    *,
    course: dict[str, Any],
    previous_snapshot: dict[str, Any] | None,
    current_snapshot: dict[str, Any],
    detected_at: str | None = None,
) -> list[dict[str, Any]]:
    if previous_snapshot is None:
        return []

    previous_entities = snapshot_entities(previous_snapshot)
    current_entities = snapshot_entities(current_snapshot)
    when = detected_at or utc_now_iso()
    updates: list[dict[str, Any]] = []

    for entity_type, current_items in current_entities.items():
        scope = ENTITY_SCOPES[entity_type]
        if scope_observation(current_snapshot, scope)["status"] != "complete":
            continue
        if not has_complete_baseline(scope_observation(previous_snapshot, scope)):
            # Version 1 could have stored empty defaults after failed reads.
            # Re-observing those records must not generate a false re-add.
            continue
        previous_items = previous_entities.get(entity_type, {})

        for entity_id, current_payload in current_items.items():
            if entity_id not in previous_items:
                action = "added"
                before = None
            else:
                before = previous_items[entity_id]
                if _stable_json(_filled(before)) == _stable_json(_filled(current_payload)):
                    continue
                action = "changed"

            updates.append(
                {
                    "id": _make_update_id(
                        course_url=course["url"],
                        entity_type=entity_type,
                        action=action,
                        entity_id=entity_id,
                        before=before,
                        after=current_payload,
                    ),
                    "detected_at": when,
                    "course": course,
                    "entity_type": entity_type,
                    "action": action,
                    "entity_id": entity_id,
                    "summary": _entity_summary(entity_type, action, current_payload),
                    "before": before,
                    "after": current_payload,
                }
            )

        for entity_id, previous_payload in previous_items.items():
            if entity_id in current_items:
                continue
            updates.append(
                {
                    "id": _make_update_id(
                        course_url=course["url"],
                        entity_type=entity_type,
                        action="removed",
                        entity_id=entity_id,
                        before=previous_payload,
                        after=None,
                    ),
                    "detected_at": when,
                    "course": course,
                    "entity_type": entity_type,
                    "action": "removed",
                    "entity_id": entity_id,
                    "summary": _entity_summary(entity_type, "removed", previous_payload),
                    "before": previous_payload,
                    "after": None,
                }
            )

    return updates


def short_update(update: dict[str, Any]) -> dict[str, Any]:
    """An update as a tool returns it: of a change only the fields that differ.

    The stored history keeps both full records; repeating them made a hundred
    updates cost more than every tool description together.
    """
    result = {**update, "course": course_reference(update.get("course") or {})}
    before, after = update.get("before"), update.get("after")
    if update.get("action") == "changed" and isinstance(before, dict) and isinstance(after, dict):
        differing = [key for key in {**before, **after} if before.get(key) != after.get(key)]
        result["before"] = {key: before.get(key) for key in differing}
        result["after"] = {key: after.get(key) for key in differing}
        name = next((after[key] for key in ("title", "name") if after.get(key)), None)
        if name:
            result["title"] = name
    return result


def merge_updates(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = {item["id"] for item in existing if "id" in item}
    merged = list(existing)
    for update in incoming:
        if update["id"] in seen:
            continue
        seen.add(update["id"])
        merged.append(update)
    merged.sort(key=lambda item: item.get("detected_at") or "", reverse=True)
    return merged[:MAX_UPDATE_HISTORY]
