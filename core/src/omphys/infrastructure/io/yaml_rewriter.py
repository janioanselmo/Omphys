"""``DocumentRewriter`` adapter: YAML changed in place with ``ruamel.yaml`` (ADR 0056 §4).

Comments, key order, quotes and indentation stay. One known change: a flow list folded over
several lines is written on one line (same YAML), as in the GUI (ADR 0036).
"""

from __future__ import annotations

import io
from collections.abc import Callable, MutableMapping
from typing import Any

from omphys.application.ports.documents import DocumentError

_BOM = "\ufeff"


class RuamelRewriter:
    """Change a YAML text, keeping its comments, layout, line ends and byte order mark."""

    def rewrite(self, text: str, change: Callable[[MutableMapping[str, Any]], object]) -> str:
        """Apply ``change`` to the parsed mapping and return the new text.

        Raises
        ------
        DocumentError
            If the text cannot be parsed or is not a mapping.
        """
        from ruamel.yaml import YAML
        from ruamel.yaml.error import YAMLError

        bom = _BOM if text.startswith(_BOM) else ""
        crlf = text.count("\r\n") * 2 > text.count("\n")
        body = text.removeprefix(_BOM).replace("\r\n", "\n")
        yaml = YAML(typ="rt")
        yaml.preserve_quotes = True
        yaml.width = 1 << 20  # never fold a long line
        yaml.brace_single_entry_mapping_in_flow_sequence = True
        yaml.explicit_start = any(line.rstrip() == "---" for line in body.splitlines())
        mapping, offset = _indentation(body)
        yaml.indent(mapping=mapping, sequence=offset + 2, offset=offset)
        try:
            data = yaml.load(body)
        except YAMLError as error:
            raise DocumentError(f"invalid YAML: {error}", "") from error
        if not isinstance(data, MutableMapping):
            raise DocumentError("expected a mapping", "")
        change(data)
        stream = io.StringIO()
        yaml.dump(data, stream)
        out = stream.getvalue()
        if not body.endswith("\n"):
            out = out.removesuffix("\n")
        return bom + (out.replace("\n", "\r\n") if crlf else out)


def _indentation(text: str) -> tuple[int, int]:
    """Indentation of the first nested map, and of the first list under a key."""
    mapping: int | None = None
    offset: int | None = None
    previous, opens = 0, False
    for line in text.splitlines():
        content = line.lstrip(" ")
        if not content or content.startswith("#"):
            continue
        indent = len(line) - len(content)
        if opens and content.startswith("- "):
            offset = indent - previous if offset is None else offset
        elif opens and indent > previous and mapping is None:
            mapping = indent - previous
        opens = content.split(" #")[0].rstrip().endswith(":")
        previous = indent
    mapping = mapping or 2
    return mapping, mapping if offset is None else max(offset, 0)
