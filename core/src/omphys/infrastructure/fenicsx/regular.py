r"""A block system with a field known only up to a constant, made regular, and its check.

With a velocity prescribed on the whole boundary of a fluid, the constant pressures :math:`k`
are null vectors of the matrix :math:`A`, and of its transpose (a saddle point). MUMPS can look
for the null pivot, but by a threshold that round-off crosses: when it misses the pivot the
solution is usually right, and now and then a wrong field, without an error. Here the matrix is
made regular instead (:class:`Pins`):

.. math::

    \left(A + \sum_i s_i e_i e_i^T\right) x = b, \qquad
    s_i = \sum_j \frac{a_{ji}^2}{|a_{jj}|} \quad (a_{jj} \neq 0),

with one row :math:`i` of each null vector. A :math:`b` for which the singular system has a
solution is orthogonal to each :math:`k`, so :math:`x_i = 0` and :math:`A x = b`: the solution
is one of the singular system's, that with a zero in those rows, whatever :math:`s_i > 0` is.

**The size** :math:`s_i` matters to the factorisation. When the velocities are eliminated, the
rows of the pressure become those of the Schur complement, whose diagonal :math:`s_i` estimates
(:func:`pin_sizes`): about :math:`h^2 / \mu` in 2D, 1e10 for 1e-6 Pa s and cells of 100 m. A
number far below that is lost in their round-off, and the last pivot with it: the matrix is
singular again to the factorisation, and the level of the pressure, the round-off of :math:`b`
over :math:`s_i`, is arbitrary and large. With a one there, Newton's method in such a cavity
sometimes met linear solutions too poor to converge with, by the order in which two processes
added up (2026-12-30).

A linear solve has no residual test of its own with a direct solver. :class:`LinearCheck` gives
it one, relative to the size of the terms of each field's equations.

dolfinx is imported inside the functions.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.blocks import bcs_by_block

__all__ = ["SOLVED", "LinearCheck", "Pins", "first_rows", "pin_newton", "pin_sizes"]

SOLVED = 1.0e-8
"""Largest residual of a linear solve, relative to the terms of the rows of each field. That of
a direct solver is near round-off, whatever the condition of the matrix."""


def first_rows(matrix: Any, kernel: Sequence[Any]) -> list[int]:
    """Return the first nonzero row of each vector (global numbers, the same on every process).

    Collective.
    """
    import numpy as np
    from mpi4py import MPI

    low = matrix.getOwnershipRange()[0]
    rows = []
    for vector in kernel:
        own = np.flatnonzero(vector.getArray(readonly=True))
        first = low + int(own[0]) if len(own) else matrix.getSize()[0]
        rows.append(matrix.comm.tompi4py().allreduce(first, op=MPI.MIN))
    return rows


def pin_sizes(matrix: Any, rows: Sequence[int]) -> list[float]:
    """Return the number to add to the diagonal of each row (module docstring; collective).

    It is one where the column has no entry in a row with a diagonal, as in an empty matrix.
    """
    import numpy as np
    from mpi4py import MPI

    unit, column = matrix.createVecs()
    diagonal = matrix.getDiagonal()
    entries = np.abs(diagonal.getArray(readonly=True))
    low, high = matrix.getOwnershipRange()
    sizes = []
    for row in rows:
        unit.set(0.0)
        if low <= row < high:
            unit.setValue(row, 1.0)
        unit.assemble()
        matrix.mult(unit, column)
        values = column.getArray(readonly=True)
        used = entries > 0
        share = float((values[used] ** 2 / entries[used]).sum())
        size = matrix.comm.tompi4py().allreduce(share, op=MPI.SUM)
        # one for a matrix that is not finite, too: who solves with it says so
        sizes.append(size if 0.0 < size < math.inf else 1.0)
    for vector in (unit, column, diagonal):
        vector.destroy()
    return sizes


class Pins:
    """The numbers that make a singular matrix regular (module docstring).

    Parameters
    ----------
    matrix : petsc4py.PETSc.Mat
        The matrix, assembled or not.
    kernel : sequence of petsc4py.PETSc.Vec
        Its null vectors, with no row in common.
    """

    def __init__(self, matrix: Any, kernel: Sequence[Any]) -> None:
        from petsc4py import PETSc

        self.matrix = matrix
        self.rows = first_rows(matrix, kernel)
        """Global numbers, the same on every process."""
        self.sizes: list[float] = []
        """What :meth:`add` added to the diagonal of each."""
        # the rows of a pressure have no entry on the diagonal
        matrix.setOption(PETSc.Mat.Option.NEW_NONZERO_LOCATION_ERR, False)
        matrix.setOption(PETSc.Mat.Option.NEW_NONZERO_ALLOCATION_ERR, False)

    def add(self) -> None:
        """Add the numbers to the matrix just assembled (collective)."""
        from petsc4py import PETSc

        self.sizes = pin_sizes(self.matrix, self.rows)
        low, high = self.matrix.getOwnershipRange()
        for row, size in zip(self.rows, self.sizes, strict=True):
            if low <= row < high:
                self.matrix.setValue(row, row, size, addv=PETSc.InsertMode.ADD_VALUES)
        self.matrix.assemble()


def pin_newton(problem: Any, kernel: Sequence[Any]) -> None:
    """Make the Jacobian of a ``NonlinearProblem`` of dolfinx regular in every iteration.

    The residual is not changed, so neither is what Newton's method converges to.
    """
    pins = Pins(problem.A, kernel)
    assemble, _, data = problem.solver.getJacobian()[2]

    def jacobian(snes: Any, x: Any, matrix: Any, preconditioner: Any) -> None:
        assemble(snes, x, matrix, preconditioner, **data)
        pins.add()

    problem.solver.setJacobian(jacobian, problem.A, problem.P_mat)


class LinearCheck:
    r"""The residual of a linear block solve, field by field.

    The size of the terms of a row is :math:`|A| (|x| + s) + |b|`, with :math:`s` what the terms
    :math:`|A| |x| + |b|` give over the diagonal: the velocity that they could drive. Without it
    the rows of a fluid at rest, whose terms are round-off, would have no scale. The rows of
    prescribed values are left out: they are in another unit.

    Parameters
    ----------
    spaces : sequence
        The space of each block.
    bcs : sequence
        The Dirichlet conditions.
    label : str
        The physics, for the message.
    """

    def __init__(self, spaces: Sequence[Any], bcs: Sequence[Any], label: str) -> None:
        import numpy as np

        self.label = label
        self._ends = np.cumsum(
            [0] + [s.dofmap.index_map.size_local * s.dofmap.index_map_bs for s in spaces]
        )
        self._free = np.ones(self._ends[-1], dtype=bool)
        for first, end, own in zip(
            self._ends[:-1], self._ends[1:], bcs_by_block(spaces, bcs), strict=True
        ):
            for bc in own:
                rows = bc.dof_indices()[0]
                self._free[first + rows[rows < end - first]] = False
        self._matrix: Any = None
        self._sizes: Any = None
        self._pinned: list[int] = []
        self._added: Any = None

    def measure(self, matrix: Any, pinned: Mapping[int, float]) -> None:
        """Take a new matrix; ``pinned``: what was added to the diagonal, by row. Collective."""
        import numpy as np
        from petsc4py import PETSc

        self.release()
        self._matrix = matrix
        low, high = matrix.getOwnershipRange()
        own = {row - low: size for row, size in pinned.items() if low <= row < high}
        self._pinned = list(own)
        self._added = np.array(list(own.values()))
        start, columns, values = matrix.getValuesCSR()
        self._sizes = PETSc.Mat().createAIJ(
            matrix.getSizes(), csr=(start, columns, np.abs(values)), comm=matrix.comm
        )
        self._sizes.assemble()

    def release(self) -> None:
        """Free the matrix of magnitudes (collective)."""
        if self._sizes is not None:
            self._sizes.destroy()
        self._sizes = None

    def residuals(self, x: Any, b: Any) -> list[float]:
        """Return the residual of each block's rows, relative to their terms (collective)."""
        import numpy as np
        from mpi4py import MPI

        work, terms = self._matrix.createVecs()
        self._matrix.mult(x, terms)
        values = x.getArray(readonly=True)
        left = b.getArray(readonly=True) - terms.getArray(readonly=True)
        left[self._pinned] += self._added * values[self._pinned]  # the row of the singular matrix

        diagonal = self._sizes.getDiagonal()
        entries = diagonal.getArray(readonly=True)
        load = np.abs(b.getArray(readonly=True))
        size = np.abs(values)
        for again in (True, False):
            work.setArray(size)
            self._sizes.mult(work, terms)
            total = terms.getArray(readonly=True) + load
            total[self._pinned] -= self._added * size[self._pinned]
            if again:
                driven = np.zeros_like(total)
                np.divide(total, entries, out=driven, where=self._free & (entries > 0))
                driven[self._pinned] = 0.0
                size = size + driven
        blocks = list(zip(self._ends[:-1], self._ends[1:], strict=True))
        sums = np.array(
            [
                [float((v[a:b][self._free[a:b]] ** 2).sum()) for a, b in blocks]
                for v in (left, total)
            ]
        )
        for vector in (work, terms, diagonal):
            vector.destroy()
        left_over, sizes = np.sqrt(self._matrix.comm.tompi4py().allreduce(sums, op=MPI.SUM))
        return [
            float(r / s) if s > 0 else float(r > 0) for r, s in zip(left_over, sizes, strict=True)
        ]

    def __call__(self, x: Any, b: Any) -> None:
        """Refuse a solution that does not satisfy the equations (collective).

        Raises
        ------
        SimulationError
            If the residual is above :data:`SOLVED`.
        """
        worst = max(self.residuals(x, b))
        if not worst <= SOLVED:
            msg = (
                f"physics {self.label}: the linear solver returned a field that does not satisfy "
                f"the equations (residual {worst:.1e} of their terms, at most {SOLVED:.0e}); no "
                "result is given. Try another mesh size, and check the units and the size of the "
                "properties"
            )
            raise SimulationError(msg)
