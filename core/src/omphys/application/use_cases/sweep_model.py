"""Use case: solve a model at every point of its sweep and tabulate the results (ADR 0031)."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from omphys.application.dto.convert import Problem
from omphys.application.ports.catalogs import (
    CouplingCatalog,
    PhysicsCatalog,
    TraceableMaterials,
)
from omphys.application.ports.documents import DocumentReader
from omphys.application.ports.progress import NullProgress, ProgressReporter
from omphys.application.ports.provenance import ProvenanceSource
from omphys.application.ports.simulation import ManifestWriter
from omphys.application.ports.sweep import (
    GeometryFiles,
    ManifestReader,
    PointOutcome,
    PointRunner,
    PointTask,
    TableWriter,
)
from omphys.application.use_cases.input_files import file_changes
from omphys.application.use_cases.package_versions import version_changes
from omphys.application.use_cases.run_model import (
    MANIFEST_NAME,
    RESULTS_FOLDER,
    library_entry,
    model_fingerprint,
    problem_event,
    provenance_entry,
    source_fingerprint,
)
from omphys.application.use_cases.validate_model import ValidationReport, validate_model
from omphys.domain.model import SimulationModel
from omphys.domain.shared import si_symbol
from omphys.domain.sweep import Sweep, SweepPoint

SUMMARY_JSON = "sweep.json"
SUMMARY_CSV = "sweep.csv"

_SAME = 1e-12
"""Relative tolerance when comparing a finished point's parameters with the sweep's."""

_SHOWN = 6
"""How many result names a note lists."""

Scalar = tuple[float, str]
"""A scalar result: SI value and unit."""


@dataclass(frozen=True, slots=True)
class SweepReport:
    """Result of :func:`sweep_model`.

    Parameters
    ----------
    validation : ValidationReport
        The model as written (no overrides); when it fails nothing else runs.
    output_dir : Path or None
        The sweep's folder: ``sweep.json``, ``sweep.csv`` and one folder per point.
    points : tuple of PointOutcome
        One per point, in the sweep's order.
    problems : tuple of Problem
        Problems of the model, of its points' values, or of the runs.
    summary : dict
        The content of ``sweep.json``.
    unmatched : tuple of str
        Patterns of ``sweep.results`` that matched no result.
    """

    validation: ValidationReport
    output_dir: Path | None
    points: tuple[PointOutcome, ...] = ()
    problems: tuple[Problem, ...] = ()
    summary: dict[str, Any] = field(default_factory=dict)
    unmatched: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """Whether every point has results."""
        return bool(self.points) and not self.problems and all(p.ok for p in self.points)


class SerialPointRunner:
    """Solve the points one after the other, in this process.

    Parameters
    ----------
    solve : callable
        Solves one task and returns its outcome (the composition root binds
        it to :func:`~omphys.application.use_cases.run_model.run_model`).
    progress : ProgressReporter, optional
        Gets a ``point_start`` event before each point is solved.
    """

    def __init__(
        self,
        solve: Callable[[PointTask], PointOutcome],
        progress: ProgressReporter | None = None,
    ) -> None:
        self._solve = solve
        self._progress = progress if progress is not None else NullProgress()

    def run(self, tasks: Sequence[PointTask]) -> Iterator[PointOutcome]:
        """Solve every task in order."""
        for task in tasks:
            self._progress.emit("point_start", point_fields(task))
            yield self._solve(task)


def point_fields(task: PointTask) -> dict[str, Any]:
    """Fields of the ``point_start`` and ``point_end`` progress events of a task."""
    return {
        "point": task.point.index,
        "points": task.points,
        "folder": str(task.folder),
        "parameters": {
            name: {"value": value.si_value, "unit": si_symbol(value.si_unit)}
            for name, value in task.point.values
        },
    }


def _point_end(outcome: PointOutcome) -> dict[str, Any]:
    entry = {**point_fields(outcome.task), "status": outcome.status}
    if outcome.problems:
        entry["problems"] = list(outcome.problems)
    return entry


def sweep_model(
    path: Path,
    output_dir: Path | None,
    *,
    reader: DocumentReader,
    catalog: PhysicsCatalog,
    materials: TraceableMaterials,
    runner: PointRunner,
    manifests: ManifestReader,
    geometry_files: GeometryFiles,
    manifest_writer: ManifestWriter,
    table_writer: TableWriter,
    core_version: str,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    couplings: CouplingCatalog | None = None,
    restart: bool = False,
    on_point: Callable[[PointOutcome], None] | None = None,
    progress: ProgressReporter | None = None,
    design: Sweep | None = None,
    provenance: ProvenanceSource | None = None,
) -> SweepReport:
    """Validate a model and every point of its sweep, solve the points, tabulate the results.

    Each point is solved as ``omphys run`` with the point's parameter values,
    in ``<output_dir>/point_<i>``. A point whose folder already has a manifest
    of the same model (``model.source_sha256``, the model without its sweep),
    the same parameter values and the same content of the files the model names
    (geometry, library materials, data of the couplings) is not solved again,
    unless ``restart``. One solved again because of those files, or because its
    manifest does not record them, is said in a warning and in the summary's notes. So is
    one kept from another version or commit of Omphys or of a module the model uses.
    The summary goes to ``sweep.json`` and ``sweep.csv`` in ``output_dir``.

    Parameters
    ----------
    path : Path
        The model file, with ``parameters`` and ``sweep`` blocks.
    output_dir : Path or None
        The sweep's folder; ``None``: ``results/<model name>`` next to the file.
    reader, catalog, materials, couplings
        As in :func:`~omphys.application.use_cases.validate_model.validate_model`.
    runner : PointRunner
        Solves the points (in this process, or several processes at once).
    manifests : ManifestReader
        Reads the manifests of points finished earlier.
    geometry_files : GeometryFiles
        Hashes the files of the geometry, to compare with those manifests.
    manifest_writer : ManifestWriter
        Writes ``sweep.json``.
    table_writer : TableWriter
        Writes ``sweep.csv``.
    core_version : str
        Recorded in ``sweep.json`` and compared with that of the finished points.
    clock : callable, optional
        Source of the times (tests pass a fixed one).
    restart : bool, optional
        Solve every point again, even those finished earlier.
    on_point : callable, optional
        Called with each outcome as it comes (progress output).
    progress : ProgressReporter, optional
        Receives ``sweep_start``, a ``point_end`` per point (skipped ones
        included), the problems as ``error`` and ``done`` last (ADR 0036 §5).
        The runner sends ``point_start`` and the events of each point's run.
    design : Sweep, optional
        The points to solve instead of the model's ``sweep`` block (a
        sensitivity study, ADR 0058).
    provenance : ProvenanceSource, optional
        The packages installed now, to compare with those of the finished points.
        Without it only ``core_version`` is compared.

    Returns
    -------
    SweepReport
        The outcome; ``report.ok`` tells whether every point has results.
    """
    events = progress if progress is not None else NullProgress()
    events.emit("start", {"file": str(path)})
    report = _sweep_model(
        path,
        output_dir,
        reader=reader,
        catalog=catalog,
        materials=materials,
        runner=runner,
        manifests=manifests,
        geometry_files=geometry_files,
        manifest_writer=manifest_writer,
        table_writer=table_writer,
        core_version=core_version,
        clock=clock,
        couplings=couplings,
        restart=restart,
        on_point=on_point,
        events=events,
        design=design,
        provenance=provenance,
    )
    for problem in report.problems:
        events.emit("error", problem_event(problem))
    folder = report.output_dir
    events.emit(
        "done",
        {
            "ok": report.ok,
            "output_dir": None if folder is None else str(folder),
            "summary": str(folder / SUMMARY_JSON) if report.summary and folder else None,
        },
    )
    return report


def _sweep_model(
    path: Path,
    output_dir: Path | None,
    *,
    reader: DocumentReader,
    catalog: PhysicsCatalog,
    materials: TraceableMaterials,
    runner: PointRunner,
    manifests: ManifestReader,
    geometry_files: GeometryFiles,
    manifest_writer: ManifestWriter,
    table_writer: TableWriter,
    core_version: str,
    clock: Callable[[], datetime],
    couplings: CouplingCatalog | None,
    restart: bool,
    on_point: Callable[[PointOutcome], None] | None,
    events: ProgressReporter,
    design: Sweep | None,
    provenance: ProvenanceSource | None,
) -> SweepReport:
    """Body of :func:`sweep_model`; problems go to ``events`` from there."""
    validation = validate_model(path, reader, catalog, materials, couplings)
    if not validation.ok or validation.model is None:
        return SweepReport(validation, output_dir, problems=validation.problems)
    sweep = validation.sweep if design is None else design
    if sweep is None:
        problem = Problem(
            "the model has no sweep block; add one to sweep its parameters (ADR 0031), "
            "or solve it once with omphys run",
            (),
            None,
            validation.origin,
        )
        return SweepReport(validation, output_dir, problems=(problem,))
    if output_dir is None:
        output_dir = path.parent / RESULTS_FOLDER / str(validation.model.name)
    points = sweep.points()
    wrong = []
    sources: dict[int, Mapping[str, Any] | None] = {}  # a parameter may be in the geometry
    for point in points:
        found = validate_model(path, reader, catalog, materials, couplings, point.overrides)
        wrong += [_point_problem(point, problem) for problem in found.problems]
        if found.document is not None:
            sources[point.index] = found.document.geometry.source
    if wrong:
        return SweepReport(validation, output_dir, problems=tuple(wrong))
    started = clock()
    base = source_fingerprint(validation.source)
    library = library_entry(validation.model, materials)
    outcomes: dict[int, PointOutcome] = {}
    pending = []
    again: dict[str, list[int]] = {}
    for point in points:
        task = PointTask(point, output_dir / sweep.folder(point), len(points))
        finished = None if restart else manifests.read(task.folder / MANIFEST_NAME)
        if finished is None or not _same_point(finished, base, point):
            pending.append(task)
            continue
        geometry = geometry_files.inputs(sources.get(point.index), path.parent)
        changes = file_changes(finished, geometry, library, validation.model)
        if changes:
            pending.append(task)
            again.setdefault("; ".join(changes), []).append(point.index)
        else:
            outcomes[point.index] = PointOutcome(task, finished, skipped=True)
    notes = [f"{_points(where)} solved again: {why}" for why, where in again.items()]
    notes += _other_versions(outcomes.values(), validation.model, core_version, provenance)
    events.emit(
        "sweep_start",
        {"points": len(points), "pending": len(pending), "output_dir": str(output_dir)},
    )
    for note in notes:
        events.emit("warning", {"message": note})
    for outcome in outcomes.values():  # finished earlier
        events.emit("point_end", _point_end(outcome))
        if on_point is not None:
            on_point(outcome)
    for outcome in runner.run(pending):
        outcomes[outcome.task.point.index] = outcome
        events.emit("point_end", _point_end(outcome))
        if on_point is not None:
            on_point(outcome)
    ordered = tuple(outcomes[p.index] for p in points if p.index in outcomes)
    summary, header, rows, unmatched = _summary(
        sweep, ordered, validation, base, core_version, started, clock(), notes
    )
    manifest_writer.write(output_dir / SUMMARY_JSON, summary)
    table_writer.write(output_dir / SUMMARY_CSV, header, rows)
    return SweepReport(validation, output_dir, ordered, (), summary, unmatched)


def _point_problem(point: SweepPoint, problem: Problem) -> Problem:
    """Return a validation problem of a point, with the point's values in front."""
    values = ", ".join(f"{name} = {value}" for name, value in point.values)
    return Problem(
        f"point {point.index} ({values}): {problem.message}",
        problem.location,
        problem.line,
        problem.origin,
        problem.column,
        problem.excerpt,
    )


def _points(indices: Sequence[int]) -> str:
    more = f" and {len(indices) - _SHOWN} more" if len(indices) > _SHOWN else ""
    return f"point(s) {', '.join(map(str, indices[:_SHOWN]))}{more}"


def _other_versions(
    finished: Iterable[PointOutcome],
    model: SimulationModel,
    core_version: str,
    provenance: ProvenanceSource | None,
) -> list[str]:
    """Return notes on the points kept from other versions of the packages the model uses."""
    kept = [(o.task.point.index, o.manifest) for o in finished if o.manifest is not None]
    if not kept:
        return []
    now: dict[str, Any] = {"omphys_version": core_version}
    if provenance is not None:
        now["provenance"] = provenance_entry(provenance, model)
    changed: dict[str, list[int]] = {}
    for index, manifest in kept:
        if change := version_changes(manifest, now):
            changed.setdefault(change, []).append(index)
    return [
        f"{_points(where)} kept from {change} (--restart solves them again)"
        for change, where in changed.items()
    ]


def _same_point(manifest: Mapping[str, Any], base: str, point: SweepPoint) -> bool:
    """Whether a manifest is that of this point of this model, as the model file says it."""
    model = manifest.get("model")
    if not isinstance(model, Mapping) or model.get("source_sha256") != base:
        return False
    recorded = manifest.get("parameters")
    if not isinstance(recorded, Mapping):
        return False
    for name, value in point.values:
        entry = recorded.get(name)
        if not isinstance(entry, Mapping):
            return False
        old = entry.get("value")
        if not isinstance(old, int | float) or not math.isclose(
            float(old), value.si_value, rel_tol=_SAME, abs_tol=0.0
        ):
            return False
    return True


@dataclass(frozen=True, slots=True)
class _Steps:
    """Which results come from more than one study step, over one or several manifests.

    Their names end in ``@<study>.<step>``: without it a step's value would replace another's.
    """

    outputs: bool
    """Probes and boundary quantities, taken together."""
    regions: bool
    """Region quantities, taken together."""
    modes: bool
    """Modes, taken together."""
    fields: frozenset[tuple[str, str]]
    """The physics and name of each field that several steps solve."""

    @classmethod
    def of(cls, manifests: Iterable[Mapping[str, Any]]) -> _Steps:
        """Look at every manifest, so that all the points of a sweep use the same names."""
        outputs: set[Any] = set()
        regions: set[Any] = set()
        modes: set[Any] = set()
        fields: dict[tuple[str, str], set[Any]] = {}
        for manifest in manifests:
            for key in ("probes", "boundary_quantities"):
                outputs.update(_step(e) for e in manifest.get(key, ()))
            regions.update(_step(e) for e in manifest.get("region_quantities", ()))
            modes.update(_step(e) for e in manifest.get("modes", ()))
            for e in manifest.get("fields", ()):
                if e.get("study"):  # manifests of older versions do not have it
                    fields.setdefault((e["physics"], e["name"]), set()).add(_step(e))
        return cls(
            len(outputs) > 1,
            len(regions) > 1,
            len(modes) > 1,
            frozenset(name for name, steps in fields.items() if len(steps) > 1),
        )

    def mode(self, entry: Mapping[str, Any], quantity: str) -> str:
        """Return the name of a mode's quantity."""
        name = f"mode.{entry['physics']}.{entry['mode']}.{quantity}"
        return _named(name, entry, self.modes)


def _step(entry: Mapping[str, Any]) -> tuple[Any, Any]:
    return entry.get("study"), entry.get("step")


def _named(name: str, entry: Mapping[str, Any], several: bool) -> str:
    """Return a result's name, with its study and step when several steps give it."""
    return f"{name}@{entry.get('study')}.{entry.get('step')}" if several else name


def scalar_results(manifest: Mapping[str, Any]) -> dict[str, Scalar]:
    """Return the scalar results of a run manifest, by name, with their SI units.

    - ``probe.<probe>.<physics>.<field>`` for a point probe (``.<component>``
      for a vector field), with ``.min`` and ``.max`` for a line;
    - ``boundary.<physics>.<quantity>.<boundary>`` for a boundary quantity;
    - ``region.<physics>.<quantity>.<region>`` for a region quantity, and
      ``total.<physics>.<quantity>`` for one of the whole physics (no region);
    - ``field.<physics>.<field>.min`` and ``.max`` for the range of a field;
    - ``mode.<physics>.<n>.frequency`` (Hz), ``.decay_rate`` (1/s; with
      ``.oscillation_frequency``, Hz, for a field carried by a flow) or
      ``.load_factor``, with ``.damped_frequency`` (Hz), ``.damping_ratio`` and
      ``.eigenvalue_real`` (1/s) for a damped mode, and ``.effective_mass_<d>``
      along each coordinate ``d`` for the natural modes of a displacement, and
      ``mode.<physics>.<n>.<name>`` for what a physics reports of its modes; left out, never
      zero, where the run could not give it;
    - ``mesh.cells`` and ``mesh.vertices``.

    A value that is not finite is left out: the manifest file has ``null`` there, so a point
    solved now and one kept from an earlier sweep give the same table.

    ``@<study>.<step>`` ends the names of the probes and boundary quantities when
    more than one step gives any of them, of the region quantities and of the modes
    likewise, and of a field when more than one step solves it.
    """
    return _scalars(manifest, _Steps.of([manifest]))


def _scalars(manifest: Mapping[str, Any], steps: _Steps) -> dict[str, Scalar]:
    out: dict[str, Scalar] = {}

    def put(name: str, value: Any, unit: str) -> None:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return
        if math.isfinite(value):
            out[name] = (float(value), unit)

    for e in manifest.get("probes", ()):
        base = f"probe.{e['probe']}.{e['physics']}.{e['field']}"
        unit = str(e.get("unit", ""))
        components = e.get("components") or [None]
        for key, suffix in (("value", ""), ("min", ".min"), ("max", ".max")):
            if key not in e:
                continue
            values = e[key] if e.get("components") else [e[key]]
            for component, value in zip(components, values, strict=False):
                name = base if component is None else f"{base}.{component}"
                put(_named(name + suffix, e, steps.outputs), value, unit)
    for e in manifest.get("boundary_quantities", ()):
        name = f"{e['physics']}.{e['name']}"
        name = f"boundary.{name}.{e['boundary']}" if e["boundary"] else f"total.{name}"
        put(_named(name, e, steps.outputs), e.get("value"), str(e.get("unit", "")))
    for e in manifest.get("region_quantities", ()):
        name = f"{e['physics']}.{e['name']}"
        name = f"total.{name}" if e.get("region") is None else f"region.{name}.{e['region']}"
        put(_named(name, e, steps.regions), e.get("value"), str(e.get("unit", "")))
    for e in manifest.get("fields", ()):
        several = bool(e.get("study")) and (e["physics"], e["name"]) in steps.fields
        for key in ("min", "max"):
            name = _named(f"field.{e['physics']}.{e['name']}.{key}", e, several)
            put(name, e.get(key), str(e.get("unit", "")))
    for e in manifest.get("modes", ()):
        put(steps.mode(e, "frequency"), e.get("frequency"), "Hz")
        put(steps.mode(e, "decay_rate"), e.get("decay_rate"), "1/s")
        put(steps.mode(e, "oscillation_frequency"), e.get("oscillation_frequency"), "Hz")
        put(steps.mode(e, "damped_frequency"), e.get("damped_frequency"), "Hz")
        put(steps.mode(e, "damping_ratio"), e.get("damping_ratio"), "")
        put(steps.mode(e, "eigenvalue_real"), e.get("eigenvalue_real"), "1/s")
        put(steps.mode(e, "load_factor"), e.get("load_factor"), "")
        for d in ("x", "y", "z"):
            quantity = f"effective_mass_{d}"
            put(steps.mode(e, quantity), e.get(quantity), str(e.get("mass_unit", "")))
        for quantity in e.get("quantities", ()):  # of the physics (ADR 0051)
            put(steps.mode(e, quantity), e.get(quantity), str(e.get(f"{quantity}_unit", "")))
    mesh = manifest.get("mesh", {})
    if isinstance(mesh, Mapping):
        put("mesh.cells", mesh.get("cells"), "")
        put("mesh.vertices", mesh.get("vertices"), "")
    return out


def _missing_masses(
    outcomes: Iterable[PointOutcome], patterns: Sequence[str], steps: _Steps
) -> list[str]:
    """Return notes on the effective masses the table should have and the runs could not give."""
    points: dict[tuple[str, str], list[str]] = {}
    for outcome in outcomes:
        found = set()
        for e in (outcome.manifest or {}).get("modes", ()):
            names = [steps.mode(e, f"effective_mass_{d}") for d in ("x", "y", "z")]
            names += [name.partition("@")[0] for name in names]  # a pattern without the step
            if e.get("modal_mass_note") and (
                not patterns or any(fnmatchcase(n, p) for n in names for p in patterns)
            ):
                where = _named(str(e["physics"]), e, steps.modes)
                found.add((where, str(e["modal_mass_note"])))
        for key in sorted(found):
            points.setdefault(key, []).append(str(outcome.task.point.index))
    return [
        f"effective masses of {physics} not available at point(s) {', '.join(where)}: {reason}"
        for (physics, reason), where in points.items()
    ]


def _missing_steps(patterns: Sequence[str], names: Sequence[str]) -> list[str]:
    """Return a note per pattern that misses results only because it does not say the step."""
    notes = []
    for pattern in patterns:
        missed = [
            name
            for name in names
            if fnmatchcase(name, f"{pattern}@*") and not fnmatchcase(name, pattern)
        ]
        if missed:
            more = f" and {len(missed) - _SHOWN} more" if len(missed) > _SHOWN else ""
            notes.append(
                f"results pattern {pattern!r} leaves out results that several steps give: name "
                f"the step, or end it with '@*' for all of them ({', '.join(missed[:_SHOWN])}"
                f"{more})"
            )
    return notes


def _summary(
    sweep: Sweep,
    outcomes: tuple[PointOutcome, ...],
    validation: ValidationReport,
    base: str,
    core_version: str,
    started: datetime,
    finished: datetime,
    about_points: Sequence[str],
) -> tuple[dict[str, Any], list[str], list[list[Any]], tuple[str, ...]]:
    """``sweep.json`` content, the CSV header and rows, and the patterns that matched nothing."""
    steps = _Steps.of(o.manifest or {} for o in outcomes)
    results = {o.task.point.index: _scalars(o.manifest or {}, steps) for o in outcomes}
    columns: dict[str, str] = {}
    for found in results.values():
        for name, (_, unit) in found.items():
            if not sweep.results or any(fnmatchcase(name, p) for p in sweep.results):
                columns.setdefault(name, unit)
    unmatched = tuple(
        p
        for p in sweep.results
        if not any(fnmatchcase(name, p) for found in results.values() for name in found)
    )
    names = list(dict.fromkeys(name for found in results.values() for name in found))
    notes = [
        *about_points,
        *_missing_steps(sweep.results, names),
        *_missing_masses(outcomes, sweep.results, steps),
    ]
    units = {a.parameter: si_symbol(a.values[0].si_unit) for a in sweep.axes}
    points = []
    rows = []
    for outcome in outcomes:
        point = outcome.task.point
        found = results[point.index]
        points.append(
            {
                "index": point.index,
                "folder": outcome.task.folder.name,
                "status": outcome.status,
                "parameters": {
                    name: {"value": value.si_value, "unit": units[name]}
                    for name, value in point.values
                },
                "results": {
                    name: {"value": found[name][0], "unit": unit}
                    for name, unit in columns.items()
                    if name in found
                },
                **({"problems": list(outcome.problems)} if outcome.problems else {}),
            }
        )
        rows.append(
            [
                point.index,
                outcome.task.folder.name,
                outcome.status,
                *(value.si_value for _, value in point.values),
                *(found[name][0] if name in found else "" for name in columns),
            ]
        )
    header = [
        "point",
        "folder",
        "status",
        *(_column(a.parameter, units[a.parameter]) for a in sweep.axes),
        *(_column(name, unit) for name, unit in columns.items()),
    ]
    model = validation.model
    summary: dict[str, Any] = {
        "omphys_version": core_version,
        "model": {
            "name": str(model.name) if model is not None else "",
            "file": validation.origin,
            "sha256": model_fingerprint(validation.source),
            "source_sha256": base,
        },
        "started": started.isoformat(),
        "finished": finished.isoformat(),
        "elapsed_s": round((finished - started).total_seconds(), 3),
        "sweep": {
            "combine": sweep.combination.value,
            "size": sweep.size,
            "parameters": {
                a.parameter: {"unit": units[a.parameter], "values": [v.si_value for v in a.values]}
                for a in sweep.axes
            },
            "results": list(sweep.results),
        },
        "counts": {
            status: sum(1 for o in outcomes if o.status == status)
            for status in ("done", "skipped", "failed")
        },
        "columns": {name: unit for name, unit in columns.items()},
        **({"unmatched_results": list(unmatched)} if unmatched else {}),
        **({"notes": notes} if notes else {}),
        "points": points,
    }
    return summary, header, rows, unmatched


def _column(name: str, unit: str) -> str:
    """CSV column title, e.g. ``k [W/(m*K)]``; the bare name when dimensionless."""
    return f"{name} [{unit}]" if unit else name
