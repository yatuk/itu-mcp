"""Ninova change tracking: course snapshots, sync, updates and upcoming deadlines."""

from __future__ import annotations

import contextvars
import os
import threading
import time
from collections.abc import Collection, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Callable

from pydantic import Field


from .app_base import COURSES_CACHE_KEY
from .cache import parse_ttl_seconds
from .change_summary import filter_since, summarize_updates
from .client import NinovaClient, NinovaError
from .parsing import (
    extract_announcements_list,
    extract_attendance,
    extract_assignment_detail,
    extract_assignments_list,
    extract_course_sections,
    extract_gradebook,
    extract_course_info,
    extract_message_board,
    extract_remote_learning,
    apply_attendance_calendar,
    ninova_datetime_iso,
    normalize_lookup_text,
    parse_ninova_datetime,
    slugify,
)
from .tracking import (
    DEFAULT_TRACKING_MAX_AGE_SECONDS,
    ENTITY_SCOPES,
    NOT_SELECTED,
    QUICK_SYNC_MAX_AGE_SECONDS,
    QUICK_SYNC_SCOPES,
    TRACKING_STATE_VERSION,
    accepted_extensions,
    course_reference,
    diff_course_snapshots,
    full_sync_time,
    has_complete_baseline,
    load_tracking_state,
    merge_course_snapshot,
    merge_updates,
    past_term_courses,
    save_tracking_state,
    scope_observation,
    short_update,
    snapshot_freshness,
    unregistered_courses,
    utc_now_iso,
)
from .tracking_coverage import coverage, scope_coverage

# After an automatic refresh that failed, or left a course unread, the next one
# waits this long. A course page that keeps failing, or a login that keeps being refused, must
# not turn every deadline question into another crawl.
AUTO_REFRESH_COOLDOWN_SECONDS = 600.0
MAX_PARALLEL_READS = 4
# Kept from an assignment's own page; the list page has none of them.
ASSIGNMENT_DETAIL_KEYS = ("description", "source_files", "required_files")
# One reader-and-writer of the tracking state at a time. A digest that ran out
# of time may still have a sync finishing when the next tool call starts.
_TRACKING_LOCK = threading.RLock()


def quick_sync_max_age_seconds() -> float:
    """Age after which deadlines and the digest read Ninova again; a shorter operator limit wins."""
    return min(QUICK_SYNC_MAX_AGE_SECONDS, tracking_max_age_seconds())


def tracking_max_age_seconds() -> float:
    """Age after which the stored snapshot is stale (``NINOVA_TRACKING_MAX_AGE_SECONDS``)."""
    return parse_ttl_seconds(
        os.getenv("NINOVA_TRACKING_MAX_AGE_SECONDS"), DEFAULT_TRACKING_MAX_AGE_SECONDS,
    )


class TrackingToolsMixin:
    """Tool methods mixed into ``NinovaMcpApp``, which supplies ``client`` and the state paths.

    Course lookups and file walks come from ``NinovaCourseToolsMixin``.
    """

    client: NinovaClient
    tracking_state_path: Path

    def get_course_overview(
        self,
        course: str | int,
        refresh: bool = False,
        file_max_depth: int = 3,
        include_assignment_details: bool = False,
        compact: bool = False,
    ) -> dict[str, Any]:
        resolved = self._resolve_course(course)
        if not refresh:
            state = self._load_tracking_state_document()
            existing = state["courses"].get(resolved["url"])
            if existing:
                snapshot = existing["snapshot"]
                snapshot["source"] = "tracked_state"
                # The overview holds every scope, so it is as old as its last full sync.
                quick_synced_at = existing.get("synced_at") or snapshot.get("captured_at")
                full_synced_at = existing.get("full_synced_at", quick_synced_at)
                freshness = snapshot_freshness(
                    {"last_sync_at": full_synced_at, "courses": {}}, max_age_seconds=tracking_max_age_seconds(),
                )
                if quick_synced_at != full_synced_at:
                    snapshot["quick_synced_at"] = quick_synced_at
                    snapshot["quick_synced_scopes"] = list(QUICK_SYNC_SCOPES)
                snapshot["synced_at"] = freshness["last_sync_at"]
                snapshot["snapshot_age_hours"] = freshness["snapshot_age_hours"]
                snapshot["stale_after_hours"] = freshness["stale_after_hours"]
                snapshot["stale"] = freshness["stale"]
                if freshness["stale"]:
                    snapshot["stale_note"] = (
                        "This is a stored snapshot older than the staleness limit, not the current "
                        "state of the course. Call again with refresh=true for live data."
                    )
                if resolved.get("matched_by"):
                    snapshot["course"] = {**snapshot.get("course", {}), **{
                        key: resolved[key] for key in ("matched_by", "requested") if key in resolved
                    }}
                self._date_overview_attendance(snapshot)
                return self._out(snapshot, compact=compact)

        snapshot = self._collect_course_snapshot(
            resolved,
            include_files=True,
            file_max_depth=file_max_depth,
            include_assignment_details=include_assignment_details,
        )
        snapshot["source"] = "live"
        self._date_overview_attendance(snapshot)
        return self._out(snapshot, compact=compact)

    def _date_overview_attendance(self, snapshot: dict[str, Any]) -> None:
        """Mark future attendance weeks in an overview that is about to be returned.

        Done on the way out, never in the stored snapshot: a status that
        depends on today's date would show up as a change at every sync.
        """
        overview = snapshot.get("overview") or {}
        attendance = overview.get("attendance")
        if not isinstance(attendance, dict) or not attendance.get("weeks"):
            return
        if any("unmarked_or_absent_count" not in session
               for week in attendance["weeks"] for session in week.get("sessions", [])):
            # Stored before zeros were told apart from absences; a sync rereads it.
            attendance["note"] = (
                "This stored attendance predates the unmarked/absent distinction: its absent counts "
                "include sessions that were never entered. Call again with refresh=true."
            )
            attendance["absence_counts_reliable"] = False
            return
        class_meta = (overview.get("info") or {}).get("class_meta") or {}
        parsed = parse_ninova_datetime(str(class_meta.get("Başlangıç Tarihi") or ""))
        apply_attendance_calendar(attendance, term_start=parsed.date() if parsed else None)

    def sync_all_courses(
        self,
        include_files: bool = True,
        file_max_depth: int = 3,
        course_limit: int | None = None,
        include_assignment_details: bool = False,
        include_past_terms: Annotated[bool, Field(description=(
            "Also reread past or archived courses (old internship classes, for example). By default a "
            "course is skipped when its stored class info names an older term than the newest tracked "
            "course, or, when OBS can be read, when neither its CRN nor its code is registered this term."
        ))] = False,
    ) -> dict[str, Any]:
        return self._sync_courses(
            include_files=include_files, file_max_depth=file_max_depth, course_limit=course_limit,
            include_assignment_details=include_assignment_details, include_past_terms=include_past_terms,
        )

    def _sync_courses(self, **options: Any) -> dict[str, Any]:
        with _TRACKING_LOCK:
            return self._sync_courses_locked(**options)

    def _sync_courses_locked(
        self,
        *,
        scopes: Collection[str] | None = None,
        include_files: bool = True,
        file_max_depth: int = 3,
        course_limit: int | None = None,
        include_assignment_details: bool = False,
        include_past_terms: bool = False,
    ) -> dict[str, Any]:
        """Read the courses and store what changed; ``scopes`` limits it to a quick sync."""
        enrollment = self.list_courses(refresh=True)
        courses = enrollment["courses"]
        observed_enrollment = dict(enrollment.get("enrollment_coverage") or coverage("unknown", "missing_coverage"))
        if enrollment.get("parse_warning") and observed_enrollment["status"] == "complete":
            observed_enrollment = coverage("unknown", enrollment["parse_warning"])
        current_course_urls = {course["url"] for course in courses}
        if course_limit is not None:
            courses = courses[: max(1, min(course_limit, len(courses)))]

        synced_at = utc_now_iso()
        state = self._load_tracking_state_document()
        baseline = not bool(state["courses"])
        updates: list[dict[str, Any]] = []
        course_results: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        # Known from the class info stored by an earlier sync; a course read for
        # the first time is always read.
        past_terms = {} if include_past_terms else past_term_courses(state)
        # Known before any class is read: OBS lists this term's registered
        # courses, so a past class is skipped from the first sync on.
        registered = None if include_past_terms else self._registered_rows_for_sync()
        not_registered = unregistered_courses(enrollment["courses"], registered)
        skipped_courses = {
            url: entry for url, entry in (state.get("skipped_courses") or {}).items() if url in current_course_urls
        }
        skipped_past: list[dict[str, Any]] = []
        previous_enrollment = state.get("enrollment_coverage") or coverage("unknown", "legacy_or_missing_coverage")
        enrollment_complete = observed_enrollment["status"] == "complete"
        if not enrollment_complete:
            errors.append({"scope": "enrollment", "error": observed_enrollment.get("reason") or observed_enrollment["status"]})
        if enrollment_complete:
            observed_enrollment["baseline_complete"] = True
            observed_enrollment["last_complete_at"] = synced_at
        elif has_complete_baseline(previous_enrollment):
            observed_enrollment["baseline_complete"] = True
            observed_enrollment["last_complete_at"] = previous_enrollment.get("last_complete_at") or state.get("last_sync_at")

        def is_skipped(course: dict[str, Any]) -> bool:
            url = course["url"]
            return (url in past_terms and url in state["courses"]) or url in not_registered

        def read(course: dict[str, Any], wanted: Collection[str] | None) -> dict[str, Any]:
            return self._collect_course_snapshot(
                course,
                include_files=include_files,
                file_max_depth=file_max_depth,
                include_assignment_details=include_assignment_details,
                scopes=wanted,
            )

        def wanted_scopes(course: dict[str, Any]) -> Collection[str] | None:
            known = (state["courses"].get(course["url"]) or {}).get("snapshot") or {}
            if scopes is None or has_complete_baseline(scope_observation(known, "info")):
                return scopes
            # The class info names the term, which tells a past course apart. Read once.
            return {*scopes, "info"}

        from .interaction import progress_steps

        steps = progress_steps(len(courses))
        outcomes: dict[str, dict[str, Any] | Exception] = {}
        with ThreadPoolExecutor(max_workers=MAX_PARALLEL_READS, thread_name_prefix="ninova-sync") as pool:
            reads = {
                course["url"]: pool.submit(contextvars.copy_context().run, read, course, wanted_scopes(course))
                for course in courses if not is_skipped(course)
            }
            # Results are taken, and progress is reported, here and in course order.
            for course in courses:
                steps.advance(
                    f"Ders eşitleniyor ({steps.done + 1}/{len(courses)}): "
                    f"{course.get('code') or course.get('title') or 'ders'}"
                )
                if course["url"] in reads:
                    try:
                        outcomes[course["url"]] = reads[course["url"]].result()
                    except Exception as exc:
                        outcomes[course["url"]] = exc

        for course in courses:
            stored = course["url"] in state["courses"]
            if is_skipped(course):
                signal = "stored_term" if course["url"] in past_terms and stored else "obs_registration"
                marker = {"term": past_terms.get(course["url"]), "at": synced_at, "signal": signal}
                if stored:
                    state["courses"][course["url"]]["past_term_skipped"] = marker
                else:
                    # Never read: kept apart, so it is not taken for a course missing from the snapshot.
                    skipped_courses[course["url"]] = {"course": course, **marker}
                skipped_past.append({**course_reference(course), "term": marker["term"], "signal": signal})
                continue
            skipped_courses.pop(course["url"], None)
            snapshot = outcomes[course["url"]]
            if isinstance(snapshot, Exception):
                errors.append({"course": course, "error": str(snapshot) or type(snapshot).__name__})
                continue

            previous_entry = state["courses"].get(course["url"])
            previous_snapshot = previous_entry.get("snapshot") if previous_entry else None
            errors.extend({"course": course, **error} for error in snapshot.get("errors", []))
            snapshot = merge_course_snapshot(previous_snapshot, snapshot)
            course_updates = diff_course_snapshots(
                course=course,
                previous_snapshot=None if baseline else previous_snapshot,
                current_snapshot=snapshot,
                detected_at=synced_at,
            )
            if previous_entry is None and not baseline and enrollment_complete and has_complete_baseline(previous_enrollment):
                course_updates.insert(
                    0,
                    {
                        "id": slugify(f"{course['url']}-course-added-{synced_at}")[:32],
                        "detected_at": synced_at,
                        "course": course,
                        "entity_type": "course",
                        "action": "added",
                        "entity_id": course["url"],
                        "summary": f"course:added:{course.get('code') or course.get('title') or course['url']}",
                        "before": None,
                        "after": course,
                    },
                )

            updates.extend(course_updates)
            state["courses"][course["url"]] = {
                "course": course,
                "synced_at": synced_at,
                "full_synced_at": synced_at if scopes is None else full_sync_time(previous_entry or {}),
                "snapshot": snapshot,
            }
            course_results.append(
                {
                    "course": course,
                    "update_count": len(course_updates),
                    "coverage": state["courses"][course["url"]]["snapshot"]["coverage"],
                    "snapshot_complete": state["courses"][course["url"]]["snapshot"]["snapshot_complete"],
                }
            )

        steps.finish("Dersler okundu, değişiklikler kaydediliyor")
        removed_course_urls = (
            set(state["courses"]) - current_course_urls
            if enrollment_complete and has_complete_baseline(previous_enrollment) else set()
        )
        for removed_url in sorted(removed_course_urls):
            removed_entry = state["courses"].pop(removed_url)
            if baseline:
                continue
            updates.append(
                {
                    "id": slugify(f"{removed_url}-course-removed-{synced_at}")[:32],
                    "detected_at": synced_at,
                    "course": removed_entry["course"],
                    "entity_type": "course",
                    "action": "removed",
                    "entity_id": removed_url,
                    "summary": f"course:removed:{removed_entry['course'].get('code') or removed_entry['course'].get('title') or removed_url}",
                    "before": removed_entry["course"],
                    "after": None,
                }
            )

        # When not one course could be read, the stored data is as old as before.
        if course_results or not outcomes:
            state["last_full_sync_at"] = synced_at if scopes is None else full_sync_time(state, "last_sync_at")
            state["last_sync_at"] = synced_at
        state["version"] = TRACKING_STATE_VERSION
        state["enrollment_coverage"] = observed_enrollment
        state["skipped_courses"] = skipped_courses
        state["updates"] = merge_updates(state["updates"], updates)
        self._save_tracking_state_document(state)

        result: dict[str, Any] = {
            "synced_at": synced_at,
            "baseline_created": baseline,
            "course_count": len(course_results),
            "update_count": len(updates),
            "change_summary": summarize_updates(updates),
            "courses": course_results,
            "updates": updates[:100],
            "errors": errors,
            "enrollment_coverage": observed_enrollment,
            "tracking_state_path": str(self.tracking_state_path),
        }
        if skipped_past:
            result["skipped_past_term_courses"] = skipped_past
        if not include_past_terms:
            result["obs_registration_check"] = "used" if registered else "unavailable"
        # What was just read becomes searchable (search_content). No request is made for it.
        indexer = getattr(self, "_index_tracking_state", None)
        indexed = indexer(state) if indexer is not None else None
        if indexed is not None:
            result["search_index"] = indexed
        return result

    def get_updates(
        self,
        limit: int = 30,
        course: str | int | None = None,
        entity_type: str | None = None,
        summary: Annotated[bool, Field(description=(
            "Return change_summary (headline and short Turkish lines grouped by course) instead of the raw updates list."
        ))] = False,
        since: Annotated[str | None, Field(description=(
            "Only changes detected at or after this ISO date or date-time, e.g. 2026-10-05 or 2026-10-05T08:00:00+03:00."
        ))] = None,
    ) -> dict[str, Any]:
        state = self._load_tracking_state_document()
        try:
            updates = filter_since(state["updates"], since)
        except ValueError as exc:
            raise NinovaError(str(exc)) from exc

        if course is not None:
            resolved = self._resolve_course(course)
            updates = [item for item in updates if item["course"]["url"] == resolved["url"]]

        if entity_type is not None:
            target = normalize_lookup_text(entity_type)
            updates = [
                item
                for item in updates
                if normalize_lookup_text(item.get("entity_type")) == target
            ]

        total = len(updates)
        matching = updates
        updates = updates[: max(1, min(limit, 500))]
        # A quick sync does not look at the message board, the class info and so on.
        quick = entity_type is not None and any(
            normalize_lookup_text(name) == normalize_lookup_text(entity_type) and scope in QUICK_SYNC_SCOPES
            for name, scope in ENTITY_SCOPES.items()
        )
        freshness = snapshot_freshness(state, max_age_seconds=tracking_max_age_seconds(), full=not quick)
        result: dict[str, Any] = {
            "status": freshness["status"],
            "stale": freshness["stale"],
            "snapshot_age_hours": freshness["snapshot_age_hours"],
            "stale_after_hours": freshness["stale_after_hours"],
            "last_sync_at": state["last_sync_at"],
            "last_full_sync_at": full_sync_time(state, "last_sync_at"),
            "count": len(updates),
            "total_count": total,
            "updates": [short_update(item) for item in updates],
        }
        if summary:
            # The summary is bounded by itself, so it covers every matching change.
            del result["updates"]
            result["count"] = total
            result["change_summary"] = summarize_updates(matching, since)
        if freshness["stale_courses"]:
            result["stale_courses"] = freshness["stale_courses"]
        if freshness["status"] == "no_snapshot":
            result["message"] = (
                "No sync has been stored yet, so there is no change history. "
                "Call sync_all_courses first; an empty list here is not an answer."
            )
        elif freshness["stale"]:
            result["message"] = (
                "The last sync that read everything is older than the staleness limit (see "
                "snapshot_age_hours, last_full_sync_at and stale_courses). Announcements, assignments, "
                "grades and files may be newer (last_sync_at); nothing after that is listed. "
                "Call sync_all_courses to detect newer changes; do not report these as recent."
            )
        return result

    def get_upcoming_deadlines(
        self,
        days: int = 14,
        refresh: bool = False,
        include_past_terms: Annotated[bool, Field(description=(
            "Also list deadlines of courses of an older term than the newest tracked course. "
            "They are left out by default."
        ))] = False,
    ) -> dict[str, Any]:
        max_age = quick_sync_max_age_seconds()
        state = self._load_tracking_state_document()
        freshness = snapshot_freshness(state, max_age_seconds=max_age)
        course_set = self._tracked_course_set_check(state)
        if refresh:
            reason: str | None = "requested"
        elif freshness["status"] == "no_snapshot":
            reason = "no_snapshot"
        elif freshness["stale"]:
            reason = "stale_snapshot"
        elif course_set.get("differs"):
            reason = "course_list_changed"
        else:
            reason = None

        refresh_info: dict[str, Any] | None = None
        if reason is not None:
            refresh_info = {"attempted": False, "reason": reason, "ok": False}
            if not refresh and self._auto_refresh_is_cooling():
                refresh_info["skipped"] = "recent_automatic_refresh"
                refresh_info["retry_after_seconds"] = AUTO_REFRESH_COOLDOWN_SECONDS
                if self._tracking_refresh_error:
                    refresh_info["error"] = self._tracking_refresh_error
            else:
                refresh_info["attempted"] = True
                self._tracking_auto_refresh_at = time.monotonic()
                unread: list[dict[str, Any]] = []
                try:
                    synced = self._sync_courses(scopes=QUICK_SYNC_SCOPES, include_past_terms=include_past_terms)
                except Exception as exc:
                    refresh_info["error"] = str(exc) or type(exc).__name__
                else:
                    # A course that could not be read at all has an error without a scope.
                    unread = [error for error in synced["errors"] if "scope" not in error]
                    refresh_info["ok"] = bool(synced["course_count"]) or not unread
                    refresh_info["full_sync"] = False
                    refresh_info["course_count"] = synced["course_count"]
                    refresh_info["error_count"] = len(synced["errors"])
                    if not refresh_info["ok"]:
                        refresh_info["error"] = unread[0]["error"]
                self._tracking_refresh_error = refresh_info.get("error")
                state = self._load_tracking_state_document()
                freshness = snapshot_freshness(state, max_age_seconds=max_age)
                course_set = self._tracked_course_set_check(state)
                if refresh_info.get("ok") and course_set.get("checked"):
                    # A course the fresh, complete course list no longer has (a past
                    # term) stays in the state until a second complete sync confirms
                    # it is gone. It was not read just now, but that does not make
                    # the snapshot of the current courses stale.
                    retained = {course.get("url") for course in course_set["not_in_course_list"]}
                    freshness["stale_courses"] = [
                        course for course in freshness["stale_courses"] if course.get("url") not in retained
                    ]
                    freshness["stale"] = freshness["snapshot_stale"] or bool(freshness["stale_courses"])
                    freshness["status"] = "stale_snapshot" if freshness["stale"] else "ok"
                    course_set["differs"] = bool(course_set["missing_from_snapshot"])
                if refresh_info["ok"] and not unread and not freshness["stale"] and not course_set.get("differs"):
                    self._tracking_auto_refresh_at = None
        return self._deadline_report(
            days=days, include_past_terms=include_past_terms, state=state, freshness=freshness,
            course_set=course_set, refresh_info=refresh_info,
        )

    # Set by a refresh; class attributes because some callers build the app without __init__.
    _tracking_auto_refresh_at: float | None = None
    _tracking_refresh_error: str | None = None

    def _auto_refresh_is_cooling(self) -> bool:
        last_attempt = self._tracking_auto_refresh_at
        return last_attempt is not None and time.monotonic() - last_attempt < AUTO_REFRESH_COOLDOWN_SECONDS

    def _stored_deadlines(self, days: int, include_past_terms: bool, error: str) -> dict[str, Any]:
        """The deadlines already stored, without a request, for a refresh that did not finish."""
        state = self._load_tracking_state_document()
        return self._deadline_report(
            days=days, include_past_terms=include_past_terms, state=state,
            freshness=snapshot_freshness(state, max_age_seconds=quick_sync_max_age_seconds()),
            course_set=self._tracked_course_set_check(state),
            refresh_info={"attempted": True, "reason": "requested", "ok": False, "error": error},
        )

    def _deadline_report(
        self,
        *,
        days: int,
        include_past_terms: bool,
        state: dict[str, Any],
        freshness: dict[str, Any],
        course_set: dict[str, Any],
        refresh_info: dict[str, Any] | None,
    ) -> dict[str, Any]:
        deadline_items: list[dict[str, Any]] = []
        incomplete_courses: list[dict[str, Any]] = []
        now = datetime.now(tz=UTC)
        upper_bound = now.timestamp() + max(1, min(days, 180)) * 86400
        past_terms = {} if include_past_terms else {
            **past_term_courses(state),
            **{
                url: None for url, entry in state["courses"].items()
                if (entry.get("past_term_skipped") or {}).get("signal") == "obs_registration"
            },
        }

        for course_url, course_entry in state["courses"].items():
            if course_url in past_terms:
                continue
            course = course_entry["course"]
            assignments = course_entry["snapshot"]["overview"]["assignments"]
            observed = scope_observation(course_entry["snapshot"], "assignments")
            if observed.get("status") != "complete":
                incomplete_courses.append({
                    **course_reference(course),
                    "assignments_status": observed.get("status"),
                    "reason": observed.get("reason"),
                    "last_complete_at": observed.get("last_complete_at"),
                })
            for assignment in assignments:
                submission_end_iso = assignment.get("submission_end_iso") or ninova_datetime_iso(
                    assignment.get("submission_end")
                )
                if submission_end_iso is None:
                    continue
                due_at = datetime.fromisoformat(submission_end_iso).astimezone(UTC)
                if due_at.timestamp() < now.timestamp() or due_at.timestamp() > upper_bound:
                    continue
                extensions = accepted_extensions(assignment)
                requested_file_count = assignment.get("requested_file_count") or 0
                uploaded_file_count = assignment.get("uploaded_file_count") or 0
                deadline_items.append(
                    {
                        "course": course,
                        "title": assignment.get("title"),
                        "url": assignment.get("url"),
                        "submission_end": assignment.get("submission_end"),
                        "submission_end_iso": submission_end_iso,
                        "requested_file_count": requested_file_count,
                        "uploaded_file_count": uploaded_file_count,
                        "is_fully_uploaded": requested_file_count <= uploaded_file_count,
                        **({"accepted_extensions": extensions} if extensions else {}),
                    }
                )

        deadline_items.sort(key=lambda item: item["submission_end_iso"])
        enrollment_status = (state.get("enrollment_coverage") or {}).get("status") or "unknown"
        course_set_differs = bool(course_set.pop("differs", False))
        refresh_failed = refresh_info is not None and not refresh_info["ok"]
        problems: list[str] = []
        if freshness["status"] == "no_snapshot":
            status = "no_snapshot"
            problems.append("No snapshot of the courses could be stored.")
        elif freshness["stale"] or course_set_differs or refresh_failed:
            status = "stale_snapshot"
            if freshness["snapshot_stale"] or refresh_failed:
                problems.append(f"The snapshot is {freshness['snapshot_age_hours']} hours old and was not refreshed.")
            if freshness["stale_courses"]:
                problems.append(
                    f"{len(freshness['stale_courses'])} course(s) were not read by the last sync (stale_courses)."
                )
            if course_set_differs:
                problems.append("The snapshot covers other courses than the current course list (course_set_check).")
        elif incomplete_courses or enrollment_status != "complete":
            status = "incomplete_snapshot"
            if incomplete_courses:
                problems.append(
                    f"The assignment list of {len(incomplete_courses)} course(s) was not read completely "
                    "(incomplete_courses)."
                )
            if enrollment_status != "complete":
                problems.append("The course list of the last sync could not be verified as complete.")
        else:
            status = "ok"

        result: dict[str, Any] = {
            "status": status,
            "stale": status in {"no_snapshot", "stale_snapshot"},
            "snapshot_age_hours": freshness["snapshot_age_hours"],
            "stale_after_hours": round(tracking_max_age_seconds() / 3600, 2),
            "refresh_after_hours": freshness["stale_after_hours"],
            "last_sync_at": state["last_sync_at"],
            "refreshed": bool(refresh_info and refresh_info["ok"]),
            "days": max(1, min(days, 180)),
            "count": len(deadline_items),
            "deadlines": deadline_items,
            "courses_covered": [
                {**course_reference(entry["course"]), "synced_at": entry.get("synced_at")}
                for entry in state["courses"].values()
            ],
            "enrollment_coverage": enrollment_status,
            "course_set_check": course_set,
        }
        if past_terms:
            result["excluded_past_term_courses"] = [
                {**course_reference(state["courses"][url]["course"]), "term": term}
                for url, term in past_terms.items() if url in state["courses"]
            ]
        if refresh_info is not None:
            result["refresh"] = refresh_info
        if freshness["stale_courses"]:
            result["stale_courses"] = freshness["stale_courses"]
        if incomplete_courses:
            result["incomplete_courses"] = incomplete_courses
        if status != "ok":
            if refresh_info and refresh_info.get("error"):
                problems.append(f"The refresh failed: {refresh_info['error']}")
            result["message"] = (
                " ".join(problems)
                + " This list may miss deadlines: an empty or short list is NOT a statement that nothing is due."
                + " Call again with refresh=true, or tell the user the deadlines could not be verified."
            )
        return result

    def get_digest(
        self,
        since: Annotated[str | None, Field(description=(
            "ISO date or date-time from which recent mail and announcements are listed. Defaults to the "
            "previous digest, or seven days ago. Changes are always counted from the previous digest."
        ))] = None,
        days: int = 14,
        refresh: bool = False,
        include_mail: bool = True,
        include_past_terms: bool = False,
    ) -> dict[str, Any]:
        from .digest import build_digest

        return build_digest(
            self, since=since, days=days, refresh=refresh,
            include_mail=include_mail, include_past_terms=include_past_terms,
        )

    def _read_assignment_details(self, urls: Iterable[str]) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
        """Read assignments' own pages, one request each, and keep them in the tracking state.

        Returns the details and the errors by URL. A later sync keeps what is
        stored, so an assignment needs this once, and again only when it was edited.
        """
        def read(url: str) -> dict[str, Any]:
            html, response = self.client.get_html(url)
            detail = extract_assignment_detail(html, response.url, base_url=self.client.base_url)
            if not (detail.get("description") or detail.get("required_files") or detail.get("submission_end")):
                raise NinovaError("assignment_page_not_recognized")
            # An empty key would look like a change to the next sync, which has no such key.
            # required_files is always kept: it says that the page was read.
            return {
                "required_files": detail.get("required_files") or [],
                **{key: detail[key] for key in ASSIGNMENT_DETAIL_KEYS if detail.get(key)},
            }

        details: dict[str, dict[str, Any]] = {}
        errors: dict[str, str] = {}
        with ThreadPoolExecutor(max_workers=MAX_PARALLEL_READS, thread_name_prefix="ninova-detail") as pool:
            reads = {url: pool.submit(contextvars.copy_context().run, read, url) for url in urls}
            for url, future in reads.items():
                try:
                    details[url] = future.result()
                except Exception as exc:
                    errors[url] = str(exc) or type(exc).__name__
        if details:
            with _TRACKING_LOCK:
                state = self._load_tracking_state_document()
                for entry in state["courses"].values():
                    for item in entry["snapshot"]["overview"]["assignments"]:
                        item.update(details.get(item.get("url"), {}))
                self._save_tracking_state_document(state)
        return details, errors

    def _tracked_course_set_check(self, state: dict[str, Any]) -> dict[str, Any]:
        """Compare the tracked courses with the cached course list, without a request.

        The tracking state does not record a term, so a snapshot of last term's
        courses is only detectable against a course list. The in-memory one is
        used when it is there; nothing is fetched for this check.
        """
        cache = getattr(self, "_course_cache", None)
        cached = cache.get(COURSES_CACHE_KEY) if cache is not None else None
        if cached is None:
            return {"checked": False, "reason": "course_list_not_cached"}
        current = {course["url"]: course for course in cached}
        tracked = {url: entry.get("course") or {"url": url} for url, entry in state["courses"].items()}
        skipped = set(state.get("skipped_courses") or {})
        missing = [
            course_reference(course) for url, course in current.items() if url not in tracked and url not in skipped
        ]
        extra = [course_reference(course) for url, course in tracked.items() if url not in current]
        return {
            "checked": True,
            "source": "cached_course_list",
            "missing_from_snapshot": missing,
            "not_in_course_list": extra,
            "differs": bool(missing or extra),
        }

    def _registered_rows_for_sync(self) -> list[dict[str, Any]] | None:
        """This term's registered OBS courses, or ``None`` when OBS cannot be read.

        Uses the course lookup's reader, which never starts a login of its own.
        """
        reader = getattr(self, "_registered_rows_for_course_lookup", None)
        if reader is None:
            return None
        try:
            return reader()
        except Exception:
            return None

    def _load_tracking_state_document(self) -> dict[str, Any]:
        return load_tracking_state(self.tracking_state_path)

    def _save_tracking_state_document(self, state: dict[str, Any]) -> None:
        save_tracking_state(self.tracking_state_path, state)

    def _collect_course_snapshot(
        self,
        course: dict[str, Any],
        *,
        include_files: bool,
        file_max_depth: int,
        include_assignment_details: bool = False,
        scopes: Collection[str] | None = None,
    ) -> dict[str, Any]:
        """Read a course; with ``scopes``, only those, and the rest is marked ``NOT_SELECTED``."""
        errors: list[dict[str, str]] = []
        observations: dict[str, dict[str, Any]] = {}

        sections: list[dict[str, Any]] = []
        if scopes is None or "sections" in scopes:
            course_html, course_response = self.client.get_html(course["url"])
            sections = extract_course_sections(course_html, course_response.url, base_url=self.client.base_url)
            observations["sections"] = coverage("complete") if sections else coverage("unknown", "course_sections_not_recognized")
            if not sections:
                errors.append({"scope": "sections", "path": course["url"], "error": "course_sections_not_recognized"})
        else:
            observations["sections"] = coverage("skipped", NOT_SELECTED)

        info = self._safe_extract_course_payload(
            course["url"] + "/SinifBilgileri",
            extractor=extract_course_info,
            default={
                "url": course["url"] + "/SinifBilgileri",
                "title": None,
                "headings": [],
                "identity": {},
                "class_meta": {},
                "weekly_schedule": [],
                "course_details": {},
                "weekly_plan": [],
            },
            errors=errors,
            error_scope="info",
            observations=observations,
            scopes=scopes,
        )

        announcements = self._safe_extract_course_payload(
            course["url"] + "/Duyurular",
            extractor=lambda html, url, base_url: {
                "announcements": extract_announcements_list(html, url, base_url=base_url)
            },
            default={"announcements": []},
            errors=errors,
            error_scope="announcements",
            observations=observations,
            scopes=scopes,
        )["announcements"][:200]
        for item in announcements:
            item["published_at_iso"] = ninova_datetime_iso(item.get("published_at"))

        assignments = self._safe_extract_course_payload(
            course["url"] + "/Odevler",
            extractor=lambda html, url, base_url: {
                "assignments": extract_assignments_list(html, url, base_url=base_url)
            },
            default={"assignments": []},
            errors=errors,
            error_scope="assignments",
            observations=observations,
            scopes=scopes,
        )["assignments"][:200]
        if include_assignment_details:
            detailed = []
            for item in assignments:
                try:
                    detailed.append(self._merge_assignment_detail(item))
                except Exception as exc:
                    detailed.append(item)
                    observations["assignments"] = coverage("partial", "assignment_detail_failed")
                    errors.append({"scope": "assignments", "path": item.get("url") or course["url"], "error": str(exc)})
            assignments = detailed
        observations["assignments"]["details_included"] = include_assignment_details
        for item in assignments:
            item["submission_start_iso"] = ninova_datetime_iso(item.get("submission_start"))
            item["submission_end_iso"] = ninova_datetime_iso(item.get("submission_end"))

        files: dict[str, list[dict[str, Any]]] = {"class_files": [], "lesson_files": []}
        for scope, path in (("class_files", "/SinifDosyalari"), ("lesson_files", "/DersDosyalari")):
            if scopes is not None and scope not in scopes:
                observations[scope] = coverage("skipped", NOT_SELECTED)
                continue
            observations[scope] = coverage("skipped", "include_files_false")
            if not include_files:
                continue
            try:
                listing = self._walk_file_directory(course["url"] + path, recursive=True, max_depth=file_max_depth, scope=scope)
                files[scope] = listing["entries"]
                observations[scope] = listing["coverage"]
                errors.extend({"scope": scope, **error} for error in listing.get("errors", []))
            except Exception as exc:
                observations[scope] = coverage("failed", "file_listing_failed")
                errors.append({"scope": scope, "path": course["url"] + path, "error": str(exc)})

        grades = self._safe_extract_course_payload(
            course["url"] + "/Notlar",
            extractor=extract_gradebook,
            default={"url": course["url"] + "/Notlar", "student_name": None, "weighted_average": None, "count": 0, "grades": []},
            errors=errors,
            error_scope="grades",
            observations=observations,
            scopes=scopes,
        )

        message_board = self._safe_extract_course_payload(
            course["url"] + "/MesajPanosu",
            extractor=extract_message_board,
            default={"url": course["url"] + "/MesajPanosu", "count": 0, "topics": []},
            errors=errors,
            error_scope="message_board",
            observations=observations,
            scopes=scopes,
        )

        attendance = self._safe_extract_course_payload(
            course["url"] + "/Yoklama",
            extractor=extract_attendance,
            default={
                "url": course["url"] + "/Yoklama",
                "student_name": None,
                "headers": [],
                "count": 0,
                "weeks": [],
                "total_present_marks": 0,
                "total_absent_marks": 0,
            },
            errors=errors,
            error_scope="attendance",
            observations=observations,
            scopes=scopes,
        )

        remote_learning = self._safe_extract_course_payload(
            course["url"] + "/UzaktanEgitim",
            extractor=extract_remote_learning,
            default={
                "url": course["url"] + "/UzaktanEgitim",
                "active_count": 0,
                "past_count": 0,
                "active_sessions": [],
                "past_sessions": [],
            },
            errors=errors,
            error_scope="remote_learning",
            observations=observations,
            scopes=scopes,
        )

        if scopes is not None and all(observations[scope]["status"] == "failed" for scope in scopes):
            # A full read of an unreachable course already failed on its front page.
            raise NinovaError(errors[0]["error"] if errors else "course_not_read")

        return {
            "course": course,
            "captured_at": utc_now_iso(),
            "overview": {
                "sections": sections,
                "info": info,
                "announcements": announcements,
                "assignments": assignments,
                "class_files": files["class_files"],
                "lesson_files": files["lesson_files"],
                "grades": grades,
                "message_board": message_board,
                "attendance": attendance,
                "remote_learning": remote_learning,
            },
            "errors": errors,
            "coverage": observations,
            "snapshot_complete": all(item["status"] == "complete" for item in observations.values()),
        }

    def _safe_extract_course_payload(
        self,
        path: str,
        *,
        extractor: Callable[[str, str, str], dict[str, Any]],
        default: dict[str, Any],
        errors: list[dict[str, str]],
        error_scope: str,
        observations: dict[str, dict[str, Any]],
        scopes: Collection[str] | None = None,
    ) -> dict[str, Any]:
        if scopes is not None and error_scope not in scopes:
            observations[error_scope] = coverage("skipped", NOT_SELECTED)
            return default
        try:
            html, response = self.client.get_html(path)
            payload = extractor(html, response.url, self.client.base_url)
            observation = scope_coverage(html, response.url, path, error_scope, payload)
            observations[error_scope] = observation
            if observation["status"] != "complete":
                errors.append({"scope": error_scope, "path": path, "error": observation.get("reason") or observation["status"]})
            return payload
        except Exception as exc:
            errors.append({"scope": error_scope, "path": path, "error": str(exc)})
            observations[error_scope] = coverage("failed", "fetch_or_parse_failed")
            return default
