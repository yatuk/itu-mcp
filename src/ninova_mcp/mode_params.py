"""Argument checks shared by the tools that merge several old tools behind a selector.

A merged tool takes the union of the old tools' parameters. Each mode uses
only its own; a value given for another mode is refused instead of being
silently ignored.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def check_mode_params(
    tool: str,
    selector: str,
    value: str,
    modes: Mapping[str, frozenset[str] | set[str]],
    given: Mapping[str, Any],
) -> None:
    """Raise ValueError for an unknown mode or a parameter the mode does not use.

    ``given`` maps every optional parameter to its value; ``None`` counts as
    not given.
    """
    if value not in modes:
        raise ValueError(f"{tool}: {selector} must be one of {', '.join(modes)}; got {value!r}.")
    foreign = [name for name, item in given.items() if item is not None and name not in modes[value]]
    if foreign:
        raise ValueError(
            f"{tool}: {', '.join(foreign)} does not apply to {selector}={value!r}."
        )


def require_mode_params(tool: str, selector: str, value: str, **params: Any) -> None:
    """Raise ValueError naming the parameters the mode needs but did not get."""
    missing = [name for name, item in params.items() if item is None]
    if missing:
        raise ValueError(f"{tool}: {selector}={value!r} needs {', '.join(missing)}.")
