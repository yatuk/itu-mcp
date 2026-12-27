"""The formatted mail: a card with the İTÜ logo and a signature built from OBS.

The logos are the official ones from İTÜ's corporate identity pack. They are
not shipped with this project: the first formatted mail downloads the pack
from www.itu.edu.tr once and keeps the two logos in the state directory. Both
are placed inside the mail (cid), because mail programs block linked images.
Without the logos the card is sent with a text-only signature.

The signature comes from the student's own OBS record. Fields OBS does not
have, such as a personal website, come from ``~/.ninova_state/mail-signature.json``
or ``NINOVA_MAIL_SIGNATURE_WEBSITE``.
"""

from __future__ import annotations

import html
import io
import json
import os
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from .client import DEFAULT_HEADERS, DEFAULT_TIMEOUT
from .http_security import request_with_safe_redirects, require_https_host

LOGO_HOST = "www.itu.edu.tr"
LOGO_PACK_URL = f"https://{LOGO_HOST}/docs/librariesprovider2/kurumsal-kimlik/itu_logo-2024.zip"
# Published name in the mail -> (file in the pack, width to keep for sharp output at half size)
LOGOS = {
    "itu-logo.png": ("ITU_LOGO/PNG/logo_laci.png", 192),
    "itu-logo-beyaz.png": ("ITU_LOGO/PNG/logo_beyaz.png", 176),
}
MAX_PACK_BYTES = 5 * 1024 * 1024
MAX_LOGO_BYTES = 2 * 1024 * 1024
WEBSITE_ENV = "NINOVA_MAIL_SIGNATURE_WEBSITE"
SETTINGS_FILE = "mail-signature.json"
UNIVERSITY = "İstanbul Teknik Üniversitesi"

NAVY, GOLD, INK, MUTED, LINE, PAGE, FOOT = "#062a54", "#f2b705", "#1f2933", "#5b6570", "#e3e8ee", "#eef2f6", "#f7f9fb"
SERIF = "font-family:Georgia,'Times New Roman',Times,serif;"
SANS = "font-family:Helvetica,Arial,sans-serif;"


class SignatureError(RuntimeError):
    """The signature or the logos could not be prepared."""


@dataclass(frozen=True)
class Signature:
    name: str
    department: str
    student_no: str
    email: str
    website: str = ""

    def plain(self) -> str:
        lines = ["--", self.name, " · ".join(part for part in (self.department, UNIVERSITY) if part)]
        if self.student_no:
            lines.append(f"Öğrenci No: {self.student_no}")
        lines.append(" | ".join(part for part in (self.website, self.email) if part))
        return "\n".join(line for line in lines if line)


def _department(raw: Any) -> str:
    """'Bilgisayar Mühendisliği (Ing.) (KKTC)' -> 'Bilgisayar Mühendisliği'."""
    return " ".join(re.sub(r"\([^)]*\)", " ", str(raw or "")).split())


def _website(state_dir: Path) -> str:
    value = os.getenv(WEBSITE_ENV, "").strip()
    if not value:
        try:
            settings = json.loads((Path(state_dir) / SETTINGS_FILE).read_text(encoding="utf-8"))
            value = str(settings.get("website") or "").strip() if isinstance(settings, dict) else ""
        except (OSError, ValueError):
            value = ""
    return value if re.fullmatch(r"https://[^\s\"'<>]{3,200}", value) else ""


def signature_from_obs(obs: Any, email: str, state_dir: Path) -> Signature:
    """Name and department from the profile, the student number from the current program."""
    try:
        profile = (obs.get_profile() or {}).get("kisiselBilgiler") or {}
        programs = (obs.list_programs() or {}).get("ogrenciProgramBilgiListesi") or []
        current = obs.default_program_id()
    except Exception as exc:
        raise SignatureError(f"The signature could not be read from OBS: {exc}") from exc
    numbers = [str(row.get("ogrenciNo") or "") for row in programs if row.get("ogrenciProgramId") == current]
    name = " ".join(str(profile.get("adSoyad") or "").split())
    if not name:
        raise SignatureError("OBS did not return a name for the signature.")
    return Signature(
        name=name,
        department=_department(profile.get("bolumAdiTR")),
        student_no=numbers[0] if len(numbers) == 1 else "",
        email=str(profile.get("ituePosta") or email or "").strip(),
        website=_website(state_dir),
    )


def _validate(url: str) -> None:
    require_https_host(url, {LOGO_HOST})


def _shrink(data: bytes, width: int) -> bytes:
    """Crop the empty border and scale down when Pillow is there; else keep the original."""
    try:
        from PIL import Image
    except ImportError:
        return data
    image = Image.open(io.BytesIO(data)).convert("RGBA")
    box = image.getbbox()
    if box:
        image = image.crop(box)
    height = max(1, round(image.height * width / image.width))
    out = io.BytesIO()
    image.resize((width, height), Image.LANCZOS).save(out, format="PNG", optimize=True)
    return out.getvalue()


def logo_paths(state_dir: Path, *, session: requests.Session | None = None) -> list[str]:
    """The two logos as files, downloaded from İTÜ once and then reused."""
    folder = Path(state_dir) / "downloads" / "mail-assets"
    cached = {name: folder / name for name in LOGOS}
    if all(path.is_file() for path in cached.values()):
        return [str(path) for path in cached.values()]
    session = session or requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    try:
        response = request_with_safe_redirects(
            session, "GET", LOGO_PACK_URL, validate_url=_validate, timeout=DEFAULT_TIMEOUT,
        )
    except (requests.RequestException, ValueError) as exc:
        raise SignatureError(f"The İTÜ logo could not be downloaded: {exc.__class__.__name__}") from exc
    if response.status_code != 200 or len(response.content) > MAX_PACK_BYTES:
        raise SignatureError(f"The İTÜ logo pack was not available (HTTP {response.status_code}).")
    logos: dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(response.content)) as pack:
            for name, (member, width) in LOGOS.items():
                if pack.getinfo(member).file_size > MAX_LOGO_BYTES:
                    raise SignatureError("An İTÜ logo in the pack is unexpectedly large.")
                data = pack.read(member)
                if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                    raise SignatureError("The İTÜ logo pack did not contain the expected PNG files.")
                logos[name] = _shrink(data, width)
    except (zipfile.BadZipFile, KeyError) as exc:
        raise SignatureError("The İTÜ logo pack had an unexpected layout.") from exc
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in logos.items():
        (folder / name).write_bytes(data)
    return [str(path) for path in cached.values()]


def format_message(
    body: str, signature: Signature, state_dir: Path, *, session: requests.Session | None = None,
) -> tuple[str, str, list[str]]:
    """Plain text with the signature, the card, and the logos the card shows."""
    try:
        logos = logo_paths(state_dir, session=session)
    except SignatureError:
        logos = []
    text = str(body or "").rstrip()
    return f"{text}\n\n{signature.plain()}", render_card(text, signature, with_logos=bool(logos)), logos


def _paragraphs(text: str) -> str:
    """Plain text as paragraphs; '>' lines of a quoted reply become a grey quote."""
    blocks = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.split("\n")
        escaped = "<br>".join(html.escape(line.lstrip("> ") if line.startswith(">") else line) for line in lines)
        if all(line.startswith(">") for line in lines if line.strip()):
            blocks.append(
                f'<div style="border-left:3px solid {LINE};margin:0 0 18px;padding:2px 0 2px 14px;'
                f'{SANS}font-size:14px;line-height:22px;color:{MUTED};">{escaped}</div>'
            )
        else:
            blocks.append(f'<p style="margin:0 0 18px;font-size:17px;line-height:28px;">{escaped}</p>')
    return "\n".join(blocks)


def _signature_table(signature: Signature, *, with_logos: bool) -> str:
    links = " ".join(filter(None, [
        f'<a href="{html.escape(signature.website)}" style="color:{NAVY};text-decoration:none;font-weight:700;">'
        f'{html.escape(re.sub(r"^https://(www[.])?|/$", "", signature.website))}</a>' if signature.website else "",
        '<span style="color:#b8c2cc;">&nbsp;&nbsp;|&nbsp;&nbsp;</span>' if signature.website and signature.email else "",
        f'<a href="mailto:{html.escape(signature.email)}" style="color:{NAVY};text-decoration:none;">'
        f'{html.escape(signature.email)}</a>' if signature.email else "",
    ]))
    details = " · ".join(html.escape(part) for part in (signature.department, UNIVERSITY) if part)
    number = (
        f'<div style="{SANS}font-size:13px;line-height:20px;color:{MUTED};">Öğrenci No: {html.escape(signature.student_no)}</div>'
        if signature.student_no else ""
    )
    signature_logo = (
        '<td valign="middle" style="padding-right:18px;"><img src="cid:itu-logo.png" width="96" height="54" alt="İTÜ" '
        'style="display:block;border:0;width:96px;height:54px;"></td>' if with_logos else ""
    )
    return f"""    <table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>
      {signature_logo}
      <td valign="middle" style="width:3px;background:{GOLD};font-size:0;line-height:0;">&nbsp;</td>
      <td valign="middle" style="padding-left:16px;">
        <div style="{SERIF}font-size:18px;line-height:24px;color:{NAVY};">{html.escape(signature.name)}</div>
        <div style="{SANS}font-size:13px;line-height:20px;color:{MUTED};">{details}</div>
        {number}
        <div style="{SANS}font-size:13px;line-height:22px;margin-top:4px;">{links}</div>
      </td>
    </tr></table>"""


def render_card(body: str, signature: Signature, *, with_logos: bool) -> str:
    header_logo = (
        '<img src="cid:itu-logo-beyaz.png" width="88" height="50" alt="İTÜ" style="display:block;border:0;width:88px;height:50px;">'
        if with_logos else f'<div style="{SERIF}font-size:26px;color:#ffffff;">İTÜ</div>'
    )
    return f"""<!doctype html>
<html lang="tr"><head><meta charset="utf-8"><meta name="color-scheme" content="light only">
<meta name="supported-color-schemes" content="light"></head>
<body style="margin:0;padding:0;background:{PAGE};">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{PAGE};">
<tr><td align="center" style="padding:28px 12px;">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0"
  style="max-width:600px;width:100%;background:#ffffff;border:1px solid {LINE};border-radius:12px;overflow:hidden;">
  <tr><td style="background:{NAVY};padding:22px 32px;">{header_logo}</td></tr>
  <tr><td style="background:{GOLD};height:4px;line-height:4px;font-size:0;">&nbsp;</td></tr>
  <tr><td style="padding:34px 40px 12px;{SERIF}color:{INK};">
{_paragraphs(body)}
  </td></tr>
  <tr><td style="background:{FOOT};border-top:1px solid {LINE};padding:22px 40px;">
{_signature_table(signature, with_logos=with_logos)}
  </td></tr>
</table>
</td></tr></table></body></html>"""


def append_to_own_html(
    body: str, markup: str | None, signature: Signature, state_dir: Path, *, session: requests.Session | None = None,
) -> tuple[str, str | None, list[str]]:
    """The signature for a mail that is not a card: under the text, and at the end of the sender's own HTML."""
    text = f"{str(body or '').rstrip()}\n\n{signature.plain()}".lstrip()
    if not markup:
        return text, markup, []
    try:
        # The signature shows only the dark logo; the white one belongs to the card's header.
        logos = [path for path in logo_paths(state_dir, session=session) if Path(path).name == "itu-logo.png"]
    except SignatureError:
        logos = []
    block = (
        f'<div style="background:{FOOT};border-top:1px solid {LINE};margin-top:24px;padding:22px 40px;">\n'
        f"{_signature_table(signature, with_logos=bool(logos))}\n</div>\n"
    )
    closing = list(re.finditer(r"</body\s*>", markup, re.IGNORECASE))
    at = closing[-1].start() if closing else len(markup)
    return text, f"{markup[:at]}\n{block}{markup[at:]}", logos
