"""Every help text of the command line is printed whole: Typer reads ``[name]`` as Rich markup."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest
import typer.main
from rich.markup import render
from typer.testing import CliRunner

from omphys.interfaces.cli.main import app


def _texts(command: Any, path: str) -> Iterator[tuple[str, str]]:
    if command.help:
        yield path, command.help
    for param in command.params:
        if getattr(param, "help", None):
            yield f"{path} {param.name}", param.help
    for name, sub in getattr(command, "commands", {}).items():
        yield from _texts(sub, f"{path} {name}")


def test_no_help_text_loses_a_word_in_brackets() -> None:
    texts = list(_texts(typer.main.get_command(app), "omphys"))
    assert len(texts) > 50
    lost = [where for where, text in texts if render(text).plain != text.replace("\\[", "[")]
    assert not lost, f"write \\[ in the help of {lost}"


@pytest.mark.parametrize(("command", "extra"), [("fluid", "fluids"), ("uq", "uq")])
def test_help_names_the_extra_to_install(command: str, extra: str) -> None:
    shown = CliRunner().invoke(app, [command, "--help"]).output
    shown = re.sub(r"\x1b\[[0-9;]*m", "", shown)  # GitHub's runners get colours
    assert f'pip install "omphys[{extra}]"' in " ".join(shown.replace("│", " ").split())
