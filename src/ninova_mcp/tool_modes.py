"""Helpers for tools that merge several older tools behind one selector.

A merged tool takes the union of its old tools' parameters. A parameter that
only one mode reads defaults to None; passing it with another mode is an
error rather than being silently ignored.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any


def given_for_mode(
    tool: str,
    selector: str,
    mode: str,
    allowed: Iterable[str],
    values: Mapping[str, Any],
) -> dict[str, Any]:
    """Return the parameters that were passed (not None), refusing any the mode does not use."""
    given = {name: value for name, value in values.items() if value is not None}
    allowed_names = set(allowed)
    unused = sorted(name for name in given if name not in allowed_names)
    if unused:
        accepted = ", ".join(sorted(allowed_names)) or "no extra parameters"
        raise ValueError(
            f"{tool}: {', '.join(unused)} not used with {selector}='{mode}' (it takes {accepted})."
        )
    return given
