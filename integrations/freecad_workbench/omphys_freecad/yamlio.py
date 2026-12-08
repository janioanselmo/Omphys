"""Write the model file as YAML with the standard library alone.

FreeCAD's Python may lack PyYAML, and the add-on must not depend on more than
FreeCAD ships. The model is plain data (mappings, lists, text, numbers and
booleans), so a small block-style writer is enough. Every text value is
written in double quotes with JSON escapes, which YAML reads the same way, so
nothing is ever mistaken for a number, a boolean or a null (``on``, ``1e3``).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

_PLAIN_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
# Words YAML 1.1 (PyYAML) reads as booleans or null: always quote them as keys.
_RESERVED = frozenset(
    {"y", "n", "yes", "no", "true", "false", "on", "off", "null"},
)


def _key(key: object) -> str:
    text = str(key)
    if _PLAIN_KEY.match(text) and text.lower() not in _RESERVED:
        return text
    return json.dumps(text)


def _scalar(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            msg = f"cannot write {value!r} to the model file"
            raise ValueError(msg)
        text = repr(value)
        mantissa, e, exponent = text.partition("e")
        # YAML 1.1 (PyYAML) reads 1e-09 as text: it needs a dot in the mantissa.
        return f"{mantissa}.0e{exponent}" if e and "." not in mantissa else text
    if isinstance(value, str):
        return json.dumps(value)
    msg = f"cannot write {type(value).__name__} to the model file"
    raise TypeError(msg)


def _is_collection(value: object) -> bool:
    return isinstance(value, Mapping) or (
        isinstance(value, Sequence) and not isinstance(value, str)
    )


def _lines(value: Any, indent: int) -> list[str]:
    pad = " " * indent
    if isinstance(value, Mapping):
        if not value:
            return [pad + "{}"]
        lines = []
        for key, item in value.items():
            if _is_collection(item) and item:
                lines.append(f"{pad}{_key(key)}:")
                lines.extend(_lines(item, indent + 2))
            else:
                empty = "{}" if isinstance(item, Mapping) else "[]"
                text = empty if _is_collection(item) else _scalar(item)
                lines.append(f"{pad}{_key(key)}: {text}")
        return lines
    if isinstance(value, Sequence) and not isinstance(value, str):
        if not value:
            return [pad + "[]"]
        lines = []
        for item in value:
            if _is_collection(item) and item:
                inner = _lines(item, indent + 2)
                lines.append(f"{pad}- {inner[0].lstrip()}")
                lines.extend(inner[1:])
            else:
                empty = "{}" if isinstance(item, Mapping) else "[]"
                lines.append(f"{pad}- {empty if _is_collection(item) else _scalar(item)}")
        return lines
    return [pad + _scalar(value)]


def dump_yaml(data: Mapping[str, Any], header: str = "") -> str:
    """Write a mapping as a YAML document.

    Parameters
    ----------
    data : Mapping
        Plain data: mappings, lists, text, numbers, booleans and ``None``.
    header : str, optional
        Comment lines put at the top of the file (without the ``#``).

    Returns
    -------
    str
        The YAML text, ending with a newline.

    Raises
    ------
    TypeError
        If the data holds anything else.

    Examples
    --------
    >>> print(dump_yaml({"name": "slab", "regions": ["a", "b"]}), end="")
    name: "slab"
    regions:
      - "a"
      - "b"
    """
    comments = [f"# {line}".rstrip() for line in header.splitlines()]
    return "\n".join([*comments, *_lines(data, 0)]) + "\n"
