"""Use case: measure the quality of a model's mesh without solving it (RF-04).

Also the texts of a quality report, shared by ``omphys run``, ``omphys mesh``
and ``omphys report``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from omphys.application.dto.convert import Problem
from omphys.application.ports.catalogs import CouplingCatalog, MaterialRepository, PhysicsCatalog
from omphys.application.ports.documents import DocumentReader
from omphys.application.ports.simulation import MeshQualityInspector, SimulationError
from omphys.application.use_cases.validate_model import ValidationReport, validate_model
from omphys.domain.shared import Quantity


@dataclass(frozen=True, slots=True)
class MeshQualityReport:
    """Result of :func:`inspect_mesh`.

    Parameters
    ----------
    validation : ValidationReport
        The validation step; when it fails nothing else runs.
    quality : mapping, optional
        The quality report (as ``MeshedGeometry.quality``); empty for a 1D mesh.
    problems : tuple of Problem, optional
        Validation or meshing problems.
    """

    validation: ValidationReport
    quality: Mapping[str, Any] = field(default_factory=dict)
    problems: tuple[Problem, ...] = ()

    @property
    def ok(self) -> bool:
        """Whether the mesh was built and measured."""
        return self.validation.ok and not self.problems


def inspect_mesh(
    path: Path,
    *,
    reader: DocumentReader,
    catalog: PhysicsCatalog,
    materials: MaterialRepository,
    inspector: MeshQualityInspector,
    couplings: CouplingCatalog | None = None,
    overrides: Mapping[str, Quantity] | None = None,
) -> MeshQualityReport:
    """Validate a model, mesh its geometry as a run does and measure the cells (RF-04).

    Parameters
    ----------
    path : Path
        The model file.
    reader, catalog, materials, couplings, overrides
        As in :func:`~omphys.application.use_cases.validate_model.validate_model`.
    inspector : MeshQualityInspector
        Meshes and measures.
    """
    validation = validate_model(path, reader, catalog, materials, couplings, overrides)
    if not validation.ok or validation.model is None or validation.document is None:
        return MeshQualityReport(validation, problems=validation.problems)
    source = validation.document.geometry.source
    try:
        quality = inspector.quality(validation.model, source, path.parent)
    except SimulationError as error:
        return MeshQualityReport(validation, problems=(validation.failure(error, "meshing"),))
    return MeshQualityReport(validation, quality)


def _stats(entry: Mapping[str, Any]) -> str:
    return (
        f"min {entry['min']:.3g}, p1 {entry['p1']:.3g}, p5 {entry['p5']:.3g}, "
        f"median {entry['p50']:.3g}, mean {entry['mean']:.3g}"
    )


def quality_summary(quality: Mapping[str, Any]) -> str | None:
    """One line: ``mesh quality: SICN min ..., gamma min ...; n cell(s) below 0.1``."""
    if "error" in quality:
        return str(quality["error"])
    if "sicn" not in quality:
        return None
    return (
        f"mesh quality: SICN min {quality['sicn']['min']:.3g}, mean "
        f"{quality['sicn']['mean']:.3g}; gamma min {quality['gamma']['min']:.3g}, mean "
        f"{quality['gamma']['mean']:.3g}; {quality['below_threshold']} of "
        f"{quality['elements']} cell(s) with SICN below {quality['threshold']:g}"
    )


def quality_warning(quality: Mapping[str, Any]) -> str | None:
    """Return the warning of a mesh with poor or inverted cells; ``None`` when there are none."""
    below = int(quality.get("below_threshold", 0))
    if not below:
        return None
    worst = quality.get("worst", [{}])[0]
    where = ", ".join(f"{c:.4g}" for c in worst.get("centroid", ()))
    inverted = int(quality.get("inverted", 0))
    text = (
        f"poor mesh: {below} of {quality['elements']} cell(s) with SICN below "
        f"{quality['threshold']:g}"
    )
    if inverted:
        text += f" ({inverted} inverted)"
    advice = "refine or repair the geometry there"
    if quality.get("optimized") is False:
        advice = f"set mesh.optimize: true, or {advice}"
    return (
        f"{text}; worst {worst.get('sicn', 0.0):.3g} in region {worst.get('region', '?')} "
        f"at ({where}) m; {advice}"
    )


def quality_lines(quality: Mapping[str, Any]) -> list[str]:
    """Lines of a full quality report: overall, per region and the worst cells."""
    summary = quality_summary(quality)
    if summary is None or "sicn" not in quality:
        return [summary] if summary else []
    lines = [summary, f"SICN:  {_stats(quality['sicn'])}"]
    lines.append(f"gamma: {_stats(quality['gamma'])}")
    for name, entry in quality.get("regions", {}).items():
        lines.append(
            f"region {name}: {entry['elements']} cell(s), SICN {_stats(entry['sicn'])}; "
            f"{entry['below_threshold']} below {quality['threshold']:g}"
        )
    for cell in quality.get("worst", ()):
        where = ", ".join(f"{c:.4g}" for c in cell["centroid"])
        lines.append(
            f"worst: cell {cell['element']} in {cell['region']}, SICN {cell['sicn']:.3g}, "
            f"gamma {cell['gamma']:.3g}, at ({where}) m"
        )
    if warning := quality_warning(quality):
        lines.append(f"warning: {warning}")
    return lines
