"""Opt-in OBS account writes: draft delete, course registration, ceremony.

Every write here follows the same contract:

1. It honours the operator's switch for its class of write. Course
   registration (add/drop) is off unless ``NINOVA_OBS_REGISTRATION_SUBMIT=1``.
   The others are on by default, like mail writes, and are switched off with
   ``0`` (``NINOVA_OBS_REGISTRATION_WRITES=0`` for draft delete,
   ``NINOVA_OBS_CEREMONY_WRITES=0`` for the ceremony,
   ``NINOVA_OBS_PROFILE_WRITES=0`` for contact information and the photo).
2. The first call reads the current state and returns a preview with a
   ``confirmation_code``. The code is an HMAC over the action, its arguments
   and the state it was computed from, keyed with a secret that lives only in
   this process, so only a preview can produce it and a changed state makes it
   stale.
3. Only a second call with ``confirm=true`` and that code sends anything, after
   the MCP elicitation gate when the client supports it.
4. The request is sent once, with no redirect, retry or authentication
   replay. A lost answer is reported, never retried.
5. The result is reconciled with a fresh read. A readback that does not
   confirm the change is reported as ``uncertain``.

Personal data typed by the user (ceremony guest names, contact values) goes only to OBS. It is
never written to a log or to local state.
"""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import os
import re
import secrets
from typing import Any, Callable

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .client import DEFAULT_HEADERS, NinovaError
from .obs_errors import ObsError
from .registration_draft import DRAFT_PATH, normalize_crns

REGISTRATION_WRITES_ENV = "NINOVA_OBS_REGISTRATION_WRITES"
REGISTRATION_SUBMIT_ENV = "NINOVA_OBS_REGISTRATION_SUBMIT"
CEREMONY_WRITES_ENV = "NINOVA_OBS_CEREMONY_WRITES"
PROFILE_WRITES_ENV = "NINOVA_OBS_PROFILE_WRITES"

OBS_HOST = "https://obs.itu.edu.tr"
DELETE_DRAFT_PATH = DRAFT_PATH + "TaslakSil/"
SUBMIT_PATH = "/api/ders-kayit/v21"
REGISTRATION_TIME_PATH = "/api/ogrenci/Takvim/KayitZamaniKontrolu"
CEREMONY_PATH = "/api/ogrenci/MezuniyetToreni/"
ATTENDANCE_PATH = CEREMONY_PATH + "KatilimBildir"
ADD_GUEST_PATH = CEREMONY_PATH + "MisafirEkle"
DELETE_GUEST_PATH = CEREMONY_PATH + "MisafirSil"
CONTACTS_PATH = "/api/ogrenci/IletisimBilgileri"
CONTACT_TYPES_PATH = "/api/ogrenci/Iletisim/IletisimTipleri/"
SAVE_CONTACT_PATH = "/api/ogrenci/Iletisim/IletisimBilgisiDuzenle"
DELETE_CONTACT_PATH = "/api/ogrenci/Iletisim/IletisimBilgisiSil"
PHOTO_SYNC_PATH = "/api/ogrenci/FotografSync"
PHOTO_PATH = "/api/ogrenci/OgrenciFotograf"

# (method, exact path pattern). Nothing else can be written through send_once.
_ALLOWED_WRITES: tuple[tuple[str, re.Pattern[str]], ...] = (
    # The SPA deletes the saved draft with a GET carrying the term code.
    ("GET", re.compile(re.escape(DELETE_DRAFT_PATH) + r"[0-9]{6}")),
    ("POST", re.compile(re.escape(SUBMIT_PATH))),
    ("POST", re.compile(re.escape(ATTENDANCE_PATH))),
    ("POST", re.compile(re.escape(ADD_GUEST_PATH))),
    ("POST", re.compile(re.escape(DELETE_GUEST_PATH))),
    ("POST", re.compile(re.escape(SAVE_CONTACT_PATH))),
    ("POST", re.compile(re.escape(DELETE_CONTACT_PATH))),
    # The profile page's "update photo" button: a GET that pulls the photo again.
    ("GET", re.compile(re.escape(PHOTO_SYNC_PATH))),
)

MAX_CRNS_PER_SIDE = 12
MAX_GUEST_NAME = 60

# Per-process secret: a confirmation code cannot be computed by a model, and a
# code from an earlier server process is never valid.
_CODE_KEY = secrets.token_bytes(32)


def require_opt_in(env: str, what: str) -> None:
    """Refuse unless the operator set ``env`` to exactly ``1``."""
    if os.getenv(env) != "1":
        raise ObsError(f"{what} are disabled by the operator ({env}=1 is required). Nothing was sent.")


def require_enabled(env: str, what: str) -> None:
    """Refuse when the operator switched this on-by-default class off (``0``/``false``/``no``/``off``).

    An unrecognised value raises as well, so a typo cannot leave the switch
    in an unknown state.
    """
    from .operator_settings import env_flag

    if not env_flag(env, default=True):
        raise ObsError(f"{what} are switched off by the operator ({env}=0). Nothing was sent.")


def confirmation_code(action: str, fields: dict[str, Any]) -> str:
    raw = json.dumps([action, fields], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hmac.new(_CODE_KEY, raw.encode("utf-8"), hashlib.sha256).hexdigest()[:12]


def _result_code(value: Any) -> str | None:
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value) else None


def send_once(
    obs: Any, method: str, path: str, payload: dict[str, Any] | None,
    *, result_lists: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Send one allowed write and classify the answer; never retried.

    Returns ``status`` acknowledged / rejected / uncertain. ``result_lists``
    names per-item result lists that make a body without ``statusCode`` a
    recognised answer (the add/drop endpoint answers that way; the SPA only
    checks HTTP 200 and the lists). The decoded body is
    kept under ``_data`` for the caller to read per-item results; callers pop
    it before returning.
    """
    if obs.base_url != OBS_HOST or not any(
        method == allowed and pattern.fullmatch(path) for allowed, pattern in _ALLOWED_WRITES
    ):
        raise ObsError("The OBS write destination is not explicitly allowed.")
    # Credentials are obtained through the reads made before the write. This
    # session has no automatic authentication replay, redirect or retry.
    headers = {name: DEFAULT_HEADERS[name] for name in ("User-Agent", "Accept-Language")}
    headers.update(obs._headers())
    session = requests.Session()
    session.trust_env = False
    session.headers.clear()
    session.cookies = copy.copy(obs.session.cookies)
    session.mount("https://", HTTPAdapter(max_retries=Retry(
        total=0, connect=0, read=0, redirect=0, status=0, other=0,
    )))
    options: dict[str, Any] = {"json": payload} if payload is not None else {}
    try:
        try:
            response = session.request(
                method, obs.base_url + path, headers=headers,
                timeout=(10, 45), allow_redirects=False, verify=True, **options,
            )
        except requests.RequestException:
            return {"status": "uncertain", "reason": "transport_error", "http_status": None}
        try:
            status = response.status_code
            if status != 200:
                return {"status": "uncertain", "reason": "http_response_not_success", "http_status": status}
            try:
                data = response.json()
            except (ValueError, requests.RequestException):
                return {"status": "uncertain", "reason": "unrecognized_response", "http_status": status}
            if (isinstance(data, dict) and type(data.get("statusCode")) is not int and result_lists
                    and all(isinstance(data.get(key), list) for key in result_lists)):
                return {"status": "acknowledged", "http_status": status, "status_code": None,
                        "result_code": None, "_data": data}
            if not isinstance(data, dict) or type(data.get("statusCode")) is not int:
                return {"status": "uncertain", "reason": "unrecognized_response", "http_status": status}
            return {
                "status": "acknowledged" if data["statusCode"] == 0 else "rejected",
                "http_status": status, "status_code": data["statusCode"],
                "result_code": _result_code(data.get("resultCode")), "_data": data,
            }
        finally:
            response.close()
    finally:
        session.close()


def gated_write(
    *, action: str, fields: dict[str, Any], preview: dict[str, Any], confirm: bool,
    code: str | None, message: str, perform: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """Preview first; act only on confirm=true with the matching code."""
    from .interaction import confirm_write, public_confirmation

    expected = confirmation_code(action, fields)
    base = {"action": action, **preview, "confirmation_code": expected, "retry_performed": False}
    if confirm is not True:
        return {**base, "status": "preview", "performed": False, "next_step": (
            "Nothing was sent. Show the user this preview. Only after they approve it, call again with the "
            "same arguments, confirm=true and this confirmation_code.")}
    if not isinstance(code, str) or not hmac.compare_digest(code.strip(), expected):
        return {**base, "status": "confirmation_code_mismatch", "performed": False, "next_step": (
            "Nothing was sent. The code is missing, comes from another preview, or the state changed since "
            "the preview. Show this new preview to the user and use its code only after they approve it.")}
    gate = confirm_write(message)
    if gate is not None and gate.get("proceed") is not True:
        return {**base, "status": gate.get("status") or "confirmation_unavailable", "performed": False,
                "confirmation": public_confirmation(gate), "next_step": gate.get("note") or "Nothing was sent."}
    extra = {"confirmation": public_confirmation(gate)} if gate is not None else {}
    return {**base, **extra, **perform()}


def _outcome(submission: dict[str, Any], readback_matches: bool | None) -> dict[str, Any]:
    """Combine one write answer with its readback; only both together prove it."""
    submission = {key: value for key, value in submission.items() if key != "_data"}
    if submission["status"] == "acknowledged" and readback_matches is True:
        status, performed = "completed", True
    elif submission["status"] == "rejected" and readback_matches is False:
        status, performed = "rejected", False
    else:
        status, performed = "uncertain", None
    result = {"status": status, "performed": performed, "submission": submission}
    if status == "uncertain":
        result["next_step"] = ("It is not known whether OBS applied this change. Do not send it again; "
                               "ask the user to check the OBS page first.")
    return result


def _clean(value: Any, limit: int = 120) -> str:
    text = " ".join("".join(ch if ch.isprintable() else " " for ch in str(value)).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _crn_text(crns: list[str]) -> str:
    return ", ".join(crns) if crns else "yok"


# -- registration draft delete ------------------------------------------------

def _draft_crns(draft: Any) -> list[str] | None:
    from .registration_write import _draft_crns as read_crns
    return read_crns(draft)


def delete_registration_draft(obs: Any, *, confirm: bool, code: str | None) -> dict[str, Any]:
    require_enabled(REGISTRATION_WRITES_ENV, "OBS registration draft deletes")
    before = obs.get_registration_draft()
    term = before.get("term_code") if isinstance(before, dict) else None
    if not isinstance(term, str) or not re.fullmatch(r"[0-9]{6}", term):
        raise ObsError("OBS did not identify a valid draft term. Nothing was sent.")
    if before.get("draft_creation_allowed") is not True:
        raise ObsError("OBS does not allow draft changes in the current period. Nothing was sent.")
    previous = _draft_crns(before)
    if previous is None:
        raise ObsError("The saved draft could not be read, so it is not deleted. Nothing was sent.")
    preview = {"term_code": term, "draft_crns": previous, "course_registration_performed": False,
               "source_url": obs.base_url + DELETE_DRAFT_PATH + term}
    if before.get("draft_exists") is False and not previous:
        return {"action": "delete_registration_draft", **preview, "status": "nothing_to_delete",
                "performed": False, "retry_performed": False}
    message = "\n".join([
        "İTÜ MCP, OBS'deki kayıtlı ders kayıt taslağınızı SİLMEK üzere.",
        "",
        f"Dönem kodu: {term}",
        f"Silinecek taslaktaki CRN'ler ({len(previous)}): {_crn_text(previous)}",
        "Bu işlem yalnızca taslağı siler; derse kayıt yapmaz, ders bırakmaz.",
        "Onaylıyor musunuz?",
    ])

    def perform() -> dict[str, Any]:
        submission = send_once(obs, "GET", DELETE_DRAFT_PATH + term, None)
        try:
            after = obs.get_registration_draft()
            crns = _draft_crns(after)
            if not isinstance(after, dict) or after.get("term_code") != term:
                crns = None
        except (NinovaError, requests.RequestException, ValueError, TypeError):
            crns = None
        if crns is None:
            return {**_outcome(submission, None), "readback": {"status": "unavailable", "matches_requested": None}}
        readback = {"status": "read", "matches_requested": not crns, "remaining_crns": crns}
        matches: bool | None = not crns
        if submission["status"] == "rejected":
            # A rejection is only believed when the draft is exactly as before.
            matches = False if set(crns) == set(previous) else None
        return {**_outcome(submission, matches), "readback": readback}

    return gated_write(action="delete_registration_draft", fields={"term": term, "crns": sorted(previous)},
                       preview=preview, confirm=confirm, code=code, message=message, perform=perform)


# -- course registration (add / drop) ----------------------------------------

def _crn_list(values: list[str] | None, name: str) -> list[str]:
    if not values:
        return []
    if len(values) > MAX_CRNS_PER_SIDE:
        raise ObsError(f"{name} accepts at most {MAX_CRNS_PER_SIDE} CRNs. Nothing was sent.")
    return normalize_crns(values)


def _registered_crns(obs: Any, semester_id: Any) -> set[str] | None:
    """Active (not dropped) CRNs of one term, or None when the list is unreadable."""
    payload = obs.list_registered_courses(semester_id)
    rows = payload.get("kayitSinifResultList") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return None
    active = set()
    for row in rows:
        if not isinstance(row, dict) or not re.fullmatch(r"[0-9]{4,5}", str(row.get("crn") or "")):
            return None
        if row.get("birakildiMi") is not True:
            active.add(str(row["crn"]))
    return active


def _per_crn(items: Any) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    if not isinstance(items, list):
        return result
    for item in items:
        if isinstance(item, dict) and re.fullmatch(r"[0-9]{4,5}", str(item.get("crn") or "")):
            code = item.get("statusCode")
            # The add/drop page shows statusCode 1 as a failure and any other code as success.
            result[str(item["crn"])] = {
                "accepted": False if code == 1 else True if type(code) is int else None,
                "result_code": _result_code(item.get("resultCode")),
            }
    return result


def submit_course_registration(
    obs: Any, *, add_crns: list[str] | None, drop_crns: list[str] | None, confirm: bool, code: str | None,
) -> dict[str, Any]:
    require_opt_in(REGISTRATION_SUBMIT_ENV, "OBS course registration submissions")
    add = _crn_list(add_crns, "add_crns")
    drop = _crn_list(drop_crns, "drop_crns")
    if not add and not drop:
        raise ObsError("Give at least one CRN to add or drop. Nothing was sent.")
    if set(add) & set(drop):
        raise ObsError("A CRN cannot be added and dropped in the same request. Nothing was sent.")
    from .registration_draft import require_success

    # The add/drop page takes its term and permissions from this check.
    window = require_success(obs.api_get(REGISTRATION_TIME_PATH), "registration time check")
    semester = window.get("kayitZamanKontrolResult")
    semester_id = semester.get("akademikDonemId") if isinstance(semester, dict) else None
    if semester_id is None:
        raise ObsError("OBS did not identify the registration term. Nothing was sent.")
    if add and semester.get("ogrenciSinifaKayitOlabilir") is not True:
        raise ObsError("OBS does not allow adding courses now. Nothing was sent.")
    if drop and semester.get("ogrenciSiniftanAyrilabilir") is not True:
        raise ObsError("OBS does not allow dropping courses now. Nothing was sent.")
    before = _registered_crns(obs, semester_id)
    if before is None:
        raise ObsError("The registered course list could not be read, so nothing is submitted.")
    current = sorted(before)
    preview = {
        "term": {"id": semester_id, "code": semester.get("akademikDonemKodu")},
        "add_crns": add, "drop_crns": drop, "registered_crns_before": current,
        "already_registered": [crn for crn in add if crn in before],
        "not_registered_cannot_drop": [crn for crn in drop if crn not in before],
        "warning": "This really registers and drops courses in OBS. It is not a draft.",
        "source_url": obs.base_url + SUBMIT_PATH,
    }
    message = "\n".join([
        "DİKKAT: İTÜ MCP, OBS'de GERÇEK DERS KAYDI yapmak üzere (taslak değil).",
        "",
        f"Dönem kodu: {_clean(semester.get('akademikDonemKodu') or semester_id)}",
        f"KAYDOLUNACAK CRN'ler ({len(add)}): {_crn_text(add)}",
        f"BIRAKILACAK CRN'ler ({len(drop)}): {_crn_text(drop)}",
        f"Şu an kayıtlı CRN'ler ({len(current)}): {_crn_text(current)}",
        "Bırakılan bir dersin kontenjanı başkasına geçebilir; geri almak mümkün olmayabilir.",
        "Onaylıyor musunuz?",
    ])

    def perform() -> dict[str, Any]:
        # Exactly what the add/drop page sends: upper-case keys, CRNs as strings.
        submission = send_once(obs, "POST", SUBMIT_PATH, {"ECRN": add, "SCRN": drop},
                               result_lists=("ecrnResultList", "scrnResultList"))
        data = submission.get("_data") or {}
        reported = {"add": _per_crn(data.get("ecrnResultList")), "drop": _per_crn(data.get("scrnResultList"))}
        try:
            after = _registered_crns(obs, semester_id)
        except (NinovaError, requests.RequestException, ValueError, TypeError):
            after = None
        if after is None:
            outcome = _outcome(submission, None)
            return {**outcome, "per_crn_reported": reported,
                    "readback": {"status": "unavailable", "matches_requested": None}}
        added = [crn for crn in add if crn in after]
        dropped = [crn for crn in drop if crn not in after]
        not_added = [crn for crn in add if crn not in after]
        not_dropped = [crn for crn in drop if crn in after]
        readback = {"status": "read", "added": added, "dropped": dropped, "not_added": not_added,
                    "not_dropped": not_dropped, "registered_crns_after": sorted(after),
                    "matches_requested": not not_added and not not_dropped}
        # A CRN that OBS called accepted but the readback does not show, or the
        # reverse, means the two sources disagree: that is uncertain.
        contradicted = [
            crn for side, changed in (("add", set(added)), ("drop", set(dropped)))
            for crn, item in reported[side].items()
            if item["accepted"] is not None and item["accepted"] != (crn in changed)
        ]
        clean = {key: value for key, value in submission.items() if key != "_data"}
        result: dict[str, Any]
        if submission["status"] == "uncertain" or contradicted:
            result = _outcome({**clean, "status": "uncertain"}, None)
        elif readback["matches_requested"] and submission["status"] == "acknowledged":
            result = _outcome(submission, True)
        elif not added and not dropped:
            result = {"status": "rejected", "performed": False, "submission": clean}
        else:
            result = {"status": "partial", "performed": True, "submission": clean}
        if contradicted:
            result["contradicted_crns"] = contradicted
        return {**result, "per_crn_reported": reported, "readback": readback}

    fields = {"term": str(semester_id), "add": sorted(add), "drop": sorted(drop), "before": current}
    return gated_write(action="submit_course_registration", fields=fields, preview=preview,
                       confirm=confirm, code=code, message=message, perform=perform)


# -- graduation ceremony ------------------------------------------------------

def _ceremony_body(obs: Any, name: str) -> dict[str, Any]:
    from .registration_draft import require_success
    return require_success(obs.api_get(CEREMONY_PATH + name), "graduation ceremony " + name)


def ceremony_attendance(obs: Any) -> bool | None:
    value = _ceremony_body(obs, "KatilimDurumu").get("mezuniyetToreniKatilimDurumu")
    return value if type(value) is bool else None


def ceremony_period(obs: Any) -> dict[str, Any]:
    """The application period, or {} when OBS says there is none for this student."""
    payload = obs.api_get(CEREMONY_PATH + "BasvuruDonemi")
    if not isinstance(payload, dict) or payload.get("statusCode") != 0:
        return {}
    period = payload.get("mezuniyetToreniBasvuruDonemi")
    return period if isinstance(period, dict) else {}


def ceremony_guests(obs: Any) -> list[dict[str, Any]]:
    rows = _ceremony_body(obs, "MisafirListesi").get("mezuniyetMisafirListesi")
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise ObsError("OBS returned an unrecognized ceremony guest list.")
    return [{
        "guest_id": row.get("id"), "first_name": row.get("ad"), "last_name": row.get("soyad"),
        "place": row.get("mekanBilgisi"), "invited_by": row.get("davetEdenAdSoyad"),
    } for row in rows if isinstance(row, dict)]


def ceremony_places(obs: Any) -> list[dict[str, Any]]:
    rows = _ceremony_body(obs, "MekanListesi").get("mezuniyetMekanBilgisiList")
    if not isinstance(rows, list):
        return []
    return [{"place_id": row.get("mekanId"), "name": row.get("mekanAdi")} for row in rows if isinstance(row, dict)]


def _period_open(period: dict[str, Any]) -> None:
    if period.get("basvuruOlusturabilir") is not True:
        raise ObsError("OBS does not accept ceremony applications in the current period. Nothing was sent.")


def set_ceremony_attendance(obs: Any, *, attend: bool, confirm: bool, code: str | None) -> dict[str, Any]:
    require_enabled(CEREMONY_WRITES_ENV, "OBS graduation ceremony writes")
    _period_open(ceremony_period(obs))
    current = ceremony_attendance(obs)
    preview = {"attend": attend, "current_attend": current, "source_url": obs.base_url + ATTENDANCE_PATH}
    if current is attend:
        return {"action": "set_ceremony_attendance", **preview, "status": "unchanged", "performed": False,
                "retry_performed": False}
    message = "\n".join([
        "İTÜ MCP, OBS'de mezuniyet törenine katılım bildiriminizi değiştirmek üzere.",
        "",
        f"Yeni bildirim: {'Katılacağım' if attend else 'Katılmayacağım'}",
        f"Şu anki bildirim: {'Katılacağım' if current else 'Katılmayacağım' if current is False else 'seçilmemiş'}",
        "Onaylıyor musunuz?",
    ])

    def perform() -> dict[str, Any]:
        submission = send_once(obs, "POST", ATTENDANCE_PATH, {"katilimDurumu": attend})
        try:
            after = ceremony_attendance(obs)
            readback = {"status": "read", "attend": after, "matches_requested": after is attend}
        except (NinovaError, requests.RequestException, ValueError, TypeError):
            after = None
            readback = {"status": "unavailable", "matches_requested": None}
        matches = readback["matches_requested"]
        if submission["status"] == "rejected":
            matches = False if after is current else None
        return {**_outcome(submission, matches), "readback": readback}

    return gated_write(action="set_ceremony_attendance", fields={"attend": attend, "current": current},
                       preview=preview, confirm=confirm, code=code, message=message, perform=perform)


def _guest_name(value: str, name: str) -> str:
    text = " ".join(str(value).split())
    if not text or len(text) > MAX_GUEST_NAME or any(not ch.isprintable() for ch in text):
        raise ObsError(f"{name} must be 1-{MAX_GUEST_NAME} printable characters. Nothing was sent.")
    return text


def _same_name(a: Any, b: str) -> bool:
    return isinstance(a, str) and " ".join(a.split()).casefold() == b.casefold()


def add_ceremony_guest(
    obs: Any, *, first_name: str, last_name: str, place_id: int, confirm: bool, code: str | None,
) -> dict[str, Any]:
    require_enabled(CEREMONY_WRITES_ENV, "OBS graduation ceremony writes")
    first = _guest_name(first_name, "first_name")
    last = _guest_name(last_name, "last_name")
    _period_open(ceremony_period(obs))
    places = ceremony_places(obs)
    place = next((row for row in places if row["place_id"] == place_id), None)
    if place is None:
        raise ObsError("place_id is not in the OBS ceremony place list. Nothing was sent.")
    before = ceremony_guests(obs)
    before_ids = sorted(str(row["guest_id"]) for row in before)
    preview = {"guest": {"first_name": first, "last_name": last, "place_id": place_id, "place": place["name"]},
               "guest_count_before": len(before), "source_url": obs.base_url + ADD_GUEST_PATH}
    message = "\n".join([
        "İTÜ MCP, OBS'de mezuniyet törenine misafir eklemek üzere.",
        "",
        f"Misafir: {_clean(first)} {_clean(last)}",
        f"Tribün: {_clean(place['name'])}",
        f"Şu anki misafir sayısı: {len(before)}",
        "Onaylıyor musunuz?",
    ])

    def perform() -> dict[str, Any]:
        submission = send_once(obs, "POST", ADD_GUEST_PATH, {"ad": first, "soyad": last, "mekanId": place_id})
        try:
            after = ceremony_guests(obs)
            new = [row for row in after if str(row["guest_id"]) not in before_ids]
            found = [row for row in new if _same_name(row["first_name"], first) and _same_name(row["last_name"], last)]
            matches: bool | None = bool(found)
            readback = {"status": "read", "matches_requested": matches, "new_guest_ids": [row["guest_id"] for row in found]}
            if submission["status"] == "rejected":
                matches = False if not new else None
        except (NinovaError, requests.RequestException, ValueError, TypeError):
            matches = None
            readback = {"status": "unavailable", "matches_requested": None}
        return {**_outcome(submission, matches), "readback": readback}

    fields = {"first": first, "last": last, "place": place_id, "before": before_ids}
    return gated_write(action="add_ceremony_guest", fields=fields, preview=preview,
                       confirm=confirm, code=code, message=message, perform=perform)


def delete_ceremony_guest(obs: Any, *, guest_id: int, confirm: bool, code: str | None) -> dict[str, Any]:
    require_enabled(CEREMONY_WRITES_ENV, "OBS graduation ceremony writes")
    _period_open(ceremony_period(obs))
    before = ceremony_guests(obs)
    guest = next((row for row in before if row["guest_id"] == guest_id), None)
    if guest is None:
        raise ObsError("guest_id is not in the OBS ceremony guest list. Nothing was sent.")
    preview = {"guest": guest, "source_url": obs.base_url + DELETE_GUEST_PATH}
    message = "\n".join([
        "İTÜ MCP, OBS'de mezuniyet töreni misafirinizi SİLMEK üzere.",
        "",
        f"Misafir: {_clean(guest['first_name'])} {_clean(guest['last_name'])}",
        f"Tribün: {_clean(guest['place'])}",
        "Onaylıyor musunuz?",
    ])

    def perform() -> dict[str, Any]:
        submission = send_once(obs, "POST", DELETE_GUEST_PATH, {"id": guest_id})
        try:
            present = any(row["guest_id"] == guest_id for row in ceremony_guests(obs))
            readback = {"status": "read", "matches_requested": not present}
            matches: bool | None = not present
            if submission["status"] == "rejected":
                matches = False if present else None
        except (NinovaError, requests.RequestException, ValueError, TypeError):
            matches = None
            readback = {"status": "unavailable", "matches_requested": None}
        return {**_outcome(submission, matches), "readback": readback}

    return gated_write(action="delete_ceremony_guest", fields={"guest": guest_id, "name": [
        guest["first_name"], guest["last_name"]]}, preview=preview, confirm=confirm, code=code,
        message=message, perform=perform)


# -- reads used by the write tools' companions ---------------------------------
# Kept here as functions so the ObsClient surface stays unchanged.

def recheck_registration_draft(obs: Any) -> dict[str, Any]:
    """Ask OBS to recheck the saved draft (the SPA's "Taslak Kontrol" GET).

    It reruns eligibility on the CRNs already saved and stores the new
    verdicts; it never changes which CRNs are saved. It shares the CRN
    checker's lock and two-second spacing, and a busy answer is reported, not
    retried.
    """
    import time

    from .obs_registration_api import _check_was_busy

    draft = obs.get_registration_draft()
    term = draft.get("term_code") if isinstance(draft, dict) else None
    if not isinstance(term, str) or not re.fullmatch(r"[0-9]{6}", term):
        raise ObsError("OBS did not identify a valid draft term.")
    if draft.get("draft_exists") is not True:
        return {"term_code": term, "status": "no_saved_draft", "check": None, "draft": draft}
    with obs._registration_check_lock:
        if obs._last_registration_check is not None:
            delay = 2.0 - (time.monotonic() - obs._last_registration_check)
            if delay > 0:
                time.sleep(delay)
        try:
            payload = obs.api_get(DRAFT_PATH + "TaslakKontrol/" + term)
        finally:
            obs._last_registration_check = time.monotonic()
    if not isinstance(payload, dict) or type(payload.get("statusCode")) is not int:
        raise ObsError("OBS draft check returned an unrecognized response.")
    check = {"status_code": payload["statusCode"], "result_code": _result_code(payload.get("resultCode"))}
    if payload["statusCode"] != 0:
        busy = _check_was_busy(payload)
        return {"term_code": term, "status": "busy" if busy else "rejected", "check": check, "draft": draft,
                "next_step": "OBS is still processing an earlier check; wait a minute before asking again."
                if busy else "OBS refused the check; the saved verdicts below are unchanged."}
    return {"term_code": term, "status": "checked", "check": check, "draft": obs.get_registration_draft()}


def _strip_envelope(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if key not in ("statusCode", "resultCode", "resultMessage")}


def registration_draft_crn_list(obs: Any) -> dict[str, Any]:
    """OBS's own list of CRNs saved in the draft (KayitliTaslakCRNListesi)."""
    from .registration_draft import require_success

    term = obs.get_registration_draft().get("term_code")
    if not isinstance(term, str) or not re.fullmatch(r"[0-9]{6}", term):
        raise ObsError("OBS did not identify a valid draft term.")
    payload = require_success(obs.api_get(DRAFT_PATH + "KayitliTaslakCRNListesi/" + term), "draft CRN list")
    return {"term_code": term, **_strip_envelope(payload)}


def contact_types(obs: Any) -> dict[str, Any]:
    from .registration_draft import require_success
    return _strip_envelope(require_success(obs.api_get(CONTACT_TYPES_PATH), "contact types"))


def ceremony_guest_ticket(obs: Any, guest_id: int) -> dict[str, Any]:
    ticket = _ceremony_body(obs, f"MisafirBilet/{int(guest_id)}").get("mezuniyetMisafirBilet")
    if not isinstance(ticket, dict):
        raise ObsError("OBS returned no ticket for this guest.")
    return {"guest_id": guest_id, "ticket": ticket}


# -- profile: contact information and photo --------------------------------------

MAX_CONTACT_VALUE = 200
_EMAIL_RE = re.compile(r"^([a-zA-Z0-9_\-\.]+)@([a-zA-Z0-9_\-\.]+)\.([a-zA-Z]{2,5})$")
_URL_RE = re.compile(
    r"^(http://www\.|https://www\.|http://|https://)?[a-z0-9]+([\-\.]{1}[a-z0-9]+)*\.[a-z]{2,5}(:[0-9]{1,5})?(/.*)?$")


def _contact_type_list(obs: Any) -> list[dict[str, Any]]:
    rows = contact_types(obs).get("iletisimTipiList")
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _contacts(obs: Any) -> list[dict[str, Any]]:
    from .registration_draft import require_success

    rows = require_success(obs.api_get(CONTACTS_PATH), "contact information").get("iletisimBilgiList")
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise ObsError("OBS returned an unrecognized contact list.")
    return [{
        "contact_id": row.get("id"), "contact_type_id": row.get("iletisimTipiId"),
        "value": row.get("degeri"), "primary": row.get("birincilMi"),
    } for row in rows if isinstance(row, dict)]


def _check_contact_value(kind: dict[str, Any], value: str) -> str:
    """The same checks the profile page applies before it lets the user save."""
    text = str(value).strip()
    if not text or len(text) > MAX_CONTACT_VALUE or any(not ch.isprintable() for ch in text):
        raise ObsError(f"value must be 1-{MAX_CONTACT_VALUE} printable characters. Nothing was sent.")
    group = kind.get("grupAnahtari")
    if group == "telefon-bilgisi" and not text.isdigit():
        raise ObsError("A phone number may contain digits only. Nothing was sent.")
    if group == "elektronik-iletisim-bilgisi":
        email = kind.get("iletisimTipiAnahtari") == "email-elektronik-iletisim-bilgisi"
        if not (_EMAIL_RE if email else _URL_RE).match(text):
            raise ObsError(("Not a valid e-mail address." if email else "Not a valid web address.") + " Nothing was sent.")
    return text


def _type_name(kind: dict[str, Any]) -> str:
    return str(kind.get("iletisimTipiAdiTR") or kind.get("iletisimTipiAdi") or kind.get("iletisimTipiAnahtari")
               or kind.get("id"))


def save_contact(
    obs: Any, *, contact_type_id: int, value: str, primary: bool, contact_id: int | None,
    confirm: bool, code: str | None,
) -> dict[str, Any]:
    """Add a contact (contact_id None) or edit one; body as the profile page sends it."""
    require_enabled(PROFILE_WRITES_ENV, "OBS profile writes")
    kind = next((row for row in _contact_type_list(obs) if row.get("id") == contact_type_id), None)
    if kind is None:
        raise ObsError("contact_type_id is not in the OBS contact type list. Nothing was sent.")
    text = _check_contact_value(kind, value)
    before = _contacts(obs)
    current = None
    if contact_id is not None:
        current = next((row for row in before if row["contact_id"] == contact_id), None)
        if current is None:
            raise ObsError("contact_id is not in the OBS contact list. Nothing was sent.")
    before_ids = sorted(str(row["contact_id"]) for row in before)
    preview = {"contact": {"contact_id": contact_id, "contact_type_id": contact_type_id, "type": _type_name(kind),
                           "value": text, "primary": primary},
               "current": current, "source_url": obs.base_url + SAVE_CONTACT_PATH}
    message = "\n".join([
        "İTÜ MCP, OBS'deki iletişim bilginizi " + ("DEĞİŞTİRMEK" if current else "EKLEMEK") + " üzere.",
        "",
        f"Tür: {_clean(_type_name(kind))}",
        f"Yeni değer: {_clean(text)}" + (" (birincil)" if primary else ""),
        *([f"Şu anki değer: {_clean(current['value'])}"] if current else []),
        "Onaylıyor musunuz?",
    ])

    def perform() -> dict[str, Any]:
        body = {"Id": contact_id or 0, "IletisimTipiId": contact_type_id, "Degeri": text, "BirincilMi": primary}
        submission = send_once(obs, "POST", SAVE_CONTACT_PATH, body)
        try:
            after = _contacts(obs)
        except (NinovaError, requests.RequestException, ValueError, TypeError):
            return {**_outcome(submission, None), "readback": {"status": "unavailable", "matches_requested": None}}
        if contact_id is not None:
            rows = [row for row in after if row["contact_id"] == contact_id]
        else:
            rows = [row for row in after if str(row["contact_id"]) not in before_ids]
        found = [row for row in rows if row["value"] == text and row["contact_type_id"] == contact_type_id]
        matches: bool | None = bool(found)
        if submission["status"] == "rejected":
            unchanged = sorted(map(str, (r["contact_id"] for r in after))) == before_ids and (
                current is None or current in after)
            matches = False if unchanged else None
        readback = {"status": "read", "matches_requested": bool(found),
                    "contact_ids": [row["contact_id"] for row in found]}
        return {**_outcome(submission, matches), "readback": readback}

    fields = {"id": contact_id, "type": contact_type_id, "value": text, "primary": primary,
              "current": current, "before": before_ids}
    return gated_write(action="save_contact", fields=fields, preview=preview, confirm=confirm, code=code,
                       message=message, perform=perform)


def delete_contact(obs: Any, *, contact_id: int, confirm: bool, code: str | None) -> dict[str, Any]:
    require_enabled(PROFILE_WRITES_ENV, "OBS profile writes")
    before = _contacts(obs)
    current = next((row for row in before if row["contact_id"] == contact_id), None)
    if current is None:
        raise ObsError("contact_id is not in the OBS contact list. Nothing was sent.")
    preview = {"contact": current, "source_url": obs.base_url + DELETE_CONTACT_PATH}
    message = "\n".join([
        "İTÜ MCP, OBS'deki bir iletişim bilginizi SİLMEK üzere.",
        "",
        f"Silinecek değer: {_clean(current['value'])}",
        "Onaylıyor musunuz?",
    ])

    def perform() -> dict[str, Any]:
        submission = send_once(obs, "POST", DELETE_CONTACT_PATH, {"id": contact_id})
        try:
            present = any(row["contact_id"] == contact_id for row in _contacts(obs))
        except (NinovaError, requests.RequestException, ValueError, TypeError):
            return {**_outcome(submission, None), "readback": {"status": "unavailable", "matches_requested": None}}
        matches: bool | None = not present
        if submission["status"] == "rejected":
            matches = False if present else None
        return {**_outcome(submission, matches), "readback": {"status": "read", "matches_requested": not present}}

    return gated_write(action="delete_contact", fields={"id": contact_id, "current": current}, preview=preview,
                       confirm=confirm, code=code, message=message, perform=perform)


def sync_profile_photo(obs: Any, *, confirm: bool, code: str | None) -> dict[str, Any]:
    """Ask OBS to fetch the student photo again from İTÜ's records (the profile page button).

    OBS gives no way to see where the photo came from, so the readback only
    proves that a photo can be read afterwards.
    """
    require_enabled(PROFILE_WRITES_ENV, "OBS profile writes")
    preview = {"source_url": obs.base_url + PHOTO_SYNC_PATH,
               "note": "Replaces the OBS profile photo with the one in İTÜ's central records."}
    message = "\n".join([
        "İTÜ MCP, OBS profil fotoğrafınızı İTÜ kayıtlarındaki fotoğrafla güncellemek üzere.",
        "Onaylıyor musunuz?",
    ])

    def perform() -> dict[str, Any]:
        submission = send_once(obs, "GET", PHOTO_SYNC_PATH, None)
        try:
            photo = obs.api_get(PHOTO_PATH)
            readable = isinstance(photo, dict) and photo.get("statusCode") == 0
        except (NinovaError, requests.RequestException, ValueError, TypeError):
            readable = None
        matches = readable if submission["status"] != "rejected" else (False if readable is not None else None)
        return {**_outcome(submission, matches),
                "readback": {"status": "read" if readable is not None else "unavailable", "photo_readable": readable,
                             "matches_requested": readable}}

    return gated_write(action="sync_profile_photo", fields={}, preview=preview, confirm=confirm, code=code,
                       message=message, perform=perform)
