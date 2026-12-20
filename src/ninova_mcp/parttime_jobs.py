"""İTÜ part-time student jobs (yarizamanli.itu.edu.tr), public pages only.

The site is ASP.NET WebForms. Three pages need no login:

- ``Default.aspx``: student announcements and current hiring announcements
  (``div.birim-duyuru``: date, unit, start date, number of students, weekly
  hours, gross hourly pay, application window). Each hiring announcement has
  a "Detay" postback; that detail is not read.
- ``Esaslar.aspx``: the national rules on part-time student work
  (``h5`` part, ``h6`` heading, ``MADDE n`` paragraphs).
- ``Birimler.aspx``: the units that may employ part-time students. A unit's
  detail is a postback and is not read.

Applying needs ``Login.aspx`` and is not implemented.
"""

from __future__ import annotations

import re
from typing import Any

from bs4 import Tag

from .parsing import clean_text, make_soup, normalize_lookup_text
from .public_client import ItuPublicClient, ItuPublicError

PARTTIME_HOST = "yarizamanli.itu.edu.tr"
PARTTIME_BASE = f"https://{PARTTIME_HOST}"
HOME_URL = PARTTIME_BASE + "/Default.aspx"
RULES_URL = PARTTIME_BASE + "/Esaslar.aspx"
UNITS_URL = PARTTIME_BASE + "/Birimler.aspx"
_DATE_RE = re.compile(r"\d{2}\.\d{2}\.\d{4}")
_ARTICLE_RE = re.compile(r"^MADDE\s+(\d+[A-Za-z]?)\s*[-–]?\s*(.*)$", re.IGNORECASE)
TEXT_CHARS = 1500


class ItuPartTimeError(ItuPublicError):
    """The part-time jobs site could not be read."""


def _iso(date: str | None) -> str | None:
    if not date:
        return None
    day, month, year = date.split(".")
    return f"{year}-{month}-{day}"


def _hiring(node: Tag) -> dict[str, Any]:
    heading = node.find("h4")
    date_node = heading.select_one(".tarih") if heading else None
    date = clean_text(date_node.get_text(" ", strip=True)) if date_node else None
    heading_text = clean_text(heading.get_text(" ", strip=True)) if heading else ""
    unit = heading_text
    if date and unit.startswith(date):
        unit = unit[len(date):]
    unit = re.sub(r"\s*TARAFINDAN DUYURULUR\s*$", "", unit, flags=re.IGNORECASE).strip() or None
    text = clean_text(" ".join(p.get_text(" ", strip=True) for p in node.find_all("p")))
    text = re.sub(r"\s*Detay\s*$", "", text)
    item: dict[str, Any] = {
        "kind": "hiring",
        "date": date,
        "date_iso": _iso(date) if date and _DATE_RE.fullmatch(date) else None,
        "unit": unit,
        "title": f"{unit} yarı zamanlı öğrenci alımı" if unit else heading_text or None,
        "text": text or None,
        "url": HOME_URL,
    }
    start = re.search(r"(\d{2}\.\d{2}\.\d{4})\s*tarihinde", text)
    count = re.search(r"çalışmak üzere\s*(\d+)\s*yarı zamanlı", text)
    hours = re.search(r"ortalama\s*(\d+)\s*saat", text)
    pay = re.search(r"brüt ücret\s*([\d.,]+)\s*lira", text)
    window = re.search(r"tarihleri\s*:\s*(\d{2}\.\d{2}\.\d{4})\s*-\s*(\d{2}\.\d{2}\.\d{4})", text)
    item["start_date"] = start.group(1) if start else None
    item["positions"] = int(count.group(1)) if count else None
    item["weekly_hours"] = int(hours.group(1)) if hours else None
    if pay:
        raw = pay.group(1)
        try:
            item["gross_hourly_pay_try"] = float(raw.replace(".", "").replace(",", "."))
        except ValueError:
            item["gross_hourly_pay_try"] = None
    else:
        item["gross_hourly_pay_try"] = None
    if window:
        item["application_start"] = window.group(1)
        item["application_end"] = window.group(2)
    else:
        item["application_start"] = item["application_end"] = None
    return item


def _student_notice(node: Tag) -> dict[str, Any]:
    heading = node.find("h4")
    date_node = heading.select_one(".tarih") if heading else None
    date = clean_text(date_node.get_text(" ", strip=True)) if date_node else None
    title = clean_text(heading.get_text(" ", strip=True)) if heading else ""
    if date and title.startswith(date):
        title = title[len(date):].strip()
    text = clean_text(" ".join(
        p.get_text(" ", strip=True) for p in node.find_all("p") if p.find_parent("p") is None
    ))
    truncated = len(text) > TEXT_CHARS
    item: dict[str, Any] = {
        "kind": "student_notice",
        "date": date,
        "date_iso": _iso(date) if date and _DATE_RE.fullmatch(date) else None,
        "unit": None,
        "title": title or None,
        "text": (text[:TEXT_CHARS] + "…") if truncated else (text or None),
        "url": HOME_URL,
    }
    if truncated:
        item["text_truncated"] = True
    return item


def parse_announcements(html: str) -> dict[str, Any]:
    soup = make_soup(html)
    student: list[dict[str, Any]] = []
    hiring: list[dict[str, Any]] = []
    columns = soup.select(".icerik .duyuru")
    found_column = False
    for column in columns:
        heading = column.find("h5")
        label = normalize_lookup_text(heading.get_text(" ", strip=True)) if heading else ""
        entries = column.select(".birim-duyuru")
        if "ise alim" in label:
            found_column = True
            hiring.extend(_hiring(entry) for entry in entries)
        elif "ogrenci" in label:
            found_column = True
            student.extend(_student_notice(entry) for entry in entries)
    return {"hiring": hiring, "student_notices": student, "page_recognized": found_column}


def parse_rules(html: str) -> dict[str, Any]:
    soup = make_soup(html)
    content = soup.select_one(".icerik") or soup
    title_node = content.find("h2")
    articles: list[dict[str, Any]] = []
    part = None
    heading = None
    current: dict[str, Any] | None = None
    for node in content.find_all(["h5", "h6", "p"]):
        if node.name == "p" and node.find_parent("p") is not None:
            continue
        text = clean_text(node.get_text(" ", strip=True))
        if not text:
            continue
        if node.name == "h5":
            part = text
            continue
        if node.name == "h6":
            heading = text
            continue
        match = _ARTICLE_RE.match(text)
        if match:
            current = {"article": match.group(1), "part": part, "heading": heading, "paragraphs": []}
            if match.group(2):
                current["paragraphs"].append(match.group(2))
            articles.append(current)
            continue
        if current is None:
            current = {"article": None, "part": part, "heading": heading, "paragraphs": []}
            articles.append(current)
        current["paragraphs"].append(text)
    for article in articles:
        article["text"] = "\n".join(article.pop("paragraphs"))
    return {
        "title": clean_text(title_node.get_text(" ", strip=True)) if title_node else None,
        "articles": articles,
    }


def parse_units(html: str) -> list[str]:
    soup = make_soup(html)
    units = []
    for anchor in soup.select("a.linkBirim"):
        name = clean_text(anchor.get_text(" ", strip=True))
        if name:
            units.append(name)
    return list(dict.fromkeys(units))


class ItuPartTimeClient(ItuPublicClient):
    """Read-only client for yarizamanli.itu.edu.tr; never logs in."""

    ALLOWED_HOSTS = frozenset({PARTTIME_HOST})

    def _page(self, key: str, url: str) -> str:
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        try:
            html, _ = self._get_text(url)
        except ItuPublicError as exc:
            raise ItuPartTimeError(str(exc)) from exc
        return self._cache.set(key, html)

    def list_announcements(self, limit: int = 30) -> dict[str, Any]:
        bounded = max(1, min(int(limit), 100))
        parsed = parse_announcements(self._page("parttime_home", HOME_URL))
        items = parsed["hiring"] + parsed["student_notices"]
        items.sort(key=lambda item: item.get("date_iso") or "", reverse=True)
        result: dict[str, Any] = {
            "count": min(len(items), bounded),
            "hiring_count": len(parsed["hiring"]),
            "student_notice_count": len(parsed["student_notices"]),
            "announcements": items[:bounded],
            "url": HOME_URL,
            "source": PARTTIME_HOST,
            "note": (
                "Applications are made after signing in at yarizamanli.itu.edu.tr/Login.aspx; this "
                "tool does not sign in or apply. The per-announcement 'Detay' text is not read."
            ),
        }
        if not parsed["page_recognized"]:
            result["parse_warning"] = "Duyuru sütunları bulunamadı; sayfa yapısı değişmiş olabilir."
        elif not items:
            result["message"] = "Sitede şu anda güncel duyuru ya da işe alım duyurusu yok."
        return self._mark(result)

    def get_rules(self) -> dict[str, Any]:
        parsed = parse_rules(self._page("parttime_rules", RULES_URL))
        if not parsed["articles"]:
            parsed["parse_warning"] = "Usul ve esaslar metni bulunamadı; sayfa yapısı değişmiş olabilir."
        parsed.update({"count": len(parsed["articles"]), "url": RULES_URL, "source": PARTTIME_HOST})
        return self._mark(parsed)

    def list_units(self, query: str | None = None) -> dict[str, Any]:
        units = parse_units(self._page("parttime_units", UNITS_URL))
        total = len(units)
        if query:
            target = normalize_lookup_text(query)
            units = [unit for unit in units if target in normalize_lookup_text(unit)]
        result: dict[str, Any] = {
            "count": len(units),
            "total": total,
            "units": units,
            "query": query,
            "url": UNITS_URL,
            "source": PARTTIME_HOST,
        }
        if not total:
            result["parse_warning"] = "Birim listesi boş döndü; sayfa yapısı değişmiş olabilir."
        return self._mark(result)


class PartTimeToolsMixin:
    """Tool methods mixed into ``NinovaMcpApp``; the client is created on first use."""

    _client_lock: Any

    @property
    def itu_parttime(self) -> ItuPartTimeClient:
        client = getattr(self, "_itu_parttime", None)
        if client is None:
            with self._client_lock:
                client = getattr(self, "_itu_parttime", None)
                if client is None:
                    client = ItuPartTimeClient()
                    self._itu_parttime = client
        return client

    def parttime_list_announcements(self, limit: int = 30) -> dict[str, Any]:
        """Current part-time student hiring announcements and student notices."""
        return self.itu_parttime.list_announcements(limit=limit)

    def parttime_get_rules(self) -> dict[str, Any]:
        """The rules on part-time student work, article by article."""
        return self.itu_parttime.get_rules()

    def parttime_list_units(self, query: str | None = None) -> dict[str, Any]:
        """Units that may employ part-time students."""
        return self.itu_parttime.list_units(query)


PARTTIME_TOOLS: list[dict[str, Any]] = [
    {
        "name": "parttime_list_announcements",
        "title": "Part-time Student Job Announcements",
        "description": (
            "Read the public announcements of İTÜ's part-time student work system "
            "(yarizamanli.itu.edu.tr), newest first. kind='hiring' items carry the hiring unit, "
            "announcement date, start date, number of positions, average weekly hours, gross hourly "
            "pay in TRY and the application window; kind='student_notice' items are general notices "
            "to working students. An empty list with 'message' means the site has no current "
            "announcement. Does not sign in or apply. Needs no credentials."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 30}},
            "additionalProperties": False,
        },
    },
    {
        "name": "parttime_get_rules",
        "title": "Part-time Student Work Rules",
        "description": (
            "Read the rules for part-time student work at Turkish universities as published on "
            "yarizamanli.itu.edu.tr (Usul ve Esaslar), article by article: part, heading, article "
            "number and text. Needs no credentials."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "parttime_list_units",
        "title": "Units Hiring Part-time Students",
        "description": (
            "List the İTÜ units that may employ part-time students (Çalışılabilir Birimler), "
            "optionally filtered by part of a unit name, case and accents ignored. Needs no "
            "credentials."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string", "maxLength": 120}},
            "additionalProperties": False,
        },
    },
]
