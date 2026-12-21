"""OBS student endpoints the SPA reads that the first OBS tools did not use.

Paths, parameters and the fields read here come from the OBS student SPA's
own JavaScript (``/ogrenci/js/app.*.js`` and its page chunks); every one is a
GET. They are called through ``obs.api_get`` so the pinned ``ObsClient``
surface stays as it is, like ``registration_draft`` does.

Each function returns the reduced answer a tool gives; the free text OBS
sends (announcements, menu links, survey names) is marked untrusted.
"""

from __future__ import annotations

import re

from typing import Any

from .course_resolver import match_obs, obs_course_reference
from .obs_errors import ObsError
from .obs_semesters import pick_semester
from .output_shape import reduce_obs, term_reference
from .parsing import normalize_lookup_text
from .registration_draft import REASONS

API = "/api/ogrenci/"
REQUESTS_PATH = API + "Sinif/DersKayitIstekleri"
REGISTRATION_TIME_PATH = API + "Takvim/KayitZamaniKontrolu"
ANNOUNCEMENT_LIST_PATH = API + "Duyuru/Liste/"
ANNOUNCEMENT_DETAIL_PATH = API + "Duyuru/Detay/"
SURVEY_PATH = API + "sinif/SinifAnketBilgileri/"
CLASS_DISTRIBUTION_PATH = API + "Sinif/SinifNotDagilimi/"
GROUP_COURSES_PATH = API + "GrupDersBilgi/"
GRADUATION_PATHS = {
    "primary": API + "BirincilMezuniyetimeNeKaldi",
    "secondary": API + "IkincilMezuniyetimeNeKaldi",
}
MICROCREDENTIAL_PATH = API + "Belgeler/MikroKrediOnizleme"
CALENDAR_TYPES_PATH = API + "Takvim/AkademikTakvimTipiListesi"
CALENDAR_TERMS_PATH = API + "Takvim/DonemListesi/"
CALENDAR_DETAIL_PATH = API + "Takvim/AkademikTakvimDetay/"
IDENTITY_PATH = API + "OgrenciYetkiListesi"
CLOSED_MENUS_PATH = API + "KapaliMenuListesi"
PROCESS_PERMISSIONS_PATH = API + "SurecYonetimiYetkiKontrol"
CEREMONY_PERIOD_PATH = API + "MezuniyetToreni/BasvuruDonemi"
CEREMONY_STATUS_PATH = API + "MezuniyetToreni/KatilimDurumu"
CEREMONY_GUESTS_PATH = API + "MezuniyetToreni/MisafirListesi"
CEREMONY_PLACES_PATH = API + "MezuniyetToreni/MekanListesi"

UNTRUSTED = "untrusted_external_content"
MAX_ANNOUNCEMENTS = 50
MAX_HISTORY = 100

# The OBS sidebar slugs (app.js menu), with the itu-mcp tool that reads the same data.
MENU_NAMES: dict[str, tuple[str, str | None]] = {
    "Home": ("Ana Görünüm", None),
    "KisiselBilgiler": ("Kişisel Bilgiler", "obs_get(kind='profile')"),
    "Takvim": ("Takvim", None),
    "DersTakvimi": ("Ders Takvimi", "obs_get_schedule"),
    "FinalTakvimi": ("Final Takvimi", "get_personal_exam_calendar"),
    "AkademikTakvim": ("Akademik Takvim", "obs_get(kind='academic_calendar')"),
    "NotBilgileri": ("Not Bilgileri", None),
    "DonemIciNotlari": ("Dönem İçi Notları", "obs_get_course_grades"),
    "DonemSonuNotlari": ("Dönem Sonu Notları", "obs_get_course_grades"),
    "Yoklama": ("Sınıf Yoklama Bilgisi", "obs_get_attendance"),
    "AkademikDurum": ("Akademik Durum", "obs_get_graduation_remaining"),
    "DersKayitIslemleri": ("Ders Kayıt İşlemleri", None),
    "DersKayit": ("Ders Kayıt", None),
    "DersKayitIslemGecmisi": ("Ders Kayıt İşlem Geçmişi", "obs_get(kind='registration_history')"),
    "DersKayitTaslak": ("Ders Kayıt Taslak", "obs_get_registration_draft"),
    "KayitliDersler": ("Kayıtlı Dersler", "obs_list_registered_courses"),
    "DersKayitDurumu": ("Ders Kayıt Durumu", "obs_get_registration_status"),
    "StajBilgileri": ("Staj Bilgileri", "obs_get(kind='internships')"),
    "Belgeler": ("Belgeler", None),
    "TranskriptOnizleme": ("Transkript Önizleme", "obs_download(kind='transcript')"),
    "MikroKrediOnizleme": ("Mikrokredi Önizleme", "obs_download(kind='microcredential')"),
    "MezuniyetIslemleri": ("Mezuniyet İşlemleri", None),
    "MezuniyetimeNeKaldi": ("Mezuniyetime Ne Kaldı?", "obs_get_graduation_remaining"),
    "MezuniyetToreniKatilim": ("Mezuniyet Töreni Katılım", "obs_get(kind='graduation_ceremony')"),
    "DanismanBilgileri": ("Danışman Bilgileri", "obs_get(kind='advisor')"),
    "KatkiPayiIslemleri": ("Katkı Payı İşlemleri", None),
    "BorcBilgisi": ("Borç Bilgisi", "obs_get_graduation_remaining"),
}


def _html_text(value: Any) -> str | None:
    """Visible text of an OBS HTML fragment, or ``None`` when there is none."""
    if value in (None, ""):
        return None
    from .text_extract import _html_to_text

    return _html_to_text(str(value)) or None


def _rows(payload: Any, key: str) -> list[dict[str, Any]]:
    value = payload.get(key) if isinstance(payload, dict) else None
    if isinstance(value, dict):  # the identity list arrives as an object of rows
        value = list(value.values())
    return [row for row in value or [] if isinstance(row, dict)]


def _compact(row: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in row.items() if value not in (None, "", [], {})}


def _require_ok(payload: Any, what: str) -> dict[str, Any]:
    """The payload, or an ``ObsError`` with OBS's own message when it reports a failure."""
    if not isinstance(payload, dict):
        raise ObsError(f"OBS returned no {what}.")
    status = payload.get("statusCode")
    if status not in (None, 0, "0"):
        message = payload.get("resultMessage") or payload.get("resultCode") or status
        raise ObsError(f"OBS could not read {what}: {message}")
    return payload


# -- add/drop request history -------------------------------------------------


def _crn_results(items: Any) -> list[dict[str, Any]]:
    results = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        code = item.get("resultCode")
        # The SPA shows statusCode 1 as the failure and anything else as done.
        ok = str(item.get("statusCode")) != "1"
        entry: dict[str, Any] = {"crn": str(item.get("crn")) if item.get("crn") is not None else None, "ok": ok}
        if code and not ok:
            entry["result_code"] = code
            if code in REASONS:
                entry["reason"] = REASONS[code]
        details = reduce_obs(item.get("resultData"))
        if not ok and details:
            entry["details"] = details
        results.append(_compact(entry))
    return results


def _crn_list(value: Any) -> list[str]:
    return [str(item) for item in value or [] if item not in (None, "")]


def registration_history(obs: Any, *, limit: int = 20) -> dict[str, Any]:
    """The student's add/drop requests, newest first, with each CRN's outcome."""
    payload = obs.api_get(REQUESTS_PATH)
    if not isinstance(payload, dict):
        raise ObsError("OBS returned no registration request history.")
    requests = []
    for row in _rows(payload, "dersKayitIstekListesi"):
        body = row.get("requestBody") if isinstance(row.get("requestBody"), dict) else {}
        response = row.get("responseBody") if isinstance(row.get("responseBody"), dict) else {}
        added = _crn_results(response.get("ecrnResultList"))
        dropped = _crn_results(response.get("scrnResultList"))
        entry: dict[str, Any] = {
            "time": row.get("timeStamp"),
            "requested_add": _crn_list(body.get("ecrn")),
            "requested_drop": _crn_list(body.get("scrn")),
            "add_results": added,
            "drop_results": dropped,
            "failed_count": sum(1 for item in added + dropped if not item["ok"]),
        }
        code = response.get("resultCode")
        if code and str(response.get("statusCode")) not in ("0", "None"):
            entry["response_code"] = code
        # identityNumber is the student's own id: never shown.
        requests.append(entry)
    requests.sort(key=lambda item: str(item.get("time") or ""), reverse=True)
    limit = max(1, min(int(limit), MAX_HISTORY))
    result: dict[str, Any] = {
        "count": len(requests),
        "returned": min(len(requests), limit),
        "requests": requests[:limit],
        "note": "ok=false marks a CRN OBS refused; reason is the meaning of its result_code.",
        "source": obs.base_url + REQUESTS_PATH,
    }
    if payload.get("resultCode") == "ERRLoad":
        result["load_error"] = "OBS could not load the request history (ERRLoad)."
    return result


def registration_time_check(obs: Any) -> Any:
    """The SPA's registration-time check; its shape is passed on reduced."""
    return reduce_obs(obs.api_get(REGISTRATION_TIME_PATH))


# -- announcements ------------------------------------------------------------


def announcement_language(english: bool) -> str:
    # The SPA sends "tr-tr" for Turkish and "en-US" for English.
    return "en-US" if english else "tr-tr"


def list_announcements(obs: Any, *, english: bool = False, limit: int = 30) -> dict[str, Any]:
    language = announcement_language(english)
    payload = _require_ok(obs.api_get(f"{ANNOUNCEMENT_LIST_PATH}{language}/duyuru"), "the announcements")
    items = []
    for row in _rows(payload, "duyuruOzetList"):
        items.append(_compact({
            "announcement_id": row.get("id"),
            "title": row.get("baslik"),
            "date": row.get("baslangicTarihi"),
            "end": row.get("bitisTarihi"),
            "type": row.get("duyuruTipiAdi"),
            "summary": _html_text(row.get("ozet")),
            # The SPA pages that show the announcement on top (route names).
            "shown_on_pages": row.get("etiketAnahtarListesi"),
        }))
    items.sort(key=lambda item: str(item.get("date") or ""), reverse=True)
    limit = max(1, min(int(limit), MAX_ANNOUNCEMENTS))
    return {
        "language": language,
        "count": len(items),
        "announcements": items[:limit],
        "note": "Pass announcement_id for the full text.",
        "source": obs.base_url + ANNOUNCEMENT_LIST_PATH + language + "/duyuru",
        UNTRUSTED: True,
    }


def get_announcement(obs: Any, announcement_id: int | str) -> dict[str, Any]:
    payload = _require_ok(obs.api_get(f"{ANNOUNCEMENT_DETAIL_PATH}{announcement_id}"), "the announcement")
    row = payload.get("duyuru") if isinstance(payload.get("duyuru"), dict) else {}
    if not row:
        raise ObsError(f"OBS announcement not found: {announcement_id}")
    return {
        "announcement": _compact({
            "announcement_id": row.get("id") or announcement_id,
            "title": row.get("baslik"),
            "date": row.get("baslangicTarihi"),
            "end": row.get("bitisTarihi"),
            "type": row.get("duyuruTipiAdi"),
            "body": _html_text(row.get("icerik")),
        }),
        "source": obs.base_url + ANNOUNCEMENT_DETAIL_PATH + str(announcement_id),
        UNTRUSTED: True,
    }


# -- course evaluation surveys ------------------------------------------------


def _crn_of(row: dict[str, Any]) -> str | None:
    # The SPA tries these spellings in this order.
    for key in ("crn", "CRN", "crN", "cRn", "cRN"):
        if row.get(key) not in (None, ""):
            return str(row[key])
    return None


def _survey_link(row: dict[str, Any]) -> tuple[str | None, str | None]:
    url = next((row[key] for key in ("AnketURL", "anketURL", "anketUrl", "anketurl") if row.get(key)), None)
    name = next((row[key] for key in ("AnketAdi", "anketAdi") if row.get(key)), None)
    return url, name


_SURVEY_KNOWN_KEYS = {"crn", "CRN", "crN", "cRn", "cRN", "AnketURL", "anketURL", "anketUrl", "anketurl", "AnketAdi", "anketAdi"}


def course_surveys(obs: Any, *, semester: Any = None, course: Any = None) -> dict[str, Any]:
    """Which registered courses of a term have an open evaluation survey."""
    resolved = obs.resolve_semester(semester)
    semester_id = resolved["akademikDonemId"]
    registered = _rows(obs.list_registered_courses(semester_id), "kayitSinifResultList")
    if course not in (None, ""):
        _tier, registered = match_obs(str(course), registered)
        if not registered:
            raise ObsError(f"No registered OBS course matches {course!r} in this term.")
    payload = _require_ok(obs.api_get(f"{SURVEY_PATH}{semester_id}"), "the course surveys")
    surveys: dict[str, dict[str, Any]] = {}
    for row in _rows(payload, "sinifAnketList"):
        crn = _crn_of(row)
        url, name = _survey_link(row)
        if crn and url:
            extra = reduce_obs({key: value for key, value in row.items() if key not in _SURVEY_KNOWN_KEYS})
            surveys[crn] = _compact({"survey_name": name, "survey_url": url, "other_fields": extra or None})
    courses = []
    for row in registered:
        crn = str(row.get("crn")) if row.get("crn") is not None else None
        found = surveys.get(crn or "")
        courses.append({**obs_course_reference(row), "survey_open": found is not None, **(found or {})})
    return {
        "semester": term_reference(resolved),
        "open_count": sum(1 for item in courses if item["survey_open"]),
        "courses": courses,
        "note": (
            "survey_open means OBS lists a survey link for the course. OBS does not say whether the "
            "student already filled it in; a course without a link has no survey now."
        ),
        "source": obs.base_url + SURVEY_PATH + str(semester_id),
        UNTRUSTED: True,
    }


# -- class grade distribution, elective group courses ----------------------------


def class_grade_distribution(obs: Any, semester_id: Any, crn: Any) -> Any:
    term, number = str(semester_id).strip(), str(crn).strip()
    if not (term.isdigit() and number.isdigit()):
        raise ObsError("The class grade distribution needs a numeric term id and CRN.")
    payload = obs.api_get(f"{CLASS_DISTRIBUTION_PATH}{term}/{number}")
    if isinstance(payload, dict) and payload.get("resultCode") == "ERRNotDagilimYok":
        # OBS publishes the distribution only after letter grades are given.
        return {"published": False, "message": "OBS has not published a grade distribution for this class yet."}
    payload = _require_ok(payload, "the class grade distribution")
    return reduce_obs(payload.get("sinifNotDagilimList"))


def group_courses(obs: Any, group_id: int) -> dict[str, Any]:
    payload = _require_ok(obs.api_get(f"{GROUP_COURSES_PATH}{int(group_id)}"), "the course group")
    courses = [
        _compact({
            "course_code": row.get("dersKodu"),
            "name": row.get("dersAdi") or row.get("dersAdiTR") or row.get("dersAdiEN"),
            "credit": row.get("kredisi"),
            "ects": row.get("aktsKredisi"),
            "theory": row.get("teorik"),
            "practice": row.get("uygulama"),
            "lab": row.get("lab"),
        })
        for row in _rows(payload, "grupDersBilgiList")
    ]
    return {
        "group_id": int(group_id),
        "count": len(courses),
        "courses": courses,
        "source": obs.base_url + GROUP_COURSES_PATH + str(int(group_id)),
    }


# -- graduation (primary / secondary program) -------------------------------------


def program_graduation(obs: Any, program: str) -> dict[str, Any]:
    path = GRADUATION_PATHS.get(program)
    if path is None:
        raise ObsError("program must be 'primary' or 'secondary'.")
    return _require_ok(obs.api_get(path), f"the {program} program graduation status")


# -- academic calendar ----------------------------------------------------------


def _pick_calendar_type(types: list[dict[str, Any]], wanted: Any) -> dict[str, Any]:
    if not types:
        raise ObsError("OBS lists no academic calendar types.")
    if wanted in (None, ""):
        return types[0]
    text = normalize_lookup_text(str(wanted))
    for row in types:
        if str(row.get("takvimTipiId")) == str(wanted).strip():
            return row
    matches = [
        row for row in types
        if text and any(text in normalize_lookup_text(str(row.get(key) or "")) for key in ("takvimTipAdiTR", "takvimTipAdiEN"))
    ]
    if len(matches) == 1:
        return matches[0]
    names = ", ".join(str(row.get("takvimTipAdiTR") or row.get("takvimTipiId")) for row in types)
    raise ObsError(f"Calendar type {wanted!r} {'is ambiguous' if matches else 'not found'}. Types: {names}")


def _type_label(row: dict[str, Any]) -> dict[str, Any]:
    return _compact({"id": row.get("takvimTipiId"), "name": row.get("takvimTipAdiTR"), "name_en": row.get("takvimTipAdiEN")})


def academic_calendar(obs: Any, *, calendar_type: Any = None, semester: Any = None) -> dict[str, Any]:
    types = _rows(_require_ok(obs.api_get(CALENDAR_TYPES_PATH), "the calendar types"), "akademikTakvimTipiList")
    chosen_type = _pick_calendar_type(types, calendar_type)
    type_id = chosen_type.get("takvimTipiId")
    terms = _rows(_require_ok(obs.api_get(f"{CALENDAR_TERMS_PATH}{type_id}"), "the calendar terms"), "ogrenciDonemListesi")
    if not terms:
        raise ObsError("OBS lists no terms for this calendar type.")
    # The SPA lists the newest term first and opens it; pick_semester wants oldest first.
    if semester in (None, ""):
        chosen_term = terms[0]
    else:
        wanted = str(semester).strip()
        by_code = [row for row in terms if str(row.get("akademikDonemKodu")) == wanted]
        chosen_term = by_code[0] if by_code else pick_semester(list(reversed(terms)), semester)
    term_id = chosen_term.get("akademikDonemId")
    detail = _require_ok(obs.api_get(f"{CALENDAR_DETAIL_PATH}{term_id}"), "the academic calendar")
    events = [
        _compact({"title": row.get("baslik"), "start": row.get("baslangicTarihi"), "end": row.get("bitisTarihi")})
        for row in _rows(detail, "akademikTakvimDetayList")
    ]
    events.sort(key=lambda item: str(item.get("start") or ""))
    return {
        "calendar_type": _type_label(chosen_type),
        "calendar_types": [_type_label(row) for row in types],
        "semester": term_reference(chosen_term),
        "semesters": [
            _compact({"id": row.get("akademikDonemId"), "name": row.get("akademikDonemAdi") or row.get("akademikDonemAdiEN")})
            for row in terms[:12]
        ],
        "event_count": len(events),
        "events": events,
        "source": obs.base_url + CALENDAR_DETAIL_PATH + str(term_id),
        UNTRUSTED: True,
    }


# -- portal state -----------------------------------------------------------------


def _section(errors: list[dict[str, str]], scope: str, read: Any) -> Any:
    try:
        return read()
    except Exception as exc:  # one failing part must not hide the others
        errors.append({"scope": scope, "error": (str(exc) or type(exc).__name__)[:300]})
        return None


def portal_status(obs: Any) -> dict[str, Any]:
    """Closed OBS menus, extra process links and the student's roles in OBS."""
    errors: list[dict[str, str]] = []

    def closed() -> list[dict[str, Any]]:
        payload = _require_ok(obs.api_get(CLOSED_MENUS_PATH), "the closed menus")
        slugs = payload.get("kapaliMenuListesi") or []
        rows = []
        for slug in slugs if isinstance(slugs, list) else []:
            name, tool = MENU_NAMES.get(str(slug), (None, None))
            rows.append(_compact({"menu": str(slug), "name": name, "related_tool": tool}))
        return rows

    def processes() -> list[dict[str, Any]]:
        payload = _require_ok(obs.api_get(PROCESS_PERMISSIONS_PATH), "the process permissions")
        return [
            # The link carries an identity id that signs the student in: only the key is shown.
            _compact({"key": row.get("yetkiAnahtari")})
            for row in _rows(payload, "surecYetkiList")
        ]

    def roles() -> list[dict[str, Any]]:
        payload = _require_ok(obs.api_get(IDENTITY_PATH), "the student roles")
        # Only the role and program level: student numbers and ids stay out.
        return [
            _compact({
                # OBS appends the student number ("Lisans - 8202..."); drop it.
                "role": re.sub(r"\s*-?\s*\d{6,}\s*", " ", str(row.get("yetkiAdiTR") or row.get("yetkiAdiEN") or "")).strip(" -") or None,
                "program_level": row.get("programSeviyeAnahtari"),
                "active": row.get("aktif"),
                "active_student": row.get("aktifOgrenci"),
            })
            for row in _rows(payload, "kisiYetkiListesi")
        ]

    closed_menus = _section(errors, "closed_menus", closed)
    return {
        "closed_menus": closed_menus,
        "closed_count": len(closed_menus) if isinstance(closed_menus, list) else None,
        "extra_processes": _section(errors, "extra_processes", processes),
        "roles": _section(errors, "roles", roles),
        "errors": errors,
        "note": (
            "closed_menus are the OBS pages switched off for the student right now (for example course "
            "registration outside its window); related_tool reads the same data and may fail meanwhile."
        ),
        UNTRUSTED: True,
    }


# -- graduation ceremony ------------------------------------------------------------


def graduation_ceremony(obs: Any, *, include_guests: bool = False) -> dict[str, Any]:
    """The ceremony application window, the student's answer and the guest count.

    Guest names belong to other people: they are returned only with
    ``include_guests=True``, which the user asks for explicitly.
    """
    errors: list[dict[str, str]] = []
    payload = obs.api_get(CEREMONY_PERIOD_PATH)
    if isinstance(payload, dict) and payload.get("statusCode") not in (None, 0, "0") and not payload.get(
        "mezuniyetToreniBasvuruDonemi"
    ):
        # "Mezuniyet töreni katılımı için başvuru oluşturamazsınız": closed or not eligible, not a failure.
        return {"open": False, "message": payload.get("resultMessage"), "result_code": payload.get("resultCode")}
    payload = _require_ok(payload, "the graduation ceremony period")
    period = payload.get("mezuniyetToreniBasvuruDonemi")
    if not isinstance(period, dict):
        return {
            "open": False,
            "message": "OBS has no graduation ceremony application for this student now.",
            "result_code": payload.get("resultCode"),
        }
    result: dict[str, Any] = {
        "open": True,
        "can_apply": period.get("basvuruOlusturabilir"),
        "application_window": _compact({"start": period.get("basvuruBaslangicTarihi"), "end": period.get("basvuruBitisTarihi")}),
        "ticket_window": _compact({
            "start": period.get("biletOlusturmaBaslangicTarihi"), "end": period.get("biletOlusturmaBitisTarihi"),
        }),
        "can_view_tickets": period.get("biletGoruntuleyebilir"),
        "max_guests": period.get("maxMisafirSayisi"),
    }
    status = _section(errors, "status", lambda: _require_ok(obs.api_get(CEREMONY_STATUS_PATH), "the attendance status"))
    if isinstance(status, dict):
        result["attending"] = status.get("mezuniyetToreniKatilimDurumu")
    places = _section(errors, "places", lambda: _rows(
        _require_ok(obs.api_get(CEREMONY_PLACES_PATH), "the ceremony places"), "mezuniyetMekanBilgisiList"))
    if places is not None:
        result["places"] = [row.get("mekanAdi") for row in places if row.get("mekanAdi")]
        # The ids obs_add_ceremony_guest takes; stand names only, nothing personal.
        result["place_options"] = [
            _compact({"place_id": row.get("mekanId"), "name": row.get("mekanAdi")}) for row in places
        ]
    guests = _section(errors, "guests", lambda: _rows(
        _require_ok(obs.api_get(CEREMONY_GUESTS_PATH), "the guest list"), "mezuniyetMisafirListesi"))
    if guests is not None:
        # Guest names belong to other people; only the count is shown.
        result["guest_count"] = len(guests)
        if include_guests:
            result["guests"] = [_compact({
                "guest_id": row.get("id"), "first_name": row.get("ad"), "last_name": row.get("soyad"),
                "place": row.get("mekanBilgisi"),
            }) for row in guests]
    result["errors"] = errors
    result["note"] = (
        "This tool only reads. obs_set_ceremony_attendance, obs_add_ceremony_guest and "
        "obs_delete_ceremony_guest change the application; obs_get_ceremony_guest_ticket reads a ticket."
    )
    return result
