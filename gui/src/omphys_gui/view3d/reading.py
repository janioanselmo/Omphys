"""Read a field at a place, and find where it is largest and smallest (no Qt, no plotter).

A value comes from the shape functions of the element that has the place, between the values that
the files hold at the mesh nodes: never from a colour. The place is always that of the geometry as
built, also when it is seen deformed.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from omphys_gui.model.language import tr
from omphys_gui.model.results import AXES, ResultField
from omphys_gui.model.shown_units import Scale, by_size
from omphys_gui.model.units import unit_sign

CELL = "omphys_cell"
"""Cell array with the number that each cell drawn, cut or not, has in the mesh of the field."""

NEAR = 1e-7
"""A place this near a cell or a node, in diagonals of the geometry, is on it."""

SAME = 1e-9
"""Values this near, beside the largest of the field, are the same: the rest is round-off."""

INSIDE = 1e-10
"""How far out of an element, in sizes of its own, a place is still in it: round-off."""

BENT = math.radians(20)
"""How far the geometry turns at a node to be a corner and not a side of a round shape."""

STRAIGHT = {0: (1,), 1: (2,), 2: (3, 4), 3: (4, 5, 6, 8)}
"""How many nodes a cell of each dimension has with none but its corners."""

Point = tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class Spot:
    """A place in the geometry as built.

    Parameters
    ----------
    point : tuple of float
        Where, in m.
    towards : tuple of float, optional
        The centre of the element to read in: where several meet, a field may have a value in
        each. It holds for the mesh of another instant or field too.
    """

    point: Point
    towards: Point | None = None


@dataclass(frozen=True, slots=True)
class Reading:
    """What a field is at a place, in SI.

    Parameters
    ----------
    spot : Spot
        The place, with the centre of the element read.
    cell : int
        The element read.
    parts : tuple of float
        The value, or the components of a vector.
    node : bool
        Whether the place is a mesh node, where nothing is interpolated.
    own : bool
        Whether each element has values of its own, so that the field may jump between them.
    whole : bool
        Whether the element has one value.
    linear : bool
        Whether the file holds the field linear between the nodes.
    others : tuple of tuple of float
        The values in the other elements that meet there, if any is different.
    """

    spot: Spot
    cell: int
    parts: tuple[float, ...]
    node: bool
    own: bool
    whole: bool
    linear: bool
    others: tuple[tuple[float, ...], ...] = ()

    def scalar(self, component: int | None) -> float:
        """Return the value that is coloured: a component or the magnitude, or the scalar."""
        return scalar(self.parts, component)


@dataclass(frozen=True, slots=True)
class Extreme:
    """The largest or the smallest value of what is shown.

    Parameters
    ----------
    value : float
        In SI.
    spot : Spot
        One place that has it.
    cell : int
        A cell of the mesh that has it.
    elsewhere : bool
        Whether another place has it too.
    corner : {"", "inner", "outer"}
        Whether there is a corner in the elements of the place, into the body or out of it.
    """

    value: float
    spot: Spot
    cell: int
    elsewhere: bool
    corner: str


def scalar(parts: Sequence[float], component: int | None) -> float:
    """Return the value that is coloured: a component or the magnitude, or the scalar itself."""
    if len(parts) == 1:
        return parts[0]
    return math.hypot(*parts) if component is None else parts[component]


def cells_near(mesh: Any, low: Any, high: Any, reach: float) -> list[int]:
    """Return the cells whose box, a little larger, meets the box from ``low`` to ``high``."""
    import numpy as np

    if not mesh.n_cells:
        return []
    order = np.asarray(mesh.GetCells().GetConnectivityArray())
    starts = np.asarray(mesh.GetCells().GetOffsetsArray())
    counts = np.diff(starts)
    points, left = np.asarray(mesh.points), np.arange(mesh.n_cells)
    for axis in range(3):
        many = counts[left]
        if not len(left):
            break
        ends = np.cumsum(many)
        held = order
        if len(left) < mesh.n_cells:
            held = order[np.repeat(starts[left] - ends + many, many) + np.arange(ends[-1])]
        along = points[held, axis]
        least = np.minimum.reduceat(along, ends - many)
        most = np.maximum.reduceat(along, ends - many)
        room = reach + 0.2 * (most - least)  # a curved side goes out of the box of its nodes
        left = left[(least - room <= high[axis]) & (low[axis] <= most + room)]
    return [int(cell) for cell in left]


def _weights(cell: Any, point: Point, reach: float) -> list[float] | None:
    """Return the shape functions of a cell at a point; ``None`` if it is not in the cell."""
    import vtk  # type: ignore[import-untyped]

    closest, natural = [0.0] * 3, [0.0] * 3
    weights = [0.0] * cell.GetNumberOfPoints()
    far = vtk.mutable(0.0)
    found = cell.EvaluatePosition(point, closest, vtk.mutable(0), natural, far, weights)
    return weights if found >= 0 and float(far) <= reach**2 else None


def _holds(cell: Any, point: Point) -> bool:
    """Whether a place is in a cell as the solver sees it, and not a little out of it.

    A cell of VTK of a higher order takes as its own what is up to a thousandth out of it.
    """
    import vtk

    closest, natural = [0.0] * 3, [0.0] * 3
    weights = [0.0] * cell.GetNumberOfPoints()
    far = vtk.mutable(0.0)
    if cell.EvaluatePosition(point, closest, vtk.mutable(0), natural, far, weights) < 0:
        return False
    flat = cell.GetCellDimension() == 3 or float(far) <= (INSIDE**2) * cell.GetLength2()
    return bool(flat and cell.GetParametricDistance(natural) <= INSIDE)


def _nodes(cell: Any) -> list[int]:
    return [int(cell.GetPointId(i)) for i in range(cell.GetNumberOfPoints())]


def _centre(mesh: Any, cell: int) -> Point:
    import numpy as np

    x, y, z = np.asarray(mesh.points)[_nodes(mesh.GetCell(cell))].mean(axis=0).tolist()
    return x, y, z


def jumps(mesh: Any, field: ResultField) -> bool:
    """Whether each cell has values of its own: a stress, a flux, a contact resistance."""
    if field.name in mesh.cell_data:
        return True
    return bool(mesh.n_cells > 1 and mesh.n_points == len(mesh.cell_connectivity))


def read_at(mesh: Any, field: ResultField, spot: Spot) -> Reading | None:
    """Return a field at a place; ``None`` where the field is not.

    Parameters
    ----------
    mesh : pyvista.UnstructuredGrid
        The frame, not cut nor deformed (:func:`~omphys_gui.view3d.results.load_frame`).
    field : ResultField
        The field it holds.
    spot : Spot
        The place.
    """
    import numpy as np

    reach = NEAR * mesh.length
    whole = field.name in mesh.cell_data
    data = np.asarray((mesh.cell_data if whole else mesh.point_data)[field.name], dtype=float)
    data = data.reshape(len(data), -1)
    found: dict[int, tuple[float, ...]] = {}
    for number in cells_near(mesh, spot.point, spot.point, reach):
        cell = mesh.GetCell(number)
        weights = _weights(cell, spot.point, reach)
        if weights is not None:
            own = data[number] if whole else np.asarray(weights) @ data[_nodes(cell)]
            found[number] = tuple(own.tolist())
    if not found:
        return None
    centres = {number: _centre(mesh, number) for number in found}
    towards = spot.towards
    chosen = min(found, key=lambda n: 0.0 if towards is None else math.dist(centres[n], towards))
    parts = found[chosen]
    cell = mesh.GetCell(chosen)
    corners = np.asarray(mesh.points)[_nodes(cell)]
    size = float(np.nanmax(np.abs(data), initial=0.0))
    return Reading(
        Spot(spot.point, centres[chosen]),
        chosen,
        parts,
        node=bool((np.linalg.norm(corners - spot.point, axis=1) <= reach).any()),
        own=jumps(mesh, field),
        whole=whole,
        linear=cell.GetNumberOfPoints() in STRAIGHT[cell.GetCellDimension()],
        others=tuple(own for number, own in found.items() if number != chosen)
        if any(math.dist(own, parts) > SAME * size for own in found.values())
        else (),
    )


def moved_by(mesh: Any, array: str, cell: int, point: Point) -> Point:
    """Return a vector of the nodes, as the displacement, at a point of a cell."""
    import numpy as np

    held = mesh.GetCell(cell)
    weights = _weights(held, point, math.inf) or []
    x, y, z = (np.asarray(weights) @ np.asarray(mesh.point_data[array])[_nodes(held)]).tolist()
    return x, y, z


def hit(
    drawn: Any, still: Any, start: Point, end: Point, reach: float
) -> tuple[float, Spot] | None:
    """Return where a line of sight first meets what is drawn, in the geometry as built.

    Parameters
    ----------
    drawn, still : pyvista.DataSet
        What is drawn, and the same before it was deformed.
    start, end : tuple of float
        The line, from the eye on.
    reach : float
        How near it passes to a line that is drawn to meet it, in m.

    Returns
    -------
    (float, Spot) or None
        How far along the line, from 0 to 1, and the place.
    """
    import numpy as np
    import vtk

    if not drawn.n_cells:
        return None
    locator = vtk.vtkStaticCellLocator()
    locator.SetDataSet(drawn)
    locator.BuildLocator()
    far, sub, number = vtk.mutable(0.0), vtk.mutable(0), vtk.mutable(-1)
    place, natural = [0.0] * 3, [0.0] * 3
    # Without the reach first: within it a neighbour could be given for the cell that is met.
    for near in (NEAR * drawn.length, reach):
        if locator.IntersectWithLine(start, end, near, far, place, natural, sub, number):
            break
    else:
        return None
    cell = drawn.GetCell(int(number))
    if near == reach and cell.GetCellDimension() > 1:
        return None  # beside the body
    weights = _weights(cell, (place[0], place[1], place[2]), math.inf)
    if weights is None:
        return None
    x, y, z = (np.asarray(weights) @ np.asarray(still.points)[_nodes(cell)]).tolist()
    return float(far), Spot((x, y, z))


def extremes(
    mesh: Any, cut: Any, field: ResultField, component: int | None
) -> tuple[Extreme, Extreme] | None:
    """Return the largest and the smallest value of what is shown; ``None`` if all is one value.

    Parameters
    ----------
    mesh : pyvista.UnstructuredGrid
        The frame.
    cut : pyvista.DataSet
        What of it is shown, not deformed, with :data:`CELL`.
    field : ResultField
        The field.
    component : int or None
        The component of a vector; ``None`` for the magnitude.
    """
    import numpy as np

    if not cut.n_points or not cut.n_cells:
        return None
    whole = field.name in cut.cell_data
    data = np.asarray(cut[field.name], dtype=float)
    if data.ndim > 1:
        data = np.linalg.norm(data, axis=1) if component is None else data[:, component]
    if not np.isfinite(data).any():
        return None
    low, high = float(np.nanmin(data)), float(np.nanmax(data))
    size = max(abs(low), abs(high))
    if high - low <= SAME * size:
        return None
    places = np.asarray(cut.cell_centers().points if whole else cut.points)
    both = []
    for value, at in ((high, int(np.nanargmax(data))), (low, int(np.nanargmin(data)))):
        same = places[np.abs(data - value) <= SAME * size]
        x, y, z = places[at].tolist()
        around = at if whole else cut.point_cell_ids(at)[0]
        own = int(np.asarray(cut.cell_data[CELL])[around])
        both.append(
            Extreme(
                value,
                Spot((x, y, z), _centre(mesh, own)),
                own,
                elsewhere=bool(
                    (np.linalg.norm(same - places[at], axis=1) > NEAR * mesh.length).any()
                ),
                corner=corner_near(mesh, (x, y, z)),
            )
        )
    return both[0], both[1]


def corner(mesh: Any, point: Point) -> str:
    """Return whether a node is a corner of the body: ``inner``, ``outer`` or, if not, empty.

    By the angle that the cells which meet there fill: half of a turn on a flat side, less on a
    corner that goes out, more on one that goes in. A place between the nodes is none.
    """
    import numpy as np

    reach = NEAR * mesh.length
    near = cells_near(mesh, point, point, reach)
    if not near:
        return ""
    parts = mesh.extract_cells(near).triangulate()
    points, filled, across = np.asarray(parts.points), 0.0, 0
    for number in range(parts.n_cells):
        nodes = points[_nodes(parts.GetCell(number))]
        here = np.linalg.norm(nodes - point, axis=1) <= reach
        if len(nodes) < 3 or here.sum() != 1:
            continue
        across = len(nodes) - 1
        sides = nodes[~here] - point
        sides = sides / np.linalg.norm(sides, axis=1)[:, None]
        if across == 2:
            filled += math.acos(max(-1.0, min(1.0, float(sides[0] @ sides[1]))))
        else:  # the solid angle of a tetrahedron (Van Oosterom and Strackee, 1983)
            a, b, c = sides
            filled += 2.0 * math.atan2(
                abs(float(np.dot(a, np.cross(b, c)))), 1.0 + float(a @ b + b @ c + c @ a)
            )
    if not across:
        return ""
    flat, bent = (math.pi, BENT) if across == 2 else (2.0 * math.pi, 2.0 * BENT)
    if filled >= 2.0 * flat - bent or abs(filled - flat) <= bent:
        return ""
    return "inner" if filled > flat else "outer"


def corner_near(mesh: Any, point: Point) -> str:
    """Return the :func:`corner` that the elements of a place have, an inner one first.

    A value that grows at a corner is often largest at the node beside it.
    """
    import numpy as np

    reach = NEAR * mesh.length
    nodes: set[Point] = set()
    for number in cells_near(mesh, point, point, reach):
        cell = mesh.GetCell(number)
        if _weights(cell, point, reach) is not None:
            nodes |= {(x, y, z) for x, y, z in np.asarray(mesh.points)[_nodes(cell)].tolist()}
    if not nodes:
        return ""
    ends = np.asarray(sorted(nodes))
    around = mesh.extract_cells(cells_near(mesh, ends.min(axis=0), ends.max(axis=0), reach))
    kinds = {corner(around, node) for node in nodes}
    return next((kind for kind in ("inner", "outer") if kind in kinds), "")


def grows(field: ResultField) -> bool:
    """Whether a field comes from the slopes of the solution, which a corner may leave unbounded.

    A stress and a flux do; what the physics solves for, and its rates, stay bounded.
    """
    solved = field.stem.endswith(f"_{field.physics}")
    return not solved and field.name not in ("velocity", "acceleration")


# ---------------------------------------------------------------------- in words
def length_scale(bounds: Sequence[float]) -> Scale:
    """Return the unit for the places of a geometry."""
    return by_size("m", max(map(abs, bounds)))


def axes_of(bounds: Sequence[float]) -> int:
    """Return how many coordinates tell a place: 2 in a flat geometry."""
    return max((a + 1 for a in range(3) if bounds[2 * a] < bounds[2 * a + 1]), default=1)


def place_text(
    point: Point, bounds: Sequence[float], *, names: bool = True, axes: Sequence[str] = AXES
) -> str:
    """Return a place as it is read (``x = 12 mm, y = 5 mm``) or typed (``12 mm, 5 mm``)."""
    length = length_scale(bounds)
    sign = unit_sign(length.unit) if names else length.unit
    told = []
    for axis in range(axes_of(bounds)):
        value = length.value(point[axis])
        if abs(value) < 1e-9 * length.value(max(map(abs, bounds))):
            value = 0.0
        told.append((f"{axes[axis]} = " if names else "") + f"{value:.5g} {sign}")
    return ", ".join(told)


def probe_place(mesh: Any, spot: Spot, dimension: int = 0) -> tuple[str, ...]:
    """Return a place as the ``point`` of a probe of the model: short, and in the body.

    A place on a side that is not along an axis may be out of the body once it is rounded, and
    the solver refuses a probe there: it goes then a little into the element, by no more than a
    hundredth of the way to its centre.

    Parameters
    ----------
    mesh : pyvista.UnstructuredGrid
        The frame it was read in.
    spot : Spot
        The place, with the centre of its element.
    dimension : int, optional
        How many coordinates the model has; by default, those of a geometry with these bounds.
    """
    length = length_scale(mesh.bounds)
    count = dimension or axes_of(mesh.bounds)
    centre = spot.towards or spot.point
    size = math.dist(spot.point, centre)
    low, high = ([at + way * size / 50 for at in spot.point] for way in (-1, 1))
    near = cells_near(mesh, low, high, NEAR * mesh.length)
    texts: tuple[str, ...] = ()
    for digits in range(3, 13):
        for inwards in (0.0, 1e-3, 1e-2):
            aimed = [at + inwards * (to - at) for at, to in zip(spot.point, centre, strict=True)]
            texts = tuple(_length_text(value, length, digits, mesh.length) for value in aimed)
            x, y, z = (float(text.split(" ")[0]) / length.factor for text in texts)
            if math.dist((x, y, z), aimed) <= max(1e-3 * size, NEAR * mesh.length) and any(
                # VTK gives the same object for each cell of a kind: one at a time
                _holds(mesh.GetCell(cell), (x, y, z))
                for cell in near
            ):
                return texts[:count]
    return texts[:count]


def _length_text(value: float, length: Scale, digits: int, size: float) -> str:
    told = 0.0 if abs(value) < SAME * size else length.value(value)
    return f"{told:.{digits}g} {length.unit}"


def value_text(value: float, field: ResultField, shown: Scale, digits: int = 6) -> str:
    """Return a value in the unit shown; a mode shape has none."""
    sign = "" if field.modes else unit_sign(shown.label(field.unit))
    return f"{shown.value(value):.{digits}g} {sign}".rstrip()


def reading_text(
    reading: Reading,
    field: ResultField,
    component: int | None,
    shown: Scale,
    bounds: Sequence[float],
    degree: int = 1,
) -> str:
    """Return what was read, where, and how exact it is.

    ``degree`` is that of the elements the field was solved with.
    """
    parts = reading.parts
    text = tr("{0}: {1} {2}").format(
        place_text(reading.spot.point, bounds, axes=field.axes),
        field.quantity(component),
        value_text(scalar(parts, component), field, shown),
    )
    if 1 < len(parts) <= 3:
        seen = parts[
            : max(axes_of(bounds), 1 + max((i for i, v in enumerate(parts) if v), default=0))
        ]
        each = ", ".join(f"{field.axes[i]} {shown.value(v):.6g}" for i, v in enumerate(seen))
        text += f" ({each})"
    text += "."
    if field.modes:
        text += " " + tr("A mode shape has any scale.")
    if reading.whole:
        text += " " + tr("The element has one value.")
    elif reading.node:
        text += " " + tr("At a mesh node.")
    else:
        text += " " + tr("Interpolated in the element, between its nodes.")
        solved = degree - 1 if reading.own and grows(field) else degree
        if solved > (1 if reading.linear else 2):
            text += " " + tr(
                "It was solved with degree {0}: between nodes, a probe of the model is more exact."
            ).format(degree)
        elif grows(field) and len(parts) == 1:
            # As the von Mises stress: a root of components, which the solver takes at the place.
            text += " " + tr("Between nodes, a probe of the model is more exact.")
    values = [scalar(own, component) for own in reading.others]
    low, high = (value_text(end(values, default=0.0), field, shown) for end in (min, max))
    here = value_text(reading.scalar(component), field, shown)
    if values and not here == low == high:
        text += " " + (
            tr("The field jumps here: this is the {0} side, the other has {1}.").format(
                side(reading.spot, field.axes), low
            )
            if low == high
            else tr(
                "The field jumps here: this is the {0} side, the others have {1} to {2}."
            ).format(side(reading.spot, field.axes), low, high)
        )
    elif reading.own and not reading.whole:
        text += " " + tr("Each element has values of its own: this is the one outlined.")
    return text


def side(spot: Spot, axes: Sequence[str] = AXES) -> str:
    """Return on which side of a place its element is: ``+x``, or ``-x +y`` between two."""
    assert spot.towards is not None
    way = [there - here for here, there in zip(spot.point, spot.towards, strict=True)]
    most = max(map(abs, way))
    return " ".join(
        f"{'+' if step > 0 else '-'}{axes[axis]}"
        for axis, step in enumerate(way)
        if abs(step) > 0.4 * most
    )


def extremes_text(
    found: tuple[Extreme, Extreme] | None,
    field: ResultField,
    shown: Scale,
    bounds: Sequence[float],
    *,
    cut: bool,
    degree: int = 1,
) -> str:
    """Return the largest and the smallest value shown, where they are, and when to doubt them."""
    if found is None:
        return tr("The field has one value everywhere in what is shown.")
    texts = [tr("In the part shown.")] if cut else []
    for one, words in zip(
        found, (tr("Largest: {0} at {1}"), tr("Smallest: {0} at {1}")), strict=True
    ):
        text = words.format(
            value_text(one.value, field, shown),
            place_text(one.spot.point, bounds, axes=field.axes),
        )
        texts.append(text + (tr(" and elsewhere.") if one.elsewhere else "."))
        steep = abs(one.value) == max(abs(e.value) for e in found)
        if one.corner and steep and grows(field):
            texts.append(
                tr("An inner corner is there: with a finer mesh it may grow without end.")
                if one.corner == "inner"
                else tr("A corner is there: if the body is held at it, a finer mesh may raise it.")
            )
    if degree > 1:
        texts.append(tr("Looked for at the mesh nodes."))
    return " ".join(texts)
