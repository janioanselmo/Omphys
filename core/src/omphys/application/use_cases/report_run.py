"""Use case: a self-contained report of a run, built from its manifest (ADR 0047, RF-27, RF-28).

Nothing is solved again: the report reads ``manifest.json`` (written by ``omphys
run``) and the CSV series next to it (``<stem>_probes.csv``, ADR 0019, and
``<stem>_regions.csv``, ADR 0041), and says what was solved and what came out:

1. the run (model file and fingerprint, versions, times, processes);
2. the parameters (ADR 0031), the mesh and what became each region and boundary;
3. each physics (type, degree, options, parameters, configured equation);
4. the solver statistics (unknowns, time steps, Newton, coupled solves, events);
5. the field ranges, modes, boundary and region quantities, probes;
6. plots of the probes (in time for points, along the line for lines) and of
   the region series (in time), when the series have more than one instant;
7. warnings, notes and the files written.

The folders of the computer are taken out of all of it (:mod:`omphys.application.private`), as a
report may go to somebody else; the manifest keeps them.

The document is plain data (:mod:`omphys.application.ports.report`); a
:class:`~omphys.application.ports.report.ReportWriter` renders it.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePath, PureWindowsPath
from typing import Any

from omphys.application.dto.convert import Problem
from omphys.application.ports.benchmarks import MappingReader
from omphys.application.ports.report import (
    Curve,
    Plot,
    ReportDocument,
    ReportWriter,
    Section,
    Table,
    TableReader,
    WrittenReport,
)
from omphys.application.private import Private
from omphys.application.use_cases.elements import element_lines
from omphys.application.use_cases.mesh_quality import quality_lines
from omphys.application.use_cases.package_versions import package_label
from omphys.application.use_cases.run_model import ABOVE_MAXIMUM, BELOW_MINIMUM, MODAL_MASS_COLUMNS

MANIFEST_FILE = "manifest.json"
LINE_INSTANTS = 5
"""Instants drawn at most on the plot of a line probe (evenly chosen, the last included)."""


@dataclass(frozen=True, slots=True)
class ReportOutcome:
    """Result of :func:`report_run`.

    Parameters
    ----------
    manifest : Path
        The manifest read.
    written : WrittenReport or None
        What was written; ``None`` when nothing was.
    problems : tuple of Problem, optional
        Why no report was written.
    """

    manifest: Path
    written: WrittenReport | None = None
    problems: tuple[Problem, ...] = ()

    @property
    def ok(self) -> bool:
        """Whether the report was written."""
        return self.written is not None and not self.problems


def manifest_path(target: Path) -> Path:
    """Return the manifest of a results folder, or the file itself when given a ``.json``."""
    return target if target.suffix.lower() == ".json" else target / MANIFEST_FILE


def report_run(
    target: Path,
    *,
    manifests: MappingReader,
    tables: TableReader,
    writer: ReportWriter,
    output: Path | None = None,
    html: bool = False,
    plots: bool = True,
    folders: Iterable[object] = (),
) -> ReportOutcome:
    """Write the report of a run from its manifest.

    Parameters
    ----------
    target : Path
        The results folder of ``omphys run``, or its ``manifest.json``.
    manifests : MappingReader
        Reads the manifest.
    tables : TableReader
        Reads the probe and region series (CSV).
    writer : ReportWriter
        Renders the report and draws its plots.
    output : Path, optional
        The report file; its suffix chooses the format (``.html`` or Markdown).
        Default: ``report.md`` (``report.html`` with ``html``) in the results folder.
    html : bool, optional
        Default to HTML instead of Markdown.
    plots : bool, optional
        Draw the plots (needs matplotlib in the writer; skipped cleanly otherwise).
    folders : iterable of str or Path, optional
        Folders known to be the user's: the report never names them, however they are written.

    Returns
    -------
    ReportOutcome
        The report written, or the problems.
    """
    path = manifest_path(target)
    manifest = manifests.read(path)
    if manifest is None:
        problem = Problem(f"{path}: no run manifest (give a results folder of omphys run)")
        return ReportOutcome(path, problems=(problem,))
    folder = path.parent
    document = build_report(manifest, folder, tables, folders)
    destination = (
        output if output is not None else folder / ("report.html" if html else "report.md")
    )
    return ReportOutcome(path, writer.write(document, destination, plots=plots))


def build_report(
    manifest: Mapping[str, Any],
    folder: Path,
    tables: TableReader,
    folders: Iterable[object] = (),
) -> ReportDocument:
    """Build the report document of a manifest; the series are looked for in ``folder``.

    ``folders`` are known to be the user's, besides that of the model, and are not told.
    """
    model = manifest.get("model", {})
    there = str(model.get("file") or "").replace("\\", "/").rpartition("/")[0]
    private = Private((there, *folders))
    name = str(model.get("name", "?"))
    sections = [
        _run_section(manifest),
        *_parameters_section(manifest.get("parameters", {})),
        _mesh_section(manifest),
        _physics_section(
            manifest.get("physics", {}), manifest.get("engine", {}).get("elements", ())
        ),
        _solver_section(manifest.get("engine", {})),
        _results_section(manifest),
        *_series_sections(manifest, folder, tables),
        *_notes_section(manifest, private),
        _files_section(manifest.get("files", [])),
    ]
    document = ReportDocument(f"Run report: {name}", tuple(s for s in sections if s is not None))
    cleaned: ReportDocument = private.everywhere(document)
    return cleaned


# --------------------------------------------------------------------------- cells


def cell(value: Any) -> str:
    """Format a table cell: numbers with 6 significant digits, lists joined, ``None`` as ``-``."""
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, list | tuple):
        return ", ".join(cell(v) for v in value)
    if isinstance(value, dict):
        return "; ".join(f"{k} {cell(v)}" for k, v in value.items())
    return str(value)


def records_table(
    records: Iterable[Mapping[str, Any]], skip: Sequence[str] = (), title: str = ""
) -> Table:
    """Make a table of records: one column per key, in the order the keys first appear."""
    rows = [r for r in records if isinstance(r, Mapping)]
    columns: list[str] = []
    for row in rows:
        columns.extend(k for k in row if k not in columns and k not in skip)
    body = tuple(tuple(cell(row.get(c)) for c in columns) for row in rows)
    return Table(tuple(columns), body, title)


def _value_unit(entry: Any) -> str:
    """``{"value": 1.0, "unit": "m"}`` as ``1 m``; an expression as written."""
    if isinstance(entry, Mapping):
        if "expression" in entry:
            return str(entry["expression"])
        if "value" in entry:
            unit = entry.get("unit") or ""
            return f"{cell(entry['value'])} {unit}".strip()
    return cell(entry)


# --------------------------------------------------------------------------- sections


def _run_section(manifest: Mapping[str, Any]) -> Section:
    model = manifest.get("model", {})
    engine = manifest.get("engine", {})
    lines = [
        f"Model: {model.get('name', '?')} ({PureWindowsPath(str(model.get('file', '?'))).name})",
        f"Model fingerprint (SHA-256): {model.get('sha256', '?')}",
    ]
    if "source_sha256" in model:
        lines.append(f"Source fingerprint, before parameters (SHA-256): {model['source_sha256']}")
    versions = [f"Omphys {manifest.get('omphys_version', '?')}"]
    versions += [f"{k} {engine[k]}" for k in ("engine", "dolfinx", "petsc") if k in engine]
    versions.append(f"Python {manifest.get('python', '?')}")
    lines.append("Versions: " + ", ".join(versions))
    if packages := _packages(manifest.get("provenance", {})):
        lines.append("Packages: " + ", ".join(packages))
    lines.append(f"Platform: {manifest.get('platform', '?')}")
    if "processes" in engine:
        lines.append(f"Processes: {engine['processes']}")
    lines.append(
        f"Started {manifest.get('started', '?')}, finished {manifest.get('finished', '?')} "
        f"({cell(manifest.get('elapsed_s'))} s)"
    )
    return Section("Run", tuple(lines))


def _packages(provenance: Mapping[str, Any]) -> list[str]:
    """``omphys 1.0.1 (commit 0123abc, dirty)``, per package of ``provenance`` (RNF-02)."""
    entries = [provenance["core"]] if isinstance(provenance.get("core"), Mapping) else []
    entries += [m for m in provenance.get("modules", ()) if isinstance(m, Mapping)]
    return [package_label(entry) for entry in entries]


def _parameters_section(parameters: Mapping[str, Any]) -> list[Section]:
    if not parameters:
        return []
    rows = tuple((name, _value_unit(value)) for name, value in parameters.items())
    return [Section("Parameters", ("Values used, in SI.",), (Table(("name", "value"), rows),))]


def _mesh_section(manifest: Mapping[str, Any]) -> Section:
    mesh = manifest.get("mesh", {})
    lines = [f"{cell(mesh.get('cells'))} cells, {cell(mesh.get('vertices'))} vertices."]
    if isinstance(quality := mesh.get("quality"), Mapping):
        lines += quality_lines(quality)
    geometry = manifest.get("geometry", {})
    tables = []
    for key, value in geometry.items():
        if (
            isinstance(value, Mapping)
            and value
            and all(isinstance(v, Mapping) for v in value.values())
        ):
            records = [
                {key.rstrip("s") if key != "boundaries" else "boundary": n, **v}
                for n, v in value.items()
            ]
            tables.append(records_table(records, title=key.replace("_", " ").capitalize()))
        elif not isinstance(value, Mapping):
            lines.append(f"{key.replace('_', ' ')}: {cell(value)}")
    return Section("Mesh and geometry", tuple(lines), tuple(tables))


def _physics_section(
    physics: Mapping[str, Any], elements: Iterable[Mapping[str, Any]] = ()
) -> Section:
    rows = []
    lines = element_lines(elements)
    for label, entry in physics.items():
        options = entry.get("options", {})
        parameters = entry.get("parameters", {})
        rows.append(
            (
                label,
                str(entry.get("type", "?")),
                cell(entry.get("discretization", {}).get("degree")),
                "; ".join(f"{k} {cell(v)}" for k, v in options.items()) or "-",
                "; ".join(f"{k} = {_value_unit(v)}" for k, v in parameters.items()) or "-",
            )
        )
        for body, regions in entry.get("bodies", {}).items():
            lines.append(f"{label}: body {body}, regions {', '.join(regions)}")
        if "equation" in entry:
            text = json.dumps(entry["equation"], sort_keys=True, default=str, ensure_ascii=False)
            lines.append(f"{label}: equation {text}")
    table = Table(("physics", "type", "degree", "options", "parameters"), tuple(rows))

    return Section("Physics", tuple(lines), (table,))


_SOLVER_KEYS = {
    "unknowns": "unknowns",
    "solve_s": "solve time [s]",
    "time_steps": "time steps",
    "time_steps_rejected": "time steps rejected",
    "time_steps_failed": "time steps failed",
    "time_step_min_s": "smallest time step [s]",
    "time_step_max_s": "largest time step [s]",
    "newton_iterations": "Newton iterations",
    "newton_strategy": "Newton strategy",
    "newton_line_search": "Newton line search",
    "newton_continued": "Newton continuations",
    "newton_pseudo_steps": "Newton pseudo-time steps",
    "picard_iterations": "Picard iterations",
}


def _solver_section(engine: Mapping[str, Any]) -> Section:
    rows = tuple(
        (label, cell(engine[key])) for key, label in _SOLVER_KEYS.items() if key in engine
    )
    tables = [Table(("statistic", "value"), rows, "Statistics")] if rows else []
    lines: list[str] = []
    couplings = [e for e in engine.get("coupling", ()) if isinstance(e, Mapping)]
    if couplings:
        skip = ("quantities", "quantity_series", "affine", "linear_solver", "residuals")
        title = "Coupled solves (ADR 0018), one row per study step"
        tables.append(records_table(couplings, skip=skip, title=title))
        quantities = [q for e in couplings for q in e.get("quantities", ())]
        if quantities:
            tables.append(records_table(quantities, title="Coupling quantities"))
    for key, title in (
        ("subdomains", "Physics on part of the regions (ADR 0025)"),
        ("dynamics", "Second-order time steps (ADR 0028)"),
        ("events", "Events (ADR 0043)"),
        ("nonlinear_storage", "Nonlinear storage (ADR 0024)"),
    ):
        records = [e for e in engine.get(key, ()) if isinstance(e, Mapping)]
        if records:
            tables.append(records_table(records, title=title))
    for entry in engine.get("nonlocal", ()):
        if isinstance(entry, Mapping) and entry.get("summary"):
            lines.append(f"{entry.get('physics', '?')}: {entry['summary']}")
    return Section("Solver", tuple(lines), tuple(tables))


_SKIPPED = {
    "fields": ("study", "step", "files"),
    "modes": ("file", "quantities", "modal_mass_note", *MODAL_MASS_COLUMNS),
}
"""Keys of the manifest's lists that the report's tables leave out (``file`` by default)."""


def _results_section(manifest: Mapping[str, Any]) -> Section:
    tables: list[Table] = []
    lines: list[str] = []
    for key, title in (
        ("fields", "Field ranges"),
        ("modes", "Modes (ADR 0028)"),
        ("boundary_quantities", "Boundary quantities"),
        ("region_quantities", "Region quantities (no region: the total)"),
        ("probes", "Probes, at the last instant written"),
    ):
        records = [r for r in manifest.get(key, ()) if isinstance(r, Mapping)]
        if records:
            tables.append(records_table(records, skip=_SKIPPED.get(key, ("file",)), title=title))
        if key == "modes":
            tables.extend(_modal_mass_tables(records))
            lines.extend(_modal_mass_missing(records))
    tables.extend(_matrix_table(m) for m in manifest.get("engine", {}).get("matrices", ()))
    return Section("Results", tuple(lines), tuple(tables))


def _modal_mass_missing(modes: Iterable[Mapping[str, Any]]) -> list[str]:
    """One line per eigenfrequency step and physics whose modal mass is not available."""
    lines = [
        f"{m.get('physics', '?')}: modal mass (study {m.get('study')}, step {m.get('step')}) "
        f"not available: {m['modal_mass_note']}"
        for m in modes
        if m.get("modal_mass_note")
    ]
    return list(dict.fromkeys(lines))


def _modal_mass_tables(modes: Iterable[Mapping[str, Any]]) -> list[Table]:
    """One table of effective masses per eigenfrequency step and physics (ADR 0051, section 6).

    Per direction: the participation factor, the effective mass and the share of
    the total mass of the modes up to this one.
    """
    groups: dict[tuple[Any, ...], list[Mapping[str, Any]]] = {}
    for mode in modes:
        if "total_mass" in mode:
            key = (mode.get("study"), mode.get("step"), mode.get("physics"))
            groups.setdefault(key, []).append(mode)
    tables = []
    for (study, step, physics), found in groups.items():
        first = found[0]
        total, unit = first["total_mass"], first.get("mass_unit", "")
        directions = [d for d in ("x", "y", "z") if f"effective_mass_{d}" in first]
        header = ["mode"]
        for d in directions:
            header += [
                f"participation {d} [{first.get('participation_unit', '')}]",
                f"effective mass {d} [{unit}]",
                f"cumulative {d} [%]",
            ]
        sums = dict.fromkeys(directions, 0.0)
        rows = []
        for mode in found:
            row = [cell(mode.get("mode"))]
            for d in directions:
                effective = mode[f"effective_mass_{d}"]
                known = effective is not None and total
                sums[d] += effective or 0.0
                share = f"{100 * sums[d] / total:.2f}" if known else "-"
                row += [cell(mode[f"participation_factor_{d}"]), cell(effective), share]
            rows.append(tuple(row))
        free = ", ".join(f"{d} {cell(first[f'free_mass_{d}'])}" for d in directions)
        title = (
            f"{physics}: modal mass (study {study}, step {step}); total mass {cell(total)} "
            f"{unit}, free to move: {free} {unit}"
        )
        tables.append(Table(tuple(header), tuple(rows), title))
    return tables


def _matrix_table(entry: Mapping[str, Any]) -> Table:
    """One matrix a physics reported (``engine.matrices``, e.g. a capacitance matrix)."""
    unit = entry.get("unit", "")
    header = ("row", *(f"{c} [{unit}]" for c in entry.get("columns", ())))
    rows = tuple(
        (str(label), *(cell(v) for v in values))
        for label, values in zip(entry.get("rows", ()), entry.get("values", ()), strict=False)
    )
    title = (
        f"{entry.get('physics', '?')}: {entry.get('name', 'matrix')} "
        f"(study {entry.get('study', '?')}, step {entry.get('step', '?')})"
    )
    return Table(header, rows, title)


def _notes_section(manifest: Mapping[str, Any], private: Private) -> list[Section]:
    """Return the notes of the engine; one that may still name a folder is left out and counted."""
    engine = manifest.get("engine", {})
    lines = []
    if warning := engine.get("adaptive", {}).get("warning"):  # ADR 0062
        lines.append(f"warning: {warning}")
    lines += [f"note: {n}" for n in engine.get("notes", ())]
    every = [private(line) for line in lines]
    lines = [line for line in every if not private.doubtful(line)]
    if left := len(every) - len(lines):
        lines.append(
            f"{left} note(s) or warning(s) left out, because they seem to name folders of a "
            f"computer: {MANIFEST_FILE} has them"
        )
    tables = []
    warnings = [w for w in manifest.get("warnings", ()) if isinstance(w, Mapping)]
    low = [w for w in warnings if w.get("kind") == BELOW_MINIMUM]
    high = [w for w in warnings if w.get("kind") == ABOVE_MAXIMUM]
    if outside := [w for w in warnings if w.get("kind") not in (BELOW_MINIMUM, ABOVE_MAXIMUM)]:
        title = "Fields that left the range of material data"
        tables.append(records_table(outside, title=title))
    if low:
        title = "Properties below the least value they may have"
        tables.append(records_table(low, title=title))
    if high:
        title = "Properties above the greatest value they may have"
        tables.append(records_table(high, title=title))
    if not lines and not tables:
        return []
    return [Section("Warnings and notes", tuple(lines), tuple(tables))]


def _files_section(files: Iterable[Any]) -> Section:
    names = sorted({PurePath(str(f)).name for f in files})
    return Section("Files", (f"{len(names)} file(s) written by the run:", *names))


# --------------------------------------------------------------------------- series


def _series_files(manifest: Mapping[str, Any], suffix: str) -> list[str]:
    files = [str(f) for f in manifest.get("files", ())]
    files += [
        str(p["file"])
        for p in manifest.get("probes", ())
        if isinstance(p, Mapping) and p.get("file")
    ]
    return list(dict.fromkeys(f for f in files if f.endswith(suffix)))


def _read(
    tables: TableReader, folder: Path, recorded: str
) -> tuple[tuple[str, ...], tuple[tuple[str, ...], ...]] | None:
    """Read a series by its name in the results folder, else by its recorded path."""
    found = tables.read(folder / PurePath(recorded).name)
    return found if found is not None else tables.read(Path(recorded))


def _number(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        return math.nan


def _series_sections(
    manifest: Mapping[str, Any], folder: Path, tables: TableReader
) -> list[Section]:
    plots: list[Plot] = []
    for recorded in _series_files(manifest, "_probes.csv"):
        table = _read(tables, folder, recorded)
        if table is not None:
            plots.extend(probe_plots(PurePath(recorded).stem, *table))
    for recorded in _series_files(manifest, "_regions.csv"):
        table = _read(tables, folder, recorded)
        if table is not None:
            plots.extend(region_plots(PurePath(recorded).stem, *table))
    for recorded in _series_files(manifest, "_boundary_integrals.csv"):
        table = _read(tables, folder, recorded)
        if table is not None:
            plots.extend(region_plots(PurePath(recorded).stem, *table))
    if not plots:
        return []
    lines = ("Probes against time (points) or along the line, and region series against time.",)
    return [Section("Plots", lines, plots=tuple(plots))]


def probe_plots(
    stem: str, header: tuple[str, ...], rows: tuple[tuple[str, ...], ...]
) -> list[Plot]:
    """Plot a probe CSV (ADR 0019): point probes in time, each line probe along its length.

    The columns are ``time [s], probe, index``, the coordinates (``x [m]``...)
    and one column per field component. Point probes need two instants or more.
    """
    if len(header) < 4 or not rows:
        return []
    coordinates = [i for i, h in enumerate(header[3:], 3) if h.endswith("[m]")]
    values = [i for i in range(3, len(header)) if i not in coordinates]
    by_probe: dict[str, list[tuple[str, ...]]] = {}
    for row in rows:
        by_probe.setdefault(row[1], []).append(row)
    plots = []
    points = {p: r for p, r in by_probe.items() if all(row[2] == "0" for row in r)}
    if points:
        curves = tuple(
            Curve(
                f"{probe} {header[c]}" if len(values) > 1 else probe,
                tuple(_number(r[0]) for r in found),
                tuple(_number(r[c]) for r in found),
            )
            for probe, found in points.items()
            for c in values
        )
        if any(len(curve.x) > 1 for curve in curves):
            plots.append(
                Plot(
                    f"{stem}_points",
                    f"{stem}: point probes",
                    "time [s]",
                    _y_label(header, values),
                    curves,
                )
            )
    for probe, found in by_probe.items():
        if probe in points:
            continue
        times = sorted({_number(r[0]) for r in found})
        shown = _instants(times)
        curves_list = []
        for at in shown:
            at_rows = sorted((r for r in found if _number(r[0]) == at), key=lambda r: int(r[2]))
            distance = _distances([[_number(r[c]) for c in coordinates] for r in at_rows])
            for c in values:
                label = f"t = {at:g} s" + (f" {header[c]}" if len(values) > 1 else "")
                curves_list.append(Curve(label, distance, tuple(_number(r[c]) for r in at_rows)))
        plots.append(
            Plot(
                f"{stem}_{probe}",
                f"{stem}: line probe {probe}",
                "distance along the line [m]",
                _y_label(header, values),
                tuple(curves_list),
            )
        )
    return plots


def region_plots(
    stem: str, header: tuple[str, ...], rows: tuple[tuple[str, ...], ...]
) -> list[Plot]:
    """Plot a region series CSV (ADR 0041): each quantity in time, one curve per region.

    Or one of boundary integrals (ADR 0093), which has boundaries in the place of regions.

    The columns are ``time [s], quantity, region, unit, value`` (an empty region
    is the total). A quantity written at one instant only gets no plot.
    """
    if len(header) < 5 or not rows:
        return []
    by_quantity: dict[str, dict[str, list[tuple[float, float]]]] = {}
    units: dict[str, str] = {}
    for row in rows:
        region = row[2] or "total"
        by_quantity.setdefault(row[1], {}).setdefault(region, []).append(
            (_number(row[0]), _number(row[4]))
        )
        units[row[1]] = row[3]
    plots = []
    for quantity, regions in by_quantity.items():
        if all(len(points) < 2 for points in regions.values()):
            continue
        curves = tuple(
            Curve(region, tuple(t for t, _ in points), tuple(v for _, v in points))
            for region, points in regions.items()
        )
        plots.append(
            Plot(
                f"{stem}_{quantity}",
                f"{stem}: {quantity}",
                "time [s]",
                f"{quantity} [{units[quantity]}]",
                curves,
            )
        )
    return plots


def _y_label(header: tuple[str, ...], values: list[int]) -> str:
    return header[values[0]] if len(values) == 1 else ", ".join(header[i] for i in values)


def _instants(times: list[float]) -> list[float]:
    """At most :data:`LINE_INSTANTS` instants, evenly chosen, the last always included."""
    if len(times) <= LINE_INSTANTS:
        return times
    last = len(times) - 1
    picks = {round(i * last / (LINE_INSTANTS - 1)) for i in range(LINE_INSTANTS)}
    return [times[i] for i in sorted(picks)]


def _distances(points: list[list[float]]) -> tuple[float, ...]:
    """Distance of each point of a line from its first point."""
    if not points:
        return ()
    first = points[0]
    return tuple(math.dist(first, p) for p in points)
