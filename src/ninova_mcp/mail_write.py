"""Writing İTÜ Mail: drafts, sending, flags and moving messages.

It is on by default and ``NINOVA_MAIL_WRITES=0`` switches all of it off. The
model that fills in these arguments also reads mail written by strangers, so:

- sending needs a preview first. The preview returns a code computed from the
  exact message and the send call must repeat it, so what was shown is what is
  sent. The user is then asked in the client's own dialog when it has one,
- the İTÜ password goes only to ``smtp.itu.edu.tr``, over verified TLS,
- key files and hidden files cannot be attached,
- nothing is ever deleted. "trash" moves a message to the Trash folder.
"""

from __future__ import annotations

import hashlib
import imaplib
import mimetypes
import os
import re
import smtplib
import ssl
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import formataddr, format_datetime, getaddresses, make_msgid
from pathlib import Path
from typing import Any

from .interaction import _clean, confirm_write, public_confirmation
from .local_files import DANGEROUS_EXTENSIONS, LocalFileError, resolve_upload_file
from .mail_client import (
    MAX_MESSAGE_BYTES,
    ItuMailAuthError,
    ItuMailClient,
    ItuMailError,
    _message_body,
    _message_headers,
    _payload_tuple,
    find_folder,
    folder_entries,
    mailbox_argument,
)
from .operator_settings import env_flag

WRITES_ENV = "NINOVA_MAIL_WRITES"
DISPLAY_NAME_ENV = "NINOVA_MAIL_DISPLAY_NAME"
SMTP_HOST = "smtp.itu.edu.tr"
SMTP_PORT = 587
MODES = ("new", "reply", "reply_all", "forward")
ACTIONS = ("mark_read", "mark_unread", "flag", "unflag", "move", "trash")
MAX_RECIPIENTS = 20
MAX_ATTACHMENTS = 10
MAX_TOTAL_ATTACHMENT_BYTES = 20 * 1024 * 1024
MAX_BODY_CHARS = 50_000
MAX_HTML_CHARS = 200_000
MAX_INLINE_IMAGES = 5
MAX_INLINE_IMAGE_BYTES = 1024 * 1024
_INLINE_TYPES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif"}
# Mail programs drop these anyway; refusing them keeps a model from slipping active content in.
_ACTIVE_HTML_RE = re.compile(r"<\s*(script|iframe|object|embed|form)\b|javascript\s*:", re.IGNORECASE)
MAX_QUOTE_CHARS = 10_000
MAX_UPDATE_UIDS = 50
MAX_DIALOG_LINES = 40
RESEND_BLOCK_SECONDS = 600.0
_UID_RE = re.compile(r"[1-9][0-9]{0,19}")
_ID_RE = re.compile(r"<[^<>\s]{3,400}>")
_ADDRESS_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
_SECRET_SUFFIXES = {".pem", ".key", ".pfx", ".p12", ".kdbx", ".ppk", ".env"}


def require_writes_enabled() -> None:
    if not env_flag(WRITES_ENV, default=True):
        raise ItuMailError(
            f"Writing mail is switched off by the operator ({WRITES_ENV}=0). Nothing was changed."
        )


@dataclass(frozen=True)
class Attachment:
    name: str
    path: str
    data: bytes


@dataclass
class Outgoing:
    sender: str
    to: list[str]
    cc: list[str]
    bcc: list[str]
    subject: str
    body: str
    attachments: list[Attachment] = field(default_factory=list)
    forwarded: bytes | None = None
    in_reply_to: str = ""
    html: str = ""
    # Shown inside the HTML through src="cid:<file name>"; mail programs do not block them.
    inline_images: list[Attachment] = field(default_factory=list)
    references: str = ""

    @property
    def recipients(self) -> list[str]:
        return self.to + self.cc + self.bcc

    def code(self) -> str:
        """Changes whenever anything the recipient would see changes."""
        digest = hashlib.sha256()
        parts = [self.sender, *(",".join(x) for x in (self.to, self.cc, self.bcc)), self.subject, self.body]
        parts += [f"{a.name}:{hashlib.sha256(a.data).hexdigest()}" for a in self.attachments]
        parts += [self.in_reply_to, hashlib.sha256(self.forwarded or b"").hexdigest(), self.html]
        parts += [f"inline:{a.name}:{hashlib.sha256(a.data).hexdigest()}" for a in self.inline_images]
        for part in parts:
            raw = part.encode("utf-8", errors="surrogatepass")
            digest.update(len(raw).to_bytes(8, "big") + raw)
        return digest.hexdigest()[:12]

    def message(self) -> EmailMessage:
        message = EmailMessage(policy=policy.SMTP)
        name = " ".join((os.getenv(DISPLAY_NAME_ENV) or "").split())
        # The policy encodes a non-ASCII name; formataddr would encode it twice.
        message["From"] = f'"{name.replace(chr(34), "")}" <{self.sender}>' if name else formataddr(("", self.sender))
        for header, values in (("To", self.to), ("Cc", self.cc), ("Bcc", self.bcc)):
            if values:
                message[header] = ", ".join(values)
        message["Subject"] = self.subject
        message["Date"] = format_datetime(datetime.now().astimezone())
        message["Message-ID"] = make_msgid(domain="itu.edu.tr")
        if self.in_reply_to:
            message["In-Reply-To"] = self.in_reply_to
            message["References"] = self.references
        message.set_content(self.body)
        if self.html:
            # The plain text stays first: a program that cannot show HTML shows it.
            message.add_alternative(self.html, subtype="html")
            html_part = message.get_body(("html",))
            for image in self.inline_images:
                html_part.add_related(
                    image.data, maintype="image", subtype=_INLINE_TYPES[Path(image.name).suffix.lower()],
                    cid=f"<{image.name}>", filename=image.name, disposition="inline",
                )
        for item in self.attachments:
            kind = mimetypes.guess_type(item.name)[0] or "application/octet-stream"
            maintype, subtype = kind.split("/", 1)
            if maintype in {"text", "message", "multipart"}:
                maintype, subtype = "application", "octet-stream"
            message.add_attachment(item.data, maintype=maintype, subtype=subtype, filename=item.name)
        if self.forwarded is not None:
            message.add_attachment(message_from_bytes(self.forwarded, policy=policy.SMTP))
        return message

    def preview(self) -> dict[str, Any]:
        return {
            "from": self.sender, "to": self.to, "cc": self.cc, "bcc": self.bcc,
            "subject": self.subject, "body_text": self.body,
            "attachments": [{"filename": a.name, "path": a.path, "size_bytes": len(a.data)} for a in self.attachments],
            "forwards_original": self.forwarded is not None,
            "html_chars": len(self.html),
            "inline_images": [a.name for a in self.inline_images],
            "outside_itu": outside_itu(self.recipients),
        }


def outside_itu(addresses: list[str]) -> list[str]:
    def inside(address: str) -> bool:
        domain = address.rsplit("@", 1)[-1].lower()
        return domain == "itu.edu.tr" or domain.endswith(".itu.edu.tr")
    return [address for address in addresses if not inside(address)]


def _unique(addresses: list[str], exclude: list[str] | None = None) -> list[str]:
    seen = {address.lower() for address in exclude or []}
    result = []
    for address in addresses:
        if address.lower() not in seen:
            seen.add(address.lower())
            result.append(address)
    return result


def parse_addresses(values: list[str] | None, name: str) -> list[str]:
    found: list[str] = []
    for value in values or []:
        if re.search(r"[\r\n\x00]", str(value)):
            raise ItuMailError(f"{name} contains a line break.")
        parsed = [address for _, address in getaddresses([str(value)])]
        if not parsed or not all(_ADDRESS_RE.match(address) for address in parsed):
            raise ItuMailError(f"{name}: '{_clean(value, 80)}' is not a full e-mail address.")
        found += parsed
    return _unique(found)


def _header_addresses(value: Any) -> list[str]:
    return [address for _, address in getaddresses([str(value or "")]) if _ADDRESS_RE.match(address)]


def read_attachments(paths: list[str] | None, state_dir: Path) -> list[Attachment]:
    paths = paths or []
    if len(paths) > MAX_ATTACHMENTS:
        raise ItuMailError(f"At most {MAX_ATTACHMENTS} attachments per message.")
    result: list[Attachment] = []
    total = 0
    for raw in paths:
        try:
            path = resolve_upload_file(raw, state_dir=state_dir)
        except LocalFileError as exc:
            raise ItuMailError(str(exc)) from exc
        suffix = path.suffix.lower()
        downloads = (Path(state_dir) / "downloads").resolve()
        visible = path.relative_to(downloads) if path.is_relative_to(downloads) else path
        if any(part.startswith(".") for part in visible.parts) or suffix in _SECRET_SUFFIXES:
            raise ItuMailError("Hidden files and key files cannot be attached to mail.")
        if suffix in DANGEROUS_EXTENSIONS:
            raise ItuMailError(f"Files of type {suffix} cannot be attached to mail.")
        if not path.is_file():
            raise ItuMailError(f"Attachment not found: {path.name}")
        total += path.stat().st_size
        if total > MAX_TOTAL_ATTACHMENT_BYTES:
            raise ItuMailError(f"Attachments exceed {MAX_TOTAL_ATTACHMENT_BYTES // (1024 * 1024)} MB in total.")
        result.append(Attachment(path.name, str(path), path.read_bytes()))
    return result


def read_inline_images(paths: list[str] | None, html: str, state_dir: Path) -> list[Attachment]:
    """Images the HTML shows with src="cid:<file name>", read with the attachment rules."""
    paths = paths or []
    if paths and not html:
        raise ItuMailError("inline_images need an html body that shows them with src=\"cid:<file name>\".")
    if len(paths) > MAX_INLINE_IMAGES:
        raise ItuMailError(f"At most {MAX_INLINE_IMAGES} inline images per message.")
    images = read_attachments(paths, state_dir)
    names = [image.name for image in images]
    for image in images:
        if Path(image.name).suffix.lower() not in _INLINE_TYPES:
            raise ItuMailError(f"{image.name}: inline images must be PNG, JPEG or GIF.")
        if len(image.data) > MAX_INLINE_IMAGE_BYTES:
            raise ItuMailError(f"{image.name} is larger than 1 MB; shrink it first.")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", image.name):
            raise ItuMailError(f"{image.name}: use a plain file name (letters, digits, . _ -) for an inline image.")
        if f"cid:{image.name}" not in html:
            raise ItuMailError(f"The html body does not show {image.name}; use src=\"cid:{image.name}\".")
    if len(set(names)) != len(names):
        raise ItuMailError("Two inline images have the same file name.")
    return images


def own_address(client: ItuMailClient) -> str:
    address = client.username if "@" in client.username else f"{client.username}@itu.edu.tr"
    if not _ADDRESS_RE.match(address):
        raise ItuMailAuthError("No usable İTÜ Mail username is configured.")
    return address


def _original(client: ItuMailClient, uid: str | None, mailbox: str) -> bytes:
    uid = str(uid or "").strip()
    if not _UID_RE.fullmatch(uid):
        raise ItuMailError("reply and forward need the uid and mailbox of the original message.")
    with client._connection() as connection:
        client._select_mailbox(connection, mailbox_argument(mailbox))
        status, data = connection.uid("FETCH", uid, f"(UID BODY.PEEK[]<0.{MAX_MESSAGE_BYTES}>)")
        if status != "OK":
            raise ItuMailError("The original message could not be read.")
        raw = _payload_tuple(data)[1]
    if len(raw) >= MAX_MESSAGE_BYTES:
        raise ItuMailError("The original message is too large to reply to or forward here; use the webmail.")
    return raw


def _prefixed(prefix: str, subject: str) -> str:
    subject = " ".join(subject.split())
    return subject if subject.lower().startswith(prefix.lower()) else f"{prefix} {subject}".strip()


def _address_reply(out: Outgoing, original: Any, headers: dict[str, Any], *, reply_all: bool) -> None:
    author = _header_addresses(original.get("Reply-To")) or _header_addresses(original.get("From"))
    others = _header_addresses(original.get("To")) + _header_addresses(original.get("Cc"))
    if [address.lower() for address in author] == [out.sender.lower()]:
        # Replying to one's own sent message continues with its recipients.
        author = _header_addresses(original.get("To")) or author
    out.to = author + out.to
    if reply_all:
        out.cc = _unique(others + out.cc, [out.sender])
    own = _ID_RE.findall(headers["message_id"])
    if own:
        earlier = _ID_RE.findall(str(original.get("References") or ""))
        out.in_reply_to = own[0]
        out.references = " ".join(dict.fromkeys([*earlier[-15:], own[0]]))


def compose(
    client: ItuMailClient, *, state_dir: Path, body: str, to: list[str] | None = None,
    cc: list[str] | None = None, bcc: list[str] | None = None, subject: str | None = None,
    attachments: list[str] | None = None, mode: str = "new", uid: str | None = None,
    mailbox: str = "INBOX", quote_original: bool = True, draft: bool = False, html: str | None = None,
    inline_images: list[str] | None = None,
) -> Outgoing:
    if mode not in MODES:
        raise ItuMailError(f"mode must be one of {', '.join(MODES)}.")
    text = str(body or "").replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > MAX_BODY_CHARS:
        raise ItuMailError(f"The message body is longer than {MAX_BODY_CHARS} characters.")
    title = " ".join(str(subject or "").split())
    markup = str(html or "").strip()
    if len(markup) > MAX_HTML_CHARS:
        raise ItuMailError(f"The HTML body is longer than {MAX_HTML_CHARS} characters.")
    if _ACTIVE_HTML_RE.search(markup):
        raise ItuMailError("The HTML body may not contain scripts, frames, forms or javascript: links.")
    out = Outgoing(
        own_address(client), parse_addresses(to, "to"), parse_addresses(cc, "cc"), parse_addresses(bcc, "bcc"),
        title, text, read_attachments(attachments, state_dir), html=markup,
        inline_images=read_inline_images(inline_images, markup, state_dir),
    )
    if mode != "new":
        raw = _original(client, uid, mailbox)
        original = message_from_bytes(raw, policy=policy.default)
        headers = _message_headers(original)
        if mode == "forward":
            out.forwarded = raw
            out.subject = title or _prefixed("Fwd:", headers["subject"])
        else:
            _address_reply(out, original, headers, reply_all=mode == "reply_all")
            out.subject = title or _prefixed("Re:", headers["subject"])
            if quote_original:
                quoted, _, _ = _message_body(original, max_chars=MAX_QUOTE_CHARS)
                lines = "\n".join(f"> {line}".rstrip() for line in quoted.split("\n"))
                out.body = f"{text}\n\n{_clean(headers['date'])}, {_clean(headers['from'], 200)} yazdı:\n{lines}\n"
    out.to = _unique(out.to)
    out.cc = _unique(out.cc, out.to)
    out.bcc = _unique(out.bcc, out.to + out.cc)
    if len(out.recipients) > MAX_RECIPIENTS:
        raise ItuMailError(f"At most {MAX_RECIPIENTS} recipients per message.")
    if not draft:
        if not out.recipients:
            raise ItuMailError("Give at least one recipient.")
        if not (text.strip() or out.attachments or out.forwarded):
            raise ItuMailError("The message is empty.")
    return out


def _folder_for_role(connection: Any, role: str) -> dict[str, Any]:
    for entry in folder_entries(connection):
        if entry["role"] == role:
            return entry
    raise ItuMailError(f"İTÜ Mail has no {role} folder.")


def _append(client: ItuMailClient, role: str, flags: str, message: EmailMessage) -> str:
    with client._connection() as connection:
        folder = _folder_for_role(connection, role)
        status, _ = connection.append(
            folder["quoted"], flags, imaplib.Time2Internaldate(time.time()), message.as_bytes(),
        )
        if status != "OK":
            raise ItuMailError(f"İTÜ Mail did not save the message in {folder['name']}.")
        return folder["name"]


def save_draft(client: ItuMailClient, out: Outgoing) -> dict[str, Any]:
    folder = _append(client, "drafts", r"(\Draft \Seen)", out.message())
    return {
        "ok": True, "saved": True, "sent": False, "folder": folder, **out.preview(),
        "message": "Saved as a draft. Nothing was sent; the user can review and send it from the webmail.",
    }


def send_confirmation_message(out: Outgoing) -> str:
    def line(label: str, values: list[str]) -> list[str]:
        return [f"{label}: {', '.join(_clean(value) for value in values)}"] if values else []

    rows = out.body.split("\n")
    body = [f"| {_clean(row, 200)}" for row in rows[:MAX_DIALOG_LINES]]
    if len(rows) > MAX_DIALOG_LINES:
        body.append(f"| ... ({len(rows) - MAX_DIALOG_LINES} satır daha)")
    lines = ["İTÜ MCP, sizin adınıza bir e-posta GÖNDERMEK üzere.", "", f"Gönderen: {out.sender}"]
    lines += line("Kime", out.to) + line("Bilgi (Cc)", out.cc) + line("Gizli (Bcc)", out.bcc)
    outside = outside_itu(out.recipients)
    if outside:
        lines.append(f"DİKKAT: İTÜ dışındaki alıcılar: {', '.join(_clean(value) for value in outside)}")
    lines.append(f"Konu: {_clean(out.subject, 200) or '(konu yok)'}")
    lines += [f"Ek: {_clean(a.name)} ({len(a.data)} bayt), {_clean(a.path, 260)}" for a in out.attachments]
    if out.forwarded is not None:
        lines.append("Ek: iletilen özgün mail, kendi ekleriyle birlikte")
    if out.html:
        lines.append(f"Biçimli (HTML) sürüm de var, {len(out.html)} karakter. Aşağıda düz metin sürümü:")
    lines += [f"Mailin içine gömülü görsel: {_clean(a.name)}, {_clean(a.path, 260)}" for a in out.inline_images]
    return "\n".join([*lines, "", *body, "", "Gönderilen mail geri alınamaz. Onaylıyor musunuz?"])


def _smtp_login(client: ItuMailClient, factory: Callable[..., Any]) -> Any:
    try:
        server = factory(SMTP_HOST, SMTP_PORT, timeout=client.timeout)
    except (OSError, smtplib.SMTPException) as exc:
        raise ItuMailError(f"Could not connect to {SMTP_HOST}. Nothing was sent.") from exc
    try:
        server.starttls(context=ssl.create_default_context())
        server.login(client.username, client.password)
    except smtplib.SMTPAuthenticationError as exc:
        server.close()
        raise ItuMailAuthError("İTÜ Mail rejected the credentials for sending. Nothing was sent.") from exc
    except (OSError, smtplib.SMTPException) as exc:
        server.close()
        raise ItuMailError(f"No verified TLS session with {SMTP_HOST}. Nothing was sent.") from exc
    return server


def send(
    client: ItuMailClient, out: Outgoing, *, confirm: bool, confirmation_code: str | None,
    smtp_factory: Callable[..., Any] = smtplib.SMTP,
) -> dict[str, Any]:
    code = out.code()
    preview = {"sent": False, **out.preview(), "confirmation_code": code}
    if not confirm:
        return {**preview, "ok": True, "dry_run": True, "message": (
            "Preview only, nothing was sent. Show the user the recipients, subject and full text. After they "
            "approve, call again with the same arguments, confirm=true and this confirmation_code.")}
    if str(confirmation_code or "").strip() != code:
        return {**preview, "ok": False, "status": "confirmation_code_mismatch", "message": (
            "Nothing was sent. The code is missing or belongs to a different message. Show this preview to the "
            "user and use its code only after they approve it.")}
    last = client.sent_codes.get(code)
    if last is not None and time.monotonic() - last < RESEND_BLOCK_SECONDS:
        return {**preview, "ok": False, "status": "already_sent", "message": (
            "This exact message was already handed to the server a moment ago, so it was not sent again.")}
    confirmation = confirm_write(send_confirmation_message(out))
    if confirmation is not None and confirmation["proceed"] is not True:
        return {**preview, "ok": False, "status": confirmation["status"], "message": confirmation["note"],
                "confirmation": public_confirmation(confirmation)}
    extra = {"confirmation": public_confirmation(confirmation)} if confirmation is not None else {}

    message = out.message()
    server = _smtp_login(client, smtp_factory)
    client.sent_codes[code] = time.monotonic()
    try:
        # send_message() leaves the Bcc header out of what it transmits.
        refused = server.send_message(message, from_addr=out.sender, to_addrs=out.recipients)
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError,
            smtplib.SMTPHeloError, smtplib.SMTPNotSupportedError) as exc:
        client.sent_codes.pop(code, None)
        raise ItuMailError(f"İTÜ Mail refused the message ({exc.__class__.__name__}). Nothing was sent.") from exc
    except (OSError, smtplib.SMTPException):
        return {**preview, **extra, "ok": False, "sent": None, "status": "uncertain", "message": (
            "The connection broke while sending, so it is unknown whether the message went out. Do not send "
            "it again before the user has checked with the recipient or in the webmail.")}
    finally:
        server.close()
    result = {
        **preview, **extra, "ok": not refused, "sent": True, "status": "partly_sent" if refused else "sent",
        "refused_recipients": sorted(refused), "message_id": str(message["Message-ID"]),
        "message": "The mail server accepted the message.",
    }
    try:
        result["saved_to"] = _append(client, "sent", r"(\Seen)", message)
    except (ItuMailError, imaplib.IMAP4.error, OSError):
        result["saved_to"] = None
        result["message"] += " A copy could not be saved in the sent folder."
    return result


def _chosen_messages(connection: Any, uids: list[str]) -> list[dict[str, str]]:
    status, data = connection.uid("FETCH", ",".join(uids), "(UID BODY.PEEK[HEADER.FIELDS (DATE FROM SUBJECT)])")
    if status != "OK":
        raise ItuMailError("İTÜ Mail could not read the selected messages.")
    chosen = []
    for item in data or []:
        if isinstance(item, tuple) and (found := re.search(rb"UID (\d+)", item[0])):
            headers = _message_headers(message_from_bytes(item[1], policy=policy.default))
            chosen.append({"uid": found.group(1).decode("ascii"), "from": headers["from"],
                           "subject": headers["subject"], "date": headers["date"]})
    return chosen


def update_messages(
    client: ItuMailClient, uids: list[str], *, action: str, mailbox: str = "INBOX",
    target_folder: str | None = None, confirm: bool = False,
) -> dict[str, Any]:
    if action not in ACTIONS:
        raise ItuMailError(f"action must be one of {', '.join(ACTIONS)}.")
    numbers = list(dict.fromkeys(str(uid).strip() for uid in uids or []))
    if not numbers or not all(_UID_RE.fullmatch(uid) for uid in numbers):
        raise ItuMailError("uids must be message UIDs returned by a mail listing.")
    if len(numbers) > MAX_UPDATE_UIDS:
        raise ItuMailError(f"At most {MAX_UPDATE_UIDS} messages per call.")
    if (action == "move") != bool(target_folder):
        raise ItuMailError("target_folder is needed for move, and only for move.")
    mailbox = mailbox_argument(mailbox)
    with client._connection() as connection:
        target = None
        if action == "trash":
            target = _folder_for_role(connection, "trash")
        elif action == "move":
            target = find_folder(connection, mailbox_argument(str(target_folder)))
        client._select_mailbox(connection, mailbox, readonly=False)
        chosen = _chosen_messages(connection, numbers)
        present = [item["uid"] for item in chosen]
        result: dict[str, Any] = {
            "action": action, "mailbox": mailbox, "target_folder": target["name"] if target else None,
            "messages": chosen, "missing_uids": [uid for uid in numbers if uid not in present], "changed": 0,
        }
        if not present:
            return {**result, "ok": False, "message": "None of these UIDs is in the folder. Nothing was changed."}
        if target is None:
            sign, flag = {"mark_read": ("+", r"\Seen"), "mark_unread": ("-", r"\Seen"),
                          "flag": ("+", r"\Flagged"), "unflag": ("-", r"\Flagged")}[action]
            status, _ = connection.uid("STORE", ",".join(present), f"{sign}FLAGS.SILENT", f"({flag})")
        else:
            if not confirm:
                return {**result, "ok": True, "dry_run": True, "message": (
                    "Preview only, nothing was moved. Show the list to the user and call again with "
                    "confirm=true after they approve.")}
            confirmation = confirm_write("\n".join([
                f"İTÜ MCP, {len(chosen)} maili '{_clean(mailbox)}' klasöründen '{_clean(target['name'])}' "
                "klasörüne taşımak üzere.", "",
                *(f"- {_clean(item['from'], 60)}: {_clean(item['subject'], 90)}" for item in chosen),
                "", "Onaylıyor musunuz?",
            ]))
            if confirmation is not None and confirmation["proceed"] is not True:
                return {**result, "ok": False, "status": confirmation["status"], "message": confirmation["note"],
                        "confirmation": public_confirmation(confirmation)}
            status, _ = connection.uid("MOVE", ",".join(present), target["quoted"])
        if status != "OK":
            raise ItuMailError("İTÜ Mail did not apply the change.")
        done = "Moved. The messages have new UIDs in the target folder." if target else "Done."
        return {**result, "ok": True, "changed": len(present), "message": done}
