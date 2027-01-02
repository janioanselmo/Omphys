r"""The iterative solver of a matrix that is not symmetric (ADR 0084).

``linear_solver: iterative`` asks for conjugate gradients, which need a symmetric matrix. An
advection, a partition between two materials, or the Jacobian of a coefficient that depends on
the unknown give one that is not, and CG then gives up, or needs luck. Whether a matrix is
symmetric is **measured**, before the solves that use it, so neither the physics nor the core
has to declare it: :class:`KrylovChoice` puts :class:`NonsymmetricSolver` in the place of CG at
the first matrix that is not. A symmetric matrix keeps CG, with the same iterates.

**The measure** (:func:`asymmetry`). With :math:`D` the magnitude of the diagonal of :math:`A` and
one vector :math:`z` with entries between 1/2 and 1 and random signs,

.. math::

    \max_i \left| D^{-1/2} (A - A^T) D^{-1/2} z \right|_i .

It takes two products with the matrix, and no transpose in memory. The diagonal takes the units
out and brings every material to the same size, so that a small part of the domain counts as much
as the rest. The difference is taken row by row, without a sum over the domain that would hide a
small part of it: a row of :math:`A - A^T` that is not zero gives zero only by accident. For a
symmetric form it is the round-off of the assembly.

**The solver** is flexible GMRES on :math:`D^{-1} A x = D^{-1} b`, preconditioned from the right
by a cycle of algebraic multigrid (GAMG). Its smoothers are those of the velocity of a flow
(ADR 0077), since those for symmetric matrices diverge where the advection is strong in a cell,
with one more level of fill in the incomplete factorisation: a third of the iterations at a
partition. Where the advection is hundreds of times the diffusion in a cell, the coarse levels may
do more harm than good; the solver then goes on with the incomplete factorisation alone. The rows
are divided by their diagonal because a prescribed value has a row of size one among others that
may be of 1e-9 (a diffusivity in SI units), and its residual would hide theirs.

**When it stops.** A small residual does not say that the solution is right: two regions joined
by a partition have a field that changes the residual by 1e-9 of its size, and GMRES with the
preconditioner of CG returned one 2.7 % wrong, with its tolerance reached. The solver therefore
goes on from the solution it has, in rounds that each reduce the residual by
:data:`FURTHER`, until a round changes the solution by no more than :data:`SETTLED` of its
largest value. One that does not settle is refused.

petsc4py is imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import count
from typing import Any

from omphys.infrastructure.fenicsx.direct import (
    note_failure,
    note_nonsymmetric,
    retry_with_more_memory,
)
from omphys.infrastructure.fenicsx.saddle import VELOCITY_OPTIONS

__all__ = [
    "SETTLED",
    "SYMMETRIC",
    "KrylovChoice",
    "NonsymmetricSolver",
    "asymmetry",
    "prepare_linear_solver",
]

SYMMETRIC = 1.0e-10
"""Largest :func:`asymmetry` of a matrix solved with conjugate gradients."""

RESTART = 100
"""Vectors that GMRES keeps before it starts again, two of the size of the system for each. Only
those used take memory."""

MAX_ITERATIONS = 300
"""Iterations after which a preconditioner is given up."""

PRECONDITIONERS: tuple[dict[str, Any], ...] = (
    {**VELOCITY_OPTIONS, "mg_levels_sub_pc_factor_levels": 1},
    {"pc_type": "asm", "sub_pc_factor_levels": 1},
)
"""PETSc options of the preconditioners, in the order they are tried (module docstring)."""

FURTHER = 1.0e-4
"""How much a round after the first reduces the residual it starts from."""

SETTLED = 1.0e-6
"""Largest change of the solution in the last round, relative to its largest value."""

ROUNDS = 4
"""Most rounds after the first."""

_NUMBERS = count()  # of the PETSc options prefixes


def _row_sizes(matrix: Any) -> Any:
    """Return the magnitude of the diagonal of this process' rows; of the largest entry if zero."""
    import numpy as np

    diagonal = matrix.getDiagonal()
    size = np.abs(diagonal.getArray(readonly=True))
    diagonal.destroy()
    low = matrix.getOwnershipRange()[0]
    for row in np.flatnonzero(size == 0.0):
        size[row] = np.abs(matrix.getRow(low + int(row))[1]).max(initial=0.0) or 1.0
    return size


def asymmetry(matrix: Any) -> float:
    """Return how far a matrix is from its transpose, 0 if it is symmetric (collective).

    Relative to the diagonal (module docstring); the same number on every process. A row with a
    zero on the diagonal counts with its largest entry instead.

    Parameters
    ----------
    matrix : petsc4py.PETSc.Mat
        A square, assembled matrix.
    """
    import numpy as np
    from petsc4py import PETSc

    x, left = matrix.createVecs()
    low, high = matrix.getOwnershipRange()
    scale = 1.0 / np.sqrt(_row_sizes(matrix))
    draw = np.random.default_rng(low)  # its own on each process, the same in every run
    z = draw.uniform(0.5, 1.0, high - low) * draw.choice((-1.0, 1.0), high - low)
    x.setArray(scale * z)
    right = left.duplicate()
    matrix.mult(x, left)
    matrix.multTranspose(x, right)
    left.axpy(-1.0, right)
    left.setArray(scale * left.getArray(readonly=True))
    found = float(left.norm(PETSc.NormType.NORM_INFINITY))
    for vector in (x, left, right):
        vector.destroy()
    return found


def prepare_linear_solver(solver: Any, spaces: Sequence[Any] = ()) -> None:
    """Make a PETSc ``KSP``, with its options set, ready for the matrices it will meet.

    Conjugate gradients watch for a matrix that is not symmetric (:class:`KrylovChoice`); a direct
    solver repeats a factorisation that ran out of work space, with ``spaces`` those of the fields
    (:func:`~omphys.infrastructure.fenicsx.direct.retry_with_more_memory`).
    """
    if solver.getType() != "cg":
        retry_with_more_memory(solver, spaces)
        return
    # As there, the object must not hold the solver.
    choice = KrylovChoice()
    solver.setPreSolve(choice)
    solver.setPostSolve(choice.after)


class KrylovChoice:
    """Called by PETSc at the start of every solve, before it sets the solver up (collective)."""

    def __init__(self) -> None:
        self._seen: tuple[int, int] | None = None  # the matrix last measured, and its state

    def __call__(self, solver: Any, b: Any, x: Any) -> None:
        """Replace conjugate gradients if the matrix is not symmetric."""
        if solver.getType() != "cg":
            return  # for good: the next matrix is of the same equations
        matrix = solver.getOperators()[0]
        now = (matrix.handle, matrix.stateGet())
        if now == self._seen:
            return
        self._seen = now
        # with one that is not finite neither method can do anything, and CG says so
        if asymmetry(matrix) > SYMMETRIC:
            tolerance = solver.getTolerances()[0]
            solver.setType("python")
            solver.setPythonContext(NonsymmetricSolver(tolerance))
            solver.getPC().setType("none")

    def after(self, solver: Any, b: Any, x: Any) -> None:
        """Keep why conjugate gradients failed, for the error of the run."""
        if solver.getType() != "cg":
            return  # the other says it itself
        reason = int(solver.getConvergedReason())
        note_failure("" if reason > 0 else _explain("conjugate gradients", reason))


class NonsymmetricSolver:
    """Solves the linear systems of a PETSc ``KSP`` of type ``python`` (module docstring).

    It holds no reference to that solver, as :class:`~.saddle.SaddleSolver`.

    Parameters
    ----------
    tolerance : float
        Decrease of the residual in the first round.
    """

    def __init__(self, tolerance: float) -> None:
        self._tolerance = tolerance
        self._matrix: Any = None  # the scaled copy
        self._factors: Any = None
        self._seen: tuple[int, int] | None = None
        self._inner: Any = None
        self._used = 0  # of the preconditioners; it stays at the one that worked

    def destroy(self, _: Any = None) -> None:
        """Free what this holds of PETSc (collective); called by PETSc when it frees the solver.

        As :meth:`.saddle.SaddleSolver.destroy`.
        """
        for item in (self._inner, self._matrix, self._factors):
            if item is not None:
                item.destroy()
        self._inner = self._matrix = self._factors = self._seen = None

    def solve(self, solver: Any, b: Any, x: Any) -> None:
        """Solve ``A x = b``; called by PETSc."""
        from petsc4py import PETSc

        reasons = PETSc.KSP.ConvergedReason
        note_nonsymmetric()
        note_failure("")
        x.set(0.0)
        self._take(solver.getOperators()[0])
        right = b.duplicate()
        right.pointwiseMult(b, self._factors)
        left, change = right.copy(), x.duplicate()
        done, reason = 0, int(reasons.CONVERGED_RTOL)
        infinity = PETSc.NormType.NORM_INFINITY
        for turn in range(1 + ROUNDS):
            if left.norm() == 0.0:
                break
            reason, iterations = self._reduce(left, change, FURTHER if turn else self._tolerance)
            done += iterations
            if reason <= 0:
                note_failure(_explain("GMRES, for a matrix that is not symmetric", reason))
                break
            x.axpy(1.0, change)
            if turn and change.norm(infinity) <= SETTLED * x.norm(infinity):
                break
            self._matrix.mult(x, left)
            left.aypx(-1.0, right)
        else:
            reason = int(reasons.DIVERGED_BREAKDOWN)
            note_failure(
                "the iterative solver (GMRES, for a matrix that is not symmetric) reached its "
                "tolerance, but its solution still changed when it went on: use "
                "linear_solver: direct"
            )
        for vector in (right, left, change):
            vector.destroy()
        solver.setIterationNumber(done)
        solver.setConvergedReason(reason)

    def _reduce(self, left: Any, change: Any, by: float) -> tuple[int, int]:
        """Solve until the residual ``left`` fell ``by`` that; return the reason, iterations."""
        done = 0
        while True:
            self._inner.setTolerances(rtol=by, atol=0.0, max_it=MAX_ITERATIONS)
            self._inner.solve(left, change)
            done += int(self._inner.getIterationNumber())
            reason = int(self._inner.getConvergedReason())
            if reason > 0 or self._used + 1 == len(PRECONDITIONERS):
                return reason, done
            self._used += 1
            self._inner.destroy()
            self._build()

    def _take(self, matrix: Any) -> None:
        """Copy the matrix, with its rows scaled, if it changed."""
        from petsc4py import PETSc

        now = (matrix.handle, matrix.stateGet())
        if now == self._seen:
            return
        if self._matrix is not None and self._seen is not None and now[0] == self._seen[0]:
            matrix.copy(self._matrix, structure=PETSc.Mat.Structure.SAME_NONZERO_PATTERN)
        else:
            if self._matrix is not None:
                self._matrix.destroy()
            self._matrix = matrix.copy()
            if modes := matrix.getNearNullSpace():
                self._matrix.setNearNullSpace(modes)
        self._seen = now
        if self._factors is None:
            self._factors = matrix.createVecLeft()
        self._factors.setArray(1.0 / _row_sizes(matrix))
        self._matrix.diagonalScale(self._factors)
        if self._inner is None:
            self._build()
        self._inner.setOperators(self._matrix)

    def _build(self) -> None:
        """Make the flexible GMRES with the preconditioner in use."""
        from petsc4py import PETSc

        prefix = f"omphys_nonsymmetric_{next(_NUMBERS)}_"
        settings = PETSc.Options()
        options = {"ksp_type": "fgmres", "ksp_gmres_restart": RESTART}
        for key, value in {**PRECONDITIONERS[self._used], **options}.items():
            settings[f"{prefix}{key}"] = value  # the multigrid reads them when it makes its levels
        self._inner = PETSc.KSP().create(self._matrix.comm)
        self._inner.setOptionsPrefix(prefix)
        self._inner.setFromOptions()
        self._inner.setOperators(self._matrix)


def _explain(method: str, reason: int) -> str:
    """Say which method could not solve a system, and what to use instead."""
    return (
        f"the iterative solver ({method}) gave up on a linear system (PETSc reason {reason}): "
        "use linear_solver: direct"
    )
