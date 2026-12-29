"""The pictures of a report, drawn off screen on white: the geometry, and each saved view (no Qt).

A view is found and drawn with what the results view uses, so the report shows what the window
does. One that the results cannot show gives the sentence that the window says, in its place.
"""

from __future__ import annotations

import io
import math
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from omphys.interfaces.private import Private
from omphys_gui.model import views
from omphys_gui.model.geometry import Preview
from omphys_gui.model.language import tr
from omphys_gui.model.plots import (
    Plot,
    in_units,
    probe_plot,
    probe_series,
    quantity_tables,
    read_probes,
)
from omphys_gui.model.report import (
    Shown,
    field_warnings,
    printed,
    shortened,
)
from omphys_gui.model.report_words import number_words, unit_words
from omphys_gui.model.results import ResultField, ResultsError, RunResults, TypeTitles
from omphys_gui.model.shown_units import Scale, ShownUnits
from omphys_gui.model.views import View, ViewGoneError
from omphys_gui.view3d.curves import plot_png
from omphys_gui.view3d.paint import LIGHT
from omphys_gui.view3d.results import (
    FieldRange,
    ResultsScene,
    automatic_scale,
    load_deformable,
    load_frame,
    sample_line,
    scan_range,
    value_range,
)
from omphys_gui.view3d.results_views import UNREADABLE, display_of
from omphys_gui.view3d.scene import Scene

if TYPE_CHECKING:
    from omphys.interfaces.report import Section, Table

SIZE = (1500, 940)
"""Pixels of a picture as wide as the page, for some 230 per inch on paper."""

HALF = (1000, 760)
LETTERS = 940 / 620
"""How many times the size of the window the letters have, to read them on paper."""


SLENDER = 0.3
"""A flat geometry whose height is less than this part of its width gets a lower picture."""


MARGIN = 1.25
"""How many times the size of a flat geometry its picture has."""


def _fitting(size: tuple[int, int], bounds: Sequence[float]) -> tuple[int, int]:
    """Return the size of the picture of a geometry, by its box (least and greatest x, y, z)."""
    width, height, depth = (bounds[2 * a + 1] - bounds[2 * a] for a in range(3))
    if depth or height >= SLENDER * width:
        return size
    return size[0], round(size[1] * 0.62)


def _plotter(size: tuple[int, int]) -> Any:
    import pyvista as pv

    plotter = pv.Plotter(off_screen=True, window_size=list(size))
    plotter.enable_anti_aliasing("ssaa")
    return plotter


def _png(plotter: Any) -> bytes:
    import numpy as np
    from PIL import Image

    picture = np.asarray(plotter.screenshot(return_img=True))[..., :3]
    stream = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(picture)).save(stream, "PNG", optimize=True)
    return stream.getvalue()


def _frame(plotter: Any, bounds: Sequence[float], *, flat: bool) -> None:
    """Fill the picture with the geometry, by its box, and show how the axes go."""
    if flat:
        width, height = (bounds[2 * axis + 1] - bounds[2 * axis] for axis in range(2))
        across, up = plotter.window_size
        plotter.enable_parallel_projection()
        plotter.camera.parallel_scale = MARGIN * max(height, width * up / across) / 2
    else:
        plotter.camera.zoom(0.95)
    plotter.add_axes(
        color=LIGHT.ink,
        xlabel="x",
        ylabel="y",
        zlabel="z",
        line_width=4,
        viewport=(0.0, 0.0, 0.2, 0.26),
    )


def geometry_png(preview: Preview, by: str, *, behind: bool = False) -> bytes:
    """Draw the geometry of a preview, coloured by its ``regions`` or its ``boundaries``.

    From the usual point of view, or from the opposite one (``behind``).
    """
    box = [end for axis in zip(*preview.points, strict=True) for end in (min(axis), max(axis))]
    plotter = _plotter(_fitting(HALF, box))
    try:
        scene = Scene(plotter, LIGHT, mesh_lines=False, side_width=12)
        scene.show(preview, by)
        if behind:
            plotter.view_vector((-1.0, -1.0, -1.0), viewup=(0.0, 0.0, 1.0))
        _frame(plotter, box, flat=preview.dimension < 3)
        return _png(plotter)
    finally:
        plotter.close()


def colours_of(preview: Preview, by: str) -> dict[str, str]:
    """Return the colour that each name has in :func:`geometry_png`."""
    names = sorted(preview.tags(by).items(), key=lambda item: item[1])
    return {name: LIGHT.names[i % len(LIGHT.names)] for i, (name, _) in enumerate(names)}


def mesh_png(mesh: Any) -> bytes:
    """Draw the geometry as the results have it, in one colour: there is no preview of it."""
    from omphys_gui.view3d.results import outline

    plotter = _plotter(_fitting(HALF, mesh.bounds))
    try:
        flat = mesh.bounds[4] == mesh.bounds[5]
        bare = mesh.copy(deep=False)
        bare.clear_data()
        plotter.add_mesh(
            bare, color="#9fc7d8", lighting=not flat, ambient=0.5, diffuse=0.5, line_width=6
        )
        edges = outline(mesh)
        if edges.n_points:
            plotter.add_mesh(edges, color=LIGHT.ink, line_width=2)
        plotter.set_background(LIGHT.paper)
        if flat:
            plotter.view_xy()
        else:
            plotter.view_isometric()
        _frame(plotter, mesh.bounds, flat=flat)
        return _png(plotter)
    finally:
        plotter.close()


class ViewDrawing:
    """Turns views into sections of a report.

    Parameters
    ----------
    results : RunResults
        The run.
    titles : callable
        Gives the title of a type of physics.
    private : Private
        Takes the folders out of a message.
    no_pictures : str
        Why this machine cannot draw; empty when it can.
    units : ShownUnits, optional
        The unit of each field; those that suit their values when omitted.
    """

    def __init__(
        self,
        results: RunResults,
        titles: TypeTitles,
        private: Private,
        no_pictures: str,
        units: ShownUnits | None = None,
    ) -> None:
        self.results = results
        self.titles = titles
        self.private = private
        self.no_pictures = no_pictures
        self.units = units or ShownUnits(results.manifest)
        self._ranges: dict[str, FieldRange] = {}
        self._count = 0

    def section(self, shown: Shown) -> Section:
        """Return the section of a view: what it shows, or why it cannot be shown."""
        from omphys.interfaces.report import Section

        self._count += 1
        view = shown.view
        try:
            if not isinstance(view, Mapping):
                raise ViewGoneError(tr(UNREADABLE))
            kind = view.get("type")
            if kind == views.PICTURE:
                return self._picture(shown.name, view, automatic=shown.automatic)
            if kind == views.LINE:
                return self._line(shown.name, view)
            if kind == views.PROBES:
                return self._probes(shown.name, view)
            if kind == views.TABLE:
                return self._table(shown.name, view)
            raise ViewGoneError(tr(UNREADABLE))
        except (ViewGoneError, ResultsError) as gone:
            why = self.private(str(gone))
            if self.private.doubtful(why):
                why = tr("This view cannot be read.")
        except (KeyError, TypeError, ValueError, IndexError):  # written by hand, and not right
            why = tr("This view cannot be read.")
        return Section(shown.name, warnings=(tr("Not shown. {0}").format(why),))

    # ------------------------------------------------------------------ each kind
    def _field(self, view: View) -> tuple[ResultField, views.Instant]:
        field = self.results.fields[views.find_field(view, self.results)]
        return field, views.find_frame(view, field)

    def _unit(self, field: ResultField) -> Scale:
        return self.units.of(field.physics, field.name, field.unit)

    def _picture(self, name: str, view: View, *, automatic: bool) -> Section:
        from omphys.interfaces.report import Picture, Section

        field, instant = self._field(view)
        if self.no_pictures:
            raise ResultsError(self.no_pictures)
        frame = field.frames[instant.index]
        display = display_of(view)
        mesh = load_frame(field, frame)
        moved = None
        if display.warp is not None or (automatic and field.modes):
            moved = self.results.displacement_for(field)
            if moved is None and display.warp is not None:
                raise ResultsError(tr("These results have no displacement to deform it with."))
        if moved is not None:
            mesh = load_deformable(mesh, field, frame, moved)
            if display.warp is None:
                display = replace(display, warp=automatic_scale(mesh, field))
        display = replace(
            display,
            component=views.component_of(view),
            shown=self._unit(field),
            span=self._range(field) if view.get("same_colours") else None,
        )
        plotter = _plotter(SIZE if view.get("camera") else _fitting(SIZE, mesh.bounds))
        try:
            scene = ResultsScene(plotter, LETTERS, LIGHT)
            unit = unit_words(display.shown.label(field.unit))
            printed = replace(display, shown=replace(display.shown, unit=unit))
            scene.show(mesh, field, printed, camera=view.get("camera"))
            png = _png(plotter)
        finally:
            plotter.close()
        low, high = value_range(mesh, field, display)
        said = [f"{_capital(field.quantity(display.component))}, {frame.label}"]
        if not field.modes:
            said.append(
                tr("from {0} to {1} {2}")
                .format(number_words(_clean(low, high)), number_words(_clean(high, low)), unit)
                .rstrip()
                + (f" ({tr('over all steps')})" if display.span is not None else "")
            )
        cut = _cut(view)
        surfaces = mesh.bounds[4] != mesh.bounds[5] and cut.get("type") != "slice"
        said += _look(view, display.warp, surfaces=surfaces)
        picture = Picture(f"view_{self._count}", name, png, "; ".join(said) + ".")
        return Section(
            name,
            pictures=(picture,),
            warnings=(
                *filter(None, [instant.note]),
                *field_warnings(self.results.manifest, field, self.units),
            ),
        )

    def _range(self, field: ResultField) -> FieldRange | None:
        if field.modes or len(field.frames) < 2:
            return None
        if field.stem not in self._ranges:
            found = scan_range(field, {}, lambda *_: True)
            assert found is not None  # nothing stops it
            self._ranges[field.stem] = found
        return self._ranges[field.stem]

    def _line(self, name: str, view: View) -> Section:
        field, instant = self._field(view)
        frame = field.frames[instant.index]
        mesh = load_frame(field, frame)
        component = views.component_of(view)
        start, end = views.line_ends(view, mesh.bounds)
        points = int(view.get("points", views.LINE_POINTS))
        plot = sample_line(mesh, field, component, start, end, points, frame.label)
        limits = None
        if view.get("same_colours") and (span := self._range(field)) is not None:
            limits = span.limits[component]
        shown = self._unit(field)
        warnings = (
            *filter(None, [instant.note]),
            *field_warnings(self.results.manifest, field, self.units),
        )
        if limits is not None:
            limits = shown.value(limits[0]), shown.value(limits[1])
        return self._plotted(name, view, in_units(plot, shown), warnings, limits)

    def _probes(self, name: str, view: View) -> Section:
        series = probe_series(self.results, self.titles)
        chosen = series[views.find_probes(view, series)]
        data = read_probes(chosen)
        instant = views.find_time(view, data.times) if chosen.line else views.Instant(-1)
        plot = probe_plot(chosen, data, instant.index)
        entry = chosen.entries[0]
        shown = self.units.of(str(entry.get("physics")), str(entry.get("field")), chosen.unit)
        warnings = tuple(filter(None, [instant.note]))
        return self._plotted(name, view, in_units(plot, shown), warnings)

    def _plotted(
        self,
        name: str,
        view: View,
        plot: Plot,
        warnings: Sequence[str],
        limits: tuple[float, float] | None = None,
    ) -> Section:
        """Return a plot; as a table too if the view is one, or in its place for one instant."""
        from omphys.interfaces.report import Picture, Section

        plot = replace(plot, x_unit=unit_words(plot.x_unit), y_unit=unit_words(plot.y_unit))
        alone = len(plot.x) < 2
        pictures: tuple[Any, ...] = ()
        text: list[str] = []
        if not alone:
            pictures = (Picture(f"view_{self._count}", name, plot_png(plot, limits), plot.note),)
        tables: tuple[Table, ...] = ()
        if alone or view.get("as_table"):
            tables, text = self._as_tables(without_round_off(plot.table()), "")
        return Section(
            name, text=tuple(text), pictures=pictures, tables=tables, warnings=tuple(warnings)
        )

    def _table(self, name: str, view: View) -> Section:
        from omphys.interfaces.report import Section

        found = {table.key: table for table in quantity_tables(self.results.manifest, self.units)}
        wanted = str(view.get("table"))
        if wanted not in found:
            raise ViewGoneError(tr("These results do not have this table."))
        tables, text = self._as_tables(found[wanted], title="")
        return Section(name, tables=tables, text=tuple(text))

    def _as_tables(
        self, table: Any, title: str | None = None
    ) -> tuple[tuple[Table, ...], list[str]]:
        told = report_table(table, self.results, self.titles)
        text = [told[1]] if told[1] else []
        return (told[0] if title is None else replace(told[0], title=title),), text


def report_table(table: Any, results: RunResults, titles: TypeTitles) -> tuple[Table, str]:
    """Return a table of the run for the report, and a line if some rows were left out."""
    from omphys.interfaces.report import Table

    told = printed(table, results, titles)
    rows, note = shortened(told.rows)
    return Table(told.header, rows, told.title), note


def without_round_off(table: Any) -> Any:
    """Return a table of one quantity with 0 for what is only round-off in its column."""
    columns = []
    for column in zip(*table.rows, strict=True):
        numbers = [abs(v) for v in column if isinstance(v, float) and math.isfinite(v)]
        size = max(numbers, default=0.0)
        columns.append([_clean(v, size) if isinstance(v, float) else v for v in column])
    return replace(table, rows=tuple(zip(*columns, strict=True)))


def _clean(value: float, other: float) -> float:
    """Return 0 for what is only round-off beside the other end."""
    return 0.0 if abs(value) <= 1e-12 * abs(other) else value


def _cut(view: View) -> Mapping[str, Any]:
    cut = view.get("cut")
    return cut if isinstance(cut, Mapping) else {}


def _look(view: View, scale: float | None, *, surfaces: bool) -> list[str]:
    """Say how the picture is cut, deformed and marked."""
    said = []
    if cut := _cut(view):
        share = round(100 * float(cut.get("position", 0.5)))
        said.append(f"{views.cut_words(cut)}, {share} %")
    if scale is not None and math.isfinite(scale):
        said.append(tr("deformed, {0} times").format(number_words(scale)))
    if view.get("streamlines"):
        said.append(tr("with streamlines"))
    if view.get("arrows"):
        said.append(tr("with arrows"))
    if view.get("equal_values"):
        lines = tr("with lines of equal value ({0})")
        text = tr("with surfaces of equal value ({0})") if surfaces else lines
        said.append(text.format(view["equal_values"]))
    return said


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]
