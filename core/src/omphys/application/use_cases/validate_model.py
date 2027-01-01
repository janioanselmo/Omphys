"""Use case: read a model file and check it completely, without solving anything."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from omphys.application.dto.convert import Problem, to_geometry_model, to_model, to_verification
from omphys.application.dto.keys import described_errors, in_document
from omphys.application.dto.migration import MigrationResult
from omphys.application.dto.parameters import PARAMETERS_KEY, Resolution, resolve_parameters
from omphys.application.dto.schema import (
    GEOMETRY_ONLY_KEYS,
    GeometryOnlyDoc,
    ModelDoc,
)
from omphys.application.ports.catalogs import (
    CouplingCatalog,
    MaterialRepository,
    PhysicsCatalog,
)
from omphys.application.ports.documents import (
    DocumentError,
    DocumentParser,
    DocumentReader,
    Location,
    SourceDocument,
    dotted,
)
from omphys.application.ports.simulation import SimulationError
from omphys.application.use_cases.migrating_reader import migration_warnings
from omphys.application.use_cases.sweep_results import idle_results
from omphys.domain.model import SimulationModel
from omphys.domain.shared import Quantity, angular_frequency_message
from omphys.domain.sweep import ModelParameter, Sweep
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
        The parsed content with the parameters resolved (ADR 0031), when it
        could be read; the content as read when the parameters have problems.
    warnings : tuple of Problem, optional
        Legal but suspicious values (ADR 0015, e.g. ``temperature + 5[degC]``);
        they do not make the model invalid.
    notes : tuple of Problem, optional
        Summary lines from the physics' rules (e.g. each radiation enclosure
        with its surfaces, closed or open, ADR 0022), located like problems.
    verification : ManufacturedSolution or None, optional
        The model's ``verification:`` block, for ``omphys verify`` (ADR 0026).
    parameters : tuple of ModelParameter, optional
        The model's parameters with the values used, overrides applied (ADR 0031).
    sweep : Sweep or None, optional
        The model's ``sweep:`` block, for ``omphys sweep`` (ADR 0031).
    source : Any, optional
        The parsed content as read, before the parameters were resolved.
    lines : Mapping of Location to int, optional
        1-based line of each value of the file, to locate what goes wrong
        after the validation (:meth:`failure`).
    migrations : tuple of MigrationResult, optional
        Schema versions of the file and those it was read as (ADR 0056); each
        migration also adds a warning.
    """

    origin: str
    model: SimulationModel | None
    problems: tuple[Problem, ...]
    document: ModelDoc | None = None
    data: Any = None
    warnings: tuple[Problem, ...] = ()
    notes: tuple[Problem, ...] = ()
    verification: ManufacturedSolution | None = None
    parameters: tuple[ModelParameter, ...] = ()
    sweep: Sweep | None = None
    source: Any = None
    lines: Mapping[Location, int] = field(default_factory=dict)
    migrations: tuple[MigrationResult, ...] = ()

    @property
    def ok(self) -> bool:
        """Whether the model is valid."""
        return self.model is not None and not self.problems

    def failure(self, error: SimulationError, phase: str, *, always: bool = False) -> Problem:
        """Turn an error met while using the valid model into a problem.

        Parameters
        ----------
        error : SimulationError
            What an adapter raised.
        phase : str
            What was being done (``meshing``); it starts the message of an
            error without a location, which would otherwise not say where it
            comes from.
        always : bool, optional
            Start the message with ``phase`` in every case, when it says more
            than the location does (the mesh of a convergence study).

        Returns
        -------
        Problem
            Located in the file, with the line of the value at fault, as the
            problems of the validation, when the error knows its location.
        """
        message = str(error)
        if not error.location:
            return Problem(f"{phase}: {message}")
        message = message.removeprefix(f"{dotted(error.location)}: ")  # the problem shows it
        line = SourceDocument(self.source, self.origin, self.lines).line_of(error.location)
        if always:
            message = f"{phase}: {message}"
        return Problem(message, error.location, line, self.origin)


def schema_problems(error: ValidationError, document: SourceDocument) -> tuple[Problem, ...]:
    """Turn Pydantic errors into problems located in the document.

    An unknown key (``materails:``) also gets the close keys of its block
    (``did you mean materials?``) and, for a small block, all of them (RNF-11);
    one mistake gives one problem (:func:`~omphys.application.dto.keys.described_errors`).
    """
    found: dict[Location, list[str]] = {}
    for raw, message in described_errors(error.errors(), data=document.data):
        location = in_document(raw, document.data)
        if message not in found.setdefault(location, []):
            found[location].append(message)
    return tuple(
        Problem(message, location, document.line_of(location), document.origin)
        for location, messages in found.items()
        for message in ([VALUE_EXPECTED] if set(messages) == VALUE_KINDS else messages)
    )


VALUE_KINDS = {
    "Input should be a valid string",
    "Input should be a valid integer",
    "Input should be a valid number",
}
"""What Pydantic says of a list or a block where a value with its unit goes, one for each kind."""
VALUE_EXPECTED = "expected a value with its unit, such as 5 mm, or a number"


def validate_model(
    path: Path,
    reader: DocumentReader,
    catalog: PhysicsCatalog,
    materials: MaterialRepository,
    couplings: CouplingCatalog | None = None,
    overrides: Mapping[str, Quantity] | None = None,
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
    overrides : mapping of str to Quantity, optional
        Values that replace those of the model's ``parameters`` (a sweep
        point or ``--set``, ADR 0031).

    Returns
    -------
    ValidationReport
        The model, or every problem found.
    """
    origin = str(path)
    try:
        document = reader.read(path)
    except DocumentError as error:
        return ValidationReport(origin, None, (_document_problem(error, origin),))
    return validate_document(document, catalog, materials, couplings, overrides)


def validate_text(
    text: str,
    origin: str,
    parser: DocumentParser,
    catalog: PhysicsCatalog,
    materials: MaterialRepository,
    couplings: CouplingCatalog | None = None,
    overrides: Mapping[str, Quantity] | None = None,
) -> ValidationReport:
    """Check a model given as text, such as an editor's buffer, without a file (ADR 0036).

    Parameters
    ----------
    text : str
        The model (YAML in practice).
    origin : str
        Name of the document in the problems (e.g. the file being edited).
    parser : DocumentParser
        Parses the text.
    catalog, materials, couplings, overrides
        As in :func:`validate_model`; the material library is resolved by the
        caller (from the folder the text belongs to).

    Returns
    -------
    ValidationReport
        The model, or every problem found, located as in :func:`validate_model`.
    """
    try:
        document = parser.parse(text, origin)
    except DocumentError as error:
        return ValidationReport(origin, None, (_document_problem(error, origin),))
    return validate_document(document, catalog, materials, couplings, overrides)


def _document_problem(error: DocumentError, origin: str) -> Problem:
    """Locate a document that cannot be parsed: line, column, and its key when known."""
    return Problem(error.message, error.location, error.line, origin, column=error.column)


def _with_migrations(report: ValidationReport, document: SourceDocument) -> ValidationReport:
    """Add the schema versions of the document, and a warning for each one migrated."""
    if not document.migrations:
        return report
    return replace(
        report,
        warnings=(*migration_warnings(document), *report.warnings),
        migrations=document.migrations,
    )


def validate_document(
    document: SourceDocument,
    catalog: PhysicsCatalog,
    materials: MaterialRepository,
    couplings: CouplingCatalog | None = None,
    overrides: Mapping[str, Quantity] | None = None,
) -> ValidationReport:
    """Check a parsed model document: its shape, its conversion and the whole model.

    Every problem carries the document's origin and, unless it concerns the
    model as a whole, the location of the value at fault and its line (of the
    closest located parent when the key is absent from the document, e.g. a
    property a library material lacks).

    Parameters
    ----------
    document : SourceDocument
        The parsed model and the line of each value.
    catalog, materials, couplings, overrides
        As in :func:`validate_model`.

    Returns
    -------
    ValidationReport
        The model, or every problem found.
    """
    report = _validate_document(document, catalog, materials, couplings, overrides)
    return _with_migrations(report, document)


def _validate_document(
    document: SourceDocument,
    catalog: PhysicsCatalog,
    materials: MaterialRepository,
    couplings: CouplingCatalog | None,
    overrides: Mapping[str, Quantity] | None,
) -> ValidationReport:
    origin = document.origin
    resolution = resolve_parameters(document.data, overrides)
    if resolution.problems:
        located_problems = tuple(
            replace(p, line=document.line_of(p.location), origin=origin)
            for p in resolution.problems
        )
        return ValidationReport(origin, None, located_problems, data=document.data)
    try:
        doc = ModelDoc.model_validate(resolution.data)
    except ValidationError as error:
        return ValidationReport(origin, None, schema_problems(error, document))
    warnings: list[Problem] = []
    notes: list[Problem] = []
    model, problems = to_model(doc, catalog, materials, warnings, notes, couplings)
    verification = None
    if model is not None and doc.verification is not None:
        verification, wrong = to_verification(doc.verification, model)
        problems = (*problems, *wrong)
    if model is not None:
        problems = (
            *problems,
            *_shadowed_fields(model, resolution.parameters),
            *_angular_frequencies(model, resolution),
        )
        if resolution.sweep is not None:
            warnings.extend(idle_results(model, resolution.sweep))

    def locate(problem: Problem) -> Problem:
        line = document.line_of(problem.location) if problem.location else None
        return replace(problem, line=line, origin=origin)

    located = tuple(locate(p) for p in problems)
    return ValidationReport(
        origin,
        model,
        located,
        doc,
        resolution.data,
        tuple(locate(w) for w in warnings),
        tuple(locate(n) for n in notes),
        verification,
        resolution.parameters,
        resolution.sweep,
        document.data,
        document.lines,
    )


def validate_geometry(
    document: SourceDocument, overrides: Mapping[str, Quantity] | None = None
) -> tuple[ValidationReport, GeometryOnlyDoc | None]:
    """Check only the geometry part of a parsed model: for a geometry-only preview (ADR 0036).

    The blocks of :data:`~omphys.application.dto.schema.GEOMETRY_ONLY_KEYS`
    (``parameters``, ``geometry``, ``mesh``...) are resolved and checked as in
    :func:`validate_document`, with the same locations and lines; the materials,
    physics, studies and the rest are not read, so they may be missing or wrong.

    Parameters
    ----------
    document : SourceDocument
        The parsed model and the line of each value.
    overrides : mapping of str to Quantity, optional
        As in :func:`validate_model`.

    Returns
    -------
    tuple
        The report (its ``model`` is :meth:`SimulationModel.geometry_only`, never a
        model to solve; ``document`` is ``None``) and the checked geometry part, or
        ``None`` when it has problems.
    """
    report, doc = _validate_geometry(document, overrides)
    return _with_migrations(report, document), doc


def _validate_geometry(
    document: SourceDocument, overrides: Mapping[str, Quantity] | None
) -> tuple[ValidationReport, GeometryOnlyDoc | None]:
    origin = document.origin

    def locate(problem: Problem) -> Problem:
        line = document.line_of(problem.location) if problem.location else None
        return replace(problem, line=line, origin=origin)

    data = document.data
    if not isinstance(data, dict):
        problem = Problem("expected a mapping (a model file)", ())
        return ValidationReport(origin, None, (locate(problem),), data=data), None
    part = {key: value for key, value in data.items() if key in GEOMETRY_ONLY_KEYS}
    resolution = resolve_parameters(part, overrides)
    if resolution.problems:
        located = tuple(locate(p) for p in resolution.problems)
        return ValidationReport(origin, None, located, data=data), None
    try:
        doc = GeometryOnlyDoc.model_validate(resolution.data)
    except ValidationError as error:
        return ValidationReport(origin, None, schema_problems(error, document)), None
    warnings: list[Problem] = []
    model, problems = to_geometry_model(doc, warnings)
    report = ValidationReport(
        origin,
        model,
        tuple(locate(p) for p in problems),
        data=resolution.data,
        warnings=tuple(locate(w) for w in warnings),
        parameters=resolution.parameters,
        source=data,
        lines=document.lines,
    )
    return report, doc if model is not None else None


def _angular_frequencies(model: SimulationModel, resolution: Resolution) -> Iterator[Problem]:
    """Refuse a calculated value in rad/s where a frequency in Hz is asked, as a typed one is.

    Everywhere else it goes on: a rate in 1/s and a speed, ``w*r``, have no angle to tell.
    """
    for location, (written, value) in resolution.angular.items():
        if _asks_hertz(location, model, resolution.data):
            message = angular_frequency_message(str(location[-1]), value)
            yield Problem(f"{message}, or divide it by 2*pi", written)


def _asks_hertz(location: Location, model: SimulationModel, data: Any) -> bool:
    """Whether the value at a place of the document is a frequency in Hz."""
    if location[0] == "studies":
        step = data
        for key in location[:-1]:
            step = step[key]
        return location[-1] == "around" and step.get("type") == "eigenfrequency"
    if "ratios" in location:
        return location[-1] == "frequency"
    if location[0] != "physics":
        return False
    kinds = (setup.interface for setup in model.physics if str(setup.label) == location[1])
    return any(
        str(spec.name) == location[-1] and spec.unit == "Hz"
        for kind in kinds
        for specs in (
            kind.parameters,
            *(condition.parameters for condition in kind.boundary_condition_types),
            *(source.parameters for source in kind.source_types),
        )
        for spec in specs
    )


def _shadowed_fields(
    model: SimulationModel, parameters: tuple[ModelParameter, ...]
) -> tuple[Problem, ...]:
    """Refuse a parameter named as a field of the model: it would hide it in expressions."""
    fields = {str(v.name) for setup in model.physics for v in setup.interface.variables}
    return tuple(
        Problem(
            f"parameter {p.name} has the name of a field solved by the model; "
            "rename it, or expressions would read the parameter instead of the field",
            (PARAMETERS_KEY, p.name),
        )
        for p in parameters
        if p.name in fields
    )
