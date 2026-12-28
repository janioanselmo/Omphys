"""The model files opened last, the newest first.

The name of each model is kept with its file, so that the start page reads no file to show them:
one in a network drive that is off would hold the window for as long as Windows waits for it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

KEPT = 6
"""How many are remembered."""

_NAME = re.compile(r"^name:[ \t]+([^#\r\n]+)", re.MULTILINE)


class Recent(NamedTuple):
    """A model file opened before.

    Parameters
    ----------
    file : Path
        Where it was.
    name : str
        The name of its model then.
    """

    file: Path
    name: str


def with_file(files: Sequence[Recent], file: Path) -> tuple[Recent, ...]:
    """Return the list with a file, just opened or saved, put first and once.

    It is no longer than :data:`KEPT`.
    """
    first = Recent(file.resolve(), name_in(file))
    return (first, *(other for other in files if other.file != first.file))[:KEPT]


def name_in(file: Path) -> str:
    """Return the name that a model file gives its model, else the name of the file."""
    try:
        found = _NAME.search(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        found = None
    name = found.group(1).strip().strip("'\"") if found else ""
    return name or file.name


def to_text(files: Sequence[Recent]) -> str:
    """Return the list as the text kept in the settings."""
    return json.dumps([[str(file), name] for file, name in files])


def from_text(text: str) -> tuple[Recent, ...]:
    """Read the text of the settings; anything else gives an empty list."""
    try:
        files = json.loads(text)
        return tuple(Recent(Path(file), str(name)) for file, name in files)[:KEPT]
    except (ValueError, TypeError):
        return ()
