"""OBS student record tools: profile, grades, attendance, schedule, transcript."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field

from .graduation import summarize_graduation_plan
from .local_files import LocalFileError, downloads_dir, resolve_output_dir
from .obs_client import ObsClient, ObsError, ObsPublicClient, redact_obs_profile
from .operator_settings import SENSITIVE_OUTPUT_DISABLED_NOTE, sensitive_output_allowed
from .output_shape import (
    RAW_AVAILABLE_KEY,
    RAW_UNREDUCED,
    drop_repeated_term,
    pick,
    raw_hint,
    reduce_obs,
    reduce_term_payload,
    term_reference,
)
from .parsing import normalize_lookup_text
from .parsing_common import TURKIYE_TZ
from .attendance_rules import (
    AddDropEnd,
    has_dated_sessions,
    is_internship_course,
    load_attendance_rules,
    rules_path,
)
from .attendance_summary import course_reference, summarize_obs_attendance
from .attendance_totals import TermTotals
from .obs_tool_modes import select_kind_arguments
from .tool_metadata.obs import OBS_DOWNLOAD_PROPERTIES, OBS_GET_PROPERTIES
from .tool_params import publish_include_raw, publish_parameter_schema

# The fields that identify a registered course; the rest of the row is OBS bookkeeping.
_COURSE_REFERENCE_KEYS = ("sinifId", "crn", "bransKodu", "dersKodu", "dersAdiTR", "dersAdiEN")
# Static explanations of the graduation summary; they are in the tool description.
_GRADUATION_STATIC_NOTES = ("credit_fields_note", "note")


def _reduced(payload: Any, include_raw: bool) -> Any:
    """An OBS payload as a tool returns it: reduced by default, untouched with ``include_raw``."""
    if include_raw or not isinstance(payload, dict):
        return payload
    return {**reduce_obs(payload), RAW_AVAILABLE_KEY: RAW_UNREDUCED}


def _academic_status(payload: Any) -> Any:
    """The reduced academic status, or a plain "not available" when OBS says it has none."""
    if isinstance(payload, dict) and payload.get("resultCode") == "ERRAkademikDurum":
        return {"available": False, "reason": "OBS bu program için akademik durum kaydı bulamadı."}
    return reduce_obs(payload)


def _class_reference(resolved_class: dict[str, Any]) -> dict[str, Any]:
    """The resolved class with one language per label and its term stated once."""
    semester = resolved_class.get("semester")
    row = drop_repeated_term([reduce_obs(resolved_class)], semester)[0]
    if isinstance(semester, dict):
        row["semester"] = term_reference(semester)
    return row


def _registered_label(item: dict[str, Any]) -> str:
    code = f"{item.get('bransKodu') or ''} {item.get('dersKodu') or ''}".strip()
    crn = f"; CRN {item.get('crn')}" if item.get("crn") else ""
    return f"{code} ({item.get('dersAdiTR')}{crn})"


def _registered_options(items: list[dict[str, Any]]) -> str:
    return ", ".join(_registered_label(item) for item in items[:12])


def _term_note(semester: dict[str, Any]) -> str:
    """Name the term that was searched, so a wrong term is visible in the error."""
    label = semester.get("akademikDonemAdi") or semester.get("akademikDonemKodu") or semester.get("akademikDonemId")
    return f" (term searched: {label})" if label else ""


def _match_registered(course: str, items: list[dict[str, Any]]) -> tuple[str | None, list[dict[str, Any]]]:
    """Match a reference against registered OBS classes (see ``course_matching``).

    Codes are compared without spacing or case (``cen354e``), names without
    accents or case and with Roman and Arabic numerals as equal (``fizik 2``).
    """
    from .course_resolver import match_obs

    return match_obs(course, items)


class ObsRecordToolsMixin:
    """Tool methods mixed into ``NinovaMcpApp``, which supplies ``obs`` and ``obs_public``."""

    obs: ObsClient
    obs_public: ObsPublicClient
    state_dir: Path

    def _redact_unless_operator_allows(
        self, payload: dict[str, Any], include_sensitive: bool,
    ) -> dict[str, Any]:
        """Redact unless the model asked AND the operator enabled unredacted output.

        ``include_sensitive`` is a tool argument, so on its own it is not a
        decision by a person. The environment switch is.
        """
        if include_sensitive and sensitive_output_allowed():
            return payload
        redacted = redact_obs_profile(payload)
        if include_sensitive and isinstance(redacted, dict):
            redacted["sensitive_output"] = "disabled_by_operator"
            redacted["sensitive_output_note"] = SENSITIVE_OUTPUT_DISABLED_NOTE
        return redacted

    def obs_get_profile(self, include_sensitive: bool = False, include_raw: bool = False) -> dict[str, Any]:
        # Redaction comes first: include_raw never widens what is shown.
        redacted = self._redact_unless_operator_allows(self.obs.get_profile(), bool(include_sensitive))
        return _reduced(redacted, include_raw)

    def obs_list_programs(self, include_raw: bool = False) -> dict[str, Any]:
        return _reduced(self.obs.list_programs(), include_raw)

    def obs_list_semesters(self, include_raw: bool = False) -> dict[str, Any]:
        return _reduced(self.obs.list_semesters(), include_raw)

    def obs_get_grade_distribution(
        self, course_code: str, year: int | None = None, term_code: str | int | None = None,
    ) -> dict[str, Any]:
        from .grade_distribution import get_grade_distribution
        code = None if term_code is None else str(term_code).strip()
        return get_grade_distribution(self.obs_public, course_code, year, code)

    def obs_get_advisor(self, include_raw: bool = False) -> dict[str, Any]:
        return _reduced(self.obs.get_advisor(), include_raw)

    def obs_get_internships(self, include_raw: bool = False) -> dict[str, Any]:
        return _reduced(self.obs.get_internships(), include_raw)

    def obs_get_contacts(self, include_sensitive: bool = False, include_raw: bool = False) -> dict[str, Any]:
        redacted = self._redact_unless_operator_allows(self.obs.get_contacts(), bool(include_sensitive))
        return _reduced(redacted, include_raw)

    def obs_list_registered_courses(
        self, semester: str | int | None = None, include_raw: bool = False,
    ) -> dict[str, Any]:
        resolved = self.obs.resolve_semester(semester)
        payload = self.obs.list_registered_courses(resolved["akademikDonemId"])
        count = len(payload.get("kayitSinifResultList") or [])
        if include_raw:
            return {"semester": resolved, "count": count, **payload}
        # The term is stated once in ``semester``; a row keeps a term field
        # only when it names another term.
        return {
            "semester": term_reference(resolved),
            "count": count,
            **reduce_term_payload(payload, resolved),
            RAW_AVAILABLE_KEY: RAW_UNREDUCED,
        }

    def obs_get_course_grades(
        self,
        class_id: int | None = None,
        semester: str | int | None = None,
        course: str | int | None = None,
        include_midterms: bool = True,
        include_letter: bool = True,
        include_raw: bool = False,
        include_distribution: bool = False,
    ) -> dict[str, Any]:
        resolved_class = self._resolve_obs_class(
            class_id=class_id,
            semester=semester,
            course=course,
        )
        sid = resolved_class["sinifId"]
        result: dict[str, Any] = {
            "class": resolved_class if include_raw else _class_reference(resolved_class), "errors": [],
        }
        if include_letter:
            try:
                from .obs_grades import get_class_letter_grades

                result["letter_grades"] = get_class_letter_grades(
                    self.obs, resolved_class, semester=semester,
                )
            except ObsError as exc:
                result["letter_grades"] = None
                result["errors"].append({"scope": "letter_grades", "error": str(exc)})
        if include_midterms:
            try:
                midterms = self.obs.get_midterm_grades(sid)
                result["midterm_grades"] = midterms if include_raw else reduce_obs(midterms)
            except ObsError as exc:
                result["midterm_grades"] = None
                result["errors"].append({"scope": "midterm_grades", "error": str(exc)})
        if include_distribution:
            self._add_class_distribution(result, resolved_class)
        if not include_raw:
            result[RAW_AVAILABLE_KEY] = RAW_UNREDUCED
        return result

    def _add_class_distribution(self, result: dict[str, Any], resolved_class: dict[str, Any]) -> None:
        """The class's own letter-grade distribution, which OBS keys by term id and CRN."""
        from .obs_student_reads import class_grade_distribution

        semester = resolved_class.get("semester")
        crn = resolved_class.get("crn")
        if not isinstance(semester, dict) or not crn:
            result["class_distribution"] = None
            result["errors"].append({
                "scope": "class_distribution",
                "error": "The distribution needs the course's term and CRN: pass course, not class_id.",
            })
            return
        try:
            result["class_distribution"] = class_grade_distribution(self.obs, semester["akademikDonemId"], crn)
        except ObsError as exc:
            result["class_distribution"] = None
            result["errors"].append({"scope": "class_distribution", "error": str(exc)})

    def obs_get_attendance(
        self,
        class_id: int | None = None,
        semester: str | int | None = None,
        course: str | int | None = None,
        include_summary: bool = True,
        max_absence_ratio: float = 0.30,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        resolved_class = self._resolve_obs_class(
            class_id=class_id,
            semester=semester,
            course=course,
        )
        try:
            attendance = self.obs.get_attendance(resolved_class["sinifId"])
            error = None
        except ObsError as exc:
            attendance = None
            error = str(exc)
        # The week-by-week record stays in the default result: the summary
        # counts absences but only the record says which sessions they were.
        result: dict[str, Any] = {
            "class": resolved_class if include_raw else _class_reference(resolved_class),
            "attendance": attendance if include_raw else reduce_obs(attendance),
            "error": error,
        }
        if include_summary:
            payload = attendance if isinstance(attendance, dict) else None
            if is_internship_course(resolved_class, attendance_payload=payload):
                # Internship courses have no class attendance: no limit, no warning.
                result["summary"] = {
                    "available": False,
                    "status": "skipped",
                    "skipped": "internship",
                    "message": "Staj dersi; sınıf devamı takip edilmez.",
                    "course": course_reference(resolved_class),
                }
            else:
                state_dir = getattr(self, "state_dir", None)
                today = datetime.now(tz=TURKIYE_TZ).date()
                add_drop = AddDropEnd(getattr(self, "obs_public", None), today)
                term = resolved_class.get("semester") or {}
                remembered = TermTotals(state_dir, today).recall(
                    {"crn": resolved_class.get("crn"), "akademikDonemId": term.get("akademikDonemId")},
                )
                result["summary"] = summarize_obs_attendance(
                    attendance,
                    max_absence_ratio=max_absence_ratio,
                    course=resolved_class,
                    rules=load_attendance_rules(state_dir),
                    ignore_before=add_drop.get() if has_dated_sessions(payload) else None,
                    remembered=remembered,
                )
                result["summary"]["attendance_rules_path"] = str(rules_path(state_dir))
        if not include_raw:
            result[RAW_AVAILABLE_KEY] = RAW_UNREDUCED
        return result

    def obs_get_schedule(
        self, semester: str | int | None = None, include_raw: bool = False,
    ) -> dict[str, Any]:
        from .obs_schedule import weekly_schedule

        resolved = self.obs.resolve_semester(semester)
        schedule = self.obs.get_schedule(resolved["akademikDonemId"])
        final_calendar = self.obs.get_final_calendar(resolved["akademikDonemId"])
        meetings, recognized = weekly_schedule(schedule)
        self._turkish_meeting_titles(meetings, resolved)
        result: dict[str, Any] = {
            "semester": resolved if include_raw else term_reference(resolved),
            "weekly_schedule": meetings,
            "meeting_count": len(meetings),
        }
        if include_raw:
            result["schedule"] = schedule
            result["final_calendar"] = final_calendar
            return result
        if not recognized:
            # The source rows are not in a shape this server can read into
            # meetings. They are returned so the week is not shown as empty.
            result["weekly_schedule_status"] = "source_shape_not_recognized"
            result["schedule"] = reduce_term_payload(schedule, resolved)
        result["final_calendar"] = reduce_term_payload(final_calendar, resolved)
        result[RAW_AVAILABLE_KEY] = raw_hint("schedule", "the unreduced final_calendar")
        return result

    def _turkish_meeting_titles(self, meetings: list[dict[str, Any]], semester: dict[str, Any]) -> None:
        """Replace a meeting title OBS gave only in English with the course's Turkish name.

        The names come from the registered courses of the same term. A title
        is replaced only when it is that course's English name, so a schedule
        that already reads Turkish is left as it is. An unreadable course list
        changes nothing.
        """
        from .course_resolver import course_display_name

        try:
            payload = self.obs.list_registered_courses(semester["akademikDonemId"])
        except Exception:  # an optional enrichment; the schedule stands without it
            return
        rows = payload.get("kayitSinifResultList") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            return
        rows = [row for row in rows if isinstance(row, dict)]
        english = {normalize_lookup_text(str(row.get("dersAdiEN"))) for row in rows if row.get("dersAdiEN")}
        for meeting in meetings:
            title = meeting.get("title")
            if not title or normalize_lookup_text(str(title)) not in english:
                continue
            name = course_display_name(meeting.get("course_code"), obs_rows=rows, crn=meeting.get("crn"))
            if name and name != title:
                meeting["title"] = name

    def obs_get_graduation_remaining(
        self, program_id: int | None = None, include_raw: bool = False, program: str | None = None,
    ) -> dict[str, Any]:
        if program is not None:
            return self._program_graduation_remaining(program, program_id, include_raw)
        pid = program_id if program_id is not None else self.obs.default_program_id()
        graduation = self.obs.get_graduation_remaining(pid)
        summary = summarize_graduation_plan(graduation)
        academic_status = self.obs.get_academic_status(pid)
        debts = self.obs.get_debts(pid)
        if include_raw:
            return {
                "program_id": pid,
                "summary": summary,
                "graduation": graduation,
                "academic_status": academic_status,
                "debts": debts,
            }
        return {
            "program_id": pid,
            "summary": {key: value for key, value in summary.items() if key not in _GRADUATION_STATIC_NOTES},
            "academic_status": _academic_status(academic_status),
            "debts": reduce_obs(debts),
            RAW_AVAILABLE_KEY: raw_hint("graduation"),
        }

    def _program_graduation_remaining(
        self, program: str, program_id: int | None, include_raw: bool,
    ) -> dict[str, Any]:
        """'Mezuniyetime ne kaldı' of the primary or the secondary (double major, minor) program."""
        from .obs_student_reads import program_graduation

        choice = str(program).strip().lower()
        payload = program_graduation(self.obs, choice)
        graduation = payload.get("mezuniyetimeNeKaldiBilgi")
        if not graduation:
            return {
                "program": choice,
                "available": False,
                "message": (
                    "OBS has no secondary program (double major or minor) for this student."
                    if choice == "secondary" else "OBS returned no graduation status for the primary program."
                ),
            }
        summary = summarize_graduation_plan(payload)
        result: dict[str, Any] = {"program": choice, "available": True}
        if program_id is not None:
            result["program_id"] = program_id
        if include_raw:
            return {**result, "summary": summary, "graduation": payload}
        result["summary"] = {key: value for key, value in summary.items() if key not in _GRADUATION_STATIC_NOTES}
        result[RAW_AVAILABLE_KEY] = raw_hint("graduation")
        return result

    def obs_download_transcript(
        self,
        english: bool = False,
        output_dir: str | None = None,
    ) -> dict[str, Any]:
        # output_dir is written by the model: it may only name a place inside
        # the downloads directory or a directory the operator listed in
        # NINOVA_EXTRA_DOWNLOAD_DIRS. Checked before OBS is contacted.
        try:
            target = resolve_output_dir(
                output_dir, state_dir=self.state_dir, default=downloads_dir(self.state_dir) / "obs",
            )
        except LocalFileError as exc:
            raise ObsError(str(exc)) from exc
        return self.obs.save_transcript_pdf(target, english=english)

    def _resolve_obs_class(
        self,
        *,
        class_id: int | None,
        semester: str | int | None,
        course: str | int | None,
    ) -> dict[str, Any]:
        if class_id is not None:
            return {"sinifId": class_id, "source": "class_id"}
        if not course:
            raise ObsError("Provide class_id, or course (+ optional semester).")
        resolved_semester = self.obs.resolve_semester(semester)
        payload = self.obs.list_registered_courses(resolved_semester["akademikDonemId"])
        items = payload.get("kayitSinifResultList") or []
        tier, matches = _match_registered(str(course), items)
        if not matches:
            raise ObsError(
                f"OBS course not found: {course}{_term_note(resolved_semester)}. "
                f"Available: {_registered_options(items)}"
            )
        if len(matches) > 1:
            options = "; ".join(
                f"sinifId={i.get('sinifId')} {_registered_label(i)}" for i in matches[:8]
            )
            raise ObsError(
                f"Ambiguous OBS course {course!r}{_term_note(resolved_semester)}. Matches: {options}. "
                "Pass class_id, the CRN or the full course code."
            )
        chosen = matches[0]
        chosen = {
            **chosen,
            "source": "course_lookup",
            "semester": resolved_semester,
            "matched_by": tier,
            "requested": course,
        }
        return chosen

    def get_personal_exam_calendar(
        self,
        semester: str | int | None = None,
        course: str | int | None = None,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        """Read the authenticated student's OBS final calendar directly."""
        resolved = self.obs.resolve_semester(semester)
        semester_id = resolved["akademikDonemId"]
        registered_payload = self.obs.list_registered_courses(semester_id)
        registered = registered_payload.get("kayitSinifResultList") or []
        final_calendar = self.obs.get_final_calendar(semester_id)
        target = normalize_lookup_text(str(course)) if course else ""
        matched_courses: list[dict[str, Any]] = []
        if target:
            # A filter, so several matching courses are all kept.
            _tier, matched_courses = _match_registered(str(course), registered)
            if not matched_courses:
                raise ObsError(
                    f"Kayıtlı dersler arasında eşleşme bulunamadı: {course}{_term_note(resolved)}. "
                    f"Kayıtlı dersler: {_registered_options(registered) or 'yok'}"
                )
        matched = matched_courses if target else registered
        if include_raw:
            return {
                "semester": resolved,
                "course_filter": course,
                "matched_courses": matched,
                "final_calendar": final_calendar,
                "source": "obs.itu.edu.tr/api/ogrenci/Takvim/FinalTakvimi",
                "untrusted_external_content": True,
            }
        # A matched course is named by the fields that identify it; its full
        # row belongs to obs_list_registered_courses.
        return {
            "semester": term_reference(resolved),
            "course_filter": course,
            "matched_courses": [reduce_obs(pick(row, _COURSE_REFERENCE_KEYS)) for row in matched],
            "final_calendar": reduce_term_payload(final_calendar, resolved),
            "source": "obs.itu.edu.tr/api/ogrenci/Takvim/FinalTakvimi",
            RAW_AVAILABLE_KEY: raw_hint("the full matched_courses rows", "the unreduced final_calendar"),
            "untrusted_external_content": True,
        }

    def obs_get(
        self,
        kind: str,
        include_sensitive: bool = False,
        include_raw: bool = False,
        limit: int | None = None,
        include_time_check: bool = False,
        announcement_id: int | None = None,
        english: bool = False,
        semester: str | int | None = None,
        course: str | int | None = None,
        calendar_type: str | int | None = None,
        include_guests: bool = False,
        group_id: int | None = None,
    ) -> dict[str, Any]:
        """One OBS record read, dispatched by kind to the method that reads it."""
        method, arguments = select_kind_arguments("kind", kind, _OBS_GET_METHODS, _OBS_GET_PARAM_KINDS, {
            "include_sensitive": include_sensitive,
            "include_raw": include_raw,
            "limit": limit,
            "include_time_check": include_time_check,
            "announcement_id": announcement_id,
            "english": english,
            "semester": semester,
            "course": course,
            "calendar_type": calendar_type,
            "include_guests": include_guests,
            "group_id": group_id,
        })
        if kind == "elective_group_courses" and group_id is None:
            raise ValueError("group_id is required for kind=elective_group_courses.")
        return getattr(self, method)(**arguments)

    def obs_download(
        self, kind: str, english: bool = False, output_dir: str | None = None,
    ) -> dict[str, Any]:
        """Save an OBS document preview PDF: the transcript or the microcredential."""
        method, arguments = select_kind_arguments(
            "kind", kind, _OBS_DOWNLOAD_METHODS,
            {"english": ("transcript",), "output_dir": ("transcript", "microcredential")},
            {"english": english, "output_dir": output_dir},
        )
        return getattr(self, method)(**arguments)


_OBS_GET_METHODS: dict[str, str] = {
    "profile": "obs_get_profile",
    "programs": "obs_list_programs",
    "semesters": "obs_list_semesters",
    "advisor": "obs_get_advisor",
    "internships": "obs_get_internships",
    "contacts": "obs_get_contacts",
    "contact_types": "obs_get_contact_types",
    "portal_status": "obs_get_portal_status",
    "registration_history": "obs_get_registration_history",
    "announcements": "obs_get_announcements",
    "course_surveys": "obs_get_course_surveys",
    "academic_calendar": "obs_get_academic_calendar",
    "graduation_ceremony": "obs_get_graduation_ceremony",
    "elective_group_courses": "obs_get_elective_group_courses",
}
_OBS_GET_PARAM_KINDS: dict[str, tuple[str, ...]] = {
    "include_sensitive": ("profile", "contacts"),
    "include_raw": ("profile", "programs", "semesters", "advisor", "internships", "contacts"),
    "limit": ("registration_history", "announcements"),
    "include_time_check": ("registration_history",),
    "announcement_id": ("announcements",),
    "english": ("announcements",),
    "semester": ("course_surveys", "academic_calendar"),
    "course": ("course_surveys",),
    "calendar_type": ("academic_calendar",),
    "include_guests": ("graduation_ceremony",),
    "group_id": ("elective_group_courses",),
}
_OBS_DOWNLOAD_METHODS: dict[str, str] = {
    "transcript": "obs_download_transcript",
    "microcredential": "obs_download_microcredential",
}


def _described(properties: dict[str, dict[str, Any]], name: str, annotation: Any) -> Any:
    return Annotated[annotation, Field(description=properties[name]["description"])]


ObsGetKind = Literal[
    "profile", "programs", "semesters", "advisor", "internships", "contacts", "contact_types",
    "portal_status", "registration_history", "announcements", "course_surveys", "academic_calendar",
    "graduation_ceremony", "elective_group_courses",
]
publish_parameter_schema(
    ObsRecordToolsMixin.obs_get,
    **{name: _described(OBS_GET_PROPERTIES, name, annotation) for name, annotation in {
        "kind": ObsGetKind,
        "include_sensitive": bool,
        "include_raw": bool,
        "limit": int | None,
        "include_time_check": bool,
        "announcement_id": int | None,
        "english": bool,
        "semester": str | int | None,
        "course": str | int | None,
        "calendar_type": str | int | None,
        "include_guests": bool,
        "group_id": int | None,
    }.items()},
)
publish_parameter_schema(
    ObsRecordToolsMixin.obs_download,
    **{name: _described(OBS_DOWNLOAD_PROPERTIES, name, annotation) for name, annotation in {
        "kind": Literal["transcript", "microcredential"],
        "english": bool,
        "output_dir": str | None,
    }.items()},
)

publish_include_raw(
    ObsRecordToolsMixin,
    "obs_get", "obs_list_registered_courses",
    "obs_get_course_grades", "obs_get_attendance", "obs_get_schedule",
    "obs_get_graduation_remaining", "get_personal_exam_calendar",
)
