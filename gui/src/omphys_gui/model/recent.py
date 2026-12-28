"""The model files opened last, the newest first."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

KEPT = 6
"""How many are remembered."""


def with_file(files: Sequence[Path], file: Path) -> tuple[Path, ...]:
    """Return the list with a file put first, once, and no longer than :data:`KEPT`."""
    first = file.resolve()
    return (first, *(other for other in files if other != first))[:KEPT]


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
