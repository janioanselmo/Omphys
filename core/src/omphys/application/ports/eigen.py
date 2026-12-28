"""Port for generalized eigenvalue problems ``A x = lambda B x`` (ADR 0028, ADR 0051)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol


class EigenProblem(Enum):
    """Kind of the generalized problem ``A x = lambda B x`` (ADR 0051, section 2).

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
    NON_SYMMETRIC
        ``A`` and ``B`` real, not symmetric (transport by a velocity): the
        eigenvalues, some in complex pairs, closest to the target in the complex
        plane (ADR 0051, note of 2026-12-27).
    INDEFINITE
        ``A`` and ``B`` symmetric, neither definite (buckling of a nonlinear model in a
        mixed formulation): as ``NON_SYMMETRIC``, since complex pairs may appear.
    QUADRATIC
        ``(lambda^2 M + lambda C + K) u = 0``, the damped modes of an ``eigenfrequency`` step
        (ADR 0051, note on damped modes): the eigenvalues of smallest magnitude. Not taken by
        an :class:`EigenSolver`, which has two matrices.
    """

    SYMMETRIC_DEFINITE = "symmetric_definite"
    BUCKLING = "buckling"
    NON_SYMMETRIC = "non_symmetric"
    INDEFINITE = "indefinite"
    QUADRATIC = "quadratic"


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
        Eigenvalues, ascending; their real parts for a non-symmetric problem.
    vectors : tuple of Any
        Eigenvectors, one per value, as engine objects (PETSc vectors for the
        FEniCSx adapter), not normalised.
    residuals : tuple of float
        Relative residual of each pair, ``||A x - lambda B x|| / ||lambda B x||``
        (``||A x||`` when ``lambda`` is zero).
    converged : int
        Number of pairs the solver reported as converged; may be fewer than
        requested (then ``values`` holds only those).
    imaginary : tuple of float, optional
        Imaginary parts of the eigenvalues of a non-symmetric problem, empty for the
        others. A complex pair takes two places, one after the other: the first has the
        positive imaginary part, and its vector is the real part of the eigenvector of
        that eigenvalue; the vector of the second is the imaginary part. Such a pair is
        never split, so there may be one more than requested.
    errors : tuple of float, optional
        Estimated error of each eigenvalue of a non-symmetric problem, in its unit: what
        the residual moves it by, to first order, or how far the closest eigenvalue of the
        transposed problem is, if that is more. Empty for the others.
    """

    values: tuple[float, ...]
    vectors: tuple[Any, ...]
    residuals: tuple[float, ...]
    converged: int
    imaginary: tuple[float, ...] = ()
    errors: tuple[float, ...] = ()


@dataclass(frozen=True, slots=True)
class ModeQuantity:
    """What a physics reports of one of its modes (ADR 0051, note on the quantities of a mode).

    Parameters
    ----------
    name : str
        Its name, a key of the mode in the manifest: none of those a mode already has.
    unit : str
        SI unit; empty for a number.
    value : float
        The value, the same on every process.
    """

    name: str
    unit: str
    value: float


@dataclass(frozen=True, slots=True)
class ModalMass:
    """Participation factors and effective masses of one natural mode (ADR 0051, section 6).

    For each coordinate direction ``d`` with a rigid translation ``r_d`` (1 on
    the field's component ``d``, 0 on the others) and the mode ``phi`` scaled to
    ``phi^T M phi = 1`` (whatever the step's ``normalization``), the
    participation factor is ``phi^T M r_d`` and the effective mass its square.
    ``M`` is the mass matrix of the eigenvalue problem, without the constrained
    degrees of freedom, so over all the modes of the mesh the effective masses
    sum to ``free = r_d^T M r_d``: the total mass less the share assembled on
    the constrained degrees of freedom, which vanishes as the mesh is refined.

    Parameters
    ----------
    directions : tuple of str
        Coordinate names (``x``, ``y``, ``z``; only ``z`` on axisymmetric models).
    participation : tuple of float
        Participation factor per direction, in the square root of ``unit``; its
        sign is that of the mode as written (arbitrary).
    effective : tuple of float
        Effective mass per direction, in ``unit``.
    free : tuple of float
        Mass free to move per direction, in ``unit``: the sum of the effective
        masses over all the modes.
    total : float
        Mass of the physics' regions, in ``unit``.
    unit : str
        ``kg``; ``kg/m`` (per metre of depth) on plane 2D models, ``kg/m^2`` on 1D ones.
    """

    directions: tuple[str, ...]
    participation: tuple[float, ...]
    effective: tuple[float, ...]
    free: tuple[float, ...]
    total: float
    unit: str

    @property
    def participation_unit(self) -> str:
        """Unit of the participation factors, e.g. ``kg^0.5`` or ``(kg/m)^0.5``."""
        return f"({self.unit})^0.5" if "/" in self.unit else f"{self.unit}^0.5"


class EigenSolver(Protocol):
    """Solves ``A x = lambda B x`` for the eigenvalues a request asks for."""

    def solve(self, a: Any, b: Any, request: EigenRequest) -> EigenPairs:
        """Solve the generalized problem.

        Parameters
        ----------
        a, b : Any
            Engine matrices (assembled; symmetric, with ``b`` positive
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
