"""Argument checks for the OBS and Portal tools that take a kind selector.

``obs_get``, ``obs_download`` and ``portal_get`` each dispatch to one older
tool method per kind. A parameter belongs to some kinds only; passing it with
another kind is an error rather than being dropped silently.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def select_kind_arguments(
    selector: str,
    kind: str,
    methods: Mapping[str, str],
    param_kinds: Mapping[str, tuple[str, ...]],
    arguments: Mapping[str, Any],
) -> tuple[str, dict[str, Any]]:
    """Return the method for ``kind`` and the arguments that apply to it.

    An argument left at its neutral value (``None`` or ``False``) is not
    passed on, so the old method's own default applies. One given for a kind
    it does not belong to raises ``ValueError`` naming the kind.
    """
    if kind not in methods:
        raise ValueError(f"{selector} must be one of: " + ", ".join(methods) + ".")
    selected: dict[str, Any] = {}
    for name, value in arguments.items():
        if value is None or value is False:
            continue
        kinds = param_kinds[name]
        if kind not in kinds:
            raise ValueError(
                f"{name} does not apply to {selector}={kind}; it is for {selector}=" + "/".join(kinds) + "."
            )
        selected[name] = value
    return methods[kind], selected
