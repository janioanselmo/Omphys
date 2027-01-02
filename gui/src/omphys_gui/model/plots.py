"""The numbers behind the plots and tables of a run (ADR 0036 §7): no toolkit and no VTK.

:class:`Plot` holds what a panel draws and what its CSV export writes, so both are the same
numbers. The probe tables come from the ``*_probes.csv`` files the engine wrote, which hold the
solution itself at each probe point (every digit, also for elements of degree 2), and the
tables of boundary and region quantities and of modes from the run's ``manifest.json``.
Everything is read in SI units, as the engine writes it; :func:`in_units` and ``units`` of
:func:`quantity_tables` pass it to those that the results are shown in.
"""

from __future__ import annotations

import csv
import io
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import groupby
from pathlib import Path
from typing import Any

from omphys_gui.model.builder import TWO_WAYS, split_values, two_ways
from omphys_gui.model.language import later, tr, translation
from omphys_gui.model.messages import field_words
from omphys_gui.model.results import ResultsError, RunResults, TypeTitles
from omphys_gui.model.safe_write import write_whole
from omphys_gui.model.shown_units import Measured, Scale, ShownUnits, by_size, largest
from omphys_gui.model.units import convert, display_unit, split_quantity, unit_sign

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
    labels : tuple of str, optional
        The columns' names as they are shown, in the language of the interface. A file written
        from the table has those of ``header``, the same in every language.
    words : mapping, optional
        Cells that are shown with another text, in the language of the interface; a file has the
        cell as it is.
    names : mapping, optional
        The same for the cells of one column, by its header: names of the model file, told in
        words. The tooltip has the name.
    key : str, optional
        Which table of a run it is, for a view kept in the model
        (:data:`~omphys_gui.model.views.TABLE_TITLES`).
    quantities : tuple of (str, Measured), optional
        The quantities that can be shown in another unit, each with its name in words.
    """

    title: str
    header: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    labels: tuple[str, ...] = ()
    words: Mapping[str, str] = field(default_factory=dict)
    names: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    key: str = ""
    quantities: tuple[tuple[str, Measured], ...] = ()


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
    shift : float, optional
        How far the zero of the vertical unit is from that of the quantity (273.15 in degC).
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
    shift: float = 0.0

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
        labels = tuple(map(in_brackets, header))
        return Table(self.title, header, tuple(zip(*columns, strict=True)), labels=labels)


_BRACKETS = re.compile(r"\[[^\[\]]*\]$")


def in_brackets(name: str) -> str:
    """Return the name of a column with its unit as it is read: ``[°C]`` for ``[degC]``."""
    return _BRACKETS.sub(lambda unit: unit_sign(unit[0]), name)


def _with_unit(name: str, unit: str) -> str:
    return f"{name} ({unit_sign(unit)})" if unit else name


def in_units(plot: Plot, shown: Scale) -> Plot:
    """Return a plot read in SI with its curves in the unit that their field is shown in.

    The distance along a line, and the coordinates of its points, get the unit that suits the
    length of the line.
    """
    curves = tuple(replace(c, y=tuple(map(shown.value, c.y))) for c in plot.curves)
    plot = replace(plot, y_unit=shown.label(plot.y_unit), curves=curves, shift=shown.shift)
    if plot.x_unit != "m":
        return plot
    length = by_size("m", max(map(abs, plot.x), default=0.0))
    places = tuple(
        (name.replace("[m]", f"[{length.unit}]"), tuple(map(length.value, column)))
        if name.endswith("[m]")
        else (name, column)
        for name, column in plot.places
    )
    x = tuple(map(length.value, plot.x))
    return replace(plot, x_unit=length.unit, x=x, places=places)


def write_table(table: Table, path: str | Path) -> None:
    """Write a table as CSV, commas between the cells and every digit of the numbers.

    An empty cell stands for no value.

    Raises
    ------
    OSError
        If the file cannot be written; one that was there is as it was.
    """
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(table.header)
    writer.writerows([_cell(value) for value in row] for row in table.rows)
    write_whole(path, stream.getvalue().encode("utf-8"))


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
            told = (
                tr(TWO_WAYS)
                if two_ways(part)
                else tr("{0!r} is not a coordinate: use a point for decimals, as in 1.5")
                if "," in part
                else tr("{0!r} is not a coordinate: write 0, 50 mm, 0")
            )
            raise ResultsError(told.format(part))
        found.append(float(value))
    if len(found) > 3:
        raise ResultsError(tr("{0!r} has more than three coordinates").format(text))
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
            where.append(tr("step {0}").format(step))
        prefix = f"{results.physics_label(str(physics), titles)}: " if physics else ""
        suffix = f" ({', '.join(where)})" if where else ""
        points = tuple(e for e in own if e.get("kind") == "point")
        sets = [(points, False)] if points else []
        sets += [((e,), True) for e in own if e.get("kind") == "line"]
        for chosen, line in sets:
            parts = [str(c) for c in chosen[0].get("components") or ()]
            file = chosen[0].get("file")
            what = (
                tr("along {0}").format(chosen[0].get("probe"))
                if line
                else tr("at the point probes")
            )
            for index, part in enumerate(parts or [""]):
                quantity = f"{field_words(name)} {part}".strip()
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
        raise ResultsError(tr("the run manifest names no file for these probes"))
    try:
        with file.open(encoding="utf-8", newline="") as stream:
            header, *lines = [row for row in csv.reader(stream) if row] or [[]]
    except FileNotFoundError as error:
        raise ResultsError(tr("{0} is missing from {1}").format(file.name, file.parent)) from error
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        raise ResultsError(tr("cannot read {0}: {1}").format(file.name, error)) from error
    first = len(header) - series.components
    if header[:3] != ["time [s]", "probe", "index"] or first < 3 or not lines:
        raise ResultsError(tr("{0} is not a table of probe values").format(file.name))
    # The same points come again at each instant, in the same order.
    keys = [tuple(row[1:3]) for row in lines]
    size = next((n for n, key in enumerate(keys) if n and key == keys[0]), len(lines))
    count, rest = divmod(len(lines), size)
    if rest or keys != keys[:size] * count:
        raise ResultsError(tr("{0} is not complete").format(file.name))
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
        raise ResultsError(
            tr("{0} is not a table of probe values: {1}").format(file.name, error)
        ) from error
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
        raise ResultsError(tr("the probe file holds no probe {0}").format(missing[0]))
    at = series.component
    title = series.label
    if not series.line:
        curves = tuple(
            Curve(name, tuple(points[0][at] for points in data.values[name])) for name in names
        )
        return Plot(
            title,
            tr("time"),
            "s",
            series.quantity,
            series.unit,
            data.times,
            curves,
            note=tr(EXACT),
        )
    (name,) = names
    points = data.points[name]
    if len(data.times) > 1:
        title += f", t = {data.times[instant]:.6g} s"
    return Plot(
        title=title,
        x_name=tr("distance along the line"),
        x_unit="m",
        y_name=series.quantity,
        y_unit=series.unit,
        x=tuple(math.dist(points[0], p) for p in points),
        curves=(Curve(name, tuple(v[at] for v in data.values[name][instant])),),
        places=tuple((column, tuple(p[i] for p in points)) for i, column in enumerate(data.names)),
        note=tr(EXACT),
    )


EXACT = later("The solver's own values at the probe points.")


# ------------------------------------------------------------------ manifest tables


def quantity_tables(
    manifest: Mapping[str, Any], units: ShownUnits | None = None
) -> tuple[Table, ...]:
    """Return the manifest's tables: boundary and region quantities, modes, probe ranges.

    Only those the run has, with the columns some row fills. A flow of a transient step has the
    instant it holds for, which may be within the last time step. The values are in the units that
    ``units`` gives, as the run wrote them without it.
    """
    place = (("study", later("study")), ("step", later("step")), ("physics", later("physics")))
    value = (("value", later("value")), ("unit", later("unit")), ("time", later("time [s]")))
    regions: Sequence[Mapping[str, Any]] = [
        {**e, "region": EVERY_REGION if e.get("region") is None else e["region"]}
        for e in _entries(manifest, "region_quantities")
    ]
    modes = _entries(manifest, "modes")
    faces: Sequence[Mapping[str, Any]] = [
        {**e, "boundary": EVERY_REGION if e.get("boundary") is None else e["boundary"]}
        for e in _entries(manifest, "boundary_quantities")
    ]
    boundaries, boundary_units = _valued(faces, units)
    regions, region_units = _valued(regions, units)
    probes = _entries(manifest, "probes")
    reported = tuple(dict.fromkeys(name for mode in modes for name in _reported(mode)))
    of_modes = _MODE_UNITS | {name: f"{name}_unit" for name in reported}
    mode_rows, mode_units, mode_brackets = _measured_rows(
        _mode_rows(modes, reported), of_modes, units
    )
    mass_rows, mass_units, mass_brackets = _measured_rows(_mass_rows(modes), _MASS_UNITS, units)
    tables = (
        _table(
            tr("Boundary quantities"),
            boundaries,
            (*place, ("name", later("quantity")), ("boundary", later("boundary"))),
            (("from", later("from region")), ("to", later("to region")), *value),
        ),
        _table(
            tr("Region quantities"),
            regions,
            (*place, ("name", later("quantity")), ("region", later("region"))),
            value,
        ),
        _table(
            tr(MODES_TITLE),
            mode_rows,
            (*place, ("mode", later("mode"))),
            (*_MODE_COLUMNS, *((key, key) for name in reported for key in (name, f"{name}_unit"))),
            {
                key: label
                for name in reported
                for key, label in (
                    (name, field_words(name)),
                    (f"{name}_unit", f"{field_words(name)}, {tr('unit')}"),
                )
            },
            mode_brackets,
        ),
        _table(
            tr(MASSES_TITLE),
            mass_rows,
            (*place, ("mode", later("mode"))),
            _MASS_COLUMNS,
            brackets=mass_brackets,
        ),
        _table(
            tr("Probes, last instant"),
            [row for e in probes for row in _probe_rows(e, units)],
            (*place, ("field", later("field")), ("probe", later("probe"))),
            (
                ("min", later("minimum")),
                ("max", later("maximum")),
                ("unit", later("unit")),
                ("time", later("time [s]")),
            ),
        ),
    )
    keys = ("boundary_quantities", "region_quantities", "modes", "modal_masses", "probes")
    fields = [
        Measured(str(e.get("physics")), str(e.get("field")), str(e.get("unit") or ""))
        for e in probes
    ]
    measured = (boundary_units, region_units, mode_units, mass_units, fields)
    return tuple(
        replace(t, key=k, quantities=_to_choose(m, units))
        for k, t, m in zip(keys, tables, measured, strict=True)
        if t.rows
    )


def _to_choose(
    measured: Iterable[Measured], units: ShownUnits | None
) -> tuple[tuple[str, Measured], ...]:
    """Return the quantities that have more than one unit, with their names in words."""
    if units is None:
        return ()
    once = {(m.name, m.si_unit): m for m in measured if units.offer(m).units}
    return tuple(
        (translation(m.name.replace("_", " ")) or _in_words(m.name), m) for m in once.values()
    )


def _valued(
    entries: Sequence[Mapping[str, Any]], units: ShownUnits | None
) -> tuple[list[Mapping[str, Any]], list[Measured]]:
    """Return entries with a value and a unit as they are shown, and the quantities they are of.

    A quantity has one unit in the whole table, that of its largest value.
    """
    if units is None:
        return list(entries), []
    found: dict[tuple[str, str], list[Any]] = {}
    for e in entries:
        found.setdefault((str(e.get("name")), str(e.get("unit") or "")), []).append(e.get("value"))
    sizes = {key: largest(values) or 0.0 for key, values in found.items()}
    rows: list[Mapping[str, Any]] = []
    measured = []
    for e in entries:
        name, unit = str(e.get("name")), str(e.get("unit") or "")
        what = Measured(str(e.get("physics")), name, unit, sizes[name, unit])
        shown = units.scale(what)
        measured.append(what)
        rows.append({**e, "value": _shown_ends(e.get("value"), shown), "unit": shown.label(unit)})
    return rows, measured


def _measured_rows(
    rows: Sequence[Mapping[str, Any]], unit_of: Mapping[str, str], units: ShownUnits | None
) -> tuple[list[Mapping[str, Any]], tuple[Measured, ...], dict[str, str]]:
    """Return the rows of modes as they are shown, their quantities and the units of the headers.

    ``unit_of`` gives for a column its SI unit, or the column of the row that has it.
    """
    if units is None:
        return list(rows), (), {}
    kinds: dict[tuple[str, str], list[float]] = {}

    def kind(row: Mapping[str, Any], key: str) -> tuple[str, str]:
        given = unit_of[key]
        unit = str(row.get(given) or "") if given.endswith("_unit") else given
        together = "frequency" if unit == "Hz" else "effective_mass" if "_mass" in key else key
        return together, unit

    for row in rows:
        for key in unit_of:
            if isinstance(row.get(key), int | float) and row[key]:
                kinds.setdefault(kind(row, key), []).append(abs(float(row[key])))
    # By the smallest: the first modes are those that matter, and 0.1 kHz reads worse than 100 Hz.
    measured = {
        (name, unit): Measured("", name, unit, min(sizes)) for (name, unit), sizes in kinds.items()
    }
    brackets: dict[str, str] = {}
    out: list[Mapping[str, Any]] = []
    for row in rows:
        new = dict(row)
        for key, given in unit_of.items():
            what = measured.get(kind(row, key))
            if what is None or not isinstance(row.get(key), int | float):
                continue
            shown = units.scale(what)
            new[key] = shown.value(row[key])
            if given.endswith("_unit"):
                new[given] = shown.label(what.si_unit)
            else:
                brackets[key] = shown.label(what.si_unit)
        out.append(new)
    return out, tuple(measured.values()), brackets


MODES_TITLE = later("Modes")
MASSES_TITLE = later("Effective modal mass")
EVERY_REGION = later("(all)")
NOT_AVAILABLE = later("not available")
"""Cell of what the run could not give of a mode: never empty nor zero, as it is neither."""

_DIRECTIONS = ("x", "y", "z")
_MASS_COLUMNS = (
    ("frequency", later("frequency [Hz]")),
    ("effective_mass_x", later("effective mass x")),
    ("cumulative_x", later("cumulative x [%]")),
    ("effective_mass_y", later("effective mass y")),
    ("cumulative_y", later("cumulative y [%]")),
    ("effective_mass_z", later("effective mass z")),
    ("cumulative_z", later("cumulative z [%]")),
    ("effective_mass", later("effective mass")),
    ("total_mass", later("total mass")),
    ("mass_unit", later("mass unit")),
    ("modal_mass_note", later("note")),
)
_MASS_UNITS = {
    "frequency": "Hz",
    **{f"effective_mass_{d}": "mass_unit" for d in _DIRECTIONS},
    "effective_mass": "mass_unit",
    "total_mass": "mass_unit",
}

_MODE_COLUMNS = (
    ("frequency", later("frequency [Hz]")),
    ("damped_frequency", later("damped frequency [Hz]")),
    ("damping_ratio", later("damping ratio")),
    ("load_factor", later("load factor")),
    ("decay_rate", later("decay rate [1/s]")),
    ("time_constant", later("time constant [s]")),
    ("oscillation_frequency", later("oscillation frequency [Hz]")),
    ("eigenvalue_error", later("estimated error [1/s]")),
    ("eigenvalue", later("eigenvalue")),
    ("eigenvalue_unit", later("eigenvalue unit")),
    ("residual", later("relative residual")),
    ("flag", later("flag")),
)
_MODE_UNITS = {
    "frequency": "Hz",
    "damped_frequency": "Hz",
    "oscillation_frequency": "Hz",
    "decay_rate": "1/s",
    "eigenvalue_error": "1/s",
    "time_constant": "s",
    "eigenvalue": "eigenvalue_unit",
}
"""The unit of the columns of modes, or the column that has it."""
_MODE_QUANTITIES = (
    later("frequency"),
    later("decay rate"),
    later("time constant"),
    later("eigenvalue error"),
)
"""The names of those columns as quantities, where their unit is chosen."""


def _entries(manifest: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    return [e for e in manifest.get(key) or () if isinstance(e, Mapping)]


def _reported(mode: Mapping[str, Any]) -> tuple[str, ...]:
    """Return the names of what the physics says of a mode besides its eigenvalue."""
    return tuple(name for name in mode.get("quantities") or () if isinstance(name, str))


def _mode_rows(
    modes: Sequence[Mapping[str, Any]], reported: Sequence[str]
) -> list[dict[str, Any]]:
    """Return the modes, each one saying which of the reported quantities it does not have."""
    missing = dict.fromkeys(reported, NOT_AVAILABLE)
    return [
        {**mode, **{k: v for k, v in missing.items() if mode.get(k) is None}} for mode in modes
    ]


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


def _shown_ends(value: Any, shown: Scale) -> Any:
    if isinstance(value, list):
        return [_shown_ends(one, shown) for one in value]
    return shown.value(value) if isinstance(value, int | float) else value


def _probe_rows(entry: Mapping[str, Any], units: ShownUnits | None) -> list[dict[str, Any]]:
    """Return a row per component, with the range over the probe's points."""
    point = entry.get("kind") == "point"
    low, high = (entry.get("value"),) * 2 if point else (entry.get("min"), entry.get("max"))
    if units is not None:
        unit = str(entry.get("unit") or "")
        shown = units.of(str(entry.get("physics")), str(entry.get("field")), unit)
        low, high = _shown_ends(low, shown), _shown_ends(high, shown)
        entry = {**entry, "unit": shown.label(unit)}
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
    labels: Mapping[str, str] | None = None,
    brackets: Mapping[str, str] | None = None,
) -> Table:
    """Make a table of the columns that some entry fills; ``labels`` are those not in ``tr()``.

    ``brackets`` are the units to write in the names of some columns, in the place of the SI one.
    """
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
    given = brackets or {}

    def titled(key: str, name: str) -> str:
        return _BRACKETS.sub(f"[{given[key]}]", name) if key in given else name

    header = tuple(titled(key, name) for key, name in columns)
    units = {str(e.get(key)) for e in entries for key, _ in columns if key.endswith("unit")}
    return Table(
        title,
        header,
        rows,
        labels=tuple(
            (labels or {}).get(key) or in_brackets(titled(key, tr(name))) for key, name in columns
        ),
        words={
            **{word: tr(word) for word in (EVERY_REGION, NOT_AVAILABLE)},
            **{unit: unit_sign(unit) for unit in map(display_unit, units)},
        },
        names={
            titled(key, name): {str(e[key]): _in_words(str(e[key])) for e in entries if e.get(key)}
            for key, name in columns
            if key in _NAMES
        },
    )


_NAMES = frozenset({"name", "field", "flag"})
"""Columns with names that the modules give."""


def _in_words(name: str) -> str:
    """Return a name in words if the language has it; one of the user's stays as it is."""
    own, space, part = name.partition(" ")
    plain = own.replace("_", " ")
    words = field_words(own)
    return name if words == plain else f"{words}{space}{part}"
