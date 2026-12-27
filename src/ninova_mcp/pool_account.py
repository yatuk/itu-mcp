"""Read-only client for the student pages of the physics pool site.

fizikhavuz.itu.edu.tr has a student area for FIZ courses with the exam hall,
exam results, attendance, quiz grades, past exams and objections. Its sign-in
form asks for the İTÜ username and the 9-digit student number, and no
password. The number therefore works like a password here: it is sent only to
that host, it never appears in results or errors, and no tool takes a username
or number as an argument, so only the configured student's own record is read.

The site also has forms for filing objections. Nothing here submits them.
"""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Callable
from typing import Any
from urllib.parse import quote, urljoin, urlsplit

import requests
from bs4 import Tag

from .cache import TtlCache, parse_ttl_seconds
from .client import DEFAULT_HEADERS, DEFAULT_TIMEOUT, NinovaAuthError, NinovaError
from .credentials import resolve_credentials
from .http_security import request_with_safe_redirects, require_https_host, retry_transient_get
from .parsing_common import clean_text, make_soup
from .text_extract import MAX_EXTRACT_BYTES, extract_text_from_bytes

PHYSICS_HOST = "fizikhavuz.itu.edu.tr"
SYLLABUS_PDF_URL = f"https://{PHYSICS_HOST}/docs/syllabus/{{code}}.pdf"
STUDENT_URL = f"https://{PHYSICS_HOST}/student/"
LOGIN_URL = f"{STUDENT_URL}login.php"
# section name -> page of the student area
SECTIONS: dict[str, str] = {
    "exam_hall": "exam_info.php",
    "exam_results": "exam_result.php",
    "attendance": "attendance.php",
    "resources": "exam_archive.php",
    "objections": "report.php",
}
STUDENT_SECTIONS = frozenset({*SECTIONS, "syllabus"})
_STUDENT_NUMBER_RE = re.compile(r"^\d{9}$")
_COURSE_RE = re.compile(r"\b(FIZ)\s*(\d{3}[A-Z]{0,2})\b")
_CRN_RE = re.compile(r"\((?:[^():]*:)\s*(\d{4,6})\)")
_DATE_RE = re.compile(r"(\d{2})\.(\d{2})\.(\d{4})")
_TIMES_RE = re.compile(r"(\d{1,2}:\d{2})\s*[–-]\s*(\d{1,2}:\d{2})")
_ATTENDANCE_CLASSES = {
    "attendance-present": "present",
    "attendance-absent": "absent",
    "attendance-exempt": "exempt",
    "attendance-nodata": "no_data_yet",
    "attendance-notconsidered": "not_evaluated",
}
_QUIZ_CLASSES = {
    "quiz-valid": "valid",
    "quiz-invalid": "invalid_or_not_attended",
    "quiz-exempt": "exempt",
    "quiz-pending": "pending_attendance",
    "quiz-nodata": "no_data_yet",
    "quiz-notgiven": "not_given",
}


class PoolAccountError(NinovaError):
    """Physics pool student area request or parsing error."""


class PoolAccountAuthError(PoolAccountError, NinovaAuthError):
    """The physics pool site did not accept the username and student number."""


def _validate_url(url: str) -> None:
    try:
        require_https_host(url, {PHYSICS_HOST})
    except ValueError as exc:
        raise PoolAccountError(f"Only https://{PHYSICS_HOST} can be read.") from exc


def _text(node: Any) -> str:
    return clean_text(node.get_text(" ", strip=True)) if isinstance(node, Tag) else ""


def _number(text: str) -> float | None:
    match = re.search(r"-?\d+(?:[.,]\d+)?", text)
    return float(match.group(0).replace(",", ".")) if match else None


def _count(text: str) -> int | None:
    value = _number(text)
    return int(value) if value is not None else None


def _iso_date(text: str) -> str | None:
    match = _DATE_RE.search(text)
    return f"{match.group(3)}-{match.group(2)}-{match.group(1)}" if match else None


def _by_class(cell: Tag, names: dict[str, str]) -> str | None:
    classes = cell.get("class") or []
    return next((value for name, value in names.items() if name in classes), None)


def _heading(text: str) -> dict[str, Any]:
    """``'FIZ102E (CRN: 10489) - Midterm Exam'`` -> course, crn and exam name."""
    course, crn = _COURSE_RE.search(text), _CRN_RE.search(text)
    tail = text[crn.end():].strip(" -–—") if crn else ""
    return {
        "course": f"{course.group(1)} {course.group(2)}" if course else None,
        "crn": crn.group(1) if crn else None,
        "exam": tail or None,
    }


def _blocks(soup: Any, selector: str) -> list[tuple[dict[str, Any], Tag]]:
    """Each ``selector`` element with the course heading printed above it."""
    found = []
    for block in soup.select(selector):
        heading = block.find_previous(class_="inner_headers")
        found.append((_heading(_text(heading)), block))
    return found


def parse_exam_hall(soup: Any) -> list[dict[str, Any]]:
    exams = []
    for heading, block in _blocks(soup, ".exam-table-block-inner"):
        for row in block.select("tr.exam-row"):
            cells = [_text(cell) for cell in row.find_all("td")]
            if len(cells) < 8:
                continue
            exams.append({
                **heading,
                "campus": cells[0] or None,
                "building": cells[1] or None,
                "hall": cells[2] or None,
                "group": cells[3] or None,
                "list_number": cells[4] or None,
                "date": _iso_date(cells[5]),
                "start": cells[6] or None,
                "end": cells[7] or None,
            })
    return exams


def parse_exam_results(soup: Any) -> list[dict[str, Any]]:
    results = []
    for heading, block in _blocks(soup, ".exam-result-table-block"):
        result: dict[str, Any] = {
            **heading, "booklet": None, "correct": None, "wrong": None, "empty": None, "net": None, "score": None,
        }
        for item in block.select(".exam-result-summary > span"):
            value = _text(item.find("strong"))
            label = _text(item).lower()
            box = item.select_one(".legend-box")
            kind = _by_class(box, {"legend-correct": "correct", "legend-wrong": "wrong", "legend-empty": "empty"}) if box else None
            if kind:
                result[kind] = _count(value)
            elif "(100)" in label:
                result["score"] = _number(value)
            elif label.startswith("net"):
                result["net"] = _number(value)
            elif re.fullmatch(r"[A-Z]", value):
                result["booklet"] = value
        rows = [
            [_text(cell) for cell in row.find_all("td")][1:]
            for row in block.select(".exam-result-table tbody tr")
        ]
        rows = [row for row in rows if row]
        if len(rows) >= 2 and len(rows[0]) == len(rows[1]):
            result["answers"] = [
                {"question": number, "marked": marked or None, "key": key or None}
                for number, (marked, key) in enumerate(zip(rows[0], rows[1], strict=True), start=1)
            ]
        results.append(result)
    return results


def _expanded(row: Tag) -> list[Tag]:
    """The row's cells after its label, repeated over their colspan."""
    cells: list[Tag] = []
    for cell in row.find_all(["td", "th"])[1:]:
        span = str(cell.get("colspan") or "1")
        cells.extend([cell] * (min(int(span), 20) if span.isdigit() else 1))
    return cells


def parse_attendance(soup: Any) -> list[dict[str, Any]]:
    courses = []
    for heading, table in _blocks(soup, ".attendance-result-table"):
        header = table.select_one("thead tr")
        if header is None:
            continue
        lectures: list[dict[str, Any]] = []
        for cell in _expanded(header):
            title = str(cell.get("title") or "")
            times = _TIMES_RE.search(title)
            lectures.append({
                "lecture": _count(_text(cell)),
                "date": _iso_date(title),
                "time": f"{times.group(1)}-{times.group(2)}" if times else None,
                "attendance": None,
            })
        for row in table.select("tbody tr"):
            for lecture, cell in zip(lectures, _expanded(row), strict=False):
                classes = cell.get("class") or []
                if "quiz-grade" in classes:
                    status = _by_class(cell, _QUIZ_CLASSES)
                    if status != "not_given":
                        lecture.setdefault("quiz", {}).update(status=status, grade=_number(_text(cell)))
                elif "quiz-no-cell" in classes:
                    text = _text(cell)
                    lecture.setdefault("quiz", {}).update(number=_count(text), attendance_required="*" not in text)
                elif (attendance := _by_class(cell, _ATTENDANCE_CLASSES)) is not None:
                    lecture["attendance"] = attendance
        grades = [
            lecture["quiz"]["grade"] for lecture in lectures
            if lecture.get("quiz", {}).get("status") == "valid" and lecture["quiz"].get("grade") is not None
        ]
        courses.append({
            "course": heading["course"],
            "crn": heading["crn"],
            "present": sum(lecture["attendance"] == "present" for lecture in lectures),
            "absent": sum(lecture["attendance"] == "absent" for lecture in lectures),
            "valid_quiz_count": len(grades),
            "valid_quiz_total": round(sum(grades), 2),
            "lectures": lectures,
        })
    return courses


def parse_attendance_rules(soup: Any) -> list[str]:
    return [text for item in soup.select(".attendance-legend-text .legend-item") if (text := _text(item).lstrip("- "))]


def parse_resources(soup: Any) -> list[dict[str, Any]]:
    documents = []
    for link in soup.select(".exam-archive-file a[href]"):
        # File names on the site contain raw spaces.
        url = urljoin(STUDENT_URL, quote(str(link["href"]).strip(), safe="/:?=&%#"))
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname != PHYSICS_HOST:
            continue
        header = link.find_previous(class_="exam-archive-course-header")
        documents.append({
            "course": _heading(_text(header))["course"],
            "kind": "suggested_problems" if link.find_parent(class_="exam-archive-grid-suggested") else "past_exam",
            "title": _text(link),
            "url": url,
        })
    return documents


def parse_objections(soup: Any) -> dict[str, Any]:
    """Only the empty page has been seen, so any table is returned row by row."""
    content = soup.select_one(".content")
    rows = [
        [_text(cell) for cell in row.find_all(["th", "td"])]
        for row in (content.select("tr") if isinstance(content, Tag) else [])
    ]
    return {"rows": rows, "text": None if rows else _text(content)[:2000] or None}


class PhysicsPoolClient:
    def __init__(
        self,
        *,
        student_number: Callable[[], str],
        username: str | None = None,
        session: requests.Session | None = None,
        syllabus_documents: Callable[[str], dict[str, Any]] | None = None,
    ) -> None:
        self._student_number = student_number
        # The public pool site's document list (PoolSiteClient.list_documents);
        # it holds the real syllabus link, whose path names the term.
        self._syllabus_documents = syllabus_documents
        self._username = username
        self.session = session or requests.Session()
        self.session.headers.update(DEFAULT_HEADERS)
        self._signed_in = False
        self._lock = threading.RLock()
        self._cache: TtlCache[Any] = TtlCache(
            parse_ttl_seconds(os.getenv("NINOVA_POOL_CACHE_TTL_SECONDS"), 600.0)
        )

    def _request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        try:
            # A GET that meets a network error is tried again; the sign-in
            # POST is sent once.
            response = retry_transient_get(lambda: request_with_safe_redirects(
                self.session, method, url, validate_url=_validate_url,
                body_hosts={PHYSICS_HOST}, timeout=DEFAULT_TIMEOUT, **kwargs,
            ), method)
        except requests.RequestException as exc:
            raise PoolAccountError(f"Physics pool site request failed: {exc.__class__.__name__}") from exc
        if response.status_code >= 400:
            raise PoolAccountError(f"Physics pool site returned HTTP {response.status_code}.")
        return response

    @staticmethod
    def _is_login_page(response: requests.Response) -> bool:
        return urlsplit(response.url).path.endswith("/login.php") or 'name="student_number"' in response.text

    def login(self) -> None:
        with self._lock:
            self._signed_in = False
            username = (self._username or resolve_credentials().username or "").split("@", 1)[0].strip()
            if not username:
                raise PoolAccountAuthError("The physics pool site needs the İTÜ username. Run `itu-mcp setup` or set NINOVA_USERNAME.")
            number = str(self._student_number() or "").strip()
            if not _STUDENT_NUMBER_RE.match(number):
                raise PoolAccountAuthError("The physics pool site needs the 9-digit student number. Set NINOVA_OBS_STUDENT_NUMBER.")
            self.session.cookies.clear()
            page = self._request("GET", LOGIN_URL)
            if 'name="student_number"' not in page.text or 'name="itu_username"' not in page.text:
                raise PoolAccountAuthError("Physics pool sign-in form not found; the site may have changed.")
            result = self._request("POST", LOGIN_URL, data={"itu_username": username, "student_number": number})
            if self._is_login_page(result):
                detail = _text(make_soup(result.text).select_one(".login-error")) or "no reason given"
                detail = detail.replace(number, "***").replace(username, "***")
                raise PoolAccountAuthError(f"Physics pool sign-in failed: {detail[:200]}")
            self._signed_in = True

    def _page(self, section: str) -> Any:
        with self._lock:
            if not self._signed_in:
                self.login()
            url = STUDENT_URL + SECTIONS[section]
            response = self._request("GET", url)
            if self._is_login_page(response):
                self.login()
                response = self._request("GET", url)
                if self._is_login_page(response):
                    raise PoolAccountAuthError("The physics pool site dropped the session right after sign-in.")
        soup = make_soup(response.text)
        if soup.select_one(".content") is None:
            raise PoolAccountError(f"Could not read the physics pool page for {section}; the site may have changed.")
        return soup

    def _syllabus_pdf_text(self, url: str) -> tuple[str | None, str]:
        """Return extracted syllabus text, or None when the PDF has no extractable text."""
        _validate_url(url)
        try:
            response = self._request("GET", url)
        except PoolAccountError:
            return None, url
        if response.status_code >= 400:
            return None, url
        data = response.content[:MAX_EXTRACT_BYTES]
        extracted = extract_text_from_bytes(data, extension=".pdf", max_chars=50_000)
        text = (extracted.get("text") or "").strip()
        return (text or None), response.url

    def _syllabus_url(self, code: str) -> str | None:
        """The syllabus link the pool site lists for this course (its path holds the term)."""
        if self._syllabus_documents is None:
            return None
        compact = str(code).replace(" ", "").upper()
        try:
            documents = self._syllabus_documents(compact).get("documents") or []
        except Exception:  # only a better link; the guessed one is tried without it
            return None
        for document in documents:
            url = str(document.get("url") or "")
            if urlsplit(url).path.upper().endswith(f"/{compact}.PDF") and "/SYLLABUS/" in url.upper():
                return url
        return None

    def _syllabus(self) -> dict[str, Any]:
        soup = self._page("attendance")
        rules = parse_attendance_rules(soup)
        courses = parse_attendance(soup)
        codes = list(dict.fromkeys(row["course"] for row in courses if row.get("course")))
        chunks: list[str] = []
        if rules:
            chunks.append("Course rules:\n" + "\n".join(f"- {rule}" for rule in rules))
        pdf_links: list[str] = []
        for code in codes:
            compact = str(code).replace(" ", "")
            url = self._syllabus_url(code) or SYLLABUS_PDF_URL.format(code=compact)
            pdf_links.append(url)
            text, final_url = self._syllabus_pdf_text(url)
            if text:
                chunks.append(f"Syllabus ({code}):\n{text}")
            else:
                chunks.append(
                    f"Syllabus ({code}): could not extract text from the PDF syllabus; "
                    f"download: {final_url}"
                )
        return {
            "rules": rules,
            "courses": codes,
            "syllabus_pdf_urls": pdf_links,
            "text": "\n\n".join(chunks).strip() or None,
        }

    def get(self, section: str) -> dict[str, Any]:
        if section not in STUDENT_SECTIONS:
            raise PoolAccountError(f"section must be one of: {', '.join(sorted(STUDENT_SECTIONS))}.")
        cached = self._cache.get(section)
        if cached is not None:
            return cached
        if section == "syllabus":
            return self._cache.set(section, self._syllabus())
        soup = self._page(section)
        if section == "exam_hall":
            result: dict[str, Any] = {"exams": parse_exam_hall(soup)}
        elif section == "exam_results":
            result = {"results": parse_exam_results(soup)}
        elif section == "attendance":
            result = {"courses": parse_attendance(soup), "rules": parse_attendance_rules(soup)}
        elif section == "resources":
            result = {"documents": parse_resources(soup)}
        else:
            result = parse_objections(soup)
        items = next(iter(result.values()))
        if not items and section != "objections":
            # Keep "nothing published" apart from "the layout changed".
            result["page_text"] = _text(soup.select_one(".content"))[:500]
        return self._cache.set(section, result)
