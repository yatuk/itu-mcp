"""The last term total read from each course's Ninova attendance grid.

The absence limit is a share of the whole term, and only the Ninova grid says
how long the term is. The total is kept per term and CRN in the state
directory, so a Ninova outage does not take the limit away.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from .private_io import write_private_text

TOTALS_FILENAME = "attendance-term-totals.json"


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


class TermTotals:
    """Remembered term totals; without a state directory nothing is kept."""

    def __init__(self, state_dir: str | Path | None, today: date) -> None:
        self._path = Path(state_dir) / TOTALS_FILENAME if state_dir else None
        self._today = today
        self._new: dict[str, dict[str, Any]] = {}
        self._saved = self._load()

    def _load(self) -> dict[str, Any]:
        if self._path is None:
            return {}
        try:
            payload = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        totals = payload.get("totals") if isinstance(payload, dict) else None
        return totals if isinstance(totals, dict) else {}

    @staticmethod
    def _key(course: dict[str, Any]) -> str | None:
        term, crn = course.get("akademikDonemId"), course.get("crn")
        return f"{term}:{crn}" if term and crn else None

    def remember(self, course: dict[str, Any], term_hours: int | None, day_hours: int | None) -> None:
        key = self._key(course)
        if key and term_hours:
            self._new[key] = {
                "term_hours": term_hours, "hours_per_class_day": day_hours, "read_on": self._today.isoformat(),
            }

    def recall(self, course: dict[str, Any]) -> dict[str, Any] | None:
        """``term_hours``, ``hours_per_class_day``, ``read_on`` and ``age_days``, or None."""
        row = self._saved.get(self._key(course) or "")
        if not isinstance(row, dict) or _count(row.get("term_hours")) is None:
            return None
        try:
            read_on = date.fromisoformat(str(row.get("read_on")))
        except ValueError:
            return None
        return {
            "term_hours": row["term_hours"],
            "hours_per_class_day": _count(row.get("hours_per_class_day")),
            "read_on": read_on.isoformat(),
            "age_days": max(0, (self._today - read_on).days),
        }

    def save(self) -> None:
        """Merge the totals read in this call into the file; a failed write only loses the memory."""
        if self._path is None or not self._new:
            return
        current = self._load()
        merged = {**current, **self._new}
        if merged == current:
            return
        try:
            write_private_text(self._path, json.dumps({"totals": merged}, ensure_ascii=False, indent=2))
        except OSError:
            return
