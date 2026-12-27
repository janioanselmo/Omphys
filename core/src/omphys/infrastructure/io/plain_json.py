"""The one rule for the values of the JSON Omphys writes: run records and progress lines.

JSON has no ``Infinity`` and no ``NaN``. Python writes them all the same, and then strict
readers (JavaScript, ``jq``, most other languages) refuse the whole file. They become
``null``: the entry stays and says that there is no number. Paths and other objects become
text, tuples and sets lists, and numpy scalars numbers.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from pathlib import PurePath
from typing import Any


def plain(value: Any) -> Any:
    """Return ``value`` with only what ``json.dumps(allow_nan=False)`` accepts."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [plain(v) for v in value]
    if isinstance(value, PurePath):
        return str(value)
    try:  # numpy scalars and the like
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    return plain(int(number) if number.is_integer() else number)


def json_text(value: Any, *, indent: int | None = None) -> str:
    """Return ``value`` as standard JSON: indented, or on one line without spaces."""
    separators = (",", ":") if indent is None else None
    return json.dumps(plain(value), allow_nan=False, indent=indent, separators=separators)
