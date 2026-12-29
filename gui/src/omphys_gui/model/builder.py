"""The geometry as a list of shapes, regions and boundaries, built by operations (ADR 0066).

Each operation edits ``geometry.source.shapes``, ``regions`` and ``boundaries`` of the model
file (ADR 0046), and the names under ``geometry``: add a shape, combine the selection into a
region, give another name (with its references) and remove. Nothing else is kept: what is built
is what the file says. The sides of the shapes come from the geometry preview
(:func:`omphys_gui.model.geometry.propose_sides`).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from copy import deepcopy
from itertools import pairwise
from typing import Any

from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.scalarstring import ScalarString

from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.geometry import (
    OUTLINE_KEYS,
    OUTLINED,
    SHAPE_KINDS,
    declared,
    every_copy,
    flow,
    of_shape,
    shape_of,
    shapes_for,
    source_kind,
    stacked,
    unused_name,
)
from omphys_gui.model.language import later, tr
from omphys_gui.model.schema import SchemaIndex

SOURCE: KeyPath = ("geometry", "source")
SHAPES: KeyPath = (*SOURCE, "shapes")
REGIONS: KeyPath = (*SOURCE, "regions")
BOUNDARIES: KeyPath = (*SOURCE, "boundaries")

OPERATIONS = ("union", "difference", "intersection")
"""The boolean operations of a region."""

PRIMITIVES_KEY = "x-omphys-primitives"
"""Schema keyword of a shape's field: the primitives that take it, ``required`` or not."""

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
_SIGNS = {
    "union": " + ",
    "difference": " \N{MINUS SIGN} ",
    "intersection": " \N{INTERSECTION} ",
}


# ---------------------------------------------------------------------- reading
def builds(document: ModelDocument) -> bool:
    """Whether the geometry is built from shapes, or can start to be (it has no source)."""
    source = document.value(SOURCE)
    return not source or source_kind(source) == "shapes"


def names(document: ModelDocument, block: KeyPath) -> tuple[str, ...]:
    """Return the names in a block of the source (:data:`SHAPES`, :data:`REGIONS`...)."""
    value = document.value(block)
    return tuple(str(name) for name in value) if isinstance(value, Mapping) else ()


def describe(expression: Any) -> str:
    """Write a region's expression on a line, with the signs of the operations."""
    if isinstance(expression, Mapping) and len(expression) == 1:
        [(operation, operands)] = expression.items()
        if operation in _SIGNS and isinstance(operands, Sequence):
            return _SIGNS[operation].join(
                f"({describe(o)})" if isinstance(o, Mapping) else str(o) for o in operands
            )
    return str(expression)


def leaves(expression: Any, path: KeyPath = ()) -> Iterator[tuple[KeyPath, str]]:
    """Give each shape an expression names, with its place in it."""
    if isinstance(expression, str):
        yield path, expression
    elif isinstance(expression, Mapping):
        for operation, operands in expression.items():
            if isinstance(operands, Sequence) and not isinstance(operands, str):
                for place, operand in enumerate(operands):
                    yield from leaves(operand, (*path, str(operation), place))


def side_names(value: Any) -> tuple[str, ...]:
    """Read the sides of a boundary: one, or a list."""
    if isinstance(value, str):
        return (value,)
    return tuple(map(str, value)) if isinstance(value, Sequence) else ()


def split_list(text: str) -> list[str]:
    """Split a line at its commas, those inside brackets left alone (``$(max(a, b)), 2 cm``)."""
    return [item.strip() for item in _pieces(text)]


def _pieces(text: str) -> list[str]:
    items, depth = [""], 0
    for letter in text:
        depth += (letter in "([{") - (letter in ")]}")
        if letter == "," and depth == 0:
            items.append("")
        else:
            items[-1] += letter
    return items


_UNIT = r"(?:\s*[^\s\d.,+-].*)?\s*"
_ONE_NUMBER = re.compile(
    rf"\s*[-+]?(?:(?:\d+|[1-9]\d{{0,2}}(?:\.\d{{3}})+),\d+(?:[eE][-+]?\d+)?"
    rf"|[1-9]\d{{0,2}},\d{{3}}\.\d+){_UNIT}"
)
"""Two pieces that may be one number: ``0,5``, ``1.000,5 mm`` or, with thousands, ``1,500.5``."""

TWO_WAYS = later(
    "{0!r} can be read in two ways: use a point for decimals (1.5), and a comma and a space "
    "between values (1, 5)"
)


def two_ways(text: str) -> bool:
    """Say if a text is both a number with a decimal comma and a list of numbers.

    Examples
    --------
    >>> two_ways("0,5"), two_ways("1,1,0"), two_ways("1,5 cm")
    (True, True, True)
    >>> two_ways("0.5,1.5"), two_ways("0, 5"), two_ways("1 cm,5 cm")
    (False, False, False)
    """
    pieces = _pieces(text)
    return len(pieces) > 1 and all(
        _ONE_NUMBER.fullmatch(f"{left},{right}") for left, right in pairwise(pieces)
    )


def split_values(text: str) -> list[str]:
    """Split a line of numbers and quantities at its commas, and never at a decimal one.

    A comma between two digits may be either. It is a decimal one where other commas have a
    space after them. Without any space, an odd count of whole numbers is a list (``1,1,0``);
    an even one could be half as many decimals (``0,5``). What may be a decimal comma stays in
    its value, which the check refuses, so nothing is read in a way that was not meant.

    Examples
    --------
    >>> split_values("1, 1, 0"), split_values("1,1,0"), split_values("0.5,1.5")
    (['1', '1', '0'], ['1', '1', '0'], ['0.5', '1.5'])
    >>> split_values("0,5 cm, 2 cm"), split_values("0,5"), split_values("0,5,1,5")
    (['0,5 cm', '2 cm'], ['0,5'], ['0,5,1,5'])
    """
    if re.search(r",\s|;", text):
        kept = split_list(re.sub(r"(?<=\d),(?=\d)", "\0", text))
        return [item.replace("\0", ",") for item in kept]
    runs: list[list[str]] = []
    for piece in _pieces(text):
        if runs and _ONE_NUMBER.fullmatch(f"{runs[-1][-1]},{piece}"):
            runs[-1].append(piece)
        else:
            runs.append([piece])
    items: list[str] = []
    for run in runs:
        whole = len(run) % 2 == 1 and not any(re.match(r"0\d", piece) for piece in run[1:])
        items += run if whole else [",".join(run)]
    return [item.strip() for item in items]


# ---------------------------------------------------------------------- shapes
def add_shape(document: ModelDocument, primitive: str, name: str = "") -> str:
    """Add a shape with a starting size; return its name.

    A model without a source starts one. A source that is one primitive becomes a shape, with
    its region and its sides. The first shape of a model fills its first region, so that there
    is something to see; the next ones wait for a region that uses them.

    Raises
    ------
    DocumentError
        If the shape does not fit the model's space, the name cannot be used, or the geometry
        comes from a file or has layers.
    """
    space = document.value(("geometry", "space"))
    if primitive not in shapes_for(space):
        fits = ", ".join(SHAPE_KINDS[primitive][0]) if primitive in SHAPE_KINDS else tr("no model")
        raise DocumentError(
            tr("a {0} does not fit a {1} model; it fits {2}").format(primitive, space, fits)
        )
    name = name or unused_name(names(document, SHAPES), primitive)
    _check_shape_name(document, name)
    to_shapes(document)
    if not space:
        document.set_value(("geometry", "space"), SHAPE_KINDS[primitive][0][0])
    document.set_value((*SHAPES, name), _starting(primitive))
    if not names(document, REGIONS):
        free = declared(document, "regions")
        if not free:
            declare(document, "regions", name)
        document.set_value((*REGIONS, free[0] if free else name), name)
    return name


def _starting(primitive: str) -> Any:
    """Return a new shape: on a line, or with a line for each point of an outline."""
    fields = {"primitive": primitive, **SHAPE_KINDS[primitive][1]}
    if primitive not in OUTLINED:
        return flow(fields)
    return CommentedMap((key, _starting_field(key, value)) for key, value in fields.items())


def _starting_field(key: str, value: Any) -> Any:
    return stacked(value) if key in ("points", "segments") else flow(value)


def change_primitive(
    document: ModelDocument, index: SchemaIndex, path: KeyPath, primitive: str
) -> None:
    """Make a shape another primitive: the fields both have stay, new ones get a starting size."""
    known = index.at(document.data, path).get("properties", {})
    start = SHAPE_KINDS[primitive][1] if primitive in SHAPE_KINDS else {}
    shape = document.value(path)
    for key in [key for key in shape if key != "primitive"]:
        takes = known.get(key, {}).get(PRIMITIVES_KEY, {})
        size = start.get(key)
        wrong = (
            isinstance(size, list)
            and key not in OUTLINE_KEYS
            and len(size) != len(side_names(shape[key]))
        )
        if primitive not in takes or wrong:
            document.remove((*path, str(key)))
    document.set_value((*path, "primitive"), primitive)
    drawn = any(document.value((*path, key)) is not None for key in OUTLINE_KEYS)
    for key, value in start.items():
        if document.value((*path, key)) is None and not (drawn and key in OUTLINE_KEYS):
            document.set_value((*path, key), _starting_field(key, value))


def to_shapes(document: ModelDocument) -> None:
    """Make sure that the source is one of shapes.

    A source that is one primitive becomes a shape, with its region, its sides as boundaries
    and its comments.

    Raises
    ------
    DocumentError
        If the geometry comes from a file or has layers.
    """
    source = document.value(SOURCE)
    kind = source_kind(source)
    if kind == "shapes":
        for block in (SHAPES, REGIONS):
            if not isinstance(document.value(block), Mapping):
                document.set_value(block, CommentedMap())
        return
    if not source:
        document.set_value(SOURCE, CommentedMap())
        for block in (SHAPES, REGIONS, BOUNDARIES):
            document.set_value(block, CommentedMap())
        return
    if kind != "primitive" or "layers" in source:
        raise DocumentError(
            tr(
                "the geometry comes from a primitive with layers: shapes are combined in a "
                "geometry of their own (remove geometry.source to start one)"
            )
            if kind == "primitive"
            else tr(
                "the geometry comes from a file: shapes are combined in a "
                "geometry of their own (remove geometry.source to start one)"
            )
        )
    name = str(source["primitive"])
    regions = declared(document, "regions")
    if not regions:
        declare(document, "regions", name)
    sides = source.get("sides")
    new = CommentedMap()
    new["shapes"] = CommentedMap({name: _shape_from(source)})
    new["regions"] = CommentedMap({region: name for region in regions[:1] or (name,)})
    boundaries: Any = deepcopy(sides) if isinstance(sides, Mapping) else CommentedMap()
    for boundary, value in list(boundaries.items()):
        boundaries[boundary] = _names_value([f"{name}.{side}" for side in side_names(value)])
    new["boundaries"] = boundaries
    document.set_value(SOURCE, new)


def _shape_from(source: Mapping[str, Any]) -> Any:
    """Return a primitive as a shape: on a line, or on one for each field to keep comments."""
    comments = getattr(source, "ca", None)
    if comments is None or not any(key != "sides" for key in comments.items):
        return flow({str(k): _plain(v) for k, v in source.items() if k != "sides"})
    shape = deepcopy(source)
    if "sides" in shape:
        del shape["sides"]  # type: ignore[attr-defined]
    return shape


def _check_shape_name(document: ModelDocument, name: str) -> None:
    if not _NAME.fullmatch(name):
        raise DocumentError(
            tr(
                "a shape's name has letters, digits, _ and -, and starts with a letter: {0!r}"
            ).format(name)
        )
    if name in names(document, SHAPES):
        raise DocumentError(tr("there is a shape {0} already").format(name))


# ---------------------------------------------------------------------- regions
def default_region(document: ModelDocument, operation: str, selection: Sequence[KeyPath]) -> str:
    """Return the region an operation on the selection changes, or a name for a new one."""
    changed = _consumed(document, operation, selection)
    return changed[0] if changed else unused_name(declared(document, "regions"), "body")


def combine(
    document: ModelDocument,
    index: SchemaIndex,
    operation: str,
    selection: Sequence[KeyPath],
    name: str,
) -> None:
    """Combine shapes and regions into a region by a boolean operation.

    A region that takes part goes into the result: a union or an intersection takes them all,
    a difference only its first, since what is subtracted (an inclusion) can stay a region of
    its own. A shape that is a region alone counts as that region. The materials, physics and
    interfaces that used a region taken go on with the result.

    Parameters
    ----------
    document : ModelDocument
        The model.
    index : SchemaIndex
        Its schema, which tells where regions are named.
    operation : str
        One of :data:`OPERATIONS`.
    selection : sequence of KeyPath
        The shapes and regions, in order: a difference takes the others from the first.
    name : str
        The region of the result: one of those taken, or a new name.

    Raises
    ------
    DocumentError
        With fewer than two operands, or a name used by another region.
    """
    name = name.strip()
    if operation not in OPERATIONS:
        raise DocumentError(tr("no operation {0!r}").format(operation))
    if len(selection) < 2 or any(p[:-1] not in (SHAPES, REGIONS) for p in selection):
        raise DocumentError(tr("select two or more shapes or regions to combine them"))
    if not name:
        raise DocumentError(tr("a region needs a name"))
    taken = _consumed(document, operation, selection)
    if name in {*declared(document, "regions"), *names(document, REGIONS)} - set(taken):
        raise DocumentError(
            tr(
                "there is a region {0} already: select it too to change it, or use another name"
            ).format(name)
        )
    operands: list[Any] = []
    for place, path in enumerate(selection):
        part = str(path[-1]) if path[:-1] == SHAPES else _plain(document.value(path))
        nested = part.get(operation) if isinstance(part, dict) else None
        if nested and (operation != "difference" or place == 0):
            operands.extend(nested)  # (a - b) - c is a - b - c
        else:
            operands.append(part)
    expression = flow({operation: operands})
    if not taken:
        if name not in declared(document, "regions"):
            declare(document, "regions", name)
        document.set_value((*REGIONS, name), expression)
        return
    document.set_value((*REGIONS, taken[0]), expression)
    for other in taken[1:]:
        _drop(document, "regions", other)
        refer(document, index, "regions", other, taken[0])
    if name != taken[0]:
        rename(document, index, (*REGIONS, taken[0]), name)


def _consumed(document: ModelDocument, operation: str, selection: Sequence[KeyPath]) -> list[str]:
    """Return the regions that go into the result of an operation."""
    alone = {
        str(document.value((*REGIONS, region))): region for region in names(document, REGIONS)
    }
    found = []
    for path in selection[:1] if operation == "difference" else selection:
        region = str(path[-1]) if path[:-1] == REGIONS else alone.get(str(path[-1]))
        if region is not None and region not in found:
            found.append(region)
    return found


# ---------------------------------------------------------------------- boundaries
def add_sides(document: ModelDocument, boundary: str, sides: Sequence[str]) -> None:
    """Add sides of shapes to a boundary, a new one or one that exists.

    Raises
    ------
    DocumentError
        If the name is empty or an interface's, or a side is of a shape no longer there.
    """
    boundary = boundary.strip()
    if not boundary:
        raise DocumentError(tr("a boundary needs a name"))
    if boundary in declared(document, "interfaces"):
        raise DocumentError(
            tr("{0} is an interface: a boundary needs another name").format(boundary)
        )
    known = names(document, SHAPES)
    gone = next((side for side in sides if shape_of(side) not in known), None)
    if gone is not None:
        raise DocumentError(tr("no shape has the side {0}: update the preview (F6)").format(gone))
    if boundary not in declared(document, "boundaries"):
        declare(document, "boundaries", boundary)
    old = side_names(document.value((*BOUNDARIES, boundary)))
    document.set_value((*BOUNDARIES, boundary), _names_value(list(dict.fromkeys((*old, *sides)))))


def take_out(current: Sequence[str], sides: Sequence[str], known: Sequence[str]) -> list[str]:
    """Return the sides of a boundary without some of them.

    Where one copy of a repeated shape is taken out of ``hole.outer``, the other copies stay,
    each by its name.

    Parameters
    ----------
    current : sequence of str
        The sides of the boundary.
    sides : sequence of str
        Those to take out, ``hole[2].outer`` for a copy.
    known : sequence of str
        The sides on the outside of the geometry (:meth:`Preview.sides`).
    """
    left: list[str] = []
    for side in current:
        if side in sides:
            continue
        if any(every_copy(gone) == side for gone in sides):
            left.extend(copy for copy in known if every_copy(copy) == side and copy not in sides)
        else:
            left.append(side)
    return list(dict.fromkeys(left))


# ---------------------------------------------------------------------- names
def rename(document: ModelDocument, index: SchemaIndex, path: KeyPath, name: str) -> None:
    """Rename a shape, a region, a boundary or an interface, and what in the model names it.

    Raises
    ------
    DocumentError
        If the name is empty, taken or cannot be a shape's.
    """
    block, old, name = path[:-1], str(path[-1]), name.strip()
    if name == old:
        return
    if block == SHAPES:
        _check_shape_name(document, name)
        document.rename(path, name)
        for region in names(document, REGIONS):
            where = (*REGIONS, region)
            for place, shape in list(leaves(document.value(where))):
                if shape == old:
                    document.set_value((*where, *place), name)
        for boundary in names(document, BOUNDARIES):
            replace_names(
                document, (*BOUNDARIES, boundary), lambda side: _side_of(side, old, name)
            )
        return
    kind = "boundaries" if block[-1] == "sides" else str(block[-1])  # those of a primitive
    if not name:
        needs = {
            "regions": tr("a region needs a name"),
            "interfaces": tr("an interface needs a name"),
        }
        raise DocumentError(needs.get(kind, tr("a boundary needs a name")))
    others = ("regions",) if kind == "regions" else ("boundaries", "interfaces")
    if any(name in declared(document, other) for other in others):
        raise DocumentError(tr("the name {0} is taken").format(name))
    document.rename(path, name)
    if kind != "interfaces":
        _declared_as(document, kind, old, name)
    elif document.value((*SOURCE, kind, old)) is not None:  # its selector in a file
        document.rename((*SOURCE, kind, old), name)
    refer(document, index, kind, old, name)


def _side_of(side: str, old: str, new: str) -> str:
    return of_shape(side, new) if shape_of(side) == old else side


def references(data: Any, index: SchemaIndex, kind: str) -> Iterator[KeyPath]:
    """Give the places of a model that hold names of ``regions`` or ``boundaries``.

    The schema tells them (``x-omphys-picks``), those of the installed modules included; the
    declarations under ``geometry`` and the source are not among them.
    """
    yield from _places(index, index.root, data, (), kind)


def _places(
    index: SchemaIndex, schema: Mapping[str, Any], value: Any, path: KeyPath, kind: str
) -> Iterator[KeyPath]:
    if path == SOURCE:
        return
    schema = index.resolve(schema, value)
    if kind in schema.get("x-omphys-picks", ()):
        yield path
        return
    items: list[tuple[str | int, Any]] = []
    if isinstance(value, Mapping):
        items = [(str(key), item) for key, item in value.items()]
    elif isinstance(value, Sequence) and not isinstance(value, str):
        items = list(enumerate(value))
    for key, item in items:
        yield from _places(index, index.child(dict(schema), value, key), item, (*path, key), kind)


def refer(document: ModelDocument, index: SchemaIndex, kind: str, old: str, new: str) -> None:
    """Change a name wherever the model refers to it (:func:`references`)."""
    for path in list(references(document.data, index, kind)):
        replace_names(document, path, lambda name: new if name == old else name)


def replace_names(document: ModelDocument, path: KeyPath, change: Callable[[str], str]) -> None:
    """Change the names at a place, one or a list, and write only those that change."""
    value = document.value(path)
    if isinstance(value, str):
        if change(value) != value:
            document.set_value(path, _written_as(value, change(value)))
        return
    before = side_names(value)
    after = [change(item) for item in before]
    if len(set(after)) < len(set(before)):  # two became one
        document.set_value(path, _names_value(list(dict.fromkeys(after))))
        return
    for place, (a, b) in enumerate(zip(before, after, strict=True)):
        if a != b:
            document.set_value((*path, place), _written_as(value[place], b))


def _written_as(old: str, new: str) -> str:
    """Write a name with the quotes of the one it replaces."""
    return type(old)(new) if isinstance(old, ScalarString) else new


def rename_sides(document: ModelDocument, shape: str, sides: Mapping[str, Sequence[str]]) -> None:
    """Change the sides of a shape in the boundaries that use them, those of its copies too.

    Parameters
    ----------
    document : ModelDocument
        The model.
    shape : str
        The shape.
    sides : Mapping
        What each side that changes is now: one side, or the several it was split into.
    """
    for boundary in names(document, BOUNDARIES):
        path = (*BOUNDARIES, boundary)
        value = document.value(path)
        before = side_names(value)
        after: list[str] = []
        for side in before:
            owner, _, own = side.rpartition(".")
            new = sides.get(own, (own,)) if shape_of(side) == shape else (own,)
            after.extend(f"{owner}.{item}" if owner else item for item in new)
        after = list(dict.fromkeys(after))
        if after == list(before):
            continue
        if len(after) != len(before):
            document.set_value(path, _names_value(after))
        elif isinstance(value, str):
            document.set_value(path, _written_as(value, after[0]))
        else:
            for place, (a, b) in enumerate(zip(before, after, strict=True)):
                if a != b:
                    document.set_value((*path, place), _written_as(value[place], b))


# ---------------------------------------------------------------------- removing
def remove(document: ModelDocument, path: KeyPath) -> tuple[str, ...]:
    """Remove a shape, a region or a boundary; say what went with it.

    A shape leaves the regions and boundaries that use it. A region that is nothing without
    it, or a boundary with no other side, goes too. What names a removed region or boundary
    in the physics or materials stays: the check says where.
    """
    block, name = path[:-1], str(path[-1])
    if block != SHAPES:
        _drop(document, str(block[-1]), name)
        return ()
    document.cut(path)
    gone = []
    for region in names(document, REGIONS):
        where = (*REGIONS, region)
        old = _plain(document.value(where))
        new = _without(old, name)
        if new is None:
            _drop(document, "regions", region)
            gone.append(tr("region {0}").format(region))
        elif new != old:
            document.set_value(where, flow(new))
    for boundary in names(document, BOUNDARIES):
        where = (*BOUNDARIES, boundary)
        value = document.value(where)
        sides = [value] if isinstance(value, str) else list(value or ())
        kept = [side for side in sides if shape_of(str(side)) != name]
        if not kept and sides:
            _drop(document, "boundaries", boundary)
            gone.append(tr("boundary {0}").format(boundary))
        elif len(kept) < len(sides):
            document.set_value(where, _names_value(kept))
    return tuple(gone)


def _without(expression: Any, shape: str) -> Any:
    """Return an expression without a shape; ``None`` when nothing is left of it."""
    if not isinstance(expression, dict):
        return None if expression == shape else expression
    [(operation, operands)] = expression.items()
    left = [_without(operand, shape) for operand in operands]
    if operation == "difference" and left[0] is None:
        return None
    kept = [operand for operand in left if operand is not None]
    if len(kept) < 2:
        return kept[0] if kept else None
    return {operation: kept}


def _drop(document: ModelDocument, kind: str, name: str) -> None:
    """Take a region or a boundary out of the source and of the names declared."""
    if document.value((*SOURCE, kind, name)) is not None:
        document.cut((*SOURCE, kind, name))
    undeclare(document, kind, name)


def undeclare(document: ModelDocument, kind: str, name: str) -> None:
    """Take a region or a boundary out of the names that the geometry declares."""
    value = document.value(("geometry", kind))
    if isinstance(value, str):
        if value == name:
            document.set_value(("geometry", kind), flow([]))
    elif name in (known := declared(document, kind)):
        document.cut(("geometry", kind, known.index(name)))


def declare(document: ModelDocument, kind: str, name: str) -> None:
    """Add a region or a boundary to the names that the geometry declares."""
    current = document.value(("geometry", kind))
    if isinstance(current, list):
        document.set_value(("geometry", kind, len(current)), name)
    else:
        document.set_value(("geometry", kind), flow([*declared(document, kind), name]))


def _declared_as(document: ModelDocument, kind: str, old: str, new: str) -> None:
    replace_names(document, ("geometry", kind), lambda name: new if name == old else name)


# ---------------------------------------------------------------------- values
def _names_value(values: Sequence[str]) -> Any:
    return values[0] if len(values) == 1 else flow(list(values))


def _plain(value: Any) -> Any:
    """Return a copy of a value without the comments and style of its text."""
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, str):
        return [_plain(item) for item in value]
    return value
