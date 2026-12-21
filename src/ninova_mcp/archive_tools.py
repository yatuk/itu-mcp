"""Archive tools for the datasets beyond section history.

Grade distributions, catalog entries, the reverse prerequisite index, the
term-wide section search index, exam schedules and the scraper status file.
The tool methods live in a mixin and their MCP metadata in
``ARCHIVE_DATASET_TOOLS`` so that ``app.py`` and ``tool_registry.py`` only have
to wire them in.

Every tool here is read-only, needs no credentials, and reads through
``ItuArchiveClient`` (host allowlist, TTL cache, safe redirects). Bad input
raises ``ItuArchiveError``; missing data never does. It comes back with a
``coverage`` value that says whether the archive holds the file and found
nothing, or never recorded the file at all.
"""

from __future__ import annotations

from typing import Any

from .archive import GRADE_DISTRIBUTION_DEFAULT_TERMS, GRADE_DISTRIBUTION_MAX_TERMS
from .archive_client import (
    ItuArchiveClient,
    ItuArchiveError,
    branch_path_segment,
    term_path_segment,
)

# The tool that evaluates the real prerequisite rule (Ve/Veya groups, minimum
# grades, credit requirement) for a single course.
PREREQUISITE_RULE_TOOL = "explain_course_eligibility"

SEARCH_SECTIONS_MAX_LIMIT = 200
EXAM_SCHEDULE_MAX_LIMIT = 500


def _clamp_limit(limit: int, maximum: int) -> int:
    try:
        value = int(limit)
    except (TypeError, ValueError) as exc:
        raise ItuArchiveError(f"limit tam sayı olmalı: {limit!r}") from exc
    return max(1, min(value, maximum))


def _canonical_course(course_code: str) -> tuple[str, str]:
    """Return ``(branch, "BRANCH NUMBER")`` or raise ``ItuArchiveError``."""
    from .archive import split_course_code

    try:
        branch, number = split_course_code(course_code)
    except ValueError as exc:
        raise ItuArchiveError(str(exc)) from exc
    return branch, f"{branch} {number}"


# What every archive tool says about its term argument.
TERM_ARGUMENT_HELP = (
    "Term: archive slug '2025-2026-guz', OBS term id 202610 (string or integer), or label "
    "'2025-2026 Güz Dönemi' / '2025-2026 Fall'."
)


def term_given(term: Any) -> bool:
    """An optional term argument that was actually supplied."""
    return term is not None and str(term).strip() != ""


def parse_archive_term(term: Any) -> str:
    """Any accepted spelling of a term as a path-safe slug, or ``ItuArchiveError``."""
    from .archive import parse_term

    try:
        return term_path_segment(parse_term(term))
    except ValueError as exc:
        raise ItuArchiveError(str(exc)) from exc


def known_archive_term(archive: ItuArchiveClient, term: Any) -> tuple[str, dict[str, Any]]:
    """Resolve a term argument against the archive index.

    The one entry point for every archive tool that takes a term, so the slug,
    the OBS term id and the label are accepted everywhere alike and an unknown
    term is refused with the same message.
    """
    from .archive import resolve_term

    try:
        slug, entry = resolve_term(term, archive.get_index().get("terms") or [])
    except ValueError as exc:
        raise ItuArchiveError(str(exc)) from exc
    return term_path_segment(slug), entry


class ArchiveDatasetToolsMixin:
    """Tool methods mixed into ``NinovaMcpApp``, which supplies ``archive``."""

    archive: ItuArchiveClient

    def _archive_known_term(self, term: str | int) -> tuple[str, dict[str, Any]]:
        """Validate a term argument and resolve it against the archive index."""
        return known_archive_term(self.archive, term)

    def archive_grade_distribution(
        self,
        course_code: str,
        term: str | int | None = None,
        include_percentages: bool = False,
        limit_terms: int = GRADE_DISTRIBUTION_DEFAULT_TERMS,
    ) -> dict[str, Any]:
        """Letter grade counts for a course, most recent terms first.

        Percentages are added only on request, and only the most recent
        ``limit_terms`` terms are returned; ``total_term_count`` and
        ``available_terms`` say what else there is.
        """
        from .archive import grade_distribution

        branch, canonical = _canonical_course(course_code)
        slug = parse_archive_term(term) if term_given(term) else None
        limit_terms = _clamp_limit(limit_terms, GRADE_DISTRIBUTION_MAX_TERMS)
        records = self.archive.get_grades(branch)
        if records is None:
            return {
                "course_code": canonical,
                "term_filter": slug,
                "coverage": "branch_grades_missing",
                "term_count": 0,
                "total_term_count": 0,
                "truncated": False,
                "terms": [],
                "coverage_note": (
                    f"{branch} branşı için arşivde not dağılımı dosyası hiç yok. Bu, dersin "
                    "not dağılımının olmadığı anlamına gelmez; yalnızca kaydedilmemiş."
                ),
                "untrusted_external_content": True,
            }

        result = grade_distribution(
            records, canonical, term=slug,
            include_percentages=bool(include_percentages), limit_terms=limit_terms,
        )
        # What the fields mean is in the tool description. Only notes that
        # depend on this course's data are attached.
        if result["mismatch_term_count"]:
            result["total_mismatch_note"] = (
                f"{result['mismatch_term_count']} dönemde yayınlanan toplam (total) ile not "
                "sayılarının toplamı (counted_total) birbirini tutmuyor. İkisi de kaynakta "
                "olduğu gibi verildi, düzeltilmedi."
            )
        first_term = result["branch_terms"][0] if result["branch_terms"] else None
        if result["coverage"] == "course_absent_from_grades":
            result["coverage_note"] = (
                f"{canonical} için arşivde not dağılımı kaydı yok. {branch} dosyası "
                + (f"{first_term} döneminden başlıyor; " if first_term else "boş; ")
                + "daha eski dönemler ve dağılımı yayınlanmamış dersler yer almaz."
            )
        elif result["coverage"] == "term_absent_for_course":
            result["coverage_note"] = (
                f"{canonical} için {slug} döneminde not dağılımı kaydı yok. Kayıtlı dönemler "
                "available_terms alanında."
            )
        result["untrusted_external_content"] = True
        return result

    def archive_course_catalog(self, course_code: str) -> dict[str, Any]:
        """Catalog entry for a course: names, credits, description, outcomes, topics."""
        from .archive import _code_key, catalog_entry, related_course_codes

        branch, canonical = _canonical_course(course_code)
        catalog = self.archive.get_catalog(branch)
        if catalog is None:
            return {
                "course_code": canonical,
                "coverage": "branch_catalog_missing",
                "coverage_note": (
                    f"{branch} branşı için arşivde katalog dosyası hiç yok. Bu, dersin "
                    "var olmadığı anlamına gelmez; yalnızca katalog kaydı tutulmamış."
                ),
                "untrusted_external_content": True,
            }

        entry = catalog.get(canonical)
        if not isinstance(entry, dict):
            entry = next(
                (
                    value
                    for key, value in catalog.items()
                    if _code_key(key) == _code_key(canonical) and isinstance(value, dict)
                ),
                None,
            )
        related = related_course_codes(canonical, catalog)
        if entry is None:
            result: dict[str, Any] = {
                "course_code": canonical,
                "coverage": "course_absent_from_catalog",
                "coverage_note": (
                    f"{canonical} {branch} katalog dosyasında yok ({len(catalog)} ders "
                    "kayıtlı). Kod yanlış olabilir ya da ders katalogda yer almıyor olabilir."
                ),
            }
        else:
            result = catalog_entry(entry)
            result["course_code"] = canonical
            result["coverage"] = "covered"
        result["related_codes"] = related
        if related:
            result["related_codes_note"] = (
                "Aynı numarayı taşıyan diğer kodların katalog kaydı ayrıdır; içerikleri "
                "birleştirilmedi."
            )
        result["untrusted_external_content"] = True
        return result

    def archive_course_unlocks(self, course_code: str) -> dict[str, Any]:
        """Courses that list this course as a prerequisite (direct next level only)."""
        from .archive import related_course_codes

        _, canonical = _canonical_course(course_code)
        reverse = self.archive.get_prereq_reverse()
        raw = reverse.get(canonical)
        unlocks = sorted({str(code) for code in raw}) if isinstance(raw, list) else []
        related = [
            code
            for code in related_course_codes(canonical, reverse)
            if isinstance(reverse.get(code), list)
        ]
        result: dict[str, Any] = {
            "course_code": canonical,
            "coverage": "covered" if unlocks else "not_listed_as_prerequisite",
            "depth": "direct",
            "unlock_count": len(unlocks),
            "unlocks": unlocks,
            "related_codes": related,
            # What a flat list cannot say (Ve/Veya groups, minimum grades,
            # the rest of the chain) is in the tool description.
            "rule_tool": PREREQUISITE_RULE_TOOL,
            "untrusted_external_content": True,
        }
        if not unlocks:
            result["coverage_note"] = (
                f"{canonical} ön şart dizininde hiçbir dersin ön şartı olarak geçmiyor. "
                "Dizin yalnızca ön şart olarak anılan dersleri içerir; bu sonuç dersin var "
                "olmadığını göstermez."
            )
        if related:
            result["related_codes_note"] = (
                "Aynı numarayı taşıyan diğer kodlar dizinde ayrı kayıtlı; listeleri bu "
                "sonuca katılmadı."
            )
        return result

    def archive_search_sections(
        self,
        term: str | int | None = None,
        course_code: str | None = None,
        course_name: str | None = None,
        instructor: str | None = None,
        day: str | None = None,
        limit: int = 40,
    ) -> dict[str, Any]:
        """Search every branch of one term by code, name, instructor and/or day."""
        from .archive import search_sections
        from .parsing import normalize_lookup_text as _norm

        filters = {
            "course_code": course_code,
            "course_name": course_name,
            "instructor": instructor,
            "day": day,
        }
        if not any(_norm(value) for value in filters.values()):
            raise ItuArchiveError(
                "En az bir filtre verilmeli: course_code, course_name, instructor veya day."
            )
        limit = _clamp_limit(limit, SEARCH_SECTIONS_MAX_LIMIT)

        resolved = term if term_given(term) else self.archive.get_index().get("currentSlug")
        if not resolved:
            raise ItuArchiveError("term çözümlenemedi; term parametresi verin.")
        slug, term_entry = self._archive_known_term(resolved)

        rows = None if term_entry.get("missing") else self.archive.get_term_search(slug)
        try:
            found = search_sections(
                rows,
                course_code=course_code,
                course_name=course_name,
                instructor=instructor,
                day=day,
                limit=limit,
            )
        except ValueError as exc:
            raise ItuArchiveError(str(exc)) from exc

        if term_entry.get("missing"):
            coverage = "term_missing"
        elif rows is None:
            coverage = "search_index_missing"
        else:
            coverage = "covered"

        result: dict[str, Any] = {
            "term": slug,
            "term_label": term_entry.get("label"),
            "term_source": term_entry.get("source"),
            "term_defaulted": not term_given(term),
            "filters": {key: value for key, value in filters.items() if value},
            "coverage": coverage,
            **found,
            "untrusted_external_content": True,
        }
        if coverage == "term_missing":
            result["coverage_note"] = (
                f"{slug} hiçbir kaynakta yok; bu dönem için şube verisi bulunmuyor. "
                "Sonucun boş olması 'ders açılmadı' demek değildir."
            )
        elif coverage == "search_index_missing":
            result["coverage_note"] = (
                f"{slug} için dönem geneli arama dizini kaydedilmemiş. Sonucun boş olması "
                "'ders açılmadı' demek değildir; archive_sections(mode='term') ile branş bazında deneyin."
            )
        elif not found["match_count"]:
            result["coverage_note"] = (
                f"{slug} dizini var ({found['term_section_count']} şube) ama filtreye uyan "
                "şube yok."
            )
        return result

    def archive_exam_schedule(
        self,
        term: str | int,
        branch: str | None = None,
        course_code: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        """Exam schedule recorded for one term, optionally for a branch or course."""
        from .archive import filter_exams

        limit = _clamp_limit(limit, EXAM_SCHEDULE_MAX_LIMIT)
        target_branch = branch_path_segment(branch) if branch else None
        target_code = _canonical_course(course_code)[1] if course_code else None
        slug, term_entry = self._archive_known_term(term)

        payload = self.archive.get_exams(slug)
        result: dict[str, Any] = {
            "term": slug,
            "term_label": term_entry.get("label"),
            "branch": target_branch,
            "course_code": target_code,
        }
        if payload is None:
            result.update({
                "coverage": "exam_schedule_not_recorded",
                "exam_count": None,
                "match_count": 0,
                "exams": [],
                "truncated": False,
                "coverage_note": (
                    f"{slug} döneminin sınav programı arşive hiç kaydedilmemiş. Bu 'sınav "
                    "yok' demek değildir; program yalnızca tarandığı dönemler için tutuluyor."
                ),
                "untrusted_external_content": True,
            })
            return result

        exams = payload.get("exams")
        exams = exams if isinstance(exams, list) else []
        matched = filter_exams(exams, branch=target_branch, course_code=target_code)
        result.update({
            "term_label": payload.get("term") or term_entry.get("label"),
            "scraped_at": payload.get("scrapedAt"),
            "coverage": "covered",
            "exam_count": len(exams),
            "match_count": len(matched),
            "exams": matched[:limit],
            "truncated": len(matched) > limit,
            "untrusted_external_content": True,
        })
        if not matched:
            result["coverage_note"] = (
                f"{slug} sınav programı kayıtlı ({len(exams)} sınav) ama filtreye uyan "
                "sınav yok."
            )
        return result

    def archive_status(self) -> dict[str, Any]:
        """When the archive last ran and succeeded, and how old its data is."""
        from .archive import status_summary

        result = status_summary(self.archive.get_status())
        result["untrusted_external_content"] = True
        return result


# The dataset tools are published through ``archive_course`` and ``archive_sections``
# (``tool_metadata/archive.py``); the methods above stay as their implementation.
ARCHIVE_DATASET_TOOLS: list[dict[str, Any]] = []
