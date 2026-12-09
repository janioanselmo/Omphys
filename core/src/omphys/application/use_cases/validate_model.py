"""Use case: read a model file and check it completely, without solving anything."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from omphys.application.dto.convert import Problem, to_model, to_verification
from omphys.application.dto.schema import ModelDoc
from omphys.application.ports.catalogs import (
    CouplingCatalog,
    MaterialRepository,
    PhysicsCatalog,
)
from omphys.application.ports.documents import DocumentError, DocumentReader, SourceDocument
from omphys.domain.model import SimulationModel
from omphys.domain.verification import ManufacturedSolution


@dataclass(frozen=True, slots=True)
class ValidationReport:
    """Result of :func:`validate_model`.

    Parameters
    ----------
    origin : str
        The model file.
    model : SimulationModel or None
        The validated model; ``None`` when there are problems.
    problems : tuple of Problem
        Every problem found, each with file, line and field when known.
    document : ModelDoc or None, optional
        The shape-checked document, when it could be read.
    data : Any, optional
        The raw parsed content, when it could be read.
    warnings : tuple of Problem, optional
        Legal but suspicious values (ADR 0015, e.g. ``temperature + 5[degC]``);
        they do not make the model invalid.
    notes : tuple of Problem, optional
        Summary lines from the physics' rules (e.g. each radiation enclosure
        with its surfaces, closed or open, ADR 0022), located like problems.
    verification : ManufacturedSolution or None, optional
        The model's ``verification:`` block, for ``omphys verify`` (ADR 0026).
    """

    origin: str
    model: SimulationModel | None
    problems: tuple[Problem, ...]
    document: ModelDoc | None = None
    data: Any = None
    warnings: tuple[Problem, ...] = ()
    notes: tuple[Problem, ...] = ()
    verification: ManufacturedSolution | None = None

    @property
    def ok(self) -> bool:
        """Whether the model is valid."""
        return self.model is not None and not self.problems


def schema_problems(error: ValidationError, document: SourceDocument) -> tuple[Problem, ...]:
    """Turn Pydantic errors into problems located in the document."""
    problems = []
    for item in error.errors():
        location = tuple(part for part in item["loc"] if isinstance(part, str | int))
        # Pydantic adds the union member name (e.g. 'transient') to the location; drop it.
        location = tuple(p for p in location if p not in {"stationary", "transient"})
        problems.append(
            Problem(item["msg"], location, document.line_of(location), document.origin)
        )
    return tuple(problems)


def validate_model(
    path: Path,
    reader: DocumentReader,
    catalog: PhysicsCatalog,
    materials: MaterialRepository,
    couplings: CouplingCatalog | None = None,
) -> ValidationReport:
    """Read a model file, check its shape, convert it and check the whole model.

    Parameters
    ----------
    path : Path
        The model file.
    reader : DocumentReader
        Reads and parses the file (YAML in practice).
    catalog : PhysicsCatalog
        Installed physics interfaces.
    materials : MaterialRepository
        Material library for ``library:`` references.
    couplings : CouplingCatalog, optional
        Installed coupling interfaces (ADR 0018); none when omitted.

    Returns
    -------
    ValidationReport
        The model, or every problem found.
    """
    origin = str(path)
    try:
        document = reader.read(path)
    except DocumentError as error:
        return ValidationReport(origin, None, (Problem(error.message, (), error.line, origin),))
    try:
        doc = ModelDoc.model_validate(document.data)
    except ValidationError as error:
        return ValidationReport(origin, None, schema_problems(error, document))
    warnings: list[Problem] = []
    notes: list[Problem] = []
    model, problems = to_model(doc, catalog, materials, warnings, notes, couplings)
    verification = None
    if model is not None and doc.verification is not None:
        verification, wrong = to_verification(doc.verification, model)
        problems = (*problems, *wrong)

    def locate(problem: Problem) -> Problem:
        line = document.line_of(problem.location) if problem.location else None
        return replace(problem, line=line, origin=origin)

    located = tuple(locate(p) for p in problems)
    return ValidationReport(
        origin,
        model,
        located,
        doc,
        document.data,
        tuple(locate(w) for w in warnings),
        tuple(locate(n) for n in notes),
        verification,
    )
