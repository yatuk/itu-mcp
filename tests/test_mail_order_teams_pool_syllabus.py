"""Lane L6: mail sort and Teams previews, physics syllabus, exam ICS duration."""

from __future__ import annotations

import unittest
from email.message import EmailMessage
from types import SimpleNamespace
from unittest.mock import patch

from ninova_mcp import pool_account
from ninova_mcp.calendar_export import DEFAULT_EXAM_DURATION, _exam_event
from ninova_mcp.mail_client import ItuMailClient, _is_teams_notification, _teams_preview_text
from ninova_mcp.pool_account import PhysicsPoolClient
import test_calendar_export as calendar_export_tests
import test_mail_client as mail_client_tests


def _header_message(
    uid: str,
    *,
    date: str,
    subject: str = "Notice",
    sender: str = "Lecturer <lecturer@itu.edu.tr>",
) -> bytes:
    message = EmailMessage()
    message["Date"] = date
    message["From"] = sender
    message["To"] = "Student <student@itu.edu.tr>"
    message["Subject"] = subject
    message["Message-ID"] = f"<{uid}@example.test>"
    message.set_content("body")
    return message.as_bytes()


def _teams_message_bytes() -> bytes:
    message = EmailMessage()
    message["Date"] = "Tue, 16 Dec 2026 11:00:00 +0300"
    message["From"] = "Microsoft Teams <noreply@email.teams.microsoft.com>"
    message["To"] = "Student <student@itu.edu.tr>"
    message["Subject"] = "Ayşe replied"
    message["Message-ID"] = "<teams-1@example.test>"
    message.set_content(
        "<html><body><p>Teams wrapper</p><p>Here is the reply about the lab report deadline.</p></body></html>",
        subtype="html",
    )
    return message.as_bytes()


class DateSortedInboxTests(unittest.TestCase):
    def test_newer_date_comes_before_older_uid(self) -> None:
        fake = mail_client_tests.FakeImap()
        fake.messages = {
            "50": _header_message("50", date="Mon, 15 Dec 2026 08:00:00 +0300", subject="Older UID newer date"),
            "90": _header_message("90", date="Sun, 14 Dec 2026 08:00:00 +0300", subject="Higher UID older date"),
        }
        factory = mail_client_tests.FakeFactory(fake)
        client = ItuMailClient(
            username="student@itu.edu.tr",
            password="secret",
            imap_factory=factory,
        )
        original_uid = fake.uid
        fake.uid = lambda command, *args: (
            ("OK", [b"50 90"]) if command == "SEARCH" else original_uid(command, *args)
        )

        result = client.list_inbox(since_days=0, limit=10, sort="date")
        self.assertEqual(result["sort"], "date")
        self.assertEqual([row["uid"] for row in result["messages"]], ["50", "90"])

        by_uid = client.list_inbox(since_days=0, limit=10, sort="uid")
        self.assertEqual([row["uid"] for row in by_uid["messages"]], ["90", "50"])


class TeamsPreviewTests(unittest.TestCase):
    def test_detection_and_preview_strip_html(self) -> None:
        sender = "Microsoft Teams <noreply@email.teams.microsoft.com>"
        self.assertTrue(_is_teams_notification(sender, "Ayşe replied"))
        self.assertFalse(_is_teams_notification(sender, "Weekly digest"))
        preview = _teams_preview_text(_teams_message_bytes())
        self.assertIsNotNone(preview)
        assert preview is not None
        self.assertIn("lab report", preview)
        self.assertNotIn("<p>", preview)
        self.assertLessEqual(len(preview), 300)

    def test_list_inbox_uses_body_peek_for_teams_only(self) -> None:
        fake = mail_client_tests.FakeImap()
        fake.messages = {
            "101": _teams_message_bytes(),
            "102": _header_message("102", date="Mon, 1 Dec 2026 08:00:00 +0300"),
        }
        client = ItuMailClient(
            username="student@itu.edu.tr",
            password="secret",
            imap_factory=mail_client_tests.FakeFactory(fake),
        )
        result = client.list_inbox(since_days=0, limit=5)
        teams_row = next(row for row in result["messages"] if row["uid"] == "101")
        self.assertIn("teams_preview", teams_row)
        fetches = [str(call[2]) for call in fake.uid_calls if call[0] == "FETCH"]
        self.assertEqual(sum("BODY.PEEK[]" in item for item in fetches), 1)
        self.assertTrue(all("BODY.PEEK" in item for item in fetches))


class SyllabusSectionTests(unittest.TestCase):
    NUMBER = "150000001"
    LOGIN = (
        '<form method="post"><input name="itu_username"><input name="student_number">'
        '</form>'
    )
    SHELL = '<div class="student-number">No: <strong>' + NUMBER + '</strong></div><div class="content">{}</div>'
    ATTENDANCE = """
<div class="attendance-legend-text">
<div class="legend-item">- Minimum 7 lectures for attendance credit.</div>
<div class="legend-item">- Quizzes: lowest grade dropped.</div>
</div>
<div class="inner_headers">FIZ101E (Section: 11111)</div>
<table class="attendance-result-table"><thead><tr><th>Lecture</th>
<th title="28.09.2026, Monday, 14:30–17:29">1</th></tr></thead>
<tbody><tr><td>Attendance</td><td class="attendance-present"></td></tr></tbody></table>"""

    def setUp(self) -> None:
        self.signed_in = False

    def fake_site(self, session, method, url, *, validate_url, **kwargs):
        validate_url(url)
        if method == "POST":
            self.signed_in = True
            return self.reply(
                self.SHELL.format(self.ATTENDANCE),
                pool_account.STUDENT_URL + "attendance.php",
            )
        if url.endswith("/docs/syllabus/FIZ101E.pdf"):
            return SimpleNamespace(
                text="",
                content=b"%PDF-1.4 ok",
                url=url,
                status_code=200,
            )
        if self.signed_in and url.endswith("attendance.php"):
            return self.reply(self.SHELL.format(self.ATTENDANCE), url)
        return self.reply(self.LOGIN, pool_account.LOGIN_URL)

    @staticmethod
    def reply(text, url):
        return SimpleNamespace(text=text, url=url, status_code=200)

    def test_syllabus_combines_rules_and_pdf_text(self) -> None:
        patcher = patch.object(pool_account, "request_with_safe_redirects", self.fake_site)
        patcher.start()
        self.addCleanup(patcher.stop)
        with patch.object(
            pool_account,
            "extract_text_from_bytes",
            return_value={"text": "Midterm 30%, final 40%, quiz 30%."},
        ):
            result = PhysicsPoolClient(
                student_number=lambda: self.NUMBER,
                username="student@itu.edu.tr",
            ).get("syllabus")
        self.assertIn("Minimum 7 lectures", result["text"])
        self.assertIn("Midterm 30%", result["text"])
        self.assertEqual(result["courses"], ["FIZ 101E"])
        self.assertTrue(result["syllabus_pdf_urls"][0].endswith("FIZ101E.pdf"))

    def test_empty_pdf_text_reports_link(self) -> None:
        patcher = patch.object(pool_account, "request_with_safe_redirects", self.fake_site)
        patcher.start()
        self.addCleanup(patcher.stop)
        with patch.object(pool_account, "extract_text_from_bytes", return_value={"text": ""}):
            result = PhysicsPoolClient(
                student_number=lambda: self.NUMBER,
                username="student@itu.edu.tr",
            ).get("syllabus")
        self.assertIn("could not extract text", result["text"])
        self.assertIn("FIZ101E.pdf", result["text"])


class ExamDurationTests(unittest.TestCase):
    def test_unknown_end_uses_two_hour_default(self) -> None:
        from datetime import date, time

        event = _exam_event("u", "TST 1", "1", {}, date(2027, 1, 1), time(9, 0), None)
        self.assertEqual(event.end, event.start + DEFAULT_EXAM_DURATION)
        self.assertIn("süre bilinmiyor", event.description or "")

    def test_export_note_mentions_default_duration(self) -> None:
        app, _, _ = calendar_export_tests.make_app()
        result = app.export_exam_schedule_ics(["TST 202E"])
        self.assertIn("varsayılan süre", result["note"])


if __name__ == "__main__":
    unittest.main()

class TurkishTeamsSubjectTests(unittest.TestCase):
    def test_turkish_teams_notifications_are_recognised(self) -> None:
        from ninova_mcp.mail_client import _is_teams_notification

        sender = "Teams'de Ayşe <no-reply@teams.mail.microsoft>"
        self.assertTrue(_is_teams_notification(sender, "Ayşe, ING 201A CRN 15618 Friday kanalında yanıtladı"))
        self.assertTrue(_is_teams_notification(sender, "Ayşe, Genel kanalında gönderdi"))
        self.assertFalse(_is_teams_notification(sender, "Toplantı daveti"))
        self.assertFalse(_is_teams_notification("hoca@itu.edu.tr", "Ödev yanıtladı"))


class TeamsPaddingTests(unittest.TestCase):
    def test_zero_width_padding_is_removed(self) -> None:
        from email.message import EmailMessage

        from ninova_mcp.mail_client import _teams_preview_text

        message = EmailMessage()
        message.set_content("End the paragraph \u200c \u200c \u200c\u034f \u200c\n\nMerhaba,\n\nAyşe yanıt verdi")
        self.assertEqual(_teams_preview_text(bytes(message)), "End the paragraph Merhaba, Ayşe yanıt verdi")


class SyllabusLinkTests(unittest.TestCase):
    def test_the_listed_term_link_is_used(self) -> None:
        from unittest.mock import patch

        from ninova_mcp import pool_client
        from ninova_mcp.pool_account import PhysicsPoolClient

        listed = {"documents": [
            {"url": "https://fizikhavuz.itu.edu.tr/docs/syllabus/term-1/FIZ101E.pdf?v=1"},
            {"url": "https://fizikhavuz.itu.edu.tr/docs/syllabus/term-1/FIZ102E.pdf?v=2"},
        ]}
        client = PhysicsPoolClient(student_number=lambda: "1", syllabus_documents=lambda code: listed)
        with patch.object(pool_client.PoolSiteClient, "list_documents", side_effect=AssertionError("no network")):
            self.assertEqual(client._syllabus_url("FIZ 102E"),
                             "https://fizikhavuz.itu.edu.tr/docs/syllabus/term-1/FIZ102E.pdf?v=2")

    def test_no_listed_link_gives_none(self) -> None:

        from ninova_mcp import pool_client
        from ninova_mcp.pool_account import PhysicsPoolClient

        def down(code):
            raise pool_client.PoolSiteError("down")

        self.assertIsNone(PhysicsPoolClient(student_number=lambda: "1", syllabus_documents=down)._syllabus_url("FIZ 102E"))
        self.assertIsNone(PhysicsPoolClient(student_number=lambda: "1")._syllabus_url("FIZ 102E"))
