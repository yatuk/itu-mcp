"""Campus life tools that need no login: directory, shuttles, buildings, sports, announcements.

This module does not use ``from __future__ import annotations``: ``campus_info`` is
registered with real ``Annotated`` types, which give each parameter its schema.
"""

from typing import Annotated, Any, Literal

from pydantic import Field

from .app_reference import _only
from .public_client import ItuPublicClient


class CampusToolsMixin:
    """Tool methods mixed into ``NinovaMcpApp``, which supplies ``itu_public``."""

    itu_public: ItuPublicClient

    def search_itu_directory(
        self,
        first_name: str,
        last_name: str,
        identity_type: str = "all",
        include_details: bool = False,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Search the official public İTÜ directory."""
        return self.itu_public.search_directory(
            first_name,
            last_name,
            identity_type=identity_type,
            include_details=include_details,
            limit=limit,
        )

    def get_shuttle_schedule(
        self,
        route: str | None = None,
        day_type: str | None = None,
    ) -> dict[str, Any]:
        """Read official SKS shuttle/ring schedules and stop lists."""
        return self.itu_public.get_shuttle_schedule(route=route, day_type=day_type)

    def search_campus_locations(self, query: str | None = None) -> dict[str, Any]:
        """Search official OBS building codes and names."""
        return self.itu_public.search_campus_locations(query)

    def get_sports_facility_hours(self, facility: str | None = None) -> dict[str, Any]:
        """Read official opening hours for İTÜ sports facilities."""
        return self.itu_public.get_sports_facility_hours(facility)

    def campus_info(
        self,
        kind: Annotated[Literal["shuttle", "locations", "sports"], Field(description="shuttle timetables, building codes, or sports facility hours.")],
        route: Annotated[str | None, Field(description="shuttle only: route name filter.")] = None,
        day_type: Annotated[str | None, Field(description="shuttle only: page text filter, e.g. hafta içi/hafta sonu.")] = None,
        query: Annotated[str | None, Field(description="locations only: building code or part of a name, e.g. 'BBB', 'bilgisayar'.")] = None,
        facility: Annotated[str | None, Field(description="sports only: facility name filter.")] = None,
    ) -> dict[str, Any]:
        """Public shuttle timetables, OBS building codes or sports facility opening hours."""
        allowed = {"shuttle": {"route", "day_type"}, "locations": {"query"}, "sports": {"facility"}}
        if kind not in allowed:
            raise ValueError("kind must be one of: shuttle, locations, sports.")
        _only("campus_info", "kind", kind, allowed[kind], route=route, day_type=day_type, query=query, facility=facility)
        if kind == "shuttle":
            return self.get_shuttle_schedule(route=route, day_type=day_type)
        if kind == "locations":
            return self.search_campus_locations(query)
        return self.get_sports_facility_hours(facility)

    def get_itu_announcements(
        self,
        sources: list[str] | None = None,
        query: str | None = None,
        limit: int = 30,
    ) -> dict[str, Any]:
        """Aggregate announcements from official İTÜ, ÖDEK, İKM, SKS and Erasmus sources."""
        return self.itu_public.get_announcements(sources=sources, query=query, limit=limit)
