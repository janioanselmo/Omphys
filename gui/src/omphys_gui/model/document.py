"""The model being edited: YAML text kept round-trip, so comments and order survive.

The text is the truth. Reading it gives a tree of ruamel.yaml maps and lists (``data``);
an edit made through a form changes that tree and writes the text again, keeping the
comments, the order of the keys and the indentation the file already had (ADR 0036 §2,
answer 5: ``ruamel.yaml``). Saving a model nobody edited writes its text byte for byte.
One known change on a rewrite: a flow list the file had folded over two lines is written on
one line (same YAML). The comments after an anchor or an alias, which ruamel.yaml moves, are kept
by :mod:`omphys.interfaces.yaml_text`.
"""

from __future__ import annotations

import contextlib
import copy
import io
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError
from ruamel.yaml.nodes import MappingNode, ScalarNode, SequenceNode
from ruamel.yaml.tokens import CommentToken

from omphys.interfaces import yaml_text
from omphys_gui.model.language import tr
from omphys_gui.model.safe_write import write_whole

KeyPath = tuple[str | int, ...]
"""Where a value is in the model: keys of maps and indices of lists, as ``Problem.location``."""


NEW_MODEL = """\
schema_version: 2
name: untitled
description: ''

geometry:
  space: 3d
  regions: []
  boundaries: []

mesh:
  level: normal

materials: {}

physics: {}

studies: {}
"""
"""The text of File > New: the sections every model has, to be filled in."""

_HEAD = re.compile(r"(?:[&!]\S*\s+)+")
"""The anchor and the tag before a value."""

_COMMENT = re.compile(r"(?:^|\s)#")

MERGE = "<<"
"""The key that takes the entries of another map, written once with an anchor (``&name``)."""

_MERGED = re.compile(r"(?:^|[\s{,])<<['\"]?\s*:")

_COMMENT_PLACE = re.compile(r"line: (\d+), col: (\d+)")
"""Of a comment, in an error of ``ruamel.yaml``, counted from 0."""

_KEY_END = re.compile(r"(?:\s+[&!]\S+)*(?:\s+#.*)?\s*$")
"""What may come after the key of a block: an anchor, a tag, a comment."""


@dataclass(frozen=True, slots=True)
class SyntaxProblem:
    """The YAML text cannot be read.

    Parameters
    ----------
    message : str
        What the YAML reader said.
    line : int or None
        1-based line, when known.
    column : int or None
        1-based column, when known.
    only_forms : bool
        The text is right, and the check may pass: only the forms cannot take it.
    """

    message: str
    line: int | None = None
    column: int | None = None
    only_forms: bool = False


class DocumentError(Exception):
    """An edit that the document cannot make (e.g. a key path through a scalar)."""


@dataclass(frozen=True, slots=True)
class _Style:
    mapping: int = 2
    sequence: int = 4
    offset: int = 2


@dataclass(frozen=True, slots=True)
class ScalarEdit:
    """A change of one name or text of a model, for :meth:`ModelDocument.edit_scalars`.

    Parameters
    ----------
    path : KeyPath
        Where it is.
    change : callable
        Gives the new text from the one of the file, quotes and line breaks included.
    key : bool, optional
        Change the key of the entry, not its value.
    """

    path: KeyPath
    change: Callable[[str], str]
    key: bool = False


def _same_file(one: Path, other: Path) -> bool:
    """Whether two paths are of the same file, however each is written."""
    try:
        return one.samefile(other)
    except OSError:  # one of them does not exist
        return one.resolve() == other.resolve()


@lru_cache(maxsize=4)
def _earlier(text: str) -> bool:
    """Whether a text is of an earlier version of the format."""
    from omphys.interfaces.api import earlier_version

    return earlier_version(text)


class ModelDocument:
    r"""A model file being edited.

    Parameters
    ----------
    text : str, optional
        The YAML text; :data:`NEW_MODEL` by default.
    path : Path or None, optional
        The file it was read from, or ``None`` for a model not saved yet.

    Examples
    --------
    >>> document = ModelDocument("name: plate  # the plate\\nmesh: {max_size: 1 mm}\\n")
    >>> document.value(("mesh", "max_size"))
    '1 mm'
    >>> document.set_value(("mesh", "max_size"), "2 mm")
    >>> print(document.text, end="")
    name: plate  # the plate
    mesh: {max_size: 2 mm}
    """

    def __init__(self, text: str = NEW_MODEL, path: Path | None = None) -> None:
        self.path = path
        self._saved_text = text if path is not None else ""
        self._offered = NEW_MODEL
        self._held = ""
        self._text = ""
        self._data: Any = None
        self._problem: SyntaxProblem | None = None
        self._style = _Style()
        self._bare = ""
        self._notes: yaml_text.Notes = {}
        self._anchors: frozenset[str] = frozenset()
        self.set_text(text)

    # ------------------------------------------------------------------ files
    @classmethod
    def new(cls, space: str = "3d") -> ModelDocument:
        """Return an empty model in a space: ``2d``, ``2d_axisymmetric`` or ``3d``."""
        return cls.starting_from(NEW_MODEL.replace("space: 3d", f"space: {space}"))

    @classmethod
    def starting_from(cls, text: str) -> ModelDocument:
        """Return a new model, without a file, that has a text to begin with."""
        document = cls(text)
        document._offered = document.text
        return document

    @classmethod
    def open(cls, path: str | Path) -> ModelDocument:
        """Read a model file (UTF-8).

        Raises
        ------
        OSError
            If the file cannot be read.
        """
        file = Path(path)
        with file.open(encoding="utf-8", newline="") as stream:  # keep the file's line ends
            return cls(stream.read(), file)

    @classmethod
    def recovered(cls, text: str, path: Path | None, saved_text: str) -> ModelDocument:
        """Return a model as it was before a crash: changed, and not saved.

        Parameters
        ----------
        text : str
            Its text.
        path : Path or None
            Its file, which is not read nor written here.
        saved_text : str
            What the file has now.
        """
        document = cls(text, path)
        document._saved_text = saved_text if path is not None else ""
        return document

    def save(self, path: str | Path | None = None) -> Path:
        """Write the text to ``path``, or to the file it came from: whole, or not at all.

        Returns
        -------
        Path
            The file written; it becomes the document's file.

        Raises
        ------
        DocumentError
            If the document has no file and no ``path`` is given, or a file cannot hold the text.
        OSError
            If the file cannot be written; it is as it was.
        """
        target = Path(path) if path is not None else self.path
        if target is None:
            raise DocumentError(tr("the model has no file yet: choose where to save it"))
        try:
            content = self._text.encode("utf-8")
        except UnicodeEncodeError as error:
            line = self._text.count("\n", 0, error.start) + 1
            raise DocumentError(
                tr("line {0} has half of a character, which a file cannot have: remove it").format(
                    line
                )
            ) from error
        if self.path is not None and _same_file(target, self.path):
            backup = self.backup
            if backup is not None and not backup.exists():
                write_whole(backup, self._saved_text.encode("utf-8"))
        write_whole(target, content)
        self.path = target
        self._saved_text = self._text
        return target

    @property
    def backup(self) -> Path | None:
        """Where saving keeps the file of an earlier version as it was; ``None`` without one.

        ``<name>.bak``, or ``<name>.2.bak`` and so on when another text has that name. It is told
        by the two texts, so a model recovered after a crash, or one that Undo took back and Redo
        brought again, has its copy too.
        """
        if self.path is None or not _earlier(self._saved_text) or _earlier(self._text):
            return None
        kept = self._saved_text.encode("utf-8")
        place, number = self.path.with_name(f"{self.path.name}.bak"), 1
        while place.exists() and not (place.is_file() and place.read_bytes() == kept):
            number += 1
            place = self.path.with_name(f"{self.path.name}.{number}.bak")
        return place

    def update(self) -> tuple[str, ...] | None:
        """Bring a model of an earlier version of Omphys to the present format (ADR 0091).

        The results stay the same. Its file changes only when the model is saved, and is then
        kept at :attr:`backup`.

        Returns
        -------
        tuple of str or None
            What was written in another way, in English, perhaps nothing but the version; ``None``
            for a model of this version, or one that cannot be brought: :attr:`held` or its check
            then tells why.
        """
        from omphys.interfaces.api import migrate_text

        report = migrate_text(self._text)
        self._held = report.problems[0].message if report.needed and not report.ok else ""
        if not report.ok or not report.needed:
            return None
        self.set_text(report.after)
        return tuple(note for result in report.results for note in result.notes)

    @property
    def held(self) -> str:
        """Why :meth:`update` left the model in the format of its version, in English."""
        return self._held

    @property
    def modified(self) -> bool:
        """Whether the text differs from the file (always, for a model never saved)."""
        return self.path is None or self._text != self._saved_text

    @property
    def saved_text(self) -> str:
        """The text its file had when it was last read or saved; empty without a file."""
        return self._saved_text

    @property
    def untouched(self) -> bool:
        """Whether nothing of the user would be lost: a new model still as it was offered."""
        return self.path is None and self._text == self._offered

    @property
    def base_folder(self) -> Path:
        """The folder of the model file, where relative paths and materials are looked up."""
        return self.path.parent if self.path is not None else Path.cwd()

    @property
    def title(self) -> str:
        """The model's ``name``, else the file name, else ``untitled``."""
        name = self.value(("name",)) if self._data is not None else None
        if isinstance(name, str) and name:
            return name
        return self.path.name if self.path is not None else "untitled"

    # ------------------------------------------------------------------ text
    @property
    def text(self) -> str:
        """The YAML text, as it will be saved."""
        return self._text

    @property
    def data(self) -> Any:
        """The text read as maps and lists (ruamel.yaml), or ``None`` if it cannot be read."""
        return self._data

    @property
    def syntax_problem(self) -> SyntaxProblem | None:
        """Why the text cannot be read, or ``None`` when it can."""
        return self._problem

    def comments_at_risk(self) -> tuple[int, ...]:
        """Return the lines (from 1) whose comment an edit through a form may move or lose.

        ``ruamel.yaml`` has no place for some: those inside a list between brackets written over
        several lines, for instance.
        """
        if self._data is None or "#" not in self._text:
            return ()
        copied = ModelDocument(self._text)
        try:
            copied._write()
        except DocumentError:
            return ()  # an edit is refused, and moves nothing
        kept = {"".join(line.split()) for line in copied.text.splitlines()}
        return tuple(
            number
            for number, line in enumerate(self._text.splitlines(), start=1)
            if _COMMENT.search(line) and "".join(line.split()) not in kept
        )

    def set_text(self, text: str) -> None:
        """Replace the whole text (the YAML tab); a text that cannot be read is kept as is."""
        self._text = text
        found = read_yaml(text, self._take)
        if isinstance(found, SyntaxProblem):
            self._data = None
            self._problem = found
            return
        self._data, self._style = found
        self._problem = None

    def _take(self, text: str) -> tuple[Any, _Style]:
        notes, self._anchors = yaml_text.take(text, _yaml())
        self._bare, self._notes = text, {}
        return self._set_notes(text, notes) if notes else _load(text)

    def _set_notes(self, text: str, notes: yaml_text.Notes) -> tuple[Any, _Style]:
        """Set apart the comments that keep their place in a rewrite; return the data to edit.

        The others are left to ruamel.yaml.
        """
        kept = notes
        for _ in range(2):  # again when some are not kept
            bare = yaml_text.without(text, kept)
            data, style = _load(bare)
            written = _dump(data, style, self._anchors)
            placed = {
                row: place
                for row, note in kept.items()
                if (place := yaml_text.follow(bare, written, {row: note}))
            }
            if len(placed) == len(kept):
                break
            kept = {row: kept[row] for row in placed}
        self._bare = written
        self._notes = {row: note for place in placed.values() for row, note in place.items()}
        if _load(yaml_text.put(written, self._notes))[0] != data:
            # Never seen; the text is worth more than the place of its comments.
            self._notes = {}
            return _load(text)
        return data, style

    # ------------------------------------------------------------------ values
    def value(self, path: KeyPath, default: Any = None) -> Any:
        """Return the value at ``path``, or ``default`` when there is none."""
        node: Any = self._data
        for key in path:
            node = _child(node, key)
            if node is _MISSING:
                return default
        return node

    def line_of(self, path: KeyPath) -> int | None:
        """Return the line (from 1) of the text where ``path`` is, or its deepest part there."""
        if not path or self._data is None:
            return None
        found = read_yaml(self._text, _load)  # an edit leaves the lines of the data out of date
        if isinstance(found, SyntaxProblem):
            return None
        node = found[0]
        line = None
        for key in path:
            inside = _child(node, key)
            if inside is _MISSING:
                break
            where = node.lc.item(key) if isinstance(key, int) else node.lc.key(key)
            line = where[0] + 1
            node = inside
        return line

    def set_value(self, path: KeyPath, value: Any) -> None:
        """Set the value at ``path``, creating the maps on the way, and write the text again.

        Raises
        ------
        DocumentError
            If the text cannot be read, the path is empty or goes through a value
            that is not a map or a list.
        """
        filled = self._take_after_empty(path)
        parent, key = self._parent(path, create=True)
        if isinstance(parent, list):
            if not isinstance(key, int) or not -len(parent) <= key <= len(parent):
                raise DocumentError(
                    tr("no item {0!r} in the list at {1}").format(key, _dotted(path[:-1]))
                )
            if key == len(parent):
                blank = _take_trailing_lines(parent)
                parent.append(value)
                _give_trailing_lines(parent, key, blank)
            else:
                parent[key] = value
        elif key not in parent:
            blank = _take_trailing_lines(parent)
            parent[key] = value
            _give_trailing_lines(parent, key, blank)
        else:
            blank = None
            if _block(value) and not _block(parent[key]):  # {} becomes a block: lines go after it
                blank = _split_comment(parent, key)
            parent[key] = value
            _give_trailing_lines(parent, key, blank)
        if filled is not None:
            _give_trailing_lines(*filled)
        self._write()

    def _take_after_empty(self, path: KeyPath) -> tuple[Any, str | int, CommentToken] | None:
        """Detach the lines after the ``{}`` or ``[]`` that a value goes into: they go after it."""
        for depth in range(len(path) - 1, 0, -1):
            node = self.value(path[:depth], _MISSING)
            if node is _MISSING:
                continue
            if not isinstance(node, CommentedMap | CommentedSeq) or len(node) > 0:
                return None
            holder, key = self._parent(path[:depth], create=False)
            lines = _split_comment(holder, key)
            return None if lines is None else (holder, key, lines)
        return None

    def remove(self, path: KeyPath) -> None:
        """Remove the value at ``path`` (nothing happens if there is none).

        The comment at the end of its line goes with it; those above it and after it stay.

        Raises
        ------
        DocumentError
            If the text cannot be read, the path is empty or the value is written in another
            entry (``<<``).
        """
        if self.value(path, _MISSING) is _MISSING:
            return
        parent, key = self._parent(path, create=False)
        self._check_own(parent, path)
        if _block(parent) and ("#" in self._text or len(parent) == 1) and self._cut_lines(path):
            holder = self.value(path[:-1])
            if not holder and isinstance(holder, CommentedMap | CommentedSeq):
                holder.fa.set_block_style()  # what comes in later goes in lines of its own
            return
        self._forget_notes(path)
        parent, key = self._parent(path, create=False)
        last = _block(parent) and len(parent) > 1 and key in (_last_key(parent), -1)
        after = _take_trailing_lines(parent) if last else None
        _delete(parent, key)
        if after is not None:
            _give_trailing_lines(parent, _last_key(parent), after)
        self._write()

    def rename(self, path: KeyPath, name: str) -> None:
        """Give a map's key another name, in the same place and with its comments.

        Raises
        ------
        DocumentError
            If there is nothing at ``path``, it is not in a map, it is written in another entry
            (``<<``), or the name is taken.
        """
        parent, place = self._entry(path)
        old = path[-1]
        if not isinstance(parent, CommentedMap):
            raise DocumentError(tr("{0} is not a name").format(_dotted(path)))
        if name == old:
            return
        if name in parent:
            raise DocumentError(tr("there is {0} already").format(_dotted((*path[:-1], name))))
        self._check_own(parent, path)
        if _merges(parent):  # ruamel.yaml would take the entry to another place
            self.edit_scalars([ScalarEdit(path, lambda _: _key_text(name), key=True)])
            return
        value, comment = parent[old], parent.ca.items.pop(old, None)
        _delete(parent, old)
        parent.insert(place, name, value)
        if comment is not None:
            parent.ca.items[name] = comment
        self._write()

    def edit_scalars(self, edits: Iterable[ScalarEdit]) -> None:
        """Change names or texts where they are written; the rest of the text stays as it is.

        A value with an anchor is changed once, for all its aliases.

        Raises
        ------
        DocumentError
            If the text cannot be read or one of the places is not in it.
        """
        root = _yaml().compose(self._text) if self._data is not None else None
        pieces: dict[int, tuple[int, str]] = {}
        for edit in edits:
            node = _node_at(root, edit.path, key=edit.key)
            if node is None:
                raise DocumentError(tr("nothing at {0}").format(_dotted(edit.path)))
            end = node.end_mark.index
            head = _HEAD.match(self._text, node.start_mark.index, end)
            start = node.start_mark.index if head is None else head.end()
            if node.style in ("|", ">"):  # the text starts on the next line
                start = self._text.index("\n", start, end) + 1
            pieces[start] = (end, edit.change(self._text[start:end]))
        text = self._text
        for start, (end, new) in sorted(pieces.items(), reverse=True):
            text = text[:start] + new + text[end:]
        self.set_text(text)

    def move(self, path: KeyPath, offset: int) -> bool:
        """Move a map's key or a list's item among its siblings, with its comments.

        In a block, whole lines of the text move: the entry's own and the comment lines right
        above it (those above the first entry stay, they speak of the block).

        Parameters
        ----------
        path : KeyPath
            The entry.
        offset : int
            How many places down (negative: up).

        Returns
        -------
        bool
            Whether it moved (not past an end).

        Raises
        ------
        DocumentError
            If there is nothing at ``path``.
        """
        parent, place = self._entry(path)
        keys = list(parent) if isinstance(parent, Mapping) else list(range(len(parent)))
        target = place + offset
        if offset == 0 or not 0 <= target < len(keys):
            return False
        order = list(range(len(keys)))
        order.insert(target, order.pop(place))
        spans = list(self._spans(parent).values())
        if len(spans) == len(keys) and not _merges(parent):
            lines = self._text.splitlines(keepends=True)
            if not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            blocks = [lines[start:end] for start, end in spans]
            begin, stop = spans[0][0], spans[-1][1]
            moved = [line for i in order for line in blocks[i]]
            if self._take_text("".join((*lines[:begin], *moved, *lines[stop:]))):
                return True
            parent, _ = self._entry(path)  # an anchor went below its alias
        if isinstance(parent, CommentedMap):
            for i in order:
                parent.move_to_end(keys[i])
            self._write()
        else:
            parent.insert(target, parent.pop(place))
            self._write()
        return True

    def cut(self, path: KeyPath) -> None:
        """Remove a map's key or a list's item and leave every other line as it is.

        The comment at the end of its line goes with it; those above it stay.

        Raises
        ------
        DocumentError
            If there is nothing at ``path``.
        """
        parent, _ = self._entry(path)
        self._check_own(parent, path)
        if self._cut_lines(path):
            return
        self._forget_notes(path)
        parent, key = self._parent(path, create=False)
        _delete(parent, key)  # in flow style too
        self._write()
        self.set_text(self._text)

    def _cut_lines(self, path: KeyPath) -> bool:
        """Take the lines of an entry out of the text; say whether it could be done."""
        parent, place = self._entry(path)
        spans = self._spans(parent)
        key = path[-1] if isinstance(parent, CommentedMap) else place
        if key not in spans:
            return False
        start, end = spans[key]
        lines = self._text.splitlines(keepends=True)
        while lines[start].lstrip().startswith("#") or not lines[start].strip():
            start += 1
        if len(spans) == 1 and not self._empty_block(lines, path):
            # A block cannot be empty, and no key holds this one: it is in a list, or the model.
            column = _entry_column(lines[start], parent, key)
            empty = "{}" if isinstance(parent, CommentedMap) else "[]"
            lines[start:end] = [f"{lines[start][:column]}{empty}\n"]
            start = end = start + 1
        elif len(spans) > 1 and (dashes := _dashes(lines[start], parent, key)):
            following = lines[end] if end < len(lines) else ""
            if following[: len(dashes)].strip() or not following[len(dashes) :].strip(" #\n"):
                return False
            if following[len(dashes)] in " #":  # a comment comes first
                lines[start:end] = [f"{dashes.rstrip()}\n"]
            else:
                lines[start : end + 1] = [dashes + following[len(dashes) :]]
            start = end = start + 1
        return self._take_text("".join((*lines[:start], *lines[end:])))

    def _check_own(self, parent: Any, path: KeyPath) -> None:
        """Refuse to change an entry that another map lends to this one."""
        if _merges(parent) and path[-1] not in dict(parent.non_merged_items()):
            lender = next((merged for merged in parent.merge if path[-1] in merged), None)
            place = _path_of(self._data, lender)
            raise DocumentError(
                tr("{0} comes from {1}: change it there").format(
                    _dotted(path), _dotted(place) if place else MERGE
                )
            )

    def _take_text(self, text: str) -> bool:
        """Replace the text if the new one can be read; say whether it did."""
        before = self._text
        self.set_text(text)
        if self._problem is None:
            return True
        self.set_text(before)
        return False

    def _empty_block(self, lines: list[str], path: KeyPath) -> bool:
        """Write ``{}`` or ``[]`` at the key of the block that holds ``path``; say if it did."""
        if len(path) < 2 or not isinstance(path[-2], str):
            return False
        holder, key = self._parent(path[:-1], create=False)
        if not _block(holder):
            return False
        row, column = holder.lc.key(key)
        head = rf"(['\"]?){re.escape(str(key))}\1\s*:(?:\s+[&!]\S+)*"
        found = re.match(head, lines[row][column:])
        if found is None:
            return False
        after = column + found.end()
        empty = "[]" if isinstance(path[-1], int) else "{}"
        lines[row] = f"{lines[row][:after]} {empty}{lines[row][after:]}"
        return True

    def _entry(self, path: KeyPath) -> tuple[Any, int]:
        """Return the map or list that holds ``path``, read afresh, and the entry's place."""
        if self.value(path, _MISSING) is _MISSING:
            raise DocumentError(tr("nothing at {0}").format(_dotted(path)))
        self.set_text(self._text)  # an edit leaves the lines the reader noted out of date
        parent, key = self._parent(path, create=False)
        if isinstance(key, int):
            return parent, key % len(parent)
        return parent, list(parent).index(key)

    def _spans(self, node: Any) -> dict[str | int, tuple[int, int]]:
        """Return the lines of each entry of a block, comments above included; else nothing.

        In the order of the text, with the ``<<`` of a map among its own keys.
        """
        if not _block(node):
            return {}
        mapping = isinstance(node, CommentedMap)
        lines = self._text.splitlines()
        heads: dict[str | int, int]
        if mapping:
            heads = _key_rows(lines, node)
        else:
            heads = dict(enumerate(_dash_rows(lines, node)))
            if len(heads) != len(node):
                return {}
        if not heads or len(set(heads.values())) != len(heads):
            return {}
        heads = dict(sorted(heads.items(), key=lambda head: head[1]))
        rows = list(heads.values())
        own = next(key for key in heads if key != MERGE)
        indent = _entry_column(lines[heads[own]], node, own)
        spans = {}
        start = rows[0]
        for key, head, stop in zip(heads, rows, (*rows[1:], len(lines)), strict=True):
            end = head + 1
            for number in range(head + 1, stop):
                content = lines[number].lstrip(" ")
                if not content or content.startswith("#"):
                    continue
                depth = len(lines[number]) - len(content)
                if depth < indent or (
                    depth == indent and not (mapping and content.startswith("-"))
                ):
                    break
                end = number + 1
            spans[key] = (start, end)
            start = end
        return spans

    def _parent(self, path: KeyPath, *, create: bool) -> tuple[Any, str | int]:
        if self._data is None:
            raise DocumentError(tr("the YAML text has a syntax error: fix it in the YAML tab"))
        if not path:
            raise DocumentError("an empty key path names the whole model")
        node: Any = self._data
        for depth, key in enumerate(path[:-1]):
            child = self.value(path[: depth + 1], _MISSING)
            if child is _MISSING:
                if not create or not isinstance(node, MutableMapping) or not isinstance(key, str):
                    raise DocumentError(tr("nothing at {0}").format(_dotted(path[: depth + 1])))
                child = CommentedMap()
                node[key] = child
            if not isinstance(child, CommentedMap | CommentedSeq | dict | list):
                raise DocumentError(
                    tr("{0} holds a value, not a section").format(_dotted(path[: depth + 1]))
                )
            node = child
        return node, path[-1]

    def _forget_notes(self, path: KeyPath) -> None:
        """Drop the comments after anchors and aliases in the lines of an entry to be removed."""
        if not self._notes:
            return
        fresh = ModelDocument(self._bare)
        parent, place = fresh._entry(path)
        span = fresh._spans(parent).get(path[-1] if isinstance(parent, CommentedMap) else place)
        if span is not None:
            self._bare, self._notes = yaml_text.cut_lines(self._bare, self._notes, range(*span))

    def _write(self) -> None:
        """Write the text again from the data.

        Raises
        ------
        DocumentError
            If the text could not be read; the document is as it was.
        """
        failure: Exception | None = None
        try:
            text = _dump(self._data, self._style, self._anchors)
            if self._notes:
                notes = yaml_text.follow(self._bare, text, self._notes)
                self._bare, self._notes = text, notes
                text = yaml_text.put(text, notes)
        except Exception as error:  # noqa: BLE001 (ruamel.yaml raises of every kind)
            text, failure = "", error
        if failure is not None or not yaml_text.readable(text):  # what is saved can be opened
            self.set_text(self._text)
            raise DocumentError(
                tr("this change would leave a file that cannot be read: make it in the YAML tab")
            ) from failure
        self._text = text
        if _MERGED.search(text):  # a map does not see what changed in the one it repeats
            self.set_text(text)


_MISSING = object()


def _child(node: Any, key: str | int) -> Any:
    if isinstance(node, Mapping):
        return node[key] if isinstance(key, str) and key in node else _MISSING
    if isinstance(node, Sequence) and not isinstance(node, str) and isinstance(key, int):
        return node[key] if -len(node) <= key < len(node) else _MISSING
    return _MISSING


def _merges(node: Any) -> bool:
    """Whether a map takes entries from another (``<<``)."""
    return isinstance(node, CommentedMap) and len(node.merge) > 0


def _path_of(node: Any, wanted: Any, path: KeyPath = ()) -> KeyPath | None:
    """Return where a map itself, not one equal to it, is first in the data."""
    if node is wanted:
        return path
    entries: Iterable[tuple[Any, Any]] = ()
    if isinstance(node, Mapping):
        entries = node.items()
    elif isinstance(node, list):
        entries = enumerate(node)
    found = (_path_of(value, wanted, (*path, key)) for key, value in entries)
    return next((place for place in found if place is not None), None)


def _delete(node: Any, key: str | int) -> None:
    with contextlib.suppress(KeyError):  # ruamel.yaml, after it, for a map that others repeat
        del node[key]


def _entry_column(line: str, node: Any, key: str | int) -> int:
    """Return where an entry of a block starts in its first line."""
    if isinstance(node, CommentedMap):
        return int(node.lc.key(key)[1])
    return line.index("-", node.lc.col)


def _dashes(line: str, node: Any, key: str | int) -> str:
    """Return what a first line has before the first entry of a block in a list: ``  - ``."""
    before = line[: _entry_column(line, node, key)]
    return before if before.strip() else ""


def _key_text(name: str) -> str:
    """Return a name as a key of a block, in quotes if it needs them."""
    stream = io.StringIO()
    _yaml().dump({name: 0}, stream)
    return stream.getvalue().rpartition(":")[0]


def _key_rows(lines: list[str], node: CommentedMap) -> dict[str | int, int]:
    """Return the line of each key written in a block map, its ``<<`` too; nothing if unknown."""
    own = [key for key, _ in node.non_merged_items()] if _merges(node) else list(node)
    if any(key not in node.lc.data for key in own):
        return {}
    rows: dict[str | int, int] = {key: node.lc.key(key)[0] for key in own}
    if _merges(node):
        column = node.lc.col
        for row in range(node.lc.line, len(lines)):
            line = lines[row]
            depth = len(line) - len(line.lstrip(" "))
            if row > node.lc.line and line.strip() and depth < column and line[depth] != "#":
                break
            if re.match(r"(['\"]?)<<\1\s*:", line[column:]):
                rows[MERGE] = row
        if MERGE not in rows:
            return {}
    return rows


def _dash_rows(lines: list[str], node: CommentedSeq) -> list[int]:
    """Return the line of each item of a block list.

    Read from the text: for an alias, ruamel.yaml notes the line of its anchor.
    """
    rows: list[int] = []
    column = -1
    for row in range(node.lc.line, len(lines)):
        line = lines[row]
        content = line.lstrip(" ")
        if not content or content.startswith("#"):
            continue
        if column < 0:
            place = line.find("- ", node.lc.col)
            column = place if place >= 0 else line.rstrip().rfind("-")
            if column >= 0:
                rows.append(row)
        elif len(line) - len(content) < column:
            break
        elif len(line) - len(content) == column:
            if not content.startswith("-"):
                break
            rows.append(row)
    return rows


def _node_at(node: Any, path: KeyPath, *, key: bool) -> Any:
    """Return the scalar of the composed YAML at a path, or that of its key; else nothing."""
    for depth, part in enumerate(path, start=1):
        if isinstance(node, SequenceNode) and isinstance(part, int):
            node = node.value[part]
            continue
        pair = _pair_at(node, str(part))
        if pair is None:
            return None
        node = pair[0] if key and depth == len(path) else pair[1]
    return node if isinstance(node, ScalarNode) else None


def _pair_at(node: Any, name: str) -> tuple[Any, Any] | None:
    """Return the key and value nodes of an entry of a map, its merged maps (``<<``) included."""
    if not isinstance(node, MappingNode):
        return None
    merged: list[Any] = []
    for key, value in node.value:
        if key.value == name:
            return key, value
        if key.value == "<<":
            merged += value.value if isinstance(value, SequenceNode) else [value]
    return next((pair for each in merged if (pair := _pair_at(each, name))), None)


def _take_trailing_lines(node: Any) -> CommentToken | None:
    """Detach the blank lines and comments after a map's or list's last value.

    ruamel.yaml keeps the lines that follow a block (the blank line between two sections)
    as a comment of its last value; a key added at the end would come after them, away
    from its block. They are taken here and given to the new last value.
    """
    holder = _last_comment(node)
    if holder is None:
        return _take_end(node)
    slots, slot = holder
    return _split(slots[slot])


def _take_end(node: Any) -> CommentToken | None:
    """Detach the lines after a last value in flow style, kept as the end of its block."""
    current = node
    while _block(current):
        end = current.ca.end
        if end:
            lines = "".join(" " * token.start_mark.column + token.value for token in end)
            moved: CommentToken = copy.copy(end[0])
            moved.value = "\n" + lines.replace(" \n", "\n")
            current.ca.end = []
            return moved
        current = current[_last_key(current)]
    return None


def _split_comment(node: Any, key: str | int) -> CommentToken | None:
    """Detach the lines after the value of ``key``, which is not a block; its own line stays."""
    slots = node.ca.items.get(key)
    slot = 2 if isinstance(node, CommentedMap) else 0
    if not slots or len(slots) <= slot or slots[slot] is None:
        return None
    return _split(slots[slot])


def _split(token: CommentToken) -> CommentToken | None:
    """Leave in a comment what is on its first line; return the lines after it."""
    head, newline, rest = str(token.value).partition("\n")
    if not rest:
        return None
    token.value = head + newline
    moved: CommentToken = copy.copy(token)
    moved.value = "\n" + rest
    return moved


def _give_trailing_lines(node: Any, key: str | int, token: CommentToken | None) -> None:
    if token is None:
        return
    value = node[key]
    target = _last_comment_slot(value)
    if target is None:
        slot = 2 if isinstance(node, CommentedMap) else 0
        size = 4 if slot == 2 else 2
        target = node.ca.items.setdefault(key, [None] * size), slot
    slots, slot = target
    own = slots[slot]
    if own is not None:  # a comment on the line of the value: the lines go after it
        token.value = str(own.value).rstrip("\n") + str(token.value)
    slots[slot] = token


def _last_key(node: Any) -> str | int:
    return next(reversed(node)) if isinstance(node, CommentedMap) else len(node) - 1


def _block(node: Any) -> bool:
    """Whether ``node`` is a non-empty map or list written in block style (comments go inside)."""
    return (
        isinstance(node, CommentedMap | CommentedSeq)
        and len(node) > 0
        and not node.fa.flow_style()
    )


def _last_comment(node: Any) -> tuple[list[Any], int] | None:
    """Find the comment slot after the deepest last value of ``node``, if it holds one."""
    chain: list[tuple[Any, str | int]] = []
    current = node
    while _block(current):
        key = _last_key(current)
        chain.append((current, key))
        current = current[key]
    for container, key in reversed(chain):
        slots = container.ca.items.get(key)
        slot = 2 if isinstance(container, CommentedMap) else 0
        if slots and len(slots) > slot and slots[slot] is not None:
            return slots, slot
    return None


def _last_comment_slot(node: Any) -> tuple[list[Any], int] | None:
    current = node
    target: tuple[list[Any], int] | None = None
    while _block(current):
        key = _last_key(current)
        slot = 2 if isinstance(current, CommentedMap) else 0
        size = 4 if slot == 2 else 2
        target = current.ca.items.setdefault(key, [None] * size), slot
        current = current[key]
    return target


def _yaml(style: _Style | None = None) -> YAML:
    yaml = YAML(typ="rt")
    yaml.preserve_quotes = True
    # Never fold a long line (a description, a list of names): a rewrite would move text
    # the user did not touch. Write [{type: stationary}] as read, not as [type: stationary].
    yaml.width = 4096
    yaml.brace_single_entry_mapping_in_flow_sequence = True
    if style is not None:
        yaml.indent(mapping=style.mapping, sequence=style.sequence, offset=style.offset)
    return yaml


def _load(text: str) -> tuple[Any, _Style]:
    data = _yaml().load(text)
    if "*" in text:
        _own_comments(data, set())
    return data, _guess_style(text)


def _own_comments(node: Any, seen: set[int]) -> None:
    """Take from each alias the comment of its anchor, which ruamel.yaml gives to both.

    It would come out twice once the alias had a value of its own.
    """
    if not isinstance(node, CommentedMap | CommentedSeq) or id(node) in seen:
        return
    seen.add(id(node))
    mapping = isinstance(node, CommentedMap)
    entries = node.items() if isinstance(node, CommentedMap) else enumerate(node)
    for key, value in list(entries):
        anchor = getattr(value, "anchor", None)
        if anchor is not None and anchor.value is not None and id(value) in seen:
            slots = node.ca.items.get(key)
            if slots and not any(slots[:2] if mapping else slots[1:]):
                del node.ca.items[key]
        elif isinstance(value, CommentedMap | CommentedSeq):
            _own_comments(value, seen)
        elif anchor is not None:
            seen.add(id(value))


def _dump(data: Any, style: _Style, anchors: frozenset[str] = frozenset()) -> str:
    """Write the data, with its anchors: ruamel.yaml leaves out those that no alias names."""
    if anchors:
        _keep_anchors(data, anchors, set(), set())
    stream = io.StringIO()
    _yaml(style).dump(data, stream)
    return stream.getvalue()


def _keep_anchors(node: Any, names: frozenset[str], seen: set[int], written: set[str]) -> None:
    """Have the first holder of each name written with its anchor; a copy of it goes without."""
    if id(node) in seen:
        return
    seen.add(id(node))
    anchor = getattr(node, "anchor", None)
    if anchor is not None and anchor.value in names:
        anchor.always_dump = anchor.value not in written
        written.add(anchor.value)
    if isinstance(node, Mapping):
        for value in node.values():
            _keep_anchors(value, names, seen, written)
    elif isinstance(node, list):
        for value in node:
            _keep_anchors(value, names, seen, written)


def _guess_style(text: str) -> _Style:
    """Guess the indentation of the block maps and lists, so a rewrite keeps it."""
    mapping = 0
    offset: int | None = None
    previous_indent = 0
    previous_key = False
    for indent, content in _content_lines(text):
        if content.startswith("- "):
            if previous_key and offset is None:
                offset = indent - previous_indent
        elif indent > previous_indent and previous_key and mapping == 0:
            mapping = indent - previous_indent
        previous_key = _KEY_END.sub("", content).endswith(":")
        previous_indent = indent
    mapping = mapping or 2
    offset = mapping if offset is None else max(offset, 0)
    return _Style(mapping=mapping, sequence=offset + 2, offset=offset)


def _content_lines(text: str) -> Iterator[tuple[int, str]]:
    for line in text.splitlines():
        content = line.lstrip(" ")
        if content and not content.startswith("#"):
            yield len(line) - len(content), content


def read_yaml[T](text: str, read: Callable[[str], T]) -> T | SyntaxProblem:
    """Read a text with ``ruamel.yaml``, or say what is wrong with it, whatever it has.

    Parameters
    ----------
    text : str
        The YAML text.
    read : callable
        Reads it. It is not given a text that it would take too long to give up: the limits are
        those of the reader of Omphys, which also says what is wrong where ``ruamel.yaml`` ends
        in an error of Python (a date that does not exist, a number of thousands of digits).
    """
    if (early := yaml_text.early_problem(text)) is not None:
        return _problem(early)
    try:
        return read(text)
    except Exception as error:  # noqa: BLE001 (ruamel.yaml raises of every kind)
        mark = getattr(error, "problem_mark", None) or getattr(error, "context_mark", None)
        if isinstance(error, YAMLError) and mark is not None:
            said = getattr(error, "problem", None) or str(error)
            return SyntaxProblem(str(said), mark.line + 1, mark.column + 1)
        found = yaml_text.problem(text)
        return _not_editable(error) if found is None else _problem(found)


def _problem(said: yaml_text.TextProblem) -> SyntaxProblem:
    return SyntaxProblem(said.message, said.line, said.column)


def _not_editable(error: Exception) -> SyntaxProblem:
    """Describe a text that is right, but that ``ruamel.yaml`` cannot keep as it is."""
    places = _COMMENT_PLACE.findall(str(error))
    if isinstance(error, NotImplementedError) and places:
        line, column = map(int, places[0])
        return SyntaxProblem(
            tr(
                "the forms cannot keep the comment after a key whose value is on the next line: "
                "move it to the line above the key"
            ),
            line + 1,
            column + 1,
            only_forms=True,
        )
    return SyntaxProblem(
        tr("the forms cannot show this text, which can only be changed in the YAML tab"),
        1,
        1,
        only_forms=True,
    )


def _dotted(path: KeyPath) -> str:
    text = ""
    for key in path:
        text += f"[{key}]" if isinstance(key, int) else (f".{key}" if text else key)
    return text or tr("the model")
