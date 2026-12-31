"""The results of a sweep and its points while they are solved (ADR 0031, ADR 0036 M2).

:func:`open_sweep` reads the ``sweep.json`` the engine wrote; its table has the columns and the
values of ``sweep.csv``, and :func:`sweep_plot` draws one result against one parameter.
:class:`SweepRun` follows a sweep going on, from its progress events. No toolkit here.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from omphys_gui.model.language import later, tr
from omphys_gui.model.messages import of_run
from omphys_gui.model.plots import Curve, Plot, Table, in_brackets
from omphys_gui.model.results import MANIFEST_FILE, SWEEP_FILE, ResultsError
from omphys_gui.model.shown_units import Measured, ShownUnits, largest
from omphys_gui.model.units import display_unit, unit_sign
from omphys_runner.progress import PointEnd, PointStart, ProgressEvent, SweepStart

FAILED = later("failed")
WAITING, RUNNING, STOPPED = later("waiting"), later("running"), later("stopped")
STATUSES = (FAILED, WAITING, RUNNING, STOPPED, later("done"), later("skipped"))
"""States of a point the engine has not finished (its own: ``done``, ``skipped``, ``failed``)."""

MESSAGE = later("message")
POINT, FOLDER, STATUS = later("point"), later("folder"), later("status")
"""The column that says why a point failed; there only when one did."""

Column = tuple[str, str]
"""A parameter or a result: its name and its SI unit."""


@dataclass(frozen=True, slots=True)
class SweepPoint:
    """One point of a sweep.

    Parameters
    ----------
    index : int
        Its number, from 0, as in its folder's name.
    folder : str
        Its folder: a name within the sweep's, or the path a progress event gave.
    status : str
        ``done``, ``skipped`` (solved by an earlier run), ``failed``, or a state of a run.
    parameters, results : dict of str to float
        The values, in SI.
    problems : tuple of str, optional
        Why it failed.
    """

    index: int
    folder: str
    status: str
    parameters: Mapping[str, float]
    results: Mapping[str, float] = field(default_factory=dict)
    problems: tuple[str, ...] = ()

    @property
    def why(self) -> str:
        """Why it failed, in the language of the interface."""
        return "; ".join(map(of_run, self.problems))


@dataclass(frozen=True, slots=True)
class SweepResults:
    """A finished sweep.

    Parameters
    ----------
    folder : Path
        The folder of its ``sweep.json``.
    model : str
        The model's name.
    paired : bool
        Whether the i-th values go together (``combine: zip``) instead of every combination.
    parameters, columns : tuple of (str, str)
        The swept parameters and the collected results, each with its SI unit.
    points : tuple of SweepPoint
        The points, in order.
    notes : tuple of str
        What the reader should know: failed points, results that matched nothing
        or that the runs could not give.
    shifts : dict of str to float, optional
        How far the zero of the unit is from that of the quantity: 273.15 for a result in degC.
    """

    folder: Path
    model: str
    paired: bool
    parameters: tuple[Column, ...]
    columns: tuple[Column, ...]
    points: tuple[SweepPoint, ...]
    notes: tuple[str, ...]
    shifts: Mapping[str, float] = field(default_factory=dict)

    def table(self) -> Table:
        """Return the table of ``sweep.csv``; with a column of messages when a point failed."""
        return points_table(self.points, self.parameters, self.columns)

    def values(self, parameter: str) -> tuple[float, ...]:
        """Return the values a parameter takes, ascending."""
        return tuple(sorted({p.parameters[parameter] for p in self.points}))

    def folder_of(self, point: SweepPoint) -> Path:
        """Return the folder with a point's own results."""
        return self.folder / point.folder


def open_sweep(path: str | Path) -> SweepResults:
    """Read a sweep's ``sweep.json`` (or the folder that holds it).

    Raises
    ------
    ResultsError
        If there is no readable sweep summary there.
    """
    file = Path(path)
    if file.is_dir():
        file = file / SWEEP_FILE
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except OSError as error:
        raise ResultsError(
            tr("no sweep summary at {0}: {1}").format(file, error.strerror or error)
        ) from error
    except ValueError as error:
        raise ResultsError(tr("{0} is not valid JSON: {1}").format(file, error)) from error
    try:
        points = tuple(
            SweepPoint(
                index=int(item["index"]),
                folder=str(item["folder"]),
                status=str(item["status"]),
                parameters=_numbers(item["parameters"]),
                results=_numbers(item.get("results") or {}),
                problems=tuple(str(p) for p in item.get("problems") or ()),
            )
            for item in data["points"]
        )
        swept = data["sweep"]["parameters"]
        return SweepResults(
            folder=file.parent,
            model=str(data["model"]["name"]),
            paired=data["sweep"]["combine"] == "zip",
            parameters=tuple((str(n), str(axis["unit"] or "")) for n, axis in swept.items()),
            columns=tuple((str(n), str(unit or "")) for n, unit in data["columns"].items()),
            points=points,
            notes=_notes(data, points),
        )
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise ResultsError(
            tr("{0} does not hold a sweep summary: {1!r}").format(file, error)
        ) from error


def _numbers(items: Mapping[str, Any]) -> dict[str, float]:
    """Return the values by name, without those that have no number (``null``)."""
    return {
        str(name): float(item["value"])
        for name, item in items.items()
        if item["value"] is not None
    }


def _notes(data: Mapping[str, Any], points: Sequence[SweepPoint]) -> tuple[str, ...]:
    notes = []
    failed = [point for point in points if point.status == FAILED]
    if failed:
        why = tr("Point {0}: {1}.").format(failed[0].index, failed[0].why)
        count = tr("{0} of {1} points failed.").format(len(failed), len(points))
        notes.append(f"{count} {why}")
    unmatched = data.get("unmatched_results") or ()
    if unmatched:
        names = ", ".join(map(str, unmatched))
        notes.append(tr("No result matches {0} (sweep.results).").format(names))
    said = map(of_run, data.get("notes") or ())
    notes.extend(f"{note[:1].upper()}{note[1:]}." for note in said)
    return tuple(notes)


def measured(column: str) -> tuple[str, str]:
    """Return the physics and the quantity that a result of a sweep is of, by its name.

    Examples
    --------
    >>> measured("probe.tip.heat.temperature.max@study.1")
    ('heat', 'temperature')
    >>> measured("boundary.heat.heat_flow.front"), measured("mode.solid.1.frequency")
    (('heat', 'heat_flow'), ('solid', 'frequency'))
    """
    parts = column.partition("@")[0].split(".")
    places = {"probe": (2, 3), "mode": (1, 3)}.get(parts[0], (1, 2))
    if len(parts) <= places[1]:
        return "", column
    return parts[places[0]], parts[places[1]]


def sweep_manifest(sweep: SweepResults) -> Mapping[str, Any]:
    """Return the manifest of a point, which says what the physics are; empty for none there."""
    for point in sweep.points:
        try:
            data = json.loads((sweep.folder_of(point) / MANIFEST_FILE).read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, Mapping):
            return data
    return {}


def quantities_of(sweep: SweepResults) -> dict[str, Measured]:
    """Return what each parameter and each result measures, by its name, with its size."""
    found = {}
    for name, unit in sweep.parameters:
        size = largest(p.parameters.get(name) for p in sweep.points)
        found[name] = Measured("", name, unit, size or 0.0)
    for name, unit in sweep.columns:
        size = largest(p.results.get(name) for p in sweep.points)
        found[name] = Measured(*measured(name), unit, size or 0.0)
    return found


def in_shown_units(sweep: SweepResults, units: ShownUnits) -> SweepResults:
    """Return a sweep read in SI with its values, and the units it names, as they are shown."""
    scales = {name: units.scale(what) for name, what in quantities_of(sweep).items()}

    def values(numbers: Mapping[str, float]) -> dict[str, float]:
        return {n: scales[n].value(v) if n in scales else v for n, v in numbers.items()}

    def named(columns: Sequence[Column]) -> tuple[Column, ...]:
        return tuple((name, scales[name].label(unit)) for name, unit in columns)

    return replace(
        sweep,
        parameters=named(sweep.parameters),
        columns=named(sweep.columns),
        points=tuple(
            replace(p, parameters=values(p.parameters), results=values(p.results))
            for p in sweep.points
        ),
        shifts={name: scale.shift for name, scale in scales.items() if scale.shift},
    )


def points_table(
    points: Sequence[SweepPoint], parameters: Sequence[Column], columns: Sequence[Column] = ()
) -> Table:
    """List points as ``sweep.csv`` does; with a column of messages when one failed."""
    header = [POINT, FOLDER, STATUS, *(_titled(c) for c in (*parameters, *columns))]
    messages = any(point.problems for point in points)
    if messages:
        header.append(MESSAGE)
    rows = tuple(
        (
            point.index,
            Path(point.folder.replace("\\", "/")).name,
            point.status,
            *(point.parameters.get(name) for name, _ in parameters),
            *(point.results.get(name) for name, _ in columns),
            *((point.why,) if messages else ()),
        )
        for point in points
    )
    shown = (*map(tr, (POINT, FOLDER, STATUS)), *map(in_brackets, header[3:]))
    if messages:
        shown = (*shown[:-1], tr(MESSAGE))
    return Table(tr("Sweep"), tuple(header), rows, labels=shown, words=status_words())


def status_words() -> dict[str, str]:
    """Return each status of a point in the language of the interface."""
    return {status: tr(status) for status in STATUSES}


def _titled(column: Column) -> str:
    name, unit = column
    return f"{name} [{display_unit(unit)}]" if unit else name


@dataclass(frozen=True, slots=True)
class SweepPlot:
    """A plot of a sweep and the point behind each of its values.

    Parameters
    ----------
    plot : Plot
        What is drawn.
    points : tuple of tuple
        For each curve, the point (or ``None``) at each ``x``.
    """

    plot: Plot
    points: tuple[tuple[SweepPoint | None, ...], ...]


def sweep_plot(
    sweep: SweepResults,
    result: str,
    against: str,
    curves: str | None = None,
    fixed: Mapping[str, float] | None = None,
    *,
    joined: bool = True,
) -> SweepPlot:
    """Plot one result against one parameter.

    Parameters
    ----------
    sweep : SweepResults
        The sweep.
    result : str
        The result, by its column's name.
    against : str
        The parameter of the horizontal axis.
    curves : str, optional
        A second parameter: one curve for each of its values.
    fixed : dict of str to float, optional
        The value kept for each other parameter, where every combination was solved.
    joined : bool, optional
        Whether a line joins the points; not for random samples.

    Returns
    -------
    SweepPlot
        A failed point leaves a gap in its curve.
    """
    units = dict(sweep.parameters)
    chosen = [
        p for p in sweep.points if all(p.parameters[n] == v for n, v in (fixed or {}).items())
    ]
    if curves is None:
        groups = [(result, chosen)]
    else:
        groups = [
            (_equal(curves, value, units), [p for p in chosen if p.parameters[curves] == value])
            for value in sweep.values(curves)
        ]
    found: list[tuple[SweepPoint | None, ...]] = []
    if curves is None:  # paired values may repeat: every point is drawn
        alone = sorted(chosen, key=lambda p: p.parameters[against])
        x = tuple(p.parameters[against] for p in alone)
        found.append(tuple(alone))
    else:
        x = tuple(sorted({p.parameters[against] for p in chosen}))
        for _, members in groups:
            at = {p.parameters[against]: p for p in members}
            found.append(tuple(at.get(value) for value in x))
    lines = tuple(
        Curve(label, tuple(math.nan if p is None else p.results.get(result, math.nan) for p in at))
        for (label, _), at in zip(groups, found, strict=True)
    )
    note = "; ".join(_equal(n, v, units) for n, v in (fixed or {}).items())
    failed = sum(p is not None and p.status == FAILED for at in found for p in at)
    if failed:
        note = " ".join(
            filter(None, (f"{note}." if note else "", tr("Failed points: {0}.").format(failed)))
        )
    plot = Plot(
        title=tr("{0} against {1}").format(result, against),
        x_name=against,
        x_unit=units[against],
        y_name=result,
        y_unit=dict(sweep.columns)[result],
        x=x,
        curves=lines,
        note=note,
        joined=joined,
        shift=sweep.shifts.get(result, 0.0),
    )
    return SweepPlot(plot, tuple(found))


def _equal(name: str, value: float, units: Mapping[str, str]) -> str:
    return f"{name} = {value:.6g} {unit_sign(display_unit(units[name]))}".rstrip()


class SweepRun:
    """The points of a sweep going on, from its progress events.

    With several points solved at a time the engine tells only their ends.
    """

    def __init__(self) -> None:
        self.parameters: tuple[Column, ...] = ()
        self.points: list[SweepPoint] = []

    def update(self, event: ProgressEvent) -> bool:
        """Take one event; return whether a point changed."""
        if isinstance(event, SweepStart):
            self._reach(event.points)
            return True
        if not isinstance(event, PointStart | PointEnd) or event.point is None:
            return False
        self._reach(max(event.points, event.point + 1))
        values = event.parameters
        if not self.parameters:
            self.parameters = tuple((n, str(v.get("unit") or "")) for n, v in values.items())
        status, problems = RUNNING, ()
        if isinstance(event, PointEnd):
            status, problems = event.status, tuple(event.problems or ())
        self.points[event.point] = SweepPoint(
            index=event.point,
            folder=event.folder,
            status=status,
            parameters=_numbers(values),
            problems=problems,
        )
        return True

    def stop(self) -> None:
        """Mark the points the engine was at when it ended."""
        self.points = [
            SweepPoint(p.index, p.folder, STOPPED, p.parameters) if p.status == RUNNING else p
            for p in self.points
        ]

    def table(self) -> Table:
        """List the points: state, parameters and, where one failed, why."""
        return points_table(self.points, self.parameters)

    def _reach(self, count: int) -> None:
        for index in range(len(self.points), count):
            self.points.append(SweepPoint(index, f"point_{index:03d}", WAITING, {}))
