"""Tool metadata: OBS account writes (draft delete, add/drop, ceremony) and their reads."""

from __future__ import annotations

from typing import Any

_CRNS = {"type": "array", "items": {"type": "string", "pattern": "^[0-9]{4,5}$"},
         "maxItems": 12, "uniqueItems": True}
_CONFIRM = {
    "type": "boolean", "default": False,
    "description": "False (default) returns a preview and a confirmation_code. True only after the user "
                   "approved that exact preview, together with its confirmation_code.",
}
_CODE = {
    "type": "string",
    "description": "The confirmation_code from the preview the user approved. Required with confirm=true.",
}
_TWO_STEP = (
    " Two steps: the first call sends nothing and returns a preview with a confirmation_code; show it to the "
    "user, and only after they approve call again with confirm=true and that code. The code expires when the "
    "state it was computed from changes. The request is sent once and never retried; the result is checked "
    "with a fresh read and reported as completed, rejected or uncertain. An uncertain result is not proof "
    "that the change happened: do not resend it. Local stdio only."
)

OBS_WRITE_TOOLS: list[dict[str, Any]] = [
    {
        "name": "obs_recheck_registration_draft",
        "title": "OBS Recheck Registration Draft",
        "description": (
            "Ask OBS to recheck the eligibility of the CRNs already saved in the registration draft (the "
            "'Taslak Kontrol' button), then return the refreshed draft. Does not change which CRNs are "
            "saved and does not register courses. OBS allows only one check at a time; a busy answer "
            "comes back as status=busy."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "obs_get_registration_draft_crns",
        "title": "OBS Registration Draft CRN List",
        "description": (
            "Read OBS's own list of CRNs saved in the registration draft for the active registration term "
            "(KayitliTaslakCRNListesi), as OBS returns it. obs_get_registration_draft gives the same CRNs "
            "with names, verdicts and meeting times."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "obs_delete_registration_draft",
        "title": "OBS Delete Registration Draft",
        "description": (
            "Delete the whole saved OBS registration draft of the active term. Does not register or drop "
            "courses. On by default; the operator switches it off with NINOVA_OBS_REGISTRATION_WRITES=0." + _TWO_STEP
        ),
        "inputSchema": {"type": "object", "properties": {
            "confirm": _CONFIRM, "confirmation_code": _CODE,
        }, "additionalProperties": False},
    },
    {
        "name": "obs_submit_course_registration",
        "title": "OBS Submit Course Registration (add/drop)",
        "description": (
            "REALLY registers for and drops courses in OBS (the add/drop page), not a draft. add_crns are "
            "enrolled, drop_crns are withdrawn from; a dropped seat can go to someone else and may not be "
            "recoverable. Use only when the user explicitly asks to register or drop these exact CRNs. "
            "Requires the operator's separate NINOVA_OBS_REGISTRATION_SUBMIT=1 opt-in. The preview lists the "
            "current registered CRNs and the exact CRNs to add and drop. The result reports OBS's answer per "
            "CRN and a readback of the registered course list; status is completed, partial, rejected or "
            "uncertain." + _TWO_STEP
        ),
        "inputSchema": {"type": "object", "properties": {
            "add_crns": {**_CRNS, "description": "CRNs to register for (up to 12)."},
            "drop_crns": {**_CRNS, "description": "Registered CRNs to drop (up to 12)."},
            "confirm": _CONFIRM, "confirmation_code": _CODE,
        }, "additionalProperties": False},
    },
    {
        "name": "obs_get_contact_types",
        "title": "OBS Contact Types",
        "description": "Read the contact information types OBS offers (phone, e-mail, address kinds).",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "obs_get_graduation_ceremony",
        "title": "OBS Graduation Ceremony",
        "description": (
            "Read the graduation ceremony state from OBS: application period (whether applications and "
            "tickets are open), the student's attendance choice, the stand (place) list and the registered "
            "guests with their guest_id. A section that OBS does not serve is null and listed in errors."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "obs_get_ceremony_guest_ticket",
        "title": "OBS Ceremony Guest Ticket",
        "description": "Read one ceremony guest's ticket (with its QR image) by guest_id from obs_get_graduation_ceremony.",
        "inputSchema": {"type": "object", "properties": {
            "guest_id": {"type": "integer", "minimum": 1},
        }, "required": ["guest_id"], "additionalProperties": False},
    },
    {
        "name": "obs_set_ceremony_attendance",
        "title": "OBS Set Ceremony Attendance",
        "description": (
            "Tell OBS whether the student will attend the graduation ceremony (attend=true or false). Only "
            "while OBS accepts applications. On by default; the operator switches it off with NINOVA_OBS_CEREMONY_WRITES=0."
            + _TWO_STEP
        ),
        "inputSchema": {"type": "object", "properties": {
            "attend": {"type": "boolean"}, "confirm": _CONFIRM, "confirmation_code": _CODE,
        }, "required": ["attend"], "additionalProperties": False},
    },
    {
        "name": "obs_add_ceremony_guest",
        "title": "OBS Add Ceremony Guest",
        "description": (
            "Register a graduation ceremony guest in OBS with first and last name and a stand (place_id from "
            "obs_get_graduation_ceremony). The names go only to OBS and are not logged. Only while OBS "
            "accepts applications. On by default; the operator switches it off with NINOVA_OBS_CEREMONY_WRITES=0." + _TWO_STEP
        ),
        "inputSchema": {"type": "object", "properties": {
            "first_name": {"type": "string", "minLength": 1, "maxLength": 60},
            "last_name": {"type": "string", "minLength": 1, "maxLength": 60},
            "place_id": {"type": "integer", "minimum": 1},
            "confirm": _CONFIRM, "confirmation_code": _CODE,
        }, "required": ["first_name", "last_name", "place_id"], "additionalProperties": False},
    },
    {
        "name": "obs_delete_ceremony_guest",
        "title": "OBS Delete Ceremony Guest",
        "description": (
            "Remove a graduation ceremony guest (guest_id from obs_get_graduation_ceremony) in OBS. Only while "
            "OBS accepts applications. On by default; the operator switches it off with NINOVA_OBS_CEREMONY_WRITES=0." + _TWO_STEP
        ),
        "inputSchema": {"type": "object", "properties": {
            "guest_id": {"type": "integer", "minimum": 1}, "confirm": _CONFIRM, "confirmation_code": _CODE,
        }, "required": ["guest_id"], "additionalProperties": False},
    },
]
