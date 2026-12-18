"""İTÜ Mail search, conversations and writing, against an in-memory mailbox."""

from __future__ import annotations

import os
import re
import smtplib
import tempfile
import unittest
from contextlib import contextmanager
from email import message_from_bytes, policy
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import patch

from ninova_mcp import mail_search, mail_write
from ninova_mcp.interaction import ToolInteraction, bind
from ninova_mcp.mail_client import ItuMailClient, ItuMailError, _decode_imap_utf7, folder_entries, mailbox_argument

ME = "student@itu.edu.tr"


def mail(number: int, *, sender="Hoca <hoca@itu.edu.tr>", to=ME, cc=None, subject="Konu", body="Metin", refs="") -> bytes:
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = sender, to, subject
    if cc:
        message["Cc"] = cc
    message["Date"] = "Mon, 24 Aug 2026 09:15:00 +0300"
    message["Message-ID"] = f"<m{number}@itu.edu.tr>"
    if refs:
        message["References"] = refs
        message["In-Reply-To"] = refs.split()[-1]
    message.set_content(body)
    return message.as_bytes(policy=policy.SMTP)


class FakeImap:
    """Enough of IMAP for these tools: LIST, STATUS, SELECT and the UID commands."""

    def __init__(self) -> None:
        self.folders: dict[str, dict[int, tuple[str, bytes]]] = {
            "INBOX": {
                1: ("10-Dec-2023 10:00:00 +0300", mail(1, subject="SINAV tarihi")),
                2: ("10-Dec-2024 10:00:00 +0300", mail(2, subject="Staj", sender="Ofis <ofis@example.com>")),
                3: ("10-Dec-2025 10:00:00 +0300", mail(3, subject="Re: Soru", refs="<m9@itu.edu.tr>")),
            },
            "Sent": {9: ("09-Dec-2025 10:00:00 +0300", mail(9, sender=ME, to="hoca@itu.edu.tr", subject="Soru"))},
            "sent-mail": {9: ("09-Dec-2025 10:00:00 +0300", mail(9, sender=ME, to="hoca@itu.edu.tr", subject="Soru"))},
            "Trash": {4: ("11-Dec-2025 10:00:00 +0300", mail(4, subject="Staj eski"))},
            "Drafts": {},
        }
        self.roles = {"Sent": rb"\Sent", "Trash": rb"\Trash", "Drafts": rb"\Drafts"}
        self.selected = ""
        self.literal: bytes | None = None
        self.selects: list[tuple[str, bool]] = []
        self.commands: list[tuple] = []
        self.appended: list[tuple[str, str, bytes]] = []

    def list(self, reference, pattern):
        return "OK", [b"(" + self.roles.get(n, b"") + rb' \HasNoChildren) "/" "' + n.encode() + b'"' for n in self.folders]

    @staticmethod
    def _name(value) -> str:
        return (value.decode() if isinstance(value, bytes) else value).strip('"')

    def status(self, name, items):
        return "OK", [f'{self._name(name)} (MESSAGES {len(self.folders[self._name(name)])} UNSEEN 1)'.encode()]

    def select(self, name, readonly=False):
        self.selected = self._name(name)
        self.selects.append((self.selected, readonly))
        return "OK", [b"1"]

    def append(self, name, flags, when, data):
        self.appended.append((self._name(name), flags, data))
        return "OK", [b""]

    def uid(self, command, *args):
        self.commands.append((command, *args))
        box = self.folders[self.selected]
        if command == "SEARCH":
            literal, self.literal = self.literal, None
            key = args[-1]
            if literal is not None:
                # Plain Unicode folding, like the real server: ı and I differ.
                word = literal.decode().casefold()
                found = [u for u, (_, raw) in box.items() if word in self._field(raw, key).casefold()]
            elif "HEADER" in args:
                header, value = args[-2], args[-1].strip('"')
                found = [u for u, (_, raw) in box.items() if value in self._field(raw, header)]
            else:
                found = list(box)
            return "OK", [" ".join(map(str, found)).encode()]
        if command == "FETCH":
            rows: list = []
            for uid in map(int, args[0].split(",")):
                if uid not in box:
                    continue
                when, raw = box[uid]
                head = f'1 (UID {uid} INTERNALDATE "{when}" FLAGS (\\Flagged) RFC822.SIZE {len(raw)}'.encode()
                if "BODY" in args[1]:
                    content = raw if "BODY.PEEK[]" in args[1] else raw.split(b"\r\n\r\n")[0] + b"\r\n\r\n"
                    rows += [(head + b" BODY[] {%d}" % len(content), content), b")"]
                else:
                    rows.append(head + b")")
            return "OK", rows
        return "OK", [b""]

    @staticmethod
    def _field(raw, name) -> str:
        message = message_from_bytes(raw, policy=policy.default)
        return raw.decode() if name == "TEXT" else str(message.get(name) or "")


class FakeSmtp:
    error: Exception | None = None
    refused: dict = {}

    def __init__(self, host, port, timeout=None) -> None:
        self.host, self.port = host, port
        self.sent: list[tuple] = []
        self.steps: list[str] = []

    def starttls(self, context):
        assert context.check_hostname
        self.steps.append("starttls")

    def login(self, username, password):
        self.steps.append("login")

    def send_message(self, message, from_addr, to_addrs):
        self.sent.append((message, from_addr, to_addrs))
        if self.error:
            raise self.error
        return self.refused

    def close(self):
        pass


class MailCase(unittest.TestCase):
    def setUp(self) -> None:
        self.imap = FakeImap()
        self.client = ItuMailClient(username=ME, password="mail-secret")

        @contextmanager
        def connection():
            yield self.imap

        self.client._connection = connection  # type: ignore[method-assign]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name).resolve()


class SearchTests(MailCase):
    def test_folders_have_roles_and_only_one_sent_folder(self) -> None:
        roles = {f["name"]: f["role"] for f in mail_search.list_folders(self.client)["folders"]}
        self.assertEqual(roles, {"INBOX": "inbox", "Sent": "sent", "sent-mail": None, "Trash": "trash", "Drafts": "drafts"})

    def test_search_goes_back_to_the_first_message_and_pages(self) -> None:
        first = mail_search.search(self.client, limit=2)
        self.assertEqual([m["uid"] for m in first["messages"]], ["3", "2"])
        self.assertEqual((first["matched_count"], first["next_offset"], first["oldest_match"]), (3, 2, "2023-12-10"))
        last = mail_search.search(self.client, limit=2, offset=2)
        self.assertEqual([m["uid"] for m in last["messages"]], ["1"])
        self.assertIsNone(last["next_offset"])
        self.assertTrue(all(readonly for _, readonly in self.imap.selects))
        self.assertFalse(any("BODY[" in str(c) for c in self.imap.commands))

    def test_turkish_capitals_match(self) -> None:
        found = mail_search.search(self.client, subject="sınav")
        self.assertEqual([m["uid"] for m in found["messages"]], ["1"])
        self.assertEqual(mail_search.case_variants("bilgi"), ["bilgi", "BİLGİ"])
        self.assertEqual(mail_search.case_variants("SINAV"), ["SINAV", "sınav"])
        self.assertEqual(mail_search.case_variants("odev"), ["odev"])

    def test_conditions_combine_and_all_skips_trash(self) -> None:
        found = mail_search.search(self.client, subject="staj", folder="ALL")
        self.assertEqual([(m["mailbox"], m["uid"]) for m in found["messages"]], [("INBOX", "2")])
        self.assertEqual(found["skipped_folders"], ["Trash", "Drafts"])
        self.assertEqual(mail_search.search(self.client, subject="staj", sender="hoca")["matched_count"], 0)

    def test_dates_and_flags_reach_the_server(self) -> None:
        mail_search.search(self.client, since="2025-01-02", before="2025-02-01", unread_only=True)
        self.assertEqual(self.imap.commands[0], ("SEARCH", None, "UNSEEN", "SINCE", "02-Jan-2025", "BEFORE", "01-Feb-2025"))
        with self.assertRaises(ItuMailError):
            mail_search.search(self.client, since="geçen yıl")

    def test_bodystructure_literal_is_joined_to_its_message(self) -> None:
        class Connection:
            def uid(self, *args):
                return "OK", [(b'1 (UID 5 BODYSTRUCTURE ("name" {3}', b"a.x"), (b' "attachment") BODY[] {2}', b"hi"), b" FLAGS ())"]

        rows = mail_search._fetch(Connection(), [5], "x")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], b"hi")
        self.assertIn(b'"attachment"', rows[0][0])

    def test_thread_joins_received_and_sent_once(self) -> None:
        thread = mail_search.get_thread(self.client, "3")
        self.assertEqual([m["message_id"] for m in thread["messages"]], ["<m9@itu.edu.tr>", "<m3@itu.edu.tr>"])
        self.assertEqual(thread["messages"][0]["mailbox"], "Sent")

    def test_unknown_folder_and_names(self) -> None:
        with self.assertRaisesRegex(ItuMailError, "sent-mail"):
            mail_search.search(self.client, folder="Arşiv")
        self.assertEqual(_decode_imap_utf7("G&APY-nderilmi&AV8- &- x"), "Gönderilmiş & x")
        self.assertEqual((mailbox_argument("inbox"), mailbox_argument("SENT"), mailbox_argument("Sent")), ("INBOX", "SENT", "Sent"))
        with self.assertRaises(ItuMailError):
            mailbox_argument('x"\r\nDELETE')

    def test_conventional_names_count_only_without_an_advertised_role(self) -> None:
        self.imap.roles = {}
        roles = {e["name"]: e["role"] for e in folder_entries(self.imap)}
        self.assertEqual(roles["Trash"], "trash")


class WriteTests(MailCase):
    def compose(self, **kwargs):
        kwargs.setdefault("body", "Merhaba")
        return mail_write.compose(self.client, state_dir=self.dir / "state", **kwargs)

    def send(self, out, smtp=FakeSmtp, **kwargs):
        self.servers: list[FakeSmtp] = []

        def factory(*args, **options):
            self.servers.append(smtp(*args, **options))
            return self.servers[-1]

        return mail_write.send(self.client, out, smtp_factory=factory, **kwargs)

    def approve(self, out, smtp=FakeSmtp):
        return self.send(out, smtp, confirm=True, confirmation_code=out.code())

    def test_writing_is_on_by_default_and_can_be_switched_off(self) -> None:
        with patch.dict(os.environ, {"NINOVA_MAIL_WRITES": ""}):
            mail_write.require_writes_enabled()
        with patch.dict(os.environ, {"NINOVA_MAIL_WRITES": "0"}), self.assertRaisesRegex(ItuMailError, "switched off"):
            mail_write.require_writes_enabled()

    def test_a_found_env_file_can_only_switch_writing_off(self) -> None:
        from ninova_mcp.env import auto_env_allows

        self.assertTrue(auto_env_allows("NINOVA_MAIL_WRITES", "0"))
        self.assertFalse(auto_env_allows("NINOVA_MAIL_WRITES", "1"))

    def test_preview_then_matching_code_then_send(self) -> None:
        out = self.compose(to=["Hoca <hoca@itu.edu.tr>"], bcc=["gizli@example.com"], subject="Soru")
        preview = self.send(out, confirm=False, confirmation_code=None)
        self.assertEqual((preview["sent"], self.servers), (False, []))
        self.assertEqual(preview["outside_itu"], ["gizli@example.com"])
        for code in (None, "", "000000000000"):
            refused = self.send(out, confirm=True, confirmation_code=code)
            self.assertEqual((refused["status"], self.servers), ("confirmation_code_mismatch", []))
        result = self.send(out, confirm=True, confirmation_code=preview["confirmation_code"])
        self.assertEqual((result["status"], result["saved_to"]), ("sent", "Sent"))
        server = self.servers[0]
        self.assertEqual((server.host, server.port, server.steps), ("smtp.itu.edu.tr", 587, ["starttls", "login"]))
        self.assertEqual(server.sent[0][1:], (ME, ["hoca@itu.edu.tr", "gizli@example.com"]))
        self.assertNotIn("mail-secret", str(result))

    def test_a_changed_message_needs_a_new_code(self) -> None:
        code = self.compose(to=["hoca@itu.edu.tr"], body="a").code()
        for other in (dict(body="b"), dict(body="a", bcc=["x@example.com"]), dict(body="a", subject="s")):
            self.assertNotEqual(self.compose(to=["hoca@itu.edu.tr"], **other).code(), code)

    def test_the_same_message_is_not_sent_twice(self) -> None:
        out = self.compose(to=["hoca@itu.edu.tr"])
        self.approve(out)
        again = self.approve(out)
        self.assertEqual((again["status"], self.servers), ("already_sent", []))

    def test_user_decline_sends_nothing(self) -> None:
        shown: list[str] = []
        with bind(ToolInteraction(elicitation_supported=True, ask=lambda text: shown.append(text) or "decline")):
            result = self.approve(self.compose(to=["biri@example.com"], body="gizli\nsatır"))
        self.assertEqual((result["status"], self.servers), ("declined_by_user", []))
        self.assertIn("İTÜ dışındaki alıcılar: biri@example.com", shown[0])
        self.assertIn("| satır", shown[0])

    def test_broken_connection_is_uncertain_and_blocks_a_retry(self) -> None:
        class Broken(FakeSmtp):
            error = smtplib.SMTPServerDisconnected("gone")

        out = self.compose(to=["hoca@itu.edu.tr"])
        result = self.approve(out, Broken)
        self.assertEqual((result["sent"], result["status"]), (None, "uncertain"))
        self.assertEqual(self.approve(out)["status"], "already_sent")

    def test_refusal_is_reported_and_can_be_retried(self) -> None:
        class Refusing(FakeSmtp):
            error = smtplib.SMTPRecipientsRefused({})

        out = self.compose(to=["hoca@itu.edu.tr"])
        with self.assertRaisesRegex(ItuMailError, "Nothing was sent"):
            self.approve(out, Refusing)
        self.assertEqual(self.approve(out)["status"], "sent")

    def test_reply_addresses_subject_and_references(self) -> None:
        self.imap.folders["INBOX"][5] = ("10-Dec-2025 10:00:00 +0300", mail(
            5, to=f"{ME}, arkadas@itu.edu.tr", cc="asistan@itu.edu.tr", subject="Proje", body="İlk satır", refs="<a@x> <b@x>"))
        one = self.compose(mode="reply", uid="5")
        self.assertEqual((one.to, one.cc, one.subject), (["hoca@itu.edu.tr"], [], "Re: Proje"))
        self.assertEqual((one.in_reply_to, one.references), ("<m5@itu.edu.tr>", "<a@x> <b@x> <m5@itu.edu.tr>"))
        self.assertIn("> İlk satır", one.body)
        everyone = self.compose(mode="reply_all", uid="5", quote_original=False)
        self.assertEqual(everyone.cc, ["arkadas@itu.edu.tr", "asistan@itu.edu.tr"])
        self.assertEqual(everyone.body, "Merhaba")
        own = self.compose(mode="reply", uid="9", mailbox="SENT")
        self.assertEqual(own.to, ["hoca@itu.edu.tr"])

    def test_forward_carries_the_original(self) -> None:
        out = self.compose(mode="forward", uid="2", to=["hoca@itu.edu.tr"])
        self.assertEqual(out.subject, "Fwd: Staj")
        parsed = message_from_bytes(out.message().as_bytes(), policy=policy.default)
        inner = next(p for p in parsed.walk() if p.get_content_type() == "message/rfc822")
        self.assertEqual(inner.get_payload(0)["Subject"], "Staj")

    def test_bad_addresses_and_empty_messages_are_refused(self) -> None:
        for to in (["hoca"], ["a@b.com\r\nBcc: x@y.com"], [], [f"a{i}@b.com" for i in range(21)]):
            with self.assertRaises(ItuMailError):
                self.compose(to=to)
        with self.assertRaises(ItuMailError):
            self.compose(to=["hoca@itu.edu.tr"], body="  ")
        self.assertNotIn("\n", self.compose(to=["hoca@itu.edu.tr"], subject="a\r\nBcc: x@y.com").subject)

    def test_attachments_are_read_and_secrets_refused(self) -> None:
        report = self.dir / "rapor.pdf"
        report.write_bytes(b"%PDF-1")
        out = self.compose(to=["hoca@itu.edu.tr"], attachments=[str(report)])
        names = [p.get_filename() for p in message_from_bytes(out.message().as_bytes(), policy=policy.default).iter_attachments()]
        self.assertEqual(names, ["rapor.pdf"])
        (self.dir / ".ssh").mkdir()
        for name in (".env", ".ssh/id_rsa", "anahtar.pem", "kur.exe"):
            (self.dir / name).write_bytes(b"x")
            with self.assertRaises(ItuMailError):
                self.compose(to=["hoca@itu.edu.tr"], attachments=[str(self.dir / name)])

    def test_display_name_with_turkish_letters(self) -> None:
        with patch.dict(os.environ, {"NINOVA_MAIL_DISPLAY_NAME": "Öğrenci Çınar"}):
            raw = self.compose(to=["hoca@itu.edu.tr"], subject="Ödev").message().as_bytes()
        parsed = message_from_bytes(raw, policy=policy.default)
        self.assertEqual(str(parsed["From"]), f"Öğrenci Çınar <{ME}>")
        self.assertEqual(parsed["Subject"], "Ödev")

    def test_html_goes_next_to_the_plain_text_and_changes_the_code(self) -> None:
        plain = self.compose(to=["hoca@itu.edu.tr"])
        rich = self.compose(to=["hoca@itu.edu.tr"], html="<p style='color:#062a54'><b>Merhaba</b></p>")
        self.assertNotEqual(plain.code(), rich.code())
        parsed = message_from_bytes(rich.message().as_bytes(), policy=policy.default)
        self.assertEqual(parsed.get_content_type(), "multipart/alternative")
        self.assertEqual(parsed.get_body(("plain",)).get_content().strip(), "Merhaba")
        self.assertIn("<b>Merhaba</b>", parsed.get_body(("html",)).get_content())
        self.assertIn("Biçimli (HTML)", mail_write.send_confirmation_message(rich))
        for bad in ("<script>x</script>", "<a href='javascript:x'>a</a>", "<iframe src=x>", "<form>"):
            with self.assertRaises(ItuMailError):
                self.compose(to=["hoca@itu.edu.tr"], html=bad)

    def test_html_with_an_attachment(self) -> None:
        report = self.dir / "rapor.pdf"
        report.write_bytes(b"%PDF-1")
        out = self.compose(to=["hoca@itu.edu.tr"], html="<p>ek</p>", attachments=[str(report)])
        parsed = message_from_bytes(out.message().as_bytes(), policy=policy.default)
        self.assertEqual(parsed.get_content_type(), "multipart/mixed")
        self.assertEqual([p.get_filename() for p in parsed.iter_attachments()], ["rapor.pdf"])
        self.assertIsNotNone(parsed.get_body(("html",)))

    def test_inline_logo_sits_inside_the_html(self) -> None:
        logo = self.dir / "logo.png"
        logo.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        html = "<table><tr><td><img src='cid:logo.png' width='96'></td><td>imza</td></tr></table>"
        out = self.compose(to=["hoca@itu.edu.tr"], html=html, inline_images=[str(logo)])
        parsed = message_from_bytes(out.message().as_bytes(), policy=policy.default)
        related = next(p for p in parsed.walk() if p.get_content_type() == "multipart/related")
        image = next(p for p in related.iter_parts() if p.get_content_type() == "image/png")
        self.assertEqual((image["Content-ID"], image.get_content_disposition()), ("<logo.png>", "inline"))
        self.assertEqual(parsed.get_body(("plain",)).get_content().strip(), "Merhaba")
        self.assertNotEqual(out.code(), self.compose(to=["hoca@itu.edu.tr"], html=html).code())
        for bad in ({"html": "<p>logo yok</p>"}, {"html": ""}):
            with self.assertRaises(ItuMailError):
                self.compose(to=["hoca@itu.edu.tr"], inline_images=[str(logo)], **bad)
        big = self.dir / "big.png"
        big.write_bytes(b"0" * (1024 * 1024 + 1))
        with self.assertRaises(ItuMailError):
            self.compose(to=["hoca@itu.edu.tr"], html="<img src='cid:big.png'>", inline_images=[str(big)])

    def test_draft_is_saved_and_not_sent(self) -> None:
        result = mail_write.save_draft(self.client, self.compose(draft=True, subject="Yarım"))
        self.assertEqual((result["saved"], result["sent"]), (True, False))
        folder, flags, raw = self.imap.appended[0]
        self.assertEqual((folder, flags), ("Drafts", r"(\Draft \Seen)"))
        self.assertIn(b"Merhaba", raw)

    def test_update_marks_at_once_and_moves_after_confirmation(self) -> None:
        marked = mail_write.update_messages(self.client, ["1", "77"], action="mark_read")
        self.assertEqual((marked["changed"], marked["missing_uids"]), (1, ["77"]))
        self.assertIn(("STORE", "1", "+FLAGS.SILENT", r"(\Seen)"), self.imap.commands)
        preview = mail_write.update_messages(self.client, ["2"], action="trash")
        self.assertTrue(preview["dry_run"])
        self.assertFalse(any(c[0] == "MOVE" for c in self.imap.commands))
        mail_write.update_messages(self.client, ["2"], action="trash", confirm=True)
        self.assertEqual([c for c in self.imap.commands if c[0] == "MOVE"], [("MOVE", "2", b'"Trash"')])
        self.assertFalse(any(re.search("EXPUNGE|Deleted", str(c)) for c in self.imap.commands))
        with self.assertRaises(ItuMailError):
            mail_write.update_messages(self.client, ["2"], action="delete")

    def test_writes_stay_off_the_remote_server(self) -> None:
        from ninova_mcp.tool_registry import DESTRUCTIVE_TOOL_NAMES, MAIL_WRITE_TOOL_NAMES, REMOTE_TOOL_NAMES

        self.assertFalse(MAIL_WRITE_TOOL_NAMES & set(REMOTE_TOOL_NAMES))
        self.assertIn("mail_send", DESTRUCTIVE_TOOL_NAMES)


if __name__ == "__main__":
    unittest.main()
