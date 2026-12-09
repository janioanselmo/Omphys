"""Use case: verify a physics of a model with its manufactured solution (ADR 0026, item 5).

The model's ``verification:`` block names a physics, a field and a manufactured
solution. The physics is solved, stationary, on ``levels`` meshes, the model's
``mesh.max_size`` halved at each one, with the source and boundary data that make
the manufactured solution exact (built by the physics' formulation from its
*strong* operator, so a sign or a missing term in the weak form is caught). The
L2 and H1 errors must fall at the rates of the elements: ``p + 1`` and ``p``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path

from omphys.application.dto.convert import Problem
from omphys.application.ports.catalogs import (
    CouplingCatalog,
    MaterialRepository,
    PhysicsCatalog,
)
from omphys.application.ports.documents import DocumentReader
from omphys.application.ports.simulation import (
    GeometryMesher,
    ManufacturedSolver,
    SimulationError,
)
from omphys.application.use_cases.validate_model import ValidationReport, validate_model
from omphys.domain.geometry import MeshSize
from omphys.domain.model import SimulationModel
from omphys.domain.physics import SeparableSpecification
from omphys.domain.shared import DomainError, Quantity
from omphys.domain.verification import (
    RATE_TOLERANCE,
    ConvergenceLevel,
    expected_rates,
    observed_rate,
)


@dataclass(frozen=True, slots=True)
class VerificationReport:
    """Result of :func:`verify_model`.

    Parameters
    ----------
    validation : ValidationReport
        The validation step; when it fails nothing else runs.
    levels : tuple of ConvergenceLevel
        The errors on each mesh, coarsest first.
    degree : int
        Polynomial degree of the field (0 when nothing was solved).
    dimension : int
        Dimension of the mesh (0 when nothing was solved).
    problems : tuple of Problem
        Validation, meshing or solving problems.
    terms : tuple of (str, VerificationReport), optional
        With ``per_term``: the same study for each term of the equation
        alone (plus what keeps it well posed), by the term's name.
    """

    validation: ValidationReport
    levels: tuple[ConvergenceLevel, ...] = ()
    degree: int = 0
    dimension: int = 0
    problems: tuple[Problem, ...] = ()
    terms: tuple[tuple[str, VerificationReport], ...] = ()

    @property
    def expected(self) -> tuple[int, int]:
        """Expected L2 and H1 rates."""
        return expected_rates(self.degree)

    @property
    def l2_rate(self) -> float:
        """Observed L2 rate (least squares over the meshes); NaN if there is none."""
        return self._rate("l2")

    @property
    def h1_rate(self) -> float:
        """Observed H1 rate (least squares over the meshes); NaN if there is none."""
        return self._rate("h1")

    def _rate(self, norm: str) -> float:
        try:
            return observed_rate(self.levels, self.dimension, norm)
        except DomainError:  # too few meshes, or an error of zero (an exact solution)
            return math.nan

    @property
    def solved(self) -> bool:
        """Whether every mesh was solved."""
        return not self.problems and len(self.levels) >= 2

    @property
    def ok(self) -> bool:
        """Whether every mesh was solved and both rates reach the expected ones, term by term."""
        if not self.solved or not all(report.ok for _, report in self.terms):
            return False
        l2, h1 = self.expected
        return self.l2_rate >= l2 - RATE_TOLERANCE and self.h1_rate >= h1 - RATE_TOLERANCE


def verify_model(
    path: Path,
    *,
    reader: DocumentReader,
    catalog: PhysicsCatalog,
    materials: MaterialRepository,
    mesher: GeometryMesher,
    solver: ManufacturedSolver,
    couplings: CouplingCatalog | None = None,
    per_term: bool = False,
) -> VerificationReport:
    """Validate a model and run the convergence study of its ``verification:`` block.

    Parameters
    ----------
    path : Path
        The model file.
    reader, catalog, materials, couplings
        As in :func:`~omphys.application.use_cases.validate_model.validate_model`.
    mesher : GeometryMesher
        Meshes the geometry at each level.
    solver : ManufacturedSolver
        Solves the physics with the manufactured solution and measures the error.
    per_term : bool, optional
        Also run the study for each term of the equation separately, so a
        failure names the term; the physics' specification must offer
        :class:`~omphys.domain.physics.SeparableSpecification` (``pde``).

    Returns
    -------
    VerificationReport
        The errors on each mesh and the observed rates; ``report.ok`` tells
        whether they reach the expected ones.
    """
    validation = validate_model(path, reader, catalog, materials, couplings)
    if not validation.ok or validation.model is None or validation.document is None:
        return VerificationReport(validation, problems=validation.problems)
    verification = validation.verification
    if verification is None:
        problem = Problem(
            "the model has no verification block: add verification: {solution: ...} with a "
            "manufactured solution of the field (ADR 0026)"
        )
        return VerificationReport(validation, problems=(problem,))
    model = validation.model
    if model.mesh.max_size is None:
        problem = Problem(
            "omphys verify halves mesh.max_size at each level: give one", ("mesh", "max_size")
        )
        return VerificationReport(validation, problems=(problem,))
    report = _study(validation, model, path, mesher, solver)
    if not per_term or not report.solved:
        return report
    setup = model.physics_setup(verification.physics)
    specification = setup.specification
    variants = (
        specification.separated() if isinstance(specification, SeparableSpecification) else ()
    )
    if not variants:
        problem = Problem(
            f"physics {setup.label}: --per-term needs an equation with separate terms and a "
            "diffusion to keep each one well posed (a pde in coefficient form, without "
            "by_region)"
        )
        return replace(report, problems=(problem,))
    terms = []
    for name, variant in variants:
        physics = tuple(
            replace(p, specification=variant) if p.label == setup.label else p
            for p in model.physics
        )
        terms.append(
            (name, _study(validation, replace(model, physics=physics), path, mesher, solver))
        )
    return replace(report, terms=tuple(terms))


def _study(
    validation: ValidationReport,
    model: SimulationModel,
    path: Path,
    mesher: GeometryMesher,
    solver: ManufacturedSolver,
) -> VerificationReport:
    """Solve the model's verification on each level, ``mesh.max_size`` halved at each one."""
    verification = validation.verification
    assert verification is not None and validation.document is not None
    assert model.mesh.max_size is not None
    size = model.mesh.max_size.meters
    levels: list[ConvergenceLevel] = []
    degree = dimension = 0
    for level in range(verification.levels):
        h = size / 2**level
        try:
            refined = replace(
                model, mesh=replace(model.mesh, max_size=MeshSize(Quantity.of(h, "m")))
            )
            mesh = mesher.mesh(refined, validation.document.geometry.source, path.parent)
            errors = solver.errors(refined, mesh, verification)
        except (SimulationError, DomainError) as error:
            problem = Problem(f"level {level + 1} (max_size {h:g} m): {error}")
            return VerificationReport(validation, tuple(levels), degree, dimension, (problem,))
        degree, dimension = errors.degree, errors.dimension
        levels.append(ConvergenceLevel(h, errors.unknowns, errors.l2, errors.h1))
    return VerificationReport(validation, tuple(levels), degree, dimension)
