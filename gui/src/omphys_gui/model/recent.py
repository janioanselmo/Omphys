"""The model files opened last, the newest first."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path

KEPT = 6
"""How many are remembered."""

_NAME = re.compile(r"^name:[ \t]+([^#\r\n]+)", re.MULTILINE)


def with_file(files: Sequence[Path], file: Path) -> tuple[Path, ...]:
    """Return the list with a file put first, once, and no longer than :data:`KEPT`."""
    first = file.resolve()
    return (first, *(other for other in files if other != first))[:KEPT]


def name_in(file: Path) -> str:
    """Return the name that a model file gives its model, else the name of the file."""
    try:
        found = _NAME.search(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        found = None
    name = found.group(1).strip().strip("'\"") if found else ""
    return name or file.name


def to_text(files: Sequence[Path]) -> str:
    """Return the list as the text kept in the settings."""
    return json.dumps([str(file) for file in files])


def from_text(text: str) -> tuple[Path, ...]:
    """Read the text of the settings; anything else gives an empty list."""
    try:
        files = json.loads(text)
    except ValueError:
        return ()
    if not isinstance(files, list):
        return ()
    return tuple(Path(file) for file in files if isinstance(file, str))[:KEPT]
