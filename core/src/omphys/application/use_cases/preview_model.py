"""Use case: validate a model and tessellate its geometry with the solver's names (ADR 0036 §6)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from omphys.application.dto.convert import Problem
from omphys.application.ports.catalogs import CouplingCatalog, MaterialRepository, PhysicsCatalog
from omphys.application.ports.documents import DocumentError, DocumentReader
from omphys.application.ports.preview import GeometryPreview, GeometryPreviewer, PreviewWriter
from omphys.application.ports.simulation import SimulationError
from omphys.application.use_cases.validate_model import (
    ValidationReport,
    validate_geometry,
    validate_model,
)
from omphys.domain.shared import Quantity


@dataclass(frozen=True, slots=True)
class PreviewReport:
    """Result of :func:`preview_model`.

    Parameters
    ----------
    validation : ValidationReport
        The validation step; when it fails nothing else runs.
    preview : GeometryPreview or None, optional
        The tessellation, when the geometry could be built.
    output : Path or None, optional
        The file written, if one was asked for and written.
    problems : tuple of Problem, optional
        Validation, geometry or writing problems.
    """

    validation: ValidationReport
    preview: GeometryPreview | None = None
    output: Path | None = None
    problems: tuple[Problem, ...] = ()

    @property
    def ok(self) -> bool:
        """Whether the preview was built (and written, if asked) without problems."""
        return self.preview is not None and not self.problems


def preview_model(
    path: Path,
    output: Path | None,
    *,
    reader: DocumentReader,
    catalog: PhysicsCatalog,
    materials: MaterialRepository,
    previewer: GeometryPreviewer,
    writer: PreviewWriter | None = None,
    couplings: CouplingCatalog | None = None,
    overrides: Mapping[str, Quantity] | None = None,
    geometry_only: bool = False,
    full_mesh: bool = False,
) -> PreviewReport:
    """Validate a model, build its geometry with the solver's names and optionally write it.

    Parameters
    ----------
    path : Path
        The model file.
    output : Path or None
        File for the tessellation (needs ``writer``); ``None`` writes nothing.
    reader, catalog, materials, couplings, overrides
        As in :func:`~omphys.application.use_cases.validate_model.validate_model`.
    previewer : GeometryPreviewer
        Builds the named tessellation.
    writer : PreviewWriter, optional
        Writes it to ``output``.
    geometry_only : bool, optional
        Check and build only ``geometry`` and ``mesh`` (with ``parameters``), so that
        a model whose materials, physics or studies are missing or wrong is previewed
        (ADR 0036, addendum of 2026-12-13); its periodic constraints are not applied.
    full_mesh : bool, optional
        Give the cells that a run would have, with their number and quality (ADR 0075).

    Returns
    -------
    PreviewReport
        The outcome; ``report.ok`` tells whether it succeeded.
    """
    if geometry_only:
        try:
            document = reader.read(path)
        except DocumentError as error:
            problem = Problem(
                error.message, error.location, error.line, str(path), column=error.column
            )
            failed = ValidationReport(str(path), None, (problem,))
            return PreviewReport(failed, problems=failed.problems)
        validation, part = validate_geometry(document, overrides)
        source = part.geometry.source if part is not None else None
    else:
        validation = validate_model(path, reader, catalog, materials, couplings, overrides)
        source = validation.document.geometry.source if validation.document else None
    if not validation.ok or validation.model is None:
        return PreviewReport(validation, problems=validation.problems)
    try:
        preview = previewer.preview(validation.model, source, path.parent, full_mesh=full_mesh)
    except SimulationError as error:
        return PreviewReport(validation, problems=(validation.failure(error, "geometry"),))
    if output is None:
        return PreviewReport(validation, preview)
    if writer is None:
        problem = Problem(f"no writer for the preview file {output}")
        return PreviewReport(validation, preview, problems=(problem,))
    try:
        writer.write(preview, output)
    except OSError as error:
        problem = Problem(f"writing {output}: {error}")
        return PreviewReport(validation, preview, problems=(problem,))
    return PreviewReport(validation, preview, output)
