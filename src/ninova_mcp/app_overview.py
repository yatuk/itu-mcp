"""Tools that join several İTÜ systems: attendance allowances and the week ahead."""

from __future__ import annotations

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
from .obs_errors import ObsError
from .parsing import normalize_lookup_text
from .pool_account import PoolAccountError


def _physics_code(course: dict[str, Any]) -> bool:
    return str(course.get("bransKodu") or "").strip().upper() == "FIZ"


class OverviewToolsMixin:
    """Tool methods mixed into ``NinovaMcpApp``, which supplies the clients and tools used here."""

    obs: Any
    obs_public: Any
    mail: Any
    physics_pool: Any
    get_course_attendance: Callable[..., dict[str, Any]]
    get_personal_exam_calendar: Callable[..., dict[str, Any]]
    get_upcoming_deadlines: Callable[..., dict[str, Any]]
    list_courses: Callable[..., Any]
    moodle_get_upcoming_events: Callable[..., dict[str, Any]]
    _today: Callable[[], Any]

    def _registered_now(self) -> list[dict[str, Any]]:
        term = self.obs.resolve_semester(None)
        rows = self.obs.list_registered_courses(term["akademikDonemId"]).get("kayitSinifResultList") or []
        return [row for row in rows if isinstance(row, dict)]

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

        entries, starts = [], []
        for course in registered:
            crn = str(course.get("crn") or "")
            payload = grid = None
            try:
                payload = self.obs.get_attendance(course["sinifId"])
            except (ObsError, KeyError) as exc:
                errors.append({"source": "obs", "crn": crn, "error": str(exc)[:300]})
            if is_internship_course(course, attendance_payload=payload if isinstance(payload, dict) else None):
                entries.append(attendance_overview.internship_entry(course))
                continue
            # The grid is only needed to size the term of a course with a record.
            has_record = bool(isinstance(payload, dict) and payload.get("sinifOgrenciYoklama"))
            if crn in ninova and (has_record or not starts):
                try:
                    grid = self.get_course_attendance(ninova[crn])
                    if grid.get("term_start"):
                        starts.append(str(grid["term_start"]))
                except Exception as exc:
                    errors.append({"source": "ninova", "crn": crn, "error": str(exc)[:300]})
            entries.append(attendance_overview.course_entry(
                course, payload, grid, physics.get(crn), max_absence_ratio=float(ratio), rules=rules,
                ignore_before=add_drop.get() if has_dated_sessions(payload) else None,
            ))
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
            registration_error = str(exc)[:300]
        loaders: dict[str, Callable[[], list[dict[str, Any]]]] = {
            "ninova": lambda: week_overview.deadline_items(self.get_upcoming_deadlines(days=days)),
            "moodle": lambda: week_overview.moodle_items(self.moodle_get_upcoming_events(days=days, limit=50)),
            "obs_exams": lambda: week_overview.final_exam_items(self.get_personal_exam_calendar()),
        }
        if registration_error or any(_physics_code(course) for course in registered):
            loaders["physics_pool_exams"] = lambda: week_overview.physics_exam_items(self.physics_pool.get("exam_hall"))
            loaders["physics_pool_quizzes"] = lambda: week_overview.physics_quiz_items(
                self.physics_pool.get("attendance"),
            )
        result = week_overview.build_week(loaders, days=days, now=datetime.now(tz=week_overview.TURKIYE))
        # The sources name a course by code, by its English name or not at all alike.
        names = {
            normalize_lookup_text(label): str(course.get("dersAdiTR"))
            for course in registered if course.get("dersAdiTR")
            for label in (f"{course.get('bransKodu')} {course.get('dersKodu')}", str(course.get("dersAdiEN") or ""))
            if label
        }
        for item in result["items"] + result["next_exams_after_window"]:
            for label in (item.get("code"), item["course"]):
                if label and (name := names.get(normalize_lookup_text(str(label)))):
                    item["course"] = name
                    break

        if include_attendance:
            if registration_error:
                result["sources"]["attendance"] = {"status": "error", "error": registration_error}
            else:
                attendance = self._attendance_overview(registered, attendance_overview.DEFAULT_MAX_ABSENCE_RATIO)
                result["term_week"] = attendance["term_week"]
                result["attendance_risks"] = [
                    {key: entry[key] for key in ("course", "code", "risk", "summary")}
                    for entry in attendance["courses"] if entry["risk"] in {"critical", "warning"}
                ]
                result["sources"]["attendance"] = {
                    "status": "partial" if attendance["errors"] else "ok",
                    **({"errors": attendance["errors"]} if attendance["errors"] else {}),
                }
        if include_mail:
            self._add_mail(result, registered, mail_days)
        result["untrusted_external_content"] = True
        return result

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
        picked = week_overview.important_mail(found["messages"], [name for name in names if name])
        result["important_mail"] = picked[:week_overview.MAX_MAIL]
        result["sources"]["mail"] = {
            "status": "ok", "since": since, "scanned": found["returned_count"],
            "not_scanned": found["matched_count"] - found["returned_count"],
            "picked": len(picked),
        }
