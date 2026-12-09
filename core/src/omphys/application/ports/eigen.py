"""Port for generalized eigenvalue problems ``K x = lambda M x`` (ADR 0028)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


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
    """

    count: int
    target: float
    tolerance: float = 1e-10
    prefix: str = "omphys_eigen_"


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
        Relative residual of each pair, ``||K x - lambda M x|| / ||lambda M x||``
        (``||K x||`` when ``lambda`` is zero).
    converged : int
        Number of pairs the solver reported as converged; may be fewer than
        requested (then ``values`` holds only those).
    """

    values: tuple[float, ...]
    vectors: tuple[Any, ...]
    residuals: tuple[float, ...]
    converged: int


class EigenSolver(Protocol):
    """Solves ``K x = lambda M x`` for the eigenvalues closest to a target."""

    def solve(self, stiffness: Any, mass: Any, request: EigenRequest) -> EigenPairs:
        """Solve the generalized symmetric problem.

        Parameters
        ----------
        stiffness, mass : Any
            Engine matrices (assembled, symmetric; ``mass`` positive
            semi-definite).
        request : EigenRequest
            Count, target and tolerance.

        Raises
        ------
        SimulationError
            If the solver fails.
        """
        ...
