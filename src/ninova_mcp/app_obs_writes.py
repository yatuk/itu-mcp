"""OBS tools that change the account, and the reads that go with them.

Draft delete, course registration (add/drop) and the graduation ceremony
writes each need their own operator switch, a preview with a confirmation
code, and a second call with ``confirm=true`` and that code. See ``obs_write``.
"""

from __future__ import annotations

from typing import Any

from pydantic import StrictBool, StrictInt

from .obs_client import ObsClient


class ObsWriteToolsMixin:
    """Tool methods mixed into ``NinovaMcpApp``, which supplies ``obs``."""

    obs: ObsClient

    # -- reads ---------------------------------------------------------------

    def obs_recheck_registration_draft(self) -> dict[str, Any]:
        from .obs_write import recheck_registration_draft
        return recheck_registration_draft(self.obs)

    def obs_get_registration_draft_crns(self) -> dict[str, Any]:
        from .obs_write import registration_draft_crn_list
        return registration_draft_crn_list(self.obs)

    def obs_get_contact_types(self) -> dict[str, Any]:
        from .obs_write import contact_types
        return contact_types(self.obs)

    def obs_get_graduation_ceremony(self) -> dict[str, Any]:
        from requests import RequestException

        from .client import NinovaError
        from .obs_write import ceremony_attendance, ceremony_guests, ceremony_period, ceremony_places

        result: dict[str, Any] = {}
        errors = []
        for key, read in (("period", ceremony_period), ("attend", ceremony_attendance),
                          ("places", ceremony_places), ("guests", ceremony_guests)):
            try:
                value = read(self.obs)
            except (NinovaError, RequestException, ValueError) as exc:
                result[key] = None
                errors.append({"section": key, "message": str(exc)[:200]})
                continue
            if key == "period":
                value = {k: v for k, v in value.items() if k not in ("statusCode", "resultCode", "resultMessage")}
            result[key] = value
        result["errors"] = errors
        result["note"] = ("attend is true (attending), false (not attending) or null (not chosen). "
                          "Guest names are the user's own data from OBS.")
        return result

    def obs_get_ceremony_guest_ticket(self, guest_id: int) -> dict[str, Any]:
        from .obs_write import ceremony_guest_ticket
        return ceremony_guest_ticket(self.obs, guest_id)

    # -- writes --------------------------------------------------------------

    def obs_delete_registration_draft(
        self, confirm: StrictBool = False, confirmation_code: str | None = None,
    ) -> dict[str, Any]:
        from .obs_write import delete_registration_draft
        return delete_registration_draft(self.obs, confirm=confirm, code=confirmation_code)

    def obs_submit_course_registration(
        self, add_crns: list[str] | None = None, drop_crns: list[str] | None = None,
        confirm: StrictBool = False, confirmation_code: str | None = None,
    ) -> dict[str, Any]:
        from .obs_write import submit_course_registration
        return submit_course_registration(
            self.obs, add_crns=add_crns, drop_crns=drop_crns, confirm=confirm, code=confirmation_code,
        )

    def obs_set_ceremony_attendance(
        self, attend: StrictBool, confirm: StrictBool = False, confirmation_code: str | None = None,
    ) -> dict[str, Any]:
        from .obs_write import set_ceremony_attendance
        return set_ceremony_attendance(self.obs, attend=attend, confirm=confirm, code=confirmation_code)

    def obs_add_ceremony_guest(
        self, first_name: str, last_name: str, place_id: StrictInt,
        confirm: StrictBool = False, confirmation_code: str | None = None,
    ) -> dict[str, Any]:
        from .obs_write import add_ceremony_guest
        return add_ceremony_guest(self.obs, first_name=first_name, last_name=last_name, place_id=place_id,
                                  confirm=confirm, code=confirmation_code)

    def obs_delete_ceremony_guest(
        self, guest_id: StrictInt, confirm: StrictBool = False, confirmation_code: str | None = None,
    ) -> dict[str, Any]:
        from .obs_write import delete_ceremony_guest
        return delete_ceremony_guest(self.obs, guest_id=guest_id, confirm=confirm, code=confirmation_code)
