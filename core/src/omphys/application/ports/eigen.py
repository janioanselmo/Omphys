"""Port for generalized eigenvalue problems ``A x = lambda B x`` (ADR 0028, ADR 0051)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol


class EigenProblem(Enum):
    """Kind of the generalized symmetric problem ``A x = lambda B x`` (ADR 0051, section 2).

    Attributes
    ----------
    SYMMETRIC_DEFINITE
        ``A`` symmetric, ``B`` symmetric positive semi-definite (a stiffness and
        a mass): the eigenvalues closest to the target, by shift-and-invert.
        The default.
    BUCKLING
        ``A`` symmetric indefinite (a geometric stiffness), ``B`` symmetric
        positive definite (a supported stiffness): the eigenvalues of largest
        magnitude, with ``B`` factorised once (ADR 0051, section 3).
    """

    SYMMETRIC_DEFINITE = "symmetric_definite"
    BUCKLING = "buckling"


@dataclass(frozen=True, slots=True)
class EigenRequest:
    """What an eigenvalue solve should find.

    Parameters
    ----------
    count : int
        Number of eigenvalues wanted, the closest to ``target``.
    target : float
        Shift of the spectral transformation, in the units of the eigenvalues
        (1/s^2 for natural frequencies, 1/s for decay rates).
    tolerance : float, optional
        Relative tolerance of each eigenpair; ``1e-10`` by default.
    prefix : str, optional
        Prefix of the engine's options, unique per solve.
    max_iterations : int, optional
        Iteration limit of the eigensolver; 1000 by default.
    problem : EigenProblem, optional
        Kind of the problem; symmetric definite by default.
    options : Mapping of str to str, optional
        Raw engine options, name without the leading dash, set under
        ``prefix`` before the solve (ADR 0051, section 5).
    """

    count: int
    target: float
    tolerance: float = 1e-10
    prefix: str = "omphys_eigen_"
    max_iterations: int = 1000
    problem: EigenProblem = EigenProblem.SYMMETRIC_DEFINITE
    options: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class EigenPairs:
    """The eigenpairs found, sorted by eigenvalue.

    Parameters
    ----------
    values : tuple of float
        Eigenvalues, ascending.
    vectors : tuple of Any
        Eigenvectors, one per value, as engine objects (PETSc vectors for the
        FEniCSx adapter), not normalised.
    residuals : tuple of float
        Relative residual of each pair, ``||A x - lambda B x|| / ||lambda B x||``
        (``||A x||`` when ``lambda`` is zero).
    converged : int
        Number of pairs the solver reported as converged; may be fewer than
        requested (then ``values`` holds only those).
    """

    values: tuple[float, ...]
    vectors: tuple[Any, ...]
    residuals: tuple[float, ...]
    converged: int


class EigenSolver(Protocol):
    """Solves ``A x = lambda B x`` for the eigenvalues a request asks for."""

    def solve(self, a: Any, b: Any, request: EigenRequest) -> EigenPairs:
        """Solve the generalized symmetric problem.

        Parameters
        ----------
        a, b : Any
            Engine matrices (assembled, symmetric; ``b`` positive
            semi-definite for :attr:`EigenProblem.SYMMETRIC_DEFINITE`, positive
            definite for :attr:`EigenProblem.BUCKLING`).
        request : EigenRequest
            Count, target, tolerance, kind and options.

        Raises
        ------
        SimulationError
            If the solver fails.
        """
        ...
