"""Banner and progress of the interactive commands: only for a real terminal."""

from __future__ import annotations

import pytest

from ninova_mcp import cli_style


@pytest.fixture
def terminal(monkeypatch):
    monkeypatch.setattr(cli_style, "fancy", lambda: True)
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("COLUMNS", "100")


def test_nothing_is_drawn_outside_a_terminal(capsys):
    cli_style.print_banner("Kurulum")
    progress = cli_style.Progress(2)
    with progress.step("bir"):
        pass
    progress.finish()
    assert capsys.readouterr().out == ""
    assert cli_style.mark("ok", "metin") == "metin"
    assert progress.done == 1


def test_percentage_counts_finished_steps(terminal, capsys):
    progress = cli_style.Progress(4)
    with progress.step("giriş"):
        pass
    assert "  0%" in capsys.readouterr().out
    with progress.step("Cursor"):
        pass
    progress.finish()
    text = capsys.readouterr().out
    assert " 25%" in text and "Cursor" in text
    assert text.rstrip().endswith(" 50%")
    assert cli_style.bar(0, 0).endswith("100%")


def test_dots_sit_on_their_letters():
    dots, letters = cli_style._ITU[0], cli_style._ITU[1]
    columns = [i for i, char in enumerate(dots) if char == "▀"]
    assert len(columns) == 6 and all(letters[i] == "█" for i in columns)


def test_a_failed_step_is_not_counted(terminal):
    progress = cli_style.Progress(1)
    with pytest.raises(RuntimeError), progress.step("x"):
        raise RuntimeError
    assert progress.done == 0


def test_banner_fits_the_terminal_and_has_no_colour_codes(terminal, capsys, monkeypatch):
    cli_style.print_banner("Kurulum")
    text = capsys.readouterr().out
    assert "█" in text and "\x1b" not in text
    assert max(map(len, text.splitlines())) <= cli_style._BANNER_WIDTH
    monkeypatch.setenv("COLUMNS", "40")
    cli_style.print_banner("Kurulum")
    assert "İTÜ MCP" in capsys.readouterr().out
