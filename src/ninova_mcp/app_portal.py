"""İTÜ Portal tools: campus card, cafeteria menu, notifications, help tickets and storage quota.

All of them need a login: each one goes through the Portal SSO session.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field

from .client import NinovaClient, NinovaError
from .operator_settings import SENSITIVE_OUTPUT_DISABLED_NOTE, sensitive_output_allowed
from .obs_tool_modes import select_kind_arguments
from .parsing import clean_text, normalize_lookup_text
from .tool_metadata.portal import PORTAL_GET_PROPERTIES
from .tool_params import publish_parameter_schema


def _unique_allergens(effects: Any) -> list[dict[str, Any]]:
    """Allergens of one dish, each once and in source order.

    The Portal's own list repeats entries for a dish, so the repeats are
    dropped here. Names are compared without case, accents or extra spaces.
    """
    allergens: list[dict[str, Any]] = []
    seen: set[str] = set()
    for effect in effects or []:
        if not isinstance(effect, dict):
            continue
        name = clean_text(str(effect.get("SideEffectName") or "")) or None
        name_en = clean_text(str(effect.get("SideEffectNameEN") or "")) or None
        key = normalize_lookup_text(name or name_en)
        if not key or key in seen:
            continue
        seen.add(key)
        allergens.append({"name": name, "name_en": name_en})
    return allergens


class PortalToolsMixin:
    """Tool methods mixed into ``NinovaMcpApp``, which supplies ``client`` and ``_course_cache``."""

    client: NinovaClient

    def obs_get_campus_card(self) -> dict[str, Any]:
        """Read campus card balance and recent transactions from the İTÜ Portal."""
        from .portal_data import campus_card, portal_call

        return campus_card(portal_call(self._get_portal_json, "GetBalance"))

    def _get_portal_page(self) -> tuple[str, str]:
        """Fetch the Portal homepage, reusing a copy from the app's TTL cache.

        The page is stored in ``_course_cache`` under ``portal_home``. That
        cache lives as long as the app, not one request: an entry expires
        after ``NINOVA_COURSE_CACHE_TTL_SECONDS`` (60 seconds by default) or
        when ``invalidate_caches`` runs.
        """
        cache_key = "portal_home"
        cached = self._course_cache.get(cache_key)
        if cached is not None:
            return cached  # type: ignore[return-value]
        html, url = self.client.get_portal_html("/apps/default/")
        self._course_cache.set(cache_key, (html, url))
        return html, url

    def _get_portal_json(
        self,
        operation: str,
        *,
        params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Call a fixed read-only Portal WebMethod after establishing SSO."""
        allowed = {
            "GetFoodMenu2",
            "GetNotification",
            "GetYardim",
            "GetBalance",
            "GetQuota",
            "GetQuotaEski",
            "GetEtkinlik",
            "GetUserAccountInfo",
        }
        if operation not in allowed:
            raise NinovaError(f"Portal operation not allowed: {operation}")
        self._get_portal_page()
        url = f"{self.client.PORTAL_BASE_URL}/apps/default/service/service.aspx/{operation}"
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json; charset=utf-8",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": f"{self.client.PORTAL_BASE_URL}/apps/default/",
        }
        mark = self.client.session_mark()
        self.client._throttle()
        response = self.client._safe_request(
            "GET",
            url,
            params=params,
            headers=headers,
            timeout=30,
        )
        if self.client._looks_like_login_page(response):
            self.client.renew_session(mark)
            self._course_cache.invalidate("portal_home")
            self._get_portal_page()
            self.client._throttle()
            response = self.client._safe_request(
                "GET",
                url,
                params=params,
                headers=headers,
                timeout=30,
            )
        if response.status_code >= 400:
            raise NinovaError(
                f"Portal {operation} isteği HTTP {response.status_code} ile başarısız oldu."
            )
        from .portal_data import decode_portal_response

        return decode_portal_response(operation, response)

    def get_cafeteria_menu(
        self,
        date: str | None = None,
        meal: str | None = None,
        vegan: bool = False,
    ) -> dict[str, Any]:
        """Read a dated lunch/dinner menu from the authenticated İTÜ Portal."""
        if date:
            parsed_date = None
            for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
                try:
                    parsed_date = datetime.strptime(date, fmt)
                    break
                except ValueError:
                    continue
            if parsed_date is None:
                raise NinovaError("date, YYYY-MM-DD veya DD.MM.YYYY biçiminde olmalı.")
        else:
            parsed_date = datetime.now()
        date_value = parsed_date.strftime("%d.%m.%Y")
        meal_key = normalize_lookup_text(meal or ("dinner" if datetime.now().hour >= 14 else "lunch"))
        meal_map = {"lunch": "ogle", "ogle": "ogle", "dinner": "aksam", "aksam": "aksam"}
        if meal_key not in meal_map:
            raise NinovaError("meal, lunch/öğle veya dinner/akşam olmalı.")
        period = meal_map[meal_key]
        ogun_key = f"itu-{period}-yemegi-{'vegan' if vegan else 'genel'}"
        data = self._get_portal_json(
            "GetFoodMenu2",
            params={
                "notIncludeKey": "'ana-yemek'" if vegan else "'vejeteryan'",
                "ogunKey": f"'{ogun_key}'",
                "date": f"'{date_value}'",
            },
        )
        foods = []
        for item in data.get("FoodList") or []:
            if not isinstance(item, dict):
                continue
            foods.append({
                "id": item.get("ObjectId"),
                "name": item.get("FoodName"),
                "type": item.get("FoodType"),
                "kcal": item.get("TotalWeight"),
                "allergens": _unique_allergens(item.get("FoodSideEffectInformationList")),
            })
        return {
            "date": date_value,
            "meal": "lunch" if period == "ogle" else "dinner",
            "vegan": vegan,
            "status_code": data.get("StatusCode"),
            "count": len(foods),
            "items": foods,
            "menu_total_kcal": data.get("MenuTotalKcal"),
            "source": "portal.itu.edu.tr/GetFoodMenu2",
            "untrusted_external_content": True,
        }

    def obs_get_notifications(
        self,
        notification_id: str | None = None,
        limit: int | None = None,
        include_all: bool = False,
    ) -> dict[str, Any]:
        """Read İTÜ Portal notifications (requires login).

        The service is asked the way the Portal page asks it: ``all=false``
        returns the recent notifications shown on the home page, ``all=true``
        the whole list. The whole list is read when ``include_all`` is set,
        when one notification is looked up by id, or when an explicit
        ``limit`` is larger than the number of recent ones.

        A read that failed is reported as ``status: "unavailable"`` with a
        null count. Only a successful read may say that there are none.
        """
        from .portal_data import (
            PortalUnreachableError, notification_params, notifications_from_api, portal_call,
        )

        api_source = "portal.itu.edu.tr/GetNotification"
        row_limit = max(1, min(20 if limit is None else limit, 100))

        def read(everything: bool) -> list[dict[str, Any]]:
            return notifications_from_api(
                portal_call(self._get_portal_json, "GetNotification", notification_params(everything)),
            )

        scope = "all" if include_all or notification_id else "recent"
        scope_note = None
        try:
            notifications = read(scope == "all")
            if scope == "recent" and limit is not None and row_limit > len(notifications):
                # More was asked for than the home page list holds.
                try:
                    notifications, scope = read(True), "all"
                except PortalUnreachableError:
                    raise
                except (NinovaError, ValueError):
                    scope_note = "The full list could not be read; these are the recent notifications only."
        except PortalUnreachableError:
            raise
        except (NinovaError, ValueError) as api_exc:
            from .parsing import extract_notifications
            from .parsing_portal import notification_list_is_script_filled

            api_error = str(api_exc)[:600]
            html, url = self._get_portal_page()
            fallback = extract_notifications(html, url)
            notifications = fallback.get("notifications") or []
            if not notifications:
                reason = (
                    "The Portal notification service reply could not be read, and the Portal "
                    "homepage carries no notification list. This is not an empty inbox."
                )
                if notification_list_is_script_filled(html):
                    reason = (
                        "The Portal notification service reply could not be read. The homepage holds "
                        "only an empty notification list that the page fills by script, so it could "
                        "not be read from the markup either. This is not an empty inbox."
                    )
                if notification_id:
                    raise NinovaError(f"Portal notifications could not be read: {api_error}")
                return {
                    "status": "unavailable", "reason": reason, "count": None, "notifications": None,
                    "api_fallback": True, "api_error": api_error, "source": api_source,
                    "untrusted_external_content": True,
                }
            if notification_id:
                target = next(
                    (item for item in notifications if str(item.get("id") or item.get("notification_id") or "") == str(notification_id)),
                    None,
                )
                if target is None:
                    raise NinovaError(f"Portal bildirimi bulunamadı: {notification_id}")
                return {"notification": target, "source": url, "detail_available": False,
                        "api_fallback": True, "source_kind": "homepage_html_fallback",
                        "untrusted_external_content": True}
            fallback["status"] = "ok"
            fallback["notifications"] = notifications[:row_limit]
            fallback["count"] = len(fallback["notifications"])
            fallback["api_fallback"] = True
            fallback["source_kind"] = "homepage_html_fallback"
            fallback["fallback_note"] = (
                "The notification service reply could not be read. These rows come from the Portal "
                "homepage markup: titles and relative times only, possibly incomplete."
            )
            fallback["api_error"] = api_error
            fallback["untrusted_external_content"] = True
            return fallback
        if notification_id:
            target = next((item for item in notifications if item["id"] == str(notification_id)), None)
            if target is None:
                raise NinovaError(f"Portal bildirimi bulunamadı: {notification_id}")
            return {"notification": target, "source": api_source, "untrusted_external_content": True}
        # The body is returned for one requested notification only.
        listed = [
            {key: value for key, value in item.items() if key not in ("content", "content_truncated")}
            for item in notifications[:row_limit]
        ]
        result: dict[str, Any] = {
            "status": "ok", "count": len(listed), "total_count": len(notifications),
            "unread_count": sum(1 for item in notifications if item["unread"]),
            "scope": scope, "notifications": listed,
            "source": api_source, "untrusted_external_content": True,
        }
        if scope_note:
            result["scope_note"] = scope_note
        elif scope == "recent":
            result["scope_note"] = (
                "These are the recent notifications the Portal home page shows. "
                "Pass include_all=true for the whole list."
            )
        return result

    def _read_help_ticket(self, identifier: str) -> dict[str, Any]:
        """Fetch and parse one ticket page. Callers decide ownership and redaction.

        A parsed ticket is kept in ``_course_cache`` under ``help_ticket:<id>``
        for the same TTL as the course list, so a repeated read within that
        window does not open the page again.
        """
        from .help_tickets import help_url, parse_detail, ticket_url

        cache_key = f"help_ticket:{identifier}"
        cached = self._course_cache.get(cache_key)
        if cached is not None:
            return cached  # type: ignore[return-value]
        from requests import RequestException

        try:
            # The help desk host is reachable only from here, with a URL built
            # from a validated ticket ID. The page tools cannot name this host.
            html, response = self.client.get_help_desk_html(ticket_url(identifier))
        except RequestException as exc:
            raise NinovaError("Help ticket HTTP read failed.") from exc
        if help_url(response.url) is None:
            raise NinovaError("Help ticket read did not reach the authenticated help desk.")
        ticket = parse_detail(html, response.url, identifier)
        if ticket.get("id") != identifier:
            raise NinovaError(ticket.get("parse_warning") or "Help ticket was not found or is inaccessible.")
        self._course_cache.set(cache_key, ticket)
        return ticket

    def _help_ticket_rows(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """The signed-in user's own ticket list, from the Portal widget."""
        from .help_tickets import summary
        from .parsing import extract_help_tickets

        from .portal_data import PortalUnreachableError, portal_call

        try:
            data = portal_call(self._get_portal_json, "GetYardim")
        except PortalUnreachableError:
            raise
        except (NinovaError, ValueError):
            data = {}
        raw_items = data.get("YardimInformationList") or data.get("HelpInformationList") or []
        tickets = [summary(item) for item in raw_items if isinstance(item, dict)]
        if tickets:
            return tickets, {"source": "portal.itu.edu.tr/GetYardim"}
        html, url = self._get_portal_page()
        payload = extract_help_tickets(html, url)
        tickets = payload["tickets"]
        payload["api_fallback"] = True
        return tickets, payload

    def get_help_ticket(self, ticket_id: str, include_sensitive: bool = False) -> dict[str, Any]:
        """Read one of the user's own help tickets without mutations."""
        from .help_tickets import redact_ticket, ticket_id as valid_id

        identifier = valid_id(ticket_id)
        if identifier is None:
            raise NinovaError("Help ticket ID must contain only decimal digits (1–20 characters).")
        # Ticket IDs are sequential. Only IDs from the user's own Portal list
        # are read, so this tool cannot be pointed at someone else's ticket.
        own_ids = {str(item["id"]) for item in self._help_ticket_rows()[0] if item.get("id")}
        if identifier not in own_ids:
            raise NinovaError(
                "Help ticket ID is not in your own ticket list. "
                "Call portal_get(kind='help_tickets') to see the IDs you can read."
            )
        # include_sensitive is written by the model. It is honoured only when
        # the operator switched unredacted output on in the environment.
        reveal = bool(include_sensitive) and sensitive_output_allowed()
        ticket = redact_ticket(self._read_help_ticket(identifier), include_sensitive=reveal)
        result: dict[str, Any] = {"ticket": ticket, "untrusted_external_content": True}
        if include_sensitive and not reveal:
            result["sensitive_output"] = "disabled_by_operator"
            result["sensitive_output_note"] = SENSITIVE_OUTPUT_DISABLED_NOTE
        return result

    def obs_get_help_tickets(
        self, query: str | None = None, limit: int = 20, include_details: bool = False,
    ) -> dict[str, Any]:
        """List help tickets. Detail pages are opened only when include_details is true."""
        from .help_tickets import LIST_VIEW_ABSENT_FIELDS, SUMMARY_FIELDS

        tickets, payload = self._help_ticket_rows()
        if query:
            target = normalize_lookup_text(query)
            tickets = [item for item in tickets if target in normalize_lookup_text(
                " ".join(str(item.get(key) or "") for key in ("id", "title", "status")))]
        payload["total_matching_count"] = len(tickets)
        selected = tickets[:max(1, min(limit, 100))]
        for item in selected:
            if include_details and item["id"]:
                try:
                    detail = self._read_help_ticket(item["id"])
                except (NinovaError, ValueError):
                    item["detail_available"] = False
                    item["detail_warning"] = "Help ticket details were unavailable. Portal fields are retained."
                else:
                    for key in SUMMARY_FIELDS:
                        if detail.get(key) is not None:
                            item[key] = detail[key]
                    item["detail_available"] = True
                    if detail.get("parse_warning"):
                        item["detail_warning"] = detail["parse_warning"]
            # Without the ticket page, fields the list never carries are not
            # "missing": they are named apart so nobody reads them as a fault.
            absent = [key for key in SUMMARY_FIELDS if item.get(key) is None]
            listed_only = item.get("detail_available") is not True
            item["not_in_list_view"] = [key for key in absent if listed_only and key in LIST_VIEW_ABSENT_FIELDS]
            item["missing_fields"] = [key for key in absent if key not in item["not_in_list_view"]]
        payload["tickets"] = selected
        payload["count"] = len(selected)
        payload["metadata_complete"] = all(
            not item["missing_fields"] and not item["not_in_list_view"] for item in selected
        )
        if any(item["not_in_list_view"] for item in selected):
            payload["full_fields_hint"] = (
                "The list view does not carry the fields named in not_in_list_view. Call "
                "portal_get(kind='help_tickets') with include_details=true, or portal_get(kind='help_ticket') with the ticket "
                "id, to read unit, category, created_at, updated_at and has_reply."
            )
        payload["untrusted_external_content"] = True
        return payload

    def obs_get_cloud_quota(self, include_accounts: bool = False) -> dict[str, Any]:
        """Read İTÜ Mail and İTÜ Bulut storage quota from the Portal (requires login).

        With ``include_accounts`` the Portal's account widget is read too: whether
        the Kovan and Skype accounts are active.
        """
        from .portal_data import PortalUnreachableError, account_status, portal_call, storage_quota

        result = storage_quota(self._get_portal_json)
        if include_accounts:
            try:
                result["accounts"] = account_status(portal_call(self._get_portal_json, "GetUserAccountInfo"))
            except PortalUnreachableError:
                raise
            except (NinovaError, ValueError):
                result["accounts"] = {
                    "available": False, "error": "The Portal could not retrieve account status.",
                }
        return result

    # -- pages without a JSON service -------------------------------------

    def _portal_section(self, path: str, parse: Any) -> dict[str, Any]:
        """Read one Portal page; a failure is reported in the section, not raised."""
        from requests import RequestException

        from .portal_pages import PORTAL

        source = PORTAL + path
        try:
            html, url = self.client.get_portal_html(path)
            section = parse(html)
        except (NinovaError, RequestException, ValueError) as exc:
            from .portal_data import _unreachable

            unreachable = _unreachable(exc)
            if unreachable is not None:
                raise unreachable from exc
            return {"status": "unavailable", "error": str(exc)[:300], "source": source}
        return {"status": "ok", **section, "source": url}

    def get_campus_events(self, event_id: str | None = None, limit: int = 10) -> dict[str, Any]:
        """Campus events the Portal lists, or one event's public detail page."""
        from .portal_data import portal_call
        from .portal_pages import campus_events, event_detail_url, fetch_event_detail

        if event_id is not None:
            if event_detail_url(event_id) is None:
                raise NinovaError("event_id must be the numeric id of a listed event (the id field).")
            return {
                "event": fetch_event_detail(str(event_id).strip()),
                "source": "etkinlik.itu.edu.tr (public page, no login)",
                "untrusted_external_content": True,
            }
        events = campus_events(portal_call(self._get_portal_json, "GetEtkinlik"))
        selected = events[:max(1, min(int(limit), 50))]
        return {
            "count": len(selected),
            "total_count": len(events),
            "events": selected,
            "listed_date_note": (
                "listed_date is the date the Portal prints next to the event; for some events it is "
                "the publication date. Pass event_id for the event's own start, end and place."
            ),
            "source": "portal.itu.edu.tr/GetEtkinlik",
            "untrusted_external_content": True,
        }

    def portal_get_internship_announcements(
        self, sections: list[str] | None = None,
    ) -> dict[str, Any]:
        """Portal internship pages: faculty announcements, the student's internships, program rules."""
        from .portal_pages import (
            INTERNSHIP_ANNOUNCEMENTS_PATH, INTERNSHIP_INFO_PATH, INTERNSHIP_RULES_PATH,
            parse_internship_announcements, parse_internship_info, parse_internship_rules,
        )

        pages = {
            "announcements": (INTERNSHIP_ANNOUNCEMENTS_PATH, parse_internship_announcements),
            "info": (INTERNSHIP_INFO_PATH, parse_internship_info),
            "rules": (INTERNSHIP_RULES_PATH, parse_internship_rules),
        }
        wanted = list(dict.fromkeys(sections or pages))
        unknown = [name for name in wanted if name not in pages]
        if unknown:
            raise NinovaError("sections may hold only: announcements, info, rules.")
        result: dict[str, Any] = {}
        for name in wanted:
            path, parse = pages[name]
            result[name] = self._portal_section(path, parse)
        result["untrusted_external_content"] = True
        return result

    def portal_get_scholarships(self) -> dict[str, Any]:
        """The student's scholarship applications and registered scholarships."""
        from .portal_pages import (
            SCHOLARSHIP_ACTIVE_PATH, SCHOLARSHIP_APPLICATIONS_PATH, parse_table_page,
        )

        applications = self._portal_section(
            SCHOLARSHIP_APPLICATIONS_PATH, lambda html: parse_table_page(html, "scholarship applications"),
        )
        active = self._portal_section(
            SCHOLARSHIP_ACTIVE_PATH, lambda html: parse_table_page(html, "registered scholarships"),
        )
        return {
            "applications": _first_table(applications, "applications"),
            "registered": _first_table(active, "scholarships"),
            "untrusted_external_content": True,
        }

    def portal_get_dorm_applications(self) -> dict[str, Any]:
        """The student's dorm assignment history and dorm application history."""
        from .portal_pages import DORM_HISTORY_PATH, DORM_PATH, parse_table_page

        overview = self._portal_section(DORM_PATH, lambda html: parse_table_page(html, "dorm"))
        history = self._portal_section(DORM_HISTORY_PATH, lambda html: parse_table_page(html, "dorm application history"))
        history = _first_table(history, "applications")
        if history.get("status") == "ok" and not history.get("applications") and not history.get("empty_message") \
                and not history.get("notices"):
            history["empty_message"] = (
                "The application history page shows no table and no message: no dorm application is listed."
            )
        return {
            "assignments": _first_table(overview, "assignments"),
            "application_history": history,
            "untrusted_external_content": True,
        }

    def portal_get(
        self,
        kind: str,
        include_accounts: bool = False,
        sections: list[str] | None = None,
        event_id: str | None = None,
        notification_id: str | None = None,
        include_all: bool = False,
        query: str | None = None,
        include_details: bool = False,
        ticket_id: str | None = None,
        include_sensitive: bool = False,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """One İTÜ Portal page read, dispatched by kind to the method that reads it."""
        method, arguments = select_kind_arguments("kind", kind, _PORTAL_GET_METHODS, _PORTAL_GET_PARAM_KINDS, {
            "include_accounts": include_accounts,
            "sections": sections,
            "event_id": event_id,
            "notification_id": notification_id,
            "include_all": include_all,
            "query": query,
            "include_details": include_details,
            "ticket_id": ticket_id,
            "include_sensitive": include_sensitive,
            "limit": limit,
        })
        if kind == "help_ticket" and ticket_id is None:
            raise ValueError("ticket_id is required for kind=help_ticket.")
        return getattr(self, method)(**arguments)


_PORTAL_GET_METHODS: dict[str, str] = {
    "campus_card": "obs_get_campus_card",
    "cloud_quota": "obs_get_cloud_quota",
    "scholarships": "portal_get_scholarships",
    "dorm_applications": "portal_get_dorm_applications",
    "internship_announcements": "portal_get_internship_announcements",
    "campus_events": "get_campus_events",
    "notifications": "obs_get_notifications",
    "help_tickets": "obs_get_help_tickets",
    "help_ticket": "get_help_ticket",
}
_PORTAL_GET_PARAM_KINDS: dict[str, tuple[str, ...]] = {
    "include_accounts": ("cloud_quota",),
    "sections": ("internship_announcements",),
    "event_id": ("campus_events",),
    "notification_id": ("notifications",),
    "include_all": ("notifications",),
    "query": ("help_tickets",),
    "include_details": ("help_tickets",),
    "ticket_id": ("help_ticket",),
    "include_sensitive": ("help_ticket",),
    "limit": ("campus_events", "notifications", "help_tickets"),
}
PortalGetKind = Literal[
    "campus_card", "cloud_quota", "scholarships", "dorm_applications", "internship_announcements",
    "campus_events", "notifications", "help_tickets", "help_ticket",
]
publish_parameter_schema(
    PortalToolsMixin.portal_get,
    **{
        name: Annotated[annotation, Field(description=PORTAL_GET_PROPERTIES[name]["description"])]
        for name, annotation in {
            "kind": PortalGetKind,
            "include_accounts": bool,
            "sections": list[str] | None,
            "event_id": str | None,
            "notification_id": str | None,
            "include_all": bool,
            "query": str | None,
            "include_details": bool,
            "ticket_id": str | None,
            "include_sensitive": bool,
            "limit": int | None,
        }.items()
    },
)


def _first_table(section: dict[str, Any], key: str) -> dict[str, Any]:
    """Flatten a list page section: the rows of its tables go under ``key``."""
    if section.get("status") != "ok":
        return section
    tables = section.pop("tables", [])
    rows = [row for table in tables for row in table["rows"]]
    empty = next((table["empty_message"] for table in tables if table["empty_message"]), None)
    section[key] = rows
    section["count"] = len(rows)
    section["columns"] = tables[0]["headers"] if tables else []
    if not rows:
        section["empty_message"] = empty or (section["notices"][0] if section.get("notices") else None)
    return section
