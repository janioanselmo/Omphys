"""A closed outline of lines drawn point by point: what it holds and what it writes (ADR 0066).

The sheet of :mod:`omphys_gui.qt.drawing` shows it. Here is where a point goes: to the corners
that exist, in line with them, or on a grid that suits the zoom; how a typed length or place is
read; why a line is refused; and the shape that is written, a ``polygon``, ``extrude`` or
``revolve`` with ``points``. No Qt and no Gmsh: nothing here waits for the geometry preview.

Points are in m, in the plane of the drawing: (x, y), or (r, z) where the shape is turned about
an axis.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Any

from omphys_gui.model import builder, outline_edit
from omphys_gui.model.builder import SHAPES, SOURCE
from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.geometry import NO_TAG, Preview, stacked
from omphys_gui.model.language import tr
from omphys_gui.model.messages import in_language
from omphys_gui.model.placing import Handle, round_step, typed
from omphys_gui.model.transforms import dimension, length_unit
from omphys_gui.model.units import convert, split_quantity

Point = tuple[float, float]
Line = tuple[Point, Point]

UNITS = ("um", "mm", "cm", "m")
"""The units offered to draw in."""

GRID_PX = 16
"""The lines of the grid are this far apart on the screen, or more."""
POINT_PX = 10
"""A corner takes the pointer this close to it."""
ALIGN_PX = 6
"""The pointer goes in line with a corner this close to it."""
TURN = math.radians(15)
"""A length typed goes in steps of this angle, the nearest to the pointer."""

SAME = 1e-7
"""Points closer than this, in m, are one: as the core has it."""
_FINEST, _COARSEST = 1.3e-8, 1e3  # m per pixel
_FLAT = 1e-9  # area over the square of the perimeter

_TWO_NUMBERS = re.compile(
    r"\s*([-+]?(?:\d+(?:[.,]\d+)?|[.,]\d+))\s+([-+]?(?:\d+(?:[.,]\d+)?|[.,]\d+))\s*([^\d\s.,+-].*)?$"
)
"""Two numbers with only a space between them, and a unit for both."""


class DrawingError(Exception):
    """Why a point cannot be put there, or the outline cannot be closed, in words for the user."""


# ---------------------------------------------------------------------- what can be drawn
def kinds(space: Any) -> tuple[str, ...]:
    """Return the shapes that a drawing can make in a model's ``geometry.space``."""
    if not space:
        return ("polygon",)
    count = dimension(space)
    return {1: (), 2: ("polygon",)}.get(count, ("extrude", "revolve"))


def is_turned(primitive: str, space: Any) -> bool:
    """Whether the plane is (r, z), with nothing at r < 0."""
    return primitive == "revolve" or str(space or "").endswith("axisymmetric")


def unit_of(document: ModelDocument) -> str:
    """Return the unit to draw in: that of the first length of the geometry, or ``cm``."""
    return length_unit(document.value(SOURCE))


def factor(unit: str) -> float:
    """Return the metres in a unit of length."""
    return float(convert("1", unit, "m") or 1)


def number(metres: float, unit: str) -> str:
    """Write a length as a number of a unit.

    Examples
    --------
    >>> number(0.1 + 0.2, "cm"), number(-0.0, "mm")
    ('30', '0')
    """
    return f"{round(metres / factor(unit), 12) + 0.0:.10g}"


def shown(metres: float, unit: str, step: float) -> float:
    """Round a length to what is worth reading: three decimals, or more where the grid is finer.

    Parameters
    ----------
    metres : float
        The length (m).
    unit : str
        The unit to show it in.
    step : float
        The step of the grid, in that unit.

    Examples
    --------
    >>> shown(0.0538516, "cm", 0.5), shown(0.0123456789, "m", 0.0001), shown(4e-6, "m", 1)
    (5.385, 0.01235, 4e-06)
    """
    value = float(number(metres, unit))
    decimals = max(3, 1 - math.floor(math.log10(step)))
    return round(value, decimals) or float(f"{value:.3g}")


# ---------------------------------------------------------------------- the paper
@dataclass(frozen=True, slots=True)
class Paper:
    """The part of the plane that is on the screen.

    Parameters
    ----------
    width, height : float
        Its size, in pixels.
    centre : tuple of float
        The point in its middle (m).
    per_pixel : float
        How many metres a pixel is.
    """

    width: float
    height: float
    centre: Point = (0.0, 0.0)
    per_pixel: float = 1e-3

    @classmethod
    def around(cls, points: Iterable[Point], width: float, height: float) -> Paper:
        """Return the paper that shows some points with room about them."""
        xs, ys = zip(*points, strict=True)
        wide, high = max(xs) - min(xs), max(ys) - min(ys)
        per = max(wide / max(width, 1), high / max(height, 1)) / 0.7
        middle = ((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2)
        return cls(width, height, middle, min(max(per, _FINEST), _COARSEST))

    def at(self, px: float, py: float) -> Point:
        """Return the point of the plane under a pixel, counted from the upper left corner."""
        return (
            self.centre[0] + (px - self.width / 2) * self.per_pixel,
            self.centre[1] - (py - self.height / 2) * self.per_pixel,
        )

    def pixel(self, point: Point) -> Point:
        """Return where a point of the plane shows."""
        return (
            self.width / 2 + (point[0] - self.centre[0]) / self.per_pixel,
            self.height / 2 - (point[1] - self.centre[1]) / self.per_pixel,
        )

    def zoomed(self, by: float, px: float, py: float) -> Paper:
        """Return the paper ``by`` times closer, with what is under a pixel left there."""
        per = min(max(self.per_pixel / by, _FINEST), _COARSEST)
        x, y = self.at(px, py)
        middle = (
            x - (px - self.width / 2) * per,
            y + (py - self.height / 2) * per,
        )
        return replace(self, centre=middle, per_pixel=per)

    def moved(self, dx: float, dy: float) -> Paper:
        """Return the paper dragged by some pixels."""
        x, y = self.centre
        return replace(self, centre=(x - dx * self.per_pixel, y + dy * self.per_pixel))

    def shows(self, point: Point, margin: float = 0.0) -> bool:
        """Whether a point is on the paper, this many pixels or more inside its edges."""
        x, y = self.pixel(point)
        return margin <= x <= self.width - margin and margin <= y <= self.height - margin

    def step(self, unit: str) -> float:
        """Return the step of the grid, in a unit: 1, 2 or 5 of a power of ten."""
        return round_step(GRID_PX * self.per_pixel / factor(unit))


# ---------------------------------------------------------------------- what is there already
@dataclass(frozen=True, slots=True)
class Ground:
    """The geometry that there is, seen from above, to draw over.

    Parameters
    ----------
    lines : tuple of Line
        Its edges.
    corners : tuple of Point
        The points where they meet, or turn.
    areas : tuple
        The place of a region among the names in order (-1 for a shape in no region) and a
        triangle of it, for a flat model.
    """

    lines: tuple[Line, ...] = ()
    corners: tuple[Point, ...] = ()
    areas: tuple[tuple[int, tuple[Point, Point, Point]], ...] = ()


def ground_of(preview: Preview | None, hidden: Iterable[int] = ()) -> Ground:
    """Return the edges of the geometry of a preview, without the cells hidden in the view."""
    if preview is None or preview.dimension < 2:
        return Ground()
    out = set(hidden)
    unused = set(preview.cells_unused())
    order = {tag: i for i, tag in enumerate(sorted(preview.region_tags.values()))}
    faces: dict[tuple[int, int], list[int]] = defaultdict(list)
    areas = []
    for cell, points in enumerate(preview.cells):
        if len(points) != 3 or cell in out:
            continue
        for a, b in pairwise((*points, points[0])):
            faces[(min(a, b), max(a, b))].append(preview.entity[cell])
        if preview.dimension == 2:
            tag = preview.region[cell]
            place = -1 if cell in unused or tag == NO_TAG else order.get(tag, -1)
            p, q, r = (_flat(preview.points[i]) for i in points)
            areas.append((place, (p, q, r)))
    edges = [edge for edge, found in faces.items() if len(found) == 1 or len(set(found)) > 1]
    lines = {
        (min(a, b), max(a, b))
        for a, b in ((_flat(preview.points[i]), _flat(preview.points[j])) for i, j in edges)
        if math.dist(a, b) > SAME
    }
    return Ground(tuple(sorted(lines)), _corners(preview, edges), tuple(areas))


def _flat(point: Sequence[float]) -> Point:
    return (round(point[0], 12) + 0.0, round(point[1], 12) + 0.0)


def _corners(preview: Preview, edges: Sequence[tuple[int, int]]) -> tuple[Point, ...]:
    """Return where edges meet or turn; the points along a circle turn by less and are none."""
    near: dict[int, list[int]] = defaultdict(list)
    for a, b in edges:
        near[a].append(b)
        near[b].append(a)
    curves: dict[int, set[int]] = defaultdict(set)
    if preview.dimension == 2:
        for cell, points in enumerate(preview.cells):
            if len(points) == 2:
                for point in points:
                    curves[point].add(preview.entity[cell])
    found = set()
    for point, others in near.items():
        sharp = len(others) != 2
        if not sharp:
            here, before, after = (preview.points[i] for i in (point, *others))
            u = [h - b for h, b in zip(here, before, strict=True)]
            v = [a - h for a, h in zip(after, here, strict=True)]
            along = sum(a * b for a, b in zip(u, v, strict=True))
            sharp = along < 0.6 * math.hypot(*u) * math.hypot(*v)  # more than 53 degrees
        if sharp or len(curves[point]) > 1:
            found.add(_flat(preview.points[point]))
    return tuple(sorted(found))


# ---------------------------------------------------------------------- snapping
@dataclass(frozen=True, slots=True)
class Snap:
    """Where the pointer goes.

    Parameters
    ----------
    point : tuple of float
        The place (m).
    on_corner : bool
        Whether it is a corner that exists, of the geometry or the first of the outline.
    guides : tuple of Point
        The corners it is in line with, across or up.
    """

    point: Point
    on_corner: bool = False
    guides: tuple[Point, ...] = ()


def snap(
    paper: Paper,
    px: float,
    py: float,
    unit: str,
    drawn: Sequence[Point] = (),
    corners: Sequence[Point] = (),
    *,
    turned: bool = False,
) -> Snap:
    """Return where the pointer goes: a corner, else in line with one, else on the grid.

    Parameters
    ----------
    paper : Paper
        What is on the screen.
    px, py : float
        The pixel under the mouse.
    unit : str
        The unit of the grid.
    drawn : sequence of Point
        The points of the outline.
    corners : sequence of Point
        Those of the geometry there is (:attr:`Ground.corners`).
    turned : bool
        Whether the points are (r, z): none goes to r < 0.
    """
    first = drawn[:1] if len(drawn) > 2 else ()
    near = [
        (away, point)
        for point in (*first, *corners)
        if (away := math.dist(paper.pixel(point), (px, py))) <= POINT_PX
        and not (turned and point[0] < 0)
    ]
    if near:
        return Snap(min(near)[1], on_corner=True)
    exact = paper.at(px, py)
    size = paper.step(unit) * factor(unit)
    place, guides = [], []
    for axis in (0, 1):
        # The last point drawn is the first asked: in line with it is horizontal or vertical.
        found = min(
            (*reversed(drawn), *corners),
            key=lambda p, axis=axis: abs(p[axis] - exact[axis]),  # type: ignore[misc]
            default=None,
        )
        if found is not None and abs(found[axis] - exact[axis]) <= ALIGN_PX * paper.per_pixel:
            place.append(found[axis])
            guides.append(found)
        else:
            place.append(_on_grid(exact[axis], size))
    x, y = place
    return Snap((max(x, 0.0) if turned else x, y), guides=tuple(guides))


def stepped(point: Point, way: Point, paper: Paper, unit: str, *, turned: bool = False) -> Point:
    """Return the next place of the grid from a point, a step (or more) across or up."""
    size = paper.step(unit) * factor(unit)
    x, y = (
        _on_grid(value + by * size, size) if by else value
        for value, by in zip(point, way, strict=True)
    )
    return (max(x, 0.0) if turned else x, y)


def _on_grid(value: float, size: float) -> float:
    return float(f"{round(value / size) * size:.12g}") + 0.0


# ---------------------------------------------------------------------- typing
@dataclass(frozen=True, slots=True)
class Typed:
    """What a text means: the length of the next line, or the place of the next point (m)."""

    length: float | None = None
    point: Point | None = None


def read_typed(text: str, unit: str) -> Typed:
    """Read a length, ``6`` or ``25 mm``, or a place, ``6, 1`` or ``6 1``.

    A comma between two digits is a decimal one (``2,5``); between two values it has a space
    after it. A number without a unit has that of the other, or the one drawn in.

    Raises
    ------
    DrawingError
        If the text is neither.

    Examples
    --------
    >>> read_typed("2,5", "cm"), read_typed("6, 1", "cm")
    (Typed(length=0.025, point=None), Typed(length=None, point=(0.06, 0.01)))
    >>> read_typed("6 1 mm", "cm").point
    (0.006, 0.001)
    """
    spaced = _TWO_NUMBERS.match(text)
    if spaced is not None:
        items = [f"{spaced[1]} {spaced[3] or ''}".strip(), f"{spaced[2]} {spaced[3] or ''}"]
    elif ";" in text:
        items = [item.strip() for item in text.split(";")]
    else:
        items = builder.split_values(text)
    if len(items) not in (1, 2):
        raise DrawingError(tr("Type one length (6) or two coordinates (6, 1)"))
    bare = [split for item in items if (split := split_quantity(_pointed(item)))]
    known = next((split.unit for split in bare if split.unit), unit)
    values = [_metres(item, known) for item in items]
    if len(values) == 1:
        if values[0] <= SAME:
            raise DrawingError(tr("A length is more than zero"))
        return Typed(length=values[0])
    return Typed(point=(values[0], values[1]))


def _pointed(text: str) -> str:
    """Write a decimal comma as a point, as the fields that move a shape do."""
    return typed(Handle("x", ""), text).strip()


def _metres(text: str, unit: str) -> float:
    split = split_quantity(_pointed(text))
    metres = convert(split.number, split.unit or unit, "m") if split is not None else None
    if metres is None or not abs(float(metres)) < 1e9:
        if builder.two_ways(text):
            raise DrawingError(tr(builder.TWO_WAYS).format(text))
        raise DrawingError(tr("{0!r} is not a length: type a number, as 6 or 25 mm").format(text))
    return float(metres)


# ---------------------------------------------------------------------- the outline
@dataclass(frozen=True, slots=True)
class Target:
    """Where the next point would go.

    Parameters
    ----------
    point : Point
        The place (m).
    closes : bool
        Whether it is the first point, which ends the drawing.
    problem : str
        Why it cannot go there; empty when it can.
    side : int
        The side in the way, from 0; -1 for none.
    """

    point: Point
    closes: bool = False
    problem: str = ""
    side: int = -1


class Drawing:
    """An outline being drawn.

    Parameters
    ----------
    primitive : str
        The shape it is to be: ``polygon``, ``extrude`` or ``revolve``.
    unit : str
        The unit of the grid, of what is typed and of what is written.
    turned : bool
        Whether its points are (r, z).
    """

    def __init__(self, primitive: str, unit: str = "cm", *, turned: bool = False) -> None:
        self.primitive = primitive
        self.unit = unit
        self.turned = turned
        self.points: list[Point] = []
        self.closed = False
        self.pointer: Snap | None = None
        """Where the pointer is, by the mouse or the arrow keys."""

    @property
    def axes(self) -> tuple[str, str]:
        """The names of the two coordinates."""
        return ("r", "z") if self.turned else ("x", "y")

    def target(self, text: str = "") -> Target | None:
        """Return where the next point would go, by a text or else by the pointer.

        Raises
        ------
        DrawingError
            If the text cannot be read, or a length has nowhere to start or to go.
        """
        if not text.strip():
            return None if self.pointer is None else self._judged(self.pointer.point)
        meant = read_typed(text, self.unit)
        if meant.point is not None:
            return self._judged(meant.point)
        assert meant.length is not None
        if not self.points:
            raise DrawingError(tr("The first point has two coordinates: type 0, 0"))
        return self._judged(self._along(meant.length))

    def put(self, text: str = "") -> bool:
        """Put the next point; say whether it closed the outline.

        Raises
        ------
        DrawingError
            If it cannot go there; the outline stays as it was.
        """
        target = self.target(text)
        if target is None:
            raise DrawingError(tr("Show the place with the mouse or the arrow keys, or type it"))
        if target.closes:
            self.close()
            return True
        if target.problem:
            raise DrawingError(target.problem)
        self.points.append(target.point)
        return False

    def back(self) -> bool:
        """Take the last point back; ``False`` when there is none."""
        if not self.points:
            return False
        self.points.pop()
        return True

    def close(self) -> None:
        """Close the outline by a line back to the first point.

        Raises
        ------
        DrawingError
            If it has fewer than three points, crosses itself or has no area.
        """
        if len(self.points) < 3:
            raise DrawingError(tr("An outline has three points or more"))
        fault = self._closing()
        if fault.problem:
            raise DrawingError(fault.problem)
        ring = (self.points[-1], *self.points, self.points[0])
        on_axis = [abs(x) <= SAME for x, _ in ring]
        if self.primitive == "revolve" and any(
            here and not before and not after
            for before, here, after in zip(on_axis, on_axis[1:], on_axis[2:], strict=False)
        ):
            raise DrawingError(
                tr("Only one point is on the axis: draw a side along the axis, or stay off it")
            )
        found = outline_edit.drawing(self.shape())  # as a run reads it
        if found.problem:
            raise DrawingError(in_language(found.problem))
        self.closed = True

    @property
    def area(self) -> float:
        """The area inside the points (m²)."""
        ring = pairwise((*self.points, *self.points[:1]))
        return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in ring)) / 2

    def shape(self) -> dict[str, Any]:
        """Return the shape as the model file has it, without its height or angle."""
        points = [[f"{number(v, self.unit)} {self.unit}" for v in p] for p in self.points]
        return {"primitive": self.primitive, "points": points}

    # ------------------------------------------------------------------ internals
    def _along(self, length: float) -> Point:
        x, y = self.points[-1]
        to = self.pointer
        if to is None or math.dist(to.point, (x, y)) <= SAME:
            raise DrawingError(tr("Show the way of the line with the mouse or an arrow key"))
        angle = math.atan2(to.point[1] - y, to.point[0] - x)
        if not to.on_corner:
            angle = round(angle / TURN) * TURN
        return x + length * round(math.cos(angle), 14), y + length * round(math.sin(angle), 14)

    def _judged(self, point: Point) -> Target:
        """Say whether a line may go from the last point to another."""
        if self.turned and point[0] < -SAME:
            return Target(point, problem=tr("Nothing goes beyond the axis: r is 0 or more"))
        if not self.points:
            return Target(point)
        if len(self.points) > 2 and math.dist(point, self.points[0]) <= SAME:
            return self._closing()
        if math.dist(point, self.points[-1]) <= SAME:
            return Target(point, problem=tr("The last point is there already"))
        return self._crossing(point, 0)

    def _closing(self) -> Target:
        """Say whether the outline may be closed."""
        first = self.points[0]
        ring = list(pairwise((*self.points, first)))
        around = sum(math.dist(a, b) for a, b in ring)
        if self.area <= _FLAT * around**2:
            problem = tr("The points are all on one line: the outline has no area")
            return Target(first, closes=True, problem=problem)
        found = self._crossing(first, 1)
        if not found.problem and _folds(first, self.points[-1], self.points[1]):
            found = replace(found, problem=_over(0), side=0)
        return replace(found, closes=True)

    def _crossing(self, point: Point, start: int) -> Target:
        """Look for a side that a line from the last point meets, from side ``start`` on."""
        last = self.points[-1]
        sides = list(pairwise(self.points))
        for place, (a, b) in enumerate(sides[start:-1], start):
            if _meet(a, b, last, point):
                problem = tr("This line would cross or touch side {0}").format(place + 1)
                return Target(point, problem=problem, side=place)
        if sides and _folds(last, sides[-1][0], point):
            return Target(point, problem=_over(len(sides) - 1), side=len(sides) - 1)
        return Target(point)


def _over(side: int) -> str:
    return tr("This line would go back over side {0}").format(side + 1)


def _folds(middle: Point, a: Point, b: Point) -> bool:
    """Whether the lines from a point to two others run over each other."""
    return _off(a, middle, b) <= SAME or _off(b, middle, a) <= SAME


def _off(point: Point, a: Point, b: Point) -> float:
    """Return the distance of a point to a line between two others."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    square = dx * dx + dy * dy
    t = ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / square if square else 0.0
    t = min(max(t, 0.0), 1.0)
    return math.dist(point, (a[0] + t * dx, a[1] + t * dy))


def _meet(a: Point, b: Point, c: Point, d: Point) -> bool:
    """Whether two lines cross or touch."""
    if min(_off(a, c, d), _off(b, c, d), _off(c, a, b), _off(d, a, b)) <= SAME:
        return True
    return _left(a, b, c) != _left(a, b, d) and _left(c, d, a) != _left(c, d, b)


def _left(a: Point, b: Point, p: Point) -> bool:
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) > 0


# ---------------------------------------------------------------------- writing
def write(document: ModelDocument, drawing: Drawing) -> KeyPath:
    """Add the shape drawn to the model (:func:`builder.add_shape`); return where it is."""
    name = builder.add_shape(document, drawing.primitive)
    path = (*SHAPES, name)
    document.set_value((*path, "points"), stacked(drawing.shape()["points"]))
    return path
