"""One grades view per course: Ninova, OBS and the physics pool record together.

Each source is read with its existing client or parser. This module only maps
their rows onto one shape and joins them:

- ``assessments``: every graded or listed item of every source, with score,
  weight, class mean, standard deviation, rank and z-score where the source
  printed them, and the ``source`` it came from.
- ``components``: the course's assessment criteria and weights. They come from
  the evaluation table of the Ninova course information page when it has one,
  so items without a grade yet (a later project, the final) are listed with
  their weight. Without that table only the weights of graded items are known.

Statistics are read only from labelled values on the pages. Nothing is
estimated here; a value the page does not print stays ``None``. The labels of
the Ninova grade page and the OBS in-term grade fields are matched loosely
(Turkish or English, any column order), because no recorded live page with
class statistics was available when this was written.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from bs4 import Tag

from .obs_errors import ObsError
from .parsing_common import clean_text, make_soup, normalize_lookup_text
from .pool_account import PoolAccountError

# Best-of quiz rules per course, keyed by branch and number without the
# language suffix: Physics II counts the best 7 of its 8 quizzes. Add a course
# here to give it a rule; every other course counts all of its quizzes.
BEST_QUIZ_COUNTS: dict[str, int] = {"FIZ 102": 7}

# Assessment kinds, so "Vize 1" on one page and "Midterm 1" on another are
# the same item. Checked in order; the first kind whose word appears wins.
_KINDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("final", ("final", "yariyil sonu", "donem sonu", "yil sonu")),
    ("midterm", ("vize", "ara sinav", "arasinav", "midterm", "mid-term", "mid term")),
    ("quiz", ("quiz", "kisa sinav", "kisasinav")),
    ("project", ("proje", "project")),
    ("homework", ("odev", "homework", "assignment", "hw")),
    ("lab", ("laboratuvar", "laboratory", "lab", "deney")),
    ("presentation", ("sunum", "presentation")),
    ("attendance", ("devam", "katilim", "attendance", "participation")),
)
_TOTAL_LABELS = {"toplam", "total", "genel toplam"}
_NUMBER_RE = re.compile(r"-?\d+(?:[.,]\d+)?")
_ORDINAL_RE = re.compile(r"(?<![\d.,])(\d{1,2})(?![\d.,])")

# Labels of statistics on a Ninova grade row, matched on folded text.
_STAT_PATTERNS: dict[str, re.Pattern[str]] = {
    name: re.compile(rf"(?<![a-z])(?:{pattern})")
    for name, pattern in {
        "class_mean": r"(?:sinif\s+)?ortalama(?:si)?|class\s+average|average|mean|ort\.",
        "std_dev": r"standart\s+sapma|std\.?\s*(?:dev\.?|sapma)?|standard\s+deviation|sapma",
        "weight": r"agirli[kg]i?|weight|katki(?:\s+payi)?|yuzde(?:si)?|etki\s+orani|oran(?:i)?",
        "rank": r"siralama(?:niz)?|siraniz|sira|rank(?:ing)?",
        "class_size": r"ogrenci\s+sayisi|kisi\s+sayisi|number\s+of\s+students|class\s+size",
    }.items()
}
_WEIGHT_HEADER = _STAT_PATTERNS["weight"]
_CRITERIA_HEADER = re.compile(
    r"degerlendirme|kriter|etkinlik|olcut|assessment|criteri|evaluation|activit|grading"
)
_COUNT_HEADER = re.compile(r"\badet\b|\bsayi(?:si)?\b|\bquantity\b|\bnumber\b|\bcount\b|\bmiktar")


def parse_number(text: Any) -> float | None:
    """``"85,50"`` -> 85.5; ``"-"``, ``""`` and text without a number -> None."""
    if isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        return float(text)
    match = _NUMBER_RE.search(str(text or ""))
    return float(match.group(0).replace(",", ".")) if match else None


def assessment_key(title: Any) -> tuple[str, int | None]:
    """``"Vize 2"`` -> ("midterm", 2); an unknown title is its folded self."""
    folded = normalize_lookup_text(str(title or ""))
    kind = next((name for name, words in _KINDS if any(re.search(rf"\b{re.escape(w)}", folded) for w in words)), None)
    numbers = _ORDINAL_RE.findall(folded)
    number = int(numbers[0]) if numbers else None
    return (kind or re.sub(r"[^a-z0-9]+", " ", folded).strip(), number)


def merge_same_grades(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row for a grade both Ninova and OBS publish.

    OBS carries the weight and the class statistics, so its row stays and
    names Ninova in ``also_on``; a Ninova row with the same assessment and the
    same score is dropped. Rows that differ in score are both kept.
    """
    obs = [row for row in rows if row.get("source") == "obs" and row.get("score") is not None]
    kept: list[dict[str, Any]] = []
    for row in rows:
        if row.get("source") == "ninova" and row.get("score") is not None:
            twin = next((
                other for other in obs
                if assessment_key(other["title"]) == assessment_key(row["title"])
                and abs(float(other["score"]) - float(row["score"])) < 0.01
            ), None)
            if twin is not None:
                twin.setdefault("also_on", []).append("ninova")
                continue
        kept.append(row)
    return kept


def z_score(score: float | None, mean: float | None, std: float | None) -> float | None:
    if score is None or mean is None or not std:
        return None
    return round((score - mean) / std, 2)


def _row(title: str, source: str, score: float | None, **fields: Any) -> dict[str, Any]:
    row = {
        "title": title,
        "source": source,
        "score": score,
        "max_score": 100,
        "weight": fields.pop("weight", None),
        "class_mean": fields.pop("class_mean", None),
        "std_dev": fields.pop("std_dev", None),
        "rank": fields.pop("rank", None),
        "class_size": fields.pop("class_size", None),
        **fields,
    }
    row["z_score"] = z_score(score, row["class_mean"], row["std_dev"])
    row["status"] = "graded" if score is not None else "not_graded_yet"
    return row


def _labelled_values(text: str) -> dict[str, Any]:
    """Statistics written as ``label: value`` pairs inside one cell of text."""
    folded = normalize_lookup_text(text)
    found: dict[str, Any] = {}
    for name, pattern in _STAT_PATTERNS.items():
        for match in pattern.finditer(folded):
            tail = folded[match.end():match.end() + 25]
            value = re.match(r"\s*[:=]?\s*%?\s*(-?\d+(?:[.,]\d+)?)(?:\s*/\s*(\d+))?", tail)
            if not value:
                continue
            found.setdefault(name, float(value.group(1).replace(",", ".")))
            if name == "rank" and value.group(2):
                found.setdefault("class_size", int(value.group(2)))
            break
    if "rank" in found:
        found["rank"] = int(found["rank"])
    if "class_size" in found:
        found["class_size"] = int(found["class_size"])
    return found


def _stat_of_header(header: str) -> str | None:
    folded = normalize_lookup_text(header)
    return next((name for name, pattern in _STAT_PATTERNS.items() if pattern.search(folded)), None)


def ninova_statistics(html: str) -> dict[str, dict[str, Any]]:
    """Statistics of each Ninova grade row, by its title.

    A column is used when its header names a statistic; otherwise every cell
    after the score is searched for ``label: value`` text.
    """
    soup = make_soup(html)
    table = None
    for candidate in soup.find_all("table"):
        headers = [clean_text(cell.get_text(" ", strip=True)) for cell in candidate.find_all("th")]
        if any(normalize_lookup_text(header) == "not" for header in headers):
            table = candidate
            break
    if table is None:
        return {}
    headers = [clean_text(cell.get_text(" ", strip=True)) for cell in table.find_all("th")]
    columns = {index: _stat_of_header(header) for index, header in enumerate(headers) if index >= 2}
    stats: dict[str, dict[str, Any]] = {}
    for row in table.find_all("tr")[1:]:
        cells = [clean_text(cell.get_text(" ", strip=True)) for cell in row.find_all("td")]
        if len(cells) < 2 or not cells[0]:
            continue
        found: dict[str, Any] = {}
        for index, cell in enumerate(cells[2:], start=2):
            name = columns.get(index)
            if name and (value := parse_number(cell)) is not None:
                found.setdefault(name, int(value) if name in {"rank", "class_size"} else value)
                if name == "rank" and (size := re.search(r"/\s*(\d+)", cell)):
                    found.setdefault("class_size", int(size.group(1)))
            else:
                for key, value in _labelled_values(cell).items():
                    found.setdefault(key, value)
        if found:
            stats[cells[0]] = found
    return stats


def ninova_rows(gradebook: dict[str, Any], statistics: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for item in gradebook.get("grades") or []:
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        rows.append(_row(title, "ninova", parse_number(item.get("score")), **statistics.get(title, {})))
    return rows


# OBS in-term grade rows: only ``notu`` has been seen in a recorded payload,
# so the other fields are found by the words their names contain.
_OBS_FIELDS: dict[str, tuple[str, ...]] = {
    "class_mean": ("ortalama", "average"),
    "std_dev": ("sapma", "stddev", "standartdev"),
    "weight": ("yuzde", "oran", "agirlik", "katki", "etki", "weight", "percent"),
    "rank": ("sira", "rank"),
    "class_size": ("ogrencisayisi", "kisisayisi"),
}
_OBS_TITLE_FIELDS = ("degerlendirme", "sinavadi", "notadi", "notturu", "turadi", "aciklama", "adi", "baslik")
_OBS_SCORE_FIELDS = ("notu", "not", "puan", "puani", "score")


def _obs_field(row: dict[str, Any], words: tuple[str, ...], *, exact: bool = False) -> Any:
    for key, value in row.items():
        folded = normalize_lookup_text(str(key)).replace("_", "")
        if any(folded == word if exact else word in folded for word in words):
            if value not in (None, ""):
                return value
    return None


def obs_rows(payload: Any) -> list[dict[str, Any]]:
    """Rows of ``SinifDonemIciNotListesi``; unknown layouts give no rows, never guesses."""
    if not isinstance(payload, dict):
        return []
    items = payload.get("sinifDonemIciNotListesi")
    if not isinstance(items, list):
        items = next((value for value in payload.values() if isinstance(value, list)), [])
    rows = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        title = _obs_field(item, _OBS_TITLE_FIELDS)
        fields: dict[str, Any] = {}
        for name, words in _OBS_FIELDS.items():
            value = parse_number(_obs_field(item, words))
            if value is not None:
                fields[name] = int(value) if name in {"rank", "class_size"} else value
        score = parse_number(_obs_field(item, _OBS_SCORE_FIELDS, exact=True))
        rows.append(_row(str(title).strip() if title else f"OBS grade {index}", "obs", score, **fields))
    return rows


def _base_code(code: Any) -> str:
    """``"FIZ 102E"`` -> ``"FIZ 102"``."""
    match = re.match(r"\s*([A-ZÇĞİÖŞÜ]{2,4})\s*(\d{3})", str(code or "").upper())
    return f"{match.group(1)} {match.group(2)}" if match else ""


def quiz_component(course: dict[str, Any], best_of: int | None) -> dict[str, Any] | None:
    """The quiz component of one physics pool course, each quiz out of 1.

    A quiz marked invalid or not attended counts as 0. Quizzes without data
    yet are left out, so the score is the average so far.
    """
    quizzes = [lecture["quiz"] for lecture in course.get("lectures") or [] if isinstance(lecture.get("quiz"), dict)]
    if not quizzes:
        return None
    graded = []
    for quiz in quizzes:
        if quiz.get("status") == "valid" and quiz.get("grade") is not None:
            graded.append(float(quiz["grade"]))
        elif quiz.get("status") == "invalid_or_not_attended":
            graded.append(0.0)
    total = len(quizzes)
    counted = sorted(graded, reverse=True)[:best_of] if best_of else graded
    score = round(sum(counted) / len(counted) * 100, 2) if counted else None
    return {
        "title": "Quizzes",
        "rule": {"best_of": best_of, "quiz_count": total} if best_of else None,
        "quizzes_with_result": len(graded),
        "quizzes_counted": len(counted),
        "dropped": sorted(graded, reverse=True)[best_of:] if best_of else [],
        "score": score,
        "complete": len(graded) >= total,
    }


def pool_rows(
    attendance: dict[str, Any] | None,
    exam_results: dict[str, Any] | None,
    *,
    crn: str | None,
    code: str | None,
    counts: dict[str, int],
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Exam and quiz rows of one course from the physics pool record."""

    def same(entry: dict[str, Any]) -> bool:
        if crn and entry.get("crn"):
            return str(entry["crn"]) == str(crn)
        return bool(code) and _base_code(entry.get("course")) == _base_code(code)

    rows: list[dict[str, Any]] = []
    for result in (exam_results or {}).get("results") or []:
        if same(result):
            rows.append(_row(str(result.get("exam") or "Exam"), "physics_pool", result.get("score")))
    quiz = None
    for course in (attendance or {}).get("courses") or []:
        if same(course):
            quiz = quiz_component(course, counts.get(_base_code(course.get("course") or code)))
            if quiz:
                rows.append(_row(
                    quiz["title"], "physics_pool", quiz["score"],
                    is_quiz_component=True, complete=quiz["complete"],
                ))
            break
    return rows, quiz


def _table_cells(table: Tag) -> list[list[str]]:
    own = [row for row in table.find_all("tr") if row.find_parent("table") is table]
    return [
        [clean_text(cell.get_text(" ", strip=True)) for cell in row.find_all(["td", "th"], recursive=False)]
        for row in own
    ]


def _criteria_from_table(rows: list[list[str]]) -> list[dict[str, Any]]:
    """An evaluation table: a criteria column and a weight column under a header row."""
    for start, header in enumerate(rows[:3]):
        folded = [normalize_lookup_text(cell) for cell in header]
        weight_col = next((i for i, cell in enumerate(folded) if i and (_WEIGHT_HEADER.search(cell) or "%" in cell)), None)
        if weight_col is None or not any(_CRITERIA_HEADER.search(cell) for cell in folded):
            continue
        count_col = next((i for i, cell in enumerate(folded) if i and i != weight_col and _COUNT_HEADER.search(cell)), None)
        criteria = []
        for row in rows[start + 1:]:
            if len(row) <= weight_col or not row[0]:
                continue
            if normalize_lookup_text(row[0]) in _TOTAL_LABELS:
                continue
            weight = parse_number(row[weight_col])
            if weight is None or weight <= 0:
                continue
            count = parse_number(row[count_col]) if count_col is not None and len(row) > count_col else None
            criteria.append({"title": row[0], "weight": weight, "count": int(count) if count else None})
        if criteria:
            return criteria
    return []


_INLINE_RE = re.compile(
    r"([^%:,;()\n]+?)\s*[:\-–(]?\s*%\s*(\d+(?:[.,]\d+)?)|([^%:,;()\n]+?)\s*[:\-–(]?\s*(\d+(?:[.,]\d+)?)\s*%"
)


def _criteria_from_text(text: str) -> list[dict[str, Any]]:
    """``"Vize %30, Final %40, Ödev %30"`` written in one cell."""
    criteria = []
    for match in _INLINE_RE.finditer(text):
        title = clean_text(match.group(1) or match.group(3)).strip(" -–:")
        weight = parse_number(match.group(2) or match.group(4))
        if title and weight:
            criteria.append({"title": title, "weight": weight, "count": None})
    return criteria


def criteria_from_course_info(html: str) -> list[dict[str, Any]]:
    """Assessment criteria and weights from the Ninova course information page."""
    soup = make_soup(html)
    for table in soup.find_all("table"):
        rows = [row for row in _table_cells(table) if any(row)]
        if found := _criteria_from_table(rows):
            return found
    for table in soup.find_all("table"):
        for row in _table_cells(table):
            if len(row) >= 2 and _CRITERIA_HEADER.search(normalize_lookup_text(row[0])):
                if len(found := _criteria_from_text(" ".join(row[1:]))) >= 2:
                    return found
    return []


_SOURCE_PREFERENCE = {"obs": 0, "ninova": 1, "physics_pool": 2}


def _pick(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per assessment: the graded one with the most statistics, OBS first on a tie."""
    chosen: dict[tuple[str, int | None], tuple[tuple[bool, bool, int], dict[str, Any]]] = {}
    for row in rows:
        key = assessment_key(row["title"])
        rank = (row["score"] is None, row["class_mean"] is None, _SOURCE_PREFERENCE.get(row["source"], 9))
        if key not in chosen or rank < chosen[key][0]:
            chosen[key] = (rank, row)
    return [row for _rank, row in chosen.values()]


def _matches(criterion: tuple[str, int | None], row: tuple[str, int | None]) -> bool:
    """Same kind, and the same number when the criterion has one ("Midterm" alone is number 1)."""
    if criterion[0] != row[0]:
        return False
    return criterion[1] is None or criterion[1] == row[1] or (row[1] is None and criterion[1] == 1)


def _average(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def build_components(
    criteria: list[dict[str, Any]], rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], str | None]:
    """Weighted components of the course grade, and where their weights came from."""
    picked = _pick(rows)
    if criteria:
        components = []
        for criterion in criteria:
            key = assessment_key(criterion["title"])
            members = [row for row in picked if _matches(key, assessment_key(row["title"]))]
            graded = [row for row in members if row["score"] is not None]
            expected = criterion.get("count") or (1 if key[1] is not None or key[0] == "final" else None)
            if not graded:
                status = "not_graded_yet"
            elif expected is not None and len(graded) < expected:
                status = "partially_graded"
            elif len(graded) < len(members) or any(row.get("complete") is False for row in graded):
                status = "partially_graded"
            else:
                status = "graded"
            components.append({
                "title": criterion["title"],
                "kind": key[0],
                "weight": criterion["weight"],
                "count": criterion.get("count"),
                "status": status,
                "score": _average([row["score"] for row in graded]),
                "class_mean": _average([row["class_mean"] for row in graded if row["class_mean"] is not None])
                if graded and all(row["class_mean"] is not None for row in graded) else None,
                "std_dev": _average([row["std_dev"] for row in graded if row["std_dev"] is not None])
                if graded and all(row["std_dev"] is not None for row in graded) else None,
                "items": [{"title": row["title"], "source": row["source"], "score": row["score"]} for row in members],
            })
        return components, "ninova_course_info"
    weighted = [row for row in picked if row["weight"] is not None and row["score"] is not None]
    components = [{
        "title": row["title"],
        "kind": assessment_key(row["title"])[0],
        "weight": row["weight"],
        "count": None,
        "status": "graded",
        "score": row["score"],
        "class_mean": row["class_mean"],
        "std_dev": row["std_dev"],
        "items": [{"title": row["title"], "source": row["source"], "score": row["score"]}],
    } for row in weighted]
    return components, ("graded_items" if components else None)


def mark_upcoming(rows: list[dict[str, Any]], assignment_titles: list[str] | None) -> None:
    """Flag Ninova rows without a score that match no assignment."""
    if assignment_titles is None:
        return
    titles = [(normalize_lookup_text(title), assessment_key(title)) for title in assignment_titles]
    for row in rows:
        if row["source"] != "ninova" or row["score"] is not None:
            continue
        folded, key = normalize_lookup_text(row["title"]), assessment_key(row["title"])
        match = next(
            (title for (text, other), title in zip(titles, assignment_titles, strict=True)
             if text == folded or (key[1] is not None and other == key)),
            None,
        )
        if match:
            row["matching_assignment"] = match
        else:
            row["upcoming_assessment"] = True


def summary(components: list[dict[str, Any]]) -> dict[str, Any]:
    """Weight already graded, points earned so far and the weight still open."""
    total = round(sum(c["weight"] for c in components), 2)
    graded = [c for c in components if c["status"] == "graded" and c["score"] is not None]
    graded_weight = round(sum(c["weight"] for c in graded), 2)
    points = round(sum(c["weight"] * c["score"] / 100 for c in graded), 2)
    return {
        "weight_total": total,
        "graded_weight": graded_weight,
        "open_weight": round(total - graded_weight, 2),
        "points_so_far": points,
        "average_of_graded": round(points / graded_weight * 100, 2) if graded_weight else None,
    }


# Kinds whose class performance stands in for an exam still to come.
EXAM_KINDS = frozenset({"midterm", "final", "quiz"})

# Margin, in points, put around an estimated class mean of the total. The
# spread between the exam-only and the all-component estimate shows how much
# the choice of components moves the mean, but it can be near 0 (no project
# graded, or projects as hard as exams) while the open part is still unknown:
# a final often goes worse than the midterm. So the margin is that spread,
# but never less than 5 points, half a letter step of a typical 10-20 point
# class deviation.
CLASS_MEAN_MIN_MARGIN = 5.0


def _kind(component: dict[str, Any]) -> str:
    return component.get("kind") or assessment_key(component.get("title"))[0]


def _weighted(parts: list[dict[str, Any]], field: str) -> float:
    weight = sum(c["weight"] for c in parts)
    return sum(c["weight"] * c[field] for c in parts) / weight


def class_total_statistics(
    components: list[dict[str, Any]], weight_total: float | None = None,
) -> dict[str, Any] | None:
    """Class mean and standard deviation of the course total, from component statistics.

    Only the statistics of single assessments are published, not of the
    total, so the total is rebuilt component by component. A component with
    a class mean and deviation uses its own. Every other part of
    ``weight_total`` (open components, and in ``graded_items`` mode the
    weight no component names) is open and gets an assumed class mean and
    deviation:

    - an open component whose kind already has graded statistics (Proje 2
      after Proje 1) takes those of its kind;
    - anything else takes the exam-like components (midterm, final, quiz)
      when any of them is graded, because the open part is mostly exams and
      projects or homework with near-100 means would inflate it;
    - with no exam-like statistics at all, the weighted mean of every graded
      component (the old estimate, and the only source left).

    The deviation of the total is the weighted deviation of the parts, which
    is exact only when the components move together (an upper bound
    otherwise). ``alternative_class_mean`` is the all-component estimate and
    ``class_mean_low``/``class_mean_high`` the central mean ∓
    ``class_mean_margin`` (see ``CLASS_MEAN_MIN_MARGIN``). Returns None when
    no component has both values.
    """
    known = [c for c in components if c.get("class_mean") is not None and c.get("std_dev") is not None
             and c.get("weight")]
    if not known or sum(c["weight"] for c in known) <= 0:
        return None
    listed = sum(c["weight"] for c in components if c.get("weight"))
    total = float(weight_total) if weight_total else listed
    exams = [c for c in known if _kind(c) in EXAM_KINDS]
    fallback, fallback_name = (exams, "exam_components") if exams else (known, "all_components")

    known_ids = {id(c) for c in known}
    open_part: list[dict[str, Any]] = []
    for component in components:
        if id(component) in known_ids or not component.get("weight"):
            continue
        same = [c for c in known if _kind(c) == _kind(component)]
        source, name = (same, "same_kind_components") if same else (fallback, fallback_name)
        open_part.append({"title": component["title"], "weight": component["weight"],
                          "source": source, "based_on": name})
    rest = round(total - listed, 2)
    if rest > 0:
        open_part.append({"title": None, "weight": rest, "source": fallback, "based_on": fallback_name})

    def build(parts: list[dict[str, Any]]) -> tuple[float, float]:
        weight = sum(c["weight"] for c in known) + sum(p["weight"] for p in parts)
        mean = (sum(c["weight"] * c["class_mean"] for c in known)
                + sum(p["weight"] * _weighted(p["source"], "class_mean") for p in parts)) / weight
        std = (sum(c["weight"] * c["std_dev"] for c in known)
               + sum(p["weight"] * _weighted(p["source"], "std_dev") for p in parts)) / weight
        return round(mean, 2), round(std, 2)

    mean, std = build(open_part)
    open_weight = round(sum(p["weight"] for p in open_part), 2)
    result: dict[str, Any] = {
        "class_mean": mean,
        "class_std_dev": std,
        "based_on": [c["title"] for c in known],
        "open_weight_estimated": open_weight,
    }
    if not open_part:
        result["method"] = "graded_components_only"
        result["assumption"] = (
            "Every weighted component has class statistics; the total's mean is their weighted mean and its "
            "deviation the weighted deviation of the parts (an upper bound)."
        )
        return result

    alternative, _std = build([{**p, "source": known} for p in open_part])
    margin = round(max(CLASS_MEAN_MIN_MARGIN, abs(alternative - mean)), 2)
    exam_titles = [c["title"] for c in exams]
    result.update(
        method="exam_components_for_open_part" if exams else "all_components_for_open_part",
        exam_components=exam_titles,
        open_part=[{"title": p["title"], "weight": p["weight"], "based_on": p["based_on"],
                    "assumed_class_mean": round(_weighted(p["source"], "class_mean"), 2)} for p in open_part],
        alternative_class_mean=alternative,
        class_mean_margin=margin,
        class_mean_low=round(max(0.0, mean - margin), 2),
        class_mean_high=round(min(100.0, mean + margin), 2),
        assumption=(
            (f"The class's result on the open {open_weight:g} points is assumed to match its exam-like "
             f"components ({', '.join(exam_titles)}); project or homework means are used only for open "
             "components of the same kind with a known weight. " if exams else
             f"No exam-like component is graded, so the class's result on the open {open_weight:g} points is "
             "assumed to match the weighted mean of every graded component. ")
            + f"The all-component estimate would be {alternative:g}; the mean is given as {mean:g} ± {margin:g} "
            "(the larger of that spread and 5 points). The deviation of the total is the weighted deviation "
            "of the parts (an upper bound)."
        ),
    )
    return result


class GradesOverviewToolsMixin:
    """``get_grades_overview``, mixed into ``NinovaMcpApp``."""

    obs: Any
    physics_pool: Any
    client: Any
    list_courses: Callable[..., Any]
    get_course_assignments: Callable[..., dict[str, Any]]
    _resolve_course: Callable[..., dict[str, Any]]

    def _grade_courses(self, course: str | None, errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Pair OBS classes of the current term with Ninova courses, by CRN or code."""
        from .app_obs import _match_registered
        from .course_resolver import crn_of_course as _crn_of_course

        registered: list[dict[str, Any]] = []
        try:
            term = self.obs.resolve_semester(None)
            payload = self.obs.list_registered_courses(term["akademikDonemId"])
            registered = [row for row in payload.get("kayitSinifResultList") or [] if isinstance(row, dict)]
        except (ObsError, KeyError, TypeError) as exc:
            errors.append({"source": "obs", "error": str(exc)[:300]})
        ninova: list[dict[str, Any]] = []
        try:
            ninova = [item for item in self.list_courses().get("courses") or [] if item.get("url")]
        except Exception as exc:
            errors.append({"source": "ninova", "error": str(exc)[:300]})

        if course:
            if registered:
                registered = _match_registered(str(course), registered)[1]
            try:
                ninova = [self._resolve_course(course)] if ninova else []
            except Exception:
                ninova = []
            if len(registered) > 1:
                raise ObsError(f"More than one OBS class matches {course!r}; pass the CRN or the full code.")
            if not registered and not ninova:
                raise ObsError(f"Course not found in OBS or Ninova: {course}.")

        def code_of(row: dict[str, Any]) -> str:
            return re.sub(r"\s+", "", f"{row.get('bransKodu') or ''}{row.get('dersKodu') or ''}").upper()

        pairs: list[dict[str, Any]] = []
        unused = list(ninova)
        for row in registered:
            crn = str(row.get("crn") or "")
            match = next((item for item in unused if crn and _crn_of_course(item) == crn), None)
            if match is None:
                match = next(
                    (item for item in unused if re.sub(r"\s+", "", str(item.get("code") or "")).upper() == code_of(row)),
                    None,
                )
            if match is not None:
                unused.remove(match)
            pairs.append({"obs": row, "ninova": match})
        pairs.extend({"obs": None, "ninova": item} for item in unused)
        return pairs

    def get_grades_overview(self, course: str | None = None) -> dict[str, Any]:
        """Ninova, OBS and physics pool grades per course, with weights and statistics."""
        errors: list[dict[str, Any]] = []
        pairs = self._grade_courses(course, errors)
        pool_cache: dict[str, Any] = {}
        counts = dict(BEST_QUIZ_COUNTS)
        courses = [self._grade_course(pair, pool_cache, counts) for pair in pairs]
        return {
            "course_count": len(courses),
            "courses": courses,
            "errors": errors,
            "note": (
                "Scores are out of 100; physics pool quizzes are out of 1 each and shown as a percent. "
                "Class mean, standard deviation, rank and z-score appear only where the source prints "
                "them. Weights come from the Ninova course information page when it lists the "
                "assessment criteria; otherwise only graded items carry a weight. Each source is "
                "read separately and they can disagree."
            ),
            "untrusted_external_content": True,
        }

    def _grade_course(self, pair: dict[str, Any], pool_cache: dict[str, Any], counts: dict[str, int]) -> dict[str, Any]:
        from .parsing_course import extract_gradebook

        obs_row, ninova = pair["obs"] or {}, pair["ninova"]
        code = f"{obs_row.get('bransKodu') or ''} {obs_row.get('dersKodu') or ''}".strip() or (ninova or {}).get("code")
        crn = str(obs_row.get("crn") or "") or ((ninova or {}).get("crn")) or None
        errors: list[dict[str, Any]] = []
        rows: list[dict[str, Any]] = []
        criteria: list[dict[str, Any]] = []

        if ninova:
            base = str(ninova["url"]).rstrip("/")
            try:
                html, response = self.client.get_html(base + "/Notlar")
                gradebook = extract_gradebook(html, response.url, base_url=self.client.base_url)
                ninova_part = ninova_rows(gradebook, ninova_statistics(html))
                rows += ninova_part
            except Exception as exc:
                ninova_part = []
                errors.append({"source": "ninova", "scope": "grades", "error": str(exc)[:300]})
            try:
                html, _response = self.client.get_html(base + "/SinifBilgileri")
                criteria = criteria_from_course_info(html)
            except Exception as exc:
                errors.append({"source": "ninova", "scope": "course_info", "error": str(exc)[:300]})
            if any(row["score"] is None for row in ninova_part):
                try:
                    listing = self.get_course_assignments(ninova["url"], include_details=False)
                    mark_upcoming(rows, [str(item.get("title") or "") for item in listing.get("assignments") or []])
                except Exception as exc:
                    errors.append({"source": "ninova", "scope": "assignments", "error": str(exc)[:300]})

        if obs_row.get("sinifId") is not None:
            try:
                rows += obs_rows(self.obs.get_midterm_grades(obs_row["sinifId"]))
            except ObsError as exc:
                errors.append({"source": "obs", "scope": "in_term_grades", "error": str(exc)[:300]})
        rows = merge_same_grades(rows)

        quiz = None
        if _base_code(code).startswith("FIZ"):
            try:
                for section in ("attendance", "exam_results"):
                    if section not in pool_cache:
                        pool_cache[section] = self.physics_pool.get(section)
                pool_part, quiz = pool_rows(
                    pool_cache["attendance"], pool_cache["exam_results"], crn=crn, code=code, counts=counts,
                )
                rows += pool_part
            except (PoolAccountError, ObsError) as exc:
                errors.append({"source": "physics_pool", "error": str(exc)[:300]})

        components, weights_source = build_components(criteria, rows)
        entry: dict[str, Any] = {
            "code": code or None,
            "name": obs_row.get("dersAdiTR") or obs_row.get("dersAdiEN") or (ninova or {}).get("title"),
            "crn": crn,
            "ninova_url": (ninova or {}).get("url"),
            "obs_class_id": obs_row.get("sinifId"),
            "assessments": rows,
            "components": components,
            "weights_source": weights_source,
            "summary": summary(components),
            "errors": errors,
        }
        if quiz:
            entry["quiz_component"] = quiz
        if weights_source == "graded_items":
            entry["weights_note"] = (
                "The course information page lists no assessment criteria, so only graded items "
                "with a weight are components; open_weight is what is left of 100."
            )
            entry["summary"]["open_weight"] = round(100 - entry["summary"]["graded_weight"], 2)
            entry["summary"]["weight_total"] = 100.0
        return entry


GRADES_OVERVIEW_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_grades_overview",
        "title": "Grades Overview",
        "description": (
            "All grades of the current term's courses in one table: Ninova grade pages, OBS in-term "
            "grades and, for FIZ courses, the physics pool exam results and quizzes (Physics II counts "
            "the best 7 of 8 quizzes). Each row has score, weight, class mean, standard deviation, "
            "rank and z-score when the source gives them, and its source (ninova, obs, physics_pool). "
            "components lists the assessment criteria with weights from the Ninova course information "
            "page, so items not graded yet appear with status not_graded_yet; a Ninova row with no "
            "score and no matching assignment has upcoming_assessment true. summary gives the graded "
            "weight and points so far. Use estimate_relative_grade with course for the final score "
            "needed per letter. Read only."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "course": {
                    "type": "string",
                    "description": "Course code, name or CRN; omit for every course of the current term.",
                },
            },
            "additionalProperties": False,
        },
    },
]
