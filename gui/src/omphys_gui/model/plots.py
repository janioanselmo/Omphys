"""The numbers behind the plots and tables of a run (ADR 0036 §7): no toolkit and no VTK.

:class:`Plot` holds what a panel draws and what its CSV export writes, so both are the same
numbers. The probe tables come from the ``*_probes.csv`` files the engine wrote, which hold the
solution itself at each probe point (every digit, also for elements of degree 2), and the
tables of boundary and region quantities and of modes from the run's ``manifest.json``.
Everything is in SI units, as the engine writes it.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from typing import Any

from omphys_gui.model.builder import split_values
from omphys_gui.model.results import ResultsError, RunResults, TypeTitles
from omphys_gui.model.units import convert, display_unit, split_quantity

MAX_CURVES = 8
"""Curves drawn at most: as many colours as stay easy to tell apart. The table has them all."""


@dataclass(frozen=True, slots=True)
class Table:
    """Rows of a table, with the values as they are (not rounded).

    Parameters
    ----------
    title : str
        What it holds.
    header : tuple of str
        The columns' names, with their unit in brackets where all rows share it.
    rows : tuple of tuple
        The cells: text, numbers or ``None`` (nothing).
    """

    title: str
    header: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]


@dataclass(frozen=True, slots=True)
class Curve:
    """One curve of a plot: its name and a value (NaN for none) at each ``x`` of the plot."""

    label: str
    y: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class Plot:
    """Curves of one quantity over the same ``x``.

    Parameters
    ----------
    title : str
        What is plotted.
    x_name, x_unit : str
        The quantity of the horizontal axis and its unit.
    y_name, y_unit : str
        The quantity of the vertical axis and its unit (``""`` for none).
    x : tuple of float
        The horizontal coordinates.
    curves : tuple of Curve
        The curves, each as long as ``x``.
    places : tuple of (str, tuple of float), optional
        More columns for the table: the coordinates of each point.
    note : str, optional
        What the reader should know about the values.
    joined : bool, optional
        Whether a line goes through the points; not for random samples.
    """

    title: str
    x_name: str
    x_unit: str
    y_name: str
    y_unit: str
    x: tuple[float, ...]
    curves: tuple[Curve, ...]
    places: tuple[tuple[str, tuple[float, ...]], ...] = ()
    note: str = ""
    joined: bool = True

    @property
    def x_label(self) -> str:
        """The horizontal axis' title: quantity and unit."""
        return _with_unit(self.x_name, self.x_unit)

    @property
    def y_label(self) -> str:
        """The vertical axis' title: quantity and unit."""
        return _with_unit(self.y_name, self.y_unit)

    def table(self) -> Table:
        """Return every value plotted: ``x``, the coordinates, then a column per curve."""
        unit = f" [{display_unit(self.y_unit)}]" if self.y_unit else ""
        alone = len(self.curves) == 1
        header = (
            f"{self.x_name} [{self.x_unit}]" if self.x_unit else self.x_name,
            *(name for name, _ in self.places),
            *((self.y_name if alone else f"{self.y_name}, {c.label}") + unit for c in self.curves),
        )
        columns = (self.x, *(v for _, v in self.places), *(c.y for c in self.curves))
        return Table(self.title, header, tuple(zip(*columns, strict=True)))


def _with_unit(name: str, unit: str) -> str:
    return f"{name} ({display_unit(unit)})" if unit else name


def write_table(table: Table, path: str | Path) -> None:
    """Write a table as CSV, commas between the cells and every digit of the numbers.

    An empty cell stands for no value.

    Raises
    ------
    OSError
        If the file cannot be written.
    """
    with Path(path).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(table.header)
        writer.writerows([_cell(value) for value in row] for row in table.rows)


def _cell(value: Any) -> Any:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    return repr(value) if isinstance(value, float) else value


def parse_point(text: str) -> tuple[float, float, float]:
    """Read a point typed as ``0, 50 mm, 0``: up to three coordinates, in m unless they say.

    Raises
    ------
    ResultsError
        If it is not a point.

    Examples
    --------
    >>> parse_point("1.5, 20 mm")
    (1.5, 0.02, 0.0)
    """
    parts = split_values(text.strip().strip("[]()"))
    found = []
    for part in parts:
        split = split_quantity(part)
        value = None if split is None else convert(split.number, split.unit or "m", "m")
        if value is None or not math.isfinite(float(value)):
            hint = "use a point for decimals, as in 1.5" if "," in part else "write 0, 50 mm, 0"
            raise ResultsError(f"{part!r} is not a coordinate: {hint}")
        found.append(float(value))
    if len(found) > 3:
        raise ResultsError(f"{text!r} has more than three coordinates")
    found += [0.0] * (3 - len(found))
    return found[0], found[1], found[2]


# --------------------------------------------------------------------------- probes


@dataclass(frozen=True, slots=True)
class ProbeSeries:
    """What can be plotted of a run's probes: one quantity at the points, or along one line.

    Parameters
    ----------
    label : str
        Its name in a list.
    quantity : str
        The field, with the component of a vector.
    unit : str
        The field's SI unit.
    component : int
        The component's place in the file (0 for a scalar).
    components : int
        How many the file has.
    file : Path or None
        The CSV file; ``None`` if the manifest names none.
    entries : tuple of dict
        The manifest's entries: every point probe, or the one line probe.
    line : bool
        Whether it is a line.
    """

    label: str
    quantity: str
    unit: str
    component: int
    components: int
    file: Path | None
    entries: tuple[Mapping[str, Any], ...]
    line: bool


@dataclass(frozen=True, slots=True)
class ProbeData:
    """A probe file: the instants, and each probe's points and values.

    Parameters
    ----------
    times : tuple of float
        The instants written, in s.
    names : tuple of str
        The coordinates' columns (``x [m]``).
    points : dict
        For each probe, its points' coordinates in m.
    values : dict
        For each probe ``[instant][point][component]``; NaN where the field has no value.
    """

    times: tuple[float, ...]
    names: tuple[str, ...]
    points: dict[str, tuple[tuple[float, ...], ...]]
    values: dict[str, tuple[tuple[tuple[float, ...], ...], ...]]


def probe_series(results: RunResults, titles: TypeTitles | None = None) -> tuple[ProbeSeries, ...]:
    """List what the run's probes can show, in the manifest's order.

    ``titles`` gives the title of a type of physics, as in :meth:`RunResults.label`.
    """
    entries = [e for e in results.manifest.get("probes") or () if isinstance(e, Mapping)]
    studies = {e.get("study") for e in entries}
    steps = {(e.get("study"), e.get("step")) for e in entries}

    def field_of(entry: Mapping[str, Any]) -> tuple[Any, ...]:
        return tuple(entry.get(k) for k in ("study", "step", "physics", "field"))

    found = []
    for (study, step, physics, name), group in groupby(entries, key=field_of):
        own = list(group)
        where = [str(study)] if len(studies) > 1 else []
        if len(steps) > len(studies):
            where.append(f"step {step}")
        prefix = f"{results.physics_label(str(physics), titles)}: " if physics else ""
        suffix = f" ({', '.join(where)})" if where else ""
        points = tuple(e for e in own if e.get("kind") == "point")
        sets = [(points, False)] if points else []
        sets += [((e,), True) for e in own if e.get("kind") == "line"]
        for chosen, line in sets:
            parts = [str(c) for c in chosen[0].get("components") or ()]
            file = chosen[0].get("file")
            what = f"along {chosen[0].get('probe')}" if line else "at the point probes"
            for index, part in enumerate(parts or [""]):
                quantity = f"{name} {part}".strip().replace("_", " ")
                found.append(
                    ProbeSeries(
                        label=f"{prefix}{quantity} {what}{suffix}",
                        quantity=quantity,
                        unit=str(chosen[0].get("unit") or ""),
                        component=index,
                        components=max(len(parts), 1),
                        file=results.file(file) if file else None,
                        entries=chosen,
                        line=line,
                    )
                )
    return tuple(found)


def read_probes(series: ProbeSeries) -> ProbeData:
    """Read the CSV file of a probe series.

    Raises
    ------
    ResultsError
        If it is missing or is not a probe file.
    """
    file = series.file
    if file is None:
        raise ResultsError("the run manifest names no file for these probes")
    try:
        with file.open(encoding="utf-8", newline="") as stream:
            header, *lines = [row for row in csv.reader(stream) if row] or [[]]
    except FileNotFoundError as error:
        raise ResultsError(f"{file.name} is missing from {file.parent}") from error
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        raise ResultsError(f"cannot read {file.name}: {error}") from error
    first = len(header) - series.components
    if header[:3] != ["time [s]", "probe", "index"] or first < 3 or not lines:
        raise ResultsError(f"{file.name} is not a table of probe values")
    # The same points come again at each instant, in the same order.
    keys = [tuple(row[1:3]) for row in lines]
    size = next((n for n, key in enumerate(keys) if n and key == keys[0]), len(lines))
    count, rest = divmod(len(lines), size)
    if rest or keys != keys[:size] * count:
        raise ResultsError(f"{file.name} is not complete")
    points: dict[str, list[tuple[float, ...]]] = {}
    places: dict[str, list[int]] = {}
    try:
        for place, row in enumerate(lines[:size]):
            points.setdefault(row[1], []).append(tuple(float(v) for v in row[3:first]))
            places.setdefault(row[1], []).append(place)
        numbers = [
            tuple(float(v) if v else math.nan for v in row[first : len(header)]) for row in lines
        ]
        times = tuple(float(lines[k * size][0]) for k in range(count))
    except (ValueError, IndexError) as error:
        raise ResultsError(f"{file.name} is not a table of probe values: {error}") from error
    return ProbeData(
        times=times,
        names=tuple(header[3:first]),
        points={name: tuple(own) for name, own in points.items()},
        values={
            name: tuple(tuple(numbers[k * size + p] for p in own) for k in range(count))
            for name, own in places.items()
        },
    )


def probe_plot(series: ProbeSeries, data: ProbeData, instant: int = -1) -> Plot:
    """Return the plot of a probe series.

    Parameters
    ----------
    series : ProbeSeries
        What to plot.
    data : ProbeData
        Its file (:func:`read_probes`).
    instant : int, optional
        For a line, the place of the instant in ``data.times`` (the last by default). The point
        probes are plotted over all the instants.

    Raises
    ------
    ResultsError
        If the file does not hold the probe.
    """
    names = [str(e.get("probe")) for e in series.entries]
    missing = [name for name in names if name not in data.values]
    if missing:
        raise ResultsError(f"the probe file holds no probe {missing[0]}")
    at = series.component
    title = series.label
    if not series.line:
        curves = tuple(
            Curve(name, tuple(points[0][at] for points in data.values[name])) for name in names
        )
        return Plot(
            title, "time", "s", series.quantity, series.unit, data.times, curves, note=EXACT
        )
    (name,) = names
    points = data.points[name]
    if len(data.times) > 1:
        title += f", t = {data.times[instant]:.6g} s"
    return Plot(
        title=title,
        x_name="distance along the line",
        x_unit="m",
        y_name=series.quantity,
        y_unit=series.unit,
        x=tuple(math.dist(points[0], p) for p in points),
        curves=(Curve(name, tuple(v[at] for v in data.values[name][instant])),),
        places=tuple((column, tuple(p[i] for p in points)) for i, column in enumerate(data.names)),
        note=EXACT,
    )


EXACT = "The solver's own values at the probe points."


# ------------------------------------------------------------------ manifest tables


def quantity_tables(manifest: Mapping[str, Any]) -> tuple[Table, ...]:
    """Return the manifest's tables: boundary and region quantities, modes, probe ranges.

    Only those the run has, with the columns some row fills. A flow of a transient step has the
    instant it holds for, which may be within the last time step.
    """
    place = (("study", "study"), ("step", "step"), ("physics", "physics"))
    value = (("value", "value"), ("unit", "unit"), ("time", "time [s]"))
    regions = [
        {**e, "region": "(all)" if e.get("region") is None else e["region"]}
        for e in _entries(manifest, "region_quantities")
    ]
    tables = (
        _table(
            "Boundary quantities",
            _entries(manifest, "boundary_quantities"),
            (*place, ("name", "quantity"), ("boundary", "boundary")),
            (("from", "from region"), ("to", "to region"), *value),
        ),
        _table(
            "Region quantities",
            regions,
            (*place, ("name", "quantity"), ("region", "region")),
            value,
        ),
        _table(
            MODES_TITLE, _entries(manifest, "modes"), (*place, ("mode", "mode")), _MODE_COLUMNS
        ),
        _table(
            MASSES_TITLE,
            _mass_rows(_entries(manifest, "modes")),
            (*place, ("mode", "mode")),
            _MASS_COLUMNS,
        ),
        _table(
            "Probes, last instant",
            [row for e in _entries(manifest, "probes") for row in _probe_rows(e)],
            (*place, ("field", "field"), ("probe", "probe")),
            (("min", "minimum"), ("max", "maximum"), ("unit", "unit"), ("time", "time [s]")),
        ),
    )
    return tuple(t for t in tables if t.rows)


MODES_TITLE = "Modes"
MASSES_TITLE = "Effective modal mass"
NOT_AVAILABLE = "not available"
"""Cell of a mass the run could not give: never empty nor zero, as it is neither."""

_DIRECTIONS = ("x", "y", "z")
_MASS_COLUMNS = (
    ("frequency", "frequency [Hz]"),
    *(
        column
        for d in _DIRECTIONS
        for column in (
            (f"effective_mass_{d}", f"effective mass {d}"),
            (f"cumulative_{d}", f"cumulative {d} [%]"),
        )
    ),
    ("effective_mass", "effective mass"),
    ("total_mass", "total mass"),
    ("mass_unit", "mass unit"),
    ("modal_mass_note", "note"),
)

_MODE_COLUMNS = (
    ("frequency", "frequency [Hz]"),
    ("load_factor", "load factor"),
    ("decay_rate", "decay rate [1/s]"),
    ("time_constant", "time constant [s]"),
    ("oscillation_frequency", "oscillation frequency [Hz]"),
    ("eigenvalue_error", "estimated error [1/s]"),
    ("eigenvalue", "eigenvalue"),
    ("eigenvalue_unit", "eigenvalue unit"),
    ("residual", "relative residual"),
    ("flag", "flag"),
)


def _entries(manifest: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    return [e for e in manifest.get(key) or () if isinstance(e, Mapping)]


def _mass_rows(modes: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Return the modes with effective masses, or with the reason why they have none.

    ``cumulative_<d>`` is the share of the total mass of the step's modes up to this one.
    """
    found = [m for m in modes if "total_mass" in m or m.get("modal_mass_note")]
    known = [d for d in _DIRECTIONS if any(f"effective_mass_{d}" in m for m in found)]
    sums: dict[tuple[Any, ...], float] = {}
    rows = []
    for mode in found:
        row = dict(mode)
        if mode.get("modal_mass_note"):
            names = [f"effective_mass_{d}" for d in known] or ["effective_mass"]
            row.update(dict.fromkeys(names, NOT_AVAILABLE))
        for d in known:
            mass, total = mode.get(f"effective_mass_{d}"), mode.get("total_mass")
            if isinstance(mass, int | float) and isinstance(total, int | float) and total:
                key = (mode.get("study"), mode.get("step"), mode.get("physics"), d)
                sums[key] = sums.get(key, 0.0) + mass
                row[f"cumulative_{d}"] = 100 * sums[key] / total
        rows.append(row)
    return rows


def _probe_rows(entry: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return a row per component, with the range over the probe's points."""
    point = entry.get("kind") == "point"
    low, high = (entry.get("value"),) * 2 if point else (entry.get("min"), entry.get("max"))
    parts = entry.get("components")
    if not parts or not isinstance(low, list) or not isinstance(high, list):
        return [{**entry, "min": low, "max": high}]
    return [
        {**entry, "field": f"{entry.get('field')} {part}", "min": a, "max": b}
        for part, a, b in zip(parts, low, high, strict=False)
    ]


def _table(
    title: str,
    entries: Sequence[Mapping[str, Any]],
    always: Sequence[tuple[str, str]],
    maybe: Sequence[tuple[str, str]],
) -> Table:
    columns = [
        *always,
        *(c for c in maybe if any(e.get(c[0]) not in (None, "") for e in entries)),
    ]
    rows = tuple(
        tuple(
            display_unit(str(e.get(key) or "")) if key.endswith("unit") else e.get(key)
            for key, _ in columns
        )
        for e in entries
    )
    return Table(title, tuple(name for _, name in columns), rows)
