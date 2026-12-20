"""OBS tools over the student endpoints in ``obs_student_reads``.

Add/drop history, OBS announcements, course surveys, the academic calendar,
portal state, the graduation ceremony, the courses of an elective group and
the microcredential PDF. All of them only read OBS; the PDF tool writes the
document to a local file like ``obs_download_transcript``.
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from .local_files import LocalFileError, downloads_dir, resolve_output_dir
from .obs_client import ObsClient, ObsError
from .private_io import write_private_bytes


class ObsReadToolsMixin:
    """Tool methods mixed into ``NinovaMcpApp``, which supplies ``obs`` and ``state_dir``."""

    obs: ObsClient
    state_dir: Path

    def obs_get_registration_history(self, limit: int = 20, include_time_check: bool = False) -> dict[str, Any]:
        from . import obs_student_reads as reads

        result = reads.registration_history(self.obs, limit=limit)
        if include_time_check:
            try:
                result["registration_time_check"] = reads.registration_time_check(self.obs)
            except ObsError as exc:
                result["registration_time_check"] = None
                result["registration_time_check_error"] = str(exc)
        return result

    def obs_get_announcements(
        self, announcement_id: int | None = None, english: bool = False, limit: int = 30,
    ) -> dict[str, Any]:
        from . import obs_student_reads as reads

        if announcement_id is not None:
            return reads.get_announcement(self.obs, announcement_id)
        return reads.list_announcements(self.obs, english=english, limit=limit)

    def obs_get_course_surveys(
        self, semester: str | int | None = None, course: str | int | None = None,
    ) -> dict[str, Any]:
        from .obs_student_reads import course_surveys

        return course_surveys(self.obs, semester=semester, course=course)

    def obs_get_academic_calendar(
        self, calendar_type: str | int | None = None, semester: str | int | None = None,
    ) -> dict[str, Any]:
        from .obs_student_reads import academic_calendar

        return academic_calendar(self.obs, calendar_type=calendar_type, semester=semester)

    def obs_get_portal_status(self) -> dict[str, Any]:
        from .obs_student_reads import portal_status

        return portal_status(self.obs)

    def obs_get_graduation_ceremony(self, include_guests: bool = False) -> dict[str, Any]:
        from .obs_student_reads import graduation_ceremony

        return graduation_ceremony(self.obs, include_guests=include_guests is True)

    def obs_get_elective_group_courses(self, group_id: int) -> dict[str, Any]:
        from .obs_student_reads import group_courses

        return group_courses(self.obs, group_id)

    def obs_download_microcredential(self, output_dir: str | None = None) -> dict[str, Any]:
        from .obs_student_reads import MICROCREDENTIAL_PATH

        # Checked before OBS is contacted, like obs_download_transcript.
        try:
            target = resolve_output_dir(
                output_dir, state_dir=self.state_dir, default=downloads_dir(self.state_dir) / "obs",
            )
        except LocalFileError as exc:
            raise ObsError(str(exc)) from exc
        payload = self.obs.api_get(MICROCREDENTIAL_PATH)
        encoded = payload.get("belgeAsByteArray") if isinstance(payload, dict) else None
        if not encoded:
            message = payload.get("resultMessage") if isinstance(payload, dict) else None
            raise ObsError(f"OBS has no microcredential document for this student{': ' + message if message else ''}.")
        raw = base64.b64decode(encoded)
        path = Path(target) / "microcredential.pdf"
        write_private_bytes(path, raw, private_dir=False)
        # The document's bytes stay in the file; only where it is goes back.
        return {"path": str(path), "size_bytes": len(raw), "document": "microcredential"}

