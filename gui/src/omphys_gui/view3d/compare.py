"""The same field in two runs, ready to be drawn beside each other (no Qt, no plotter).

:func:`make_pair` finds in the run before what is shown of the one of now: the same field, at the
same time, cut at the same place in metres and moved by the same scale. The colours go from the
lowest to the highest value of both. Nothing is interpolated from one mesh to the other: the
numbers told are those of each run.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from omphys_gui.model.language import tr
from omphys_gui.model.results import Frame, ResultField, ResultsError, RunResults
from omphys_gui.view3d.ends import Ends, find_ends
from omphys_gui.view3d.named import named_nodes
from omphys_gui.view3d.results import (
    DISPLACEMENT,
    Display,
    FieldRange,
    Marks,
    Section,
    cut_of,
    find_marks,
    load_deformable,
    load_frame,
    plane_position,
    values,
)
from omphys_gui.view3d.summary import Seen, difference_text, summary_text

SAME_TIME = 1e-9
"""Times this near, in parts of the larger, are the same."""

SAME_VALUE = 1e-9
"""Values this near, in parts of the largest, are the same."""


@dataclass(frozen=True, slots=True, eq=False)
class Side:
    """One of the two pictures.

    Parameters
    ----------
    field, frame : ResultField, Frame
        What it shows.
    mesh : pyvista.UnstructuredGrid
        The frame, with its displacement if it is deformed.
    display : Display
        How to draw it.
    marks : Marks
        Its streamlines and equal values.
    ends : Ends or None
        Its highest and lowest value, in what is shown of it.
    """

    field: ResultField
    frame: Frame
    mesh: Any
    display: Display
    marks: Marks
    ends: Ends | None


@dataclass(frozen=True, slots=True, eq=False)
class Pair:
    """The two pictures and what to say of them.

    Parameters
    ----------
    now : Side
        That of the latest run.
    before : Side or None
        That of the run before; ``None`` where there is nothing to draw, and ``problem`` says why.
    text, tip : str, optional
        How much the numbers changed, and where they are.
    times : tuple of str, optional
        The instant of each picture, where they are not the same.
    note_before, note_now : str, optional
        What to say over each picture.
    """

    now: Side
    before: Side | None
    problem: str = ""
    text: str = ""
    tip: str = ""
    times: tuple[str, str] = ("", "")
    note_before: str = ""
    note_now: str = ""


def twin(field: ResultField, other: RunResults) -> ResultField | None:
    """Return the same field in another run; ``None`` if it has none."""
    alike = [
        one
        for one in other.fields
        if (one.physics, one.name, one.step, one.unit, one.modes, one.vector)
        == (field.physics, field.name, field.step, field.unit, field.modes, field.vector)
    ]
    own = [one for one in alike if one.study == field.study]
    return own[0] if own else alike[0] if len(alike) == 1 else None


def comparable(one: RunResults, other: RunResults) -> bool:
    """Whether two runs have a field that can be seen side by side."""
    return any(not field.modes and twin(field, other) is not None for field in one.fields)


def frame_at(field: ResultField, time: float) -> Frame:
    """Return the instant of a field nearest to a time."""
    return min(field.frames, key=lambda frame: abs(frame.value - time))


def make_pair(
    results: RunResults,
    field: ResultField,
    frame: Frame,
    mesh: Any,
    display: Display,
    previous: RunResults,
    known: tuple[Path, Any] | None = None,
) -> Pair:
    """Read the run before and prepare both pictures (it takes seconds in a large mesh).

    Parameters
    ----------
    results, field, frame, mesh, display
        What is shown of the latest run.
    previous : RunResults
        The run before.
    known : tuple, optional
        A frame of it in memory, by its file: not read again.
    """
    problem, before = "", None
    if field.modes:
        problem = tr("Mode shapes are not compared: they have any scale and may change order.")
    elif (other := twin(field, previous)) is None:
        problem = tr("The previous run does not have this field.")
    else:
        try:
            before = _read(previous, other, frame_at(other, frame.value), display, known)
        except ResultsError as error:
            problem = str(error)
    if before is None:
        alone = replace(display, span=None)
        marks = find_marks(mesh, field, alone)
        ends = _ends(results, field, mesh, alone)
        return Pair(Side(field, frame, mesh, alone, marks, ends), None, problem)
    other, at, own, note_before = before

    span = _span(display.component, (values, field, mesh), (values, other, own))
    looks = (
        replace(display, span=span),
        replace(display, span=span, section=_moved(display, mesh, own)),
    )
    if display.warp is not None and note_before:
        looks = looks[0], replace(looks[1], warp=None)
    sides = [
        Side(f, i, m, look, find_marks(m, f, look), _ends(run, f, m, look))
        for run, f, i, m, look in (
            (results, field, frame, mesh, looks[0]),
            (previous, other, at, own, looks[1]),
        )
    ]
    if display.section.plane and not 0.0 <= looks[1].section.fraction <= 1.0:
        note_before = tr("The section does not pass through this geometry.")
    now, then = sides
    cut = tr("in the part shown") if display.section.plane else ""
    seen = [Seen(side.field, side.frame, side.ends, side.mesh.bounds) for side in (then, now)]
    same = _same_mesh(own, mesh)
    lines = [
        tr("The values are the same in both runs.")
        if same and _same_values(other, own, field, mesh)
        else difference_text(seen[0], seen[1], display.component, display.shown, part=cut),
        tr("Colours and sizes on the same scale in both pictures.")
        + ("" if same else " " + tr("The meshes differ: that too changes the numbers a little.")),
    ]
    times = ("", "")
    if not _same_time(at.value, frame.value):
        times = at.label, frame.label
        last = max(other.frames, key=lambda one: one.value)
        if last is at and frame.value > last.value:
            lines.insert(
                0, tr("The previous run ended at {0}.").format(last.label.removeprefix("t = "))
            )
    tip = "\n".join(
        f"{name}. "
        + summary_text(
            one.field, display.component, one.frame, one.ends, display.shown, one.bounds, part=cut
        )
        for name, one in ((tr("Previous run"), seen[0]), (tr("Now"), seen[1]))
    )
    return Pair(now, then, "", "\n".join(lines), tip, times, note_before)


def _read(
    run: RunResults,
    field: ResultField,
    frame: Frame,
    display: Display,
    known: tuple[Path, Any] | None,
) -> tuple[ResultField, Frame, Any, str]:
    """Read the run before, moved if the one of now is and it can be."""
    mesh = known[1] if known is not None and known[0] == frame.file else load_frame(field, frame)
    if display.warp is None or DISPLACEMENT in mesh.point_data:
        return field, frame, mesh, ""
    moved = run.displacement_for(field)
    if moved is not None:
        try:
            return field, frame, load_deformable(mesh, field, frame, moved), ""
        except ResultsError:
            pass
    return field, frame, mesh, tr("As built: this run has no displacement for it.")


def _span(component: int | None, *sides: Any) -> FieldRange:
    """Return the range of both together: that of the colours, and the size of the arrows."""
    import numpy as np

    limits: dict[int | None, tuple[float, float]] = {}
    for one in dict.fromkeys((component, None)):
        found = [of(mesh, field, one) for of, field, mesh in sides]
        known = [part[np.isfinite(part)] for part in found]
        known = [part for part in known if len(part)]
        limits[one] = (
            (min(float(part.min()) for part in known), max(float(part.max()) for part in known))
            if known
            else (math.nan, math.nan)
        )
    return FieldRange(limits, max(map(abs, limits[None])))


def _moved(display: Display, mesh: Any, other: Any) -> Section:
    """Return the section that crosses another mesh at the same place, in metres."""
    cut = display.section
    if not cut.plane:
        return cut
    low, high = other.bounds[2 * cut.axis], other.bounds[2 * cut.axis + 1]
    if high <= low:
        return cut
    fraction = (plane_position(mesh, cut) - low) / (high - low)
    for end in (0.0, 1.0):  # at the very end of both, whatever the last digit
        if math.isclose(fraction, end, abs_tol=1e-9):
            fraction = end
    return replace(cut, fraction=fraction)


def _ends(run: RunResults, field: ResultField, mesh: Any, display: Display) -> Ends | None:
    cut = display.section
    return find_ends(
        cut_of(mesh, cut) if cut.plane else mesh,
        field.name,
        display.component,
        sides=run.plain_sides(field),
        named=named_nodes(run),
        bounds=mesh.bounds if cut.plane else None,
        size_only=field.modes,
    )


def _same_mesh(one: Any, other: Any) -> bool:
    import numpy as np

    if (one.n_points, one.n_cells) != (other.n_points, other.n_cells):
        return False
    near = 1e-9 * max(one.length, other.length)
    return bool(
        np.allclose(one.points, other.points, rtol=0.0, atol=near)
        and np.array_equal(one.cells, other.cells)
    )


def _same_values(field: ResultField, mesh: Any, other: ResultField, others: Any) -> bool:
    import numpy as np

    one, two = np.asarray(mesh[field.name]), np.asarray(others[other.name])
    if one.shape != two.shape:
        return False
    size = float(np.nanmax(np.abs(one), initial=0.0))
    return bool(np.allclose(one, two, rtol=0.0, atol=SAME_VALUE * size, equal_nan=True))


def _same_time(one: float, other: float) -> bool:
    return math.isclose(one, other, rel_tol=SAME_TIME, abs_tol=1e-15)
