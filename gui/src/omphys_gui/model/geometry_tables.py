"""The tables of the geometry: the sides of a primitive and the interfaces, without Qt.

``geometry.source.sides`` gives sides of the primitive to the boundaries, and
``geometry.interfaces`` names what is between two regions. Each is a table of rows here, and each
change of a cell is one edit of the document, which keeps the comments and the style of the file.
What a table cannot hold (an anchor, a merged map, keys of another version) is not read as one: the
form shows it as a YAML text, as it is.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations
from typing import Any

from omphys_gui.model import builder
from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.geometry import (
    SIDED_PRIMITIVES,
    add_interfaces,
    declared,
    flow,
    unused_name,
)
from omphys_gui.model.language import later, tr
from omphys_gui.model.schema import SchemaIndex

SIDES: KeyPath = ("geometry", "source", "sides")
INTERFACES: KeyPath = ("geometry", "interfaces")
BOUNDARIES: KeyPath = ("geometry", "boundaries")

_DIMENSIONS = {"1d": 1, "2d": 2, "2d_axisymmetric": 2, "3d": 3}

_PLANE_WORDS: Mapping[str, str] = {
    "xmin": later("left"),
    "xmax": later("right"),
    "ymin": later("bottom"),
    "ymax": later("top"),
}
_SOLID_WORDS: Mapping[str, str] = {
    "xmin": later("smallest x"),
    "xmax": later("largest x"),
    "ymin": later("smallest y"),
    "ymax": later("largest y"),
    "zmin": later("smallest z"),
    "zmax": later("largest z"),
}
_ROUND_WORDS: Mapping[str, str] = {
    "inner": later("the hole"),
    "outer": later("the outside"),
    "bottom": later("first end"),
    "top": later("other end"),
    "axis": later("axis of symmetry"),
}


@dataclass(frozen=True, slots=True)
class SideRow:
    """A side of the primitive and the boundary that takes it.

    Parameters
    ----------
    name : str
        The boundary.
    side : str
        The side, as the file calls it; empty where none was given yet.
    place : int or None, optional
        Its place where the boundary has a list of sides.
    """

    name: str
    side: str
    place: int | None = None

    @property
    def path(self) -> KeyPath:
        """Where the side is in the model."""
        end = () if self.place is None else (self.place,)
        return (*SIDES, self.name, *end)


@dataclass(frozen=True, slots=True)
class InterfaceRow:
    """An interface and its two regions: a flow counts from the first to the second."""

    name: str
    first: str
    second: str

    @property
    def path(self) -> KeyPath:
        """Where the interface is in the model."""
        return (*INTERFACES, self.name)


# ---------------------------------------------------------------------- reading
def read_sides(value: Any) -> tuple[SideRow, ...] | None:
    """Return the rows of ``sides``, or ``None`` where a table cannot hold it."""
    if value is None:
        return ()
    if not is_simple_map(value):
        return None
    rows: list[SideRow] = []
    for name, sides in value.items():
        if sides is None:
            rows.append(SideRow(name, ""))
        elif _text(sides):
            rows.append(SideRow(name, str(sides)))
        elif _texts(sides) and sides:
            rows += [SideRow(name, str(side), place) for place, side in enumerate(sides)]
        else:
            return None
    return tuple(rows)


def read_interfaces(value: Any) -> tuple[InterfaceRow, ...] | None:
    """Return the rows of ``interfaces``, or ``None`` where a table cannot hold it."""
    if value is None:
        return ()
    if not is_simple_map(value):
        return None
    rows = []
    for name, entry in value.items():
        if not is_simple_map(entry) or set(entry) != {"between"}:
            return None
        between = entry["between"]
        if not _texts(between) or len(between) != 2:
            return None
        rows.append(InterfaceRow(name, str(between[0]), str(between[1])))
    return tuple(rows)


def is_shared(value: Any) -> bool:
    """Whether a value has an anchor: a change of it would be one of other places too."""
    anchor = value.yaml_anchor() if hasattr(value, "yaml_anchor") else None
    return anchor is not None and anchor.value is not None  # one without a name is of no text


def is_simple_map(value: Any) -> bool:
    """Whether a value is a map of names with no anchor and nothing merged into it."""
    return (
        isinstance(value, Mapping)
        and not is_shared(value)
        and not getattr(value, "merge", None)
        and all(isinstance(key, str) and not is_shared(key) for key in value)
    )


def _text(value: Any) -> bool:
    return isinstance(value, str) and not is_shared(value)


def _texts(value: Any) -> bool:
    listed = isinstance(value, Sequence) and not isinstance(value, str) and not is_shared(value)
    return listed and all(map(_text, value))


# ---------------------------------------------------------------------- the lists
def sides_of(source: Any, space: Any) -> tuple[str, ...]:
    """Return the sides that a primitive has, as the file calls them.

    Parameters
    ----------
    source : Any
        The ``geometry.source``.
    space : Any
        The ``geometry.space``.

    Examples
    --------
    >>> sides_of({"primitive": "rectangle"}, "2d")
    ('xmin', 'xmax', 'ymin', 'ymax')
    >>> sides_of({"primitive": "cylinder", "inner_radius": "1 cm"}, "3d")
    ('bottom', 'top', 'inner', 'outer')
    """
    shape = source if isinstance(source, Mapping) else {}
    kind = shape.get("primitive")
    if kind in SIDED_PRIMITIVES:
        return tuple(_SOLID_WORDS)[: 2 * (SIDED_PRIMITIVES.index(str(kind)) + 1)]
    if not kind:
        return ()
    ends = ("bottom", "top") if kind == "cylinder" else ()
    inner = ("inner",) if shape.get("inner_radius") is not None else ()
    axis = ("axis",) if space == "2d_axisymmetric" and _on_axis(shape.get("center")) else ()
    return (*ends, *inner, "outer", *axis)


def _on_axis(center: Any) -> bool:
    """Whether a centre may be at r = 0 (a parameter may be)."""
    if not isinstance(center, Sequence) or isinstance(center, str) or not center:
        return True
    words = str(center[0]).split()
    try:
        return float(words[0]) == 0.0
    except (ValueError, IndexError):
        return True


def say_side(side: str, space: Any) -> str:
    """Return a side with what it is in words: ``ymin (bottom)``."""
    solid = _DIMENSIONS.get(str(space), 3) == 3
    word = {**(_SOLID_WORDS if solid else _PLANE_WORDS), **_ROUND_WORDS}.get(side)
    return f"{side} ({tr(word)})" if word else side


def free_side(rows: Sequence[SideRow], sides: Sequence[str]) -> str:
    """Return the first side that no boundary has, or nothing."""
    taken = {row.side for row in rows}
    return next((side for side in sides if side not in taken), "")


def free_pair(rows: Sequence[InterfaceRow], regions: Sequence[str]) -> tuple[str, str] | None:
    """Return the first two regions without an interface between them, or ``None``."""
    named = {frozenset((row.first, row.second)) for row in rows}
    return next((p for p in combinations(regions, 2) if frozenset(p) not in named), None)


# ---------------------------------------------------------------------- the sides
def add_side(document: ModelDocument, sides: Sequence[str]) -> int:
    """Add a row: a side that is free, for a boundary without one, else for a new one.

    Returns
    -------
    int
        Its row in the table.

    Raises
    ------
    DocumentError
        If every side has a boundary.
    """
    rows = _sides(document)
    side = free_side(rows, sides)
    if not side:
        raise DocumentError(tr("every side has a boundary"))
    named = {row.name for row in rows}
    waiting = [name for name in declared(document, "boundaries") if name not in named]
    name = waiting[0] if waiting else unused_name(_taken(document), "boundary")
    _give(document, name, side)
    return len(rows)


def set_side(document: ModelDocument, row: SideRow, side: str) -> None:
    """Give another side to the boundary of a row."""
    document.set_value(row.path, side)


def name_side(document: ModelDocument, index: SchemaIndex, row: SideRow, name: str) -> None:
    """Give a side to another boundary.

    A name that exists takes the side, and the boundary left without one goes. With a new name, the
    boundary is renamed wherever the model names it, if the side is all that it has; else the side
    goes to a new boundary.

    Raises
    ------
    DocumentError
        If the name is empty or an interface's.
    """
    name = name.strip()
    if name == row.name:
        return
    if not name:
        raise DocumentError(tr("a boundary needs a name"))
    if name in declared(document, "interfaces"):
        raise DocumentError(tr("{0} is an interface: a boundary needs another name").format(name))
    rows = _sides(document)
    new = name not in {*declared(document, "boundaries"), *(each.name for each in rows)}
    if new and sum(each.name == row.name for each in rows) == 1:
        builder.rename(document, index, (*SIDES, row.name), name)
        if name not in declared(document, "boundaries"):
            builder.declare(document, "boundaries", name)
        return
    remove_side(document, row)
    _give(document, name, row.side)


def remove_side(document: ModelDocument, row: SideRow) -> None:
    """Take a row out, and the boundary too where it has no other side.

    What names that boundary in the physics stays: the check says where.
    """
    if sum(each.name == row.name for each in _sides(document)) > 1:
        document.cut(row.path)
        return
    document.cut((*SIDES, row.name))
    builder.undeclare(document, "boundaries", row.name)


def _give(document: ModelDocument, name: str, side: str) -> None:
    """Add a side to a boundary, declared if it is not yet."""
    if name not in declared(document, "boundaries"):
        builder.declare(document, "boundaries", name)
    path = (*SIDES, name)
    old = document.value(path)
    if old is None or not side:
        document.set_value(path, side or None)
    elif isinstance(old, str):
        document.set_value(path, flow([old, side]))
    else:
        document.set_value((*path, len(old)), side)


def _sides(document: ModelDocument) -> tuple[SideRow, ...]:
    rows = read_sides(document.value(SIDES))
    if rows is None:
        raise DocumentError(tr("the sides cannot be edited here: change them in the YAML tab"))
    return rows


def _taken(document: ModelDocument) -> tuple[str, ...]:
    return (*declared(document, "boundaries"), *declared(document, "interfaces"))


# ---------------------------------------------------------------------- the interfaces
def add_interface(document: ModelDocument) -> int:
    """Add an interface between two regions that have none; return its row.

    Raises
    ------
    DocumentError
        If there are no such regions.
    """
    rows = read_interfaces(document.value(INTERFACES)) or ()
    pair = free_pair(rows, declared(document, "regions"))
    if pair is None:
        raise DocumentError(tr("an interface needs two regions without one between them"))
    add_interfaces(document, [(unused_name(_taken(document), "_".join(pair)), pair)])
    return len(rows)


def name_interface(
    document: ModelDocument, index: SchemaIndex, row: InterfaceRow, name: str
) -> None:
    """Rename an interface wherever the model names it.

    Raises
    ------
    DocumentError
        If the name is empty or taken.
    """
    builder.rename(document, index, row.path, name)


def set_region(document: ModelDocument, row: InterfaceRow, place: int, region: str) -> None:
    """Give an interface another region, the first (0) or the second (1).

    The region of the other place changes places with it: the flow then counts the other way.
    """
    pair = [row.first, row.second]
    before = pair[place]
    if region == before:
        return
    between = (*row.path, "between")
    if region == pair[1 - place]:
        document.set_value((*between, 1 - place), before)
    document.set_value((*between, place), region)


def remove_interface(document: ModelDocument, row: InterfaceRow) -> None:
    """Take an interface out, and its selector in the source of the geometry."""
    selector = ("geometry", "source", "interfaces", row.name)
    if document.value(selector) is not None:
        document.cut(selector)
    document.cut(row.path)
