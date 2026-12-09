"""Use case: validate a model, mesh it, solve it and record the run."""

from __future__ import annotations

import hashlib
import json
import platform
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from omphys.application.dto.convert import Problem
from omphys.application.ports.catalogs import MaterialRepository, PhysicsCatalog
from omphys.application.ports.documents import DocumentReader
from omphys.application.ports.simulation import (
    BoundaryQuantity,
    FieldSummary,
    GeometryMesher,
    ManifestWriter,
    MeshedGeometry,
    ProbeSummary,
    RangeWarning,
    SimulationError,
    SolverBackend,
    SolveResult,
)
from omphys.application.use_cases.validate_model import ValidationReport, validate_model
from omphys.domain.model import SimulationModel
from omphys.domain.physics import BoundaryConditionKind
from omphys.domain.results import LineProbe, PointProbe, Probe
from omphys.domain.study import Transient

MANIFEST_NAME = "manifest.json"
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
    """SHA-256 of the parsed model content, independent of comments and key order."""
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _field_entry(summary: FieldSummary) -> dict[str, Any]:
    """Manifest entry of a solved field; ``time`` (s) only for transient steps."""
    entry: dict[str, Any] = {
        "physics": summary.physics,
        "name": summary.name,
        "unit": summary.unit,
        "min": summary.minimum,
        "max": summary.maximum,
    }
    if summary.time is not None:
        entry["time"] = summary.time
    return entry


def _boundary_entry(quantity: BoundaryQuantity) -> dict[str, Any]:
    """Manifest entry of a boundary quantity.

    ``time`` (s) only for transient steps; ``from`` and ``to`` only on interfaces.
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


def _probe_entry(summary: ProbeSummary, probes: dict[str, Probe]) -> dict[str, Any]:
    """Manifest entry of a field on a probe, at the last instant written.

    A point gets its coordinates (m) and ``value``; a line its ends, number of
    points, ``min`` and ``max``. ``time`` (s) only for transient steps.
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
    if summary.kind == "point":
        entry["value"] = summary.minimum
    else:
        entry["points"] = summary.points
        entry["min"] = summary.minimum
        entry["max"] = summary.maximum
    if summary.time is not None:
        entry["time"] = summary.time
    if summary.file is not None:
        entry["file"] = str(summary.file)
    return entry


RANGE_KEYS = {"extrapolated": "range_of_table", "outside_valid_for": "valid_for"}
"""Manifest key of the property's range, by kind of :class:`RangeWarning`."""


def _warning_entry(warning: RangeWarning) -> dict[str, Any]:
    """Manifest entry of a material table or validity range left by a solved field.

    The property's range is ``range_of_table`` (first and last points) or
    ``valid_for``, after ``kind``; ``range_of_field`` is the field's range over
    the material's regions, in the same SI ``unit``.
    """
    return {
        "study": warning.study,
        "step": warning.step,
        "physics": warning.physics,
        "material": warning.material,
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
    materials: MaterialRepository,
    mesher: GeometryMesher,
    solver: SolverBackend,
    manifest_writer: ManifestWriter,
    core_version: str,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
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

    Returns
    -------
    RunReport
        The outcome; ``report.ok`` tells whether it succeeded.
    """
    validation = validate_model(path, reader, catalog, materials)
    if not validation.ok or validation.model is None or validation.document is None:
        return RunReport(validation, output_dir, problems=validation.problems)
    model = validation.model
    if refused := _unsolved_conditions(model) or _contact_conditions(model):
        return RunReport(validation, output_dir, problems=refused)
    if output_dir is None:
        output_dir = path.parent / RESULTS_FOLDER / str(model.name)
    started = clock()
    try:
        mesh = mesher.mesh(model, validation.document.geometry.source, path.parent)
    except SimulationError as error:
        return RunReport(validation, output_dir, problems=(Problem(f"meshing: {error}"),))
    try:
        result = solver.solve(model, mesh, output_dir)
    except SimulationError as error:
        problem = Problem(f"solving: {error}")
        return RunReport(validation, output_dir, mesh, problems=(problem,))
    finished = clock()
    probes = {str(p.name): p for p in model.probes}
    manifest: dict[str, Any] = {
        "omphys_version": core_version,
        "model": {
            "name": str(model.name),
            "file": str(path),
            "sha256": model_fingerprint(validation.data),
        },
        "started": started.isoformat(),
        "finished": finished.isoformat(),
        "elapsed_s": round((finished - started).total_seconds(), 3),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "mesh": {"cells": mesh.cells, "vertices": mesh.vertices},
        "physics": {
            str(setup.label): {
                "type": str(setup.interface.name),
                "discretization": {"degree": setup.discretization.degree},
            }
            for setup in model.physics
        },
        **({"geometry": dict(mesh.report)} if mesh.report else {}),
        "engine": dict(result.info),
        "fields": [_field_entry(f) for f in result.fields],
        **(
            {"boundary_quantities": [_boundary_entry(q) for q in result.boundary_quantities]}
            if result.boundary_quantities
            else {}
        ),
        **({"probes": [_probe_entry(s, probes) for s in result.probes]} if result.probes else {}),
        **({"warnings": [_warning_entry(w) for w in result.warnings]} if result.warnings else {}),
        "files": [str(p) for p in result.files],
    }
    manifest_writer.write(output_dir / MANIFEST_NAME, manifest)
    return RunReport(validation, output_dir, mesh, result, (), manifest)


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


def _contact_conditions(model: SimulationModel) -> tuple[Problem, ...]:
    """Refuse conditions that break the field on an interface in transient steps (ADR 0020).

    A contact resistance is solved with one field per continuity group
    (sub-meshes and a block system, ADR 0020 PR 6) in stationary steps; the
    time scheme and Newton's method on blocks come with PR 7, so a physics
    with such a condition may not be solved by a transient step yet.
    """
    problems = []
    for setup in model.physics:
        transient = [
            str(study.name)
            for study in model.studies
            for step in study.steps
            if isinstance(step, Transient) and (not step.physics or setup.label in step.physics)
        ]
        if not transient:
            continue
        for index, condition in enumerate(setup.boundary_conditions):
            kind = setup.interface.boundary_condition_type(condition.type).kind
            if kind is BoundaryConditionKind.CONTACT:
                problems.append(
                    Problem(
                        f"physics {setup.label}: boundary condition {condition.type} breaks the "
                        f"field on an interface, which is solved in stationary steps only for "
                        f"now; study {transient[0]} solves it in a transient step (ADR 0020)",
                        ("physics", str(setup.label), "boundary_conditions", index),
                    )
                )
    return tuple(problems)
