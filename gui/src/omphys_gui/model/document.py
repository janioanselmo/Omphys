"""The model being edited: YAML text kept round-trip, so comments and order survive.

The text is the truth. Reading it gives a tree of ruamel.yaml maps and lists (``data``);
an edit made through a form changes that tree and writes the text again, keeping the
comments, the order of the keys and the indentation the file already had (ADR 0036 §2,
answer 5: ``ruamel.yaml``). Saving a model nobody edited writes its text byte for byte.
One known change on a rewrite: a flow list the file had folded over two lines is written on
one line (same YAML).
"""

from __future__ import annotations

import copy
import io
from collections.abc import Iterator, Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError
from ruamel.yaml.tokens import CommentToken

KeyPath = tuple[str | int, ...]
"""Where a value is in the model: keys of maps and indices of lists, as ``Problem.location``."""

NEW_MODEL = """\
schema_version: 1
name: untitled
description: ''

geometry:
  space: 3d
  regions: []
  boundaries: []

mesh: {}

materials: {}

physics: {}

studies: {}
"""
"""The text of File > New: the sections every model has, to be filled in."""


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
    """

    message: str
    line: int | None = None
    column: int | None = None


class DocumentError(Exception):
    """An edit that the document cannot make (e.g. a key path through a scalar)."""


@dataclass(frozen=True, slots=True)
class _Style:
    mapping: int = 2
    sequence: int = 4
    offset: int = 2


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
        self._text = ""
        self._data: Any = None
        self._problem: SyntaxProblem | None = None
        self._style = _Style()
        self.set_text(text)

    # ------------------------------------------------------------------ files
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

    def save(self, path: str | Path | None = None) -> Path:
        """Write the text to ``path``, or to the file it came from.

        Returns
        -------
        Path
            The file written; it becomes the document's file.

        Raises
        ------
        DocumentError
            If the document has no file and no ``path`` is given.
        OSError
            If the file cannot be written.
        """
        target = Path(path) if path is not None else self.path
        if target is None:
            raise DocumentError("the model has no file yet: choose where to save it")
        target.write_text(self._text, encoding="utf-8", newline="")
        self.path = target
        self._saved_text = self._text
        return target

    @property
    def modified(self) -> bool:
        """Whether the text differs from the file (always, for a model never saved)."""
        return self.path is None or self._text != self._saved_text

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

    def set_text(self, text: str) -> None:
        """Replace the whole text (the YAML tab); a text that cannot be read is kept as is."""
        self._text = text
        try:
            data, style = _load(text)
        except YAMLError as error:
            self._data = None
            self._problem = _syntax_problem(error)
            return
        self._data = data
        self._style = style
        self._problem = None

    # ------------------------------------------------------------------ values
    def value(self, path: KeyPath, default: Any = None) -> Any:
        """Return the value at ``path``, or ``default`` when there is none."""
        node: Any = self._data
        for key in path:
            node = _child(node, key)
            if node is _MISSING:
                return default
        return node

    def set_value(self, path: KeyPath, value: Any) -> None:
        """Set the value at ``path``, creating the maps on the way, and write the text again.

        Raises
        ------
        DocumentError
            If the text cannot be read, the path is empty or goes through a value
            that is not a map or a list.
        """
        parent, key = self._parent(path, create=True)
        if isinstance(parent, list):
            if not isinstance(key, int) or not -len(parent) <= key <= len(parent):
                raise DocumentError(f"no item {key!r} in the list at {_dotted(path[:-1])}")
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
            parent[key] = value
        self._write()

    def remove(self, path: KeyPath) -> None:
        """Remove the value at ``path`` (nothing happens if there is none).

        Raises
        ------
        DocumentError
            If the text cannot be read or the path is empty.
        """
        if self.value(path, _MISSING) is _MISSING:
            return
        parent, key = self._parent(path, create=False)
        del parent[key]
        self._write()

    def _parent(self, path: KeyPath, *, create: bool) -> tuple[Any, str | int]:
        if self._data is None:
            raise DocumentError("the YAML text has a syntax error: fix it in the YAML tab")
        if not path:
            raise DocumentError("an empty key path names the whole model")
        node: Any = self._data
        for depth, key in enumerate(path[:-1]):
            child = self.value(path[: depth + 1], _MISSING)
            if child is _MISSING:
                if not create or not isinstance(node, MutableMapping) or not isinstance(key, str):
                    raise DocumentError(f"nothing at {_dotted(path[: depth + 1])}")
                child = CommentedMap()
                node[key] = child
            if not isinstance(child, CommentedMap | CommentedSeq | dict | list):
                raise DocumentError(f"{_dotted(path[: depth + 1])} holds a value, not a section")
            node = child
        return node, path[-1]

    def _write(self) -> None:
        self._text = _dump(self._data, self._style)


_MISSING = object()


def _child(node: Any, key: str | int) -> Any:
    if isinstance(node, Mapping):
        return node[key] if isinstance(key, str) and key in node else _MISSING
    if isinstance(node, Sequence) and not isinstance(node, str) and isinstance(key, int):
        return node[key] if -len(node) <= key < len(node) else _MISSING
    return _MISSING


def _take_trailing_lines(node: Any) -> CommentToken | None:
    """Detach the blank lines and comments after a map's or list's last value.

    ruamel.yaml keeps the lines that follow a block (the blank line between two sections)
    as a comment of its last value; a key added at the end would come after them, away
    from its block. They are taken here and given to the new last value.
    """
    holder = _last_comment(node)
    if holder is None:
        return None
    slots, slot = holder
    token = slots[slot]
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
    if target is not None:
        slots, slot = target
        slots[slot] = token
        return
    slot = 2 if isinstance(node, CommentedMap) else 0
    slots = node.ca.items.setdefault(key, [None, None, None, None] if slot == 2 else [None, None])
    slots[slot] = token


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
        key = next(reversed(current)) if isinstance(current, CommentedMap) else len(current) - 1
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
        key = next(reversed(current)) if isinstance(current, CommentedMap) else len(current) - 1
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
    return data, _guess_style(text)


def _dump(data: Any, style: _Style) -> str:
    stream = io.StringIO()
    _yaml(style).dump(data, stream)
    return stream.getvalue()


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
        previous_key = content.rstrip().endswith(":")
        previous_indent = indent
    mapping = mapping or 2
    offset = mapping if offset is None else max(offset, 0)
    return _Style(mapping=mapping, sequence=offset + 2, offset=offset)


def _content_lines(text: str) -> Iterator[tuple[int, str]]:
    for line in text.splitlines():
        content = line.lstrip(" ")
        if content and not content.startswith("#"):
            yield len(line) - len(content), content


def _syntax_problem(error: YAMLError) -> SyntaxProblem:
    mark = getattr(error, "problem_mark", None) or getattr(error, "context_mark", None)
    problem = getattr(error, "problem", None) or str(error)
    if mark is None:
        return SyntaxProblem(str(problem))
    return SyntaxProblem(str(problem), mark.line + 1, mark.column + 1)


def _dotted(path: KeyPath) -> str:
    text = ""
    for key in path:
        text += f"[{key}]" if isinstance(key, int) else (f".{key}" if text else key)
    return text or "the model"
