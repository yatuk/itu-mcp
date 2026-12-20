"""Readers for İTÜ Portal pages that have no JSON service behind them.

The internship, scholarship and dorm pages are ASP.NET WebForms pages: the
data is in the markup. Campus events come from the Portal's ``GetEtkinlik``
service; one event's detail page lives on the public ``etkinlik.itu.edu.tr``
site and needs no login.

Every parser reads only the page body (``#page-wrapper``), never the sidebar,
which carries the student's name. An empty-state message is reported as
such; a page whose expected markup is missing raises instead of looking empty.
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import datetime
from typing import Any

from bs4 import Tag

import requests

from .client import DEFAULT_HEADERS, DEFAULT_TIMEOUT, NinovaError
from .http_security import request_with_safe_redirects, require_https_host
from .parsing_common import TURKIYE_TZ, clean_text, make_soup, normalize_lookup_text

PORTAL = "https://portal.itu.edu.tr"
EVENT_HOST = "etkinlik.itu.edu.tr"
EVENT_DETAIL_URL = f"https://{EVENT_HOST}/EtkinlikDetay.aspx"

INTERNSHIP_ANNOUNCEMENTS_PATH = "/apps/ogrenci/staj-islemleri/staj-duyuru.aspx"
INTERNSHIP_INFO_PATH = "/apps/ogrenci/staj-islemleri/staj-bilgileri.aspx"
INTERNSHIP_RULES_PATH = "/apps/ogrenci/staj-islemleri/staj-esaslari.aspx"
SCHOLARSHIP_APPLICATIONS_PATH = "/apps/ogrenci/burs-islemleri/"
SCHOLARSHIP_ACTIVE_PATH = "/apps/ogrenci/burs-islemleri/aktif-burslar.aspx"
DORM_PATH = "/apps/yurt/"
DORM_HISTORY_PATH = "/apps/yurt/basvuru/yurt-basvuru-gecmisi.aspx"

# Longest free text returned for one field, in characters.
TEXT_LIMIT = 4000
LONG_TEXT_LIMIT = 8000

_DATE_RE = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?:\s+(\d{1,2}):(\d{2}))?")


class PortalPageError(NinovaError):
    """A Portal page did not carry the markup this reader expects."""


def _cut(text: str, limit: int = TEXT_LIMIT) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit].rstrip() + " [...]", True


def portal_datetime(value: str | None) -> str | None:
    """ISO form (Europe/Istanbul, UTC+3) of ``dd.mm.yyyy`` or ``dd.mm.yyyy HH:MM``.

    A date without a time is returned as ``YYYY-MM-DD``.
    """
    match = _DATE_RE.search(value or "")
    if not match:
        return None
    day, month, year, hour, minute = match.groups()
    try:
        if hour is None:
            return datetime(int(year), int(month), int(day)).date().isoformat()
        stamp = datetime(int(year), int(month), int(day), int(hour), int(minute), tzinfo=TURKIYE_TZ)
    except ValueError:
        return None
    return stamp.isoformat(timespec="minutes")


def _date_range(value: str | None) -> tuple[str | None, str | None]:
    found = [portal_datetime(match.group(0)) for match in _DATE_RE.finditer(value or "")]
    return (found[0] if found else None, found[1] if len(found) > 1 else None)


def _body(html: str, page: str) -> Tag:
    soup = make_soup(html)
    body = soup.find(id="page-wrapper")
    if not isinstance(body, Tag):
        raise PortalPageError(f"The Portal {page} page did not carry its content area (#page-wrapper).")
    for junk in body(["script", "style"]):
        junk.decompose()
    return body


def _text_without_english(node: Tag | None) -> tuple[str, str | None]:
    """Turkish text of a cell and the text of its ``.labelEN`` spans, apart."""
    if node is None:
        return "", None
    english = " ".join(clean_text(span.get_text(" ", strip=True)) for span in node.select(".labelEN"))
    copy = make_soup(str(node))
    for span in copy.select(".labelEN"):
        span.decompose()
    return clean_text(copy.get_text(" ", strip=True)), clean_text(english) or None


def _alerts(body: Tag) -> list[str]:
    """Texts of the page's alert boxes, outermost only, outside tables and modals."""
    notices: list[str] = []
    for alert in body.select(".alert"):
        if alert.find_parent(class_="alert") or alert.find_parent("table") or alert.find_parent(class_="modal"):
            continue
        text = clean_text(alert.get_text(" ", strip=True))
        if text and text not in notices:
            notices.append(_cut(text)[0])
    return notices


# Known table headers, mapped to stable keys. Unknown headers get a slug.
_HEADER_KEYS = {
    "fakulte": "faculty",
    "asama": "stage",
    "basvuru durumu": "status",
    "durum": "status",
    "tarih": "date",
    "burs adi": "name",
    "baslangic tarihi": "start_date",
    "bitis tarihi": "end_date",
    "sure": "duration",
    "miktar": "amount",
    "yurt": "dorm",
    "yurt adi": "dorm",
    "donem": "term",
    "basvuru tarihi": "applied_at",
    "oda": "room",
    "aciklama": "note",
}
_SKIPPED_HEADERS = {"islem", "islemler", ""}


def _header_key(text: str) -> str:
    lookup = normalize_lookup_text(text)
    if lookup in _HEADER_KEYS:
        return _HEADER_KEYS[lookup]
    return re.sub(r"[^a-z0-9]+", "_", lookup).strip("_") or "column"


def read_tables(body: Tag) -> list[dict[str, Any]]:
    """Every data table of the page: headers, rows keyed by header, and an empty-state message.

    A row with a single cell that spans the table is the page's "no records"
    line: it is returned as ``empty_message`` and not as a row.
    """
    tables: list[dict[str, Any]] = []
    for table in body.find_all("table"):
        if table.find_parent(class_="modal"):
            continue
        header_cells = table.select("thead th") or table.find_all("th")
        headers = [clean_text(cell.get_text(" ", strip=True)) for cell in header_cells]
        if not headers:
            continue
        keys = [_header_key(text) for text in headers]
        rows: list[dict[str, Any]] = []
        empty_message = None
        body_rows = table.select("tbody > tr") or [tr for tr in table.find_all("tr") if not tr.find("th")]
        for tr in body_rows:
            cells = tr.find_all("td", recursive=False)
            if not cells:
                continue
            if len(cells) == 1 and len(headers) > 1:
                empty_message = clean_text(cells[0].get_text(" ", strip=True)) or None
                continue
            row: dict[str, Any] = {}
            for key, header, cell in zip(keys, headers, cells):
                if normalize_lookup_text(header) in _SKIPPED_HEADERS:
                    continue
                row[key] = _cut(clean_text(cell.get_text(" ", strip=True)))[0] or None
            if any(value is not None for value in row.values()):
                rows.append(row)
        tables.append({
            "headers": [text for text in headers if normalize_lookup_text(text) not in _SKIPPED_HEADERS],
            "rows": rows,
            "count": len(rows),
            "empty_message": empty_message,
        })
    return tables


def _heading(body: Tag) -> str | None:
    heading = body.find(["h1", "h2"])
    return clean_text(heading.get_text(" ", strip=True)) if heading else None


# -- internships --------------------------------------------------------------


def parse_internship_announcements(html: str) -> dict[str, Any]:
    """Announcements of the student's faculty on ``staj-duyuru.aspx``.

    Each announcement is a ``.doc-detail`` element whose ``data-*`` attributes
    carry what the page's detail window shows.
    """
    body = _body(html, "internship announcements")
    items = []
    for node in body.select(".doc-detail"):
        def data(name: str) -> str:
            return clean_text(html_lib.unescape(str(node.get(f"data-{name}") or "")))

        title = data("duyurubasligi") or clean_text(node.get_text(" ", strip=True))
        content, cut = _cut(data("duyuruicerigi"))
        date_text = data("islemtarihi") or None
        items.append({
            "title": title or None,
            "unit": data("akademikbirim") or None,
            "department": data("akademikbolum") or None,
            "content": content or None,
            "content_truncated": cut,
            "date": date_text,
            "date_iso": portal_datetime(date_text),
        })
    empty = body.find(id="MainContent_NoAnnouncement")
    if not items and empty is None:
        raise PortalPageError("The internship announcements page carried neither announcements nor its empty-state message.")
    return {
        "count": len(items),
        "announcements": items,
        "empty_message": clean_text(empty.get_text(" ", strip=True)) if empty is not None and not items else None,
    }


_INTERNSHIP_FIELDS = {
    "bolum": "department",
    "firma adi": "company",
    "staj turu": "type",
    "staj kapsami": "scope",
    "staj yapilis sekli": "style",
    "gun sayisi": "days",
    "baslangic tarihi - bitis tarihi": "date_range",
    "donem tipi": "term_type",
    "staj durumu": "status",
    "aciklama": "note",
    "yorumlar": "comments",
    "gecerlilik": "validity",
}
# Rows that hold only buttons (print, download): nothing to read.
_INTERNSHIP_BUTTON_ROWS = {"staj gunlerini yazdir", "sgk belgelerini indir"}


def _label(cell: Tag) -> str:
    bold = cell.find("b") or cell
    first = next((clean_text(str(text)) for text in bold.find_all(string=True) if clean_text(str(text))), "")
    return first


def _internship_documents(table: Tag | None) -> list[dict[str, Any]]:
    documents = []
    if table is None:
        return documents
    for row in table.select("tr.staj-belge-container"):
        cells = row.find_all("td", recursive=False)
        if len(cells) < 2:
            continue
        marker = cells[0].find(class_=re.compile(r"(green|red)-label"))
        marker_classes = (marker.get("class") or []) if marker else []
        name_cell = make_soup(str(cells[1]))
        for paragraph in name_cell.find_all("p"):
            paragraph.decompose()
        name, name_en = _text_without_english(name_cell)
        uploaded = row.find(id=re.compile(r"lblDownloadFormDate_\d+$"))
        uploaded_text = clean_text(uploaded.get_text(" ", strip=True)) if uploaded else None
        upload_button = row.find(id=re.compile(r"btnYukle_\d+$"))
        note_cell = cells[3] if len(cells) > 3 else None
        note = None
        window_start = window_end = None
        if note_cell is not None:
            interval = note_cell.find(id=re.compile(r"lblDateInterval_\d+$"))
            note = clean_text(interval.get_text(" ", strip=True)) if interval else None
            if note and "tarih aral" in normalize_lookup_text(note):
                window_start, window_end = _date_range(note)
        documents.append({
            "name": name or None,
            "name_en": name_en,
            "done": True if "green-label" in marker_classes else False if "red-label" in marker_classes else None,
            "uploaded_at": portal_datetime(uploaded_text) if uploaded_text else None,
            "upload_open": None if upload_button is None else not (
                upload_button.has_attr("disabled") or "custom-disabled" in (upload_button.get("class") or [])
            ),
            "upload_window_start": window_start,
            "upload_window_end": window_end,
            "note": _cut(note)[0] if note else None,
        })
    return documents


def parse_internship_info(html: str) -> dict[str, Any]:
    """The student's internships on ``staj-bilgileri.aspx``: one panel per internship."""
    body = _body(html, "internship info")
    form = body.find("form") or body
    internships = []
    for panel in form.select(".panel"):
        if panel.find_parent(class_="modal") or not panel.select(".staj-container"):
            continue
        title_node = panel.select_one(".panel-title strong") or panel.select_one(".panel-title")
        tables = panel.find_all("table")
        fields: dict[str, Any] = {}
        other: dict[str, Any] = {}
        if tables:
            for row in tables[0].find_all("tr"):
                cells = row.find_all("td", recursive=False)
                if len(cells) < 2:
                    continue
                label = _label(cells[0])
                lookup = normalize_lookup_text(label)
                if lookup in _INTERNSHIP_BUTTON_ROWS:
                    continue
                value, value_en = _text_without_english(cells[1])
                value = _cut(value)[0] or None
                key = _INTERNSHIP_FIELDS.get(lookup)
                if key is None:
                    if label:
                        other[label] = value
                    continue
                if lookup == "yorumlar" and value and "henuz yorum" in normalize_lookup_text(value):
                    value = None
                if value == "-":
                    value = None
                fields[key] = value
                if value_en and key in ("style", "term_type", "status", "validity"):
                    fields[f"{key}_en"] = value_en
        start, end = _date_range(fields.get("date_range"))
        days = fields.get("days")
        internships.append({
            "title": clean_text(title_node.get_text(" ", strip=True)) if title_node else None,
            **fields,
            "start_date": start,
            "end_date": end,
            "days": int(days) if isinstance(days, str) and days.isdigit() else days,
            "documents": _internship_documents(tables[1] if len(tables) > 1 else None),
            **({"other_fields": other} if other else {}),
        })
    notices = [text for text in _alerts(form) if "sikca sorulan" not in normalize_lookup_text(text)]
    if not internships and not notices and not form.find(["h1", "h2"]):
        raise PortalPageError("The internship info page carried neither internships nor a message.")
    return {
        "count": len(internships),
        "internships": internships,
        "notices": notices,
        "empty_message": (notices[0] if notices else "The page lists no internship.") if not internships else None,
    }


def parse_internship_rules(html: str) -> dict[str, Any]:
    """Internship rules of each active program on ``staj-esaslari.aspx``."""
    body = _body(html, "internship rules")
    accordion = body.find(id="info_accordion")
    programs = []
    for panel in accordion.select(".panel") if isinstance(accordion, Tag) else []:
        title = panel.select_one(".panel-title")
        content = panel.select_one(".panel-body")
        text, cut = _cut(clean_text(content.get_text(" ", strip=True)) if content else "", LONG_TEXT_LIMIT)
        programs.append({
            "program": clean_text(title.get_text(" ", strip=True)) if title else None,
            "rules": text or None,
            "rules_truncated": cut,
            "rules_entered": bool(text) and "sisteme girilmemis" not in normalize_lookup_text(text),
        })
    if not programs and not _alerts(body):
        raise PortalPageError("The internship rules page carried neither program rules nor a message.")
    return {"count": len(programs), "programs": programs, "notices": _alerts(body)}


# -- scholarships and dorm ----------------------------------------------------


def parse_table_page(html: str, page: str) -> dict[str, Any]:
    """Heading, alert texts and tables of a plain Portal list page."""
    body = _body(html, page)
    return {"heading": _heading(body), "notices": _alerts(body), "tables": read_tables(body)}


# -- campus events ------------------------------------------------------------

_LISTED_DATE_RE = re.compile(r"\(\s*(\d{1,2}\.\d{1,2}\.\d{4})\s*\)\s*$")


def event_detail_url(event_id: Any) -> str | None:
    text = str(event_id or "").strip()
    if not re.fullmatch(r"[0-9]{1,10}", text):
        return None
    return f"{EVENT_DETAIL_URL}?etkinlik={text}"


def campus_events(data: Any) -> list[dict[str, Any]]:
    """Normalize ``GetEtkinlik``. A failed status or a missing list raises.

    ``EtkinlikAciklamasi`` is a cut summary followed by a date in brackets.
    That date is the one the Portal prints next to the event; for some events
    it is the publication date, so the detail page's dates are the real ones.
    """
    if not isinstance(data, dict):
        raise NinovaError("Portal GetEtkinlik returned an unrecognized response.")
    status = data.get("StatusCode")
    if status is not None and (isinstance(status, bool) or status not in (0, "0")):
        raise NinovaError("Portal GetEtkinlik reported a failed status.")
    rows = data.get("EtkinlikInformationList")
    if not isinstance(rows, list):
        raise NinovaError("Portal GetEtkinlik did not include an event list.")
    events = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        name = clean_text(make_soup(html_lib.unescape(str(item.get("EtkinlikAdi") or ""))).get_text(" ", strip=True))
        description = clean_text(
            make_soup(html_lib.unescape(str(item.get("EtkinlikAciklamasi") or ""))).get_text(" ", strip=True)
        )
        match = _LISTED_DATE_RE.search(description)
        listed = portal_datetime(match.group(1)) if match else None
        summary = description[:match.start()].strip() if match else description
        truncated = summary.endswith("..")
        summary = summary.rstrip(".").rstrip() if truncated else summary
        event_id = str(item.get("ObjectId") or "").strip() or None
        events.append({
            "id": event_id,
            "name": name or None,
            "summary": summary or None,
            "summary_truncated": truncated,
            "listed_date": listed,
            "url": event_detail_url(event_id),
        })
    return events


def parse_event_detail(html: str, event_id: str) -> dict[str, Any]:
    """One event page of ``etkinlik.itu.edu.tr``: dates, place, category, description."""
    soup = make_soup(html)
    for junk in soup(["script", "style"]):
        junk.decompose()
    title_node = soup.select_one(".ttl-wrapper h1") or soup.find("h1")
    media = soup.select_one(".event-detail .media-body")
    if title_node is None or media is None:
        raise PortalPageError("The event page did not carry an event (title or detail block missing).")
    labelled: dict[str, str] = {}
    labelled_nodes = set()
    for heading in media.select("h4.media-heading"):
        value = heading.find_next_sibling("p")
        if value is not None:
            labelled[normalize_lookup_text(heading.get_text(" ", strip=True))] = clean_text(value.get_text(" ", strip=True))
            labelled_nodes.add(id(value))
    description_parts = [
        clean_text(paragraph.get_text(" ", strip=True))
        for paragraph in media.find_all("p", recursive=False)
        if id(paragraph) not in labelled_nodes
    ]
    description, cut = _cut(" ".join(part for part in description_parts if part), LONG_TEXT_LIMIT)
    when = labelled.get("tarih")
    start, end = _date_range(when)
    crumbs = [clean_text(li.get_text(" ", strip=True)) for li in soup.select(".breadcrumb li")]

    def coordinate(node_id: str) -> float | None:
        node = soup.find(id=node_id)
        try:
            return float(clean_text(node.get_text())) if node else None
        except ValueError:
            return None

    return {
        "id": event_id,
        "title": clean_text(title_node.get_text(" ", strip=True)) or None,
        "when": when,
        "start": start,
        "end": end,
        "place": labelled.get("mekan") or None,
        "category": labelled.get("etkinlik kategorisi") or (crumbs[1] if len(crumbs) > 2 else None),
        "description": description or None,
        "description_truncated": cut,
        "latitude": coordinate("lbLat"),
        "longitude": coordinate("lbLgt"),
        "url": event_detail_url(event_id),
    }


def _validate_event_url(url: str) -> None:
    require_https_host(url, {EVENT_HOST})


def fetch_event_detail(event_id: str, session: requests.Session | None = None) -> dict[str, Any]:
    """Read one public event page. No cookie or credential is sent to this host.

    A fresh session is used, so the Portal sign-on cookies never reach
    ``etkinlik.itu.edu.tr``. Every redirect target must stay on that host
    over HTTPS.
    """
    url = event_detail_url(event_id)
    if url is None:
        raise NinovaError("event_id must be the numeric id of a listed event.")
    own_session = session is None
    session = session or requests.Session()
    try:
        response = request_with_safe_redirects(
            session, "GET", url, validate_url=_validate_event_url,
            headers=dict(DEFAULT_HEADERS), timeout=DEFAULT_TIMEOUT,
        )
    except (requests.RequestException, ValueError) as exc:
        # ValueError covers UnsafeUrlError: a redirect off etkinlik.itu.edu.tr or off HTTPS.
        raise NinovaError(f"The event page could not be read: {exc.__class__.__name__}: {str(exc)[:200]}") from exc
    finally:
        if own_session:
            session.close()
    if response.status_code >= 400:
        raise NinovaError(f"The event page returned HTTP {response.status_code}.")
    response.encoding = response.encoding or "utf-8"
    return parse_event_detail(response.text, str(event_id).strip())
