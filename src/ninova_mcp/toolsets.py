"""Named tool groups ("toolsets") that can be switched on and off.

Each tool's name, description and schema is sent to the model, so the server
publishes only the everyday groups unless asked for more (``DEFAULT_TOOLSETS``).
Clients with a hard tool limit (Cursor, Windsurf, VS Code) need this; clients
that load tools on demand (Claude Code's tool search) can take ``all``.

- ``NINOVA_TOOLSETS``: comma-separated allow-list of groups; ``all`` turns
  every group on and ``default`` names the default groups, so
  ``default,kovan`` adds one group.
- ``NINOVA_DISABLED_TOOLSETS``: comma-separated groups to switch off.

With neither set, the default groups are on. The ``core`` group (diagnostics
and the overview tools) is always on. Unknown group names fail at startup.

This module must not import ``server``, ``server_build`` or ``cli`` (they
import it). The mapping below is checked against ``TOOLS`` from
``tool_registry`` by ``tests/test_toolsets.py``: a tool that is added without
a group makes that test fail.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping

from .env import load_ninova_env

ALLOW_ENV = "NINOVA_TOOLSETS"
DENY_ENV = "NINOVA_DISABLED_TOOLSETS"
CORE_TOOLSET = "core"
ALL_ALIAS = "all"
DEFAULT_ALIAS = "default"
# On when NINOVA_TOOLSETS is not set: the groups a student uses every day.
DEFAULT_TOOLSETS = ("core", "ninova", "files", "obs", "mail", "planning", "moodle")


class ToolsetError(RuntimeError):
    """Raised when a toolset variable names a group that cannot be applied."""


# name -> (one-line description, tool names). Order is the display order.
TOOLSETS: dict[str, tuple[str, tuple[str, ...]]] = {
    "core": (
        "Always on: login and session diagnostics, the overview tools, and listing or enabling toolsets",
        (
            "auth_status",
            "refresh_session",
            "obs_auth_status",
            "get_digest",
            "get_week_overview",
            "list_toolsets",
            "enable_toolset",
        ),
    ),
    "ninova": (
        "Ninova courses: announcements, files, assignments, grades, upload, change tracking and deadlines",
        (
            "get_dashboard",
            "list_courses",
            "get_course_announcements",
            "get_course_class_files",
            "get_course_lesson_files",
            "get_course_assignments",
            "get_course_info",
            "get_course_sections",
            "get_course_grades",
            "get_course_message_board",
            "get_course_attendance",
            "get_course_remote_learning",
            "get_course_overview",
            "get_dashboard_announcements",
            "get_dashboard_assignments",
            "get_assignment_upload_slots",
            "submit_assignment",
            "sync_all_courses",
            "get_updates",
            "get_upcoming_deadlines",
            "search_content",
        ),
    ),
    "files": (
        "Ninova pages and files: read, crawl, download, text extraction, snapshots",
        (
            "read_page",
            "crawl_course",
            "download_resource",
            "read_resource_text",
            "snapshot_page",
            "diff_snapshot",
        ),
    ),
    "obs": (
        "OBS student record: profile, grades, schedule, attendance, transcript",
        (
            "obs_get_profile",
            "obs_list_programs",
            "obs_list_semesters",
            "obs_get_grade_distribution",
            "obs_get_advisor",
            "obs_get_internships",
            "obs_get_contacts",
            "obs_get_contact_types",
            "obs_save_contact",
            "obs_delete_contact",
            "obs_sync_profile_photo",
            "obs_list_registered_courses",
            "obs_get_course_grades",
            "obs_get_attendance",
            "get_attendance_overview",
            "obs_get_schedule",
            "obs_get_graduation_remaining",
            "obs_download_transcript",
            "get_personal_exam_calendar",
            "obs_get_registration_history",
            "obs_get_announcements",
            "obs_get_course_surveys",
            "obs_get_academic_calendar",
            "obs_get_portal_status",
            "obs_get_graduation_ceremony",
            "obs_get_elective_group_courses",
            "obs_download_microcredential",
        ),
    ),
    "registration": (
        "OBS course registration: status, draft, elective groups, plan check, add/drop",
        (
            "obs_get_registration_status",
            "obs_get_registration_draft",
            "obs_save_registration_draft",
            "obs_delete_registration_draft",
            "obs_recheck_registration_draft",
            "obs_get_registration_draft_crns",
            "obs_submit_course_registration",
            "obs_get_elective_group",
            "obs_validate_registration_plan",
        ),
    ),
    "ceremony": (
        "OBS graduation ceremony: attendance, stands, guests and guest tickets",
        (
            "obs_get_ceremony_guest_ticket",
            "obs_set_ceremony_attendance",
            "obs_add_ceremony_guest",
            "obs_delete_ceremony_guest",
        ),
    ),
    "portal": (
        "Portal (login): campus card, cafeteria menu, notifications, help tickets, cloud and mail quota, "
        "campus events, internships, scholarships, dorm",
        (
            "obs_get_campus_card",
            "get_cafeteria_menu",
            "obs_get_notifications",
            "obs_get_help_tickets",
            "get_help_ticket",
            "obs_get_cloud_quota",
            "get_campus_events",
            "portal_get_internship_announcements",
            "portal_get_scholarships",
            "portal_get_dorm_applications",
        ),
    ),
    "planning": (
        "Planning: GPA, relative grade, conflicts, degree plan, eligibility",
        (
            "obs_calculate_gpa",
            "calculate_target_gpa",
            "estimate_relative_grade",
            "get_grades_overview",
            "check_course_conflicts",
            "list_degree_faculties",
            "list_degree_programs",
            "build_degree_plan",
            "explain_course_eligibility",
            "plan_remaining_courses",
            "obs_simulate_cumulative_gpa",
            "export_table",
        ),
    ),
    "public": (
        "Public OBS catalog: course search, schedules, prerequisites, exams, calendar, seat watch, calendar export",
        (
            "obs_search_courses",
            "obs_get_course_prerequisites",
            "get_academic_calendar",
            "get_public_course_schedule",
            "get_public_course_prerequisites",
            "get_course_equivalences",
            "get_public_exam_schedule",
            "find_open_course_sections",
            "find_empty_classrooms",
            "watch_course_sections",
            "unwatch_course_sections",
            "list_watched_course_sections",
            "check_watched_course_sections",
            "export_course_schedule_ics",
            "export_exam_schedule_ics",
        ),
    ),
    "campus": (
        "Campus life, no login: shuttle, directory, buildings, sports, announcements",
        (
            "search_itu_directory",
            "get_shuttle_schedule",
            "search_campus_locations",
            "get_sports_facility_hours",
            "get_itu_announcements",
        ),
    ),
    "itu_sites": (
        "Other İTÜ sites, no login: İTÜ Akademi staff profiles, part-time student jobs",
        (
            "akademi_search_people",
            "akademi_get_profile",
            "akademi_stats",
            "parttime_list_announcements",
            "parttime_get_rules",
            "parttime_list_units",
        ),
    ),
    "library": (
        "Library: catalog search, availability, account, loans",
        (
            "library_search",
            "library_search_databases",
            "search_articles",
            "proquest_search",
            "library_get_item",
            "library_check_availability",
            "library_get_account",
            "library_list_loans",
            "library_renew_loan",
            "library_reserve_item",
        ),
    ),
    "moodle": (
        "İTÜ Moodle courses and the FIZ/KIM/MAT pool course sites: files, announcements, deadlines",
        (
            "moodle_list_courses",
            "moodle_get_course",
            "moodle_get_announcements",
            "moodle_get_upcoming_events",
            "moodle_read_resource",
            "pool_list_documents",
            "pool_read_document",
            "pool_get_physics_record",
        ),
    ),
    "hocametre": (
        "Instructor ratings from notkutusu.com's hocametre (student site, no login), also per course section",
        (
            "hocametre_search_instructors",
            "hocametre_get_instructor",
            "hocametre_lookup_instructors",
            "hocametre_rate_course_sections",
        ),
    ),
    "archive": (
        "Course archive since 2016: history, instructors, fill rates, grade distribution",
        (
            "archive_list_terms",
            "archive_course_history",
            "archive_who_taught",
            "archive_instructor_courses",
            "archive_term_sections",
            "archive_fill_rate",
            "archive_search_courses",
            "archive_list_branches",
            "archive_compare_terms",
            "archive_grade_distribution",
            "archive_course_catalog",
            "archive_course_unlocks",
            "archive_search_sections",
            "archive_exam_schedule",
            "archive_status",
        ),
    ),
    "kovan": (
        "İTÜ Kovan file cloud: list, search, read, download, quota, shares; upload, move, delete and links when enabled",
        (
            "kovan_list",
            "kovan_search",
            "kovan_get_quota",
            "kovan_read_file",
            "kovan_download",
            "kovan_list_shares",
            "kovan_upload",
            "kovan_create_folder",
            "kovan_move",
            "kovan_delete",
            "kovan_create_share_link",
        ),
    ),
    "calendar": (
        "Write exams, quizzes and deadlines into a CalDAV calendar (İTÜ webmail, iPhone)",
        (
            "calendar_caldav_status",
            "calendar_caldav_sync",
            "calendar_caldav_remove_all",
        ),
    ),
    "mail": (
        "ITU Mail: search, read, attachments; drafts and sending when enabled",
        (
            "mail_status",
            "mail_list_inbox",
            "mail_list_sent",
            "mail_get_message",
            "mail_get_attachment",
            "mail_list_folders",
            "mail_search",
            "mail_get_thread",
            "mail_save_draft",
            "mail_send",
            "mail_update",
        ),
    ),
}

TOOLSET_NAMES: tuple[str, ...] = tuple(TOOLSETS)
CORE_TOOL_NAMES: frozenset[str] = frozenset(TOOLSETS[CORE_TOOLSET][1])
TOOL_TO_TOOLSET: dict[str, str] = {
    tool: toolset for toolset, (_, tools) in TOOLSETS.items() for tool in tools
}


def _parse(variable: str, env: Mapping[str, str]) -> list[str]:
    names = [item.strip().lower() for item in env.get(variable, "").split(",")]
    names = [name for name in names if name]
    if variable == ALLOW_ENV:
        expanded: list[str] = []
        for name in names:
            if name == ALL_ALIAS:
                expanded += TOOLSET_NAMES
            elif name == DEFAULT_ALIAS:
                expanded += DEFAULT_TOOLSETS
            else:
                expanded.append(name)
        names = expanded
    unknown = sorted(set(names) - set(TOOLSET_NAMES))
    if unknown:
        raise ToolsetError(
            f"{variable} contains unknown toolset(s): {', '.join(unknown)}. "
            f"Valid toolsets: {', '.join(TOOLSET_NAMES)}."
        )
    return names


def enabled_toolsets(
    env: Mapping[str, str] | None = None, *, defaults: Iterable[str] = DEFAULT_TOOLSETS,
) -> list[str]:
    """Return the active toolset names, in display order.

    Raises ``ToolsetError`` for an unknown name or an attempt to disable the
    always-on ``core`` group.
    """
    env = os.environ if env is None else env
    allowed = _parse(ALLOW_ENV, env)
    denied = set(_parse(DENY_ENV, env))
    if CORE_TOOLSET in denied:
        raise ToolsetError(
            f"{DENY_ENV} cannot disable '{CORE_TOOLSET}': it is always on. "
            f"Valid toolsets: {', '.join(TOOLSET_NAMES)}."
        )
    active = set(allowed) if allowed else set(defaults)
    active -= denied
    active.add(CORE_TOOLSET)
    return [name for name in TOOLSET_NAMES if name in active]


def denied_toolsets(env: Mapping[str, str] | None = None) -> list[str]:
    """Return the groups named in ``NINOVA_DISABLED_TOOLSETS``.

    ``enable_toolset`` refuses these, so an operator's deny list also holds
    for groups turned on while the server runs.
    """
    env = os.environ if env is None else env
    denied = set(_parse(DENY_ENV, env))
    return [name for name in TOOLSET_NAMES if name in denied]


def filter_tool_names(
    tool_names: Iterable[str],
    env: Mapping[str, str] | None = None,
    *,
    defaults: Iterable[str] = DEFAULT_TOOLSETS,
) -> list[str]:
    """Keep the tools whose toolset is active, preserving the given order.

    With neither variable set this keeps the default groups. A tool
    that has no toolset is kept, so a missing mapping can never hide a tool
    silently; the partition test is what catches that case.
    """
    active = set(enabled_toolsets(env, defaults=defaults))
    return [
        name
        for name in tool_names
        if TOOL_TO_TOOLSET.get(name, CORE_TOOLSET) in active
    ]


def local_tool_names(tool_names: Iterable[str]) -> list[str]:
    """Selection for the local stdio server and the CLI listings.

    Loads ``.env`` first so the variables work from the same file as the
    credentials, even before a ``NinovaMcpApp`` exists.
    """
    load_ninova_env()
    return filter_tool_names(tool_names)


def describe_toolsets(tool_names: Iterable[str]) -> list[str]:
    """Lines for ``itu-mcp --list-toolsets``: name, tool count, state, summary."""
    load_ninova_env()
    active = set(enabled_toolsets())
    available = set(tool_names)
    width = max(len(name) for name in TOOLSET_NAMES)
    lines = []
    for name, (summary, tools) in TOOLSETS.items():
        count = sum(1 for tool in tools if tool in available)
        state = "on " if name in active else "off"
        lines.append(f"{name:<{width}}  {count:>3}  {state}  {summary}")
    return lines
