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

**A displacement and a pressure solved together** (ADR 0037) are one solution with two units. What
is lost is the motion of the body, so the contrast is read in the rows of the displacement, and
the error is that of the displacement. The pressure is corrected with it: in GMRES, each of the two
counts relative to its own largest value.

**With inertia** (:class:`RefinedMotion`) an error passes to the next step, where the velocity
and the acceleration bring it back. With :math:`A u_{n+1} = F(u_n, v_n, a_n)` what a step
of generalized-alpha solves, the error since the start follows

.. math:: A e_{n+1} = -\bigl(A u_{n+1} - F(u_n + e_n, v_n + \dot e_n, a_n + \ddot e_n)\bigr),

and :math:`\dot e`, :math:`\ddot e` come from :math:`e` by the same formulas as the velocity and
the acceleration from the displacement. That is one residual and one solve a step, and what
decays is not counted. When :math:`e` passes the limit it is added to the three fields alike, and
the step is refined as above.

dolfinx and petsc4py are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.floating_parts import (
    CORRECTED,
    DOUBTFUL,
    FLOOR,
    MARK,
    ROUNDS,
    WRONG,
    FloatingParts,
    _percent,
    _rank,
    _tied,
)
from omphys.infrastructure.fenicsx.mixed import FieldView

if TYPE_CHECKING:
    from omphys.infrastructure.fenicsx.context import FenicsxContext

__all__ = ["CONTRAST", "RefinedMotion", "RefinedSolution", "refined_motion"]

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

GAVE_UP = "the linear solver gave up when the round-off was measured"


class RefinedSolution(FloatingParts):
    """Measures, and takes out, what round-off did to a solution with a vector field.

    The parameters are those of :class:`~.floating_parts.FloatingParts` but ``adds_up``, and
    ``primary``: the sub-space of the vector field, where the only unknown is of a mixed space.
    """

    _clean = False
    _action: list[Any] | None = None
    _direction: list[Any] | None = None

    def __init__(
        self,
        context: FenicsxContext,
        residual: Any,
        unknowns: Sequence[Any],
        options: Mapping[str, Any],
        periodic: Any = None,
        parents: Sequence[Any] = (),
        *,
        correct: bool = True,
        primary: int | None = None,
    ) -> None:
        super().__init__(context, residual, unknowns, options, periodic, parents, correct=correct)
        self._view: FieldView | None = None
        self._primary: Any = None  # which owned values are the vector field's; None: all
        if primary is not None:
            [u] = self._unknowns
            self._view = FieldView(u.function_space, primary, u.name)
            self._primary = self._view.owned(self._ends[-1])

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
        if size == 0.0 or not np.isfinite(size):
            return  # a field that is zero everywhere has no error, one with a NaN has no value
        solved = _Solving(matrix, solver, self._tied)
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
            self._note((), GAVE_UP)
            return
        finally:
            solved.close()
        self._tell(where, off, size)

    def _tell(self, where: str, off: float, size: float) -> None:
        """Say by how much the solution was, or is, off over its size; stop the run if wrong."""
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
            float(np.abs(self._field_of(u.x.array - values)).max(initial=0.0))
            for u, values in zip(self._unknowns, start, strict=True)
        )
        return float(self._comm.allreduce(moved, op=MPI.MAX)) / (self._range()[2] or 1.0)

    def _field_of(self, values: Any) -> Any:
        """Return the vector field's part of the local values of an unknown, ghosts included."""
        return values if self._view is None else values[self._view.dofs]

    def _weights(self, error: Any) -> Any:
        """Return what each owned value counts in the norm of GMRES; ``None``: all alike.

        The auxiliary unknown counts relative to its own largest value, as the field does.
        """
        import numpy as np
        from mpi4py import MPI

        if self._primary is None:
            return None
        ends = np.zeros(2)
        for values in (self._unknowns[0].x.array[: self._ends[-1]], error):
            sizes = np.abs(values)
            ends[0] = max(ends[0], sizes[self._primary].max(initial=0.0))
            ends[1] = max(ends[1], sizes[~self._primary].max(initial=0.0))
        self._comm.Allreduce(MPI.IN_PLACE, ends, op=MPI.MAX)
        if not ends.all():  # no pressure at all: nothing to compare it with
            return None
        return np.where(self._primary, 1.0, (ends[0] / ends[1]) ** 2)

    def _krylov(self, solved: Callable[[Any], Any], error: Any) -> Any:
        """Return ``d`` with ``P^-1 A d = error``, by GMRES (collective)."""
        import numpy as np
        from mpi4py import MPI

        weights = self._weights(error)

        def dot(a: Any, b: Any) -> Any:
            return self._comm.allreduce((a if weights is None else a * weights) @ b, op=MPI.SUM)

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
            dofmap = (u.function_space if self._view is None else self._view.space).dofmap
            size = dofmap.index_map_bs
            nodes = (self._field_of(strong).reshape(-1, size) > 0.5).any(axis=1)
            nodes &= np.abs(self._field_of(moved)).reshape(-1, size).max(axis=1) >= limit
            names += self._regions(u, nodes[dofmap.list].all(axis=1))
        return ", ".join(dict.fromkeys(names)) or "'part of the mesh'"

    def _ends_of(self, matrix: Any, tied: Any) -> tuple[float, float]:
        """Return the largest and the smallest diagonal entry of the equations (collective)."""
        import numpy as np
        from mpi4py import MPI

        vector = matrix.getDiagonal()
        kept = ~tied if self._primary is None else ~tied & self._primary
        values = np.abs(vector.getArray()[kept])
        vector.destroy()
        ends = np.array([values.max(initial=0.0), -values.min(initial=np.inf)])
        self._comm.Allreduce(MPI.IN_PLACE, ends, op=MPI.MAX)
        return float(ends[0]), float(-ends[1])

    def _range(self) -> tuple[float, float, float, float]:
        if self._view is None:
            return super()._range()
        import numpy as np
        from mpi4py import MPI

        values = self._unknowns[0].x.array[: self._ends[-1]][self._primary]
        ends = np.array([(-values).max(initial=-np.inf), values.max(initial=-np.inf)])
        self._comm.Allreduce(MPI.IN_PLACE, ends, op=MPI.MAX)
        low, high = -float(ends[0]), float(ends[1])
        size = max(abs(low), abs(high))
        return low, high, size, max(high - low, FLOOR * size)

    def _largest(self, values: Any) -> float:
        """Return the largest of owned values of the vector field (collective)."""
        import numpy as np
        from mpi4py import MPI

        if self._primary is not None:
            values = values[self._primary]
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


class RefinedMotion(RefinedSolution):
    """Follows, and takes out, what round-off does to a solid with inertia (module docstring).

    The parameters are those of :class:`RefinedSolution`, with the residual of a step; ``motion``
    is the displacement on the space of the velocity, which is not that of the unknown where
    Newton's method solves with a periodic condition.
    """

    def __init__(self, *given: Any, motion: Any, **options: Any) -> None:
        super().__init__(*given, **options)
        self._motion = motion
        self._error: tuple[Any, ...] | None = None  # of u, v and a since the start
        self._peak = 0.0  # largest displacement since the start, in m
        self._removed = 0.0  # what was taken out since the start, in m

    def kept(self) -> Any:
        """Return what a step that is taken back must give back (:meth:`give_back`)."""
        return self._error, self._peak, self._removed

    def give_back(self, kept: Any) -> None:
        """Go back to a state that :meth:`kept` returned."""
        self._error, self._peak, self._removed = kept

    def _tell(self, where: str, off: float, size: float) -> None:
        if not self._correct:
            super()._tell(where, off, size)
            return
        self._removed += off * size  # left alone, each step would start from the last one's error
        if self._removed > DOUBTFUL * size:
            unit = self._context.setup.interface.variables[0].si_symbol
            self._note(
                (),
                f"the {self._field()} of {where}, which only something far softer holds, was "
                f"being lost in the round-off of the matrix, by {self._removed:.3g} {unit} over "
                "the steps, and was corrected at each one with the forces that act there. "
                "The stress inside it may still be round-off: read it around it",
                self._removed / size,
            )

    def _range(self) -> tuple[float, float, float, float]:
        low, high, size, spread = super()._range()
        return low, high, max(size, self._peak), spread

    def follow(
        self,
        matrix: Any,
        solver: Any,
        start: tuple[Any, Any, Any],
        show: Callable[[Any, Any, Any], None],
        rates: Callable[[Any, Any, Any, Any], tuple[Any, Any]],
    ) -> tuple[Any, Any, Any]:
        """Measure the error since the start, and take it out if it matters (collective).

        Parameters
        ----------
        matrix, solver
            Of the step just solved, as in :meth:`settle`.
        start : tuple of array
            Displacement, velocity and acceleration (m, m/s, m/s²) the step started from.
        show : callable
            Writes such a start in the residual of the step.
        rates : callable
            Returns the velocity and the acceleration at the end of the step from the displacement
            there and the start.

        Returns
        -------
        tuple of array
            The start of the step: ``start`` itself, or without its error if the solution had its
            own taken out.

        Raises
        ------
        SimulationError
            As :meth:`settle`.
        """
        import numpy as np

        if not self.look(matrix):
            if self._error is None or not matrix.isAssembled():
                return start
            self._tied = _tied(matrix)  # an error there is goes on, whatever this matrix loses
        size = self._range()[2]
        if size == 0.0 or not np.isfinite(size):
            return start
        self._peak = size
        now = start
        if self._error is not None:
            now = tuple(a + b for a, b in zip(start, self._error, strict=True))
            show(*now)
        solved = _Solving(matrix, solver, self._tied)
        try:
            error = solved(-self._rows())
            off = self._largest(error) / size
            if off <= CORRECTED or not self._correct:
                if now is not start:
                    show(*start)
                moved = self._on_motion(error)
                before = self._error or tuple(0.0 * a for a in start)
                self._error = (moved, *rates(moved, *before))
                if off > DOUBTFUL:
                    self._tell(self._moved(matrix, error), off, size)
                return start
            where = self._moved(matrix, error)
            off = self._refine(solved, error, where)
        except _NotSolvedError:
            show(*start)
            self._note((), GAVE_UP)
            return start
        finally:
            solved.close()
        self._error = None
        self._tell(where, off, size)
        return now

    def _on_motion(self, error: Any) -> Any:
        """Return the values of an error, given by its owned ones, on the space of the motion."""
        from dolfinx import fem

        [u], [values] = self._unknowns, self._completed(error)
        if u.function_space is self._motion.function_space:
            return values
        found = fem.Function(self._motion.function_space)
        owned = self._ends[-1]
        found.x.array[:owned] = values[:owned]
        found.x.scatter_forward()
        return found.x.array


def refined_motion(
    context: FenicsxContext,
    residual: Any,
    unknown: Any,
    motion: Any,
    options: Mapping[str, Any],
    periodic: Any = None,
    *,
    correct: bool,
    primary: int | None = None,
) -> RefinedMotion | None:
    """Return the :class:`RefinedMotion` of a step with inertia; ``None`` if not of a vector."""
    if _rank([unknown], primary) != 1:
        return None
    return RefinedMotion(
        context,
        residual,
        [unknown],
        options,
        periodic,
        correct=correct,
        primary=primary,
        motion=motion,
    )


class _Solving:
    """Solves with a matrix that is factorised, zero in the rows that are no equation."""

    def __init__(self, matrix: Any, solver: Any, tied: Any) -> None:
        self._solver, self._fixed = solver, tied
        self._left, self._change = matrix.createVecs()

    def __call__(self, rows: Any) -> Any:
        """Return the owned values of the solution for the owned ``rows`` (collective)."""
        import numpy as np

        self._left.setArray(np.where(self._fixed, 0.0, rows))
        self._solver.solve(self._left, self._change)
        if self._solver.getConvergedReason() < 0:
            raise _NotSolvedError
        return self._change.getArray().copy()

    def close(self) -> None:
        """Free the PETSc objects."""
        self._left.destroy()
        self._change.destroy()


class _NotSolvedError(Exception):
    """The linear solver did not converge."""
