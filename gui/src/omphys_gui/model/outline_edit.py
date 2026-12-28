"""Edit the outline of a shape as a table of corners (ADR 0066, stage 3): no toolkit.

A row is a corner and the segment that leaves it: a line, or an arc through a point, to the next
corner; the last segment comes back to the first corner. The table is the same for ``points`` and
for ``start`` with ``segments``. An arc or a name turns the first into the second.

Every function changes only what it is about, in the document, so the comments stay. When the
place or the name of a segment changes, the boundaries that use that side follow it: a boundary
never comes to mean another face because a corner was added before it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from omphys_gui.model import builder
from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.geometry import OUTLINED, flow, stacked
from omphys_gui.model.language import tr
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.units import convert, join_quantity, split_quantity

if TYPE_CHECKING:
    from omphys.interfaces.outlines import Outline

COLUMNS = ("x", "y", "through", "name")
"""The cells of a row."""

OUTLINE = "outline"
"""Key of the form's field that edits the outline; it is no key of the model."""


@dataclass(frozen=True, slots=True)
class Corner:
    """A corner and the segment that leaves it, as the file writes them.

    Parameters
    ----------
    x, y : str
        The place of the corner: (r, z) for a revolve.
    through : str, optional
        A point of the arc that leaves it, ``1 cm, 2 cm``; empty for a line.
    name : str, optional
        The name of the segment; empty for ``side1``, ``side2``... by its place.
    """

    x: str
    y: str
    through: str = ""
    name: str = ""


@dataclass(frozen=True, slots=True)
class CornerTable:
    """The outline of a shape.

    Parameters
    ----------
    corners : tuple of Corner
        The rows.
    segments : bool
        Whether the file has ``start`` and ``segments``, not ``points``.
    closed : bool, optional
        Whether the last segment comes back to the first corner. If not, the last row is where
        the outline ends, and no segment leaves it.
    """

    corners: tuple[Corner, ...]
    segments: bool
    closed: bool = True

    @property
    def count(self) -> int:
        """How many segments there are."""
        return len(self.corners) - (not self.closed)

    @property
    def sides(self) -> tuple[str, ...]:
        """The name of each segment."""
        rows = self.corners[: self.count]
        return tuple(row.name or f"side{place + 1}" for place, row in enumerate(rows))

    def with_cell(self, row: int, column: str, text: str) -> CornerTable:
        """Return the table with another text in a cell."""
        corners = list(self.corners)
        corners[row] = replace(corners[row], **{column: text})
        return replace(self, corners=tuple(corners))

    def row_of(self, place: Sequence[str | int]) -> int | None:
        """Return the row a place in the shape is in: ``("segments", 2, "to")`` is row 3."""
        if place[:1] == ("start",):
            return 0
        if len(place) < 2 or place[0] not in ("points", "segments"):
            return None
        row = int(place[1])
        if place[0] == "segments" and place[2:3] == ("to",):
            row += 1
            if self.closed:
                row %= len(self.corners)
        return row if 0 <= row < len(self.corners) else None


# ---------------------------------------------------------------------- reading
def read_table(shape: Any, parameters: Any = None) -> CornerTable | None:
    """Read the outline of a shape; ``None`` when it is not one a table can show."""
    if not isinstance(shape, Mapping) or shape.get("primitive") not in OUTLINED:
        return None
    points: Any = shape.get("points")
    start: Any = shape.get("start")
    segments: Any = shape.get("segments")
    if points is not None:
        if start is not None or segments is not None or not _items(points):
            return None
        if not all(_is_point(point) for point in points):
            return None
        return CornerTable(tuple(Corner(str(x), str(y)) for x, y in points), segments=False)
    if not _is_point(start) or not _items(segments) or not all(_is_segment(s) for s in segments):
        return None
    ends = [start, *(segment["to"] for segment in segments)]
    closed = list(ends[-1]) == list(start) or drawing(shape, parameters).closed
    corners = [
        Corner(str(x), str(y), _on_a_line(segment.get("through")), _text(segment.get("name")))
        for (x, y), segment in zip(ends, segments, strict=False)
    ]
    if not closed:
        corners.append(Corner(str(ends[-1][0]), str(ends[-1][1])))
    return CornerTable(tuple(corners), segments=True, closed=closed)


def drawing(shape: Mapping[str, Any], parameters: Any = None) -> Outline:
    """Return the lines of an outline in metres, its area, and what is wrong with it."""
    from omphys.interfaces.outlines import outline

    return outline(shape, parameters if isinstance(parameters, Mapping) else None)


def as_shape(primitive: str, table: CornerTable) -> dict[str, Any]:
    """Write a table as the shape it stands for, to draw it before it is in the model."""
    points = [[_value(row.x), _value(row.y)] for row in table.corners]
    if not table.segments and not any(row.through or row.name for row in table.corners):
        return {"primitive": primitive, "points": points}
    ends = [*points[1:], points[0]]
    segments = []
    for row, end in zip(table.corners[: table.count], ends, strict=False):
        segment: dict[str, Any] = {"to": end}
        if row.through:
            segment["through"] = _values(row.through)
        if row.name:
            segment["name"] = row.name
        segments.append(segment)
    return {"primitive": primitive, "start": points[0], "segments": segments}


# ---------------------------------------------------------------------- edits
def set_cell(
    document: ModelDocument, path: KeyPath, table: CornerTable, row: int, column: str, text: str
) -> None:
    """Write a cell of the table.

    Parameters
    ----------
    document : ModelDocument
        The model.
    path : KeyPath
        The shape.
    table : CornerTable
        Its outline as it is.
    row, column : int, str
        The cell; the column is one of :data:`COLUMNS`.
    text : str
        The new text. Without one, the arc is a line, or the side is named by its place.

    Raises
    ------
    DocumentError
        For a corner without a coordinate, or an arc or a name where no segment leaves.
    """
    text = text.strip()
    if column in ("x", "y"):
        if not text:
            raise DocumentError(tr("a corner needs both coordinates"))
        place = COLUMNS.index(column)
        for where in _places_of(table, row):
            document.set_value((*path, *where, place), _value(text))
        return
    if row >= table.count:
        raise DocumentError(tr("no segment leaves the last point of an open outline"))
    if not table.segments:
        if not text:
            return
        to_segments(document, path, table)
    where = (*path, "segments", row, column)
    if not text:
        document.remove(where)
    else:
        document.set_value(where, flow(_values(text)) if column == "through" else text)
    if column == "name":
        after = table.with_cell(row, "name", text)
        _follow(document, path, table.sides, after.sides, [(i,) for i in range(table.count)])


def add_corner(
    document: ModelDocument, path: KeyPath, table: CornerTable, row: int, parameters: Any
) -> None:
    """Add a corner in the middle of the segment that leaves a row; the outline stays the same.

    Raises
    ------
    DocumentError
        If no segment leaves the row, or its values cannot be read.
    """
    if row >= table.count:
        raise DocumentError(tr("no segment leaves the last point of an open outline"))
    line = drawing(as_shape(str(document.value((*path, "primitive"))), table), parameters)
    points = line.segments[row].points
    if not points:
        raise DocumentError(
            tr("the segment of row {0} cannot be read: correct it first").format(row + 1)
        )
    units = _units(table, row)
    arc = len(points) > 2
    half = len(points) // 2
    middle = (
        points[half]
        if arc
        else tuple((a + b) / 2 for a, b in zip(points[0], points[1], strict=True))
    )
    if table.segments:
        old = (*path, "segments", row)
        new: dict[str, Any] = {"to": list(document.value((*old, "to")))}
        document.set_value((*old, "to"), _lengths(middle, units))
        if arc:
            document.set_value((*old, "through"), _lengths(points[half // 2], units))
            new["through"] = list(_lengths(points[half + half // 2], units))
        _insert(document, (*path, "segments"), row + 1, flow(new))
    else:
        _insert(document, (*path, "points"), row + 1, _lengths(middle, units))
    corners = list(table.corners)
    corners.insert(row + 1, Corner("", ""))
    came = [
        (i,) if i < row else ((i, i + 1) if i == row else (i + 1,)) for i in range(table.count)
    ]
    _follow(document, path, table.sides, replace(table, corners=tuple(corners)).sides, came)


def remove_corner(document: ModelDocument, path: KeyPath, table: CornerTable, row: int) -> None:
    """Take a corner out: the segment before it goes on to the next corner.

    Raises
    ------
    DocumentError
        If too few would be left: a polygon has three, and two with an arc are an outline too.
    """
    least = 2 if table.segments else 3
    if len(table.corners) <= least:
        raise DocumentError(tr("the outline needs {0} corners or more").format(least))
    count = table.count
    gone = min(row, count - 1)  # the segment that goes
    into = gone - 1 if gone else (count - 1 if table.closed else 1)
    if not table.segments:
        document.cut((*path, "points", row))
    else:
        segments = (*path, "segments")
        after = flow([_plain(v) for v in document.value((*segments, gone, "to"))])
        if row == 0:
            document.set_value((*path, "start"), after)
            if table.closed:
                document.set_value((*segments, count - 1, "to"), flow(list(after)))
        elif row < count:
            document.set_value((*segments, row - 1, "to"), after)
        document.cut((*segments, gone))
    left = [i for i in range(count) if i != gone]
    came = [(left.index(into if i == gone else i),) for i in range(count)]
    corners = tuple(c for i, c in enumerate(table.corners) if i != row)
    _follow(document, path, table.sides, replace(table, corners=corners).sides, came)


def close(document: ModelDocument, path: KeyPath, table: CornerTable) -> None:
    """Add the line that takes an open outline back to its start."""
    if not table.closed:
        start = [_plain(v) for v in document.value((*path, "start"))]
        document.set_value((*path, "segments", table.count), flow({"to": start}))


def to_segments(document: ModelDocument, path: KeyPath, table: CornerTable) -> None:
    """Write ``points`` as ``start`` and ``segments``; a polygon becomes a profile."""
    points = [[_plain(v) for v in point] for point in document.value((*path, "points"))]
    document.remove((*path, "points"))
    document.set_value((*path, "start"), flow(points[0]))
    ends = [*points[1:], points[0]]
    document.set_value((*path, "segments"), stacked([{"to": end} for end in ends]))
    if document.value((*path, "primitive")) == "polygon":
        document.set_value((*path, "primitive"), "profile")


def to_points(document: ModelDocument, path: KeyPath, table: CornerTable) -> None:
    """Write ``start`` and ``segments`` as ``points``: the arcs become lines, the names go."""
    points = [[_value(row.x), _value(row.y)] for row in table.corners]
    document.remove((*path, "start"))
    document.remove((*path, "segments"))
    document.set_value((*path, "points"), stacked(points))
    after = CornerTable(tuple(Corner(r.x, r.y) for r in table.corners), segments=False).sides
    _follow(document, path, table.sides, after, [(i,) for i in range(table.count)])


def change_primitive(
    document: ModelDocument, index: SchemaIndex, path: KeyPath, primitive: str
) -> None:
    """Make a shape of another kind (:func:`builder.change_primitive`), its outline kept."""
    table = read_table(document.value(path), document.value(("parameters",)))
    if table is not None and primitive == "profile" and not table.segments:
        to_segments(document, path, table)
    elif table is not None and primitive == "polygon" and table.segments:
        to_points(document, path, table)
    builder.change_primitive(document, index, path, primitive)


# ---------------------------------------------------------------------- parts
def _places_of(table: CornerTable, row: int) -> list[KeyPath]:
    """Where a corner is written: the first of a closed outline is its start and its end."""
    if not table.segments:
        return [("points", row)]
    if row:
        return [("segments", row - 1, "to")]
    end: list[KeyPath] = [("segments", table.count - 1, "to")] if table.closed else []
    return [("start",), *end]


def _insert(document: ModelDocument, block: KeyPath, place: int, item: Any) -> None:
    last = len(document.value(block))
    document.set_value((*block, last), item)
    document.move((*block, last), place - last)


def _follow(
    document: ModelDocument,
    path: KeyPath,
    before: Sequence[str],
    after: Sequence[str],
    came: Sequence[tuple[int, ...]],
) -> None:
    """Make the boundaries follow the segments: ``came`` has the new places of each old one."""
    sides = {
        name: tuple(after[place] for place in places)
        for name, places in zip(before, came, strict=True)
    }
    changed = {name: new for name, new in sides.items() if new != (name,)}
    if changed:
        builder.rename_sides(document, str(path[-1]), changed)


def _units(table: CornerTable, row: int) -> tuple[str, str]:
    """Return the units for a new corner after a row: its own, else the first in the table."""
    written = [split_quantity(_value(text)) for c in table.corners for text in (c.x, c.y)]
    known = next((q.unit for q in written if q is not None and q.unit), "m")
    here = table.corners[row]
    own = [split_quantity(_value(text)) for text in (here.x, here.y)]
    x, y = (q.unit if q is not None and q.unit else known for q in own)
    return x, y


def _lengths(point: Sequence[float], units: Sequence[str]) -> Any:
    """Write a point in metres in the units given."""
    values = []
    for metres, unit in zip(point, units, strict=True):
        number = convert(repr(float(metres)), "m", unit)
        values.append(f"{metres:.12g} m" if number is None else f"{number} {unit}")
    return flow(values)


def _items(value: Any) -> bool:
    return isinstance(value, Sequence) and not isinstance(value, str) and len(value) > 0


def _is_point(value: Any) -> bool:
    return (
        _items(value) and len(value) == 2 and all(isinstance(v, str | int | float) for v in value)
    )


def _is_segment(value: Any) -> bool:
    return (
        isinstance(value, Mapping)
        and set(value) <= {"to", "through", "name"}
        and _is_point(value.get("to"))
        and (value.get("through") is None or _items(value.get("through")))
    )


def _on_a_line(value: Any) -> str:
    return "" if value is None else ", ".join(map(str, value))


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _value(text: str) -> Any:
    """Write a cell as the model does: a bare number as a number, the rest as text."""
    return join_quantity(text, "")


def _values(text: str) -> list[Any]:
    """Split a point at its commas, those inside brackets left alone."""
    return [_value(item) for item in builder.split_values(text) if item]


def _plain(value: Any) -> Any:
    return value if isinstance(value, int | float) else str(value)
