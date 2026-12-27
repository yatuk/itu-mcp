"""Turn an off tool group on while the server runs (dynamic toolsets).

The local stdio server publishes only the groups selected by
``NINOVA_TOOLSETS`` (see ``toolsets``). ``list_toolsets`` shows every group
and whether it is on; ``enable_toolset`` registers one more group's tools on
the running server. ``server_build`` then sends ``notifications/tools/list_changed``
so a client that supports it picks up the new tools without a restart.

Enabling only registers tools. A write tool in the group keeps its own
switches (``NINOVA_*_WRITES``, the confirm flow), and a group named in
``NINOVA_DISABLED_TOOLSETS`` is never enabled. Nothing is switched off again:
the change lasts until the server process ends.

The remote HTTP server already publishes every group it allows, so these two
tools are local only (``REMOTE_EXCLUDED_TOOLS``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from . import toolsets as _toolsets

# Tools whose successful result changes the published tool list.
TOOL_LIST_CHANGING_TOOLS = frozenset({"enable_toolset"})
EXAMPLE_TOOL_COUNT = 3
REFRESH_HINT = (
    "Check that this group's tools are in your tool list now. If they are not, the client read the list "
    "only once: ask the user to set persistent_setting in the server's environment and restart the client."
)


def persistent_setting(enabled: Iterable[str], denied: Iterable[str] = ()) -> str:
    """The NINOVA_TOOLSETS line that starts the server with the ``enabled`` groups."""
    on = set(enabled)
    names = [name for name in _toolsets.TOOLSET_NAMES if name in on]
    # "default" also names the denied groups; the deny list still keeps them off.
    if set(_toolsets.DEFAULT_TOOLSETS) <= on | set(denied):
        names = [_toolsets.DEFAULT_ALIAS] + [name for name in names if name not in _toolsets.DEFAULT_TOOLSETS]
    return f"{_toolsets.ALLOW_ENV}={','.join(names)}"


class ToolsetHost:
    """The running server's side of dynamic toolsets.

    ``register`` registers tool names on the server (``server_build`` passes a
    closure over ``register_tools``); ``registered`` is what it already has.
    """

    def __init__(
        self,
        *,
        enabled: Iterable[str],
        denied: Iterable[str],
        available: Iterable[str],
        registered: Iterable[str],
        register: Callable[[list[str]], None],
    ) -> None:
        self.enabled = set(enabled)
        self.denied = set(denied)
        self.available = list(available)
        self.registered = set(registered)
        self._register = register

    def enable(self, name: str) -> dict[str, Any]:
        group = _normalise(name)
        if group in self.denied:
            raise _toolsets.ToolsetError(
                f"Toolset '{group}' is switched off by the operator "
                f"({_toolsets.DENY_ENV}) and cannot be enabled."
            )
        members = set(_toolsets.TOOLSETS[group][1])
        added = [
            tool for tool in self.available
            if tool in members and tool not in self.registered
        ]
        already_enabled = group in self.enabled and not added
        if added:
            self._register(added)
            self.registered.update(added)
        self.enabled.add(group)
        # Also for a group that is already on: a client that missed the change
        # leads the assistant to ask again.
        return {
            "toolset": group,
            "already_enabled": already_enabled,
            "tools_added": added,
            "persistent_setting": persistent_setting(self.enabled, self.denied),
            "note": REFRESH_HINT,
        }


def _normalise(name: str) -> str:
    group = (name or "").strip().lower()
    if group not in _toolsets.TOOLSETS:
        raise _toolsets.ToolsetError(
            f"Unknown toolset '{name}'. Valid toolsets: "
            f"{', '.join(_toolsets.TOOLSET_NAMES)}."
        )
    return group


class DynamicToolsetsToolsMixin:
    """``list_toolsets`` and ``enable_toolset``.

    ``_toolset_host`` is set by ``build_stdio_server``. Without it (an app
    used outside the stdio server) the listing falls back to the environment
    and enabling is refused.
    """

    _toolset_host: ToolsetHost | None = None

    def list_toolsets(self) -> dict[str, Any]:
        host = self._toolset_host
        if host is not None:
            enabled, denied = host.enabled, host.denied
        else:
            _toolsets.load_ninova_env()
            enabled = set(_toolsets.enabled_toolsets())
            denied = set(_toolsets.denied_toolsets())
        toolsets = []
        for name, (summary, tools) in _toolsets.TOOLSETS.items():
            toolsets.append({
                "name": name,
                "description": summary,
                "enabled": name in enabled,
                "can_enable": name not in enabled and name not in denied,
                "tool_count": len(tools),
                "example_tools": list(tools[:EXAMPLE_TOOL_COUNT]),
            })
        return {
            "toolsets": toolsets,
            "hint": "Call enable_toolset with a group name to turn an off group on for this session.",
        }

    def enable_toolset(self, name: str) -> dict[str, Any]:
        host = self._toolset_host
        if host is None:
            _normalise(name)
            raise _toolsets.ToolsetError(
                "Toolsets can be enabled only on the local stdio server; "
                f"set NINOVA_TOOLSETS=default,{name.strip().lower()} instead."
            )
        return host.enable(name)
