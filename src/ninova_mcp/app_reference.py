"""Merged reference tools: archive, campus, akademi, part-time work, hocametre, Kovan reads.

Each tool takes a selector and dispatches to the method of the tool it
replaced. Those methods stay on the app as plain helpers; only the merged name
is registered. A parameter that does not belong to the chosen mode is refused
with a ``ValueError`` naming the mode, and a default that differed between the
old tools is ``None`` here and applied per mode.

This module does not use ``from __future__ import annotations``: the tool
signature is read when the tool is registered, and real ``Annotated`` types
are what give every parameter a JSON schema type and a description.
"""

from typing import Annotated, Any, Literal

from pydantic import Field

from .archive import GRADE_DISTRIBUTION_DEFAULT_TERMS

_TERM = "Term: slug '2025-2026-guz', OBS term id 202610, or label '2025-2026 Güz Dönemi'."


def _only(tool: str, selector: str, mode: str, allowed: set[str], **given: Any) -> None:
    """Refuse a parameter that does not apply to ``mode``."""
    for name, value in given.items():
        if value is not None and name not in allowed:
            raise ValueError(f"{name} does not apply to {tool} {selector}='{mode}'.")


def _need(tool: str, selector: str, mode: str, **required: Any) -> None:
    for name, value in required.items():
        if value is None or (isinstance(value, (str, list)) and not value):
            raise ValueError(f"{name} is required for {tool} {selector}='{mode}'.")


class ReferenceToolsMixin:
    """Tool methods mixed into ``NinovaMcpApp``."""

    # -- archive -------------------------------------------------------------

    def archive_meta(
        self,
        kind: Annotated[Literal["terms", "status", "branches"], Field(description="terms, status, or branches of one term.")],
        term: Annotated[str | int | None, Field(description="branches only (required there). " + _TERM)] = None,
    ) -> dict[str, Any]:
        """Archive terms, scraper status, or the branches of one term."""
        _only("archive_meta", "kind", kind, {"term"} if kind == "branches" else set(), term=term)
        if kind == "terms":
            return self.archive_list_terms()
        if kind == "status":
            return self.archive_status()
        if kind == "branches":
            _need("archive_meta", "kind", kind, term=term)
            return self.archive_list_branches(term)
        raise ValueError("kind must be one of: terms, status, branches.")

    def archive_course(
        self,
        view: Annotated[
            Literal["history", "instructors", "fill_rate", "grades", "catalog", "unlocks", "compare"],
            Field(description="Which archive view of the course."),
        ],
        course_code: Annotated[str | None, Field(description="Course code, e.g. 'BLG 102E'. Required except for fill_rate with a crn.")] = None,
        term: Annotated[str | int | None, Field(description="fill_rate, grades only. " + _TERM)] = None,
        limit_terms: Annotated[int | None, Field(ge=1, le=30, description="history (default 10), instructors (default all), grades (default 6).")] = None,
        include_percentages: Annotated[bool | None, Field(description="grades only: add each grade's share.")] = None,
        crn: Annotated[str | int | None, Field(description="fill_rate only: section CRN.")] = None,
        term_a: Annotated[str | int | None, Field(description="compare only (required). " + _TERM)] = None,
        term_b: Annotated[str | int | None, Field(description="compare only (required). " + _TERM)] = None,
    ) -> dict[str, Any]:
        """One course's archive history, instructors, fill rate, grades, catalog, unlocks or term diff."""
        allowed = {
            "history": {"limit_terms"},
            "instructors": {"limit_terms"},
            "fill_rate": {"crn", "term"},
            "grades": {"term", "include_percentages", "limit_terms"},
            "catalog": set(),
            "unlocks": set(),
            "compare": {"term_a", "term_b"},
        }
        if view not in allowed:
            raise ValueError("view must be one of: " + ", ".join(allowed) + ".")
        _only(
            "archive_course", "view", view, allowed[view],
            term=term, limit_terms=limit_terms, include_percentages=include_percentages,
            crn=crn, term_a=term_a, term_b=term_b,
        )
        if view == "fill_rate":
            return self.archive_fill_rate(crn=crn, course_code=course_code, term=term)
        _need("archive_course", "view", view, course_code=course_code)
        if view == "history":
            return self.archive_course_history(course_code, limit_terms=10 if limit_terms is None else limit_terms)
        if view == "instructors":
            return self.archive_who_taught(course_code, limit_terms=limit_terms)
        if view == "grades":
            return self.archive_grade_distribution(
                course_code,
                term=term,
                include_percentages=bool(include_percentages),
                limit_terms=GRADE_DISTRIBUTION_DEFAULT_TERMS if limit_terms is None else limit_terms,
            )
        if view == "catalog":
            return self.archive_course_catalog(course_code)
        if view == "unlocks":
            return self.archive_course_unlocks(course_code)
        _need("archive_course", "view", view, term_a=term_a, term_b=term_b)
        return self.archive_compare_terms(course_code, term_a, term_b)

    def archive_sections(
        self,
        mode: Annotated[Literal["term", "search", "exams"], Field(description="term: one term's sections; search: whole-term search; exams: recorded exam schedule.")],
        term: Annotated[str | int | None, Field(description="Required for term and exams; search defaults to the current term. " + _TERM)] = None,
        branch: Annotated[str | None, Field(description="term, exams only. Branch code, e.g. 'BLG'; term accepts several separated by commas (at most 10).")] = None,
        course_code: Annotated[str | None, Field(description="Course code or fragment (exams: exact code).")] = None,
        course_name: Annotated[str | None, Field(description="search only: course name fragment.")] = None,
        instructor: Annotated[str | None, Field(description="term, search only: instructor name fragment.")] = None,
        day: Annotated[str | None, Field(description="search only: 'Salı', 'Sal', 'Tuesday', 'Tue'.")] = None,
        limit: Annotated[int | None, Field(ge=1, le=500, description="Default 40 (term, search) or 100 (exams).")] = None,
    ) -> dict[str, Any]:
        """Archived sections of a term, a whole-term section search, or its recorded exam schedule."""
        allowed = {
            "term": {"branch", "instructor"},
            "search": {"course_name", "instructor", "day"},
            "exams": {"branch"},
        }
        if mode not in allowed:
            raise ValueError("mode must be one of: term, search, exams.")
        _only(
            "archive_sections", "mode", mode, allowed[mode],
            branch=branch, course_name=course_name, instructor=instructor, day=day,
        )
        if mode == "term":
            _need("archive_sections", "mode", mode, term=term)
            return self.archive_term_sections(
                term, branch=branch, course_code=course_code, instructor=instructor,
                limit=40 if limit is None else limit,
            )
        if mode == "search":
            return self.archive_search_sections(
                term=term, course_code=course_code, course_name=course_name,
                instructor=instructor, day=day, limit=40 if limit is None else limit,
            )
        _need("archive_sections", "mode", mode, term=term)
        return self.archive_exam_schedule(
            term, branch=branch, course_code=course_code, limit=100 if limit is None else limit,
        )

    def archive_find(
        self,
        kind: Annotated[Literal["courses", "instructor"], Field(description="courses: search the course index; instructor: courses one instructor taught.")],
        query: Annotated[str, Field(description="Course code or name fragment, or instructor name or fragment.")],
        limit: Annotated[int | None, Field(ge=1, le=100, description="Default 20 (courses) or 40 (instructor).")] = None,
    ) -> dict[str, Any]:
        """Search the archive's course index, or list the courses of one instructor."""
        if kind == "courses":
            return self.archive_search_courses(query, limit=20 if limit is None else limit)
        if kind == "instructor":
            return self.archive_instructor_courses(query, limit=40 if limit is None else limit)
        raise ValueError("kind must be one of: courses, instructor.")

    # -- other İTÜ sites -----------------------------------------------------

    def akademi(
        self,
        mode: Annotated[Literal["search", "profile", "stats"], Field(description="search people, read one profile, or staff head counts.")],
        query: Annotated[str | None, Field(max_length=120, description="search only: name or part of it; may be empty when faculty is given.")] = None,
        faculty: Annotated[str | None, Field(max_length=120, description="search only: faculty id or name.")] = None,
        limit: Annotated[int | None, Field(ge=1, le=100, description="search only. Default 20.")] = None,
        username_or_url: Annotated[str | None, Field(min_length=2, max_length=300, description="profile only (required): username or profile URL.")] = None,
        include_courses: Annotated[bool | None, Field(description="profile only. Default true.")] = None,
    ) -> dict[str, Any]:
        """İTÜ Akademi staff search, one profile, or head counts per title."""
        allowed = {
            "search": {"query", "faculty", "limit"},
            "profile": {"username_or_url", "include_courses"},
            "stats": set(),
        }
        if mode not in allowed:
            raise ValueError("mode must be one of: search, profile, stats.")
        _only(
            "akademi", "mode", mode, allowed[mode],
            query=query, faculty=faculty, limit=limit,
            username_or_url=username_or_url, include_courses=include_courses,
        )
        if mode == "search":
            return self.akademi_search_people(
                "" if query is None else query, faculty=faculty, limit=20 if limit is None else limit,
            )
        if mode == "profile":
            _need("akademi", "mode", mode, username_or_url=username_or_url)
            return self.akademi_get_profile(
                username_or_url, include_courses=True if include_courses is None else include_courses,
            )
        return self.akademi_stats()

    def parttime(
        self,
        kind: Annotated[Literal["announcements", "rules", "units"], Field(description="hiring announcements, work rules, or units that may hire.")],
        limit: Annotated[int | None, Field(ge=1, le=100, description="announcements only. Default 30.")] = None,
        query: Annotated[str | None, Field(max_length=120, description="units only: part of a unit name.")] = None,
    ) -> dict[str, Any]:
        """Part-time student work: announcements, rules or hiring units."""
        allowed = {"announcements": {"limit"}, "rules": set(), "units": {"query"}}
        if kind not in allowed:
            raise ValueError("kind must be one of: announcements, rules, units.")
        _only("parttime", "kind", kind, allowed[kind], limit=limit, query=query)
        if kind == "announcements":
            return self.parttime_list_announcements(limit=30 if limit is None else limit)
        if kind == "rules":
            return self.parttime_get_rules()
        return self.parttime_list_units(query)

    # -- hocametre -----------------------------------------------------------

    def hocametre_instructors(
        self,
        mode: Annotated[Literal["search", "profile", "lookup"], Field(description="search profiles, read one profile, or look names up.")],
        query: Annotated[str | None, Field(min_length=3, max_length=120, description="search only (required): instructor name.")] = None,
        limit: Annotated[int | None, Field(ge=1, le=25, description="search only. Default 10.")] = None,
        slug: Annotated[str | None, Field(pattern="^[A-Za-z0-9_-]{1,120}$", description="profile only (required).")] = None,
        names: Annotated[list[str] | None, Field(min_length=1, max_length=10, description="lookup only (required): instructor names.")] = None,
        include_comments: Annotated[bool | None, Field(description="profile (default true), lookup (default false).")] = None,
        comment_limit: Annotated[int | None, Field(ge=1, le=20, description="profile (default 5), lookup (default 3).")] = None,
    ) -> dict[str, Any]:
        """Hocametre instructor ratings: search, one profile, or a name lookup."""
        allowed = {
            "search": {"query", "limit"},
            "profile": {"slug", "include_comments", "comment_limit"},
            "lookup": {"names", "include_comments", "comment_limit"},
        }
        if mode not in allowed:
            raise ValueError("mode must be one of: search, profile, lookup.")
        _only(
            "hocametre_instructors", "mode", mode, allowed[mode],
            query=query, limit=limit, slug=slug, names=names,
            include_comments=include_comments, comment_limit=comment_limit,
        )
        if mode == "search":
            _need("hocametre_instructors", "mode", mode, query=query)
            return self.hocametre_search_instructors(query, limit=10 if limit is None else limit)
        if mode == "profile":
            _need("hocametre_instructors", "mode", mode, slug=slug)
            return self.hocametre_get_instructor(
                slug,
                include_comments=True if include_comments is None else include_comments,
                comment_limit=5 if comment_limit is None else comment_limit,
            )
        _need("hocametre_instructors", "mode", mode, names=names)
        return self.hocametre_lookup_instructors(
            names,
            include_comments=False if include_comments is None else include_comments,
            comment_limit=3 if comment_limit is None else comment_limit,
        )

    # -- kovan reads -----------------------------------------------------------

    def kovan_browse(
        self,
        mode: Annotated[Literal["list", "search"], Field(description="list a folder, or search names under a path.")],
        path: Annotated[str, Field(max_length=1024, description="Path inside the student's Kovan files, e.g. /Belgeler. '..' is refused.")] = "/",
        depth: Annotated[int | None, Field(ge=0, le=1, description="list only: 1 lists the folder (default), 0 describes only the item.")] = None,
        query: Annotated[str | None, Field(min_length=2, max_length=200, description="search only (required).")] = None,
    ) -> dict[str, Any]:
        """List a Kovan folder or search file names under a path."""
        allowed = {"list": {"depth"}, "search": {"query"}}
        if mode not in allowed:
            raise ValueError("mode must be one of: list, search.")
        _only("kovan_browse", "mode", mode, allowed[mode], depth=depth, query=query)
        if mode == "list":
            return self.kovan_list(path, depth=1 if depth is None else depth)
        _need("kovan_browse", "mode", mode, query=query)
        return self.kovan_search(query, path)

    def kovan_info(
        self,
        kind: Annotated[Literal["quota", "shares"], Field(description="storage quota, or the shares the student created.")],
    ) -> dict[str, Any]:
        """Kovan storage quota or the student's shares."""
        if kind == "quota":
            return self.kovan_get_quota()
        if kind == "shares":
            return self.kovan_list_shares()
        raise ValueError("kind must be one of: quota, shares.")
