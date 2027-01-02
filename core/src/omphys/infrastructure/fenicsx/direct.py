r"""A direct solver whose estimate of the memory was too small: blocks alike, then more memory.

MUMPS sizes its work space before it factorises, from the pattern of the matrix, and adds a margin
(``ICNTL(14)``, 20 %). When the blocks of a matrix differ much in size, as those of a slow fluid
of low viscosity in a wide domain, it leaves many pivots for later, the factors grow beyond the
estimate and it stops (``INFOG(1) = -9``). Nothing is wrong with the matrix.

:func:`retry_with_more_memory` makes a PETSc solver factorise again then. The pivoting and the
tolerances stay the same, and a factorisation that works the first time is touched only if it put
off many pivots (see below).

1. In a matrix with several fields, the blocks are first brought to the same size, which removes
   the cause: :math:`(D A D) y = D b` and :math:`x = D y`, with one number of :math:`D` for each
   field (:func:`block_scales`). MUMPS scales rows and columns by itself, but it does not know the
   fields: the rows of a velocity have the large entries of the pressure in them. The numbers are
   powers of two, so that nothing is rounded; the caller sees :math:`x`, :math:`b` and :math:`A`.
2. If that is not enough, or there is one field, with twice the space each time.

**Many delayed pivots** spoil a factorisation that works, too: the solution of the linear system is
poor. In a cavity of 1 km with 1e-6 Pa s and the heat it carries, 131 pivots were delayed in 1743
rows and the residual of the velocity stayed at 1e-8 of its terms, where Newton's method went on
until its iterations ran out, to start again with the rows as they are (30 factorisations, and 4
with the fields scaled). From :data:`_DELAYED` per row the fields are therefore scaled as in 1, and
stay so if that leaves far fewer. The number is MUMPS' own, not the size of the domain.

The numbers of :math:`D` are those of the first matrix that needed them. A later one that MUMPS
finds singular with them is factorised as given, and so are those after it.

PETSc keeps a factor that failed until the pattern of the matrix changes, so the retry also needs a
new factor. So does the next matrix of the solver, whatever the error was: after a singular one
(``INFOG(1) = -10``) PETSc clears its own mark and leaves MUMPS as it was, without factorising, and
the solve that follows asks MUMPS for what it does not have (-3). That raised a PETSc error in the
place of a reason, and the run ended in it.

A singular matrix, one with a NaN (which MUMPS may answer with an error of this kind) and a machine
without memory are not retried. MUMPS gives its error to every process, so all of them decide the
same.

:func:`direct_solves` is around a whole run: it notes the retries and adds what the solver said to
the error of a run that failed in spite of them.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Any

from omphys.application.ports.simulation import SimulationError, SolveResult
from omphys.infrastructure.fenicsx.not_finite import finite_matrix

__all__ = [
    "RETRIES",
    "DirectSolves",
    "block_scales",
    "direct_solves",
    "note_failure",
    "note_nonsymmetric",
    "out_of_memory",
    "retry_with_more_memory",
    "set_up_eigensolver",
]

RETRIES = 3
"""Most factorisations after the first, each with twice the space: at most 9.6 times the estimate.
Stokes flow in a square of 100 m, viscosity 1e-5 Pa s, got by with that up to 30 cells a side; with
60 the factors still outgrew it."""

_TOO_SMALL = frozenset({-8, -9, -17, -20})
"""``INFOG(1)`` of the errors that MUMPS' guide answers with a larger ``ICNTL(14)``."""

_WORTH = 16.0
"""Least ratio between the numbers of two fields for which scaling them is tried."""

_DELAYED = 0.04
"""Delayed pivots (``INFOG(13)``) per row from which a factorisation that worked is tried again
with the fields scaled. Measured in flows with the heat they carry: at most 0.033 where Newton's
method converged as it should, 0.047 to 0.28 in eight where the solutions of the linear systems
were too poor for it, which took one iteration more or all of them. A ninth, at 0.036, is left as
it was: a lower limit would be too close to the ordinary flows."""

_FEWER = 0.75
"""Most delayed pivots after scaling, as a part of those before, for the scaled matrix to stay.
It was 0.1 to 0.55 in those eight, and 0.85 in one that scaling did not help."""

_NOISE = 1.0e-12
"""Entries below this part of the largest of a block are round-off: not part of its size."""

_NO_MEMORY = -13
"""``INFOG(1)`` when the system did not give the memory asked for."""


@dataclass(slots=True)
class DirectSolves:
    """What the linear solvers of a run met.

    Attributes
    ----------
    retried : int
        Factorisations that needed more space than estimated, and got it in a retry.
    margin : int
        The largest margin used, in % of the estimate.
    scaled : int
        Factorisations that worked once the blocks of the matrix were brought to the same size.
    delayed : int
        Factorisations that worked as they were, but better so scaled: with fewer delayed pivots.
    nonsymmetric : int
        Systems that the iterative solver solved with GMRES, for a matrix that is not symmetric.
    failure : str
        Why the last factorisation, or the last system of another solver
        (:func:`note_failure`), failed; empty if it did not.
    """

    retried: int = 0
    margin: int = 0
    scaled: int = 0
    delayed: int = 0
    nonsymmetric: int = 0
    failure: str = ""

    def notes(self) -> list[str]:
        """Return the lines of the manifest."""
        lines = []
        if self.scaled:
            lines.append(
                f"direct solver (MUMPS): {self.scaled} factorisation(s) needed more memory than "
                "estimated and were repeated with the fields scaled to the same size; the "
                "solution, its residual and the tolerances are those of the system as given"
            )
        if self.delayed:
            lines.append(
                f"direct solver (MUMPS): {self.delayed} factorisation(s) put off many pivots, "
                "which costs accuracy, and were repeated with the fields scaled to the same size; "
                "the solution, its residual and the tolerances are those of the system as given"
            )
        if self.retried:
            lines.append(
                f"direct solver (MUMPS): {self.retried} factorisation(s) needed more memory than "
                f"estimated and were repeated, with a margin of up to {self.margin} % "
                "(ICNTL(14)); the pivoting and the tolerances did not change"
            )
        if self.nonsymmetric:
            lines.append(
                f"iterative solver: {self.nonsymmetric} linear system(s) had a matrix that is not "
                "symmetric and were solved with GMRES instead of conjugate gradients"
            )
        return lines


_RUN: ContextVar[DirectSolves | None] = ContextVar("omphys_direct_solves", default=None)


def direct_solves(solve: Callable[[], SolveResult]) -> SolveResult:
    """Return ``solve()`` with the notes of its linear solvers, if any.

    Raises
    ------
    SimulationError
        That of ``solve``, with the reason of the linear solver if it was the last to fail.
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
    if not (lines := met.notes()):
        return result
    notes = [*result.info.get("notes", ()), *lines]
    return replace(result, info={**result.info, "notes": notes})


def note_failure(reason: str) -> None:
    """Keep why the last linear solve failed, for the error of the run; empty if it did not."""
    met = _RUN.get()
    if met is not None:
        met.failure = reason


def note_nonsymmetric() -> None:
    """Count a system that the iterative solver takes with GMRES (:mod:`~.krylov`)."""
    met = _RUN.get()
    if met is not None:
        met.nonsymmetric += 1


def out_of_memory(solver: Any) -> bool:
    """Say whether a PETSc ``KSP`` failed for want of memory in its factorisation."""
    from petsc4py import PETSc

    return bool(solver.getPC().getFailedReason() == PETSc.PC.FailedReason.FACTOR_OUTMEMORY)


def block_scales(matrix: Any, sizes: Sequence[int]) -> list[float]:
    r"""Return a number for each field that makes the blocks of ``D A D`` alike (collective).

    They are the least-squares solution of :math:`\ln s_i + \ln s_j + \ln m_{ij} = 0` over the
    entries of the matrix, with :math:`m_{ij}` the geometric mean of the block's, rounded to
    powers of two. Every process gets the same.

    Parameters
    ----------
    matrix : petsc4py.PETSc.Mat
        The matrix; each process holds its rows field after field.
    sizes : sequence of int
        This process' rows of each field.
    """
    import numpy as np
    from mpi4py import MPI

    comm = matrix.comm.tompi4py()
    every = np.array(comm.allgather([int(n) for n in sizes])).reshape(-1)
    fields = len(sizes)
    starts, columns, values = matrix.getValuesCSR()
    size = np.abs(values)
    row = np.repeat(np.repeat(np.arange(fields), sizes), np.diff(starts))
    column = np.searchsorted(np.cumsum(every), columns, side="right") % fields
    block = row * fields + column
    largest = np.zeros(fields**2)
    np.maximum.at(largest, block, size)
    comm.Allreduce(MPI.IN_PLACE, largest, op=MPI.MAX)
    kept = size > _NOISE * largest[block]
    block = block[kept]
    sums = np.array(
        [
            np.bincount(block, weights, minlength=fields**2)
            for weights in (np.ones(len(block)), np.log(size[kept]))
        ]
    )
    comm.Allreduce(MPI.IN_PLACE, sums, op=MPI.SUM)
    count, logs = sums
    used = np.flatnonzero(count)
    if not len(used):
        return [1.0] * fields
    equations = np.zeros((len(used), fields))
    for k, number in enumerate(used):
        equations[k, number // fields] += 1.0
        equations[k, number % fields] += 1.0
    weight = np.sqrt(count[used])
    right = -logs[used] / count[used]
    found = np.linalg.lstsq(equations * weight[:, None], right * weight, rcond=None)[0]
    exponents = comm.bcast(np.rint(found / math.log(2.0)).tolist())
    return [2.0 ** int(e) for e in exponents]


def retry_with_more_memory(solver: Any, spaces: Sequence[Any] = ()) -> None:
    """Make a PETSc ``KSP`` repeat a factorisation that ran out of work space.

    Nothing happens in a solver without a MUMPS factorisation; one with the preconditioner
    ``fieldsplit`` has those of its blocks repeated, before the solve that uses them.
    ``spaces`` are those of the fields of a matrix with several, one block after the other in
    each process: they are then scaled alike before more memory is asked for.
    """
    # The object must not hold the solver: a cycle would leave it to Python's collector, which
    # frees it at different moments on different processes.
    sizes = [s.dofmap.index_map.size_local * s.dofmap.index_map_bs for s in spaces]
    retry = _Retry(sizes)
    solver.setPreSolve(retry)
    if len(sizes) > 1:
        solver.setPostSolve(retry.after)


def set_up_eigensolver(solver: Any) -> None:
    """Set up a SLEPc ``EPS`` or ``PEP``, repeating a factorisation that ran out of work space.

    SLEPc factorises in its set-up, before any solve could call what
    :func:`retry_with_more_memory` leaves, and raises the first error. After the retries it is
    set up again, with the factor that worked; if none did, the error is raised.
    """
    from petsc4py import PETSc

    try:
        solver.setUp()
    except (PETSc.Error, SystemError):  # SystemError: raised in a callback
        inner = solver.getST().getKSP()
        pc = inner.getPC()
        if pc.getType() not in ("lu", "cholesky") or pc.getFactorSolverType() != "mumps":
            raise
        if not pc.getFactorMatrix() or _state(pc)[0] not in _TOO_SMALL:
            raise
        inner.setErrorIfNotConverged(False)
        _Retry()(inner, None, None)
        inner.setErrorIfNotConverged(True)
        if _state(pc)[0]:
            raise
        solver.setUp()


class _Retry:
    """Called by PETSc at the start of every solve, before it factorises (collective)."""

    def __init__(self, sizes: Sequence[int] = ()) -> None:
        self._sizes = list(sizes)
        self._scaled: _Scaled | None = None  # once it was needed, for every later solve
        self._margin: int | None = None  # of the last retry that worked: later factors start at it
        self._failed = False
        self._as_given = len(self._sizes) < 2  # nothing to scale, or a matrix singular so
        self._compared = False  # with many delayed pivots, scaled and as given
        self._blocks: list[_Retry] = []  # of a field split, in order

    def __del__(self) -> None:
        """Free the scaled copies with the solver, as dolfinx does with what its problems hold."""
        if self._scaled is not None:
            self._scaled.release()

    def __call__(self, solver: Any, b: Any, x: Any) -> None:
        pc = solver.getPC()
        if pc.getType() == "fieldsplit":
            self._each_block(solver)
            return
        if pc.getType() not in ("lu", "cholesky") or pc.getFactorSolverType() != "mumps":
            return
        if self._failed:  # PETSc would keep the factor that failed, whatever the matrix is now
            _drop_factor(solver)
        if self._scaled is not None:
            self._scaled.take(solver)
        if self._margin is None:
            _factorise(solver)  # what the solve does next, and then finds done
        else:
            _set_up(solver, self._margin)
        error, first = _state(pc)
        if self._scaled is not None and error and error not in _TOO_SMALL:
            self._give_back(solver)
            error, first = _state(pc)
        met = _RUN.get()
        if error in _TOO_SMALL and not finite_matrix(solver.getOperators()[1]):
            self._failed = True  # not for want of memory
            if met is not None:
                met.failure = ""
            if self._scaled is not None:
                self._scaled.before(b)
            return
        scaled = 0
        if error in _TOO_SMALL and self._scaled is None and self._scale(solver):
            error, first = _state(pc)
            scaled = 1
        better = error == 0 and self._scaled is None and self._scale_if_better(solver)
        margin = first
        for _ in range(RETRIES):
            if error not in _TOO_SMALL:
                break
            _drop_factor(solver)
            _set_up(solver, 2 * (100 + margin) - 100)
            error, margin = _state(pc)
        self._failed = error != 0
        if error == 0 and margin != first:
            self._margin = margin
            if met is not None:
                met.retried += 1
                met.margin = max(met.margin, margin)
        if met is not None:
            met.scaled += scaled * (error == 0)
            met.delayed += better
            met.failure = _explain(error, margin)
        if self._scaled is not None:
            self._scaled.before(b)

    def _each_block(self, solver: Any) -> None:
        """Factorise the blocks of a field split, up to the first that fails for good.

        PETSc does it after this call, at once for every block, and gives up at the first error.
        """
        _factorise(solver)  # makes the solvers of the blocks and gives them their matrices
        blocks = solver.getPC().getFieldSplitSubKSP()  # a Schur complement uses these too
        while len(self._blocks) < len(blocks):
            self._blocks.append(_Retry())
        for block, retry in zip(blocks, self._blocks, strict=True):
            retry(block, None, None)
            if block.getPC().getFailedReason():
                return  # the next block would clear the reason kept for the error

    def _scale_if_better(self, solver: Any) -> bool:
        """Scale a matrix whose factorisation worked with many delayed pivots; say whether it did.

        Tried once: if that does not leave far fewer (:data:`_FEWER`), the matrix is factorised
        again as it was given, which it is from then on. MUMPS counts over all the processes.
        """
        if self._as_given or self._compared or self._margin is not None:
            return False  # a larger margin was needed: scaling was not worth it
        delayed, rows = _delayed(solver.getPC())
        if delayed < _DELAYED * rows:
            return False
        self._compared = True
        return self._scale(solver, int(_FEWER * delayed))

    def _scale(self, solver: Any, most: int | None = None) -> bool:
        """Factorise with the fields scaled alike; say whether that is what the solver has now.

        Not if they are alike already, nor if the scaled matrix fails in another way, nor in a
        solver that factorises another matrix than its operator (a derivative of low rank is in
        the operator only: :mod:`~.nonlocal_terms`), whose equations are not the matrix's. With
        ``most``, only if it works too, with no more delayed pivots than that.
        """
        if self._as_given:
            return False
        operator, matrix = solver.getOperators()
        if operator.handle != matrix.handle:
            return False
        scales = block_scales(matrix, self._sizes)
        if max(scales) < _WORTH * min(scales):
            return False
        scaled = _Scaled(scales, self._sizes)
        solver.getPC().reset()
        solver.setOperators(matrix)
        scaled.take(solver)
        solver.setUp()
        error, _ = _state(solver.getPC())
        if most is None:
            kept = error == 0 or error in _TOO_SMALL
        else:
            kept = error == 0 and _delayed(solver.getPC())[0] <= most
        if kept:
            self._scaled = scaled
            return True
        solver.getPC().reset()
        solver.setOperators(matrix)
        scaled.release()
        solver.setUp()  # the error to answer with more memory, or the factor it had
        return False

    def _give_back(self, solver: Any) -> None:
        """Factorise the matrix as it was given, from now on."""
        assert self._scaled is not None
        solver.getPC().reset()
        solver.setOperators(self._scaled.given)
        self._scaled.release()
        self._scaled = None
        self._as_given = True
        _factorise(solver)

    def after(self, solver: Any, b: Any, x: Any) -> None:
        """Undo the scaling; PETSc calls it at the end of every solve."""
        if self._scaled is not None:
            self._scaled.after(b, x)


class _Scaled:
    """The system ``(D A D) y = D b`` in the place of ``A x = b`` (module docstring).

    Parameters
    ----------
    scales : sequence of float
        The number of each field.
    sizes : sequence of int
        This process' rows of each field.
    """

    def __init__(self, scales: Sequence[float], sizes: Sequence[int]) -> None:
        import numpy as np

        self._values = np.repeat(np.asarray(scales, dtype=float), sizes)
        self._diagonal: Any = None
        self.given: Any = None
        """The matrix ``A``."""
        self._matrix: Any = None  # D A D
        self._state = -1
        self._right: Any = None

    def take(self, solver: Any) -> None:
        """Give the solver ``D A D`` for the ``A`` it has now, or whose values changed."""
        from mpi4py import MPI
        from petsc4py import PETSc

        given = solver.getOperators()[0]
        if self._matrix is not None and given.handle == self._matrix.handle:
            given = self.given  # assembled again in place, or not
            same = given.stateGet() == self._state
            if given.comm.tompi4py().allreduce(int(same), op=MPI.MIN):  # one answer for all
                return
        if self.given is not None and given.handle == self.given.handle:
            given.copy(self._matrix, structure=PETSc.Mat.Structure.SAME_NONZERO_PATTERN)
        else:
            self.release()
            self.given, self._matrix = given, given.copy()
            self._diagonal = given.createVecLeft()
            self._diagonal.setArray(self._values)
            self._right = self._diagonal.duplicate()
        self._state = given.stateGet()
        self._matrix.diagonalScale(self._diagonal, self._diagonal)
        solver.setOperators(self._matrix)

    def before(self, b: Any) -> None:
        """Turn ``b`` into ``D b``, without what PETSc removes from it with ``A``."""
        b.copy(self._right)
        if kernel := self.given.getTransposeNullSpace():
            kernel.remove(b)
        b.pointwiseMult(b, self._diagonal)

    def after(self, b: Any, x: Any) -> None:
        """Give ``b`` back as it was and turn ``y`` into ``x``."""
        self._right.copy(b)
        x.pointwiseMult(x, self._diagonal)
        if kernel := self.given.getNullSpace():
            kernel.remove(x)

    def release(self) -> None:
        """Free the copies (collective)."""
        for item in (self._matrix, self._diagonal, self._right):
            if item is not None:
                item.destroy()
        self.given = self._matrix = self._diagonal = self._right = None


def _state(pc: Any) -> tuple[int, int]:
    """Return MUMPS' error on any process (0 without one) and its margin, in %."""
    factor = pc.getFactorMatrix()
    return min(int(factor.getMumpsInfog(1)), 0), int(factor.getMumpsIcntl(14))


def _delayed(pc: Any) -> tuple[int, int]:
    """Return the delayed pivots of a factorisation, over all processes, and its rows."""
    factor = pc.getFactorMatrix()
    return int(factor.getMumpsInfog(13)), int(factor.getSize()[0])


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
