"""The axes of the model and a scale, drawn over a corner of a 3D view each (no Qt).

They have the same size whatever the zoom, and follow the camera: before each picture the axes are
turned as it is, and the scale takes the largest round length that has room. In 3D a length on
the screen depends on how far it is: the scale is that of what is in the middle of the view.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from omphys_gui.model.shown_units import by_size
from omphys_gui.model.units import unit_sign
from omphys_gui.view3d.handles import COLOURS
from omphys_gui.view3d.paint import Paint

ARM = 30.0
"""How long an axis is when it is seen from its side, in points of the letters."""

LONGEST = 110.0
"""The most room of the scale."""

MARGIN = 12.0
LETTERS = 13.0
NEAR = 9.0
"""A click this near the letter of an axis takes it."""

_LETTER_AT = 1.32  # of the arm

ROOM = 2 * (MARGIN + ARM * _LETTER_AT + LETTERS / 2)
"""The side of the corner that the axes may take, whichever way they turn."""


def round_length(most: float) -> float:
    """Return the largest of 1, 2 and 5 times a power of ten that is not over a length.

    Examples
    --------
    >>> [round_length(most) for most in (0.7, 1.0, 34.0, 4999.0)]
    [0.5, 1.0, 20.0, 2000.0]
    """
    power = 10.0 ** math.floor(math.log10(most) + 1e-12)
    return max(step * power for step in (1.0, 2.0, 5.0) if step * power <= most * (1 + 1e-9))


class Compass:
    """The axes and the scale of a plotter.

    Parameters
    ----------
    plotter : pyvista.BasePlotter
        Where to draw.
    scale : float, optional
        How many times the usual size the letters have.
    """

    def __init__(self, plotter: Any, scale: float = 1.0) -> None:
        self.plotter = plotter
        self.names: tuple[str, ...] = ()
        self.length = ""
        """What the scale says: the length of its line."""
        self.taken = (0.0, 0.0)
        """The width and the height of what is in the middle of the foot, in points: the axes and
        the scale go beside it, or over it."""
        self.turns = False
        """Whether an axis can be clicked, to look along it."""
        self._scale = scale
        self._parts: list[Any] = []
        self._axes: list[tuple[Any, Any]] = []  # the line of each axis, and its letter
        self._ruler: Any = None
        self._look: tuple[tuple[str, ...], Paint, bool] | None = None
        self._said: Any = None
        self._tips: list[tuple[float, float]] = []
        self._observer: int | None = plotter.renderer.AddObserver("StartEvent", self._fit)

    def show(self, names: Sequence[str], paint: Paint, *, turns: bool) -> None:
        """Draw the axes that have a name, and the scale, in place of those there were."""
        look = (tuple(names), paint, turns)
        if self._ruler is not None and look == self._look:
            return
        self.hide()
        self._look = look
        self.names, self.turns = tuple(names), turns
        for name, colour in zip(self.names, "xyz", strict=False):
            line, letter = self._line(COLOURS[colour], 2.5), self._text(paint)
            letter.SetInput(name)
            self._axes.append((line, letter))
        self._ruler, self._said = self._line(paint.ink, 1.5), self._text(paint)

    def hide(self) -> None:
        """Take them away."""
        for part in self._parts:
            self.plotter.renderer.RemoveViewProp(part)
        self._parts, self._axes, self._tips = [], [], []
        self._ruler = self._said = None
        self.names, self.length = (), ""

    def close(self) -> None:
        """Leave the plotter as it was."""
        self.hide()
        if self._observer is not None:
            self.plotter.renderer.RemoveObserver(self._observer)
            self._observer = None

    def axis_at(self, x: float, y: float) -> int | None:
        """Return the axis whose letter is at a point of the window; none if it does not turn."""
        if not self.turns or not self._tips:
            return None
        away = [math.dist((x, y), tip) for tip in self._tips]
        nearest = min(range(len(away)), key=away.__getitem__)
        return nearest if away[nearest] <= NEAR * self._pixel() else None

    def look(self, axis: int, up: int = 2) -> None:
        """Look along an axis at what is in the middle, from its tip; from there, the other way.

        ``up`` is the axis that stands on the screen.
        """
        import numpy as np

        camera = self.plotter.renderer.GetActiveCamera()
        middle = np.array(camera.GetFocalPoint())
        way = np.eye(3)[axis]
        if np.array(camera.GetDirectionOfProjection()) @ way < -0.9999:
            way = -way
        top = np.eye(3)[up] if axis != up else np.eye(3)[1] if up == 2 else -np.eye(3)[2]
        camera.SetPosition(*(middle + camera.GetDistance() * way))
        camera.SetViewUp(*top)
        self.plotter.renderer.ResetCameraClippingRange()

    # ------------------------------------------------------------------ internals
    def _pixel(self) -> float:
        """Return how many pixels a point of the letters takes."""
        return self._scale * float(self.plotter.render_window.GetDPI()) / 72.0

    def _line(self, colour: str, width: float) -> Any:
        import pyvista as pv
        import vtk  # type: ignore[import-untyped]

        mapper = vtk.vtkPolyDataMapper2D()
        actor = vtk.vtkActor2D()
        actor.SetMapper(mapper)
        actor.GetProperty().SetColor(*pv.Color(colour).float_rgb)
        actor.GetProperty().SetLineWidth(max(width * self._pixel(), 1.0))
        return self._add(actor)

    def _text(self, paint: Paint) -> Any:
        import pyvista as pv
        import vtk

        actor = vtk.vtkTextActor()
        look = actor.GetTextProperty()
        look.SetFontSize(max(round(LETTERS * self._pixel()), 6))
        look.SetJustificationToCentered()
        look.SetVerticalJustificationToCentered()
        look.SetColor(*pv.Color(paint.ink).float_rgb)
        return self._add(actor)

    def _add(self, actor: Any) -> Any:
        actor.PickableOff()
        self.plotter.renderer.AddViewProp(actor)
        self._parts.append(actor)
        return actor

    def _fit(self, *_args: Any) -> None:
        """Turn the axes and measure the scale, before each picture."""
        import numpy as np

        if self._ruler is None:
            return
        renderer = self.plotter.renderer
        camera, pixel = renderer.GetActiveCamera(), self._pixel()
        width, height = map(float, renderer.GetSize())
        way = np.array(camera.GetDirectionOfProjection())
        right = np.cross(way, camera.GetViewUp())
        right /= np.linalg.norm(right) or 1.0
        sides = np.column_stack((right, np.cross(right, way)))  # of x, y and z on the screen
        room = (MARGIN + ARM * _LETTER_AT + LETTERS / 2) * pixel
        beside = self.taken[0] + 2 * (LONGEST + 2 * MARGIN) <= width / pixel
        foot = 0.0 if beside else self.taken[1] * pixel
        middle = np.array((room, foot + room))
        self._tips = []
        for (line, letter), (across, up) in zip(self._axes, sides, strict=False):
            tip = middle + ARM * pixel * np.array((across, up))
            at = middle + ARM * _LETTER_AT * pixel * np.array((across, up))
            _set_lines(line, [(*middle, *tip)])
            letter.SetPosition(*at)
            self._tips.append((float(at[0]), float(at[1])))
        half = camera.GetParallelScale()
        if not camera.GetParallelProjection():
            half = camera.GetDistance() * math.tan(math.radians(camera.GetViewAngle()) / 2)
        metres = 2 * half / max(height, 1.0)  # of a pixel, in the middle of the view
        shown = by_size("m", LONGEST * pixel * metres)
        length = round_length(shown.value(LONGEST * pixel * metres))
        long = length / shown.value(1.0) / metres
        self.length = f"{length:g} {unit_sign(shown.unit or 'm')}"
        end, y, tick = width - MARGIN * pixel, foot + MARGIN * pixel, 4 * pixel
        ends = [(x, y - tick, x, y + tick) for x in (end - long, end)]
        _set_lines(self._ruler, [(end - long, y, end, y), *ends])
        self._said.SetInput(self.length)
        self._said.SetPosition(end - long / 2, y + 11 * pixel)


def _set_lines(actor: Any, lines: Sequence[tuple[float, float, float, float]]) -> None:
    """Give an actor of the window some lines, by their ends."""
    import numpy as np
    import pyvista as pv

    ends = np.array(lines, dtype=float).reshape(-1, 2)
    points = np.column_stack((ends, np.zeros(len(ends))))
    actor.GetMapper().SetInputData(pv.line_segments_from_points(points))
