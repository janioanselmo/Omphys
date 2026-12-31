"""The comments at the end of a line that names an anchor (``&name``) or an alias (``*name``).

``ruamel.yaml`` moves them when it writes a text again, and loses some: the ones after an alias
in a list. So they are taken from the text before it is read (:func:`take`), and put back at the
end of the same lines in the text that is written (:func:`follow`, :func:`put`).

The reader is the caller's. The GUI uses this module through :mod:`omphys.interfaces.yaml_text`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from difflib import SequenceMatcher
from typing import Any

Notes = dict[int, str]
"""Comment of each line, by its index from 0, with the blanks before the ``#``."""

_MAYBE = re.compile(r"(?:^|[\s\[{,])[&*][^\s\[\]{},]", re.MULTILINE)
_COMMENT = re.compile(r"[ \t]+#[^\r\n]*")
_MARK = re.compile(r"(?:^|(?<=\s))[&*]([^\s\[\]{},]+)$")
"""An anchor or an alias at the end of a line."""


def take(text: str, yaml: Any) -> tuple[Notes, frozenset[str]]:
    """Find the comments after anchors and aliases, and the names of the anchors.

    Raises
    ------
    YAMLError
        If the text cannot be read.
    """
    from ruamel.yaml.tokens import AliasToken, AnchorToken, TagToken

    if not _MAYBE.search(text):
        return {}, frozenset()
    notes: Notes = {}
    anchors: set[str] = set()
    marked = False
    for token in yaml.scan(text):
        if isinstance(token, AnchorToken):
            anchors.add(token.value)
        elif not (isinstance(token, AliasToken) or (marked and isinstance(token, TagToken))):
            marked = False
            continue
        marked = True
        found = _COMMENT.match(text, token.end_mark.index)
        if found:
            notes[token.end_mark.line] = found.group()
    return notes, frozenset(anchors)


def without(text: str, notes: Mapping[int, str]) -> str:
    """Return the text without those comments, line by line the same."""
    lines = text.split("\n")
    for row, note in notes.items():
        end = "\r" if lines[row].endswith("\r") else ""
        lines[row] = lines[row].removesuffix("\r").removesuffix(note) + end
    return "\n".join(lines)


def put(text: str, notes: Mapping[int, str]) -> str:
    """Write the comments at the end of their lines."""
    lines = text.split("\n")
    for row, note in notes.items():
        lines[row] += note
    return "\n".join(lines)


def follow(before: str, after: str, notes: Mapping[int, str]) -> Notes:
    """Find in a text written again the lines that had the comments.

    A line that changed is known by what comes before its anchor or alias (``name:``) or, when
    that changed, by the anchor or alias itself; the comment of a line that is gone goes with it.
    """
    old = [_plain(line) for line in before.split("\n")]
    new = [_plain(line) for line in after.split("\n")]
    found: Notes = {}
    left: list[tuple[int, range]] = []
    changed: list[int] = []
    for kind, i, i_end, j, j_end in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if kind == "equal":
            found |= {j + row - i: notes[row] for row in range(i, i_end) if row in notes}
        else:
            left += [(row, range(j, j_end)) for row in range(i, i_end) if row in notes]
            changed += range(j, j_end)
    unknown: list[tuple[int, range, str]] = []
    for row, places in left:
        if mark := _MARK.search(old[row]):
            head = old[row][: mark.start()].rstrip()
            same = [p for p in changed if head.endswith(":") and _starts(new[p], head)]
            if len(same) == 1 and same[0] not in found:
                found[same[0]] = notes[row]
            else:
                unknown.append((row, places, mark.group()))
    for row, places, name in unknown:
        same = [p for p in places if new[p].endswith(name) and p not in found]
        if len(same) == 1:
            found[same[0]] = notes[row]
    return found


def cut_lines(text: str, notes: Mapping[int, str], gone: Iterable[int]) -> tuple[str, Notes]:
    """Return the text and the comments without some lines."""
    dropped = set(gone)
    kept = [row for row in range(text.count("\n") + 1) if row not in dropped]
    lines = text.split("\n")
    place = {row: number for number, row in enumerate(kept)}
    return (
        "\n".join(lines[row] for row in kept),
        {place[row]: note for row, note in notes.items() if row in place},
    )


def _plain(line: str) -> str:
    """Return a line without its indentation, an alias at its end written as its anchor.

    When the entry with the anchor goes, the first alias is written with it and its content.
    """
    return _MARK.sub(r"&\1", line.strip())


def _starts(line: str, head: str) -> bool:
    return line == head or line.startswith(head + " ")
