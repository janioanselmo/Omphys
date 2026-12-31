"""The conditions of a model drawn on its geometry, with VTK (no Qt).

Each face with a condition gets a line round it and a disc with the symbol of the condition, which
faces the eye and keeps its size on the screen whatever the zoom. A force, a pressure or a velocity
whose direction is known is drawn as arrows instead, all of them outside the body: one that pushes
ends at the face and one that pulls starts there. What is behind the body is hidden by it.

A condition on many faces is drawn on the largest ones, so that the drawing can still be read.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from omphys_gui.model.conditions import Shown
from omphys_gui.model.geometry import NO_TAG, Preview
from omphys_gui.model.symbols import SYMBOLS, family
from omphys_gui.view3d.handles import _in_front, _matrix
from omphys_gui.view3d.paint import Paint

DISC_PX = 12.0
"""The radius of a disc on the screen."""
ARROW_PX = 44.0
"""How long an arrow is on the screen."""
MOST_FACES = 6
"""Of one condition, how many faces get its symbol; all get the line round them."""
MOST_MARKS = 80
"""In the whole drawing."""
SPREAD = ((0.12, 1), (0.3, 2), (0.6, 3))
"""How many arrows a face gets, by its size beside that of the body; more than these, 4."""
_BESIDE = 0.2
"""The part of a direction along the normal under which an arrow lies beside the face."""
_LINE_PX = 4.0
_NAMES = "omphys-condition"

Row = tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class Mark:
    """A symbol in a place of the geometry.

    Parameters
    ----------
    symbol : str
        Which one.
    place : tuple of float
        The point of the face (m).
    normal : tuple of float
        The way out of the body there, a unit vector.
    way : tuple of float, optional
        Where an arrow points, a unit vector; a disc has none.
    aside : float, optional
        How many discs to the side it is, where several share a place.
    beyond : bool, optional
        Whether it stands off the face, past the arrows that are there.
    """

    symbol: str
    place: Row
    normal: Row
    way: Row | None = None
    aside: float = 0.0
    beyond: bool = False


class Places:
    """Where the symbols of a geometry go: points of its faces, and the way out of the body.

    Parameters
    ----------
    preview : Preview
        The geometry.
    """

    def __init__(self, preview: Preview) -> None:
        import numpy as np

        self.preview = preview
        self._points = np.array(preview.points, dtype=float).reshape(-1, 3)
        self._size = float(np.linalg.norm(np.ptp(self._points, axis=0))) or 1.0
        inner = {cell for pair in preview.touching for cell in pair.cells}
        inner |= {i for i, tag in enumerate(preview.interface) if tag != NO_TAG}
        inner |= set(preview.cells_unused())
        self._outer = [
            i
            for i, dimension in enumerate(preview.cell_dimension)
            if dimension == preview.dimension - 1 and i not in inner
        ]
        self._found: dict[tuple[str, ...], tuple[tuple[int, ...], ...]] = {}
        self.hidden: frozenset[int] = frozenset()
        """The cells that are not drawn: a face of them has no symbol."""
        self._corners: Any = None

    def faces(self, names: tuple[str, ...]) -> tuple[tuple[int, ...], ...]:
        """Return the cells of each face of some boundaries and interfaces, the largest first."""
        if names not in self._found:
            by_face: dict[int, list[int]] = {}
            for kind in ("boundaries", "interfaces"):
                for name in names:
                    for cell in self.preview.cells_named(kind, name):
                        by_face.setdefault(self.preview.entity[cell], []).append(cell)
            faces = sorted(by_face.values(), key=lambda cells: -float(self._areas(cells).sum()))
            self._found[names] = tuple(tuple(cells) for cells in faces)
        return tuple(face for face in self._found[names] if not self.hidden & {*face})

    def spots(self, cells: Sequence[int], many: int) -> list[tuple[Row, Row]]:
        """Return points spread over a face, each with the way out of the body there."""
        import numpy as np

        middles = self._middles(cells)
        areas = self._areas(cells)
        centre = np.average(middles, axis=0, weights=areas)
        many = min(many, len(cells))
        if many == 1:
            chosen = [int(np.linalg.norm(middles - centre, axis=1).argmin())]
        else:
            seeds = [int(np.linalg.norm(middles - centre, axis=1).argmax())]
            while len(seeds) < many:  # each as far as can be from those there are
                away = np.linalg.norm(middles[:, None] - middles[seeds], axis=2).min(axis=1)
                seeds.append(int(away.argmax()))
            spots = middles[seeds]
            for _ in range(8):  # then each in the middle of what is nearest to it
                nearest = np.linalg.norm(middles[:, None] - spots, axis=2).argmin(axis=1)
                spots = np.array(
                    [
                        np.average(middles[nearest == i], axis=0, weights=areas[nearest == i])
                        if (nearest == i).any()
                        else spots[i]
                        for i in range(many)
                    ]
                )
            gaps = np.linalg.norm(middles[:, None] - spots, axis=2)
            chosen = list(dict.fromkeys(int(i) for i in gaps.argmin(axis=0)))
        return [(_row(middles[i]), self.outwards(cells[i])) for i in chosen]

    def arrows(self, cells: Sequence[int]) -> int:
        """Return how many arrows a face has room for."""
        import numpy as np

        used = sorted({p for cell in cells for p in self.preview.cells[cell]})
        part = float(np.linalg.norm(np.ptp(self._points[used], axis=0))) / self._size
        return next((many for most, many in SPREAD if part < most), 4)

    def outwards(self, cell: int) -> Row:
        """Return the way out of the body at a cell of a face, a unit vector.

        Of a face between two regions, one of its two sides.
        """
        import numpy as np

        corners = self._points[list(self.preview.cells[cell])]
        middle = corners.mean(axis=0)
        if self.preview.dimension == 3:
            normal = _unit(np.cross(corners[1] - corners[0], corners[2] - corners[0]))
            return _row(-normal if self._inside(middle, normal) else normal)
        if self.preview.dimension == 2:
            along = corners[-1] - corners[0]
            normal = _unit(np.array([along[1], -along[0], 0.0]))
        else:
            normal = np.array([1.0, 0.0, 0.0])
        return _row(-normal if (self._behind(cell) - middle) @ normal > 0 else normal)

    def _behind(self, cell: int) -> Any:
        """Return the middle of a cell of the body that a side of it is of."""
        ends = set(self.preview.cells[cell])
        for i, points in enumerate(self.preview.cells):
            if self.preview.cell_dimension[i] == self.preview.dimension and ends <= {*points}:
                return self._points[list(points)].mean(axis=0)
        return self._points.mean(axis=0)

    def _inside(self, point: Any, way: Any) -> bool:
        """Whether a step from a point of the surface goes into the body.

        A line that starts inside a closed surface crosses it an odd number of times. A little
        tilted in three ways, since it may meet an edge, where a crossing counts twice or not at
        all: two of the three decide.
        """
        import numpy as np

        if self._corners is None:
            cells = [self.preview.cells[i] for i in self._outer]
            self._corners = self._points[np.array(cells, dtype=int).reshape(-1, 3)]
        a = self._corners[:, 0]
        first, second = self._corners[:, 1] - a, self._corners[:, 2] - a
        start = point + 1e-6 * self._size * way
        odd = 0
        for tilt in ((0.031, 0.017, 0.043), (-0.047, 0.029, -0.011), (0.013, -0.053, 0.037)):
            ray = _unit(way + np.array(tilt))
            across = np.cross(ray, second)
            size = (first * across).sum(axis=1)
            flat = np.abs(size) < 1e-300
            scale = 1 / np.where(flat, 1.0, size)
            off = start - a
            u = (off * across).sum(axis=1) * scale
            turned = np.cross(off, first)
            v = (turned @ ray) * scale
            far = (second * turned).sum(axis=1) * scale
            odd += int((~flat & (u >= 0) & (v >= 0) & (u + v <= 1) & (far > 0)).sum()) % 2
        return odd >= 2

    def _middles(self, cells: Sequence[int]) -> Any:
        import numpy as np

        return np.array([self._points[list(self.preview.cells[i])].mean(axis=0) for i in cells])

    def _areas(self, cells: Sequence[int]) -> Any:
        """Return the size of each cell; that of a point is 1."""
        import numpy as np

        found = []
        for i in cells:
            corners = self._points[list(self.preview.cells[i])]
            if len(corners) == 3:
                normal = np.cross(corners[1] - corners[0], corners[2] - corners[0])
                found.append(float(np.linalg.norm(normal)) / 2)
            else:
                found.append(float(np.linalg.norm(corners[-1] - corners[0])))
        return np.maximum(np.array(found), 1e-300)


def marks(places: Places, conditions: Sequence[Shown]) -> tuple[Mark, ...]:
    """Return the symbols to draw for some conditions."""
    on_face: dict[tuple[int, ...], list[Shown]] = {}
    for condition in conditions:
        for cells in places.faces(condition.names)[:MOST_FACES]:
            on_face.setdefault(cells, []).append(condition)
    found: list[Mark] = []
    for cells, there in on_face.items():
        discs = [each for each in there if not _points(each)]
        arrows = [each for each in there if _points(each)]
        for condition in arrows:
            for place, normal in places.spots(cells, places.arrows(cells)):
                way = condition.along or _times(normal, -condition.inwards)
                found.append(Mark(condition.symbol, place, normal, way))
        for order, condition in enumerate(discs):
            ((place, normal),) = places.spots(cells, 1)
            aside = order - (len(discs) - 1) / 2
            found.append(Mark(condition.symbol, place, normal, aside=aside, beyond=bool(arrows)))
    return tuple(found[:MOST_MARKS])


def start_of(mark: Mark) -> Row:
    """Return where an arrow starts, from the point of its face, in lengths of the arrow.

    Examples
    --------
    >>> down, up = (0.0, -1.0, 0.0), (0.0, 1.0, 0.0)
    >>> start_of(Mark("force", (0, 0, 0), up, down))  # it pushes on the top: it ends there
    (0.0, 1.0, 0.0)
    >>> start_of(Mark("force", (0, 0, 0), up, up))  # it pulls: it starts there
    (0.0, 0.0, 0.0)
    """
    assert mark.way is not None
    out = sum(a * b for a, b in zip(mark.way, mark.normal, strict=True))
    if out > _BESIDE:
        return (0.0, 0.0, 0.0)
    if out < -_BESIDE:
        return _times(mark.way, -1)
    x, y, z = (0.25 * n - 0.5 * w for n, w in zip(mark.normal, mark.way, strict=True))
    return (x, y, z)


class Symbols:
    """The symbols of the conditions in a plotter.

    Parameters
    ----------
    plotter : pyvista.BasePlotter
        Where to draw.
    """

    def __init__(self, plotter: Any) -> None:
        self.plotter = plotter
        self.shown: tuple[Mark, ...] = ()
        self._actors: list[tuple[Mark, Any]] = []
        self._drawn: list[str] = []
        self.scale = 1.0
        """Pixels of the window for one of the screen: more than 1 where Windows enlarges."""
        self._observer: int | None = plotter.renderer.AddObserver("StartEvent", self._fit)

    def show(self, scene: Any, places: Places, conditions: Sequence[Shown], paint: Paint) -> None:
        """Draw conditions on the geometry of a scene, in the place of those there were."""
        self.hide()
        flat = places.preview.dimension < 3
        lines: dict[str, set[int]] = {}
        for condition in conditions:
            cells = lines.setdefault(family(condition.symbol), set())
            cells.update(cell for face in places.faces(condition.names) for cell in face)
        for name, cells in lines.items():
            if cells and places.preview.dimension > 1:
                self._line(scene.contour(sorted(cells)), paint, name)
        self.shown = marks(places, conditions)
        for mark in self.shown:
            colour = paint.marks[family(mark.symbol)]
            if mark.way is None:
                self._actors.append((mark, self._disc(mark.symbol, colour, paint, front=flat)))
            else:
                for body, tone in _arrow(mark, colour, paint.paper):
                    actor = self._add(body, front=flat, color=tone)
                    if tone == paint.paper:  # an edge: only the far side of it is seen
                        actor.GetProperty().FrontfaceCullingOn()
                    self._actors.append((mark, actor))

    def hide(self) -> None:
        """Take all of them away."""
        for name in self._drawn:
            self.plotter.remove_actor(name, reset_camera=False, render=False)
        self._drawn, self._actors, self.shown = [], [], ()

    def close(self) -> None:
        """Leave the plotter as it was."""
        self.hide()
        if self._observer is not None:
            self.plotter.renderer.RemoveObserver(self._observer)
            self._observer = None

    def _add(self, mesh: Any, *, front: bool, **look: Any) -> Any:
        name = f"{_NAMES}-{len(self._drawn)}"
        look = {"ambient": 1.0, "diffuse": 0.0, **look}
        actor = self.plotter.add_mesh(
            mesh, pickable=False, name=name, reset_camera=False, render=False, **look
        )
        actor.UseBoundsOff()
        if front:
            _in_front(actor)
        self._drawn.append(name)
        return actor

    def _line(self, edges: Any, paint: Paint, kind: str) -> None:
        """Draw the line round some faces, with an edge that parts it from a body as dark."""
        if not edges.n_cells:
            return
        for width, colour in ((_LINE_PX + 3, paint.paper), (_LINE_PX, paint.marks[kind])):
            actor = self._add(edges, front=False, color=colour, line_width=width)
            mapper = actor.GetMapper()
            mapper.SetResolveCoincidentTopologyToPolygonOffset()
            mapper.SetRelativeCoincidentTopologyLineOffsetParameters(-1, -8 if width > 5 else -12)

    def _disc(self, symbol: str, colour: str, paint: Paint, *, front: bool) -> Any:
        """Draw a disc with a symbol, 1 in radius, in the plane of x and y."""
        import numpy as np
        import pyvista as pv

        turns = np.linspace(0, 2 * math.pi, 40, endpoint=False)
        circle = np.column_stack([np.cos(turns), np.sin(turns)])
        layers = [(circle * 1.12, paint.paper), (circle, colour), (circle * 0.86, paint.paper)]
        layers += [(0.62 * np.array(shape), colour) for shape in SYMBOLS[symbol]]
        points, faces, tones, first = [], [], [], 0
        for level, (outline, tone) in enumerate(layers):
            points.append(np.column_stack([outline, np.full(len(outline), 0.02 * level)]))
            faces.append([len(outline), *range(first, first + len(outline))])
            tones.append(pv.Color(tone).int_rgb)
            first += len(outline)
        body = pv.PolyData(np.vstack(points), np.hstack(faces))
        body.cell_data["tone"] = np.array(tones, dtype=np.uint8)
        body = body.triangulate()  # what a renderer does with a hollow outline is its own affair
        return self._add(body, front=front, scalars="tone", rgb=True)

    def _fit(self, *_args: Any) -> None:
        """Give each symbol its size and turn it to the eye, before each picture."""
        import numpy as np

        if not self._actors:
            return
        camera = self.plotter.renderer.GetActiveCamera()
        eye, way = np.array(camera.GetPosition()), np.array(camera.GetDirectionOfProjection())
        up = np.array(camera.GetViewUp())
        right = _unit(np.cross(way, up))
        up = np.cross(right, way)
        height = max(self.plotter.renderer.GetSize()[1], 1)
        half = math.tan(math.radians(camera.GetViewAngle()) / 2)
        near, far = camera.GetClippingRange()
        for mark, actor in self._actors:
            place = np.array(mark.place)
            depth = max(float((place - eye) @ way), 1e-12)
            pixel = 2 * depth * half / height
            if camera.GetParallelProjection():
                pixel = 2 * camera.GetParallelScale() / height
            pixel *= self.scale
            if mark.way is None:
                size = DISC_PX * pixel
                off = 1.25 + (ARROW_PX / DISC_PX if mark.beyond else 0.0)
                out = np.array(mark.normal)
                beside = (out @ up) * right - (out @ right) * up  # along the face, on the screen
                beside = _unit(beside) if np.linalg.norm(beside) > _BESIDE else right
                place = place + size * (off * out + 2.4 * mark.aside * beside)
                turn = np.column_stack([right, up, -way])
            else:
                size = ARROW_PX * pixel
                place = place + size * np.array(start_of(mark))
                turn = np.eye(3)
            actor.SetUserMatrix(_matrix((size * turn).tolist(), place.tolist()))
            near, far = min(near, max(depth - 2 * size, near / 100)), max(far, depth + 2 * size)
        if (near, far) != camera.GetClippingRange():
            camera.SetClippingRange(near, far)


def _points(condition: Shown) -> bool:
    """Whether a condition is drawn as arrows."""
    return condition.along is not None or condition.inwards != 0


def _arrow(mark: Mark, colour: str, edge: str) -> list[tuple[Any, str]]:
    """Return an arrow 1 long from the origin, its edge first; that of a velocity has two heads."""
    import numpy as np
    import pyvista as pv

    assert mark.way is not None
    way = np.array(mark.way)
    heads = (1.0, 0.72) if mark.symbol == "velocity" else (1.0,)
    found = []
    for wider, tone in ((0.035, edge), (0.0, colour)):
        shaft = pv.Cylinder(
            center=way * (heads[-1] - 0.25) / 2,
            direction=way,
            radius=0.05 + wider,
            height=heads[-1] - 0.25 + 2 * wider,
            resolution=16,
        )
        body = shaft
        for tip in heads:
            height = 0.36 + 3 * wider
            cone = pv.Cone(
                center=way * (tip - 0.18),
                direction=way,
                height=height,
                radius=0.16 + 1.4 * wider,
                resolution=20,
            )
            body = body.merge(cone)
        found.append((body, tone))
    return found


def _unit(vector: Any) -> Any:
    import numpy as np

    return vector / max(float(np.linalg.norm(vector)), 1e-300)


def _row(vector: Any) -> Row:
    x, y, z = (float(v) for v in vector)
    return (x, y, z)


def _times(vector: Row, by: float) -> Row:
    x, y, z = (by * v + 0.0 for v in vector)
    return (x, y, z)
