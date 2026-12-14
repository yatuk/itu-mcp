"""Banner, colours and progress of the interactive ``itu-mcp`` commands.

Used only by ``setup``, ``connect`` and ``doctor``. Nothing here runs when the
MCP server starts: its stdout carries the protocol. When the output is not a
terminal (a pipe, a log, a test) or cannot show block characters, every
function leaves the text exactly as it was and draws nothing.
"""

from __future__ import annotations

import os
import shutil
import sys
import threading
from types import TracebackType

from .server_info import SERVER_VERSION

_ITU = (
    # Upper half blocks, so a gap stays between the dots and the letters.
    "▀▀            ▀▀    ▀▀ ",
    "██╗ ████████╗ ██╗   ██╗",
    "██║ ╚══██╔══╝ ██║   ██║",
    "██║    ██║    ██║   ██║",
    "██║    ██║    ██║   ██║",
    "██║    ██║    ╚██████╔╝",
    "╚═╝    ╚═╝     ╚═════╝ ",
)
_MCP = (
    "",
    "███╗   ███╗  ██████╗ ██████╗ ",
    "████╗ ████║ ██╔════╝ ██╔══██╗",
    "██╔████╔██║ ██║      ██████╔╝",
    "██║╚██╔╝██║ ██║      ██╔═══╝ ",
    "██║ ╚═╝ ██║ ╚██████╗ ██║     ",
    "╚═╝     ╚═╝  ╚═════╝ ╚═╝     ",
)
_BANNER_WIDTH = 62
_BAR_WIDTH = 24
_SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
_COLOURS = {"gold": "38;5;220", "green": "32", "yellow": "33", "red": "31", "dim": "2", "bold": "1"}
MARKS = {"ok": ("✓", "green"), "same": ("•", "dim"), "warn": ("!", "yellow"), "error": ("✗", "red")}


def _enable_windows_escapes() -> bool:
    """Ask the Windows console to understand colour codes."""
    if sys.platform != "win32":
        return True
    import ctypes

    kernel = ctypes.windll.kernel32
    handle = kernel.GetStdHandle(-11)
    mode = ctypes.c_uint32()
    if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
        return False
    return bool(kernel.SetConsoleMode(handle, mode.value | 0x0004))


def fancy() -> bool:
    """Whether a person is looking at a terminal that can show all this."""
    if os.environ.get("TERM") == "dumb":
        return False
    try:
        if not sys.stdout.isatty():
            return False
        "█✓⠋".encode(sys.stdout.encoding or "ascii")
        return _enable_windows_escapes()
    except (AttributeError, LookupError, OSError, ValueError):
        return False


def paint(text: str, colour: str) -> str:
    if os.environ.get("NO_COLOR") or not fancy():
        return text
    return f"\x1b[{_COLOURS[colour]}m{text}\x1b[0m"


def mark(kind: str, text: str) -> str:
    """``✓ text`` in a terminal, ``text`` anywhere else."""
    if not fancy():
        return text
    symbol, colour = MARKS[kind]
    return f"{paint(symbol, colour)} {text}"


def print_banner(subtitle: str) -> None:
    if not fancy():
        return
    print()
    if shutil.get_terminal_size().columns >= _BANNER_WIDTH:
        for left, right in zip(_ITU, _MCP, strict=True):
            print(f"  {paint(f'{left:<25}', 'gold')}  {paint(right, 'gold')}")
    else:
        print(f"  {paint('İTÜ', 'gold')} {paint('MCP', 'gold')}")
    print(f"  {paint(f'v{SERVER_VERSION}  {subtitle}', 'dim')}\n")


def bar(done: int, total: int) -> str:
    share = min(1.0, done / total) if total > 0 else 1.0
    filled = round(share * _BAR_WIDTH)
    return f"{paint('█' * filled, 'gold')}{paint('░' * (_BAR_WIDTH - filled), 'dim')} {round(share * 100):>3}%"


class Progress:
    """A bar that counts finished steps, shown only while a step is running.

    ``with progress.step("..."):`` draws the bar with a moving spinner and
    removes the line when the step ends, so normal output is never mixed into
    it. The percentage is finished steps over all steps, nothing is estimated.
    """

    def __init__(self, total: int) -> None:
        self.total = total
        self.done = 0

    def step(self, label: str) -> _Step:
        return _Step(self, label)

    def finish(self) -> None:
        if fancy():
            print(f"\n  {bar(self.done, self.total)}")


class _Step:
    def __init__(self, progress: Progress, label: str) -> None:
        self._progress = progress
        self._label = label
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _draw(self) -> None:
        # A single step has no share to show, only that it is running.
        single = self._progress.total <= 1
        state = "" if single else f"{bar(self._progress.done, self._progress.total)}  "
        # The bar, the spacing and a possible ellipsis have to fit on one line.
        room = max(10, shutil.get_terminal_size().columns - _BAR_WIDTH - 14)
        label = self._label if len(self._label) <= room else self._label[: room - 1] + "…"
        frame = 0
        while True:
            spinner = paint(_SPINNER[frame % len(_SPINNER)], "gold")
            sys.stdout.write(f"\r\x1b[2K  {state}{spinner} {label}")
            sys.stdout.flush()
            frame += 1
            if self._stop.wait(0.1):
                return

    def __enter__(self) -> _Step:
        if fancy():
            self._thread = threading.Thread(target=self._draw, daemon=True)
            self._thread.start()
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None,
    ) -> None:
        if self._thread is not None:
            self._stop.set()
            self._thread.join()
            sys.stdout.write("\r\x1b[2K")
            sys.stdout.flush()
        if kind is None:
            self._progress.done += 1
