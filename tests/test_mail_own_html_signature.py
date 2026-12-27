"""signature=true: the OBS signature on a plain mail or on the assistant's own HTML."""

import asyncio
import base64
from email import message_from_bytes, policy

import pytest
from test_mail_signature import FakeObs

from ninova_mcp import mail_signature
from ninova_mcp.app_mail import MailToolsMixin
from ninova_mcp.mail_client import ItuMailClient, ItuMailError
from ninova_mcp.server_build import build_stdio_server

HTML = "<html><body><p>Merhaba</p></body></html>"
TO = ["hoca@itu.edu.tr"]
# One pixel. Written out because Pillow is optional and not installed in CI.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


class App(MailToolsMixin):
    def __init__(self, state_dir):
        self.state_dir = state_dir
        self.obs = FakeObs()
        self.mail = ItuMailClient(username="ogrenci", password="not-a-real-password")


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv("NINOVA_MAIL_WRITES", raising=False)
    monkeypatch.delenv(mail_signature.WEBSITE_ENV, raising=False)
    folder = tmp_path / "downloads" / "mail-assets"
    folder.mkdir(parents=True)
    for name in mail_signature.LOGOS:
        (folder / name).write_bytes(PNG)
    return App(tmp_path)


def test_own_html_gets_the_signature_before_the_closing_body(app):
    preview = app.mail_send(body="Merhaba", to=TO, subject="K", html=HTML, signature=True)
    markup = preview["body_html"]
    assert preview["dry_run"] is True
    assert markup.startswith("<html><body><p>Merhaba</p>") and markup.endswith("</body></html>")
    assert markup.index("Ada Yılmaz") < markup.index("</body>")
    assert "cid:itu-logo.png" in markup and "itu-logo-beyaz" not in markup
    assert preview["inline_images"] == ["itu-logo.png"]
    assert preview["body_text"].startswith("Merhaba\n\n--\nAda Yılmaz")
    assert preview["html_chars"] == len(markup)


def test_html_without_a_body_tag_gets_the_signature_at_the_end(app):
    markup = app.mail_send(body="Merhaba", to=TO, html="<p>Merhaba</p>", signature=True)["body_html"]
    assert markup.startswith("<p>Merhaba</p>") and markup.endswith("</div>")


def test_a_plain_mail_gets_only_the_text_signature(app):
    preview = app.mail_send(body="Merhaba", to=TO, signature=True)
    assert preview["body_text"].startswith("Merhaba\n\n--\nAda Yılmaz")
    assert preview["html_chars"] == 0 and preview["inline_images"] == [] and "body_html" not in preview


def test_formatted_mail_is_not_signed_twice(app):
    plain = app.mail_send(body="Merhaba", to=TO, formatted=True)
    signed = app.mail_send(body="Merhaba", to=TO, formatted=True, signature=True)
    assert signed["body_text"].count("Ada Yılmaz") == 1
    assert signed["confirmation_code"] == plain["confirmation_code"]


def test_formatted_with_own_html_points_to_signature(app):
    with pytest.raises(ItuMailError, match="signature=true"):
        app.mail_send(body="Merhaba", to=TO, html=HTML, formatted=True)


def test_the_code_covers_the_signature(app):
    bare = app.mail_send(body="Merhaba", to=TO, html=HTML)
    signed = app.mail_send(body="Merhaba", to=TO, html=HTML, signature=True)
    assert bare["confirmation_code"] != signed["confirmation_code"]
    old = app.mail_send(
        body="Merhaba", to=TO, html=HTML, signature=True, confirm=True, confirmation_code=bare["confirmation_code"],
    )
    assert old["status"] == "confirmation_code_mismatch" and old["sent"] is False


def test_active_content_is_still_refused(app):
    with pytest.raises(ItuMailError, match="scripts"):
        app.mail_send(body="Merhaba", to=TO, html="<script></script>", signature=True)


def test_without_obs_there_is_no_preview(app):
    app.obs = None
    with pytest.raises(mail_signature.SignatureError, match="OBS"):
        app.mail_send(body="Merhaba", to=TO, html=HTML, signature=True)


def test_a_draft_is_saved_with_the_signature(app, monkeypatch):
    saved = []
    monkeypatch.setattr(
        "ninova_mcp.mail_write._append", lambda client, role, flags, message: saved.append(message) or "Drafts",
    )
    result = app.mail_save_draft(body="Merhaba", html=HTML, signature=True)
    assert result["saved"] is True and "Ada Yılmaz" in result["body_html"]
    message = message_from_bytes(saved[0].as_bytes(), policy=policy.default)
    assert "Ada Yılmaz" in message.get_body(("html",)).get_content()


def test_the_published_texts_name_the_way_out():
    tools = {tool.name: tool for tool in asyncio.run(build_stdio_server().list_tools())}
    for name in ("mail_send", "mail_save_draft"):
        assert "for your own html use signature=true." in tools[name].description
        properties = tools[name].inputSchema["properties"]
        assert "signature=true" in properties["formatted"]["description"]
        assert "signature=true" in properties["html"]["description"]
        assert properties["signature"]["default"] is False
        assert not any(value.get("description", "").endswith("...") for value in properties.values())
