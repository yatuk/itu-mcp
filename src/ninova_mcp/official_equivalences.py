"""The official OBS equivalence table as a yes or no question, read when first asked.

The GPA simulation and the remaining-course plan ask whether two course codes
count as the same course. Most records never need an answer, so the table is
read only at the first question. When it cannot be read every answer is "not
listed" and ``status`` says why, so the callers fall back to their own rule.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .obs_public_equivalences import course_key


class OfficialEquivalences:
    def __init__(self, load: Callable[[], dict[str, Any]]) -> None:
        self._load = load
        self._groups: list[frozenset[str]] | None = None
        self.status = "not_needed"
        self.plan: str | None = None

    def _read(self) -> list[frozenset[str]]:
        if self._groups is None:
            try:
                table = self._load()
                self._groups = [
                    frozenset(key for item in (row, *row["equivalents"]) if (key := course_key(item["code"])))
                    for row in table["equivalences"]
                ]
                self.plan = table["plan"]["name"]
                self.status = "read"
            except Exception:
                # An optional cross-check must never stop the calculation.
                self._groups, self.status = [], "unavailable"
        return self._groups

    def same(self, first: str, second: str) -> bool:
        """Both codes stand for one plan course. The English suffix is ignored, as in the table."""
        one, two = course_key(str(first or "")), course_key(str(second or ""))
        if not one or not two:
            return False
        return any(one in group and two in group for group in self._read())

    def report(self) -> dict[str, Any]:
        return {"status": self.status, "plan": self.plan}


def load_student_table(obs: Any, obs_public: Callable[[], Any]) -> dict[str, Any]:
    """The table of the student's own program, newest plan."""
    rows = obs.list_programs()["ogrenciProgramBilgiListesi"]
    current = obs.default_program_id()
    names = [row["programAdi"] for row in rows if row.get("ogrenciProgramId") == current]
    if len(names) != 1 or not isinstance(names[0], str):
        raise LookupError("The student's program could not be determined.")
    table = obs_public().get_equivalences(names[0])
    if not isinstance(table, dict):
        raise LookupError("The equivalence table could not be read.")
    return table
