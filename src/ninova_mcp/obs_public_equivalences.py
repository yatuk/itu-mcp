"""Public OBS course equivalences ("Ders Plan Denklikleri").

For every course of a degree plan OBS publishes which other course codes count
in its place, for example after a course was renumbered. The table is chosen
by program, plan type, plan version and course branch. No login is needed.
"""

from __future__ import annotations

import re
from typing import Any

from .obs_errors import ObsError
from .obs_public_transport import ObsPublicTransport
from .parsing import clean_text, make_soup, normalize_lookup_text

_BASE = "/public/GenelTanimlamalar/"
_CODE_RE = re.compile(r"^([A-ZÇĞİÖŞÜ]{2,4})\s*(\d{3,4})")
# OBS prints 'BLG 112Ayrık Matematik' and 'BLG 112EDiscrete Mathematics': a
# suffix letter is one only when a space, the end or a capital follows it.
_SUFFIX_RE = re.compile(r"^(EL|E|L)(?=\s|$|[A-ZÇĞİÖŞÜ])")
_MAX_BRANCHES = 25


def split_course(text: str) -> dict[str, str] | None:
    """``'BLG 112Ayrık Matematik'`` -> code and name."""
    text = clean_text(text)
    match = _CODE_RE.match(text)
    if not match:
        return None
    rest = text[match.end():]
    suffix = _SUFFIX_RE.match(rest)
    letters = suffix.group(1) if suffix else ""
    return {"code": f"{match.group(1)} {match.group(2)}{letters}", "name": rest[len(letters):].strip()}


def course_key(code: str) -> str:
    """Equivalences are listed by number; 'BLG 223E' and 'BLG 223' are one entry."""
    match = _CODE_RE.match(clean_text(code).upper())
    return f"{match.group(1)} {match.group(2)}" if match else ""


def parse_equivalences(html: str) -> list[dict[str, Any]]:
    rows = []
    for row in make_soup(html).select("tr"):
        cells = row.find_all("td")
        if len(cells) < 2:
            continue
        course = split_course(cells[0].get_text(" ", strip=True))
        if course is None:
            continue
        others = [split_course(line) for line in cells[1].get_text("\n").splitlines() if line.strip()]
        rows.append({**course, "equivalents": [item for item in others if item]})
    return rows


class ObsPublicEquivalences(ObsPublicTransport):
    """Official equivalence tables of the degree plans."""

    def _equivalence_options(self, route: str, label: str, data: dict[str, str]) -> list[dict[str, Any]]:
        key = f"equivalence:{route}:{sorted(data.items())}"
        cached = self._cache.get(key)
        if cached is not None:
            return cached  # type: ignore[return-value]
        payload = self._post_json(_BASE + route, data=data)
        options = [
            {"id": item["objectId"], "name": clean_text(str(item.get(label) or ""))}
            for item in payload or []
            if isinstance(item, dict) and isinstance(item.get("objectId"), int)
        ]
        return self._cache.set(key, options)

    def equivalence_programs(self) -> list[dict[str, Any]]:
        cached = self._cache.get("equivalence:programs")
        if cached is not None:
            return cached  # type: ignore[return-value]
        html, _ = self._get_html(_BASE + "DersPlanDenklikleri")
        programs = [
            {"id": int(str(option["value"])), "name": clean_text(option.get_text(" ", strip=True))}
            for option in make_soup(html).select("#programId option[value]")
            if str(option["value"]).isdigit()
        ]
        if not programs:
            raise ObsError("Ders denklik sayfasında program listesi bulunamadı.")
        return self._cache.set("equivalence:programs", programs)

    @staticmethod
    def _pick(options: list[dict[str, Any]], wanted: str, what: str) -> dict[str, Any]:
        text = normalize_lookup_text(str(wanted))
        found = [o for o in options if str(o["id"]) == text or normalize_lookup_text(o["name"]) == text]
        if not found:
            found = [o for o in options if all(word in normalize_lookup_text(o["name"]) for word in text.split())]
        if len(found) == 1:
            return found[0]
        names = "; ".join(f"{o['id']}: {o['name']}" for o in (found or options)[:15])
        reason = "birden fazla kayda uyuyor" if found else "bulunamadı"
        raise ObsError(f"{what} '{wanted}' {reason}. Tam adı ya da numarayı yazın: {names}")

    def get_equivalences(
        self, program: str, *, course_code: str | None = None, plan: str | None = None, plan_type: str = "Lisans",
    ) -> dict[str, Any]:
        """Equivalences of one plan; the newest plan unless ``plan`` names another."""
        wanted = course_key(course_code) if course_code else ""
        if course_code and not wanted:
            raise ObsError("course_code 'BLG 223E' gibi bir ders kodu olmalı.")
        chosen = self._pick(self.equivalence_programs(), program, "Program")
        program_id = str(chosen["id"])
        types = self._equivalence_options("GetPlanTipleriByProgramId", "planTipiAdiLanguage", {"programId": program_id})
        kind = types[0] if len(types) == 1 else self._pick(types, plan_type, "Plan tipi")
        plans = self._equivalence_options(
            "GetDersPlanlariByProgramIdAndPlanTipiId", "dersPlanBaslikLanguage",
            {"programId": program_id, "planTipiId": str(kind["id"])},
        )
        if not plans:
            raise ObsError(f"{chosen['name']} için denklik planı yayımlanmamış.")
        if plan:
            selected = self._pick(plans, plan, "Plan")
        else:
            current = [p for p in plans if normalize_lookup_text(p["name"]).endswith("sonrasi")]
            selected = (current or plans)[-1]
        branches = self._equivalence_options(
            "GetDersBransKodlariByPlanId", "dersBransKodu", {"planId": str(selected["id"])},
        )
        rows: list[dict[str, Any]] = []
        # Every branch is read: the plan course can be in another branch than
        # the code that was asked, as with CEN 112 standing in for BLG 112.
        for branch in branches[:_MAX_BRANCHES]:
            rows.extend(self._branch_equivalences(program_id, kind, selected, branch))
        if wanted:
            rows = [
                row for row in rows
                if course_key(row["code"]) == wanted or any(course_key(e["code"]) == wanted for e in row["equivalents"])
            ]
        return {
            "program": chosen,
            "plan": selected,
            "available_plans": plans,
            "course_code": course_code,
            "count": len(rows),
            "equivalences": rows,
            "branches_not_read": max(0, len(branches) - _MAX_BRANCHES),
            "note": (
                "'code' is the course in the plan and 'equivalents' are the codes OBS counts in its place. "
                "Codes are compared by number, because many rows leave out the English suffix. The table "
                "belongs to this plan; another program or plan can differ."
            ),
        }

    def _branch_equivalences(
        self, program_id: str, kind: dict[str, Any], plan: dict[str, Any], branch: dict[str, Any],
    ) -> list[dict[str, Any]]:
        key = f"equivalence:table:{plan['id']}:{branch['id']}"
        cached = self._cache.get(key)
        if cached is not None:
            return cached  # type: ignore[return-value]
        html, _ = self._get_html(_BASE + "DersDenklikAra", params={
            "ProgramId": program_id, "PlanTipiId": str(kind["id"]),
            "PlanId": str(plan["id"]), "DersBransKoduId": str(branch["id"]),
        })
        return self._cache.set(key, parse_equivalences(html))
