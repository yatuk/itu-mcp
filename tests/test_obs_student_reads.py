"""The OBS student endpoints added from the SPA bundle, against fakes only."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import pytest

from ninova_mcp import obs_student_reads as reads
from ninova_mcp.app_obs import ObsRecordToolsMixin
from ninova_mcp.app_obs_reads import ObsReadToolsMixin
from ninova_mcp.obs_client import ObsError
from ninova_mcp.tool_registry import REMOTE_EXCLUDED_TOOLS, STATEFUL_TOOL_NAMES

TERM = {"akademikDonemId": 7, "akademikDonemKodu": "202520", "akademikDonemAdi": "2025-2026 Bahar"}
REGISTERED = {"statusCode": 0, "kayitSinifResultList": [
    {"sinifId": 31, "crn": 21001, "bransKodu": "MAT", "dersKodu": "201", "dersAdiTR": "Lineer Cebir", "dersAdiEN": "Linear Algebra"},
    {"sinifId": 32, "crn": 21002, "bransKodu": "FIZ", "dersKodu": "102", "dersAdiTR": "Fizik II", "dersAdiEN": "Physics II"},
]}


class FakeObs:
    base_url = "https://obs.itu.edu.tr"

    def __init__(self, responses: dict[str, Any]) -> None:
        self.responses = responses
        self.paths: list[str] = []

    def api_get(self, path: str, *, params: dict[str, Any] | None = None) -> Any:
        self.paths.append(path)
        value = self.responses.get(path)
        if isinstance(value, Exception):
            raise value
        if value is None:
            raise ObsError(f"unexpected path {path}")
        return value

    def resolve_semester(self, semester: Any = None) -> dict[str, Any]:
        return dict(TERM)

    def list_registered_courses(self, semester_id: Any) -> dict[str, Any]:
        return REGISTERED


class App(ObsReadToolsMixin, ObsRecordToolsMixin):
    def __init__(self, obs: FakeObs, state_dir: Path | None = None) -> None:
        self.obs = obs  # type: ignore[assignment]
        self.state_dir = state_dir or Path(".")


def test_registration_history_is_newest_first_with_reasons_and_no_identity_number():
    history = {"statusCode": 0, "dersKayitIstekListesi": [
        {"timeStamp": "2026-09-20T10:00:00", "identityNumber": "12345678901",
         "requestBody": {"ecrn": ["21001"], "scrn": []},
         "responseBody": {"ecrnResultList": [{"crn": "21001", "statusCode": 0, "resultCode": "SCC"}], "scrnResultList": []}},
        {"timeStamp": "2026-09-21T09:30:00", "identityNumber": "12345678901",
         "requestBody": {"ecrn": ["21003", "21004"], "scrn": ["21002"]},
         "responseBody": {
             "ecrnResultList": [
                 {"crn": "21003", "statusCode": 1, "resultCode": "VAL09", "resultData": {"cakCRN": ["21001"]}},
                 {"crn": "21004", "statusCode": 1, "resultCode": "VAL06"},
             ],
             "scrnResultList": [{"crn": "21002", "statusCode": 0}],
         }},
    ]}
    obs = FakeObs({reads.REQUESTS_PATH: history, reads.REGISTRATION_TIME_PATH: {"statusCode": 0, "kayitZamanKontrolResult": {"kayitYapabilir": False}}})
    result = App(obs).obs_get_registration_history(include_time_check=True)
    assert "12345678901" not in repr(result)
    assert [item["time"] for item in result["requests"]] == ["2026-09-21T09:30:00", "2026-09-20T10:00:00"]
    newest = result["requests"][0]
    assert newest["requested_add"] == ["21003", "21004"] and newest["requested_drop"] == ["21002"]
    assert newest["failed_count"] == 2
    conflict = newest["add_results"][0]
    assert conflict == {"crn": "21003", "ok": False, "result_code": "VAL09",
                        "reason": reads.REASONS["VAL09"], "details": {"cakCRN": ["21001"]}}
    assert newest["drop_results"] == [{"crn": "21002", "ok": True}]
    assert result["requests"][1]["add_results"] == [{"crn": "21001", "ok": True}]
    assert result["registration_time_check"] == {"kayitZamanKontrolResult": {"kayitYapabilir": False}}


def test_registration_history_limit_and_time_check_failure():
    rows = [{"timeStamp": f"2026-09-{day:02d}T10:00:00", "requestBody": {"ecrn": [], "scrn": []}, "responseBody": {}}
            for day in range(1, 6)]
    obs = FakeObs({reads.REQUESTS_PATH: {"dersKayitIstekListesi": rows}, reads.REGISTRATION_TIME_PATH: ObsError("closed")})
    result = App(obs).obs_get_registration_history(limit=2, include_time_check=True)
    assert result["count"] == 5 and result["returned"] == 2
    assert result["registration_time_check"] is None and result["registration_time_check_error"] == "closed"


def test_announcement_list_and_detail_are_plain_text_and_untrusted():
    listing = {"statusCode": 0, "duyuruOzetList": [
        {"id": 4, "baslik": "Eski", "baslangicTarihi": "2026-09-01T00:00:00", "duyuruTipiAdi": "Genel",
         "ozet": "<p>eski</p>", "etiketAnahtarListesi": []},
        {"id": 9, "baslik": "Kayıt yenileme", "baslangicTarihi": "2026-12-01T09:00:00", "duyuruTipiAdi": "Kayıt",
         "ozet": "<p>Ders <b>kayıtları</b> başlıyor.</p>", "etiketAnahtarListesi": ["DersKayit"]},
    ]}
    detail = {"statusCode": 0, "duyuru": {"id": 9, "baslik": "Kayıt yenileme", "baslangicTarihi": "2026-12-01T09:00:00",
                                         "icerik": "<div>Ayrıntı <script>x()</script>metni.</div>"}}
    obs = FakeObs({reads.ANNOUNCEMENT_LIST_PATH + "tr-tr/duyuru": listing, reads.ANNOUNCEMENT_DETAIL_PATH + "9": detail,
                   reads.ANNOUNCEMENT_LIST_PATH + "en-US/duyuru": {"statusCode": 0, "duyuruOzetList": []}})
    app = App(obs)
    result = app.obs_get_announcements()
    assert result["untrusted_external_content"] is True
    first = result["announcements"][0]
    assert first == {"announcement_id": 9, "title": "Kayıt yenileme", "date": "2026-12-01T09:00:00", "type": "Kayıt",
                     "summary": "Ders kayıtları başlıyor.", "shown_on_pages": ["DersKayit"]}
    assert app.obs_get_announcements(english=True)["language"] == "en-US"
    body = app.obs_get_announcements(announcement_id=9)
    assert body["announcement"]["body"] == "Ayrıntı metni."
    assert body["untrusted_external_content"] is True


def test_announcement_error_uses_obs_message():
    obs = FakeObs({reads.ANNOUNCEMENT_DETAIL_PATH + "1": {"statusCode": 1, "resultMessage": "Duyuru bulunamadı"}})
    with pytest.raises(ObsError, match="Duyuru bulunamadı"):
        App(obs).obs_get_announcements(announcement_id=1)


def test_course_surveys_are_read_by_term_id_and_joined_on_crn():
    surveys = {"statusCode": 0, "sinifAnketList": [
        {"CRN": "21002", "AnketURL": "https://anket.itu.edu.tr/x", "AnketAdi": "Ders Değerlendirme", "sinifId": 32},
        {"crn": "99999", "anketURL": "https://anket.itu.edu.tr/y"},
    ]}
    obs = FakeObs({reads.SURVEY_PATH + "7": surveys})
    result = App(obs).obs_get_course_surveys()
    assert obs.paths == [reads.SURVEY_PATH + "7"]
    assert result["open_count"] == 1
    by_code = {item["code"]: item for item in result["courses"]}
    assert by_code["MAT 201"]["survey_open"] is False and "survey_url" not in by_code["MAT 201"]
    physics = by_code["FIZ 102"]
    assert (physics["survey_open"], physics["survey_name"], physics["survey_url"]) == (
        True, "Ders Değerlendirme", "https://anket.itu.edu.tr/x")
    assert physics["other_fields"] == {"sinifId": 32}
    only = App(FakeObs({reads.SURVEY_PATH + "7": surveys})).obs_get_course_surveys(course="fizik 2")
    assert [item["code"] for item in only["courses"]] == ["FIZ 102"]
    with pytest.raises(ObsError):
        App(FakeObs({reads.SURVEY_PATH + "7": surveys})).obs_get_course_surveys(course="KIM 101")


def test_academic_calendar_defaults_to_first_type_and_newest_term():
    obs = FakeObs({
        reads.CALENDAR_TYPES_PATH: {"statusCode": 0, "akademikTakvimTipiList": [
            {"takvimTipiId": 1, "takvimTipAdiTR": "Lisans", "takvimTipAdiEN": "Undergraduate"},
            {"takvimTipiId": 2, "takvimTipAdiTR": "Lisansüstü", "takvimTipAdiEN": "Graduate"},
        ]},
        reads.CALENDAR_TERMS_PATH + "1": {"statusCode": 0, "ogrenciDonemListesi": [
            {"akademikDonemId": 302, "akademikDonemAdi": "2025-2026 Bahar", "akademikDonemKodu": "202520"},
            {"akademikDonemId": 301, "akademikDonemAdi": "2025-2026 Güz", "akademikDonemKodu": "202510"},
        ]},
        reads.CALENDAR_TERMS_PATH + "2": {"statusCode": 0, "ogrenciDonemListesi": [
            {"akademikDonemId": 401, "akademikDonemAdi": "2025-2026 Güz", "akademikDonemKodu": "202510"},
        ]},
        reads.CALENDAR_DETAIL_PATH + "302": {"statusCode": 0, "akademikTakvimDetayList": [
            {"baslik": "Final", "baslangicTarihi": "2026-06-01T00:00:00", "bitisTarihi": "2026-06-14T00:00:00"},
            {"baslik": "Derslerin başlaması", "baslangicTarihi": "2026-02-16T00:00:00"},
        ]},
        reads.CALENDAR_DETAIL_PATH + "301": {"statusCode": 0, "akademikTakvimDetayList": []},
        reads.CALENDAR_DETAIL_PATH + "401": {"statusCode": 0, "akademikTakvimDetayList": []},
    })
    app = App(obs)
    result = app.obs_get_academic_calendar()
    assert result["calendar_type"] == {"id": 1, "name": "Lisans", "name_en": "Undergraduate"}
    assert result["semester"]["akademikDonemId"] == 302
    assert [event["title"] for event in result["events"]] == ["Derslerin başlaması", "Final"]
    assert app.obs_get_academic_calendar(semester="202510")["semester"]["akademikDonemId"] == 301
    assert app.obs_get_academic_calendar(calendar_type="lisansustu")["semester"]["akademikDonemId"] == 401
    with pytest.raises(ObsError, match="not found"):
        app.obs_get_academic_calendar(calendar_type="doktora")


def test_portal_status_names_closed_menus_and_hides_numbers():
    obs = FakeObs({
        reads.CLOSED_MENUS_PATH: {"statusCode": 0, "kapaliMenuListesi": ["DersKayit", "BilinmeyenMenu"]},
        reads.PROCESS_PERMISSIONS_PATH: {"statusCode": 0, "surecYetkiList": [{"yetkiAnahtari": "staj", "surecYetkiUrl": "https://x"}]},
        reads.IDENTITY_PATH: {"statusCode": 0, "kisiYetkiListesi": {
            "0": {"ogrenciNo": "150200001", "kisiId": 5, "yetkiAdiTR": "Öğrenci", "programSeviyeAnahtari": "lisans",
                  "aktif": True, "aktifOgrenci": True},
        }},
    })
    result = App(obs).obs_get_portal_status()
    assert result["closed_menus"][0] == {"menu": "DersKayit", "name": "Ders Kayıt"}
    assert result["closed_menus"][1] == {"menu": "BilinmeyenMenu"}
    # The process link signs the student in with an identity id: only the key is shown.
    assert result["extra_processes"] == [{"key": "staj"}]
    assert result["roles"] == [{"role": "Öğrenci", "program_level": "lisans", "active": True, "active_student": True}]
    assert "150200001" not in repr(result) and result["errors"] == []


def test_portal_status_keeps_working_parts():
    obs = FakeObs({reads.CLOSED_MENUS_PATH: {"statusCode": 0, "kapaliMenuListesi": []},
                   reads.PROCESS_PERMISSIONS_PATH: ObsError("down"), reads.IDENTITY_PATH: {"statusCode": 0, "kisiYetkiListesi": []}})
    result = App(obs).obs_get_portal_status()
    assert result["closed_count"] == 0 and result["extra_processes"] is None
    assert result["errors"] == [{"scope": "extra_processes", "error": "down"}]


def test_graduation_ceremony_shows_counts_not_guest_names():
    obs = FakeObs({
        reads.CEREMONY_PERIOD_PATH: {"statusCode": 0, "mezuniyetToreniBasvuruDonemi": {
            "basvuruOlusturabilir": True, "basvuruBaslangicTarihi": "2027-06-01", "basvuruBitisTarihi": "2027-06-10",
            "biletGoruntuleyebilir": False, "maxMisafirSayisi": 2, "davetEdenAdSoyad": "Ada Yılmaz", "davetEdenSicilNo": "150200001"}},
        reads.CEREMONY_STATUS_PATH: {"statusCode": 0, "resultCode": "SCCKatilimDurumu", "mezuniyetToreniKatilimDurumu": True},
        reads.CEREMONY_PLACES_PATH: {"statusCode": 0, "mezuniyetMekanBilgisiList": [{"mekanId": 1, "mekanAdi": "A Tribünü"}]},
        reads.CEREMONY_GUESTS_PATH: {"statusCode": 0, "mezuniyetMisafirListesi": [{"ad": "Misafir", "soyad": "Bir"}]},
    })
    result = App(obs).obs_get_graduation_ceremony()
    assert result["open"] and result["can_apply"] and result["attending"] is True
    assert result["places"] == ["A Tribünü"] and result["guest_count"] == 1 and result["max_guests"] == 2
    assert "Misafir" not in repr(result) and "150200001" not in repr(result) and "Ada" not in repr(result)
    closed = App(FakeObs({reads.CEREMONY_PERIOD_PATH: {"statusCode": 0, "mezuniyetToreniBasvuruDonemi": None}}))
    assert closed.obs_get_graduation_ceremony()["open"] is False


def test_elective_group_courses():
    obs = FakeObs({reads.GROUP_COURSES_PATH + "55": {"statusCode": 0, "grupDersBilgiList": [
        {"dersKodu": "BLG 422E", "dersAdi": "Deep Learning", "kredisi": 3, "aktsKredisi": 5, "teorik": 3, "uygulama": 0, "lab": 0},
    ]}})
    result = App(obs).obs_get_elective_group_courses(55)
    assert result["courses"] == [{"course_code": "BLG 422E", "name": "Deep Learning", "credit": 3, "ects": 5,
                                  "theory": 3, "practice": 0, "lab": 0}]


def _plan_payload() -> dict[str, Any]:
    return {"statusCode": 0, "mezuniyetimeNeKaldiBilgi": {"checkMetMezuniyetList": [
        {"bransKodu": "MAT 201", "dersAdi": "Lineer Cebir", "kredisi": 3, "isMet": False, "donemNo": 3},
    ], "dersPlaniVM": {}}}


def test_graduation_remaining_reads_primary_and_secondary_endpoints():
    obs = FakeObs({reads.GRADUATION_PATHS["primary"]: _plan_payload(),
                   reads.GRADUATION_PATHS["secondary"]: {"statusCode": 0, "mezuniyetimeNeKaldiBilgi": None}})
    app = App(obs)
    primary = app.obs_get_graduation_remaining(program="primary")
    assert primary["available"] is True and "summary" in primary and "raw_available" in primary
    assert app.obs_get_graduation_remaining(program="primary", include_raw=True)["graduation"]["statusCode"] == 0
    secondary = app.obs_get_graduation_remaining(program="secondary")
    assert secondary["available"] is False and "secondary" in secondary["message"]
    with pytest.raises(ObsError):
        app.obs_get_graduation_remaining(program="third")


def test_course_grades_can_add_the_class_distribution():
    distribution = {"statusCode": 0, "sinifNotDagilimList": [{"harfNotu": "AA", "ogrenciSayisi": 4}]}
    obs = FakeObs({reads.CLASS_DISTRIBUTION_PATH + "7/21001": distribution})
    app = App(obs)
    result = app.obs_get_course_grades(course="MAT 201", include_midterms=False, include_letter=False,
                                       include_distribution=True)
    assert result["class_distribution"] == [{"harfNotu": "AA", "ogrenciSayisi": 4}]
    by_id = app.obs_get_course_grades(class_id=31, include_midterms=False, include_letter=False,
                                      include_distribution=True)
    assert by_id["class_distribution"] is None and by_id["errors"][0]["scope"] == "class_distribution"
    plain = app.obs_get_course_grades(course="MAT 201", include_midterms=False, include_letter=False)
    assert "class_distribution" not in plain


def test_microcredential_is_saved_to_a_file_not_returned(tmp_path, monkeypatch):
    pdf = b"%PDF-1.4 microcredential"
    obs = FakeObs({reads.MICROCREDENTIAL_PATH: {"statusCode": 0, "belgeAsByteArray": base64.b64encode(pdf).decode()}})
    monkeypatch.setattr("ninova_mcp.app_obs_reads.downloads_dir", lambda _state: tmp_path)
    monkeypatch.setattr("ninova_mcp.app_obs_reads.resolve_output_dir", lambda value, state_dir, default: default)
    result = App(obs, tmp_path).obs_download_microcredential()
    assert Path(result["path"]).read_bytes() == pdf
    assert "belgeAsByteArray" not in result and result["size_bytes"] == len(pdf)
    missing = App(FakeObs({reads.MICROCREDENTIAL_PATH: {"statusCode": 1, "resultMessage": "Belge yok"}}), tmp_path)
    with pytest.raises(ObsError, match="Belge yok"):
        missing.obs_download_microcredential()


def test_only_the_pdf_tool_is_stateful_and_local():
    new_reads = ["obs_get_registration_history", "obs_get_announcements", "obs_get_course_surveys",
                 "obs_get_academic_calendar", "obs_get_portal_status", "obs_get_graduation_ceremony",
                 "obs_get_elective_group_courses"]
    for name in new_reads:
        assert name not in STATEFUL_TOOL_NAMES and name not in REMOTE_EXCLUDED_TOOLS
    # The reads are kinds of obs_get; the PDF is obs_download(kind="microcredential").
    assert "obs_get" not in STATEFUL_TOOL_NAMES and "obs_get" not in REMOTE_EXCLUDED_TOOLS
    assert "obs_download" in STATEFUL_TOOL_NAMES
    assert "obs_download" in REMOTE_EXCLUDED_TOOLS


def test_every_new_path_is_under_the_student_api():
    # The client only reads: every path is called through api_get.
    paths = [value for name, value in vars(reads).items() if name.endswith("_PATH")]
    assert paths and all(path.startswith("/api/ogrenci/") for path in paths)


def test_digest_reads_obs_announcements_as_a_source():
    from types import SimpleNamespace

    from ninova_mcp import digest

    app = SimpleNamespace(obs_get_announcements=lambda limit: {"announcements": [
        {"announcement_id": 9, "title": "Kayıt yenileme", "date": "2026-12-01T09:00:00", "summary": "Kayıtlar başlıyor."},
        {"title": "no id"},
    ]})
    section, entries = digest._obs_announcements(app)
    assert section == {"count": 1}
    record = entries["announcements"]["obs:9"]
    assert record["source"] == "obs_announcements" and record["published_at"] == "2026-12-01T09:00:00+03:00"
    assert record["hash"] == digest.text_hash("Kayıtlar başlıyor.")


def test_role_names_lose_the_student_number_and_closed_ceremony_is_not_an_error():
    from types import SimpleNamespace

    from ninova_mcp import obs_student_reads as reads

    def api_get(path):
        if path.endswith("OgrenciYetkiListesi"):
            return {"statusCode": 0, "kisiYetkiListesi": [{"yetkiAdiTR": "Lisans - 150200001", "aktif": True}]}
        if path.endswith("BasvuruDonemi"):
            return {"mezuniyetToreniBasvuruDonemi": None, "statusCode": 1, "resultCode": "ERRMezun",
                    "resultMessage": "Mezuniyet töreni katılımı için başvuru oluşturamazsınız."}
        if "SinifNotDagilimi" in path:
            return {"sinifNotDagilimList": None, "statusCode": 1, "resultCode": "ERRNotDagilimYok"}
        return {"statusCode": 0}

    obs = SimpleNamespace(api_get=api_get)
    status = reads.portal_status(obs)
    assert status["roles"][0]["role"] == "Lisans" and "150200001" not in repr(status)
    assert reads.graduation_ceremony(obs)["open"] is False
    assert reads.class_grade_distribution(obs, 806, "15437 ")["published"] is False
