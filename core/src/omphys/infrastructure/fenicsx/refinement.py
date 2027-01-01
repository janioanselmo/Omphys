r"""What the round-off of the matrix does to a vector field, measured and taken out (ADR 0089).

A stiff body held only by something far softer moves almost as a rigid one. In the matrix, the row
of a node on its surface adds both stiffnesses, and the digits that decide the motion of the body
are the last ones. Inside a soft block that matters only with contrasts that no pair of materials
has. At the end of a slender soft arm, whose resistance is thousands of times less than that of
the block, it matters for steel on a gel.

**Whether it may happen** is read in the diagonal of the matrix: with less than :data:`CONTRAST`
between its largest and its smallest entry nothing else is done.

**The error is measured**. The residual *assembled from its form*, :math:`R(u; v)`, does not
lose the weak side: the forces of each cell on its nodes balance, and so do their moments. With
:math:`P` the factorised matrix, the last digits lost,

.. math:: \delta = -P^{-1} R(u)

is the error of the solution where :math:`P` still has some digits of the weak side, and is of the
size of the motion itself where it has none. Up to :data:`~.floating_parts.CORRECTED` of the
largest value the solution is left as it is, to the last bit, and the matrix is not looked at
again.

**It is taken out** in a linear problem: :math:`A d = -R(u)` is solved by GMRES, with :math:`P` as
the preconditioner and the product by :math:`A` assembled from the form too. :math:`P^{-1} A`
is the identity but for the few motions whose digits :math:`P` lost (three in the plane and six
in 3D for each body), so it takes about one iteration for each, where plain iterative refinement
diverges. It is repeated until the solution stays. Newton's method and the coupled groups are only
checked, with the limits of :mod:`.floating_parts`.

dolfinx and petsc4py are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.floating_parts import (
    CORRECTED,
    DOUBTFUL,
    MARK,
    ROUNDS,
    WRONG,
    FloatingParts,
    _percent,
    _tied,
)

__all__ = ["CONTRAST", "RefinedSolution"]

CONTRAST = 1.0e3
"""Ratio of the largest to the smallest diagonal entry from which a solution is measured.

Below it, a body at the end of an arm 50 times longer than thick is off by about 2e-5, and one of
200 times by 3e-4."""

ITERATIONS = 60
"""Most iterations of GMRES in one round."""

REDUCED = 1.0e-4
"""What one round leaves of the residual."""

STIFF = 1.0e-2
"""Smallest diagonal entry, relative to the largest, of a node named as of the stiff region."""


class RefinedSolution(FloatingParts):
    """Measures, and takes out, what round-off did to a solution with a vector field.

    The parameters are those of :class:`~.floating_parts.FloatingParts`.
    """

    _clean = False
    _action: list[Any] | None = None
    _direction: list[Any] | None = None

    @property
    def found(self) -> bool:
        """Whether the last matrix has contrasts for which the solution is measured."""
        return self._tied is not None and not self._clean

    def look(self, matrix: Any) -> bool:
        """Return whether the solutions of a matrix are to be measured (collective)."""
        if not matrix.isAssembled():
            return False  # Newton's method had nothing to solve
        if matrix.getAttr(MARK) is self._mark and matrix.stateGet() == self._seen:
            return self.found
        matrix.setAttr(MARK, self._mark)
        self._seen, self._clean = matrix.stateGet(), False
        tied = _tied(matrix)
        largest, smallest = self._ends_of(matrix, tied)
        self._tied = tied if largest >= CONTRAST * smallest else None
        return self.found

    def settle(self, matrix: Any, solver: Any = None) -> None:
        """Take the error out of the present solution of ``matrix``, or check it (collective).

        Parameters
        ----------
        matrix : petsc4py.PETSc.Mat
            The matrix of the solution.
        solver : petsc4py.PETSc.KSP
            What solved it.

        Raises
        ------
        SimulationError
            If the solution is wrong by more than :data:`~.floating_parts.WRONG` and that
            cannot be taken out.
        """
        import numpy as np

        if solver is None or not self.look(matrix):
            return
        size = self._range()[2]
        if size == 0.0:
            return  # a field that is zero everywhere has no error
        left, change = matrix.createVecs()

        def solved(rows: Any) -> Any:
            left.setArray(np.where(self._tied, 0.0, rows))
            solver.solve(left, change)
            if solver.getConvergedReason() < 0:
                raise _NotSolvedError
            return change.getArray().copy()

        try:
            error = solved(-self._rows())
            off = self._largest(error) / size
            if off <= CORRECTED:
                self._clean = True
                return
            where = self._moved(matrix, error)
            if self._correct:
                off = self._refine(solved, error, where)
        except _NotSolvedError:
            self._note((), "the linear solver gave up when the round-off was measured")
            return
        finally:
            left.destroy()
            change.destroy()
        unit = self._context.setup.interface.variables[0].si_symbol
        if self._correct:
            if off > DOUBTFUL:
                self._note(
                    (),
                    f"the {self._field()} of {where}, which only something far softer holds, was "
                    f"lost in the round-off of the matrix by up to {off * size:.3g} {unit}, and "
                    "was corrected with the forces that act there. The stress inside it may still "
                    "be round-off: read it around it",
                    off,
                )
            return
        if off > WRONG:
            raise SimulationError(self._wrong(where, off))
        if off > DOUBTFUL:
            self._note(
                (),
                f"the {self._field()} of {where}, which only something far softer holds, is off "
                f"by about {_percent(off)} of the largest. {self._advice()}",
                off,
            )

    def explain(self, matrix: Any) -> str:
        """Return nothing: a solid that does not converge has more likely reasons."""
        return ""

    def _refine(self, solved: Callable[[Any], Any], error: Any, where: str) -> float:
        """Correct the solution until it stays; return the error there was, over its size."""
        import numpy as np
        from mpi4py import MPI

        start = [u.x.array.copy() for u in self._unknowns]
        last = float("inf")
        for _ in range(ROUNDS):
            step = self._krylov(solved, error)
            self._add(step)
            last = self._largest(step) / (self._range()[2] or 1.0)
            if last <= CORRECTED:
                break
            error = solved(-self._rows())
        else:
            if last > WRONG:
                raise SimulationError(self._wrong(where, last))
            if last > DOUBTFUL:
                self._note(
                    (),
                    f"the round-off of the matrix still leaves the {self._field()} off by about "
                    f"{_percent(last)} of the largest",
                )
        moved = max(
            float(np.abs(u.x.array - values).max(initial=0.0))
            for u, values in zip(self._unknowns, start, strict=True)
        )
        return float(self._comm.allreduce(moved, op=MPI.MAX)) / (self._range()[2] or 1.0)

    def _krylov(self, solved: Callable[[Any], Any], error: Any) -> Any:
        """Return ``d`` with ``P^-1 A d = error``, by GMRES (collective)."""
        import numpy as np
        from mpi4py import MPI

        def dot(a: Any, b: Any) -> Any:
            return self._comm.allreduce(a @ b, op=MPI.SUM)

        size = float(np.sqrt(dot(error, error)))
        if size == 0.0:
            return error
        basis = [error / size]
        columns = np.zeros((ITERATIONS + 1, ITERATIONS))
        target = np.zeros(ITERATIONS + 1)
        target[0] = size
        found = np.zeros(0)
        for k in range(ITERATIONS):
            new = solved(self._product(basis[k]))
            for _ in range(2):  # twice, for the digits of the small motions
                for i, old in enumerate(basis):
                    part = dot(old, new)
                    columns[i, k] += part
                    new = new - part * old
            length = float(np.sqrt(dot(new, new)))
            columns[k + 1, k] = length
            part = columns[: k + 2, : k + 1]
            found = np.linalg.lstsq(part, target[: k + 2], rcond=None)[0]
            rest = float(np.linalg.norm(part @ found - target[: k + 2]))
            if rest <= REDUCED * size or length <= 1e-14 * np.abs(part).max():
                break
            basis.append(new / length)
        return sum(a * v for a, v in zip(found, basis, strict=False))

    def _product(self, values: Any) -> Any:
        """Return the matrix times owned values, assembled from the form (collective)."""
        import ufl
        from dolfinx import fem

        if self._action is None:
            several = isinstance(self._residual, list | tuple)
            rows = list(self._residual) if several else [self._residual]
            directions = [fem.Function(u.function_space) for u in self._unknowns]
            self._direction = directions
            self._action = [
                self._context.form(
                    sum(
                        ufl.derivative(row, u, w)
                        for u, w in zip(self._unknowns, directions, strict=True)
                    )
                )
                for row in rows
            ]
        assert self._direction is not None
        for w, part in zip(self._direction, self._completed(values), strict=True):
            w.x.array[:] = part
        return self._rows(self._action)

    def _moved(self, matrix: Any, error: Any) -> str:
        """Name the stiff regions that the error moves (collective)."""
        import numpy as np

        largest, _ = self._ends_of(matrix, self._tied)
        vector = matrix.getDiagonal()
        stiff = np.abs(vector.getArray()) >= STIFF * largest
        vector.destroy()
        names: list[str] = []
        marks = np.where(stiff & ~self._tied, 1.0, 0.0)
        limit = 0.1 * self._largest(error)
        for u, strong, moved in zip(
            self._unknowns, self._completed(marks), self._completed(error), strict=True
        ):
            size = u.function_space.dofmap.index_map_bs
            nodes = (strong.reshape(-1, size) > 0.5).any(axis=1)
            nodes &= np.abs(moved).reshape(-1, size).max(axis=1) >= limit
            names += self._regions(u, nodes[u.function_space.dofmap.list].all(axis=1))
        return ", ".join(dict.fromkeys(names)) or "'part of the mesh'"

    def _ends_of(self, matrix: Any, tied: Any) -> tuple[float, float]:
        """Return the largest and the smallest diagonal entry of the equations (collective)."""
        import numpy as np
        from mpi4py import MPI

        vector = matrix.getDiagonal()
        values = np.abs(vector.getArray()[~tied])
        vector.destroy()
        ends = np.array([values.max(initial=0.0), -values.min(initial=np.inf)])
        self._comm.Allreduce(MPI.IN_PLACE, ends, op=MPI.MAX)
        return float(ends[0]), float(-ends[1])

    def _largest(self, values: Any) -> float:
        import numpy as np
        from mpi4py import MPI

        return float(self._comm.allreduce(float(np.abs(values).max(initial=0.0)), op=MPI.MAX))

    def _wrong(self, where: str, off: float) -> str:
        return (
            f"the {self._field()} of {where} is wrong by {_percent(off)} of the largest: the "
            f"forces on it do not balance, and only something far softer holds it. "
            f"{self._advice()}"
        )

    def _advice(self) -> str:
        return (
            "Give that region a stiffness closer to that of what holds it: 1e4 times it is "
            "already rigid"
        )


class _NotSolvedError(Exception):
    """The linear solver did not converge."""
