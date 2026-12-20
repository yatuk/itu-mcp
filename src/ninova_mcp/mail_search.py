"""Folder list, search and conversations over the read-only İTÜ Mail connection.

Everything here selects folders read-only and fetches with ``BODY.PEEK``, so
no message is ever marked as read.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from email import message_from_bytes, policy
from typing import Any

from .mail_client import (
    MAX_MESSAGE_BYTES,
    ItuMailClient,
    ItuMailError,
    _attach_teams_previews,
    _format_imap_search_date,
    _is_teams_notification,
    _message_body,
    _message_headers,
    _metadata_flags,
    _metadata_number,
    folder_entries,
    mailbox_argument,
)

ALL_FOLDERS = "ALL"
MAX_SEARCH_LIMIT = 200
FETCH_BATCH = 200
MAX_THREAD_MESSAGES = 30
_HEADER_FIELDS = "DATE FROM TO CC SUBJECT MESSAGE-ID"
_SKIPPED_IN_ALL = {"trash", "junk", "drafts"}
_MESSAGE_ID_RE = re.compile(r"<[^<>\s\"\\]{3,400}>")
_INTERNALDATE_RE = re.compile(rb'INTERNALDATE "([^"]+)"')


def parse_day(value: str | None, name: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise ItuMailError(f"{name} must be a date such as 2025-09-30.") from exc


def _day_criterion(value: date) -> str:
    return _format_imap_search_date(datetime(value.year, value.month, value.day, tzinfo=UTC))


def case_variants(text: str) -> list[str]:
    """The text with its Turkish upper and lower case forms.

    The server folds case by general Unicode rules, under which 'sınav' does
    not match 'SINAV' and 'bilgi' does not match 'BİLGİ'.
    """
    if not any(letter in text for letter in "iıİI"):
        return [text]
    upper = text.replace("i", "İ").replace("ı", "I").upper()
    lower = text.replace("İ", "i").replace("I", "ı").lower()
    return list(dict.fromkeys([text, upper, lower]))


def _clean_term(value: str | None, name: str) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > 200:
        raise ItuMailError(f"{name} is too long (200 characters at most).")
    return text


def _run(connection: Any, criteria: list[str], literal: str | None = None) -> set[int]:
    if literal is None:
        status, data = connection.uid("SEARCH", None, *(criteria or ["ALL"]))
    else:
        # imaplib sends the literal after the last argument.
        connection.literal = literal.encode("utf-8")
        status, data = connection.uid("SEARCH", "CHARSET", "UTF-8", *criteria)
    if status != "OK":
        raise ItuMailError("İTÜ Mail could not search the selected folder.")
    return {int(item) for item in ((data or [b""])[0] or b"").split() if item.isdigit()}


def _matching(connection: Any, flags: list[str], terms: list[tuple[str, str]]) -> set[int]:
    """Every condition must hold. A text condition holds in any of its case variants."""
    found = _run(connection, flags) if flags or not terms else None
    for key, text in terms:
        hits: set[int] = set()
        for variant in case_variants(text):
            hits |= _run(connection, [key], variant)
        found = hits if found is None else found & hits
        if not found:
            return set()
    return found or set()


def _fetch(connection: Any, uids: list[int], items: str) -> list[tuple[bytes, bytes]]:
    """``(metadata, literal)`` per message; metadata includes what follows the literal."""
    rows: list[tuple[bytes, bytes]] = []
    for start in range(0, len(uids), FETCH_BATCH):
        batch = ",".join(str(uid) for uid in uids[start:start + FETCH_BATCH])
        status, data = connection.uid("FETCH", batch, items)
        if status != "OK":
            raise ItuMailError("İTÜ Mail could not read the matching messages.")
        for item in data or []:
            if isinstance(item, tuple) and len(item) >= 2:
                if b"UID " in item[0]:
                    rows.append((item[0], item[1]))
                elif rows:
                    # A long file name inside BODYSTRUCTURE arrives as its own literal.
                    rows[-1] = (rows[-1][0] + rows[-1][1] + item[0], item[1])
            elif isinstance(item, bytes) and b"UID " in item and item.strip() != b")":
                rows.append((item, b""))
            elif isinstance(item, bytes) and rows:
                rows[-1] = (rows[-1][0] + item, rows[-1][1])
    return rows


def _received(metadata: bytes) -> datetime:
    match = _INTERNALDATE_RE.search(metadata)
    if match:
        try:
            return datetime.strptime(match.group(1).decode("ascii").strip(), "%d-%b-%Y %H:%M:%S %z")
        except ValueError:
            pass
    return datetime.min.replace(tzinfo=UTC)


def list_folders(client: ItuMailClient) -> dict[str, Any]:
    folders = []
    with client._connection() as connection:
        for entry in folder_entries(connection):
            status, data = connection.status(entry["quoted"], "(MESSAGES UNSEEN)")
            raw = (data or [b""])[0] or b""
            folders.append({
                "name": entry["name"],
                "role": entry["role"],
                "messages": _metadata_number(raw, b"MESSAGES") if status == "OK" else None,
                "unread": _metadata_number(raw, b"UNSEEN") if status == "OK" else None,
            })
    return {"count": len(folders), "folders": folders, "read_only": True}


def _folders_for(connection: Any, folder: str) -> tuple[list[str], list[str]]:
    if str(folder).strip().upper() != ALL_FOLDERS:
        return [mailbox_argument(folder)], []
    entries = folder_entries(connection)
    used = [e["name"] for e in entries if e["role"] not in _SKIPPED_IN_ALL]
    return used, [e["name"] for e in entries if e["role"] in _SKIPPED_IN_ALL]


def _search_details(client: ItuMailClient, connection: Any, name: str, uids: list[int]) -> dict[int, dict[str, Any]]:
    client._select_mailbox(connection, name)
    rows = _fetch(
        connection, uids,
        f"(UID FLAGS RFC822.SIZE BODYSTRUCTURE BODY.PEEK[HEADER.FIELDS ({_HEADER_FIELDS})])",
    )
    details = {}
    for meta, raw in rows:
        uid = _metadata_number(meta, b"UID")
        if uid is None:
            continue
        state = _metadata_flags(meta)
        headers = _message_headers(message_from_bytes(raw, policy=policy.default))
        details[uid] = {
            "uid": str(uid),
            "mailbox": name,
            **headers,
            "size_bytes": _metadata_number(meta, b"RFC822.SIZE"),
            "unread": "\\Seen" not in state,
            "flagged": "\\Flagged" in state,
            "answered": "\\Answered" in state,
            "has_attachments": b'"attachment"' in meta.lower(),
        }
        if _is_teams_notification(headers.get("from", ""), headers.get("subject", "")):
            details[uid]["_teams"] = True
    teams_uids = [uid for uid, row in details.items() if row.pop("_teams", False)]
    if teams_uids:
        team_rows = [details[uid] for uid in teams_uids if uid in details]
        _attach_teams_previews(connection, team_rows)
    return details


def search(
    client: ItuMailClient,
    *,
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
    limit = max(1, min(int(limit), MAX_SEARCH_LIMIT))
    offset = max(0, int(offset))
    start, end = parse_day(since, "since"), parse_day(before, "before")
    flags: list[str] = []
    if unread_only:
        flags.append("UNSEEN")
    if flagged_only:
        flags.append("FLAGGED")
    if start:
        flags += ["SINCE", _day_criterion(start)]
    if end:
        flags += ["BEFORE", _day_criterion(end)]
    if with_attachments:
        flags += ["HEADER", "Content-Type", '"multipart/mixed"']
    terms = [
        (key, term)
        for key, name, value in (
            ("FROM", "sender", sender), ("TO", "recipient", recipient),
            ("SUBJECT", "subject", subject), ("TEXT", "text", text),
        )
        if (term := _clean_term(value, name))
    ]

    with client._connection() as connection:
        folders, skipped = _folders_for(connection, folder)
        matches: list[tuple[datetime, str, int]] = []
        for name in folders:
            client._select_mailbox(connection, name)
            uids = sorted(_matching(connection, flags, terms))
            if uids:
                matches += [
                    (_received(meta), name, uid)
                    for meta, _ in _fetch(connection, uids, "(UID INTERNALDATE)")
                    if (uid := _metadata_number(meta, b"UID")) is not None
                ]
        matches.sort(key=lambda item: (item[0], item[2]), reverse=True)
        page = matches[offset:offset + limit]
        details = {
            name: _search_details(client, connection, name, [uid for _, owner, uid in page if owner == name])
            for name in dict.fromkeys(item[1] for item in page)
        }
    messages = [details[name][uid] for _, name, uid in page if uid in details[name]]
    return {
        "read_only": True,
        "searched_folders": folders,
        "skipped_folders": skipped,
        "matched_count": len(matches),
        "returned_count": len(messages),
        "offset": offset,
        "next_offset": offset + limit if offset + limit < len(matches) else None,
        "oldest_match": matches[-1][0].date().isoformat() if matches else None,
        "messages": messages,
    }


def get_thread(
    client: ItuMailClient, uid: str, *, mailbox: str = "INBOX", max_messages: int = 15, max_chars: int = 4000,
) -> dict[str, Any]:
    """Every saved message of one conversation, oldest first, received and sent."""
    mailbox = mailbox_argument(mailbox)
    uid = str(uid).strip()
    if not re.fullmatch(r"[1-9][0-9]{0,19}", uid):
        raise ItuMailError("Message UID must be a positive integer returned by a mail listing.")
    max_messages = max(1, min(int(max_messages), MAX_THREAD_MESSAGES))
    max_chars = max(500, min(int(max_chars), 20_000))
    with client._connection() as connection:
        client._select_mailbox(connection, mailbox)
        rows = _fetch(connection, [int(uid)], "(UID BODY.PEEK[HEADER.FIELDS (MESSAGE-ID REFERENCES IN-REPLY-TO)])")
        if not rows:
            raise ItuMailError("That message UID was not found in the folder.")
        # The oldest references name the start of the conversation, so keep both ends.
        ids = list(dict.fromkeys(_MESSAGE_ID_RE.findall(rows[0][1].decode("utf-8", errors="replace"))))
        ids = [value for value in ids if value.isascii()]
        ids = ids if len(ids) <= 12 else ids[:4] + ids[-8:]
        folders, _ = _folders_for(connection, ALL_FOLDERS)
        folders = [mailbox, *(name for name in folders if name != mailbox)]
        found: dict[str, dict[str, Any]] = {}
        for name in folders:
            client._select_mailbox(connection, name)
            uids: set[int] = {int(uid)} if name == mailbox else set()
            for value in ids:
                for header in ("Message-ID", "References", "In-Reply-To"):
                    uids |= _run(connection, ["HEADER", header, f'"{value}"'])
            for number in sorted(uids)[-MAX_THREAD_MESSAGES:]:
                # One at a time: a body can be large.
                for meta, raw in _fetch(
                    connection, [number], f"(UID INTERNALDATE BODY.PEEK[]<0.{MAX_MESSAGE_BYTES}>)",
                ):
                    message = message_from_bytes(raw, policy=policy.default)
                    headers = _message_headers(message)
                    body, attachments, truncated = _message_body(message, max_chars=max_chars)
                    # The same message can be saved in two folders.
                    found.setdefault(headers["message_id"] or f"{name}:{number}", {
                        "uid": str(number), "mailbox": name, **headers,
                        "received": _received(meta).isoformat(),
                        "body_text": body, "body_truncated": truncated, "attachments": attachments,
                    })
    messages = sorted(found.values(), key=lambda item: datetime.fromisoformat(item["received"]))
    return {
        "read_only": True,
        "message_count": len(messages),
        "returned_count": min(len(messages), max_messages),
        "messages": messages[-max_messages:],
        "searched_folders": folders,
    }
