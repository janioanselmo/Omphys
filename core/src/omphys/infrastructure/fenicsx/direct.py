"""More work space for a direct solver whose estimate was too small.

MUMPS sizes its work space before it factorises, from the pattern of the matrix, and adds a margin
(``ICNTL(14)``, 20 %). When the blocks of a matrix differ much in size, as those of a slow fluid
of low viscosity in a wide domain, it leaves many pivots for later, the factors grow beyond the
estimate and it stops (``INFOG(1) = -9``). Nothing is wrong with the matrix.

:func:`retry_with_more_memory` makes a PETSc solver factorise again then, with twice the space
each time. The matrix, the pivoting and the tolerances stay the same, and a factorisation that
works the first time is not touched. PETSc keeps a factor that failed until the pattern of the
matrix changes, so the retry also needs a new factor. A singular matrix and a machine without
memory are not retried. MUMPS gives its error to every process, so all of them decide the same.

:func:`direct_solves` is around a whole run: it notes the retries and adds what the solver said to
the error of a run that failed in spite of them.
"""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Any

from omphys.application.ports.simulation import SimulationError, SolveResult

__all__ = ["RETRIES", "DirectSolves", "direct_solves", "out_of_memory", "retry_with_more_memory"]

RETRIES = 3
"""Most factorisations after the first, each with twice the space: at most 9.6 times the estimate.
Stokes flow in a square of 100 m, viscosity 1e-5 Pa s, got by with that up to 30 cells a side; with
60 the factors still outgrew it."""

_TOO_SMALL = frozenset({-8, -9, -17, -20})
"""``INFOG(1)`` of the errors that MUMPS' guide answers with a larger ``ICNTL(14)``."""

_NO_MEMORY = -13
"""``INFOG(1)`` when the system did not give the memory asked for."""


@dataclass(slots=True)
class DirectSolves:
    """What the direct solvers of a run met.

    Attributes
    ----------
    retried : int
        Factorisations that needed more space than estimated, and got it in a retry.
    margin : int
        The largest margin used, in % of the estimate.
    failure : str
        Why the last factorisation failed; empty if it did not.
    """

    retried: int = 0
    margin: int = 0
    failure: str = ""

    def note(self) -> str:
        """Return the line of the manifest."""
        return (
            f"direct solver (MUMPS): {self.retried} factorisation(s) needed more memory than "
            f"estimated and were repeated, with a margin of up to {self.margin} % (ICNTL(14)); "
            "the pivoting and the tolerances did not change"
        )


_RUN: ContextVar[DirectSolves | None] = ContextVar("omphys_direct_solves", default=None)


def direct_solves(solve: Callable[[], SolveResult]) -> SolveResult:
    """Return ``solve()`` with a note of the factorisations repeated, if any.

    Raises
    ------
    SimulationError
        That of ``solve``, with the reason of the direct solver if it was the last to fail.
    """
    met = DirectSolves()
    token = _RUN.set(met)
    try:
        result = solve()
    except SimulationError as error:
        if not met.failure:
            raise
        raise SimulationError(f"{error}; {met.failure}", error.location) from error
    finally:
        _RUN.reset(token)
    if not met.retried:
        return result
    notes = [*result.info.get("notes", ()), met.note()]
    return replace(result, info={**result.info, "notes": notes})


def out_of_memory(solver: Any) -> bool:
    """Say whether a PETSc ``KSP`` failed for want of memory in its factorisation."""
    from petsc4py import PETSc

    return bool(solver.getPC().getFailedReason() == PETSc.PC.FailedReason.FACTOR_OUTMEMORY)


def retry_with_more_memory(solver: Any) -> None:
    """Make a PETSc ``KSP`` repeat a factorisation that ran out of work space.

    Nothing happens in a solver without a MUMPS factorisation.
    """
    # The object must not hold the solver: a cycle would leave it to Python's collector, which
    # frees it at different moments on different processes.
    solver.setPreSolve(_Retry())


class _Retry:
    """Called by PETSc at the start of every solve, before it factorises (collective)."""

    def __init__(self) -> None:
        self._margin: int | None = None  # of the last retry that worked: later factors start at it
        self._failed = False

    def __call__(self, solver: Any, b: Any, x: Any) -> None:
        pc = solver.getPC()
        if pc.getType() not in ("lu", "cholesky") or pc.getFactorSolverType() != "mumps":
            return
        if self._failed:  # PETSc would keep the factor that failed, whatever the matrix is now
            _drop_factor(solver)
        if self._margin is None:
            _factorise(solver)  # what the solve does next, and then finds done
        else:
            _set_up(solver, self._margin)
        error, first = _state(pc)
        margin = first
        for _ in range(RETRIES):
            if error not in _TOO_SMALL:
                break
            _drop_factor(solver)
            _set_up(solver, 2 * (100 + margin) - 100)
            error, margin = _state(pc)
        self._failed = error in _TOO_SMALL
        met = _RUN.get()
        if error == 0 and margin != first:
            self._margin = margin
            if met is not None:
                met.retried += 1
                met.margin = max(met.margin, margin)
        if met is not None:
            met.failure = _explain(error, margin)


def _state(pc: Any) -> tuple[int, int]:
    """Return MUMPS' error on any process (0 without one) and its margin, in %."""
    factor = pc.getFactorMatrix()
    return min(int(factor.getMumpsInfog(1)), 0), int(factor.getMumpsIcntl(14))


def _drop_factor(solver: Any) -> None:
    """Free the factor of a solver; the next set-up makes another."""
    operators = solver.getOperators()
    solver.getPC().reset()
    solver.setOperators(*operators)


def _factorise(solver: Any) -> None:
    """Make the factor of the present matrix, if it is not there.

    The set-up of the solver leaves a matrix that was assembled again in place to the
    preconditioner, which would see it only in the middle of the solve.
    """
    solver.setUp()
    solver.getPC().setUp()


def _set_up(solver: Any, margin: int) -> None:
    """Set a solver up; a factor made here gets ``margin`` % more space than estimated.

    PETSc reads the options again for every new factor: a margin of the user's, from which the
    first try started, gives way to this one meanwhile.
    """
    from petsc4py import PETSc

    pc = solver.getPC()
    name = f"{pc.getOptionsPrefix() or ''}mat_mumps_icntl_14"
    database = PETSc.Options()
    given = database.getAll().get(name)
    if given is not None:
        database.setValue(name, margin)
    try:
        pc.setFactorSetUpSolverType()
        pc.getFactorMatrix().setMumpsIcntl(14, margin)
        _factorise(solver)
    finally:
        if given is not None:
            database.setValue(name, given)


def _explain(error: int, margin: int) -> str:
    """Return what to tell the user about an error for want of memory; empty for another."""
    if error in _TOO_SMALL:
        return (
            f"the direct solver (MUMPS, error {error}) needed more than {1 + margin / 100:.1f} "
            "times the memory it estimated, which happens when the terms of the equations differ "
            "by many orders of magnitude: check the units and the size of the geometry and of "
            "the material properties, or try another mesh size"
        )
    if error == _NO_MEMORY:
        return (
            f"the direct solver (MUMPS, error {error}) did not get the memory it asked for: use a "
            "coarser mesh or a machine with more memory, or linear_solver: iterative where the "
            "physics takes it"
        )
    return ""
