"""The handles that move and turn a shape with the mouse, drawn with VTK (ADR 0066; no Qt).

An arrow for each axis of the model and an arc, all of the same size on the screen whatever the
zoom, and seen through the body. While one is dragged only an outline of the shape follows: the
geometry is built once, after the button is released.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from itertools import pairwise
from typing import Any

from omphys_gui.model.placing import TURN, Handle, Point, Pose

SIZE_PX = 75
"""How long an arrow is on the screen."""

NEAR_PX = 8
"""A handle is taken this close to it."""

COLOURS = {"x": "#d62728", "y": "#2ca02c", "z": "#3b7dd8", TURN: "#e08a00"}
LOCKED_COLOUR = "#8c8c8c"
CASING_COLOUR = "#ffffff"
CASING = 0.026
"""How wide the light edge of a handle is, of an arrow: it parts the handle from a body as dark."""

CONTOUR_COLOUR = "#e08a00"
CONTOUR_PX = 1.5
_GAP = 0.18  # of an arrow, from the middle of the shape, where a click still takes a face
_ARC = (0.62, math.radians(20), math.radians(110))  # radius, start and end of the arc
_EDGE_ON = 0.2  # an arc seen from its side is dragged along the screen, not in its plane


class Handles:
    """The handles of one shape in a plotter.

    Parameters
    ----------
    plotter : pyvista.BasePlotter
        Where to draw.
    """

    def __init__(self, plotter: Any) -> None:
        self.plotter = plotter
        self.shown: tuple[Handle, ...] = ()
        self._places: dict[str, Point] = {}
        self._lines: dict[str, Any] = {}  # points of each handle, an arrow being 1 long
        self._actors: dict[str, Any] = {}
        self._casings: dict[str, Any] = {}  # the light edge of each
        self._outline: Any = None  # the lines of the shape, and the actor that draws them as tubes
        self._contour: Any = None
        self._thick = 0.0
        self._shift: Point = (0.0, 0.0, 0.0)  # of the arrows, while one is dragged
        self._middle: Point = (0.0, 0.0, 0.0)
        self._label: Any = None
        self._held: Handle | None = None
        self._start: Any = None
        self._turned = 0.0
        self._last: Any = None
        self._observer: int | None = plotter.renderer.AddObserver("StartEvent", self._fit)

    # ------------------------------------------------------------------ drawing
    def show(
        self, handles: Sequence[Handle], middle: Point, centre: Point | None, contour: Any
    ) -> None:
        """Draw the handles of a shape.

        Parameters
        ----------
        handles : sequence of Handle
            The handles; those hidden are left out, those locked are grey.
        middle : Point
            Where the arrows start: the middle of the shape (m).
        centre : Point or None
            What the arc turns about (m).
        contour : pyvista.PolyData
            The lines of the shape, where the view has it.
        """
        self.hide()
        self._middle = middle
        bodies = {}
        for handle in handles:
            place = centre if handle.name == TURN else middle
            if place is not None and not handle.hidden and any(handle.axis):
                bodies[handle.name] = self._draw(handle, place)
        for name, (body, colour) in bodies.items():  # what is in front of all is seen in order
            self._actors[name] = self._add(body, colour, f"omphys-handle-{name}")
        self.shown = tuple(h for h in handles if h.name in self._actors)
        self._outline = contour
        self.carry(None)

    def hide(self) -> None:
        """Take the handles and the outline away."""
        self.drop()
        drawn = [f"omphys-{part}-{n}" for n in self._actors for part in ("handle", "casing")]
        for name in (*drawn, "omphys-placing"):
            self.plotter.remove_actor(name, reset_camera=False, render=False)
        self._actors, self._casings, self._lines, self._places = {}, {}, {}, {}
        self._outline = self._contour = None
        self.shown = ()

    def close(self) -> None:
        """Leave the plotter as it was."""
        self.hide()
        if self._observer is not None:
            self.plotter.renderer.RemoveObserver(self._observer)
            self._observer = None

    def carry(self, pose: Pose | None) -> None:
        """Put the outline somewhere else; ``None`` hides it, as the view has the shape there."""
        self._shift = (0.0, 0.0, 0.0)
        if pose is None or self._outline is None or not self._outline.n_cells:
            if self._contour is not None:
                self._contour.SetVisibility(False)
            return
        thick = CONTOUR_PX * self.per_pixel(pose.of(self._middle))
        if self._contour is None or not 0.7 < thick / self._thick < 1.4:  # after a zoom
            self._thick = thick
            self._contour = self._add(
                self._outline.tube(radius=thick), CONTOUR_COLOUR, "omphys-placing"
            )
        self._contour.SetVisibility(True)
        self._contour.SetUserMatrix(_matrix(pose.matrix, pose.offset))

    def _add(self, mesh: Any, colour: str, name: str) -> Any:
        """Draw a mesh over the others, without a say in what the camera frames."""
        actor = self.plotter.add_mesh(
            mesh,
            color=colour,
            ambient=0.7,
            diffuse=0.3,
            pickable=False,
            name=name,
            reset_camera=False,
            render=False,
        )
        actor.UseBoundsOff()
        _in_front(actor)
        return actor

    def _draw(self, handle: Handle, place: Point) -> tuple[Any, str]:
        """Draw the light edge of a handle; return its body and colour, to be drawn over it."""
        import numpy as np
        import pyvista as pv

        axis = np.array(handle.axis) / np.linalg.norm(handle.axis)
        if handle.name == TURN:
            side = np.cross(axis, (1.0, 0, 0) if abs(axis[0]) < 0.9 else (0, 1.0, 0))
            side = np.cross(side / np.linalg.norm(side), axis)  # x, for an arc about z
            radius, first, last = _ARC
            angles = np.linspace(first, last, 25)
            points = radius * (
                np.outer(np.cos(angles), side) + np.outer(np.sin(angles), np.cross(axis, side))
            )
            tip = np.cross(axis, points[-1])
            shaft = pv.lines_from_points(points)
        else:
            points = np.outer(np.linspace(_GAP, 1.0, 9), axis)
            tip = axis
            shaft = pv.lines_from_points(points[:-1])
        tip = tip / np.linalg.norm(tip)
        colour = LOCKED_COLOUR if handle.locked else COLOURS[handle.name]
        self._casings[handle.name] = casing = self._add(
            _arrow(pv, shaft, points[-1], tip, CASING),
            CASING_COLOUR,
            f"omphys-casing-{handle.name}",
        )
        casing.GetProperty().SetAmbient(1.0)
        casing.GetProperty().SetDiffuse(0.0)
        self._lines[handle.name] = points
        self._places[handle.name] = place
        return _arrow(pv, shaft, points[-1], tip, 0.0), colour

    def follow(self, by: float) -> None:
        """Take the handles along with the arrow held, ``by`` metres from where it was."""
        if self._held is not None and self._held.name != TURN:
            x, y, z = (by * item for item in self._held.axis)
            self._shift = (x, y, z)

    def _fit(self, *_args: Any) -> None:
        """Give the handles their size on the screen, before each picture."""
        for name, actor in self._actors.items():
            a, b, c = (p + s for p, s in zip(self._places[name], self._shift, strict=True))
            place = (a, b, c)
            size = SIZE_PX * self.per_pixel(place)
            rows = ((size, 0.0, 0.0), (0.0, size, 0.0), (0.0, 0.0, size))
            matrix = _matrix(rows, place)
            actor.SetUserMatrix(matrix)
            self._casings[name].SetUserMatrix(matrix)
            self._reach(place, size)

    def _reach(self, place: Point, size: float) -> None:
        """Let the camera see as near and as far as the handles go."""
        camera = self.plotter.renderer.GetActiveCamera()
        eye, way = camera.GetPosition(), camera.GetDirectionOfProjection()
        depth = sum((p - e) * w for p, e, w in zip(place, eye, way, strict=True))
        near, far = camera.GetClippingRange()
        wanted = (min(near, max(depth - 1.3 * size, near / 100)), max(far, depth + 1.3 * size))
        if wanted != (near, far):
            camera.SetClippingRange(*wanted)

    # ------------------------------------------------------------------ the mouse
    def per_pixel(self, place: Point) -> float:
        """Return how many metres a pixel is at a point of the model."""
        camera = self.plotter.renderer.GetActiveCamera()
        height = max(self.plotter.renderer.GetSize()[1], 1)
        if camera.GetParallelProjection():
            return float(2 * camera.GetParallelScale() / height)
        eye, way = camera.GetPosition(), camera.GetDirectionOfProjection()
        depth = sum((p - e) * w for p, e, w in zip(place, eye, way, strict=True))
        half = math.tan(math.radians(camera.GetViewAngle()) / 2)
        return float(2 * max(depth, 1e-12) * half / height)

    def hit(self, x: float, y: float) -> Handle | None:
        """Return the handle under a point of the window (display coordinates)."""
        best, found = float(NEAR_PX), None
        for handle in self.shown:
            line = self._on_screen(handle.name)
            if math.dist(line[0], line[-1]) < NEAR_PX:
                continue  # it points at the eye: there is no way to drag it
            near = min(_to_segment((x, y), a, b) for a, b in pairwise(line))
            if near < best:
                best, found = near, handle
        return found

    def grab(self, handle: Handle, x: float, y: float) -> None:
        """Start to drag a handle from a point of the window."""
        self._held, self._turned = handle, 0.0
        self._start = self._last = self._at(x, y)

    def by(self, x: float, y: float) -> float:
        """Return how far the handle held is from where it was taken: m along it, or rad."""
        assert self._held is not None
        now = self._at(x, y)
        if self._held.name != TURN:
            return float(now - self._start)
        turn = (now - self._last + math.pi) % (2 * math.pi) - math.pi
        self._turned += turn  # more than half a turn, and more than one, count as they are
        self._last = now
        return float(self._turned)

    @property
    def held(self) -> Handle | None:
        """The handle being dragged."""
        return self._held

    @property
    def carrying(self) -> bool:
        """Whether an outline shows the shape away from where the view has it."""
        return self._contour is not None and bool(self._contour.GetVisibility())

    def set_visible(self, on: bool) -> None:
        """Show the handles, or keep them out of the way."""
        for actor in (*self._actors.values(), *self._casings.values()):
            actor.SetVisibility(on)

    def drop(self) -> None:
        """Let go of the handle, and take the number away."""
        self._held = None
        self._shift = (0.0, 0.0, 0.0)
        self.say("", 0, 0)

    def say(self, text: str, x: float, y: float) -> None:
        """Write a value beside a point of the window; nothing takes it away."""
        import vtk  # type: ignore[import-untyped]

        if self._label is None:
            if not text:
                return
            self._label = vtk.vtkTextActor()
            look = self._label.GetTextProperty()
            look.SetFontSize(18)
            look.SetBold(True)
            look.SetColor(1, 1, 1)
            look.SetBackgroundColor(0.1, 0.1, 0.1)
            look.SetBackgroundOpacity(0.8)
            self._label.PickableOff()
        if not text:
            self.plotter.renderer.RemoveViewProp(self._label)
            return
        self._label.SetInput(f" {text} ")
        width, height = self.plotter.renderer.GetSize()
        self._label.SetPosition(min(x + 45, width - 130), min(y + 45, height - 30))
        self.plotter.renderer.AddViewProp(self._label)

    def _on_screen(self, name: str) -> list[tuple[float, float]]:
        place = self._places[name]
        size = SIZE_PX * self.per_pixel(place)
        return [
            self._display([p + size * float(v) for p, v in zip(place, point, strict=True)])
            for point in self._lines[name]
        ]

    def _display(self, point: Sequence[float]) -> tuple[float, float]:
        renderer = self.plotter.renderer
        renderer.SetWorldPoint(*(float(v) for v in point), 1.0)
        renderer.WorldToDisplay()
        x, y, _ = renderer.GetDisplayPoint()
        return float(x), float(y)

    def _ray(self, x: float, y: float) -> tuple[Any, Any]:
        """Return the line of the model that shows as a point: one of its points and its way."""
        import numpy as np

        renderer = self.plotter.renderer
        ends = []
        for depth in (0.0, 1.0):
            renderer.SetDisplayPoint(x, y, depth)
            renderer.DisplayToWorld()
            world = np.array(renderer.GetWorldPoint())
            ends.append(world[:3] / world[3])
        way = ends[1] - ends[0]
        return ends[0], way / np.linalg.norm(way)

    def _at(self, x: float, y: float) -> float:
        """Return the place of the mouse along the handle held (m), or its angle about it (rad)."""
        import numpy as np

        assert self._held is not None
        place = np.array(self._places[self._held.name])
        axis = np.array(self._held.axis) / np.linalg.norm(self._held.axis)
        start, way = self._ray(x, y)
        across = float(way @ axis)
        if self._held.name != TURN:  # the point of the axis nearest to the line of sight
            off = place - start
            return float((across * (way @ off) - axis @ off) / (1 - across**2))
        points = self._lines[TURN]
        first = points[0] / np.linalg.norm(points[0])
        second = np.cross(axis, first)
        if abs(across) > _EDGE_ON:
            on_plane = start + way * float((place - start) @ axis) / across - place
            return math.atan2(float(on_plane @ second), float(on_plane @ first))
        line = self._on_screen(TURN)
        chord = (line[-1][0] - line[0][0], line[-1][1] - line[0][1])
        length = math.hypot(*chord)
        along = ((x - line[0][0]) * chord[0] + (y - line[0][1]) * chord[1]) / length
        return along / length * (_ARC[2] - _ARC[1])


def _arrow(pv: Any, shaft: Any, end: Any, way: Any, wider: float) -> Any:
    """Return a shaft with its point, all of it ``wider`` on every side."""
    slope = math.atan2(0.075, 0.2)
    before, after = wider, wider / math.sin(slope)  # of the base and of the tip of the cone
    height = 0.2 + before + after
    cone = pv.Cone(
        center=end + way * (after - before) / 2,
        direction=way,
        height=height,
        radius=height * math.tan(slope),
        resolution=20,
    )
    return shaft.tube(radius=0.022 + wider, capping=True).merge(cone)


def _matrix(rows: Sequence[Sequence[float]], offset: Sequence[float]) -> Any:
    import vtk

    matrix = vtk.vtkMatrix4x4()
    for i in range(3):
        for j in range(3):
            matrix.SetElement(i, j, float(rows[i][j]))
        matrix.SetElement(i, 3, float(offset[i]))
    return matrix


def _in_front(actor: Any) -> None:
    """Draw an actor over the others, whatever is nearer to the eye."""
    mapper = actor.GetMapper()
    mapper.SetResolveCoincidentTopologyToPolygonOffset()
    mapper.SetRelativeCoincidentTopologyPolygonOffsetParameters(0, -66000)


def _to_segment(p: Sequence[float], a: Sequence[float], b: Sequence[float]) -> float:
    """Return the distance of a point to a segment of the window."""
    ab = (b[0] - a[0], b[1] - a[1])
    length = ab[0] ** 2 + ab[1] ** 2
    t = 0.0
    if length:
        t = min(max(((p[0] - a[0]) * ab[0] + (p[1] - a[1]) * ab[1]) / length, 0.0), 1.0)
    return math.dist(p, (a[0] + t * ab[0], a[1] + t * ab[1]))
