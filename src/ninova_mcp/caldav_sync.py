"""Write the student's exams, quizzes and deadlines into a CalDAV calendar.

The events come from what ``get_week_overview`` already computes (Ninova
deadlines, Moodle events, OBS finals, physics pool exams and quizzes), so no
source is read in a new way. Each event gets a UID derived from its source,
course, kind and title: syncing again updates it instead of adding a copy.

Ownership is decided by the UID alone. Only resources whose UID has the
form ``itu-mcp-<40 hex>@itu-mcp`` are ever updated or deleted; every other
event in the calendar (the student's own ones, an imported timetable) is
left untouched. Applying a plan needs the confirmation code of a preview of
that same plan, and ``NINOVA_CALDAV_WRITES=0`` turns every write off.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from . import caldav_client, ics
from .caldav_client import CalDavClient, CalDavConflict, CalDavError, Calendar, Resource
from .interaction import confirm_write, public_confirmation
from .parsing import normalize_lookup_text
from .private_io import write_private_text

TURKIYE = ZoneInfo("Europe/Istanbul")
STATE_FILE = "caldav-state.json"
UID_RE = re.compile(r"^itu-mcp-[0-9a-f]{40}@itu-mcp$")
MAX_DAYS = 60
DEADLINE_LENGTH = timedelta(minutes=30)
DEADLINE_ALARM = timedelta(days=1)
EXAM_DEFAULT = timedelta(hours=2)
QUIZ_DEFAULT = timedelta(minutes=30)
EN_DASH = "\u2013"

# kind -> (CATEGORIES text, RFC 7986 COLOR as a CSS colour name)
KINDS: dict[str, tuple[str, str]] = {
    "sinav": ("Sınav", "tomato"),
    "quiz": ("Quiz", "darkorange"),
    "odev": ("Ödev", "gold"),
    "sunum": ("Sunum", "mediumpurple"),
    "ders": ("Ders", "steelblue"),
}
# Week overview item type -> the loader name its status is reported under.
_SOURCE_OF_TYPE = {
    "deadline": "ninova",
    "moodle_event": "moodle",
    "final_exam": "obs_exams",
    "exam": "physics_pool_exams",
    "quiz": "physics_pool_quizzes",
}
_SOURCE_LABELS = {
    "ninova": "Ninova",
    "moodle": "Moodle",
    "obs_exams": "OBS sınav takvimi",
    "physics_pool_exams": "Fizik havuzu",
    "physics_pool_quizzes": "Fizik havuzu",
}
_SUNUM_WORDS = ("sunum", "presentation")
_QUIZ_WORDS = ("quiz", "kisa sinav")
_HOMEWORK_WORDS = ("odev", "homework", "assignment", "proje", "project", "teslim", "submission", "rapor", "report", "lab")
_EXAM_WORDS = ("sinav", "exam", "midterm", "vize", "final")

NOT_CONFIGURED_STEPS = [
    "Open https://webmail.itu.edu.tr and go to Calendar.",
    "Edit the calendar the events should go into (or create one, e.g. 'İTÜ') and open 'Sync calendar'.",
    "Enter a Display Name and a password for this connection only, then choose 'Add connection'.",
    "Copy the CalDAV URL and username shown there.",
    f"Set {caldav_client.URL_ENV}, {caldav_client.USERNAME_ENV} and {caldav_client.PASSWORD_ENV} "
    "in the itu-mcp configuration (.env or the MCP client's env block) and restart the server.",
    "On the iPhone: Settings > Calendar > Accounts > Add Account > Other > Add CalDAV Account, "
    "with the same server, username and password.",
]


def normalize_kinds(kinds: Any) -> set[str] | None:
    """``None`` for every kind, else the folded kind names; unknown names raise."""
    if kinds is None:
        return None
    if isinstance(kinds, str):
        kinds = [part for part in kinds.split(",")]
    if not isinstance(kinds, (list, tuple)):
        raise ValueError("kinds must be a list such as ['sinav', 'odev'].")
    wanted = {normalize_lookup_text(str(kind)).replace(" ", "") for kind in kinds if str(kind).strip()}
    wanted = {"sinav" if kind in {"exam", "sinav"} else "odev" if kind in {"odev", "teslim", "homework"} else kind
              for kind in wanted}
    unknown = sorted(wanted - set(KINDS))
    if unknown:
        raise ValueError(f"Unknown kind(s): {', '.join(unknown)}. Use: {', '.join(KINDS)}.")
    return wanted or None


def item_kind(item: dict[str, Any]) -> str:
    kind = item.get("type")
    if kind in {"final_exam", "exam"}:
        return "sinav"
    if kind == "quiz":
        return "quiz"
    folded = normalize_lookup_text(item.get("title"))
    for words, name in ((_SUNUM_WORDS, "sunum"), (_QUIZ_WORDS, "quiz"), (_HOMEWORK_WORDS, "odev"), (_EXAM_WORDS, "sinav")):
        if any(re.search(rf"\b{word}", folded) for word in words):
            return name
    return "odev"


def _local(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    parsed = parsed.astimezone(TURKIYE) if parsed.tzinfo else parsed
    return parsed.replace(tzinfo=None, microsecond=0)


def _one_line(value: Any, limit: int = 200) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


@dataclass(frozen=True)
class DesiredEvent:
    uid: str
    source: str
    kind: str
    summary: str
    start: datetime
    end: datetime
    location: str | None
    description: str
    deadline: bool

    @property
    def file_name(self) -> str:
        return self.uid.split("@", 1)[0] + ".ics"

    @property
    def content_hash(self) -> str:
        payload = [self.summary, self.start.isoformat(), self.end.isoformat(), self.location, self.description,
                   self.kind, self.deadline]
        return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]

    def to_ics(self) -> str:
        category, color = KINDS[self.kind]
        event = ics.IcsEvent(
            uid=self.uid, summary=self.summary, start=self.start, end=self.end, location=self.location,
            description=self.description, categories=(category,), color=color,
            alarm_before_end=DEADLINE_ALARM if self.deadline else None,
            extra=(("X-ITU-MCP-SOURCE", self.source), ("X-ITU-MCP-HASH", self.content_hash)),
        )
        return ics.build_calendar([event], name=None, method=None)

    def public(self) -> dict[str, Any]:
        return {"uid": self.uid, "kind": self.kind, "summary": self.summary, "start": self.start.isoformat(),
                "end": self.end.isoformat(), "location": self.location, "source": self.source}


def make_uid(source: str, course: Any, kind: str, title: Any) -> str:
    key = "|".join(normalize_lookup_text(str(part or "")) for part in (source, course, kind, title))
    return f"itu-mcp-{hashlib.sha1(key.encode('utf-8'), usedforsecurity=False).hexdigest()}@itu-mcp"


def desired_event(item: dict[str, Any]) -> DesiredEvent | None:
    """The calendar event for one week overview item, or ``None`` when it has no date."""
    when = _local(item.get("starts_at"))
    source = _SOURCE_OF_TYPE.get(str(item.get("type")))
    if when is None or source is None:
        return None
    kind = item_kind(item)
    course = _one_line(item.get("course"), 120) or None
    title = _one_line(item.get("title"), 160) or KINDS[kind][0]
    summary = f"{course} {EN_DASH} {title}" if course else title
    notes: list[str] = []
    deadline = item.get("type") in {"deadline", "moodle_event"}
    if deadline:
        start, end = when - DEADLINE_LENGTH, when
        notes.append(f"Son teslim: {when.strftime('%d.%m.%Y %H:%M')}")
        if item.get("submitted"):
            notes.append("Teslim edildi.")
    else:
        start = when
        known_end = _local(item.get("ends_at"))
        if known_end is not None and known_end > start:
            end = known_end
        else:
            end = start + (QUIZ_DEFAULT if kind == "quiz" else EXAM_DEFAULT)
            notes.append("Süre bilinmiyor; bitiş saati tahmini.")
        if item.get("online") is True:
            notes.append("Çevrimiçi.")
    if item.get("course_code"):
        notes.append(f"Ders kodu: {_one_line(item['course_code'], 20)}")
    notes.append(f"Kaynak: {_SOURCE_LABELS[source]}")
    if item.get("url"):
        notes.append(_one_line(item["url"], 300))
    notes.append("itu-mcp tarafından eklendi; yeniden eşitlemede güncellenir.")
    return DesiredEvent(
        uid=make_uid(source, course, kind, title), source=source, kind=kind, summary=summary,
        start=start, end=end, location=_one_line(item.get("place"), 200) or None,
        description="\n".join(notes), deadline=deadline,
    )


# ------------------------------------------------------------ server events


def _unfold(data: str) -> list[str]:
    return re.sub(r"\r?\n[ \t]", "", data).splitlines()


@dataclass(frozen=True)
class ServerEvent:
    url: str
    etag: str | None
    uid: str | None
    content_hash: str | None
    source: str | None
    start: datetime | None
    summary: str | None

    @property
    def ours(self) -> bool:
        return bool(self.uid and UID_RE.fullmatch(self.uid))


def _start_of(name: str, value: str) -> datetime | None:
    params = dict(part.split("=", 1) for part in name.split(";")[1:] if "=" in part)
    try:
        if value.endswith("Z"):
            return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=ZoneInfo("UTC")).astimezone(
                TURKIYE).replace(tzinfo=None)
        if "T" in value:
            moment = datetime.strptime(value, "%Y%m%dT%H%M%S")
            zone = params.get("TZID")
            if zone and zone != ics.TZID:
                try:
                    return moment.replace(tzinfo=ZoneInfo(zone)).astimezone(TURKIYE).replace(tzinfo=None)
                except Exception:
                    return None
            return moment
        return datetime.strptime(value, "%Y%m%d")
    except ValueError:
        return None


def read_server_event(resource: Resource) -> ServerEvent:
    """UID, start and the itu-mcp markers of the first VEVENT of a resource."""
    fields: dict[str, str] = {}
    start = None
    in_event = depth = 0
    for line in _unfold(resource.data):
        upper = line.upper()
        if upper == "BEGIN:VEVENT":
            in_event += 1
            continue
        if upper == "END:VEVENT":
            break
        if not in_event:
            continue
        if upper.startswith("BEGIN:"):
            depth += 1
            continue
        if upper.startswith("END:"):
            depth -= 1
            continue
        if depth or ":" not in line:
            continue
        name, value = line.split(":", 1)
        key = name.split(";", 1)[0].upper()
        if key == "DTSTART" and start is None:
            start = _start_of(name, value.strip())
        elif key in {"UID", "X-ITU-MCP-HASH", "X-ITU-MCP-SOURCE", "SUMMARY"} and key not in fields:
            fields[key] = value.strip()
    summary = fields.get("SUMMARY")
    if summary:
        summary = summary.replace("\\,", ",").replace("\\;", ";").replace("\\n", " ").replace("\\\\", "\\")
    return ServerEvent(
        url=resource.url, etag=resource.etag, uid=fields.get("UID"), content_hash=fields.get("X-ITU-MCP-HASH"),
        source=fields.get("X-ITU-MCP-SOURCE"), start=start, summary=summary,
    )


# ------------------------------------------------------------ planning


@dataclass
class Plan:
    create: list[DesiredEvent] = field(default_factory=list)
    update: list[tuple[DesiredEvent, ServerEvent]] = field(default_factory=list)
    delete: list[ServerEvent] = field(default_factory=list)
    unchanged: int = 0
    kept: list[ServerEvent] = field(default_factory=list)
    foreign: int = 0

    @property
    def empty(self) -> bool:
        return not (self.create or self.update or self.delete)

    def code(self, calendar_url: str) -> str:
        parts = [calendar_url]
        parts += [f"create|{event.uid}|{event.content_hash}" for event in self.create]
        parts += [f"update|{event.uid}|{event.content_hash}|{server.etag}" for event, server in self.update]
        parts += [f"delete|{server.uid}|{server.etag}" for server in self.delete]
        return hashlib.sha256("\n".join(sorted(parts)).encode("utf-8")).hexdigest()[:10]

    def public(self) -> dict[str, Any]:
        def server_view(server: ServerEvent) -> dict[str, Any]:
            return {"uid": server.uid, "summary": server.summary,
                    "start": server.start.isoformat() if server.start else None, "source": server.source}

        result: dict[str, Any] = {
            "create": [event.public() for event in self.create],
            "update": [event.public() for event, _server in self.update],
            "delete": [server_view(server) for server in self.delete],
            "unchanged_count": self.unchanged,
            "foreign_events_ignored": self.foreign,
        }
        if self.kept:
            result["kept_not_deleted"] = [server_view(server) for server in self.kept]
        return result


def make_plan(
    desired: list[DesiredEvent],
    server: list[ServerEvent],
    state: dict[str, Any],
    *,
    healthy_sources: set[str],
    window_start: datetime,
    window_end: datetime,
) -> Plan:
    """Compare what should be in the calendar with what is there.

    An event of ours that is no longer wanted is deleted only when its source
    was read without error and it starts inside the window: a failed source
    or an event that already began is never taken for a removal.
    """
    plan = Plan()
    known = (state or {}).get("events") or {}
    wanted = {event.uid: event for event in desired}
    on_server: dict[str, ServerEvent] = {}
    for item in server:
        if not item.ours:
            plan.foreign += 1
            continue
        on_server.setdefault(str(item.uid), item)
    for uid, event in wanted.items():
        existing = on_server.get(uid)
        if existing is None:
            plan.create.append(event)
            continue
        current = existing.content_hash
        if current is None:
            remembered = known.get(uid) or {}
            if remembered.get("etag") and remembered.get("etag") == existing.etag:
                current = remembered.get("hash")
        if current == event.content_hash:
            plan.unchanged += 1
        else:
            plan.update.append((event, existing))
    for uid, existing in on_server.items():
        if uid in wanted:
            continue
        source = existing.source or (known.get(uid) or {}).get("source")
        inside = existing.start is not None and window_start <= existing.start <= window_end
        if not inside:
            continue
        if source in healthy_sources:
            plan.delete.append(existing)
        else:
            plan.kept.append(existing)
    plan.create.sort(key=lambda event: event.start)
    plan.update.sort(key=lambda pair: pair[0].start)
    return plan


# ------------------------------------------------------------ state


def load_state(state_dir: Path) -> dict[str, Any]:
    try:
        data = json.loads((state_dir / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_state(state_dir: Path, state: dict[str, Any]) -> None:
    write_private_text(state_dir / STATE_FILE, json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True))


# ------------------------------------------------------------ tool mixin


def _not_configured(missing: list[str]) -> dict[str, Any]:
    return {
        "ok": False, "configured": False, "status": "not_configured", "missing": missing,
        "message": "No CalDAV calendar is configured, so nothing was read or written.",
        "setup_steps": NOT_CONFIGURED_STEPS,
    }


def _writes_off() -> dict[str, Any]:
    return {
        "ok": False, "status": "writes_disabled",
        "message": f"Calendar writes are switched off by the operator ({caldav_client.WRITES_ENV}=0). "
                   "Nothing was changed.",
    }


def pick_calendar(calendars: list[Calendar]) -> Calendar | None:
    return next((calendar for calendar in calendars if calendar.supports_events), None)


class CalDavToolsMixin:
    """``calendar_caldav_*`` tools, mixed into ``NinovaMcpApp``."""

    state_dir: Path
    get_week_overview: Any
    _caldav_session: Any = None

    # ------------------------------------------------------------ helpers

    def _caldav(self) -> tuple[CalDavClient | None, list[str]]:
        config, missing = caldav_client.read_config()
        if config is None:
            return None, missing
        return CalDavClient(config, session=self._caldav_session), []

    def _caldav_calendar(self, client: CalDavClient) -> tuple[Calendar, list[Calendar]]:
        calendars = client.discover()
        chosen = pick_calendar(calendars)
        if chosen is None:
            raise CalDavError("No calendar that accepts events was found at the configured CalDAV URL.")
        return chosen, calendars

    def _caldav_ours(self, client: CalDavClient, calendar: Calendar, start: Any = None, end: Any = None) -> list[ServerEvent]:
        return [read_server_event(resource) for resource in client.events(calendar.url, start, end)]

    # ------------------------------------------------------------ tools

    def calendar_caldav_status(self) -> dict[str, Any]:
        """Whether a CalDAV calendar is configured, its calendars and how many itu-mcp events it holds."""
        try:
            client, missing = self._caldav()
            if client is None:
                return _not_configured(missing)
            chosen, calendars = self._caldav_calendar(client)
            events = self._caldav_ours(client, chosen)
        except CalDavError as exc:
            return {"ok": False, "configured": True, "status": "error", "message": str(exc)}
        ours = [event for event in events if event.ours]
        return {
            "ok": True, "configured": True, "status": "ok",
            "username": client.config.username, "password_source": client.config.password_source,
            "calendar": chosen.public(), "calendars": [calendar.public() for calendar in calendars],
            "itu_mcp_event_count": len(ours), "other_event_count": len(events) - len(ours),
            "writes_enabled": caldav_client.writes_enabled(),
        }

    def calendar_caldav_sync(
        self,
        days: int = MAX_DAYS,
        kinds: list[str] | None = None,
        confirm: bool = False,
        confirmation_code: str | None = None,
    ) -> dict[str, Any]:
        """Preview, then apply, writing exams, quizzes and deadlines into the CalDAV calendar."""
        if isinstance(days, bool) or not isinstance(days, int):
            raise ValueError("days must be a whole number between 1 and 60.")
        days = max(1, min(days, MAX_DAYS))
        wanted_kinds = normalize_kinds(kinds)
        try:
            client, missing = self._caldav()
        except CalDavError as exc:
            return {"ok": False, "configured": True, "status": "error", "message": str(exc)}
        if client is None:
            return _not_configured(missing)
        if confirm is True and not caldav_client.writes_enabled():
            return _writes_off()

        overview = self.get_week_overview(days=days, include_attendance=False, include_mail=False)
        sources = overview.get("sources") or {}
        warnings = list(overview.get("warnings") or [])
        registration_ok = (sources.get("obs_registration") or {}).get("status") == "ok"
        if not registration_ok:
            return {
                "ok": False, "status": "sources_incomplete", "warnings": warnings,
                "message": "OBS registered courses could not be read, so course names are not reliable and "
                           "the calendar was not compared. Try again later.",
            }
        desired: dict[str, DesiredEvent] = {}
        for item in overview.get("items") or []:
            event = desired_event(item)
            if event is not None and (wanted_kinds is None or event.kind in wanted_kinds):
                desired.setdefault(event.uid, event)
        healthy = {name for name, source in sources.items() if (source or {}).get("status") == "ok"}
        if wanted_kinds is not None:
            # A kind left out is not a reason to delete its events.
            healthy = set()

        now = datetime.now(tz=TURKIYE).replace(tzinfo=None, microsecond=0)
        window_end = now + timedelta(days=days + 1)
        try:
            calendar, _calendars = self._caldav_calendar(client)
            server = self._caldav_ours(
                client, calendar, now.replace(tzinfo=TURKIYE) - timedelta(days=1), window_end.replace(tzinfo=TURKIYE),
            )
        except CalDavError as exc:
            return {"ok": False, "status": "error", "message": str(exc)}
        state = load_state(self.state_dir)
        if state.get("calendar_url") not in (None, calendar.url):
            state = {}
        plan = make_plan(list(desired.values()), server, state, healthy_sources=healthy,
                         window_start=now, window_end=window_end)
        code = plan.code(calendar.url)
        result: dict[str, Any] = {
            "calendar": calendar.public(), "days": days, "kinds": sorted(wanted_kinds) if wanted_kinds else None,
            **plan.public(), "warnings": warnings,
        }
        if plan.empty:
            return {**result, "ok": True, "status": "up_to_date", "applied": False,
                    "message": "The calendar already matches; nothing to write."}
        result["confirmation_code"] = code
        if confirm is not True:
            return {**result, "ok": True, "status": "preview", "applied": False,
                    "writes_enabled": caldav_client.writes_enabled(),
                    "message": "Preview only, nothing was written. Show the user what will be created, updated "
                               "and deleted. After they approve, call again with confirm=true and this "
                               "confirmation_code."}
        if str(confirmation_code or "").strip() != code:
            return {**result, "ok": False, "status": "confirmation_code_mismatch", "applied": False,
                    "message": "Nothing was written. The code is missing or the plan changed since the preview; "
                               "show this new preview to the user and use its code after they approve."}
        confirmation = confirm_write(_dialog(plan, calendar))
        if confirmation is not None and confirmation["proceed"] is not True:
            return {**result, "ok": False, "status": confirmation["status"], "applied": False,
                    "message": confirmation["note"], "confirmation": public_confirmation(confirmation)}
        outcome = self._caldav_apply(client, calendar, plan, state)
        if confirmation is not None:
            outcome["confirmation"] = public_confirmation(confirmation)
        return {**result, **outcome}

    def _caldav_apply(self, client: CalDavClient, calendar: Calendar, plan: Plan, state: dict[str, Any]) -> dict[str, Any]:
        events: dict[str, Any] = dict((state.get("events") or {}))
        done = {"created": 0, "updated": 0, "deleted": 0}
        problems: list[dict[str, Any]] = []
        steps: list[tuple[str, Any]] = [("create", event) for event in plan.create]
        steps += [("update", pair) for pair in plan.update]
        steps += [("delete", server) for server in plan.delete]
        stopped_at = None
        for index, (action, payload) in enumerate(steps):
            try:
                if action == "delete":
                    if not payload.ours or not caldav_client.same_collection(payload.url, calendar.url):
                        problems.append({"action": action, "uid": payload.uid, "error": "not an itu-mcp event here"})
                        continue
                    client.delete(payload.url, etag=payload.etag)
                    events.pop(str(payload.uid), None)
                    done["deleted"] += 1
                    continue
                event, existing = (payload, None) if action == "create" else payload
                if existing is not None and not (existing.ours and caldav_client.same_collection(existing.url, calendar.url)):
                    problems.append({"action": action, "uid": event.uid, "error": "not an itu-mcp event here"})
                    continue
                url = existing.url if existing is not None else client.absolute(
                    calendar.url.rstrip("/") + "/" + event.file_name)
                etag = client.put(url, event.to_ics(), etag=existing.etag if existing is not None else None)
                events[event.uid] = {"url": url, "etag": etag, "hash": event.content_hash, "source": event.source,
                                     "summary": event.summary, "start": event.start.isoformat()}
                done["updated" if existing is not None else "created"] += 1
            except CalDavConflict as exc:
                problems.append({"action": action, "error": str(exc)})
            except CalDavError as exc:
                # Not retried: the request may or may not have reached the server.
                problems.append({"action": action, "error": str(exc), "uncertain": True})
                stopped_at = index
                break
        save_state(self.state_dir, {"calendar_url": calendar.url, "events": events,
                                    "last_sync_at": datetime.now(tz=TURKIYE).isoformat(timespec="seconds")})
        result: dict[str, Any] = {"ok": not problems, "status": "applied" if not problems else "partly_applied",
                                  "applied": True, **done, "problems": problems}
        if stopped_at is not None:
            result["not_attempted"] = len(steps) - stopped_at - 1
            result["message"] = ("A request failed and the rest was not attempted. Run the sync again to see what is "
                                 "still missing; nothing is retried automatically.")
        return result

    def calendar_caldav_remove_all(
        self, confirm: bool = False, confirmation_code: str | None = None,
    ) -> dict[str, Any]:
        """Preview, then delete, every event itu-mcp wrote into the CalDAV calendar."""
        try:
            client, missing = self._caldav()
        except CalDavError as exc:
            return {"ok": False, "configured": True, "status": "error", "message": str(exc)}
        if client is None:
            return _not_configured(missing)
        if confirm is True and not caldav_client.writes_enabled():
            return _writes_off()
        try:
            calendar, _calendars = self._caldav_calendar(client)
            events = self._caldav_ours(client, calendar)
        except CalDavError as exc:
            return {"ok": False, "status": "error", "message": str(exc)}
        plan = Plan(delete=[event for event in events if event.ours],
                    foreign=sum(1 for event in events if not event.ours))
        result = {"calendar": calendar.public(), **plan.public()}
        if plan.empty:
            return {**result, "ok": True, "status": "nothing_to_remove", "applied": False}
        code = plan.code(calendar.url)
        result["confirmation_code"] = code
        if confirm is not True:
            return {**result, "ok": True, "status": "preview", "applied": False,
                    "message": "Preview only, nothing was deleted. Only events itu-mcp wrote are listed; the "
                               "user's own events are never touched. After the user approves, call again with "
                               "confirm=true and this confirmation_code."}
        if str(confirmation_code or "").strip() != code:
            return {**result, "ok": False, "status": "confirmation_code_mismatch", "applied": False,
                    "message": "Nothing was deleted. The code is missing or the calendar changed since the preview."}
        confirmation = confirm_write(_dialog(plan, calendar))
        if confirmation is not None and confirmation["proceed"] is not True:
            return {**result, "ok": False, "status": confirmation["status"], "applied": False,
                    "message": confirmation["note"], "confirmation": public_confirmation(confirmation)}
        outcome = self._caldav_apply(client, calendar, plan, load_state(self.state_dir))
        if confirmation is not None:
            outcome["confirmation"] = public_confirmation(confirmation)
        return {**result, **outcome}


def _dialog(plan: Plan, calendar: Calendar) -> str:
    def clean(value: Any) -> str:
        return _one_line("".join(ch if ch.isprintable() else " " for ch in str(value or "")), 90)

    lines = [f"İTÜ MCP, '{clean(calendar.name or calendar.url)}' takvimini değiştirmek üzere.", ""]
    lines += [f"+ {clean(event.summary)} ({event.start:%d.%m %H:%M})" for event in plan.create[:15]]
    lines += [f"~ {clean(event.summary)} ({event.start:%d.%m %H:%M})" for event, _server in plan.update[:10]]
    lines += [f"- {clean(server.summary or server.uid)}" for server in plan.delete[:15]]
    hidden = len(plan.create) + len(plan.update) + len(plan.delete) - (
        min(len(plan.create), 15) + min(len(plan.update), 10) + min(len(plan.delete), 15))
    if hidden > 0:
        lines.append(f"... ve {hidden} kayıt daha")
    lines += ["", "Yalnız itu-mcp'nin yazdığı kayıtlar değişir. Onaylıyor musunuz?"]
    return "\n".join(lines)
