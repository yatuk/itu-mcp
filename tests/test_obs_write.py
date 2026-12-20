"""Offline tests for the OBS account writes in ``obs_write`` (fakes only, no network)."""
from __future__ import annotations

import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests

from ninova_mcp import env as env_module
from ninova_mcp.obs_client import ObsError
from ninova_mcp.obs_write import (
    DELETE_CONTACT_PATH, PHOTO_SYNC_PATH, SAVE_CONTACT_PATH, delete_contact, save_contact, sync_profile_photo,
    ADD_GUEST_PATH, ATTENDANCE_PATH, DELETE_DRAFT_PATH, DELETE_GUEST_PATH, SUBMIT_PATH,
    add_ceremony_guest, delete_ceremony_guest, delete_registration_draft, send_once,
    set_ceremony_attendance, submit_course_registration,
)
from ninova_mcp.tool_registry import (
    DESTRUCTIVE_TOOL_NAMES, OBS_WRITE_TOOL_NAMES, REMOTE_EXCLUDED_TOOLS, REMOTE_TOOL_NAMES,
    STATEFUL_TOOL_NAMES,
)


def response(payload=None, status=200):
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps(payload).encode()
    result._content_consumed = True
    result.headers["Content-Type"] = "application/json"
    return result


def draft(crns=(), term="202710"):
    return {"term_code": term, "draft_creation_allowed": True, "draft_exists": bool(crns),
            "courses": [{"crn": crn} for crn in crns]}


def registered(*crns, dropped=()):
    rows = [{"crn": int(crn), "birakildiMi": False} for crn in crns]
    rows += [{"crn": int(crn), "birakildiMi": True} for crn in dropped]
    return {"statusCode": 0, "kayitSinifResultList": rows}


OK = {"statusCode": 0, "resultCode": "SCC"}


def fake_obs(**methods):
    session = requests.Session()
    session.cookies.set("sso", "synthetic-cookie", domain="obs.itu.edu.tr")
    return SimpleNamespace(
        base_url="https://obs.itu.edu.tr", session=session,
        _headers=Mock(return_value={"Authorization": "Bearer synthetic-token"}), **methods,
    )


class _Env(unittest.TestCase):
    ENV: dict[str, str] = {}

    def setUp(self):
        patcher = patch.dict(os.environ, self.ENV, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def two_step(self, fn, **kwargs):
        """Preview, then confirm with its code. Returns (preview, result, request mock)."""
        with patch.object(requests.Session, "request", return_value=response(OK)) as request:
            preview = fn(confirm=False, code=None, **kwargs)
            self.assertEqual(preview["status"], "preview")
            self.assertFalse(preview["performed"])
            request.assert_not_called()
            result = fn(confirm=True, code=preview["confirmation_code"], **kwargs)
        return preview, result, request


class DraftDeleteTests(_Env):
    def obs(self, after):
        return fake_obs(get_registration_draft=Mock(side_effect=[draft(["12345"]), draft(["12345"]), after]))

    def run_delete(self, obs):
        return self.two_step(lambda **kw: delete_registration_draft(obs, **kw))

    def test_on_by_default_deletes_with_one_get_and_reads_back(self):
        _, result, request = self.run_delete(self.obs(draft()))
        self.assertEqual(result["status"], "completed")
        self.assertTrue(result["performed"])
        self.assertEqual(request.call_count, 1)
        args = request.call_args
        self.assertEqual(args.args[:2], ("GET", "https://obs.itu.edu.tr" + DELETE_DRAFT_PATH + "202710"))
        self.assertFalse(args.kwargs["allow_redirects"])

    def test_switched_off_with_zero(self):
        os.environ["NINOVA_OBS_REGISTRATION_WRITES"] = "0"
        with patch.object(requests.Session, "request") as request, self.assertRaisesRegex(ObsError, "switched off"):
            delete_registration_draft(self.obs(draft()), confirm=True, code="x")
        request.assert_not_called()

    def test_unrecognised_switch_value_refuses(self):
        os.environ["NINOVA_OBS_REGISTRATION_WRITES"] = "maybe"
        with self.assertRaises(Exception):
            delete_registration_draft(self.obs(draft()), confirm=False, code=None)

    def test_wrong_code_sends_nothing(self):
        obs = fake_obs(get_registration_draft=Mock(return_value=draft(["12345"])))
        with patch.object(requests.Session, "request") as request:
            result = delete_registration_draft(obs, confirm=True, code="000000000000")
        self.assertEqual(result["status"], "confirmation_code_mismatch")
        request.assert_not_called()

    def test_failed_readback_is_uncertain(self):
        obs = fake_obs(get_registration_draft=Mock(side_effect=[
            draft(["12345"]), draft(["12345"]), requests.ConnectionError("synthetic")]))
        _, result, _ = self.run_delete(obs)
        self.assertEqual(result["status"], "uncertain")
        self.assertIsNone(result["performed"])

    def test_draft_still_present_after_ack_is_uncertain(self):
        _, result, _ = self.run_delete(self.obs(draft(["12345"])))
        self.assertEqual(result["status"], "uncertain")

    def test_empty_draft_needs_no_write(self):
        obs = fake_obs(get_registration_draft=Mock(return_value=draft()))
        result = delete_registration_draft(obs, confirm=False, code=None)
        self.assertEqual(result["status"], "nothing_to_delete")


class SendOnceTests(_Env):
    def test_transport_error_is_not_retried(self):
        obs = fake_obs()
        calls = []

        def request(session, method, url, **kwargs):
            calls.append(url)
            retries = session.get_adapter(url).max_retries
            for key in ("total", "connect", "read", "redirect", "status", "other"):
                self.assertEqual(getattr(retries, key), 0)
            raise requests.ConnectionError("synthetic")

        with patch.object(requests.Session, "request", request):
            result = send_once(obs, "POST", SUBMIT_PATH, {"ecrn": ["12345"], "scrn": []})
        self.assertEqual(result["status"], "uncertain")
        self.assertEqual(len(calls), 1)

    def test_only_allowed_destinations(self):
        obs = fake_obs()
        for method, path in (("POST", "/api/ogrenci/Other"), ("GET", SUBMIT_PATH),
                             ("GET", DELETE_DRAFT_PATH + "../x")):
            with self.subTest(path=path), self.assertRaises(ObsError):
                send_once(obs, method, path, None)
        obs.base_url = "https://example.invalid"
        with self.assertRaises(ObsError):
            send_once(obs, "POST", SUBMIT_PATH, {})

    def test_http_error_is_uncertain(self):
        with patch.object(requests.Session, "request", return_value=response({}, status=502)):
            result = send_once(fake_obs(), "POST", ATTENDANCE_PATH, {"katilimDurumu": True})
        self.assertEqual(result["status"], "uncertain")


class SubmitTests(_Env):
    ENV = {"NINOVA_OBS_REGISTRATION_SUBMIT": "1"}

    def obs(self, *after):
        window = {**OK, "kayitZamanKontrolResult": {
            "akademikDonemId": 77, "akademikDonemKodu": "202710",
            "ogrenciSinifaKayitOlabilir": True, "ogrenciSiniftanAyrilabilir": True}}
        return fake_obs(
            api_get=Mock(return_value=window),
            list_registered_courses=Mock(side_effect=[registered("11111"), registered("11111"), *after]),
        )

    def submit(self, obs, payload=OK):
        with patch.object(requests.Session, "request", return_value=response(payload)) as request:
            preview = submit_course_registration(obs, add_crns=["22222"], drop_crns=["11111"], confirm=False, code=None)
            result = submit_course_registration(obs, add_crns=["22222"], drop_crns=["11111"], confirm=True,
                                                code=preview["confirmation_code"])
        return preview, result, request

    def test_off_unless_exactly_one(self):
        for value in (None, "", "0", "true", "yes"):
            with self.subTest(value=value):
                os.environ.pop("NINOVA_OBS_REGISTRATION_SUBMIT", None)
                if value is not None:
                    os.environ["NINOVA_OBS_REGISTRATION_SUBMIT"] = value
                with patch.object(requests.Session, "request") as request, self.assertRaises(ObsError):
                    submit_course_registration(self.obs(), add_crns=["22222"], drop_crns=None, confirm=False, code=None)
                request.assert_not_called()

    def test_answer_without_status_code_is_read_from_the_lists(self):
        # The add/drop page only checks HTTP 200 and the two result lists.
        _, result, _ = self.submit(self.obs(registered("22222")), {
            "ecrnResultList": [{"crn": "22222", "statusCode": 0}],
            "scrnResultList": [{"crn": "11111", "statusCode": 0}]})
        self.assertEqual(result["status"], "completed")
        self.assertIsNone(result["submission"]["status_code"])

    def test_closed_window_refuses(self):
        obs = self.obs()
        obs.api_get = Mock(return_value={**OK, "kayitZamanKontrolResult": {
            "akademikDonemId": 77, "ogrenciSinifaKayitOlabilir": False, "ogrenciSiniftanAyrilabilir": True}})
        with self.assertRaisesRegex(ObsError, "adding"):
            submit_course_registration(obs, add_crns=["22222"], drop_crns=None, confirm=False, code=None)

    def test_preview_lists_add_and_drop_and_sends_body(self):
        preview, result, request = self.submit(self.obs(registered("22222")), {
            **OK, "ecrnResultList": [{"crn": "22222", "statusCode": 0}],
            "scrnResultList": [{"crn": "11111", "statusCode": 0}]})
        self.assertEqual((preview["add_crns"], preview["drop_crns"]), (["22222"], ["11111"]))
        self.assertEqual(preview["registered_crns_before"], ["11111"])
        self.assertEqual(request.call_count, 1)
        self.assertEqual(request.call_args.kwargs["json"], {"ECRN": ["22222"], "SCRN": ["11111"]})
        self.assertEqual(preview["term"], {"id": 77, "code": "202710"})
        self.assertEqual(result["status"], "completed")

    def test_code_is_bound_to_the_lists(self):
        obs = self.obs()
        with patch.object(requests.Session, "request") as request:
            preview = submit_course_registration(obs, add_crns=["22222"], drop_crns=None, confirm=False, code=None)
            result = submit_course_registration(obs, add_crns=["33333"], drop_crns=None, confirm=True,
                                                code=preview["confirmation_code"])
        self.assertEqual(result["status"], "confirmation_code_mismatch")
        request.assert_not_called()

    def test_partial_when_obs_refuses_one_crn(self):
        _, result, _ = self.submit(self.obs(registered("11111", "22222")), {
            **OK, "ecrnResultList": [{"crn": "22222", "statusCode": 0}],
            "scrnResultList": [{"crn": "11111", "statusCode": 1, "resultCode": "VAL01"}]})
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["readback"]["not_dropped"], ["11111"])

    def test_contradicting_readback_is_uncertain(self):
        _, result, _ = self.submit(self.obs(registered("11111")), {
            **OK, "ecrnResultList": [{"crn": "22222", "statusCode": 0}], "scrnResultList": []})
        self.assertEqual(result["status"], "uncertain")
        self.assertIn("22222", result["contradicted_crns"])

    def test_unreadable_readback_is_uncertain(self):
        _, result, _ = self.submit(self.obs({"statusCode": 0}))
        self.assertEqual(result["status"], "uncertain")

    def test_same_crn_added_and_dropped_is_refused(self):
        with self.assertRaises(ObsError):
            submit_course_registration(self.obs(), add_crns=["11111"], drop_crns=["11111"], confirm=False, code=None)


def ceremony_api(*guest_lists, attend=(False,), places=({"mekanId": 3, "mekanAdi": "A Tribünü"},), open_=True):
    guests = iter(guest_lists)
    attends = iter(attend)

    def api_get(path):
        name = path.rsplit("/", 1)[-1]
        if name == "BasvuruDonemi":
            return {**OK, "mezuniyetToreniBasvuruDonemi": {"basvuruOlusturabilir": open_}}
        if name == "KatilimDurumu":
            return {**OK, "mezuniyetToreniKatilimDurumu": next(attends)}
        if name == "MekanListesi":
            return {**OK, "mezuniyetMekanBilgisiList": list(places)}
        if name == "MisafirListesi":
            value = next(guests)
            if isinstance(value, Exception):
                raise value
            return {**OK, "mezuniyetMisafirListesi": value}
        raise AssertionError(path)
    return api_get


GUEST = {"id": 9, "ad": "Synthetic", "soyad": "Guest", "mekanBilgisi": "A Tribünü"}


class CeremonyTests(_Env):
    def test_attendance_two_step_and_readback(self):
        obs = fake_obs(api_get=ceremony_api(attend=(False, False, True)))
        _, result, request = self.two_step(lambda **kw: set_ceremony_attendance(obs, attend=True, **kw))
        self.assertEqual(result["status"], "completed")
        self.assertEqual(request.call_args.kwargs["json"], {"katilimDurumu": True})
        self.assertTrue(request.call_args.args[1].endswith(ATTENDANCE_PATH))

    def test_attendance_failed_readback_is_uncertain(self):
        obs = fake_obs(api_get=ceremony_api(attend=(False, False, False)))
        _, result, _ = self.two_step(lambda **kw: set_ceremony_attendance(obs, attend=True, **kw))
        self.assertEqual(result["status"], "uncertain")

    def test_switched_off_with_zero_and_closed_period(self):
        os.environ["NINOVA_OBS_CEREMONY_WRITES"] = "0"
        obs = fake_obs(api_get=ceremony_api())
        for call in (lambda: set_ceremony_attendance(obs, attend=True, confirm=False, code=None),
                     lambda: add_ceremony_guest(obs, first_name="A", last_name="B", place_id=3, confirm=False, code=None),
                     lambda: delete_ceremony_guest(obs, guest_id=9, confirm=False, code=None)):
            with self.assertRaisesRegex(ObsError, "switched off"):
                call()
        os.environ.pop("NINOVA_OBS_CEREMONY_WRITES")
        closed = fake_obs(api_get=ceremony_api(open_=False))
        with self.assertRaisesRegex(ObsError, "period"):
            set_ceremony_attendance(closed, attend=True, confirm=False, code=None)

    def test_add_guest_body_and_readback(self):
        obs = fake_obs(api_get=ceremony_api([], [], [GUEST]))
        _, result, request = self.two_step(
            lambda **kw: add_ceremony_guest(obs, first_name="Synthetic", last_name="Guest", place_id=3, **kw))
        self.assertEqual(request.call_args.kwargs["json"], {"ad": "Synthetic", "soyad": "Guest", "mekanId": 3})
        self.assertTrue(request.call_args.args[1].endswith(ADD_GUEST_PATH))
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["readback"]["new_guest_ids"], [9])

    def test_add_guest_unknown_place_refused(self):
        obs = fake_obs(api_get=ceremony_api([]))
        with self.assertRaisesRegex(ObsError, "place_id"):
            add_ceremony_guest(obs, first_name="A", last_name="B", place_id=99, confirm=False, code=None)

    def test_add_guest_unreadable_readback_is_uncertain(self):
        obs = fake_obs(api_get=ceremony_api([], [], requests.ConnectionError("synthetic")))
        _, result, _ = self.two_step(
            lambda **kw: add_ceremony_guest(obs, first_name="Synthetic", last_name="Guest", place_id=3, **kw))
        self.assertEqual(result["status"], "uncertain")

    def test_delete_guest_body_and_readback(self):
        obs = fake_obs(api_get=ceremony_api([GUEST], [GUEST], []))
        _, result, request = self.two_step(lambda **kw: delete_ceremony_guest(obs, guest_id=9, **kw))
        self.assertEqual(request.call_args.kwargs["json"], {"id": 9})
        self.assertTrue(request.call_args.args[1].endswith(DELETE_GUEST_PATH))
        self.assertEqual(result["status"], "completed")

    def test_delete_guest_still_listed_is_uncertain_and_not_retried(self):
        obs = fake_obs(api_get=ceremony_api([GUEST], [GUEST], [GUEST]))
        _, result, request = self.two_step(lambda **kw: delete_ceremony_guest(obs, guest_id=9, **kw))
        self.assertEqual(result["status"], "uncertain")
        self.assertEqual(request.call_count, 1)


TYPES = {**OK, "iletisimTipiList": [
    {"id": 1, "grupAnahtari": "telefon-bilgisi", "iletisimTipiAnahtari": "cep-telefonu"},
    {"id": 2, "grupAnahtari": "elektronik-iletisim-bilgisi", "iletisimTipiAnahtari": "email-elektronik-iletisim-bilgisi"},
]}


def contacts(*rows):
    return {**OK, "iletisimBilgiList": [
        {"id": cid, "iletisimTipiId": kind, "degeri": value, "birincilMi": False} for cid, kind, value in rows]}


def profile_api(*contact_lists, photo=OK):
    lists = iter(contact_lists)

    def api_get(path):
        if path.endswith("IletisimTipleri/"):
            return TYPES
        if path.endswith("IletisimBilgileri"):
            value = next(lists)
            if isinstance(value, Exception):
                raise value
            return value
        if path.endswith("OgrenciFotograf"):
            return photo
        raise AssertionError(path)
    return api_get


class ProfileTests(_Env):
    def test_add_contact_body_and_readback(self):
        obs = fake_obs(api_get=profile_api(contacts(), contacts(), contacts((5, 1, "5551234567"))))
        _, result, request = self.two_step(lambda **kw: save_contact(
            obs, contact_type_id=1, value="5551234567", primary=True, contact_id=None, **kw))
        self.assertEqual(request.call_args.kwargs["json"],
                         {"Id": 0, "IletisimTipiId": 1, "Degeri": "5551234567", "BirincilMi": True})
        self.assertTrue(request.call_args.args[1].endswith(SAVE_CONTACT_PATH))
        self.assertEqual(result["status"], "completed")

    def test_edit_contact_not_applied_is_uncertain(self):
        obs = fake_obs(api_get=profile_api(*[contacts((5, 2, "old@itu.edu.tr"))] * 3))
        _, result, _ = self.two_step(lambda **kw: save_contact(
            obs, contact_type_id=2, value="new@itu.edu.tr", primary=False, contact_id=5, **kw))
        self.assertEqual(result["status"], "uncertain")

    def test_values_are_checked_like_the_obs_page(self):
        obs = fake_obs(api_get=profile_api(contacts()))
        with self.assertRaisesRegex(ObsError, "digits"):
            save_contact(obs, contact_type_id=1, value="+90 555", primary=False, contact_id=None,
                         confirm=False, code=None)
        with self.assertRaisesRegex(ObsError, "e-mail"):
            save_contact(obs, contact_type_id=2, value="nope", primary=False, contact_id=None,
                         confirm=False, code=None)

    def test_delete_contact(self):
        obs = fake_obs(api_get=profile_api(contacts((5, 1, "555")), contacts((5, 1, "555")), contacts()))
        _, result, request = self.two_step(lambda **kw: delete_contact(obs, contact_id=5, **kw))
        self.assertEqual(request.call_args.kwargs["json"], {"id": 5})
        self.assertTrue(request.call_args.args[1].endswith(DELETE_CONTACT_PATH))
        self.assertEqual(result["status"], "completed")

    def test_delete_contact_unreadable_readback_is_uncertain(self):
        obs = fake_obs(api_get=profile_api(contacts((5, 1, "555")), contacts((5, 1, "555")),
                                           requests.ConnectionError("synthetic")))
        _, result, _ = self.two_step(lambda **kw: delete_contact(obs, contact_id=5, **kw))
        self.assertEqual(result["status"], "uncertain")

    def test_photo_sync_is_one_get(self):
        obs = fake_obs(api_get=profile_api())
        _, result, request = self.two_step(lambda **kw: sync_profile_photo(obs, **kw))
        self.assertEqual(request.call_args.args[:2], ("GET", "https://obs.itu.edu.tr" + PHOTO_SYNC_PATH))
        self.assertEqual(result["status"], "completed")

    def test_profile_writes_switched_off(self):
        os.environ["NINOVA_OBS_PROFILE_WRITES"] = "0"
        obs = fake_obs(api_get=profile_api(contacts((5, 1, "555"))))
        with patch.object(requests.Session, "request") as request:
            for call in (lambda: sync_profile_photo(obs, confirm=False, code=None),
                         lambda: delete_contact(obs, contact_id=5, confirm=False, code=None),
                         lambda: save_contact(obs, contact_type_id=1, value="5", primary=False, contact_id=None,
                                              confirm=False, code=None)):
                with self.assertRaisesRegex(ObsError, "switched off"):
                    call()
        request.assert_not_called()


class RegistryTests(unittest.TestCase):
    def test_writes_never_remote_and_annotated(self):
        for name in OBS_WRITE_TOOL_NAMES:
            with self.subTest(name=name):
                self.assertIn(name, REMOTE_EXCLUDED_TOOLS)
                self.assertNotIn(name, REMOTE_TOOL_NAMES)
                self.assertIn(name, STATEFUL_TOOL_NAMES)
        for name in ("obs_delete_registration_draft", "obs_submit_course_registration", "obs_delete_ceremony_guest"):
            self.assertIn(name, DESTRUCTIVE_TOOL_NAMES)

    def test_remote_server_refuses_new_writes(self):
        from ninova_mcp import remote
        self.assertTrue(OBS_WRITE_TOOL_NAMES <= remote.NEVER_REMOTE_OBS_WRITE_TOOL_NAMES)
        for name in sorted(OBS_WRITE_TOOL_NAMES):
            with self.subTest(name=name):
                with patch.object(remote, "_selected_remote_tool_names", return_value=["auth_status", name]):
                    with self.assertRaisesRegex(RuntimeError, "never be served remotely"):
                        remote._build_fastmcp(object(), mount_path="/mcp")  # type: ignore[arg-type]

    def test_env_classification(self):
        self.assertIn("NINOVA_OBS_REGISTRATION_SUBMIT", env_module.AUTO_ENV_BLOCKED_KEYS)
        self.assertFalse(env_module.auto_env_allows("NINOVA_OBS_REGISTRATION_SUBMIT", "1"))
        self.assertTrue(env_module.auto_env_allows("NINOVA_OBS_CEREMONY_WRITES", "0"))
        self.assertTrue(env_module.auto_env_allows("NINOVA_OBS_PROFILE_WRITES", "0"))
        self.assertFalse(env_module.auto_env_allows("NINOVA_OBS_PROFILE_WRITES", "1"))
        self.assertFalse(env_module.auto_env_allows("NINOVA_OBS_CEREMONY_WRITES", "1"))


if __name__ == "__main__":
    unittest.main()


class ElicitationAndReadTests(_Env):
    def test_declined_dialog_sends_nothing(self):
        from ninova_mcp import interaction

        obs = fake_obs(api_get=ceremony_api(attend=(False, False)))
        preview = set_ceremony_attendance(obs, attend=True, confirm=False, code=None)
        bound = interaction.ToolInteraction(elicitation_supported=True, ask=lambda message: "decline")
        with patch.object(requests.Session, "request") as request, interaction.bind(bound):
            result = set_ceremony_attendance(obs, attend=True, confirm=True, code=preview["confirmation_code"])
        self.assertEqual(result["status"], "declined_by_user")
        request.assert_not_called()

    def test_ceremony_overview_lists_guests_only_on_request(self):
        from ninova_mcp import obs_student_reads as reads

        responses = {
            reads.CEREMONY_PERIOD_PATH: {**OK, "mezuniyetToreniBasvuruDonemi": {"basvuruOlusturabilir": True}},
            reads.CEREMONY_STATUS_PATH: {**OK, "mezuniyetToreniKatilimDurumu": False},
            reads.CEREMONY_PLACES_PATH: {**OK, "mezuniyetMekanBilgisiList": [{"mekanId": 3, "mekanAdi": "A"}]},
            reads.CEREMONY_GUESTS_PATH: {**OK, "mezuniyetMisafirListesi": [GUEST]},
        }
        obs = fake_obs(api_get=lambda path, **kw: responses[path])
        hidden = reads.graduation_ceremony(obs)
        self.assertEqual(hidden["guest_count"], 1)
        self.assertNotIn("Synthetic", repr(hidden))
        self.assertEqual(hidden["place_options"], [{"place_id": 3, "name": "A"}])
        shown = reads.graduation_ceremony(obs, include_guests=True)
        self.assertEqual(shown["guests"][0]["guest_id"], 9)

    def test_recheck_busy_is_reported_not_retried(self):
        import threading

        from ninova_mcp.obs_write import recheck_registration_draft

        client = fake_obs(_registration_check_lock=threading.Lock(), _last_registration_check=None,
                          get_registration_draft=Mock(return_value=draft(["12345"])),
                          api_get=Mock(return_value={"statusCode": 1, "resultCode": "ERRMaxIstekTaslakKontrol"}))
        result = recheck_registration_draft(client)
        self.assertEqual(result["status"], "busy")
        client.api_get.assert_called_once_with("/api/ogrenci/DersKayitTaslak/TaslakKontrol/202710")
