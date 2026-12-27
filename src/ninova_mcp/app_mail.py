"""İTÜ Mail tools: listing, search, reading and, when the operator allows it, writing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any, Literal

from . import mail_search, mail_signature, mail_write
from .mail_client import ItuMailClient
from .tool_metadata.mail import COMPOSE_DESCRIPTIONS
from .tool_modes import given_for_mode
from .tool_params import publish_parameter_schema

MailListKind = Literal["sent", "folders"]
MailReadMode = Literal["message", "thread"]


class MailToolsMixin:
    """Tool methods mixed into ``NinovaMcpApp``, which supplies ``mail``."""

    mail: ItuMailClient
    state_dir: Path
    obs: Any

    def _formatted(
        self, formatted: bool, body: str, html: str | None, inline_images: list[str] | None,
        signature: bool = False,
    ) -> tuple[str, str | None, list[str] | None]:
        """formatted=true puts the body into the İTÜ card; signature=true only adds the OBS signature."""
        if formatted is True and html:
            raise mail_write.ItuMailError(
                "Use either formatted or your own html, not both. "
                "For your own html, leave formatted off and set signature=true."
            )
        if formatted is not True and signature is not True:
            return body, html, inline_images
        signed = mail_signature.signature_from_obs(self.obs, mail_write.own_address(self.mail), self.state_dir)
        if formatted is True:
            text, markup, logos = mail_signature.format_message(body, signed, self.state_dir)
        else:
            text, markup, logos = mail_signature.append_to_own_html(body, html, signed, self.state_dir)
        return text, markup, logos + list(inline_images or []) or None

    def mail_status(self) -> dict[str, Any]:
        """Check the read-only İTÜ Mail connection and inbox counts."""
        return self.mail.status()

    def mail_list_inbox(
        self,
        unread_only: bool = False,
        since_days: int = 14,
        limit: int = 20,
        sort: str = "date",
    ) -> dict[str, Any]:
        """List recent inbox headers without marking messages as read."""
        return self.mail.list_inbox(
            unread_only=unread_only,
            since_days=since_days,
            limit=limit,
            sort=sort,
        )

    def mail_list(
        self, kind: MailListKind, since_days: int | None = None, limit: int | None = None,
    ) -> dict[str, Any]:
        """List sent-message headers or the mail folders."""
        if kind == "sent":
            given = given_for_mode("mail_list", "kind", kind, ("since_days", "limit"), {
                "since_days": since_days, "limit": limit,
            })
            return self.mail_list_sent(**given)
        if kind == "folders":
            given_for_mode("mail_list", "kind", kind, (), {"since_days": since_days, "limit": limit})
            return self.mail_list_folders()
        raise ValueError(f"mail_list: unknown kind '{kind}'; use sent or folders.")

    def mail_read(
        self,
        uid: str,
        mode: MailReadMode = "message",
        mailbox: str = "INBOX",
        max_chars: int | None = None,
        max_messages: int | None = None,
    ) -> dict[str, Any]:
        """Read one message, or the whole conversation it belongs to."""
        if mode == "message":
            given = given_for_mode("mail_read", "mode", mode, ("max_chars",), {
                "max_chars": max_chars, "max_messages": max_messages,
            })
            return self.mail_get_message(uid, mailbox=mailbox, **given)
        if mode == "thread":
            given = given_for_mode("mail_read", "mode", mode, ("max_chars", "max_messages"), {
                "max_chars": max_chars, "max_messages": max_messages,
            })
            return self.mail_get_thread(uid, mailbox=mailbox, **given)
        raise ValueError(f"mail_read: unknown mode '{mode}'; use message or thread.")

    def mail_list_sent(self, since_days: int = 14, limit: int = 20) -> dict[str, Any]:
        """List saved sent-message headers without changing message flags."""
        return self.mail.list_sent(since_days=since_days, limit=limit)

    def mail_get_message(
        self, uid: str, max_chars: int = 12_000, mailbox: str = "INBOX",
    ) -> dict[str, Any]:
        """Read one message using the UID and mailbox returned by its listing."""
        return self.mail.get_message(uid, max_chars=max_chars, mailbox=mailbox)

    def mail_get_attachment(
        self,
        uid: str,
        part_id: str,
        max_chars: int = 50_000,
        mailbox: str = "INBOX",
    ) -> Any:
        """Inspect one allowlisted PDF/JPEG/PNG attachment without executing it."""
        result = self.mail.get_attachment(uid, part_id, max_chars=max_chars, mailbox=mailbox)
        if result.get("kind") != "image":
            return result

        from mcp.server.fastmcp.utilities.types import Image
        from mcp.types import TextContent

        image_bytes = result.pop("image_bytes")
        image_format = "jpeg" if result["content_type"] == "image/jpeg" else "png"
        metadata = json.dumps(result, ensure_ascii=False, indent=2)
        return [
            TextContent(type="text", text=metadata),
            Image(data=image_bytes, format=image_format),
        ]

    def mail_list_folders(self) -> dict[str, Any]:
        """List every mail folder with its message and unread counts."""
        return mail_search.list_folders(self.mail)

    def mail_search(
        self,
        text: str | None = None,
        sender: str | None = None,
        recipient: str | None = None,
        subject: str | None = None,
        folder: str = "INBOX",
        since: str | None = None,
        before: str | None = None,
        unread_only: bool = False,
        flagged_only: bool = False,
        with_attachments: bool = False,
        limit: int = 25,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Search one folder or all of them, as far back as the mailbox goes."""
        return mail_search.search(
            self.mail, text=text, sender=sender, recipient=recipient, subject=subject, folder=folder,
            since=since, before=before, unread_only=unread_only, flagged_only=flagged_only,
            with_attachments=with_attachments, limit=limit, offset=offset,
        )

    def mail_get_thread(
        self, uid: str, mailbox: str = "INBOX", max_messages: int = 15, max_chars: int = 4_000,
    ) -> dict[str, Any]:
        """Read a whole conversation, received and sent messages together."""
        return mail_search.get_thread(
            self.mail, uid, mailbox=mailbox, max_messages=max_messages, max_chars=max_chars,
        )

    def mail_save_draft(
        self,
        body: str,
        to: list[str] | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        subject: str | None = None,
        attachments: list[str] | None = None,
        mode: str = "new",
        uid: str | None = None,
        mailbox: str = "INBOX",
        quote_original: bool = True,
        html: str | None = None,
        inline_images: list[str] | None = None,
        formatted: bool = False,
        signature: bool = False,
    ) -> dict[str, Any]:
        """Save a new message, reply or forward in the Drafts folder."""
        mail_write.require_writes_enabled()
        body, html, inline_images = self._formatted(formatted, body, html, inline_images, signature)
        out = mail_write.compose(
            self.mail, state_dir=self.state_dir, body=body, to=to, cc=cc, bcc=bcc, subject=subject,
            attachments=attachments, mode=mode, uid=uid, mailbox=mailbox, quote_original=quote_original,
            draft=True, html=html, inline_images=inline_images,
        )
        return self._with_signed_html(mail_write.save_draft(self.mail, out), out, signature)

    def mail_send(
        self,
        body: str,
        to: list[str] | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        subject: str | None = None,
        attachments: list[str] | None = None,
        mode: str = "new",
        uid: str | None = None,
        mailbox: str = "INBOX",
        quote_original: bool = True,
        confirm: bool = False,
        confirmation_code: str | None = None,
        html: str | None = None,
        inline_images: list[str] | None = None,
        formatted: bool = False,
        signature: bool = False,
    ) -> dict[str, Any]:
        """Preview, then send, a new message, reply or forward."""
        mail_write.require_writes_enabled()
        body, html, inline_images = self._formatted(formatted, body, html, inline_images, signature)
        out = mail_write.compose(
            self.mail, state_dir=self.state_dir, body=body, to=to, cc=cc, bcc=bcc, subject=subject,
            attachments=attachments, mode=mode, uid=uid, mailbox=mailbox, quote_original=quote_original,
            html=html, inline_images=inline_images,
        )
        result = mail_write.send(self.mail, out, confirm=confirm is True, confirmation_code=confirmation_code)
        return self._with_signed_html(result, out, signature)

    @staticmethod
    def _with_signed_html(result: dict[str, Any], out: mail_write.Outgoing, signature: bool) -> dict[str, Any]:
        """The caller wrote the HTML without the signature, so show it as it goes out."""
        return {**result, "body_html": out.html} if signature is True and out.html else result

    def mail_update(
        self,
        uids: list[str],
        action: str,
        mailbox: str = "INBOX",
        target_folder: str | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        """Mark, flag or move messages. Nothing is ever deleted."""
        mail_write.require_writes_enabled()
        return mail_write.update_messages(
            self.mail, uids, action=action, mailbox=mailbox, target_folder=target_folder, confirm=confirm is True,
        )


publish_parameter_schema(MailToolsMixin.mail_list, kind=MailListKind)
publish_parameter_schema(MailToolsMixin.mail_read, mode=MailReadMode)

try:
    from pydantic import Field
except ImportError:  # pragma: no cover - pydantic ships with the MCP SDK
    pass
else:
    for _tool in (MailToolsMixin.mail_save_draft, MailToolsMixin.mail_send):
        publish_parameter_schema(
            _tool,
            html=Annotated[str | None, Field(description=COMPOSE_DESCRIPTIONS["html"])],
            formatted=Annotated[bool, Field(description=COMPOSE_DESCRIPTIONS["formatted"])],
            signature=Annotated[bool, Field(description=COMPOSE_DESCRIPTIONS["signature"])],
        )
