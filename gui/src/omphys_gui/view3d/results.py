"""Load and draw the fields of a run with PyVista (ADR 0036 §7; no Qt).

:func:`load_frame` reads one instant of a :class:`~omphys_gui.model.results.ResultField`;
:func:`section` clips or slices it and :func:`warp` deforms it; :class:`ResultsScene` puts
the outcome in a plotter (an off-screen ``pyvista.Plotter`` or the GUI's ``QtInteractor``).
Later views (a plot over a line, probes, an animation, a sweep's table) can start from
:func:`load_frame` without a plotter.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal

from omphys_gui.model.results import Frame, ResultField, ResultsError, missing_files

COLOUR_MAP = "viridis"
FIELD_ACTOR = "omphys-field"
ARROWS_ACTOR = "omphys-arrows"
OUTLINE_ACTOR = "omphys-undeformed"
DISPLACEMENT = "omphys_displacement"
"""Point array :func:`attach_displacement` adds, always with 3 components, in m."""

MAX_ARROWS = 400
"""Arrows drawn at most: the points are thinned out evenly."""

SectionKind = Literal["none", "clip", "slice"]


@dataclass(frozen=True, slots=True)
class Section:
    """A plane through the geometry.

    Parameters
    ----------
    kind : {"none", "clip", "slice"}
        ``clip`` keeps the part below the plane, ``slice`` only what lies in it.
    axis : int
        The plane's normal: 0, 1 or 2 for x, y or z.
    fraction : float
        Where the plane crosses the geometry's extent along ``axis``, from 0 to 1.
    """

    kind: SectionKind = "none"
    axis: int = 0
    fraction: float = 0.5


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
        raise ResultsError(f"{missing[0].name} is missing from {missing[0].parent}")
    try:
        mesh = pv.read(frame.file)
    except Exception as error:  # VTK raises many kinds for a broken file
        raise ResultsError(f"cannot read {frame.file.name}: {error}") from error
    if not isinstance(mesh, pv.UnstructuredGrid) or mesh.n_cells == 0:
        raise ResultsError(f"{frame.file.name} holds no cells")
    if "vtkGhostType" in mesh.cell_data:
        ghosts = mesh.cell_data["vtkGhostType"] != 0
        if ghosts.any():
            mesh = mesh.extract_cells(~ghosts)
    for data in (mesh.point_data, mesh.cell_data):
        for name in [n for n in data if n != field.name]:
            del data[name]
    if field.name not in mesh.array_names:
        raise ResultsError(f"{frame.file.name} holds no field {field.name}")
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
            raise ResultsError(f"{field.name} is not known on the whole geometry of this field")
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
    normal = [0.0, 0.0, 0.0]
    normal[cut.axis] = 1.0
    origin = list(mesh.center)
    origin[cut.axis] = plane_position(mesh, cut)
    if cut.kind == "clip":
        return mesh.clip(normal=normal, origin=origin, invert=True)
    return mesh.slice(normal=normal, origin=origin)


def warp(mesh: Any, scale: float) -> Any:
    """Move the points by ``scale`` times the displacement attached to the mesh."""
    moved = mesh.copy(deep=True)
    moved.points = mesh.points + scale * mesh.point_data[DISPLACEMENT]
    return moved


def colour_limits(low: float, high: float) -> tuple[float, float]:
    """Return the ends of the colour bar; a constant field gets a band around its value.

    Without it the round-off of a uniform temperature would be stretched over all colours.
    """
    size = max(abs(low), abs(high))
    if high - low > 1e-9 * size:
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
    """

    component: int | None = None
    section: Section = Section()
    warp: float | None = None
    arrows: bool = False


class ResultsScene:
    """A field drawn in a PyVista plotter.

    Parameters
    ----------
    plotter : pyvista.BasePlotter
        Where to draw: ``pyvista.Plotter(off_screen=True)`` or a ``QtInteractor``.
    """

    def __init__(self, plotter: Any) -> None:
        self.plotter = plotter
        self.limits: tuple[float, float] | None = None
        """The ends of the colour bar shown."""
        self.title = ""
        """The title of the colour bar shown."""
        self.drawn: Any = None
        """The mesh drawn: cut, deformed, with its colours as ``omphys_colour``."""

    def show(
        self, mesh: Any, field: ResultField, display: Display, *, keep_camera: bool = False
    ) -> None:
        """Draw a loaded frame.

        Parameters
        ----------
        mesh : pyvista.UnstructuredGrid
            From :func:`load_frame`, with :func:`attach_displacement` done if it is deformed.
        field : ResultField
            The field it holds.
        display : Display
            How to draw it. The colours always span the whole frame, cut or not.
        keep_camera : bool, optional
            Whether to leave the point of view as it is.
        """
        colours = values(mesh, field, display.component)
        self.limits = colour_limits(float(colours.min()), float(colours.max()))
        self.title = field.title(display.component)
        whole = mesh.copy(deep=False)
        target = whole.point_data if field.name in mesh.point_data else whole.cell_data
        target["omphys_colour"] = colours
        shown = section(whole, display.section)
        if display.warp is not None and shown.n_points:
            shown = warp(shown, display.warp)
        self.drawn = shown

        self.clear(render=False)
        flat = mesh.bounds[4] == mesh.bounds[5]
        if display.warp is not None or display.section.kind != "none":
            self.plotter.add_mesh(
                _outline(mesh),
                color="gray",
                line_width=1,
                name=OUTLINE_ACTOR,
                reset_camera=False,
                pickable=False,
            )
        if shown.n_points:
            self.plotter.add_mesh(
                shown,
                scalars="omphys_colour",
                cmap=COLOUR_MAP,
                clim=self.limits,
                lighting=not flat,
                line_width=6,
                point_size=12,
                name=FIELD_ACTOR,
                reset_camera=False,
                show_scalar_bar=False,
            )
            bar = self.plotter.add_scalar_bar(
                title=self.title,
                mapper=self.plotter.mapper,
                n_labels=5,
                fmt="%.5g",
                color="black",
                title_font_size=16,
                label_font_size=14,
                position_x=0.15,
                position_y=0.02,
                width=0.7,
                height=0.13,
                render=False,
            )
            bar.SetVerticalTitleSeparation(10)  # the title's letters touch the numbers
            if display.arrows and field.vector:
                self._draw_arrows(shown, field, mesh.length)
        self.plotter.set_background("white")
        if not keep_camera:
            if flat:
                self.plotter.view_xy()
            else:
                self.plotter.view_isometric()
            self.plotter.reset_camera()
            self.plotter.camera.zoom(1.25)
        self.plotter.render()

    def clear(self, *, render: bool = True) -> None:
        """Remove what is drawn."""
        for name in (FIELD_ACTOR, ARROWS_ACTOR, OUTLINE_ACTOR):
            self.plotter.remove_actor(name, reset_camera=False, render=False)
        for title in list(self.plotter.scalar_bars.keys()):
            self.plotter.remove_scalar_bar(title, render=False)
        if render:
            self.plotter.render()

    def _draw_arrows(self, shown: Any, field: ResultField, length: float) -> None:
        import numpy as np
        import pyvista as pv

        source = shown if field.name in shown.point_data else shown.cell_centers()
        step = max(1, math.ceil(source.n_points / MAX_ARROWS))
        vectors = np.zeros((source.n_points, 3))
        array = np.asarray(source.point_data[field.name], dtype=float)
        vectors[:, : array.shape[1]] = array
        vectors = vectors[::step]
        size = np.linalg.norm(vectors, axis=1)
        largest = float(size.max(initial=0.0))
        if largest <= 0.0:
            return
        points = pv.PolyData(np.asarray(source.points)[::step])
        points["direction"] = vectors
        points["size"] = size / largest
        arrows = points.glyph(orient="direction", scale="size", factor=0.08 * length)
        self.plotter.add_mesh(
            arrows,
            color="black",
            name=ARROWS_ACTOR,
            reset_camera=False,
            show_scalar_bar=False,
            pickable=False,
        )


def _outline(mesh: Any) -> Any:
    """Return the edges of the original geometry (a 1D model: its line)."""
    import pyvista as pv
    from vtkmodules.vtkFiltersGeometry import vtkGeometryFilter

    # Merged, since a field that jumps has points of its own in each cell: every cell's edges
    # would count as an outer boundary.
    outer = vtkGeometryFilter()  # PyVista's own names for it change between versions
    outer.SetInputData(mesh)
    outer.Update()
    surface = pv.wrap(outer.GetOutput()).clean()
    if mesh.bounds[2] == mesh.bounds[3] and mesh.bounds[4] == mesh.bounds[5]:
        return surface
    return surface.extract_feature_edges(
        boundary_edges=True, feature_edges=True, manifold_edges=False, non_manifold_edges=False
    )
