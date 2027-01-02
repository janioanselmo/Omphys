"""Use case: validate a model, mesh it, solve it and record the run."""

from __future__ import annotations

import hashlib
import json
import platform
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from omphys.application.dto.convert import Problem
from omphys.application.dto.migration import CORE_SCOPE
from omphys.application.ports.catalogs import (
    CouplingCatalog,
    PhysicsCatalog,
    TraceableMaterials,
)
from omphys.application.ports.documents import DocumentReader
from omphys.application.ports.progress import NullProgress, ProgressReporter
from omphys.application.ports.provenance import ProvenanceSource
from omphys.application.ports.simulation import (
    BoundaryQuantity,
    BoundarySeries,
    FieldSummary,
    GeometryMesher,
    ManifestWriter,
    MeshedGeometry,
    ModeSummary,
    ProbeSummary,
    PropertyWarning,
    RangeWarning,
    RegionQuantity,
    SimulationError,
    SolverBackend,
    SolveResult,
)
from omphys.application.ports.sweep import TableWriter
from omphys.application.use_cases.geometry_notes import cut_warning
from omphys.application.use_cases.mesh_levels import level_warning
from omphys.application.use_cases.mesh_quality import quality_warning
from omphys.application.use_cases.validate_model import ValidationReport, validate_model
from omphys.domain.coupling import RecordedData
from omphys.domain.materials import ExpressionModel, PrincipalModel, TensorModel
from omphys.domain.model import SimulationModel
from omphys.domain.physics import RIGID, PhysicsSetup, RecordedSpecification
from omphys.domain.results import LineProbe, PointProbe, Probe
from omphys.domain.shared import Quantity, si_symbol
from omphys.domain.sweep import ModelParameter

MANIFEST_NAME = "manifest.json"
STALE_MANIFEST = (
    "manifest.json of the run before could not be renamed: if this run does not end, "
    "that file does not describe the fields beside it"
)
"""Warning of a run that starts beside a manifest it could not set aside."""
RESULTS_FOLDER = "results"
"""Default output: ``results/<model name>`` next to the model file."""


@dataclass(frozen=True, slots=True)
class RunReport:
    """Result of :func:`run_model`.

    Parameters
    ----------
    validation : ValidationReport
        The validation step; when it fails nothing else runs.
    output_dir : Path or None
        Where results were (or would have been) written; ``None`` when the
        model did not validate and no folder was given.
    mesh : MeshedGeometry or None
        The mesh, when meshing succeeded.
    result : SolveResult or None
        The solver output, when solving succeeded.
    problems : tuple of Problem
        Validation, meshing or solving problems.
    manifest : dict
        The run manifest written next to the results.
    """

    validation: ValidationReport
    output_dir: Path | None
    mesh: MeshedGeometry | None = None
    result: SolveResult | None = None
    problems: tuple[Problem, ...] = ()
    manifest: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """Whether the run finished without problems."""
        return self.result is not None and not self.problems


def model_fingerprint(data: Any) -> str:
    """SHA-256 of the parsed model content, independent of comments and key order.

    The ``views`` of its results are left out (ADR 0076): they change nothing in a run, and a
    view kept after a sweep must not make its finished points stale.
    """
    canonical = json.dumps(_solved(data), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def model_content(data: Any) -> Any:
    """Return the model as it is run, as plain JSON values: the file may change after the run.

    It has the parameters resolved, and :func:`model_fingerprint` of it is that of the model.
    """
    return json.loads(json.dumps(_solved(data), default=str))


def _solved(data: Any) -> Any:
    """Return what a run depends on: the model without the ``views`` of its results."""
    if isinstance(data, dict):
        return {k: v for k, v in data.items() if k != "views"}
    return data


def source_fingerprint(data: Any) -> str:
    """SHA-256 of the model as written, without its ``sweep`` block (ADR 0031).

    Every point of a sweep shares it, and it stays the same when only the
    sweep changes, so ``omphys sweep`` can tell a finished point of the same
    model from a stale one.
    """
    if isinstance(data, dict):
        data = {k: v for k, v in data.items() if k != "sweep"}
    return model_fingerprint(data)


def library_entry(model: SimulationModel, materials: TraceableMaterials) -> dict[str, Any]:
    """Manifest entry of the materials taken from a library, by label: id, file and its hash.

    The model's own fingerprint has the id only, not what the file says.
    """
    return {
        str(assignment.label): {
            "library": str(assignment.material.id),
            "file": origin,
            "sha256": materials.sha256(assignment.material.id),
        }
        for assignment in model.materials
        if (origin := materials.origin(assignment.material.id)) is not None
    }


def parameters_entry(parameters: tuple[ModelParameter, ...]) -> dict[str, Any]:
    """Manifest entry of the parameters used: SI ``value`` and ``unit`` by name (ADR 0031)."""
    return {p.name: _value_entry(p.value) for p in parameters}


def _value_entry(value: Quantity) -> dict[str, Any]:
    return {"value": value.si_value, "unit": si_symbol(value.si_unit)}


def _field_entry(summary: FieldSummary) -> dict[str, Any]:
    """Manifest entry of a solved field.

    ``study``, ``step`` and ``files`` (to open, none with ``output.formats: []``) say where it
    comes from; ``time`` (s) only for transient steps.
    """
    entry: dict[str, Any] = {
        **({"study": summary.study, "step": summary.step} if summary.study else {}),
        "physics": summary.physics,
        "name": summary.name,
        "unit": summary.unit,
        "min": summary.minimum,
        "max": summary.maximum,
    }
    if summary.time is not None:
        entry["time"] = summary.time
    if summary.study:
        entry["files"] = [str(f) for f in summary.files]
    return entry


def _boundary_entry(quantity: BoundaryQuantity) -> dict[str, Any]:
    """Manifest entry of a boundary quantity.

    ``time`` (s) only for transient steps; ``from`` and ``to`` only on interfaces;
    ``boundary`` is ``None`` for the boundaries of a user's integral together (ADR 0093).
    """
    entry: dict[str, Any] = {
        "study": quantity.study,
        "step": quantity.step,
        "physics": quantity.physics,
        "name": quantity.name,
        "boundary": quantity.boundary,
        "unit": quantity.unit,
        "value": quantity.value,
    }
    if quantity.time is not None:
        entry["time"] = quantity.time
    if quantity.sides is not None:
        entry["from"], entry["to"] = quantity.sides
    return entry


def _boundary_series_entry(series: BoundarySeries) -> dict[str, Any]:
    """Manifest entry of a boundary quantity at every output instant.

    ``times_s`` are the instants the values hold and ``outputs_s`` the output instants;
    ``intervals_s`` (the steps the flows balance) is left out when there are none.
    """
    entry: dict[str, Any] = {
        "study": series.study,
        "step": series.step,
        "physics": series.physics,
        "name": series.name,
        "boundary": series.boundary,
        "unit": series.unit,
        "file": series.file.name,
        "times_s": list(series.times),
        "outputs_s": list(series.outputs),
        "values": list(series.values),
    }
    if any(length is not None for length in series.intervals):
        entry["intervals_s"] = list(series.intervals)
    if series.sides is not None:
        entry["from"], entry["to"] = series.sides
    return entry


def _region_entry(quantity: RegionQuantity) -> dict[str, Any]:
    """Manifest entry of a region quantity; ``region`` is ``None`` for the total."""
    entry: dict[str, Any] = {
        "study": quantity.study,
        "step": quantity.step,
        "physics": quantity.physics,
        "name": quantity.name,
        "region": quantity.region,
        "unit": quantity.unit,
        "value": quantity.value,
    }
    if quantity.time is not None:
        entry["time"] = quantity.time
    return entry


def _probe_entry(summary: ProbeSummary, probes: dict[str, Probe]) -> dict[str, Any]:
    """Manifest entry of a field on a probe, at the last instant written.

    A point gets its coordinates (m) and ``value``; a line its ends, number of
    points, ``min`` and ``max``. For a vector field, ``components`` names them
    and ``value``, ``min`` and ``max`` are lists, one item per component.
    ``time`` (s) only for transient steps.
    """
    entry: dict[str, Any] = {
        "study": summary.study,
        "step": summary.step,
        "physics": summary.physics,
        "field": summary.field,
        "probe": summary.probe,
        "kind": summary.kind,
        "unit": summary.unit,
    }
    probe = probes.get(summary.probe)
    if isinstance(probe, PointProbe):
        entry["point"] = list(probe.points[0])
    elif isinstance(probe, LineProbe):
        entry["from"], entry["to"] = list(probe.points[0]), list(probe.points[-1])
    if summary.components:
        entry["components"] = [name for name, _, _ in summary.components]
    if summary.kind == "point":
        entry["value"] = (
            [low for _, low, _ in summary.components] if summary.components else summary.minimum
        )
    else:
        entry["points"] = summary.points
        if summary.components:
            entry["min"] = [low for _, low, _ in summary.components]
            entry["max"] = [high for _, _, high in summary.components]
        else:
            entry["min"] = summary.minimum
            entry["max"] = summary.maximum
    if summary.time is not None:
        entry["time"] = summary.time
    if summary.file is not None:
        entry["file"] = str(summary.file)
    return entry


def _mode_entry(mode: ModeSummary) -> dict[str, Any]:
    """Manifest entry of a mode of an eigenvalue step (ADR 0028).

    ``eigenvalue`` in SI with its ``eigenvalue_unit``; an eigenfrequency mode adds
    ``frequency`` (Hz) and ``rigid`` (a zero eigenvalue, a rigid-body motion); a
    decay mode adds ``decay_rate`` (1/s) and ``time_constant`` (s; ``None`` when the
    rate is zero); a buckling mode adds ``load_factor`` (ADR 0051, the factor on the
    previous step's loads, never a load); ``residual`` is the relative residual of
    the pair and ``flag`` is ``rigid``, ``unstable`` (a negative ``omega^2`` under a
    prestress, with ``frequency`` ``None``), ``reversed`` or empty. A natural mode of
    a displacement adds its modal mass (:func:`_modal_mass_entry`), or
    ``modal_mass_note``, the reason why it is not available. A mode of a field carried by a
    flow adds ``eigenvalue_imaginary`` and ``eigenvalue_error`` (1/s) and
    ``oscillation_frequency`` (Hz), with the flags ``oscillating`` and ``sensitive``.
    A damped mode, whose ``eigenvalue`` is ``|lambda|^2``, adds ``lambda`` in 1/s
    (``eigenvalue_real``, ``eigenvalue_imaginary`` and ``eigenvalue_error``),
    ``damped_frequency`` (Hz), ``damping_ratio`` and ``imaginary_file``. What the physics
    reports of the mode is a key each (:func:`_put_quantities`).
    """
    entry: dict[str, Any] = {
        "study": mode.study,
        "step": mode.step,
        "physics": mode.physics,
        "field": mode.field,
        "kind": mode.kind,
        "mode": mode.number,
        "eigenvalue": 0.0 if mode.zero else mode.eigenvalue,
    }
    if mode.kind == "eigenfrequency":
        entry["eigenvalue_unit"] = "1/s^2"
        entry["frequency"] = mode.frequency
        entry["frequency_unit"] = "Hz"
        entry["rigid"] = mode.zero and mode.zero_flag == RIGID
        if mode.root is not None:
            entry["eigenvalue_real"] = mode.root.real
            entry["eigenvalue_imaginary"] = mode.root.imag
            if not mode.proportional:
                entry["eigenvalue_error"] = mode.error
            entry["damped_frequency"] = mode.damped_frequency
            entry["damped_frequency_unit"] = "Hz"
            entry["damping_ratio"] = mode.damping_ratio
    elif mode.kind == "buckling":
        entry["eigenvalue_unit"] = "1"
        entry["load_factor"] = mode.load_factor
    else:
        entry["eigenvalue_unit"] = "1/s"
        entry["decay_rate"] = entry["eigenvalue"]
        entry["time_constant"] = mode.time_constant
        entry["time_constant_unit"] = "s"
        if mode.imaginary is not None:
            entry["eigenvalue_imaginary"] = mode.imaginary
            entry["oscillation_frequency"] = mode.oscillation_frequency
            entry["oscillation_frequency_unit"] = "Hz"
            entry["eigenvalue_error"] = mode.error
    entry["residual"] = mode.residual
    entry["flag"] = mode.flag
    entry.update(_modal_mass_entry(mode))
    if mode.modal_mass_note:
        entry["modal_mass_note"] = mode.modal_mass_note
    if mode.file is not None:
        entry["file"] = str(mode.file)
    if mode.imaginary_file is not None:
        entry["imaginary_file"] = str(mode.imaginary_file)
    _put_quantities(entry, mode)
    return entry


def _put_quantities(entry: dict[str, Any], mode: ModeSummary) -> None:
    """Add the quantities of the physics: ``<name>``, ``<name>_unit``, and their names in a list.

    Raises
    ------
    ValueError
        For a name that the entry already has: a mistake of the module.
    """
    if not mode.quantities:
        return
    for quantity in mode.quantities:
        if quantity.name in entry:
            msg = f"physics {mode.physics}: a mode already has a value named {quantity.name}"
            raise ValueError(msg)
        entry[quantity.name] = quantity.value
        if quantity.unit:
            entry[f"{quantity.name}_unit"] = quantity.unit
    entry["quantities"] = [quantity.name for quantity in mode.quantities]


def _modal_mass_entry(mode: ModeSummary) -> dict[str, Any]:
    """Modal mass of a natural mode (ADR 0051, section 6), flat keys; empty without it.

    ``participation_factor_<d>`` (in ``participation_unit``), ``effective_mass_<d>``
    and ``free_mass_<d>`` per direction ``d``, and ``total_mass`` (in ``mass_unit``).
    """
    modal = mode.modal_mass
    if modal is None:
        return {}
    entry: dict[str, Any] = {}
    for name, values in (
        ("participation_factor", modal.participation),
        ("effective_mass", modal.effective),
        ("free_mass", modal.free),
    ):
        entry.update({f"{name}_{d}": v for d, v in zip(modal.directions, values, strict=True)})
    entry["total_mass"] = modal.total
    entry["mass_unit"] = modal.unit
    entry["participation_unit"] = modal.participation_unit
    return entry


EIGENVALUE_TABLE = "{name}_eigenvalues.csv"
"""File of the eigenvalue table of a run, by model name (ADR 0051, section 6)."""

MODAL_MASS_COLUMNS = (
    *(
        f"{name}_{d}"
        for name in ("participation_factor", "effective_mass", "free_mass")
        for d in ("x", "y", "z")
    ),
    "total_mass",
    "mass_unit",
    "participation_unit",
)
"""Columns of the modal mass, the last ones of the eigenvalue table (natural modes only)."""

EIGENVALUE_COLUMNS = (
    "study",
    "step",
    "physics",
    "field",
    "kind",
    "mode",
    "eigenvalue",
    "eigenvalue_unit",
    "frequency_Hz",
    "decay_rate_1_s",
    "time_constant_s",
    "load_factor",
    "residual",
    "flag",
    *MODAL_MASS_COLUMNS,
)
"""Columns of the eigenvalue table, one row per mode of every eigenvalue step."""

_OSCILLATION_COLUMNS = {
    "eigenvalue_imaginary_1_s": "eigenvalue_imaginary",
    "oscillation_frequency_Hz": "oscillation_frequency",
    "eigenvalue_error_1_s": "eigenvalue_error",
}
"""Last columns of the table of a run with non-symmetric modes, and their manifest keys."""

_DAMPED_COLUMNS = {
    "eigenvalue_real_1_s": "eigenvalue_real",
    "eigenvalue_imaginary_1_s": "eigenvalue_imaginary",
    "eigenvalue_error_1_s": "eigenvalue_error",
    "damped_frequency_Hz": "damped_frequency",
    "damping_ratio": "damping_ratio",
}
"""The same, of a run with damped modes."""


def eigenvalue_columns(modes: tuple[ModeSummary, ...]) -> tuple[str, ...]:
    """Columns of the table: :data:`EIGENVALUE_COLUMNS`, complex eigenvalues, quantities.

    The last ones are what the physics report of their modes, with ``<name>_unit``.
    """
    more: dict[str, str] = {}
    if any(mode.imaginary is not None for mode in modes):
        more |= _OSCILLATION_COLUMNS
    if any(mode.root is not None for mode in modes):
        more |= _DAMPED_COLUMNS
    for quantity in (q for mode in modes for q in mode.quantities):
        more[quantity.name] = quantity.name
        if quantity.unit:
            more[f"{quantity.name}_unit"] = f"{quantity.name}_unit"
    return (*EIGENVALUE_COLUMNS, *more)


def eigenvalue_rows(modes: tuple[ModeSummary, ...]) -> list[list[Any]]:
    """Rows of ``<name>_eigenvalues.csv`` (:func:`eigenvalue_columns`); empty cells as ``""``.

    The values are those of the manifest's ``modes`` list, in SI.
    """
    rows: list[list[Any]] = []
    keys = _OSCILLATION_COLUMNS | _DAMPED_COLUMNS
    more = eigenvalue_columns(modes)[len(EIGENVALUE_COLUMNS) :]
    for mode in modes:
        entry = _mode_entry(mode)
        rows.append(
            [
                mode.study,
                mode.step,
                mode.physics,
                mode.field,
                mode.kind,
                mode.number,
                entry["eigenvalue"],
                entry["eigenvalue_unit"],
                _cell(entry.get("frequency")),
                _cell(entry.get("decay_rate")),
                _cell(entry.get("time_constant")),
                _cell(entry.get("load_factor")),
                mode.residual,
                mode.flag,
                *(_cell(entry.get(name)) for name in MODAL_MASS_COLUMNS),
                *(_cell(entry.get(keys.get(name, name))) for name in more),
            ]
        )
    return rows


def _cell(value: Any) -> Any:
    return "" if value is None else value


def range_left(warning: RangeWarning) -> str:
    """Say what a field did to a table or to the range a value is given for, in one sentence."""
    low, high = (f"{limit:.6g}" for limit in warning.limits)
    span = f"{low} {warning.unit} only" if low == high else f"{low} to {high} {warning.unit}"
    left = (
        f"the table of {warning.property} ({span}); end values held"
        if warning.kind == "extrapolated"
        else f"the range {warning.property} is given for ({span}); its value is used all the same"
    )
    return (
        f"{warning.physics}.{warning.field} {warning.minimum:.6g} to {warning.maximum:.6g} "
        f"{warning.unit} in {warning.owner()} (regions {', '.join(warning.regions)}) left {left}"
    )


def property_below(warning: PropertyWarning) -> str:
    """Say where a property left the values it may have, and what to do."""
    lowest, bound = (f"{v:.6g} {warning.unit}".rstrip() for v in (warning.lowest, warning.bound))
    at = ", ".join(f"{name} = {value:.4g} m" for name, value in warning.point)
    if warning.time is not None:
        at += f" and t = {warning.time:.6g} s"
    since = ""
    if warning.since is not None and warning.since != warning.time:
        since = (
            f"; it is above since t = {warning.since:.6g} s"
            if warning.above
            else f"; it is below since t = {warning.since:.6g} s"
        )
    goes = "rises to" if warning.above else "falls to"
    past = "above its greatest value" if warning.above else "below its least value"
    places = "boundaries" if warning.condition else "regions"
    return (
        f"{warning.physics}.{warning.property} {goes} {lowest} in {warning.owner()} "
        f"({places} {', '.join(warning.regions)}) at {at}, {past}, "
        f"{bound}{since}; there the equations may have several solutions or none, and the result "
        "may not be the one sought; check the expression over the values that its fields take, "
        "and the initial values"
    )


def warning_said(warning: RangeWarning | PropertyWarning) -> str:
    """Return the sentence of a warning of a run."""
    if isinstance(warning, PropertyWarning):
        return property_below(warning)
    return range_left(warning)


def warning_text(warning: RangeWarning | PropertyWarning) -> str:
    """Return :func:`warning_said` with the study and the step (progress events)."""
    return f"{warning_said(warning)} ({warning.study}, step {warning.step})"


BELOW_MINIMUM = "below_minimum"
"""Manifest ``kind`` of a :class:`PropertyWarning`."""

ABOVE_MAXIMUM = "above_maximum"
"""The same of one above the greatest value."""

RANGE_KEYS = {"extrapolated": "range_of_table", "outside_valid_for": "valid_for"}
"""Manifest key of the property's range, by kind of :class:`RangeWarning`."""


def _property_entry(warning: PropertyWarning) -> dict[str, Any]:
    """Manifest entry of a property past the least or the greatest value it may have (ADR 0090)."""
    owner = next(
        {key: name}
        for key, name in (
            ("condition", warning.condition),
            ("source", warning.source),
            ("material", warning.material),
        )
        if name or key == "material"
    )
    bound, reached = (
        ("greatest_allowed", "highest") if warning.above else ("least_allowed", "lowest")
    )
    return {
        "study": warning.study,
        "step": warning.step,
        "physics": warning.physics,
        **owner,
        "property": warning.property,
        "boundaries" if warning.condition else "regions": list(warning.regions),
        "unit": warning.unit,
        "kind": ABOVE_MAXIMUM if warning.above else BELOW_MINIMUM,
        bound: warning.bound,
        reached: warning.lowest,
        "at_m": dict(warning.point),
        **({} if warning.time is None else {"time_s": warning.time, "since_s": warning.since}),
    }


def _warning_entry(warning: RangeWarning | PropertyWarning) -> dict[str, Any]:
    """Manifest entry of a table or validity range left by a solved field.

    A table of a coupling has ``coupling``, its label, in place of ``material``.

    The property's range is ``range_of_table`` (first and last points) or
    ``valid_for``, after ``kind``; ``range_of_field`` is the field's range over
    the material's regions, in the same SI ``unit``.
    """
    if isinstance(warning, PropertyWarning):
        return _property_entry(warning)
    return {
        "study": warning.study,
        "step": warning.step,
        "physics": warning.physics,
        **({"coupling": warning.coupling} if warning.coupling else {"material": warning.material}),
        "property": warning.property,
        "regions": list(warning.regions),
        "field": warning.field,
        "unit": warning.unit,
        "kind": warning.kind,
        RANGE_KEYS.get(warning.kind, "range"): list(warning.limits),
        "range_of_field": [warning.minimum, warning.maximum],
    }


def run_model(
    path: Path,
    output_dir: Path | None,
    *,
    reader: DocumentReader,
    catalog: PhysicsCatalog,
    materials: TraceableMaterials,
    mesher: GeometryMesher,
    solver: SolverBackend,
    manifest_writer: ManifestWriter,
    core_version: str,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    couplings: CouplingCatalog | None = None,
    overrides: Mapping[str, Quantity] | None = None,
    progress: ProgressReporter | None = None,
    table_writer: TableWriter | None = None,
    provenance: ProvenanceSource | None = None,
) -> RunReport:
    """Validate, mesh and solve a model, then write a manifest of the run (RNF-02).

    Parameters
    ----------
    path : Path
        The model file.
    output_dir : Path or None
        Folder for result files and the manifest. ``None``: ``results/<model
        name>`` next to the model file.
    reader, catalog, materials
        As in :func:`validate_model`.
    mesher : GeometryMesher
        Builds and meshes the geometry.
    solver : SolverBackend
        Solves the studies and writes the fields.
    manifest_writer : ManifestWriter
        Writes the run manifest.
    core_version : str
        Version of the core, recorded in the manifest.
    clock : callable, optional
        Source of the run time (tests pass a fixed one).
    couplings : CouplingCatalog, optional
        As in :func:`validate_model`.
    overrides : mapping of str to Quantity, optional
        Values of model parameters that replace the file's (ADR 0031); the
        manifest records the values used under ``parameters``.
    progress : ProgressReporter, optional
        Receives the events of the run (ADR 0036 §5): ``start``, ``validated``,
        ``mesh_start``, ``mesh_end``, the warnings (a poor mesh among them, RF-04),
        the problems as ``error``, and
        ``done`` last, also when an unexpected exception ends the run. The steps,
        time steps and iterations come from the solver backend, which the
        composition root gives the same reporter.
    table_writer : TableWriter, optional
        Writes ``<model name>_eigenvalues.csv`` when the run has eigenvalue
        steps (ADR 0051, section 6); no table without it.
    provenance : ProvenanceSource, optional
        Gives the manifest's ``provenance`` entry (RNF-02): the version of the
        core and of each module that provides a physics or coupling of the
        model, with the commit when installed from a checkout. No entry without it.

    Returns
    -------
    RunReport
        The outcome; ``report.ok`` tells whether it succeeded.
    """
    events = progress if progress is not None else NullProgress()
    events.emit("start", {"file": str(path)})
    try:
        report = _run_model(
            path,
            output_dir,
            reader=reader,
            catalog=catalog,
            materials=materials,
            mesher=mesher,
            solver=solver,
            manifest_writer=manifest_writer,
            core_version=core_version,
            clock=clock,
            couplings=couplings,
            overrides=overrides,
            events=events,
            table_writer=table_writer,
            provenance=provenance,
        )
    except Exception as error:
        events.emit("error", {"message": f"{type(error).__name__}: {error}"})
        events.emit("done", {"ok": False, "output_dir": _text(output_dir), "manifest": None})
        raise
    for problem in report.problems:
        events.emit("error", problem_event(problem))
    manifest = report.output_dir / MANIFEST_NAME if report.ok and report.output_dir else None
    done: dict[str, Any] = {
        "ok": report.ok,
        "output_dir": _text(report.output_dir),
        "manifest": _text(manifest),
    }
    if report.ok:
        done["elapsed"] = report.manifest.get("elapsed_s")
    events.emit("done", done)
    return report


def _text(path: Path | None) -> str | None:
    return None if path is None else str(path)


def problem_event(problem: Problem) -> dict[str, Any]:
    """Fields of an ``error`` or ``warning`` progress event for a problem."""
    entry: dict[str, Any] = {"message": problem.message}
    if problem.location:
        entry["location"] = list(problem.location)
    if problem.line is not None:
        entry["line"] = problem.line
    return entry


def _run_model(
    path: Path,
    output_dir: Path | None,
    *,
    reader: DocumentReader,
    catalog: PhysicsCatalog,
    materials: TraceableMaterials,
    mesher: GeometryMesher,
    solver: SolverBackend,
    manifest_writer: ManifestWriter,
    core_version: str,
    clock: Callable[[], datetime],
    couplings: CouplingCatalog | None,
    overrides: Mapping[str, Quantity] | None,
    events: ProgressReporter,
    table_writer: TableWriter | None = None,
    provenance: ProvenanceSource | None = None,
) -> RunReport:
    """Body of :func:`run_model`; problems go to ``events`` from there."""
    validation = validate_model(path, reader, catalog, materials, couplings, overrides)
    if not validation.ok or validation.model is None or validation.document is None:
        return RunReport(validation, output_dir, problems=validation.problems)
    model = validation.model
    if refused := _unsolved_conditions(model):
        return RunReport(validation, output_dir, problems=refused)
    if output_dir is None:
        output_dir = path.parent / RESULTS_FOLDER / str(model.name)
    events.emit(
        "validated",
        {
            "model": str(model.name),
            "physics": [str(setup.label) for setup in model.physics],
            "studies": [{"name": str(s.name), "steps": len(s.steps)} for s in model.studies],
            "output_dir": str(output_dir),
        },
    )
    for problem in validation.warnings:
        events.emit("warning", problem_event(problem))
    started = clock()
    events.emit("mesh_start", {})
    try:
        mesh = mesher.mesh(model, validation.document.geometry.source, path.parent)
    except SimulationError as error:
        problem = validation.failure(error, "meshing")
        return RunReport(validation, output_dir, problems=(problem,))
    events.emit("mesh_end", {"cells": mesh.cells, "vertices": mesh.vertices})
    if useless := cut_warning(mesh.report):
        events.emit("warning", {"message": useless})
    if limited := level_warning(mesh.report):  # ADR 0075
        events.emit("warning", {"message": limited})
    if poor := quality_warning(mesh.quality):
        events.emit("warning", {"message": poor})
    # From here on the fields of the run before are written over (ADR 0088, addendum)
    if not manifest_writer.set_aside(output_dir / MANIFEST_NAME):
        events.emit("warning", {"message": STALE_MANIFEST})
    try:
        result = solver.solve(model, mesh, output_dir)
    except SimulationError as error:
        problem = validation.failure(error, "solving")
        return RunReport(validation, output_dir, mesh, problems=(problem,))
    finished = clock()
    if result.mesh is not None:  # refined by the solver (ADR 0062)
        mesh = result.mesh
        if poor := quality_warning(mesh.quality):
            events.emit("warning", {"message": poor})
    for warning in result.warnings:
        events.emit("warning", {"message": warning_text(warning)})
    probes = {str(p.name): p for p in model.probes}
    files = [str(p) for p in result.files]
    if result.modes and table_writer is not None:
        table = output_dir / EIGENVALUE_TABLE.format(name=model.name)
        table_writer.write(table, eigenvalue_columns(result.modes), eigenvalue_rows(result.modes))
        files.append(str(table))
    manifest: dict[str, Any] = {
        "omphys_version": core_version,
        **({"provenance": provenance_entry(provenance, model)} if provenance else {}),
        "model": {
            "name": str(model.name),
            "file": str(path),
            "space": model.geometry.space.value,
            "sha256": model_fingerprint(validation.data),
            **(
                {"source_sha256": source_fingerprint(validation.source)}
                if validation.parameters
                else {}
            ),
            **_schema_versions(validation),
            "content": model_content(validation.data),
        },
        **(
            {"parameters": parameters_entry(validation.parameters)}
            if validation.parameters
            else {}
        ),
        "started": started.isoformat(),
        "finished": finished.isoformat(),
        "elapsed_s": round((finished - started).total_seconds(), 3),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "mesh": {
            "cells": mesh.cells,
            "vertices": mesh.vertices,
            **({"quality": dict(mesh.quality)} if mesh.quality else {}),
        },
        "physics": {str(setup.label): _physics_entry(setup) for setup in model.physics},
        **({"library_materials": used} if (used := library_entry(model, materials)) else {}),
        **({"anisotropic_materials": aniso} if (aniso := anisotropic_entry(model)) else {}),
        **({"coupling_data": data} if (data := coupling_data_entry(model)) else {}),
        **({"property_models": laws} if (laws := property_model_entry(model)) else {}),
        **({"geometry": dict(mesh.report)} if mesh.report else {}),
        **({"names": dict(result.names)} if result.names else {}),
        "engine": dict(result.info),
        "fields": [_field_entry(f) for f in result.fields],
        **(
            {"boundary_quantities": [_boundary_entry(q) for q in result.boundary_quantities]}
            if result.boundary_quantities
            else {}
        ),
        **(
            {"boundary_series": [_boundary_series_entry(s) for s in result.boundary_series]}
            if result.boundary_series
            else {}
        ),
        **(
            {"region_quantities": [_region_entry(q) for q in result.region_quantities]}
            if result.region_quantities
            else {}
        ),
        **({"probes": [_probe_entry(s, probes) for s in result.probes]} if result.probes else {}),
        **({"warnings": [_warning_entry(w) for w in result.warnings]} if result.warnings else {}),
        **({"modes": [_mode_entry(m) for m in result.modes]} if result.modes else {}),
        "files": files,
    }
    manifest_writer.write(output_dir / MANIFEST_NAME, manifest)
    return RunReport(validation, output_dir, mesh, result, (), manifest)


def _schema_versions(validation: ValidationReport) -> dict[str, Any]:
    """Return the schema versions of the file and those it was read as (ADR 0056 §3)."""
    versions = {r.scope: {"read": r.read, "used": r.current} for r in validation.migrations}
    document = validation.document
    written = document.schema_version if document is not None else None
    core = versions.pop(CORE_SCOPE, {"read": written, "used": written})
    return {"schema_version": core, **({"schemas": versions} if versions else {})}


def provenance_entry(source: ProvenanceSource, model: SimulationModel) -> dict[str, Any]:
    """Manifest entry ``provenance`` (RNF-02), for the physics and couplings the model uses."""
    physics = sorted({str(setup.interface.name) for setup in model.physics})
    couplings = sorted({str(coupling.interface.name) for coupling in model.couplings})
    if model.co_simulation is None:
        return dict(source.describe(physics, couplings))
    return dict(source.describe(physics, couplings, [model.co_simulation.type]))


def coupling_data_entry(model: SimulationModel) -> dict[str, Any]:
    """Manifest entry of the files the couplings read (ADR 0064), by coupling label.

    Each file with its hash, which the model's own fingerprint does not cover, and what
    its content says of itself.
    """
    return {
        str(coupling.label): {
            "type": str(coupling.interface.name),
            "file": coupling.data.file,
            "sha256": coupling.data.sha256,
            **(
                coupling.data.content.record()
                if isinstance(coupling.data.content, RecordedData)
                else {}
            ),
        }
        for coupling in model.couplings
        if coupling.data is not None
    }


def anisotropic_entry(model: SimulationModel) -> dict[str, Any]:
    """Manifest entry of the anisotropic properties (ADR 0048, section 4), by material label.

    Each tensor property with its regions, as given (the matrix, or the principal
    values and the orientation) and, for constant principal values with a
    constant orientation, the global matrix in SI (``matrix_si``). Empty when
    every property is a scalar.
    """
    entry: dict[str, Any] = {}
    dimension = model.geometry.space.dimension
    for assignment in model.materials:
        for prop in assignment.material.properties:
            model_ = prop.model
            if not isinstance(model_, TensorModel | PrincipalModel):
                continue
            item: dict[str, Any] = {
                "regions": [str(r) for r in assignment.regions],
                **model_.describe(),
            }
            if isinstance(model_, PrincipalModel) and model_.is_constant and dimension > 1:
                item["matrix_si"] = [list(row) for row in model_.matrix(dimension)]
            entry.setdefault(str(assignment.label), {})[str(prop.name)] = item
    return entry


def property_model_entry(model: SimulationModel) -> dict[str, Any]:
    """Manifest entry of the properties given by a law (ADR 0068), by material label.

    The law, what the model gave it and the expression it became. Empty when there is none.
    """
    entry: dict[str, Any] = {}
    for assignment in model.materials:
        for prop in assignment.material.properties:
            if isinstance(prop.model, ExpressionModel) and prop.model.law is not None:
                entry.setdefault(str(assignment.label), {})[str(prop.name)] = {
                    "model": str(prop.model.law.law),
                    "parameters": dict(prop.model.law.given),
                    "expression": prop.model.expression.text,
                }
    return entry


def _physics_entry(setup: PhysicsSetup) -> dict[str, Any]:
    """Type, degree, options (ADR 0034), parameters (ADR 0027), configured equation (ADR 0026)."""
    entry: dict[str, Any] = {
        "type": str(setup.interface.name),
        "discretization": {"degree": setup.discretization.degree},
    }
    if setup.discretization.quadrature_degree is not None:
        entry["discretization"]["quadrature_degree"] = setup.discretization.quadrature_degree
    if setup.interface.options:  # the default where the model gives none
        entry["options"] = setup.options_used
    parameters = {  # in SI, the default where the model gives none (ADR 0027 section 2)
        str(spec.name): value
        for spec in setup.interface.parameters
        if (value := setup.parameter(spec.name)) is not None
    }
    if parameters:
        entry["parameters"] = {
            name: _value_entry(value)
            if isinstance(value, Quantity)
            else {"expression": str(value)}
            for name, value in parameters.items()
        }
    if setup.bodies:  # ADR 0049
        entry["bodies"] = {str(b.name): [str(r) for r in b.regions] for b in setup.bodies}
    if isinstance(setup.specification, RecordedSpecification):
        entry["equation"] = setup.specification.record(setup)
    return entry


def _unsolved_conditions(model: SimulationModel) -> tuple[Problem, ...]:
    """Refuse conditions that are validated but cannot be solved yet (``unsolved``).

    A physics may publish a condition type before its solver exists, so that
    ``omphys validate`` checks models that use it (e.g. surface-to-surface
    radiation, ADR 0022 PR 3); ``omphys run`` stops before meshing, with the
    reason the type gives.
    """
    problems = []
    for setup in model.physics:
        reported = set()
        for index, condition in enumerate(setup.boundary_conditions):
            reason = setup.interface.boundary_condition_type(condition.type).unsolved
            if reason and condition.type not in reported:  # once per type, at the first
                reported.add(condition.type)
                problems.append(
                    Problem(
                        f"physics {setup.label}: boundary condition {condition.type} cannot "
                        f"be solved yet: {reason}",
                        ("physics", str(setup.label), "boundary_conditions", index),
                    )
                )
    return tuple(problems)
