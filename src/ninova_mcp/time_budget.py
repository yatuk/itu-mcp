"""A time limit that every HTTP request made inside it respects.

Most MCP clients give up on a tool call after about a minute, and progress
notifications do not extend that. A tool that reads several sites therefore
sets its own limit and returns what it has. The limit is a context variable:
run a worker thread with ``contextvars.copy_context().run`` to hand it on.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

import requests

# A request that starts just before the limit still gets this long.
MIN_REQUEST_SECONDS = 1.0

_deadline: ContextVar[float | None] = ContextVar("ninova_time_budget", default=None)


class TimeBudgetExceeded(requests.Timeout):
    """The tool's own time limit was reached before this request was sent."""


def _clock() -> float:
    """Indirection so tests can control elapsed time."""
    return time.monotonic()


@contextmanager
def time_budget(seconds: float) -> Iterator[None]:
    """Limit everything inside to ``seconds``; an outer, shorter limit wins."""
    end = _clock() + seconds
    outer = _deadline.get()
    token = _deadline.set(end if outer is None else min(end, outer))
    try:
        yield
    finally:
        _deadline.reset(token)


def remaining() -> float | None:
    """Seconds left, never negative, or ``None`` without a limit."""
    end = _deadline.get()
    return None if end is None else max(0.0, end - _clock())


def capped_timeout(timeout: float | None) -> float | None:
    """``timeout`` shortened to the time left; raises once nothing is left."""
    left = remaining()
    if left is None:
        return timeout
    if left <= 0:
        raise TimeBudgetExceeded("The time limit of this tool call was reached.")
    left = max(left, MIN_REQUEST_SECONDS)
    return left if timeout is None else min(timeout, left)
