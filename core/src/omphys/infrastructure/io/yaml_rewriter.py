"""``DocumentRewriter`` adapter: YAML changed in place with ``ruamel.yaml`` (ADR 0056 §4).

Comments, key order, quotes and indentation stay. ``ruamel.yaml`` writes some things in another
way (a list folded over several lines, the comment after an alias): only the lines that the change
touches are taken from what it writes, the others stay as they were in the file.
"""

from __future__ import annotations

import io
from collections.abc import Callable, MutableMapping
from difflib import SequenceMatcher
from typing import Any

from omphys.application.ports.documents import DocumentError
from omphys.infrastructure.io import anchor_comments

_BOM = "\ufeff"


class RuamelRewriter:
    """Change a YAML text, keeping its comments, layout, line ends and byte order mark."""

    def rewrite(
        self,
        text: str,
        change: Callable[[MutableMapping[str, Any]], object],
        *,
        apart: bool = False,
    ) -> str:
        """Apply ``change`` to the parsed mapping and return the new text.

        With ``apart``, a map that takes keys from another with ``<<`` first has them written in
        it, so that a change of one is not a change of the other.

        Raises
        ------
        DocumentError
            If the text cannot be parsed or is not a mapping.
        """
        from ruamel.yaml.error import YAMLError

        from omphys.infrastructure.io.round_trip import round_trip_yaml, set_apart

        bom = _BOM if text.startswith(_BOM) else ""
        crlf = text.count("\r\n") * 2 > text.count("\n")
        body = text.removeprefix(_BOM).replace("\r\n", "\n")
        whole = body if body.endswith("\n") else body + "\n"
        yaml = round_trip_yaml()
        yaml.explicit_start = any(line.rstrip() == "---" for line in body.splitlines())
        mapping, offset = _indentation(body)
        yaml.indent(mapping=mapping, sequence=offset + 2, offset=offset)

        def written(data: Any) -> str:
            stream = io.StringIO()
            yaml.dump(data, stream)
            return stream.getvalue()

        try:
            notes, _ = anchor_comments.take(whole, round_trip_yaml())
            bare = anchor_comments.without(whole, notes)
            data = yaml.load(bare)
        except YAMLError as error:
            raise DocumentError(f"invalid YAML: {error}", "") from error
        if not isinstance(data, MutableMapping):
            raise DocumentError("expected a mapping", "")
        before = written(data)
        if apart:
            set_apart(data)
        change(data)
        _clear_emptied(data, set())
        after = written(data)
        out = _merged(bare, before, after)
        if not _same(out, after):
            out = after
        out = anchor_comments.put(out, anchor_comments.follow(bare, out, notes))
        if not body.endswith("\n"):
            out = out.removesuffix("\n")
        return bom + (out.replace("\n", "\r\n") if crlf else out)


def _clear_emptied(node: Any, seen: set[int]) -> None:
    """Take the comments out of the emptied maps and lists: ``{}`` after them is not YAML.

    :func:`_merged` keeps those lines.
    """
    if id(node) in seen or not isinstance(node, MutableMapping | list):
        return
    seen.add(id(node))
    if not node and (comments := getattr(node, "ca", None)) is not None:
        comments.comment = None
    for value in list(node.values() if isinstance(node, MutableMapping) else node):
        _clear_emptied(value, seen)


def _same(text: str, other: str) -> bool:
    """Whether two texts are YAML of the same values."""
    from ruamel.yaml.error import YAMLError

    from omphys.infrastructure.io.round_trip import round_trip_yaml

    try:
        one, two = (round_trip_yaml().load(each) for each in (text, other))
    except YAMLError:
        return False
    return bool(one == two) or repr(one) == repr(two)  # .nan differs from itself


def _merged(original: str, before: str, after: str) -> str:
    """Return the original with the lines that differ between two rewrites of it.

    Parameters
    ----------
    original : str
        The text as it was.
    before, after : str
        What the writer makes of it without the change, and with it.
    """
    old, base, new = (each.splitlines() for each in (original, before, after))
    in_old, in_new = _equal_lines(base, old), _equal_lines(base, new)
    in_old[len(base)], in_new[len(base)] = len(old), len(new)
    cuts = []
    for row in range(1, len(base) + 1):
        # Where the texts can be cut before this line: at the line itself or after the one above.
        to_old = in_old.get(row, in_old.get(row - 1, -2) + 1)
        to_new = in_new[row - 1] + 1 if row - 1 in in_new else in_new.get(row, -1)
        if to_old >= 0 and to_new >= 0:
            cuts.append((to_old, row, to_new))
    out: list[str] = []
    at_old = at_base = at_new = 0
    for to_old, to_base, to_new in (*cuts, (len(old), len(base), len(new))):
        mine, theirs = old[at_old:to_old], new[at_new:to_new]
        out += mine if base[at_base:to_base] == theirs else _with_comments(mine, theirs)
        at_old, at_base, at_new = to_old, to_base, to_new
    return "\n".join(out) + "\n"


def _equal_lines(lines: list[str], others: list[str]) -> dict[int, int]:
    """Return the place among ``others`` of each line that is in both."""
    matcher = SequenceMatcher(None, lines, others, autojunk=False)
    return {
        block.a + step: block.b + step
        for block in matcher.get_matching_blocks()
        for step in range(block.size)
    }


def _with_comments(old: list[str], new: list[str]) -> list[str]:
    """Return the new lines, with the comment lines of the old ones that are not of a gone entry.

    Those inside an entry that went, deeper than its key, go with it.
    """
    content = [row for row, line in enumerate(old) if not _is_comment(line)]
    heads = {_head(line) for line in new}
    gone = [_indent(old[row]) for row in content if _head(old[row]) not in heads]
    depth = min(gone, default=1 << 20)
    kept = {line.strip() for line in new if line.strip()}
    last = content[-1] + 1 if content else 0
    out = list(new)
    for row, line in enumerate(old):
        if not _is_comment(line) or line.strip() in kept or _indent(line) > depth:
            continue
        if line.strip() or (row >= last and (not new or new[-1].strip())):
            out.append(line)
    return out


def _is_comment(line: str) -> bool:
    """Whether a line has no YAML: it is blank or a comment."""
    return not line.strip() or line.lstrip().startswith("#")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _head(line: str) -> str:
    """Return a line up to the end of its key, indentation included."""
    key, colon, _ = line.partition(":")
    return key + colon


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
