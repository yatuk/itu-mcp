"""The full tool list and the name sets that classify tools.

``TOOLS`` is the metadata of every tool in publish order: the built-in
entries from ``tool_metadata`` followed by the features that ship their own
module. The sets below decide what the remote transport may expose and which
annotations a tool is registered with.
"""

from __future__ import annotations

from typing import Any

from .archive_tools import ARCHIVE_DATASET_TOOLS
from .calendar_export import CALENDAR_EXPORT_TOOLS
from .grades_overview import GRADES_OVERVIEW_TOOLS
from .hocametre import HOCAMETRE_TOOLS
from .itu_akademi import AKADEMI_TOOLS
from .moodle_tools import MOODLE_TOOLS
from .parttime_jobs import PARTTIME_TOOLS
from .seat_watch import SEAT_WATCH_STATEFUL_TOOL_NAMES, SEAT_WATCH_TOOLS
from .tool_metadata import BASE_TOOLS
from .tool_metadata.toolsets_meta import TOOLSET_TOOLS

TOOLS: list[dict[str, Any]] = list(BASE_TOOLS)
TOOLS.extend(ARCHIVE_DATASET_TOOLS)
TOOLS.extend(SEAT_WATCH_TOOLS)
TOOLS.extend(CALENDAR_EXPORT_TOOLS)
TOOLS.extend(MOODLE_TOOLS)
TOOLS.extend(HOCAMETRE_TOOLS)
TOOLS.extend(GRADES_OVERVIEW_TOOLS)
TOOLS.extend(AKADEMI_TOOLS)
TOOLS.extend(PARTTIME_TOOLS)
TOOLS.extend(TOOLSET_TOOLS)
LOCAL_TOOL_NAMES: list[str] = [tool["name"] for tool in TOOLS]
MAIL_TOOL_NAMES = {
    "mail_status",
    "mail_list_inbox",
    "mail_list",
    "mail_read",
    "mail_get_attachment",
    "mail_search",
    "mail_save_draft",
    "mail_send",
    "mail_update",
}
# Switched off with NINOVA_MAIL_WRITES=0 and never offered by the remote server.
MAIL_WRITE_TOOL_NAMES = {"mail_save_draft", "mail_send", "mail_update"}
OBS_REGISTRATION_WRITE_TOOL_NAMES = {
    "obs_save_registration_draft",
    "obs_delete_registration_draft",
    "obs_submit_course_registration",
}
OBS_CEREMONY_WRITE_TOOL_NAMES = {
    "obs_set_ceremony_attendance",
    "obs_add_ceremony_guest",
    "obs_delete_ceremony_guest",
}
OBS_PROFILE_WRITE_TOOL_NAMES = {
    "obs_save_contact",
    "obs_delete_contact",
    "obs_sync_profile_photo",
}
# Every tool that writes to the OBS account. Each has its own operator switch,
# and none is ever served by the remote HTTP transport.
OBS_WRITE_TOOL_NAMES = (
    OBS_REGISTRATION_WRITE_TOOL_NAMES | OBS_CEREMONY_WRITE_TOOL_NAMES | OBS_PROFILE_WRITE_TOOL_NAMES
)
OBS_REGISTRATION_WRITE_TOOL_NAMES = {"obs_save_registration_draft"}
KOVAN_READ_TOOL_NAMES = {
    "kovan_browse",
    "kovan_info",
    "kovan_read_file",
    "kovan_download",
}
# Switched off with NINOVA_KOVAN_WRITES=0 and never offered by the remote server.
KOVAN_WRITE_TOOL_NAMES = {
    "kovan_upload",
    "kovan_create_folder",
    "kovan_move",
    "kovan_delete",
    "kovan_create_share_link",
}
# Delete, replace or publish files. Kept out of DESTRUCTIVE_TOOL_NAMES so that
# set keeps naming the Ninova/OBS/mail writes; the registration annotates both.
KOVAN_DESTRUCTIVE_TOOL_NAMES = {"kovan_upload", "kovan_delete", "kovan_create_share_link"}
# Write the student's CalDAV calendar; switched off with NINOVA_CALDAV_WRITES=0.
CALDAV_WRITE_TOOL_NAMES = {"calendar_caldav_sync", "calendar_caldav_remove_all"}
REMOTE_EXCLUDED_TOOLS = {
    "download_resource",
    "page_snapshot",
    "submit_assignment",
    "get_assignment_upload_slots",
    "read_resource_text",
    "moodle_read_resource",
    # Includes mail, which the remote server offers only with its own opt-in.
    "get_week_overview",
    # Signs in to a licensed third-party platform with the library password;
    # the licence is for the student's own research, so it stays local.
    "proquest_search",
    # Third-party student site: a shared remote server would query it for
    # everyone, so instructor ratings stay on the student's own machine.
    "hocametre_instructors",
    "hocametre_rate_course_sections",
    "read_page",
    "library_renew_loan",
    "library_reserve_item",
    # Writes to a caller-supplied output_dir on the host filesystem, same as
    # download_resource/snapshot_page above — belongs in the same exclusion
    # for the same reason.
    "obs_download",
    # Changes the student's saved registration draft. Like submit_assignment
    # it stays on the local stdio transport, whatever the opt-in flag says.
    "obs_save_registration_draft",
    # With save=true it writes a file on the host, like download_resource.
    "export_table",
    # Reads mail like get_week_overview and stores a personal snapshot on the host.
    "get_digest",
}
REMOTE_EXCLUDED_TOOLS |= MAIL_WRITE_TOOL_NAMES
REMOTE_EXCLUDED_TOOLS |= OBS_WRITE_TOOL_NAMES
# Kovan uses the student's password over Basic auth and holds personal files:
# local stdio only, reads included.
REMOTE_EXCLUDED_TOOLS |= KOVAN_READ_TOOL_NAMES | KOVAN_WRITE_TOOL_NAMES
# Sends the CalDAV password and writes the student's calendar; local only.
REMOTE_EXCLUDED_TOOLS |= CALDAV_WRITE_TOOL_NAMES | {"calendar_caldav_status"}
# The remote server already publishes every group it allows; turning groups
# on while it runs is for the local stdio server only.
DYNAMIC_TOOLSET_TOOL_NAMES = {"list_toolsets", "enable_toolset"}
REMOTE_EXCLUDED_TOOLS |= DYNAMIC_TOOLSET_TOOL_NAMES
REMOTE_TOOL_NAMES: list[str] = [
    name for name in LOCAL_TOOL_NAMES if name not in REMOTE_EXCLUDED_TOOLS
]
STATEFUL_TOOL_NAMES = {
    "refresh_session",
    "sync_all_courses",
    "get_upcoming_deadlines",
    "get_week_overview",
    "download_resource",
    "page_snapshot",
    "obs_download",
    "submit_assignment",
    "library_renew_loan",
    "library_reserve_item",
    "obs_save_registration_draft",
    # These POST to the OBS draft-check endpoint. Nothing is saved, but OBS
    # takes a short transaction lock and counts each call against a quota,
    # so they are not advertised as free, repeatable reads.
    "obs_validate_registration_plan",
    "obs_get_elective_group",
    # With save=true it creates a new local file on every call.
    "export_table",
    # Each call replaces the stored digest snapshot it compares against.
    "get_digest",
}
# These read İTÜ and write only this program's own memory of what it read, like
# a cache. Nothing of the student's changes, so clients are told they only read:
# otherwise Codex and Antigravity ask for approval before every "what is new",
# and refuse the call where nobody can answer. A second call can give another
# answer (get_digest compares with the last one), so they are not idempotent.
OWN_MEMORY_TOOL_NAMES = frozenset({
    "get_digest", "get_upcoming_deadlines", "get_week_overview", "sync_all_courses",
})
STATEFUL_TOOL_NAMES |= SEAT_WATCH_STATEFUL_TOOL_NAMES
STATEFUL_TOOL_NAMES |= MAIL_WRITE_TOOL_NAMES
STATEFUL_TOOL_NAMES |= OBS_WRITE_TOOL_NAMES
# Reruns the eligibility check on the saved draft: OBS stores new verdicts and
# counts it against the same quota as the CRN checker.
STATEFUL_TOOL_NAMES.add("obs_recheck_registration_draft")
STATEFUL_TOOL_NAMES |= KOVAN_WRITE_TOOL_NAMES
# Creates a new local file on every call, like download_resource.
STATEFUL_TOOL_NAMES.add("kovan_download")
STATEFUL_TOOL_NAMES |= CALDAV_WRITE_TOOL_NAMES
# Signs in to a third-party platform and counts against a daily search limit.
STATEFUL_TOOL_NAMES.add("proquest_search")
# Registers more tools on the running server.
STATEFUL_TOOL_NAMES.add("enable_toolset")
DESTRUCTIVE_TOOL_NAMES = {
    "submit_assignment", "obs_save_registration_draft", "mail_send", "mail_update",
    "obs_delete_registration_draft", "obs_submit_course_registration", "obs_delete_ceremony_guest",
    # Overwrites the earlier attendance answer.
    "obs_set_ceremony_attendance",
    # Delete or overwrite profile data.
    "obs_delete_contact", "obs_save_contact", "obs_sync_profile_photo",
}
# Annotated destructive too (a sync may delete its own events, remove_all
# deletes all of them). Kept out of the set above, which remote.py treats as
# its fixed never-remote list; REMOTE_EXCLUDED_TOOLS keeps these local.
CALDAV_DESTRUCTIVE_TOOL_NAMES = set(CALDAV_WRITE_TOOL_NAMES)
