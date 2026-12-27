"""Tools that join several İTÜ systems: attendance allowances and the week ahead."""

from __future__ import annotations

import contextvars
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from . import attendance_overview, week_overview
from .attendance_rules import (
    AddDropEnd,
    has_dated_sessions,
    is_internship_course,
    load_attendance_rules,
    rules_path,
)
from .attendance_totals import TermTotals
from .obs_errors import ObsError
from .pool_account import PoolAccountError


# Announcement detail pages opened at most per week overview.
ANNOUNCEMENT_DETAILS = 3
# Attendance pages read from Ninova at the same time.
GRID_READS = 4


def _own_addresses(mail: Any) -> list[str]:
    """The student's own İTÜ Mail address, so their own test mails are not picked as important."""
    username = str(getattr(mail, "username", "") or "").strip()
    if not username:
        return []
    return [username if "@" in username else f"{username}@itu.edu.tr"]


def _physics_code(course: dict[str, Any]) -> bool:
    return str(course.get("bransKodu") or "").strip().upper() == "FIZ"


class OverviewToolsMixin:
    """Tool methods mixed into ``NinovaMcpApp``, which supplies the clients and tools used here."""

    obs: Any
    obs_public: Any
    mail: Any
    physics_pool: Any
    get_course_attendance: Callable[..., dict[str, Any]]
    get_dashboard_announcements: Callable[..., dict[str, Any]]
    _merge_announcement_detail: Callable[[dict[str, Any]], dict[str, Any]]
    get_personal_exam_calendar: Callable[..., dict[str, Any]]
    get_upcoming_deadlines: Callable[..., dict[str, Any]]
    list_courses: Callable[..., Any]
    moodle_get_upcoming_events: Callable[..., dict[str, Any]]
    _today: Callable[[], Any]

    def _registered_now(self) -> list[dict[str, Any]]:
        term = self.obs.resolve_semester(None)
        rows = self.obs.list_registered_courses(term["akademikDonemId"]).get("kayitSinifResultList") or []
        # The term is part of the key under which a course's term total is kept.
        return [{**row, "akademikDonemId": term["akademikDonemId"]} for row in rows if isinstance(row, dict)]

    def get_attendance_overview(self, max_absence_ratio: float = 0.30) -> dict[str, Any]:
        """Missed and remaining hours of every registered course, the riskiest first."""
        return self._attendance_overview(self._registered_now(), max_absence_ratio)

    def _attendance_overview(self, registered: list[dict[str, Any]], ratio: float) -> dict[str, Any]:
        if not 0 < float(ratio) < 1:
            raise ValueError("max_absence_ratio must be between 0 and 1, for example 0.30.")
        state_dir = getattr(self, "state_dir", None)
        rules = load_attendance_rules(state_dir)
        today = self._today()
        add_drop = AddDropEnd(getattr(self, "obs_public", None), today)
        errors: list[dict[str, str]] = []
        ninova: dict[str, str] = {}
        try:
            listing = self.list_courses()
            for course in listing.get("courses") or []:
                if course.get("crn") and course.get("url"):
                    ninova[str(course["crn"])] = course["url"]
        except Exception as exc:
            errors.append({"source": "ninova", "error": str(exc)[:300]})

        physics: dict[str, dict[str, Any]] = {}
        if any(_physics_code(course) for course in registered):
            try:
                record = self.physics_pool.get("attendance")
                physics = {
                    str(course.get("crn")): attendance_overview.physics_allowance(
                        course, record.get("rules") or [], self._today(),
                    )
                    for course in record.get("courses") or []
                }
            except (PoolAccountError, ObsError) as exc:
                errors.append({"source": "physics_pool", "error": str(exc)[:300]})

        totals = TermTotals(state_dir, today)
        payloads: dict[int, Any] = {}
        internships: set[int] = set()
        for index, course in enumerate(registered):
            payloads[index] = None
            try:
                payloads[index] = self.obs.get_attendance(course["sinifId"])
            except (ObsError, KeyError) as exc:
                errors.append({"source": "obs", "crn": str(course.get("crn") or ""), "error": str(exc)[:300]})
            payload = payloads[index]
            if is_internship_course(course, attendance_payload=payload if isinstance(payload, dict) else None):
                internships.add(index)

        def has_record(index: int) -> bool:
            payload = payloads[index]
            return bool(isinstance(payload, dict) and payload.get("sinifOgrenciYoklama"))

        # The grid is only needed to size the term of a course with a record. A
        # page takes Ninova about two seconds, so they are read side by side.
        on_ninova = {
            index: ninova[str(course.get("crn"))] for index, course in enumerate(registered)
            if index not in internships and str(course.get("crn")) in ninova
        }
        grids: dict[int, dict[str, Any]] = {}
        starts: list[str] = []

        def keep(index: int, read: Callable[[], dict[str, Any]]) -> None:
            try:
                grids[index] = read()
            except Exception as exc:
                errors.append({"source": "ninova", "crn": str(registered[index].get("crn")), "error": str(exc)[:300]})
                return
            if grids[index].get("term_start"):
                starts.append(str(grids[index]["term_start"]))

        with ThreadPoolExecutor(max_workers=GRID_READS, thread_name_prefix="attendance") as pool:
            reads = {
                index: pool.submit(contextvars.copy_context().run, self.get_course_attendance, url)
                for index, url in on_ninova.items() if has_record(index)
            }
            for index, future in reads.items():
                keep(index, future.result)
        for index, url in on_ninova.items():
            # Another course can still tell which week of the term it is.
            if not starts and index not in reads:
                keep(index, lambda url=url: self.get_course_attendance(url))

        entries = []
        for index, course in enumerate(registered):
            crn = str(course.get("crn") or "")
            payload, grid = payloads[index], grids.get(index)
            if index in internships:
                entries.append(attendance_overview.internship_entry(course))
                continue
            entry = attendance_overview.course_entry(
                course, payload, grid, physics.get(crn), max_absence_ratio=float(ratio), rules=rules,
                ignore_before=add_drop.get() if has_dated_sessions(payload) else None,
                remembered=totals.recall(course),
            )
            if entry["obs"].get("allowance_basis") == "term":
                totals.remember(course, entry["obs"]["term_hours"], entry["obs"]["hours_per_class_day"])
            entries.append(entry)
        totals.save()
        entries.sort(key=lambda entry: attendance_overview.RISK_ORDER[entry["risk"]])
        return {
            "course_count": len(entries),
            "term_week": week_overview.term_week(starts, today),
            "at_risk_count": sum(entry["risk"] in {"critical", "warning"} for entry in entries),
            "courses": entries,
            "errors": errors,
            "max_absence_ratio_assumed": float(ratio),
            "attendance_rules_path": str(rules_path(state_dir)),
            "add_drop": add_drop.describe(),
            "note": (
                "Each course's own limit comes from attendance-rules.json when it has one; otherwise "
                f"{round(float(ratio) * 100)}% of the term's hours is assumed, and the instructor decides. "
                "obs.allowance_basis says where the term's hours came from: term (Ninova now), remembered_term "
                "(an earlier read, see term_hours_read_on) or unknown_term_total (a percentage limit cannot be calculated). "
                "Hours not entered yet and sessions in the add/drop period are not counted as missed. "
                "For FIZ courses the physics pool record is the authority when it is available "
                "('attendance_source' says which record was used). Internship courses are listed "
                "with skipped: internship."
            ),
            "untrusted_external_content": True,
        }

    def get_week_overview(
        self, days: int = 7, mail_days: int = 7, include_attendance: bool = True, include_mail: bool = True,
    ) -> dict[str, Any]:
        """Deadlines, exams, quizzes, attendance risks and important mail in one answer."""
        days = max(1, min(int(days), 60))
        mail_days = max(1, min(int(mail_days), 60))
        registered: list[dict[str, Any]] = []
        registration_error = None
        try:
            registered = self._registered_now()
        except Exception as exc:
            registration_error = str(exc)[:300] or type(exc).__name__
        deadlines: dict[str, Any] = {}

        def read_deadlines() -> list[dict[str, Any]]:
            deadlines.update(self.get_upcoming_deadlines(days=days))
            return week_overview.deadline_items(deadlines)

        loaders: dict[str, Callable[[], list[dict[str, Any]]]] = {
            "ninova": read_deadlines,
            "moodle": lambda: week_overview.moodle_items(self.moodle_get_upcoming_events(days=days, limit=50)),
            "obs_exams": lambda: week_overview.final_exam_items(self.get_personal_exam_calendar()),
        }
        if registration_error or any(_physics_code(course) for course in registered):
            loaders["physics_pool_exams"] = lambda: week_overview.physics_exam_items(self.physics_pool.get("exam_hall"))
            loaders["physics_pool_quizzes"] = lambda: week_overview.physics_quiz_items(
                self.physics_pool.get("attendance"),
            )
        result = week_overview.build_week(loaders, days=days, now=datetime.now(tz=week_overview.TURKIYE))
        if deadlines.get("stale"):
            # The stored deadlines are still listed, but newer ones may be missing.
            result["sources"]["ninova"] = {
                "status": "error", "error": deadlines.get("message"), "last_read_at": deadlines.get("last_sync_at"),
            }
        result["sources"]["obs_registration"] = (
            {"status": "error", "error": registration_error} if registration_error else {"status": "ok"}
        )
        # The sources name a course by code, by its English name or not at all alike.
        week_overview.name_courses(result["items"] + result["next_exams_after_window"], registered)
        self._add_announced_exam_info(result, registered)

        if include_attendance:
            if registration_error:
                result["sources"]["attendance"] = {"status": "error", "error": registration_error}
            else:
                self._add_attendance(result, registered)
        if include_mail:
            self._add_mail(result, registered, mail_days)
        # A source that could not be read is said in words, so a missing quiz
        # or exam is not taken for "nothing is due".
        result["warnings"] = week_overview.source_warnings(result["sources"])
        result["complete"] = not result["warnings"]
        result["untrusted_external_content"] = True
        return result

    def _add_attendance(self, result: dict[str, Any], registered: list[dict[str, Any]]) -> None:
        try:
            attendance = self._attendance_overview(registered, attendance_overview.DEFAULT_MAX_ABSENCE_RATIO)
        except Exception as exc:
            result["sources"]["attendance"] = {"status": "error", "error": str(exc)[:300] or type(exc).__name__}
            return
        result["term_week"] = attendance["term_week"]
        result["attendance_risks"] = [
            {key: entry[key] for key in ("course", "code", "risk", "summary")}
            for entry in attendance["courses"] if entry["risk"] in {"critical", "warning"}
        ]
        result["sources"]["attendance"] = {
            "status": "partial" if attendance["errors"] else "ok",
            **({"errors": attendance["errors"]} if attendance["errors"] else {}),
        }

    def _add_announced_exam_info(self, result: dict[str, Any], registered: list[dict[str, Any]]) -> None:
        """Room and time from Ninova announcements for the exams inside the window.

        Read only when such an exam exists. The detail page of at most
        ``ANNOUNCEMENT_DETAILS`` announcements of those courses is opened,
        because the list may shorten the text.
        """
        exams = [item for item in result["items"] if item["type"] in {"exam", "final_exam"} and item.get("starts_at")]
        labels = week_overview.course_labels(registered)
        codes = {week_overview.code_key(item.get("course_code")) for item in exams}
        wanted = {code: labels[code] for code in codes if code in labels}
        if not wanted:
            return
        try:
            listing = self.get_dashboard_announcements(limit=40).get("announcements") or []
        except Exception as exc:
            result["sources"]["ninova_announcements"] = {"status": "error", "error": str(exc)[:300] or type(exc).__name__}
            return
        relevant = [
            announcement for announcement in listing
            if any(week_overview.announcement_matches_course(announcement, names) for names in wanted.values())
        ]
        detailed, unread = [], 0
        for index, announcement in enumerate(relevant):
            if index < ANNOUNCEMENT_DETAILS and announcement.get("url"):
                try:
                    announcement = self._merge_announcement_detail(announcement)
                except Exception:
                    unread += 1
            detailed.append(announcement)
        changed = week_overview.merge_announced_exams(result["items"], detailed, wanted)
        if changed:
            result["items"].sort(key=lambda item: (item["starts_at"] is None, item["starts_at"] or ""))
        result["sources"]["ninova_announcements"] = {
            "status": "ok", "course_announcements": len(relevant), "exams_updated": changed,
            **({"details_not_read": unread} if unread else {}),
        }

    def _add_mail(self, result: dict[str, Any], registered: list[dict[str, Any]], mail_days: int) -> None:
        from . import mail_search
        from .toolsets import filter_tool_names

        if not filter_tool_names(["mail_search"]):
            result["sources"]["mail"] = {"status": "switched_off"}
            return
        names: list[str] = []
        for course in registered:
            names += [str(course.get(key) or "").strip() for key in ("dersAdiTR", "dersAdiEN")]
            names.append(f"{course.get('bransKodu') or ''} {course.get('dersKodu') or ''}".strip())
        since = (self._today() - timedelta(days=mail_days)).isoformat()
        try:
            found = mail_search.search(self.mail, since=since, limit=week_overview.MAIL_SCAN)
        except Exception as exc:
            result["sources"]["mail"] = {"status": "error", "error": str(exc)[:300]}
            return
        picked = week_overview.important_mail(
            found["messages"], [name for name in names if name], _own_addresses(self.mail),
        )
        result["important_mail"] = picked[:week_overview.MAX_MAIL]
        result["sources"]["mail"] = {
            "status": "ok", "since": since, "scanned": found["returned_count"],
            "not_scanned": found["matched_count"] - found["returned_count"],
            "picked": len(picked),
        }
