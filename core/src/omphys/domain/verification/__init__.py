"""Verification context: proving the code is right.

:class:`ManufacturedSolution` is what a model's ``verification:`` block asks
``omphys verify`` to do (ADR 0026, item 5): solve one physics with a
manufactured solution on meshes refined by halves and compare the observed
convergence rates (:func:`observed_rate`) with the expected ones
(:func:`expected_rates`). Pure Python.

Planned: ``Benchmark``, ``ReferenceSolution``. Every module must ship
benchmarks (ADR 0008).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from omphys.domain.expressions import Dependence, Expression
from omphys.domain.shared import Identifier, InvariantViolationError

MIN_LEVELS = 3
"""Fewest meshes of a convergence study: two rates, so a trend can be seen."""

MAX_LEVELS = 6
"""Most meshes: each halves the cell size, so the last has about 2^(5d) times the cells."""

RATE_TOLERANCE = 0.25
"""How far below the expected rate an observed rate may fall and still pass."""


@dataclass(frozen=True, slots=True)
class ManufacturedSolution:
    """A manufactured solution for one field of one physics (``verification:`` block).

    Parameters
    ----------
    physics : Identifier
        Label of the physics verified.
    field : Identifier
        The field the solution is given for.
    solution : Expression
        The manufactured solution, in the field's unit; it may vary only in space.
    levels : int, optional
        Number of meshes, the sizes of the model's ``mesh`` halved at each one;
        from :data:`MIN_LEVELS` to :data:`MAX_LEVELS`.
    fixed : tuple of Identifier, optional
        Boundaries also held at the manufactured solution, beside the
        physics' Dirichlet conditions; ``omphys verify --per-term`` fixes the
        boundaries of the natural conditions it takes out, so each term is
        checked without them (not written in the model file).

    Raises
    ------
    InvariantViolationError
        If ``levels`` is out of range or the solution depends on time or a field.
    """

    physics: Identifier
    field: Identifier
    solution: Expression
    levels: int = MIN_LEVELS
    fixed: tuple[Identifier, ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "fixed", tuple(self.fixed))
        if type(self.levels) is not int or not MIN_LEVELS <= self.levels <= MAX_LEVELS:
            msg = (
                f"levels must be an integer from {MIN_LEVELS} to {MAX_LEVELS}, got {self.levels!r}"
            )
            raise InvariantViolationError(msg)
        if self.solution.table is not None:
            msg = "the manufactured solution must be an expression in space, not a table"
            raise InvariantViolationError(msg)
        extra = self.solution.depends_on() - {Dependence.SPACE}
        if extra:
            names = ", ".join(sorted(d.value for d in extra))
            msg = (
                f"the manufactured solution may vary only in space; it varies in {names} "
                "(omphys verify solves the stationary equation)"
            )
            raise InvariantViolationError(msg)


@dataclass(frozen=True, slots=True)
class ConvergenceLevel:
    """Errors of the solution on one mesh of a convergence study.

    Parameters
    ----------
    max_size : float
        Target cell size of the mesh, in m.
    unknowns : int
        Degrees of freedom of the field.
    l2 : float
        L2 norm of the error, in the field's SI unit times m^(d/2).
    h1 : float
        H1 seminorm of the error (L2 norm of its gradient), in the field's SI
        unit times m^(d/2 - 1).
    """

    max_size: float
    unknowns: int
    l2: float
    h1: float


def expected_rates(degree: int) -> tuple[int, int]:
    """Return the expected L2 and H1 rates of Lagrange elements: ``p + 1`` and ``p``."""
    if degree < 1:
        msg = f"degree must be at least 1, got {degree}"
        raise InvariantViolationError(msg)
    return degree + 1, degree


def observed_rate(levels: Sequence[ConvergenceLevel], dimension: int, norm: str) -> float:
    """Least-squares convergence rate of an error norm in the mean cell size.

    The cell size of each mesh is taken as ``unknowns^(-1/d)``, which follows
    the mesh actually made (a mesher does not halve the cells exactly when
    ``max_size`` is halved).

    Parameters
    ----------
    levels : sequence of ConvergenceLevel
        At least two meshes.
    dimension : int
        Dimension of the mesh (1, 2 or 3).
    norm : {"l2", "h1"}
        Which error.

    Raises
    ------
    InvariantViolationError
        With fewer than two levels, a non-positive error or equal sizes.
    """
    if len(levels) < 2:
        msg = "a rate needs at least two meshes"
        raise InvariantViolationError(msg)
    errors = [getattr(level, norm) for level in levels]
    if any(not (e > 0 and math.isfinite(e)) for e in errors):
        msg = f"the {norm} errors must be positive and finite to give a rate, got {errors}"
        raise InvariantViolationError(msg)
    xs = [-math.log(level.unknowns) / dimension for level in levels]
    ys = [math.log(e) for e in errors]
    mean_x, mean_y = sum(xs) / len(xs), sum(ys) / len(ys)
    spread = sum((x - mean_x) ** 2 for x in xs)
    if spread == 0:
        msg = "the meshes of a convergence study must have different numbers of unknowns"
        raise InvariantViolationError(msg)
    return sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True)) / spread


__all__ = [
    "MAX_LEVELS",
    "MIN_LEVELS",
    "RATE_TOLERANCE",
    "ConvergenceLevel",
    "ManufacturedSolution",
    "expected_rates",
    "observed_rate",
]
