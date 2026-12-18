import io
import zipfile
from pathlib import Path

import pytest

from ninova_mcp import mail_signature
from ninova_mcp.app_mail import MailToolsMixin
from ninova_mcp.mail_client import ItuMailError


class FakeObs:
    def get_profile(self):
        return {"kisiselBilgiler": {
            "adSoyad": "Ada  Yılmaz", "bolumAdiTR": "Bilgisayar Mühendisliği (Ing.) (KKTC)",
            "ituePosta": "yilmaza@itu.edu.tr",
        }}

    def list_programs(self):
        return {"ogrenciProgramBilgiListesi": [
            {"ogrenciProgramId": 7, "ogrenciNo": "150200001"},
            {"ogrenciProgramId": 9, "ogrenciNo": "150200999"},
        ]}

    def default_program_id(self):
        return 7


def _png() -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGBA", (400, 200), (6, 42, 84, 255)).save(out, format="PNG")
    return out.getvalue()


class FakeResponse:
    def __init__(self, content: bytes, status: int = 200):
        self.content, self.status_code, self.headers, self.url = content, status, {}, mail_signature.LOGO_PACK_URL


class FakeSession:
    def __init__(self, response):
        self.response, self.calls, self.headers = response, 0, {}

    def request(self, method, url, **kwargs):
        self.calls += 1
        return self.response


def _pack() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as pack:
        for member, _ in mail_signature.LOGOS.values():
            pack.writestr(member, _png())
    return out.getvalue()


def test_signature_comes_from_obs_and_the_settings_file(tmp_path, monkeypatch):
    monkeypatch.delenv(mail_signature.WEBSITE_ENV, raising=False)
    (tmp_path / "mail-signature.json").write_text('{"website": "https://ada.dev/"}', encoding="utf-8")
    signature = mail_signature.signature_from_obs(FakeObs(), "", tmp_path)
    assert signature.name == "Ada Yılmaz"
    assert signature.department == "Bilgisayar Mühendisliği"
    assert signature.student_no == "150200001"
    assert signature.email == "yilmaza@itu.edu.tr"
    assert signature.website == "https://ada.dev/"
    assert signature.plain().splitlines()[-1] == "https://ada.dev/ | yilmaza@itu.edu.tr"


def test_a_website_that_is_not_https_is_left_out(tmp_path, monkeypatch):
    monkeypatch.setenv(mail_signature.WEBSITE_ENV, "javascript:alert(1)")
    assert mail_signature.signature_from_obs(FakeObs(), "", tmp_path).website == ""


def test_the_card_escapes_the_text_and_shows_both_logos():
    signature = mail_signature.Signature("Ada", "Bilgisayar Mühendisliği", "150200001", "a@itu.edu.tr")
    card = mail_signature.render_card("Merhaba <b>Hocam</b>,\n\n> alıntı", signature, with_logos=True)
    assert "&lt;b&gt;Hocam&lt;/b&gt;" in card
    assert "cid:itu-logo.png" in card and "cid:itu-logo-beyaz.png" in card
    assert "Öğrenci No: 150200001" in card
    assert "border-left:3px solid" in card


def test_without_logos_the_card_has_no_image():
    signature = mail_signature.Signature("Ada", "", "", "a@itu.edu.tr")
    card = mail_signature.render_card("Merhaba", signature, with_logos=False)
    assert "cid:" not in card and "<img" not in card


def test_logos_are_downloaded_once_and_shrunk(tmp_path):
    pytest.importorskip("PIL")
    session = FakeSession(FakeResponse(_pack()))
    paths = mail_signature.logo_paths(tmp_path, session=session)
    assert [Path(p).name for p in paths] == list(mail_signature.LOGOS)
    assert all(Path(p).is_relative_to(tmp_path / "downloads") for p in paths)
    assert mail_signature.logo_paths(tmp_path, session=session) == paths
    assert session.calls == 1


def test_a_failed_download_sends_the_card_without_logos(tmp_path):
    signature = mail_signature.Signature("Ada", "", "", "a@itu.edu.tr")
    session = FakeSession(FakeResponse(b"", status=503))
    text, card, logos = mail_signature.format_message("Merhaba", signature, tmp_path, session=session)
    assert logos == [] and "<img" not in card
    assert text.startswith("Merhaba\n\n--\nAda")


def test_formatted_and_own_html_cannot_be_combined():
    app = MailToolsMixin()
    with pytest.raises(ItuMailError):
        app._formatted(True, "Merhaba", "<p>x</p>", None)
    assert app._formatted(False, "Merhaba", None, None) == ("Merhaba", None, None)
