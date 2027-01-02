r"""The iterative solver of a monolithic block system: each physics solved on its own scale.

GMRES stops when the norm of the whole residual has fallen, and the equations of two physics have
different units: those of a potential in an insulator, in amperes, are 1e-12 of those of a heat in
watts. They were then left as they were, and the run could only warn (ADR 0029, ticket
``FIELDSPLIT_SMALL_ROW``). :class:`BalancedSolver` solves the same system

.. math:: A x = b

with the same preconditioner :math:`M`, but measures the residual :math:`r` with a weight for each
row of blocks:

.. math::

    \| S r \|^2 = \sum_i \frac{\| r_i \|^2}{\ell_i^2}, \qquad
    \ell_i = \max\Bigl( \|b_i\|, \bigl\| \sum_{j \ne i} A_{ij} x_j \bigr\| \Bigr),

where :math:`\ell_i`, the load of a physics, is what drives its equations: its own right-hand side
and what the other fields do to it. Flexible GMRES on :math:`S A M^{-1} S^{-1}` makes that norm
small, so that no block is left behind; neither the matrix nor the preconditioner changes. The
first weights come from :math:`x = M^{-1} b`. The loads are measured again with the solution
found, and where a block does not meet the tolerance on them the solve goes on from there.

The row of a prescribed value reads :math:`x_k = b_k`, in the unit of the field. It is measured in
the unit of the other rows of its block, with the mean of their diagonal.

petsc4py is imported inside the functions.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from itertools import pairwise
from typing import Any

__all__ = ["BalancedSolver"]

ROUNDS = 3
"""Most solves of one system. What is left after them is the round-off of the larger terms;
Newton's method, which called, measures each physics on its own."""

RECHECK = 10.0
"""Largest residual of a block computed again from the matrix, relative to the tolerance."""


class BalancedSolver:
    """Solves the linear systems of a PETSc ``KSP`` of type ``python`` (module docstring).

    It holds no reference to that solver, as :class:`~.saddle.SaddleSolver`.

    Parameters
    ----------
    sizes : sequence of int
        This process' rows of each block.
    fixed : sequence
        The places of each block, among those rows, that hold prescribed values.
    options : Mapping
        PETSc options: those of the preconditioner (``pc_``), the tolerances ``ksp_rtol`` and
        ``ksp_atol``, and ``ksp_gmres_restart``.
    prefix : str
        Prefix of the preconditioner's options.
    prepare : callable
        Called with the ``KSP`` that applies the preconditioner, when it is made.
    """

    def __init__(
        self,
        sizes: Sequence[int],
        fixed: Sequence[Any],
        options: Mapping[str, Any],
        prefix: str,
        prepare: Callable[[Any], None],
    ) -> None:
        import numpy as np

        self._ends = [0]
        for size in sizes:
            self._ends.append(self._ends[-1] + size)
        self._fixed = np.zeros(self._ends[-1], dtype=bool)
        for first, places in zip(self._ends, fixed, strict=False):
            self._fixed[first + np.asarray(places, dtype=np.int64)] = True
        self._options = dict(options)
        self._prefix = prefix
        self._prepare = prepare
        self._tolerance = float(options["ksp_rtol"])
        self._floor = float(options.get("ksp_atol", 0.0)) / self._tolerance
        self._inner: Any = None  # applies the preconditioner
        self._outer: Any = None
        self._rows: _WeightedRows | None = None

    @property
    def preconditioner(self) -> Any:
        """The ``PC`` that is applied, once a system was solved."""
        return self._inner.getPC()

    def install(self, solver: Any) -> None:
        """Make a PETSc ``KSP`` solve with this."""
        solver.setType("python")
        solver.setPythonContext(self)
        solver.getPC().setType("none")

    def destroy(self, _: Any = None) -> None:
        """Free what this holds of PETSc (collective); called by PETSc when it frees the solver.

        Left to Python, under MPI it would stay in PETSc's list of garbage for good.
        """
        for solver in (self._outer, self._inner):
            if solver is not None:
                solver.destroy()
        if self._rows is not None:
            self._rows.factors.destroy()
        self._outer = self._inner = self._rows = None

    def solve(self, solver: Any, b: Any, x: Any) -> None:
        """Solve ``A x = b``; called by PETSc."""
        from petsc4py import PETSc

        reasons = PETSc.KSP.ConvergedReason
        matrix = solver.getOperators()[0]
        x.set(0.0)
        size = b.norm()
        if size == 0.0 or not math.isfinite(size):
            reason = reasons.DIVERGED_NANORINF if size else reasons.CONVERGED_ATOL
            solver.setConvergedReason(reason)
            return
        if self._rows is None:
            self._build(matrix, b)
        assert self._rows is not None
        self._rows.matrix = matrix
        self._inner.setOperators(matrix)
        right, change, left = b.duplicate(), x.duplicate(), b.copy()
        try:
            self._inner.solve(b, change)
            reason, done = int(self._inner.getConvergedReason()), 0
            if reason > 0:
                reason, done = self._go_on(b, x, left, right, change)
        finally:
            self._rows.matrix = None
            for vector in (right, change, left):
                vector.destroy()
        solver.setIterationNumber(done)
        solver.setConvergedReason(reason)

    def _go_on(self, b: Any, x: Any, left: Any, right: Any, change: Any) -> tuple[int, int]:
        """Solve until every block meets the tolerance; return PETSc's reason, the iterations.

        ``left`` holds ``b``, ``change`` the first estimate of the solution; ``right`` is for
        work.
        """
        from petsc4py import PETSc

        assert self._rows is not None
        reasons = PETSc.KSP.ConvergedReason
        sizes = self._mean_diagonals(self._rows.matrix)
        loads = self._loads(b, change, right, sizes)
        reason = done = 0
        for _ in range(ROUNDS):
            self._weigh(loads, sizes)
            right.pointwiseMult(left, self._rows.factors)
            size = right.norm()
            if not all(map(math.isfinite, (size, *loads))):
                return int(reasons.DIVERGED_NANORINF), done
            if size == 0.0:  # solved exactly
                return reason or int(reasons.CONVERGED_ATOL), done
            self._outer.setTolerances(rtol=self._tolerance * min(1.0, 1.0 / size), atol=0.0)
            self._outer.solve(right, change)
            done += int(self._outer.getIterationNumber())
            reason = int(self._outer.getConvergedReason())
            if reason <= 0:
                break
            x.axpy(1.0, change)
            self._rows.matrix.mult(x, left)
            left.aypx(-1.0, b)
            loads = self._loads(b, x, right, sizes)
            if all(
                norm <= RECHECK * self._tolerance * load
                for norm, load in zip(self._norms(left), loads, strict=True)
            ):
                break
        return reason, done

    def _norms(self, vector: Any, fixed: bool = False) -> list[float]:
        """Norm of each block over its free rows, or over those ``fixed`` (collective)."""
        import numpy as np
        from mpi4py import MPI

        values = vector.getArray(readonly=True)
        kept = np.where(self._fixed if fixed else ~self._fixed, values, 0.0)
        squares = np.array([np.dot(kept[a:b], kept[a:b]) for a, b in pairwise(self._ends)])
        return [math.sqrt(s) for s in vector.comm.tompi4py().allreduce(squares, op=MPI.SUM)]

    def _mean_diagonals(self, matrix: Any) -> list[float]:
        """Mean magnitude of the diagonal over the free rows of each block; 1 if zero."""
        import numpy as np
        from mpi4py import MPI

        diagonal = matrix.getDiagonal()
        values = np.abs(diagonal.getArray(readonly=True))
        sums = np.array(
            [
                (values[a:b][~self._fixed[a:b]].sum(), np.count_nonzero(~self._fixed[a:b]))
                for a, b in pairwise(self._ends)
            ]
        )
        diagonal.destroy()
        total = matrix.comm.tompi4py().allreduce(sums, op=MPI.SUM)
        return [float(s / n) if s > 0 else 1.0 for s, n in total]

    def _loads(self, b: Any, x: Any, work: Any, sizes: Sequence[float]) -> list[float]:
        """Return what drives each block at ``x`` (module docstring); never zero."""
        assert self._rows is not None
        loads = []
        own = self._norms(b)
        prescribed = self._norms(b, fixed=True)
        others = x.duplicate()
        for i, (first, end) in enumerate(pairwise(self._ends)):
            x.copy(others)
            others.getArray()[first:end] = 0.0
            self._rows.matrix.mult(others, work)
            load = max(own[i], self._norms(work)[i], sizes[i] * prescribed[i], self._floor)
            loads.append(load if load > 0.0 else sizes[i])
        others.destroy()
        return loads

    def _weigh(self, loads: Sequence[float], sizes: Sequence[float]) -> None:
        """Set the weight of each row."""
        import numpy as np

        assert self._rows is not None
        factors = self._rows.factors.getArray()
        for (first, end), load, size in zip(pairwise(self._ends), loads, sizes, strict=True):
            fixed = self._fixed[first:end]
            factors[first:end] = np.where(fixed, size, 1.0) / load

    def _build(self, matrix: Any, like: Any) -> None:
        """Make the preconditioner and the flexible GMRES."""
        from petsc4py import PETSc

        from omphys.infrastructure.fenicsx.options import options_restored

        inner = self._inner = PETSc.KSP().create(matrix.comm)
        inner.setOptionsPrefix(self._prefix)
        inner.setOperators(matrix)
        with options_restored():
            database = PETSc.Options()
            database.setValue(f"{self._prefix}ksp_type", "preonly")
            for name, value in self._options.items():
                if name.startswith("pc_"):
                    database.setValue(f"{self._prefix}{name}", value)
            inner.setFromOptions()
        self._prepare(inner)
        self._rows = _WeightedRows(like, inner)
        operator = PETSc.Mat().createPython(matrix.getSizes(), self._rows, comm=matrix.comm)
        operator.setUp()
        self._outer = PETSc.KSP().create(matrix.comm)
        self._outer.setOperators(operator)
        operator.destroy()  # the solver keeps it
        self._outer.setType("fgmres")
        self._outer.setGMRESRestart(int(self._options["ksp_gmres_restart"]))
        self._outer.getPC().setType("python")
        self._outer.getPC().setPythonContext(self._rows)


class _WeightedRows:
    """``S A`` as a PETSc shell matrix, and ``M^-1 S^-1`` as its preconditioner."""

    def __init__(self, like: Any, inner: Any) -> None:
        self.factors = like.duplicate()
        """The weights, the diagonal of ``S``."""
        self.matrix: Any = None
        """``A``, during a solve."""
        self._inner = inner

    def mult(self, _: Any, x: Any, y: Any) -> None:
        """Multiply; called by PETSc."""
        self.matrix.mult(x, y)
        y.pointwiseMult(y, self.factors)

    def apply(self, _: Any, r: Any, z: Any) -> None:
        """Apply the preconditioner; called by PETSc."""
        plain = r.duplicate()
        plain.pointwiseDivide(r, self.factors)
        self._inner.solve(plain, z)
        plain.destroy()
