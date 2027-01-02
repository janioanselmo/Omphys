"""Load and draw the fields of a run with PyVista (ADR 0036 §7; no Qt).

:func:`load_frame` reads one instant of a :class:`~omphys_gui.model.results.ResultField`;
:func:`section` clips or slices it and :func:`warp` deforms it; :class:`ResultsScene` puts
the outcome in a plotter (an off-screen ``pyvista.Plotter`` or the GUI's ``QtInteractor``).
:func:`sample_line` gives the values along a segment and :func:`scan_range` the range over all
the instants, which an animation keeps for its colours. Everything but the scene works
without a plotter.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from pathlib import Path
from typing import Any, Literal

from omphys_gui.model.language import tr
from omphys_gui.model.plots import Curve, Plot
from omphys_gui.model.results import Frame, ResultField, ResultsError, missing_files
from omphys_gui.model.shown_units import SI, Scale
from omphys_gui.view3d.bar import draw_bar, remove_bar
from omphys_gui.view3d.compass import ROOM
from omphys_gui.view3d.ends import Ends, find_ends
from omphys_gui.view3d.lines import equal_levels, equal_values, streamlines
from omphys_gui.view3d.named import NamedNodes
from omphys_gui.view3d.paint import LIGHT, Paint
from omphys_gui.view3d.presentation import (
    DARKEST,
    EDGE,
    METAL_ACTOR,
    OVER_ACTOR,
    Skin,
    Studio,
    colours,
    light,
    lookup,
    seen_colours,
    tells_displacement,
)
from omphys_gui.view3d.presentation import FILLED as FILLED_FRAME
from omphys_gui.view3d.reading import CELL, Spot, hit
from omphys_gui.view3d.turned import body, copies, in_section

COLOUR_MAP = "viridis"
FIELD_ACTOR = "omphys-field"
ARROWS_ACTOR = "omphys-arrows"
STREAMLINES_ACTOR = "omphys-streamlines"
EQUAL_ACTOR = "omphys-equal-values"
COLOUR = "omphys_colour"
"""Point or cell array with the scalars that the picture is coloured by."""

EDGES_ACTOR = "omphys-edges"
PIN = "omphys-pin"
PLACE = "omphys_point"
OUTLINE_ACTOR = "omphys-undeformed"
CAPTION_ACTOR = "omphys-caption"
DISPLACEMENT = "omphys_displacement"
"""Point array :func:`attach_displacement` adds, always with 3 components, in m."""

DRAWN = (
    FIELD_ACTOR,
    METAL_ACTOR,
    OVER_ACTOR,
    EDGES_ACTOR,
    ARROWS_ACTOR,
    STREAMLINES_ACTOR,
    EQUAL_ACTOR,
    OUTLINE_ACTOR,
    *(f"{PIN}-{number}-{part}" for number in range(3) for part in ("points", "labels", "cell")),
)
"""What a frame may have, to be taken away before the next."""

MAX_ARROWS = 400
"""Arrows drawn at most: the points are thinned out evenly."""

SectionKind = Literal["none", "clip", "slice", "mirror", "turn"]


@dataclass(frozen=True, slots=True)
class Section:
    """What of the geometry is shown: a plane through it, or the body that a section stands for.

    Parameters
    ----------
    kind : {"none", "clip", "slice", "mirror", "turn"}
        ``clip`` keeps the part below the plane, ``slice`` only what lies in it. For an
        axisymmetric geometry, ``mirror`` adds the other half of the section and ``turn`` turns
        it about the axis, with a quarter left out to see inside
        (:mod:`omphys_gui.view3d.turned`); they have no plane.
    axis : int
        The plane's normal: 0, 1 or 2 for x, y or z.
    fraction : float
        Where the plane crosses the geometry's extent along ``axis``, from 0 to 1.
    """

    kind: SectionKind = "none"
    axis: int = 0
    fraction: float = 0.5

    @property
    def plane(self) -> bool:
        """Whether there is a plane."""
        return self.kind in ("clip", "slice")


def load_frame(field: ResultField, frame: Frame) -> Any:
    """Read one frame as a ``pyvista.UnstructuredGrid`` that holds only the field's array.

    The cells a process of a parallel run wrote as copies of its neighbour's are removed.

    Raises
    ------
    ResultsError
        If a file is missing or does not hold the field.
    """
    import pyvista as pv

    missing = missing_files(frame)  # VTK would show the other pieces without a word
    if missing:
        raise ResultsError(
            tr("{0} is missing from {1}").format(missing[0].name, missing[0].parent)
        )
    try:
        mesh = pv.read(frame.file)
    except Exception as error:  # VTK raises many kinds for a broken file
        raise ResultsError(tr("cannot read {0}: {1}").format(frame.file.name, error)) from error
    if not isinstance(mesh, pv.UnstructuredGrid) or mesh.n_cells == 0:
        raise ResultsError(tr("{0} holds no cells").format(frame.file.name))
    if "vtkGhostType" in mesh.cell_data:
        ghosts = mesh.cell_data["vtkGhostType"] != 0
        if ghosts.any():
            mesh = mesh.extract_cells(~ghosts)
    for data in (mesh.point_data, mesh.cell_data):
        for name in [n for n in data if n != field.name]:
            del data[name]
    if field.name not in mesh.array_names:
        raise ResultsError(tr("{0} holds no field {1}").format(frame.file.name, field.name))
    return mesh


def load_deformable(mesh: Any, field: ResultField, frame: Frame, moved: ResultField) -> Any:
    """Return a loaded frame with the displacement of the same instant attached.

    Parameters
    ----------
    mesh : pyvista.UnstructuredGrid
        The frame, from :func:`load_frame`; it is not changed.
    field, frame : ResultField, Frame
        What it holds.
    moved : ResultField
        The displacement: ``field`` itself or another of its step
        (:meth:`~omphys_gui.model.results.RunResults.displacement_for`).
    """
    copy = mesh.copy(deep=False)
    if moved is field:
        attach_displacement(copy, field)
    else:
        at = next(f for f in moved.frames if f.value == frame.value)
        attach_displacement(copy, moved, load_frame(moved, at))
    return copy


def values(mesh: Any, field: ResultField, component: int | None = None) -> Any:
    """Return the scalars to colour by: the field, a component or (``None``) the magnitude."""
    import numpy as np

    array = np.asarray(mesh[field.name], dtype=float)
    if array.ndim == 1:
        return array
    return np.linalg.norm(array, axis=1) if component is None else array[:, component]


def sample_line(
    mesh: Any,
    field: ResultField,
    component: int | None,
    start: tuple[float, float, float],
    end: tuple[float, float, float],
    points: int,
    label: str = "",
) -> Plot:
    """Return a field along a segment, interpolated between the values at the mesh vertices.

    Parameters
    ----------
    mesh : pyvista.UnstructuredGrid
        The frame, from :func:`load_frame`.
    field : ResultField
        The field it holds.
    component : int or None
        A vector's component; ``None`` for the magnitude (or a scalar).
    start, end : tuple of float
        The segment's ends, in m.
    points : int
        Points along it, both ends included.
    label : str, optional
        The instant or mode, for the title.

    Returns
    -------
    Plot
        With NaN at the points outside the geometry.

    Raises
    ------
    ResultsError
        If the ends are the same point or the segment misses the geometry.
    """
    import numpy as np
    import pyvista as pv

    length = math.dist(start, end)
    if length == 0.0 or points < 2:
        raise ResultsError(tr("a line needs two different ends"))
    places = np.linspace(start, end, points)
    sampled = pv.PolyData(places).sample(mesh)
    inside = np.asarray(sampled["vtkValidPointMask"]).astype(bool)
    if not inside.any():
        raise ResultsError(tr("the line does not meet the geometry"))
    found = np.where(inside, values(sampled, field, component), math.nan)
    notes = [tr("Interpolated between the values at the mesh vertices.")]
    if not inside.all():
        outside = int((~inside).sum())
        notes.append(tr("{0} of {1} points lie outside the geometry.").format(outside, points))
    if field.modes:
        notes.append(tr("A mode shape has any scale."))
    quantity = field.quantity(component)
    return Plot(
        title=f"{quantity}, {label}" if label else quantity,
        x_name=tr("distance along the line"),
        x_unit="m",
        y_name=quantity,
        y_unit=field.unit,
        x=tuple((length * np.linspace(0.0, 1.0, points)).tolist()),
        curves=(Curve(quantity, tuple(found.tolist())),),
        places=tuple((f"{c} [m]", tuple(places[:, i].tolist())) for i, c in enumerate("xyz")),
        note=" ".join(notes),
    )


@dataclass(frozen=True, slots=True)
class FieldRange:
    """The range of a field over all its instants.

    Parameters
    ----------
    limits : dict
        Smallest and largest vertex value of each component; ``None`` is the magnitude (or the
        scalar).
    largest : float
        The largest magnitude, the size the arrows are drawn against.
    problems : tuple of str
        The instants that could not be read, left out.
    ends : dict, optional
        For each component, the highest and the lowest value of each instant read that has any,
        and where they are.
    """

    limits: Mapping[int | None, tuple[float, float]]
    largest: float
    problems: tuple[str, ...] = ()
    ends: Mapping[int | None, tuple[tuple[Frame, Ends], ...]] = dataclass_field(
        default_factory=dict
    )


def scan_range(
    field: ResultField,
    known: Mapping[Path, Any],
    seen: Callable[[int, Frame, Any], bool],
    sides: Mapping[str, Sequence[str]] | None = None,
    named: NamedNodes | None = None,
) -> FieldRange | None:
    """Read every instant of a field and return its range over them.

    The manifest gives the range of the last instant only.

    Parameters
    ----------
    field : ResultField
        The field.
    known : mapping
        Frames already in memory, by file: not read again.
    seen : callable
        Called after each frame with how many were read, the frame and its mesh (``None`` if it
        cannot be read); ``False`` stops the scan.
    sides, named : optional
        The boundaries and regions whose names are known, for
        :func:`~omphys_gui.view3d.ends.find_ends`.

    Returns
    -------
    FieldRange or None
        ``None`` when it was stopped.

    Raises
    ------
    ResultsError
        If no instant can be read.
    """
    import numpy as np

    components = [None, *range(min(field.components, 3))] if field.vector else [None]
    low = dict.fromkeys(components, math.inf)
    high = dict.fromkeys(components, -math.inf)
    problems = []
    ends: dict[int | None, list[tuple[Frame, Ends]]] = {c: [] for c in components}
    for count, frame in enumerate(field.frames, start=1):
        mesh = known.get(frame.file)
        try:
            mesh = load_frame(field, frame) if mesh is None else mesh
        except ResultsError as error:
            problems.append(str(error))
        else:
            for component in components:
                own = values(mesh, field, component)
                low[component] = min(low[component], float(np.nanmin(own)))
                high[component] = max(high[component], float(np.nanmax(own)))
                found = find_ends(mesh, field.name, component, sides=sides, named=named)
                if found is not None:
                    ends[component].append((frame, found))
        if not seen(count, frame, mesh):
            return None
    if len(problems) == len(field.frames):
        raise ResultsError(problems[0])
    limits = {c: (low[c], high[c]) for c in components}
    largest = max(abs(v) for v in limits[None])
    return FieldRange(limits, largest, tuple(problems), {c: tuple(e) for c, e in ends.items()})


def attach_displacement(mesh: Any, field: ResultField, other: Any | None = None) -> None:
    """Add the displacement :func:`warp` uses to a mesh.

    Parameters
    ----------
    mesh : pyvista.UnstructuredGrid
        The mesh to deform.
    field : ResultField
        The displacement.
    other : pyvista.UnstructuredGrid, optional
        The displacement's own mesh when it is not ``mesh``: the points may differ (a stress
        has points of its own in each cell), so the displacement is sampled at each of them.

    Raises
    ------
    ResultsError
        If the displacement does not cover the mesh.
    """
    import numpy as np

    if other is None:
        array = np.asarray(mesh.point_data[field.name], dtype=float)
    else:
        points = mesh.copy(deep=True)
        points.clear_data()
        sampled = points.sample(other, snap_to_closest_point=True)
        if not np.asarray(sampled["vtkValidPointMask"]).all():
            raise ResultsError(
                tr("{0} is not known on the whole geometry of this field").format(field.name)
            )
        array = np.asarray(sampled.point_data[field.name], dtype=float)
    padded = np.zeros((mesh.n_points, 3))
    padded[:, : array.shape[1]] = array
    mesh.point_data[DISPLACEMENT] = padded


def automatic_scale(mesh: Any, field: ResultField) -> float:
    """Return a round factor (1, 2 or 5 times a power of 10) that makes a displacement visible.

    The largest displacement then shows as 4 to 10 % of the geometry's diagonal. One already
    larger keeps its true size (1), except a mode shape, whose size means nothing.
    """
    import numpy as np

    largest = float(np.linalg.norm(mesh.point_data[DISPLACEMENT], axis=1).max(initial=0.0))
    if largest <= 0.0 or not math.isfinite(largest):
        return 1.0
    wanted = 0.1 * mesh.length / largest
    if wanted < 1.0 and not field.modes:
        return 1.0
    power = 10.0 ** math.floor(math.log10(wanted))
    return next(n * power for n in (5.0, 2.0, 1.0) if n * power <= wanted * (1 + 1e-9))


def plane_position(mesh: Any, cut: Section) -> float:
    """Return the plane's coordinate along its normal, in m."""
    low, high = mesh.bounds[2 * cut.axis], mesh.bounds[2 * cut.axis + 1]
    return float(low + cut.fraction * (high - low))


def section(mesh: Any, cut: Section) -> Any:
    """Clip or slice a mesh (not deformed: the plane goes through the original geometry)."""
    if cut.kind == "none":
        return mesh
    if cut.kind == "mirror":
        return copies(mesh, "mirror")
    if cut.kind == "turn":
        return body(mesh)
    if cut.kind == "clip":
        return mesh.clip(**_plane(mesh, cut), invert=True)
    return mesh.slice(**_plane(mesh, cut))


def _plane(mesh: Any, cut: Section) -> dict[str, list[float]]:
    normal = [0.0, 0.0, 0.0]
    normal[cut.axis] = 1.0
    origin = list(mesh.center)
    origin[cut.axis] = plane_position(mesh, cut)
    return {"normal": normal, "origin": origin}


def warp(mesh: Any, scale: float) -> Any:
    """Move the points by ``scale`` times the displacement attached to the mesh."""
    moved = mesh.copy(deep=True)
    moved.points = mesh.points + scale * mesh.point_data[DISPLACEMENT]
    return moved


NEGLIGIBLE = 1e-12
"""An end of the colour bar this small beside the other is zero.

The solver adds numbers of the size of the range, each with an error of 1e-16 of it, and what
piles up in a large system stays under this. A real value is hidden only if it is smaller too:
no colour tells it from zero, and the text under the picture has it with its digits.
"""


def colour_limits(low: float, high: float, shift: float = 0.0) -> tuple[float, float]:
    """Return the ends of the colour bar; a constant field gets a band around its value.

    Without it the round-off of a uniform temperature would be stretched over all colours. An
    end that is only round-off beside the other (:data:`NEGLIGIBLE`) is 0.

    ``shift`` is how far the zero of the unit is from that of the quantity (273.15 in degC): the
    round-off is that of the whole value, also where it reads 0.
    """
    size = max(abs(low + shift), abs(high + shift))
    if high - low > 1e-9 * size:
        low, high = (0.0 if abs(end) <= NEGLIGIBLE * size else end for end in (low, high))
        return low, high
    margin = 1e-3 * size or 1.0
    return low - margin, high + margin


@dataclass(frozen=True, slots=True)
class Display:
    """How to draw a field.

    Parameters
    ----------
    component : int or None
        The component to colour by; ``None`` for the magnitude (or a scalar).
    section : Section
        A clip or a slice.
    warp : float or None
        Factor on the displacement; ``None`` for the geometry as built.
    arrows : bool
        Whether to draw a vector field's arrows.
    span : FieldRange or None
        The range over all the instants, for colours and arrows that mean the same at each of
        them; ``None`` for the range of the frame shown.
    streamlines : bool
        Whether to draw lines that follow a vector field.
    equal_values : int
        At how many values, evenly spread over the range, to draw where the field has them:
        surfaces in a solid, lines in a flat geometry or in a slice. 0 for none.
    shown : Scale
        The unit of the colours, of their bar and of the equal values. Everything else here, the
        range over all the instants too, is in SI.
    """

    component: int | None = None
    section: Section = Section()
    warp: float | None = None
    arrows: bool = False
    span: FieldRange | None = None
    streamlines: bool = False
    equal_values: int = 0
    shown: Scale = SI


@dataclass(frozen=True, slots=True)
class Marks:
    """What is found in a field to be drawn with it, not deformed (:func:`find_marks`).

    Parameters
    ----------
    streamlines, equal : pyvista.PolyData or None
        The streamlines, and the lines or surfaces of equal value; ``None`` when they are not
        asked for or there are none.
    """

    streamlines: Any = None
    equal: Any = None


@dataclass(frozen=True, slots=True)
class Pin:
    """A mark on the picture, with a text.

    Parameters
    ----------
    text : str
        What it says.
    point : tuple of float
        Where, in the geometry as it is drawn.
    cell : int or None
        A cell of the mesh to outline, the one whose value it is.
    """

    text: str
    point: tuple[float, float, float]
    cell: int | None = None


def value_range(mesh: Any, field: ResultField, display: Display) -> tuple[float, float]:
    """Return the ends of what is coloured: the frame's, or those over all the instants.

    In the unit of the display.
    """
    if display.span is not None:
        low, high = display.span.limits[display.component]
    else:
        colours = values(mesh, field, display.component)
        low, high = float(colours.min()), float(colours.max())
    return display.shown.value(low), display.shown.value(high)


def find_marks(mesh: Any, field: ResultField, display: Display) -> Marks:
    """Find the streamlines and the lines or surfaces of equal value that a display asks for.

    It takes seconds in a large mesh, and needs no plotter: the window does it in a thread.
    """
    whole, cut = _coloured(mesh, field, display), display.section
    flat = mesh.bounds[4] == mesh.bounds[5]
    lines = equal = None
    if display.streamlines and field.vector:
        plane = (cut.axis, plane_position(mesh, cut)) if cut.kind == "slice" else None
        lines = streamlines(whole, field.name, plane)
        if cut.kind == "clip" and lines.n_cells:
            lines = lines.clip(**_plane(mesh, cut), invert=True)
        if (cut.kind == "mirror" or cut.kind == "turn") and lines.n_cells:
            lines = copies(lines, cut.kind)
    if display.equal_values and not (flat and cut.kind == "slice"):  # that is a line
        ends = value_range(mesh, field, display)
        levels = equal_levels(*ends, display.equal_values, display.shown.shift)
        equal = equal_values(section(whole, cut), COLOUR, levels)
    return Marks(*(one if one is not None and one.n_cells else None for one in (lines, equal)))


def _coloured(mesh: Any, field: ResultField, display: Display) -> Any:
    import numpy as np

    whole = mesh.copy(deep=False)
    target = whole.point_data if field.name in mesh.point_data else whole.cell_data
    target[COLOUR] = display.shown.values(values(mesh, field, display.component))
    whole.cell_data[CELL] = np.arange(mesh.n_cells)
    return whole


def cut_of(mesh: Any, cut: Section) -> Any:
    """Return what a section leaves of a frame, each cell with its number (:data:`CELL`).

    A body made of an axisymmetric section has no values but those of the section: that is it.
    """
    import numpy as np

    whole = mesh.copy(deep=False)
    whole.cell_data[CELL] = np.arange(mesh.n_cells)
    return section(whole, cut) if cut.plane else whole


BAR_BOTTOM, BAR_HEIGHT = 8, 74
VIEW_ANGLE = 30.0
"""Of a camera that was not zoomed, in degrees."""
"""Where the colour bar with its numbers and title starts and how high it is, in points."""

DOT, LABEL_SIZE = 4, 13
"""The radius of the dot that marks a value read, and the size of its letters, in points."""

NO_BAR = 0.03
"""The part of the height that is left at the foot of a picture without a colour bar."""

CATCH_PX = 5
"""How near a line, in pixels of the window, a click meets it."""

LEAST_WINDOW = 50
"""Pixels under which a window is one that Qt has not laid out yet."""

MOVED = 5e-3
"""How far the point of view goes from that of the start to be one of its own, in diagonals."""

FILLED = 0.88
"""The part of the free room that the geometry takes when a view starts."""


BarKind = Literal["picture", "none"]


class ResultsScene:
    """A field drawn in a PyVista plotter.

    Parameters
    ----------
    plotter : pyvista.BasePlotter
        Where to draw: ``pyvista.Plotter(off_screen=True)`` or a ``QtInteractor``.
    text_scale : float, optional
        Factor on the size of the letters, for a picture whose size is known (a video's).
    paint : Paint, optional
        The colours; those of a light background when omitted, as for a video.
    studio : Studio, optional
        Draws in the presentation look; for a picture whose size does not change.
    bar : {"picture", "none"}, optional
        The colour bar under the picture (:mod:`omphys_gui.view3d.bar`), or none.
    """

    def __init__(
        self,
        plotter: Any,
        text_scale: float | None = None,
        paint: Paint = LIGHT,
        studio: Studio | None = None,
        bar: BarKind = "picture",
    ) -> None:
        self.plotter = plotter
        self.paint = paint
        self._text_scale = text_scale or 1.0
        self.studio = studio
        self.bar = bar
        self.beside: tuple[Any, ...] = ()
        """What another figure with the same camera shows: the view has room for it too."""
        self.shared = False
        """Whether another figure has the same camera."""
        self.arrows_of: float | None = None
        """The size that the arrows go by, where it is not that of the geometry shown."""
        self._table: Any = None
        self._bar: tuple[int, int] | None = None
        """The size of the window for which the colour bar was drawn, while there is one."""
        self._shaded = False
        self._mapper: Any = None
        self._size: tuple[float, float] | None = None
        self._fit = 1.0
        self.limits: tuple[float, float] | None = None
        """The ends of the colour bar shown."""
        self.title = ""
        """The title of the colour bar shown."""
        self.drawn: Any = None
        """The mesh drawn: cut, deformed, with its colours as ``omphys_colour``."""
        self._still: Any = None
        self._scale = 0.0
        self._outlined: dict[str, tuple[Any, Any]] = {}
        self._edges: tuple[Any, Any, Any] | None = None  # drawn, not moved, and their movement
        self._whole: Any = None
        self._warped: float | None = None
        self._halves = False
        self._labels: list[tuple[Any, Any]] = []
        self._seen: list[tuple[Any, Any]] = []
        """What is drawn in the colours of the field, each with itself before it was deformed."""
        self._shapes: tuple[Any, Any] | None = None
        """What is to be seen whole: the geometry, and it as it is drawn."""
        self._flat = False
        self._middle: tuple[Any, float] | None = None
        """The centre and the diagonal of the geometry shown."""
        self._home: dict[str, list[float]] | None = None
        """The point of view with which results open."""
        plotter.renderer.AddObserver("StartEvent", lambda *_: self._lay_out())

    def show(
        self,
        mesh: Any,
        field: ResultField,
        display: Display,
        *,
        keep_camera: bool = False,
        camera: Mapping[str, Any] | None = None,
        marks: Marks | None = None,
        pins: Sequence[Pin] = (),
        render: bool = True,
    ) -> None:
        """Draw a loaded frame.

        Parameters
        ----------
        mesh : pyvista.UnstructuredGrid
            From :func:`load_frame`, with :func:`attach_displacement` done if it is deformed.
        field : ResultField
            The field it holds.
        display : Display
            How to draw it. The colours span the whole frame, cut or not, or all the instants
            (``display.span``).
        keep_camera : bool, optional
            Whether to leave the point of view as it is.
        camera : mapping, optional
            Another point of view to start with, as :meth:`camera_moved` returned it.
        marks : Marks, optional
            What :func:`find_marks` gave for this display; found here when omitted.
        pins : sequence of Pin, optional
            Values to write on the picture.
        render : bool, optional
            Whether to bring it to the screen now.
        """
        import numpy as np

        self.limits = colour_limits(*value_range(mesh, field, display), display.shown.shift)
        self.title = field.title(display.component, display.shown.unit)
        if marks is None:
            marks = find_marks(mesh, field, display)
        shown = section(_coloured(mesh, field, display), display.section)
        self._still, self._scale, self._edges = None, 0.0, None
        grown = display.warp != self._warped and self.camera_moved() is None
        self._whole, self._warped = mesh, display.warp
        self._halves = display.section.kind in ("mirror", "turn")
        self._seen = []
        cut = shown
        if display.warp is not None and shown.n_points:
            self._still, self._scale = shown, display.warp
            shown = warp(shown, display.warp)
        self.drawn = shown

        self.clear(render=False)
        before = None
        if self.studio is not None:
            moved = tells_displacement(field, display.component) and self._from_zero()
            self._table = colours(field.unit, moved=moved)
            before, self.studio.skin = self.studio.skin, None
        turned = display.section.kind == "turn"
        halves = turned or display.section.kind == "mirror"
        flat = mesh.bounds[4] == mesh.bounds[5] and not turned
        whole = cut if halves else mesh
        # In 2D the outline also tells the dark end of the colours from a dark background.
        apart = flat and self.paint != LIGHT
        # In a solid they are inside: the solid gives way to them.
        marked = marks.streamlines is not None or marks.equal is not None
        inside = marked and not flat and not turned and display.section.kind != "slice"
        behind = display.warp is not None or display.section.plane
        if self.studio is not None:  # it would only be in the way, but round a lonely slice
            behind = apart = display.section.kind == "slice"
        if apart or behind:
            self.plotter.add_mesh(
                self._outline("whole", whole),
                color="gray",
                line_width=1,
                name=OUTLINE_ACTOR,
                reset_camera=False,
                pickable=False,
            )
        if shown.n_points:
            if not flat and self.studio is not None:
                self.studio.skin = Skin(cut, COLOUR, DISPLACEMENT, before)
                self.studio.glass = inside
            if not inside:
                self._draw_body(shown, solid=not flat and display.section.kind != "slice")
                self._seen.append((shown, in_section(cut) if halves else cut))
            self._draw_marks(marks, display.warp, solid=not flat and not turned, alone=inside)
            if not flat:
                self._draw_edges(cut)
            self._draw_bar(shaded=not flat and display.section.kind != "slice")
            if display.arrows and field.vector:
                largest = display.span.largest if display.span is not None else None
                if turned:  # on its two faces, where they lie
                    shown = copies(mesh, "turn")
                    shown = shown if display.warp is None else warp(shown, display.warp)
                self._draw_arrows(shown, field, self.arrows_of or mesh.length, largest)
        self._draw_pins(pins)
        self.plotter.set_background(self.paint.paper)
        self._shapes = whole, shown
        if self.studio is not None:
            self.studio.turned = turned
            around = mesh if display.section.kind == "slice" else None
            if display.arrows and field.vector:
                self.studio.margin = 0.84  # they reach out of the body
            self._set_stage(shown, around, flat=flat, keep_camera=keep_camera)
        elif not keep_camera:
            if flat:
                self.plotter.view_xy()
            elif turned:  # the axis up, and the quarter that is missing in front
                self.plotter.view_vector((1.0, 0.9, 1.0), viewup=(0.0, 1.0, 0.0))
            else:
                self.plotter.view_isometric()
            self._flat = flat
            self._fill()
            self._middle = np.asarray(whole.center, dtype=float), float(whole.length)
            self._home = self._seen_from()
            if camera is not None:
                self._look(camera)
        elif grown and self._home is not None:  # deformed by another scale: else over the bar
            self._fill()
            self._home = self._seen_from()
        if render:
            self.plotter.render()

    @property
    def shapes(self) -> tuple[Any, ...]:
        """What is to be seen whole: the geometry, and it as it is drawn."""
        return self._shapes or ()

    @property
    def reach(self) -> tuple[float, float] | None:
        """Half the width and half the height that all of it takes, seen from the start."""
        return self._size

    def colour_table(self) -> Any:
        """Return the colours of the bar, from the lowest value to the highest."""
        return self._bar_colours()

    def frame(self) -> None:
        """See all of what is shown, a solid from where it is seen now."""
        if self._shapes is None or self.drawn is None:
            return
        if self._flat:
            self.plotter.view_xy()
        self._shapes = self._shapes[0], self.drawn
        self._fill()
        self.plotter.render()

    def _fill(self) -> None:
        """Put the camera as far as takes all of it; the zoom is found before it is drawn."""
        import numpy as np

        assert self._shapes is not None
        self.plotter.camera.SetViewAngle(VIEW_ANGLE)
        shapes = [mesh for mesh in (*self._shapes, *self.beside) if mesh.n_points]
        if self.beside and shapes:
            sides = np.array([mesh.bounds for mesh in shapes])
            ends = np.column_stack((sides[:, ::2].min(axis=0), sides[:, 1::2].max(axis=0)))
            self.plotter.reset_camera(bounds=tuple(ends.ravel().tolist()))
        else:
            self.plotter.reset_camera()
        self._size = self._seen_size(*shapes)
        self._fit = 1.0

    def _from_zero(self) -> bool:
        """Return whether the colours start where there is next to nothing."""
        assert self.limits is not None
        low, high = self.limits
        return 0.0 <= low <= 0.05 * high

    def _draw_body(self, shown: Any, *, solid: bool) -> None:
        """Draw the geometry in the colours of the field."""
        studio = self.studio
        if studio is None or not solid or studio.skin is None or studio.skin.surface is None:
            self._draw_values(shown, FIELD_ACTOR, line_width=6, point_size=12)
            return
        assert self.limits is not None
        studio.skin.move(self._scale)
        studio.draw(self._table, self.limits, COLOUR, FIELD_ACTOR)

    def _draw_bar(self, *, shaded: bool) -> None:
        if self.bar == "none":
            return
        assert self.limits is not None
        size = self.plotter.window_size
        self._bar = int(size[0]), int(size[1])
        self._shaded = shaded
        draw_bar(
            self.plotter,
            self._bar_colours(),
            self.title,
            self.limits,
            self._pixels(1.0),
            self._colour(self.paint.ink),
            shade=DARKEST if shaded and self.studio is not None else 1.0,
        )

    def _bar_colours(self) -> Any:
        import numpy as np
        from matplotlib import colormaps

        if self.studio is not None:
            return seen_colours(self._table)
        return colormaps[COLOUR_MAP](np.linspace(0.0, 1.0, 256))[:, :3]

    def _set_stage(self, shown: Any, around: Any, *, flat: bool, keep_camera: bool) -> None:
        """Put the camera, the lights and the floor of the presentation in their places.

        Once: in the pictures that follow only the body and its shadow move. A point of view
        that is given is kept; the body then fills the picture, unless part of it was out of
        it, which is taken for a detail that was wanted.
        """
        import numpy as np

        studio = self.studio
        assert studio is not None
        if studio.ready:
            studio.moved()
            return
        studio.ready = True
        skin = studio.skin
        if skin is not None and skin.surface is not None:
            sides = (self._scale, -self._scale) if studio.swings else (self._scale,)
            points = np.vstack([skin.points(side) for side in sides])
        else:
            points = np.asarray(shown.points, dtype=float)
        if around is not None:  # its outline is drawn too
            points = np.vstack((points, around.points))
        body = points
        if studio.reach is not None:
            points = np.vstack((points, studio.reach))
        width, height = map(float, self.plotter.window_size)
        foot = self._bar_share()
        self.plotter.camera.SetWindowCenter(0.0, studio.head - foot)
        filled = FILLED_FRAME * studio.margin
        room = filled * width / height, filled * (1.0 - foot - studio.head)
        if not keep_camera:
            if flat:
                self.plotter.view_xy()
            studio.place(points, room, choose=not flat)
        elif self._sees_all(body, width / height):
            studio.place(points, room, choose=False)
        if not flat:
            studio.light()
            studio.lay_floor(points)
            studio.settle(points)

    def _sees_all(self, points: Any, shape: float) -> bool:
        import numpy as np
        import pyvista as pv

        camera = self.plotter.camera
        centre = camera.GetWindowCenter()
        camera.SetWindowCenter(0.0, 0.0)
        matrix: Any = pv.array_from_vtkmatrix(
            camera.GetCompositeProjectionTransformMatrix(shape, -1.0, 1.0)
        )
        camera.SetWindowCenter(*centre)
        seen = np.column_stack((points, np.ones(len(points)))) @ matrix.T
        return bool((seen[:, 3] > 0).all() and (np.abs(seen[:, :2] / seen[:, 3:]) <= 1.0).all())

    def _draw_values(self, mesh: Any, name: str, **how: Any) -> None:
        """Draw something in the colours of the field; the colour bar is that of the first."""
        actor = self.plotter.add_mesh(
            mesh,
            scalars=COLOUR,
            cmap=COLOUR_MAP,
            clim=self.limits,
            name=name,
            reset_camera=False,
            show_scalar_bar=False,
            **({"lighting": False} | how),  # the colour is the value: a shade would be another
        )
        if self._table is not None:
            assert self.limits is not None
            actor.mapper.SetLookupTable(lookup(seen_colours(self._table), self.limits))
            actor.mapper.UseLookupTableScalarRangeOn()
            if how.get("lighting"):
                light(actor)
        self._mapper = self._mapper or actor.mapper

    def _draw_marks(self, marks: Marks, scale: float | None, *, solid: bool, alone: bool) -> None:
        """Draw the streamlines and the lines or surfaces of equal value, deformed as the rest.

        Where they lie on the colours of the field they have the colour of the texts, else that
        of the field: in a solid the streamlines leave the slice.
        """
        for mesh, name in ((marks.equal, EQUAL_ACTOR), (marks.streamlines, STREAMLINES_ACTOR)):
            if mesh is None:
                continue
            moved = mesh if scale is None else warp(mesh, scale)
            if not (alone or (solid and name == STREAMLINES_ACTOR)):
                self.plotter.add_mesh(
                    moved,
                    color=self.paint.ink,
                    line_width=2,
                    name=name,
                    reset_camera=False,
                    show_scalar_bar=False,
                    pickable=False,
                )
                continue
            self._seen.append((moved, mesh))
            if name == EQUAL_ACTOR:  # of one colour each: without light it would have no shape
                self._draw_values(moved, name, lighting=True, ambient=0.55, diffuse=0.5)
            else:
                if self.studio is None:
                    self._draw_values(moved, name, line_width=3)
                else:
                    tubes = moved.tube(radius=2e-3 * mesh.length)
                    self._draw_values(tubes, name, lighting=True)

    def pin(self, pins: Sequence[Pin]) -> None:
        """Write these values on the picture, in place of those there."""
        for name in DRAWN:
            if name.startswith(PIN):
                self.plotter.remove_actor(name, reset_camera=False, render=False)
        self._draw_pins(pins)
        self.plotter.render()

    def _draw_pins(self, pins: Sequence[Pin]) -> None:
        self._labels = []
        for number, pin in enumerate(pins):
            name = f"{PIN}-{number}"
            if pin.cell is not None:
                cell = self._whole.extract_cells([pin.cell])
                if self._warped is not None:
                    cell = warp(cell, self._warped)
                self.plotter.add_mesh(
                    cell.extract_all_edges(),
                    color=self.paint.ink,
                    line_width=2,
                    name=f"{name}-cell",
                    reset_camera=False,
                    show_scalar_bar=False,
                    pickable=False,
                )
            dot, text = _dot(pin.point, self._pixels(DOT)), _label(pin, self.paint)
            text.GetTextProperty().SetFontSize(max(round(self._pixels(LABEL_SIZE)), 8))
            for actor, part in ((dot, "points"), (text, "labels")):
                self.plotter.add_actor(
                    actor, name=f"{name}-{part}", reset_camera=False, pickable=False, render=False
                )
            dot.GetProperty().SetColor(*self._colour(self.paint.ink))
            self._labels.append((pin.point, text))

    @staticmethod
    def _colour(name: str) -> tuple[float, float, float]:
        import pyvista as pv

        red, green, blue = pv.Color(name).float_rgb
        return red, green, blue

    def _part_labels(self) -> None:
        """Put each text beside its place, inside the window and off the others."""
        import pyvista as pv

        if not self._labels:
            return
        width, height = self.plotter.window_size
        renderer = self.plotter.renderer
        # Not by the renderer, which still has the shape of the window before it was laid out.
        matrix: Any = pv.array_from_vtkmatrix(
            self.plotter.camera.GetCompositeProjectionTransformMatrix(width / height, -1.0, 1.0)
        )
        dot = self._pixels(DOT)
        places = []
        for point, _ in self._labels:
            across, up, _, deep = matrix @ (*point, 1.0)
            places.append((width * (1.0 + across / deep) / 2, height * (1.0 + up / deep) / 2))
        # A text over the dot of another would be taken for its value.
        taken = [(x - dot, y - dot, x + dot, y + dot) for x, y in places]
        for (x, y), (_, text) in zip(places, self._labels, strict=True):
            size = [0.0, 0.0]
            text.GetSize(renderer, size)
            wide, high = size
            away = 1.5 * dot
            boxes = [
                (x_low, y + side * (away + row * 1.2 * high) - (high if side < 0 else 0.0))
                for row in range(3)
                for side in (1, -1)
                for x_low in (x + away, x - away - wide)
            ]
            free = [
                (low, bottom, low + wide, bottom + high)
                for low, bottom in boxes
                if 0 <= low <= width - wide and 0 <= bottom <= height - high
            ]
            apart = [box for box in free if not any(_overlap(box, other) for other in taken)]
            box = next(iter(apart or free), (x + away, y + away, x + away + wide, y + away + high))
            taken.append(box)
            text.SetPosition(round(box[0]), round(box[1]))

    def spot_at(self, x: float, y: float) -> Spot | None:
        """Return the place of the geometry as built under a point of the window.

        The first thing met that has the colours of the field; ``None`` beside it. ``x`` and
        ``y`` are VTK's display coordinates.
        """

        def there(across: float, deep: float) -> tuple[float, float, float]:
            renderer = self.plotter.renderer
            renderer.SetDisplayPoint(across, y, deep)
            renderer.DisplayToWorld()
            a, b, c, w = renderer.GetWorldPoint()
            return a / w, b / w, c / w

        start, end = there(x, 0.0), there(x, 1.0)
        reach = CATCH_PX * math.dist(start, there(x + 1.0, 0.0))
        met = [hit(drawn, still, start, end, reach) for drawn, still in self._seen]
        found = [one for one in met if one is not None]
        if not found:
            return None
        spot = min(found, key=lambda one: one[0])[1]
        if self._halves and self._whole.find_containing_cell(spot.point) < 0:
            # The sides of a circle that is drawn are straight, and pass beside it.
            _, near = self._whole.find_closest_cell(spot.point, return_closest_point=True)
            return Spot((float(near[0]), float(near[1]), float(near[2])))
        return spot

    def _seen_from(self) -> dict[str, list[float]]:
        """Return the point of view, from the centre of the geometry in its diagonals."""
        import numpy as np

        assert self._middle is not None
        centre, size = self._middle
        camera = self.plotter.camera
        return {
            "position": _rounded((np.asarray(camera.position) - centre) / size),
            "target": _rounded((np.asarray(camera.focal_point) - centre) / size),
            "up": _rounded(camera.up),
        }

    def _look(self, where: Mapping[str, Any]) -> None:
        """Look from a point of view that :meth:`_seen_from` gave, on this geometry."""
        import numpy as np

        assert self._middle is not None
        centre, size = self._middle
        camera = self.plotter.camera
        camera.position = tuple(centre + size * np.asarray(where["position"], dtype=float))
        camera.focal_point = tuple(centre + size * np.asarray(where["target"], dtype=float))
        camera.up = tuple(np.asarray(where["up"], dtype=float))
        self.plotter.renderer.ResetCameraClippingRange()

    def camera_moved(self) -> dict[str, list[float]] | None:
        """Return the point of view, to be kept; ``None`` while it is that of the start.

        In diagonals of the geometry from its centre: it fits a geometry of another size too.
        """
        if self._home is None:
            return None
        seen = self._seen_from()
        far = max(math.dist(seen[key], self._home[key]) for key in seen)
        return seen if far > MOVED else None

    def _pixels(self, length: float) -> float:
        """Return a length at the size of the letters, in pixels of this screen."""
        return length * self._text_scale * float(self.plotter.render_window.GetDPI()) / 72.0

    def _bar_share(self) -> float:
        """Return the part of the window's height that the colour bar takes, at most a half."""
        if self.bar == "none":
            return NO_BAR
        height = float(self.plotter.window_size[1])
        return min(self._pixels(BAR_BOTTOM + BAR_HEIGHT) / height, 0.5)

    def _seen_size(self, *meshes: Any) -> tuple[float, float]:
        """Return the half width and half height of what is drawn, in half heights of the view."""
        import numpy as np
        import pyvista as pv

        boxes = [pv.Box(mesh.bounds).points for mesh in meshes if mesh.n_points]
        corners = np.vstack(boxes) if boxes else np.zeros((1, 3))
        camera = self.plotter.camera
        camera.SetWindowCenter(0.0, 0.0)
        matrix: Any = pv.array_from_vtkmatrix(
            camera.GetCompositeProjectionTransformMatrix(1.0, -1.0, 1.0)
        )
        seen = np.column_stack((corners, np.ones(len(corners)))) @ matrix.T
        half = np.abs(seen[:, :2] / seen[:, 3:]).max(axis=0)
        return max(float(half[0]), 1e-6), max(float(half[1]), 1e-6)

    def _fitting_zoom(self) -> float:
        """Return the zoom with which what is drawn fills the window above the colour bar."""
        assert self._size is not None
        width, height = map(float, self.plotter.window_size)
        across, up = self._size
        fit = FILLED * min(width / height / across, (1.0 - self._bar_share()) / up)
        if self.shared:  # low figures: a long part would be drawn over the axes in the corner
            corner = self._pixels(ROOM)
            left = (width - fit * across * height) / 2.0
            under = (height - fit * up * height) / 2.0
            if left < corner and under < corner:
                fit = min(fit, max(width - 2.0 * corner, width / 2.0) / height / across)
        return fit

    def _lay_out(self) -> None:
        """Fit what is drawn to the window, then the texts to what is drawn."""
        self._make_room()
        if self.shared:  # the other figure has other things before the camera
            self.plotter.renderer.ResetCameraClippingRange()
        self._part_labels()

    def _make_room(self) -> None:
        """Fit the colour bar to the window and centre the geometry above it, before drawing.

        The letters do not shrink with the window, so neither does the bar. A window of another
        size keeps the zoom that the user has set.
        """
        width, height = self.plotter.window_size
        if self.studio is not None or min(width, height) < LEAST_WINDOW:  # not laid out yet
            return
        if self._bar is None and self.bar != "none":
            return
        top = self._bar_share()
        if self._bar is not None and self._bar != (width, height):
            self._draw_bar(shaded=self._shaded)
        camera = self.plotter.camera
        camera.SetWindowCenter(0.0, -top)
        if self._size is not None and (fit := self._fitting_zoom()) != self._fit:
            camera.Zoom(fit / self._fit)
            self._fit = fit

    def caption(self, text: str) -> None:
        """Write a line in the upper left corner, in place of the one before (an instant)."""
        self.plotter.add_text(
            text,
            position=(0.015, 0.94),
            viewport=True,
            font_size=max(round(10 * self._text_scale), 5),
            color=self.paint.ink,
            name=CAPTION_ACTOR,
            render=False,
        )

    def clear(self, *, render: bool = True) -> None:
        """Remove what is drawn."""
        for name in DRAWN:
            self.plotter.remove_actor(name, reset_camera=False, render=False)
        remove_bar(self.plotter)
        self._bar = self._mapper = None
        self._labels = []
        if render:
            self.plotter.render()

    def swing(self, factor: float) -> None:
        """Move what is drawn to ``factor`` times its displacement (a mode's oscillation).

        Only the points move, so it is fast; the colours stay those of the whole shape. Nothing
        happens if the geometry is not drawn deformed.
        """
        if self._still is None:
            return
        self.drawn.points = (
            self._still.points + factor * self._scale * self._still.point_data[DISPLACEMENT]
        )
        if self._edges is not None:
            drawn, still, movement = self._edges
            drawn.points = still + factor * self._scale * movement
        if self.studio is not None:
            self.studio.swing(factor * self._scale)
        self.plotter.render()

    def _draw_edges(self, cut: Any) -> None:
        """Draw the edges of what is seen, deformed as it is: no light shows its shape."""
        edges = self._outline("cut", cut).copy(deep=True)
        if not edges.n_points:
            return  # a sphere has none
        if self._still is not None:
            still, movement = edges.points.copy(), cut.point_data[DISPLACEMENT][edges[PLACE]]
            edges.points = still + self._scale * movement
            self._edges = edges, still, movement
        self.plotter.add_mesh(
            edges,
            color=self.paint.ink if self.studio is None else EDGE,
            line_width=2 if self.studio is None else 1.2 * self._text_scale,
            opacity=1.0 if self.studio is None else 0.45,
            name=EDGES_ACTOR,
            reset_camera=False,
            pickable=False,
            show_scalar_bar=False,
        )

    def _outline(self, what: str, mesh: Any) -> Any:
        """Return a mesh's edges, not deformed, found once while its points stay the same."""
        import numpy as np

        points = np.asarray(mesh.points)
        if what not in self._outlined or not np.array_equal(self._outlined[what][0], points):
            self._outlined[what] = points, outline(mesh)
        return self._outlined[what][1]

    def _draw_arrows(
        self, shown: Any, field: ResultField, length: float, longest: float | None
    ) -> None:
        import numpy as np
        import pyvista as pv

        source = shown if field.name in shown.point_data else shown.cell_centers()
        step = max(1, math.ceil(source.n_points / MAX_ARROWS))
        vectors = np.zeros((source.n_points, 3))
        array = np.asarray(source.point_data[field.name], dtype=float)
        vectors[:, : array.shape[1]] = array
        vectors = vectors[::step]
        size = np.linalg.norm(vectors, axis=1)
        largest = longest or float(size.max(initial=0.0))
        if largest <= 0.0 or not size.any():
            return
        points = pv.PolyData(np.asarray(source.points)[::step])
        points["direction"] = vectors
        points["size"] = size / largest
        arrows = points.glyph(orient="direction", scale="size", factor=0.08 * length)
        self.plotter.add_mesh(
            arrows,
            color=self.paint.ink,
            name=ARROWS_ACTOR,
            reset_camera=False,
            show_scalar_bar=False,
            pickable=False,
        )


def _dot(point: Any, radius: float) -> Any:
    """Return a dot of a size in pixels at a place of the geometry, over all that is drawn."""
    import vtk  # type: ignore[import-untyped]

    disc = vtk.vtkRegularPolygonSource()
    disc.SetNumberOfSides(24)
    disc.SetRadius(radius)
    mapper = vtk.vtkPolyDataMapper2D()
    mapper.SetInputConnection(disc.GetOutputPort())
    actor = vtk.vtkActor2D()
    actor.SetMapper(mapper)
    actor.GetPositionCoordinate().SetCoordinateSystemToWorld()
    actor.GetPositionCoordinate().SetValue(*point)
    return actor


def _label(pin: Pin, paint: Paint) -> Any:
    """Return the text of a pin, on a ground of its own to be read over any colour."""
    import vtk

    actor = vtk.vtkTextActor()
    actor.SetInput(f" {pin.text} ")
    actor.GetPositionCoordinate().SetCoordinateSystemToDisplay()
    letters = actor.GetTextProperty()
    letters.SetColor(*ResultsScene._colour(paint.ink))
    letters.SetBackgroundColor(*ResultsScene._colour(paint.paper))
    letters.SetBackgroundOpacity(0.85)
    return actor


def _overlap(one: tuple[float, ...], other: tuple[float, ...]) -> bool:
    return one[0] < other[2] and other[0] < one[2] and one[1] < other[3] and other[1] < one[3]


def _rounded(values: Any) -> list[float]:
    return [round(float(value), 4) + 0.0 for value in values]


def outline(mesh: Any) -> Any:
    """Return the edges of the original geometry (a 1D model: its line).

    Their point data :data:`PLACE` says which point of the mesh each one is.
    """
    import numpy as np
    import pyvista as pv
    from vtkmodules.vtkFiltersGeometry import vtkGeometryFilter

    # Merged, since a field that jumps has points of its own in each cell: every cell's edges
    # would count as an outer boundary. In a solid that is before the faces
    # inside are left out: two cells hide the face between them only if they share its points,
    # which the files give to the last digit but one.
    outer = vtkGeometryFilter()  # PyVista's own names for it change between versions
    bare = mesh.copy(deep=False)
    bare.clear_data()
    bare.point_data[PLACE] = np.arange(mesh.n_points)
    if isinstance(bare, pv.UnstructuredGrid):
        bare = bare.clean(tolerance=1e-9, average_point_data=False, produce_merge_map=False)
    outer.SetInputData(bare)
    outer.Update()
    surface = pv.wrap(outer.GetOutput()).clean()
    if mesh.bounds[2] == mesh.bounds[3] and mesh.bounds[4] == mesh.bounds[5]:
        return surface
    return surface.extract_feature_edges(
        boundary_edges=True, feature_edges=True, manifold_edges=False, non_manifold_edges=False
    )
