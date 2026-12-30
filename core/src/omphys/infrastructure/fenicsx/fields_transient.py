r"""Transient steps of a physics with several fields (ADR 0033, decision 5).

The block system of :mod:`~omphys.infrastructure.fenicsx.fields` with the mass
:math:`m` of its *evolving* fields (the velocity of a flow); the others are
*algebraic* (the pressure, a Lagrange multiplier) and have no time derivative, so the
system is differential-algebraic. Every term but the derivative is taken at the new
instant :math:`t_{n+1}`: the algebraic fields and the constraint are never averaged.
With :math:`\Delta t = t_{n+1} - t_n` and :math:`\omega = \Delta t / (t_n - t_{n-1})`:

.. math::

    \frac{1}{\Delta t} m(c_0 u^{n+1} - c_1 u^n + c_2 u^{n-1}, v)
    + a(u^{n+1}, v) + N(u^{n+1}; v) = L(v; t_{n+1})

- **Backward Euler** (order 1): :math:`c = (1, 1, 0)`.
- **BDF2** (order 2, one solve per step, damps the high frequencies):
  :math:`c = \left(\frac{1 + 2\omega}{1 + \omega}, 1 + \omega,
  \frac{\omega^2}{1 + \omega}\right)`. Its first step is backward Euler, whose local
  error is of second order, so the whole keeps the order 2. Steps may grow by at most
  :data:`MAX_RATIO` (variable-step BDF2 is zero-stable below :math:`1 + \sqrt 2`).

**The start** must satisfy the constraint: a velocity with a discrete divergence, or
other values than the essential conditions, would leave a pressure of the order of
:math:`1/\Delta t` in the first steps. :meth:`FieldStepper.start` therefore replaces the
given fields by the nearest ones, in the norm of :math:`m`, that satisfy the algebraic
rows and the essential conditions at the start:

.. math::

    m(w, v) + a_{01}(\varphi, v) = m(u_0, v), \qquad a_{10}(w, q) = L_1(q; t_0).

For data that satisfy them this changes the interpolation error only; :attr:`moved`
tells how much. With zero conditions it cannot raise the energy :math:`m(u, u) / 2`.

**The algebraic fields at the start** are not data: they follow from the velocity, the
loads and the rate of the essential conditions at that instant. They are those of a
backward Euler step of :data:`PROBE_STEP` times the first step, from the projected
start, which is an approximation of first order in that tiny step.

**Adaptive steps** (ADR 0023: same controller and tolerances). The local error is the
distance to an explicit prediction :math:`u_p`, the polynomial through the last values
(two for backward Euler, three for BDF2), scaled by the leading terms of the two errors
(Milne's device):

.. math::

    e = \frac{E}{E + E_p} \, \|u^{n+1} - u_p\|_\infty, \qquad
    E_1 = \frac{\Delta t^2}{2}, \quad
    E_2 = \frac{\Delta t^2 (\Delta t + \Delta t_1)}{6 c_0},

with :math:`E_p` the same product of distances for the prediction. It costs no other
solve. Without history (the first step) the error is found by step doubling, as for a
physics with one field. Only the evolving fields are measured: the error of the
algebraic ones follows theirs.

dolfinx is imported inside the functions.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from itertools import pairwise
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.study import (
    SolverSettings,
    StepController,
    StepStatistics,
    TimeScheme,
    Transient,
)
from omphys.infrastructure.fenicsx import progress
from omphys.infrastructure.fenicsx.blocks import bcs_by_block
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.direct import out_of_memory, retry_with_more_memory
from omphys.infrastructure.fenicsx.elimination import ReducedMatrix
from omphys.infrastructure.fenicsx.fields import (
    FieldControl,
    FieldForms,
    accept_line_search_stop,
    attach_constant,
    stationary_residuals,
    term_norms,
    term_scales,
)
from omphys.infrastructure.fenicsx.nonlinear import (
    ADVICE,
    NewtonSolver,
    NewtonStatistics,
    newton_options,
)
from omphys.infrastructure.fenicsx.not_finite import WHAT_TO_CHECK, rows_not_finite, said_of
from omphys.infrastructure.fenicsx.regular import LinearCheck, Pins
from omphys.infrastructure.fenicsx.saddle import SaddleSolver, linear_options
from omphys.infrastructure.fenicsx.symmetric import SymmetricFactor

__all__ = ["FieldStepper", "bdf2_weights", "march", "project_fields", "stepping_forms"]

SCHEMES = {TimeScheme.BACKWARD_EULER: 1, TimeScheme.BDF2: 2}
"""Order of each scheme of a physics with several fields (``SEVERAL_FIELDS_SCHEMES``)."""

MAX_RATIO = 2.0
"""Largest growth of one BDF2 step over the last, below the limit ``1 + sqrt(2)``."""

PROBE_STEP = 1.0e-4
"""Step, relative to the first one, that gives the algebraic fields at the start."""

Levels = list[tuple[float, list[Any]]]
"""Accepted instants (s) and the values of every field there, the last one at the end."""


def bdf2_weights(ratio: float) -> tuple[float, float, float]:
    r"""Weights :math:`c` of BDF2 for a step ``ratio`` times the one before (module docstring).

    >>> bdf2_weights(1.0)
    (1.5, 2.0, 0.5)
    """
    return (1 + 2 * ratio) / (1 + ratio), 1 + ratio, ratio**2 / (1 + ratio)


def stepping_forms(
    forms: FieldForms,
    weights: tuple[Any, Any, Any | None],
    old: Sequence[Any],
    older: Sequence[Any],
) -> FieldForms:
    """Return the block system of a step: ``forms`` and the time difference of its fields.

    Parameters
    ----------
    forms : FieldForms
        The block system, with its ``mass``.
    weights : tuple
        The factors, in 1/s, of the new level and of the two before it (module docstring);
        ``None`` for the last leaves its term out.
    old, older : sequence
        The functions that hold every field at those two levels.

    Raises
    ------
    SimulationError
        If the formulation gives no mass.
    """
    import ufl

    if forms.mass is None:
        msg = "the formulation gives no mass of its fields, so it has no transient steps"
        raise SimulationError(msg)
    new, last, before = weights
    a = [list(row) for row in forms.a]
    L = list(forms.L)  # noqa: N806
    for i, mass in enumerate(forms.mass):
        if mass is None:
            continue
        a[i][i] = new * mass if a[i][i] is None else new * mass + a[i][i]
        L[i] = L[i] + last * ufl.action(mass, old[i])
        if before is not None:
            L[i] = L[i] - before * ufl.action(mass, older[i])
    schur = None if forms.schur is None else replace(forms.schur, rate=new)
    return replace(forms, a=a, L=L, advice=ADVICE, schur=schur)


def project_fields(
    context: FenicsxContext,
    forms: FieldForms,
    u: list[Any],
    options: Mapping[str, Any],
    prefix: str,
) -> float:
    """Project the evolving fields in ``u`` (module docstring); return their relative change."""
    import ufl
    from dolfinx import fem

    mass = forms.mass
    assert mass is not None
    evolving = [i for i, m in enumerate(mass) if m is not None]
    given = [fem.Function(V) for V in forms.spaces]
    for target, source in zip(given, u, strict=True):
        target.x.array[:] = source.x.array
    a = [
        [mass[i] if i == j else (None if i in evolving and j in evolving else block)
         for j, block in enumerate(row)]
        for i, row in enumerate(forms.a)
    ]  # fmt: skip
    load = [ufl.action(mass[i], given[i]) if i in evolving else L for i, L in enumerate(forms.L)]
    schur = forms.schur
    if schur is not None:  # the mass alone, without its rate
        schur = replace(schur, viscous=None, transport=None, rate=1.0)
    system = FieldForms(
        forms.names,
        forms.spaces,
        a,
        load,
        forms.bcs,
        constant=forms.constant,
        constant_parts=forms.constant_parts,
        constraint=forms.constraint,
        schur=schur,
    )
    problem = _LinearSteps(context, system, u, options, prefix)
    try:
        problem.solve(reassemble=True)
    finally:
        problem.close()
    moved = size = 0.0
    for i in evolving:
        change = fem.Function(forms.spaces[i])
        change.x.array[:] = u[i].x.array - given[i].x.array
        moved += _norm(context, mass[i], change)
        size += max(_norm(context, mass[i], f) for f in (u[i], given[i]))
    return moved / size if size > 0 else 0.0


class FieldStepper:
    """Advance the fields of a block system by backward Euler and BDF2 steps.

    :meth:`advance` solves a step without accepting it; :meth:`accept` adds it to the
    history the next steps use. The functions :attr:`u` hold the last solve.

    Parameters
    ----------
    context : FenicsxContext
        The context the forms were built with; its ``time`` follows the steps.
    forms : FieldForms
        The block system, with its ``mass``.
    solver : SolverSettings
        Tolerances of Newton's method.
    options : mapping
        PETSc options of the linear solver.
    prefix : str
        PETSc options prefix, unique per step of the study.
    order : int
        1 (backward Euler) or 2 (BDF2).

    Raises
    ------
    SimulationError
        If the formulation gives no mass.
    """

    def __init__(
        self,
        context: FenicsxContext,
        forms: FieldForms,
        solver: SolverSettings,
        options: Mapping[str, Any],
        prefix: str,
        order: int,
    ) -> None:
        from dolfinx import default_scalar_type, fem

        self.context = context
        self.forms = forms
        self.solver = solver
        self.options = dict(options)
        self.prefix = prefix
        self.order = order
        self.evolving = [i for i, m in enumerate(forms.mass or []) if m is not None]
        self.u = [fem.Function(V, name=n) for V, n in zip(forms.spaces, forms.names, strict=True)]
        self.old = [fem.Function(V) for V in forms.spaces]
        self.older = [fem.Function(V) for V in forms.spaces]
        self._weights = [
            fem.Constant(context.mesh, default_scalar_type(v)) for v in (1.0, 1.0, 0.0)
        ]
        new, last, before = self._weights
        self.system = stepping_forms(forms, (new, last, before), self.old, self.older)
        self.residuals = stationary_residuals(self.system, self.u)
        self.levels: Levels = []
        self.moved = 0.0
        """Change of the evolving fields by :meth:`start`, relative to their size."""
        self.continuation = True
        """Whether a failed Newton solve may fall back to its continuation."""
        self._newton: NewtonSolver | None = None
        self._control: FieldControl | None = None
        self._linear: _LinearSteps | None = None
        self._terms: Callable[[], list[float]] | None = None

    @property
    def statistics(self) -> NewtonStatistics:
        """Newton's counts over every solve; empty for a linear physics."""
        return NewtonStatistics() if self._newton is None else self._newton.statistics

    @property
    def now(self) -> float:
        """The last accepted instant, in s."""
        return self.levels[-1][0]

    def close(self) -> None:
        """Free the solvers (collective)."""
        if self._newton is not None:
            self._newton.close()
        if self._linear is not None:
            self._linear.close()

    # ------------------------------------------------------------------ start

    def start(self, at: float, first: float) -> None:
        """Make the fields consistent at the start and begin the history with them.

        Parameters
        ----------
        at : float
            Start of the span, in s; :attr:`u` holds the given values there.
        first : float
            The first step, in s, that sets the scale of the probe step.
        """
        self._set_time(at)
        self.moved = project_fields(
            self.context, self.forms, self.u, self.options, f"{self.prefix}start_"
        )
        self.accept(at)
        projected = self.levels[0][1]
        self._solve(at + PROBE_STEP * first, PROBE_STEP * first, 1)
        self._settle()
        found = self.values()
        for i in self.evolving:
            found[i] = projected[i]
        self.levels = [(at, found)]
        self._set_time(at)
        self.restore(found)

    # ------------------------------------------------------------------ steps

    def advance(self, new: float) -> int:
        """Solve the step from the last accepted instant to ``new`` (s); return its order.

        Raises
        ------
        SimulationError
            If the solve fails.
        """
        dt = new - self.now
        order = min(self.order, len(self.levels))
        self._solve(new, dt, order)
        self._settle()
        return order

    def accept(self, at: float) -> None:
        """Add the fields in :attr:`u` to the history, as those of the instant ``at`` (s)."""
        self.levels = [*self.levels[-2:], (at, self.values())]

    def values(self) -> list[Any]:
        """Copy of the values of every field, ghosts included."""
        return [f.x.array.copy() for f in self.u]

    def restore(self, values: Sequence[Any]) -> None:
        """Put values of :meth:`values` back into :attr:`u`."""
        for function, array in zip(self.u, values, strict=True):
            function.x.array[:] = array

    def _set_time(self, at: float) -> None:
        self.context.time.value = at
        self.context.update()
        if self.forms.update is not None:
            self.forms.update()

    def _settle(self) -> None:
        if self.forms.settle is not None:
            self.forms.settle(self.u)

    def _solve(self, new: float, dt: float, order: int) -> None:
        """Solve a step of ``dt`` seconds to ``new`` with the scheme of ``order``."""
        self._set_time(new)
        last = self.levels[-1][1]
        weights = (1.0, 1.0, 0.0)
        if order == 2:
            weights = bdf2_weights(dt / (self.now - self.levels[-2][0]))
            for function, array in zip(self.older, self.levels[-2][1], strict=True):
                function.x.array[:] = array
        for function, array in zip(self.old, last, strict=True):
            function.x.array[:] = array
        changed = False
        for constant, weight in zip(self._weights, weights, strict=True):
            value = weight / dt
            changed = changed or abs(float(constant.value) - value) > 1e-12 * abs(value)
            constant.value = value
        if self.forms.nonlinear is None:
            if self._linear is None:
                self._linear = _LinearSteps(
                    self.context, self.system, self.u, self.options, self.prefix
                )
                changed = True
            self._linear.solve(reassemble=changed)
            return
        guess = self._extrapolated(new, 2) if len(self.levels) > 1 else last
        self.restore(guess)
        self._solve_newton()

    def _solve_newton(self) -> None:
        """Solve the nonlinear step from the values in :attr:`u`."""
        by_field = bcs_by_block(self.forms.spaces, self.forms.bcs)
        for function, fixed in zip(self.u, by_field, strict=True):
            for bc in fixed:
                bc.set(function.x.array)
        if self._newton is None:
            schur = self.system.schur
            saddle = None if schur is None else SaddleSolver(self.context, self.system, self.u[0])
            self._control = FieldControl(
                self.system, term_scales(self.context, self.system, self.u), saddle
            )
            self._newton = NewtonSolver(
                self.residuals,
                self.u,
                self.forms.bcs,
                newton_options(self.solver, linear_options(schur, self.options)),
                self.prefix,
                self.context.entity_maps,
                [self.context.dx()] * len(self.u),
                self.context.mesh,
                preconditioner=self._control,
                constraint=self.forms.constraint,
            )
        assert self._control is not None
        if self.system.schur is not None:  # its floors are not round-off, and the terms follow dt
            if self._terms is None:
                self._terms = term_norms(self.context, self.system, self.u)
            self._control.rescale(self._terms())
        self._newton.continuation = self.continuation and self.system.schur is None
        self._newton.solve()
        accept_line_search_stop(self._newton, self.system, self._control)

    # -------------------------------------------------------------- estimates

    def _extrapolated(self, at: float, points: int) -> list[Any]:
        """Values at ``at`` (s) of the polynomial through the last ``points`` levels."""
        levels = self.levels[-points:]
        weights = []
        for j, (tj, _) in enumerate(levels):
            others = [tk for k, (tk, _) in enumerate(levels) if k != j]
            weights.append(math.prod((at - tk) / (tj - tk) for tk in others))
        return [
            sum(w * values[i] for w, (_, values) in zip(weights, levels, strict=True))
            for i in range(len(self.u))
        ]

    def estimate(self, new: float, order: int) -> tuple[float, float]:
        """Local error of the step just solved, and the size of the field (max norms, global).

        Needs ``order + 1`` accepted levels (module docstring).
        """
        assert len(self.levels) > order
        distances = [new - t for t, _ in self.levels[-(order + 1) :]][::-1]  # nearest first
        dt = distances[0]
        predicted = math.prod(distances) / math.factorial(order + 1)
        if order == 1:
            own = dt**2 / 2
        else:
            own = dt**2 * distances[1] / (6 * bdf2_weights(dt / (distances[1] - dt))[0])
        difference, size = self.compare(self._extrapolated(new, order + 1))
        return difference * own / (own + predicted), size

    def compare(self, values: Sequence[Any]) -> tuple[float, float]:
        """Largest difference of the evolving fields from ``values``, and their largest value."""
        import numpy as np
        from mpi4py import MPI

        start = self.levels[-1][1]
        found = [0.0, 0.0]
        for i in self.evolving:
            dofmap = self.forms.spaces[i].dofmap
            owned = slice(dofmap.index_map.size_local * dofmap.index_map_bs)
            now = self.u[i].x.array[owned]
            found[0] = max(found[0], np.max(np.abs(now - values[i][owned]), initial=0.0))
            for array in (now, start[i][owned]):
                found[1] = max(found[1], np.max(np.abs(array), initial=0.0))
        norms = np.empty(2)
        self.context.mesh.comm.Allreduce(np.array(found), norms, op=MPI.MAX)
        return float(norms[0]), float(norms[1])


def _norm(context: FenicsxContext, mass: Any, function: Any) -> float:
    """Norm ``sqrt(m(f, f))`` of a function (collective)."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    form = context.form(ufl.action(ufl.action(mass, function), function))
    total = context.mesh.comm.allreduce(float(fem.assemble_scalar(form)), op=MPI.SUM)
    return math.sqrt(max(total, 0.0))


class _LinearSteps:
    """A linear block system solved many times, its matrix factorised when it changes.

    The matrix is assembled again when asked to, or at every solve if the bilinear form
    depends on time.
    """

    def __init__(
        self,
        context: FenicsxContext,
        forms: FieldForms,
        u: list[Any],
        options: Mapping[str, Any],
        prefix: str,
    ) -> None:
        from dolfinx.fem.petsc import LinearProblem

        self.context = context
        self.forms = forms
        self.u = u
        self.problem = LinearProblem(
            forms.a,
            forms.L,
            bcs=forms.bcs,
            u=u,
            petsc_options=dict(linear_options(forms.schur, options)),
            petsc_options_prefix=prefix,
            entity_maps=context.entity_maps or None,
            kind="mpi",
        )
        self._saddle = None
        if forms.schur is None:
            retry_with_more_memory(self.problem.solver, forms.spaces)
        else:
            self._saddle = SaddleSolver(context, forms)
            self._saddle.install(self.problem.solver)
        self._reduced = None
        if forms.constraint is not None:  # periodic sides (ADR 0052)
            self._reduced = ReducedMatrix(self.problem.A, self.problem.a, forms.constraint)
            self._state = self.problem.x.duplicate()
            self.problem.solver.setOperators(self._reduced.matrix)
        self._kernel = None
        self._pins: Pins | None = None
        if forms.constant is not None:
            matrix = self.problem.A if self._reduced is None else self._reduced.matrix
            self._kernel = attach_constant(
                matrix,
                forms.spaces,
                forms.constant,
                forms.constant_parts,
                forms.constraint,
                singular=self._saddle is not None,
            )
            if self._reduced is not None:
                self._reduced.pin(self._kernel[1])
            elif self._saddle is None:
                self._pins = Pins(self.problem.A, self._kernel[1])
        self._factor = SymmetricFactor(self.problem.solver) if forms.symmetric else None
        self._check = LinearCheck(forms.spaces, forms.bcs, str(context.setup.label))
        self._measured = False
        clock = vars(context).get("time")
        self.varies = any(
            c is clock for row in forms.a for block in row if block is not None
            for c in block.constants()
        )  # fmt: skip

    def close(self) -> None:
        """Drop the null space and the check; the problem frees its own objects."""
        self._kernel = None
        self._check.release()
        if self._factor is not None:
            self._factor.release()

    def solve(self, *, reassemble: bool) -> None:
        """Solve into the functions ``u``.

        Raises
        ------
        SimulationError
            If the linear solver fails, or its solution does not satisfy the equations.
        """
        import numpy as np
        from dolfinx.fem import bcs_by_block, extract_function_spaces, petsc
        from mpi4py import MPI
        from petsc4py import PETSc

        problem = self.problem
        if reassemble or self.varies:
            problem.A.zeroEntries()
            petsc.assemble_matrix(problem.A, problem.a, bcs=self.forms.bcs)
            problem.A.assemble()
            if self._reduced is not None:
                self._reduced.update()
            elif self._pins is not None:
                self._pins.add()
            if self._factor is not None:
                self._factor.update(problem.A if self._reduced is None else self._reduced.matrix)
            self._measured = False
        with problem.b.localForm() as local:
            local.set(0.0)
        petsc.assemble_vector(problem.b, problem.L)
        columns = bcs_by_block(extract_function_spaces(problem.a, 1), self.forms.bcs)
        petsc.apply_lifting(problem.b, problem.a, bcs=columns)
        problem.b.ghostUpdate(PETSc.InsertMode.ADD, PETSc.ScatterMode.REVERSE)
        rows = bcs_by_block(extract_function_spaces(problem.L), self.forms.bcs)
        petsc.set_bc(problem.b, rows)
        x = problem.x
        if self._reduced is None:
            problem.solver.solve(problem.b, x)
            right = problem.b
        else:
            x, right = self._solve_reduced(self._reduced)
        x.ghostUpdate(PETSc.InsertMode.INSERT, PETSc.ScatterMode.FORWARD)
        petsc.assign(x, self.u)
        reason = problem.solver.getConvergedReason()
        finite = all(bool(np.isfinite(f.x.array).all()) for f in self.u)
        finite = self.context.mesh.comm.allreduce(finite, op=MPI.LAND)
        if reason < 0 or not finite:
            matrix = problem.A if self._reduced is None else self._reduced.matrix
            if found := rows_not_finite(self.forms.spaces, matrix, right):
                msg = (
                    "a value that is not a number (NaN) or is infinite in "
                    f"{said_of([self.forms.names[i] for i in found])}; {WHAT_TO_CHECK}"
                )
                raise SimulationError(msg)
            msg = f"linear solver did not converge (PETSc reason {reason})"
            if self._saddle is None and not out_of_memory(problem.solver):
                msg += "; the system may be singular: check the boundary conditions"
            raise SimulationError(msg)
        if self._saddle is not None:
            return  # it computed the residual again
        if not self._measured:
            if self._reduced is not None:
                self._check.measure(self._reduced.matrix, self._reduced.pinned)
            else:
                pins = self._pins
                added = {} if pins is None else dict(zip(pins.rows, pins.sizes, strict=True))
                self._check.measure(problem.A, added)
            self._measured = True
        self._check(problem.x, right)

    def _solve_reduced(self, reduced: ReducedMatrix) -> tuple[Any, Any]:
        """Solve ``P^T A P y = P^T (b - A g)`` (``elimination``).

        Return ``P y + g`` and the right-hand side.
        """
        problem, elimination = self.problem, reduced.elimination
        elimination.refresh()
        rows = problem.b.duplicate()
        if elimination.offset is None:
            problem.b.copy(rows)
        else:
            problem.A.mult(elimination.offset, rows)
            rows.aypx(-1.0, problem.b)
        right = problem.b.duplicate()
        elimination.matrix.multTranspose(rows, right)
        problem.solver.solve(right, problem.x)
        elimination.expand(problem.x, self._state)
        rows.destroy()
        return self._state, right


def march(
    stepper: FieldStepper,
    step: Transient,
    write: Callable[[float], None],
    observe: Callable[[float], None],
) -> StepStatistics | None:
    """Integrate over the span of a transient step.

    Parameters
    ----------
    stepper : FieldStepper
        The fields; :attr:`FieldStepper.u` holds the given start.
    step : Transient
        Time span, output frequency and, with ``adaptive``, the error control: the
        instants of the span are then output instants, hit exactly.
    write : callable
        Called with the time (s) at the start, every ``output_every`` instants of the span
        and at the end.
    observe : callable
        Called with the time (s) at the start and after every accepted step.

    Returns
    -------
    StepStatistics or None
        The counts of adaptive steps.

    Raises
    ------
    SimulationError
        If a solve fails, or the step falls below the smallest allowed.
    """
    times = step.span.times
    controller = None
    first = times[1] - times[0]
    if step.adaptive is not None:
        controller = StepController(step.adaptive, step.span.step.si_value, step.span.duration)
        stepper.continuation = False  # a step that fails is retried smaller (ADR 0023)
        first = min(first, controller.step)
    stepper.start(times[0], first)
    observe(times[0])
    write(times[0])
    last = len(times) - 1
    for number, (old, new) in enumerate(pairwise(times), start=1):
        if controller is None:
            stepper.advance(new)
            stepper.accept(new)
            progress.time_step(number, last, new, new - old, times[-1])
            observe(new)
        else:
            for at, dt in _adaptive_steps(stepper, controller, new):
                progress.time_step(controller.statistics.accepted, None, at, dt, times[-1])
                observe(at)
        if number % step.output_every == 0 or number == last:
            write(new)
    return None if controller is None else controller.statistics


def _adaptive_steps(
    stepper: FieldStepper, controller: StepController, target: float
) -> Iterable[tuple[float, float]]:
    """Take adaptive steps up to ``target`` (s); yield the end and size of each accepted one."""
    while stepper.now < target:
        now = stepper.now
        new = controller.propose(now, target)
        if len(stepper.levels) > 1:
            longest = MAX_RATIO * (now - stepper.levels[-2][0])
            if stepper.order == 2 and new - now > longest * (1 + 1e-9):
                new = now + longest
        dt = new - now
        kept = stepper.levels
        try:
            order, error, size = _attempt(stepper, new)
        except SimulationError as failure:
            stepper.levels = kept
            controller.fail(dt)
            if controller.exhausted and not stepper.continuation:
                stepper.continuation = True  # last resort, one attempt at min_step
                controller.step = controller.min_step
                continue
            if controller.exhausted:
                msg = (
                    f"adaptive time step fell below min_step ({controller.min_step:g} s) at "
                    f"t = {now:g} s after a failed solve: {failure}"
                )
                raise SimulationError(msg) from failure
            continue
        stepper.continuation = False
        relative = controller.relative_error(error, size)
        if controller.judge(dt, relative, order):
            stepper.accept(new)
            yield new, dt
            continue
        stepper.levels = kept
        if controller.exhausted:
            msg = (
                f"adaptive time step fell below min_step ({controller.min_step:g} s) at "
                f"t = {now:g} s: the error estimate {relative:.3g} stays above the tolerance "
                f"{controller.tolerance:g}"
            )
            raise SimulationError(msg)


def _attempt(stepper: FieldStepper, new: float) -> tuple[int, float, float]:
    """Solve one adaptive step; return its order, its error and the size of the field.

    Without the history a prediction needs, the step is taken twice: whole, and as two
    halves, whose middle joins the history.
    """
    if len(stepper.levels) > stepper.order:
        order = stepper.advance(new)
        error, size = stepper.estimate(new, order)
        return order, error, size
    now = stepper.now
    middle = now + (new - now) / 2
    order, stepper.order = stepper.order, 1
    try:
        stepper.advance(new)
        whole = stepper.values()
        stepper.advance(middle)
        stepper.accept(middle)
        stepper.advance(new)
    finally:
        stepper.order = order
    difference, size = stepper.compare(whole)
    return 1, difference, size
