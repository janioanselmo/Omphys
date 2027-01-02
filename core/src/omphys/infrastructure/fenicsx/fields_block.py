r"""A monolithic group with a physics of several fields (ADR 0018, ADR 0033).

The flow of a fluid together with the temperature it carries and is driven by: one Newton's
method for the velocity, the pressure and the temperature. The block system has one row and one
column per *field*; a physics (:class:`~omphys.infrastructure.fenicsx.coupled._Member`) with
several fields brings several, and UFL derives every block of the Jacobian, those between a
field of the flow and the temperature included. The groups without such a physics keep
:class:`~omphys.infrastructure.fenicsx.coupled._Block`.

**Scale of the rows.** The momentum equations are in newton and the heat equation in watt, and
the line search of Newton's method measures all of them together: unscaled, the largest unit
decides which steps are cut. Each physics' rows are therefore divided by a constant, chosen at
the start of every solve: the size of the terms of its momentum equations for a flow, the
residual at the start for a physics with one field. That changes neither the solution nor a full
Newton step. Measured (27/12/2026, a side-heated cavity with 40 cells per side): 8 iterations
instead of 12 at a Rayleigh number of 1e5, 10 with and without it at 1e6. If the scaled solve
fails, the second attempt, and the continuation after it, have the rows as they are: at 1e7 the
continuation reached the solution so (82 pseudo-steps and more than a thousand iterations), and
not in 100 with the rows scaled, nor with a pseudo-time step of its own for each field.

**Convergence** is that of the segregated loop, tested at each Newton iteration instead of each
sweep (:class:`_GroupTest`), with ``solver.relative_tolerance``: for every physics,

- the residual of its rows, on the scale of
  :meth:`~omphys.infrastructure.fenicsx.coupled._Member.judged` (the row alone, in its own unit);
- and the change of its field over the iteration.

Both, because the scale of a row is not always that of its terms: that of a temperature, from
its prescribed values, is hundreds of kelvin where the walls differ by one. An algebraic field
(a pressure) is not judged, as in the loop: its row is linear and holds to round-off after the
first full step, and the momentum equations contain it.

**A pressure known up to a constant** gives the block matrix the null space of the flow on its
own, padded with zeros. That needs a pressure that no other physics of
the group reads: the validation refuses one that does
(:meth:`~omphys.domain.model.SimulationModel.coupled_fields_refusal`).

**A field solved in a mixed space** (:class:`~.mixed_member.MixedMember`, ADR 0037) is one
block with two kinds of rows, forces and volumes. No constant makes them comparable from the
start (both are zero in a body at the reference temperature), so a group with one takes full
Newton steps, as that physics does on its own, and its rows are judged by kind. The balance of a
body whose pressure is known up to a constant is taken again at every evaluation, because it
reads the other fields; its derivative, of rank one per body, is added to the Jacobian as that of
a non-local term (:mod:`~.nonlocal_terms`).

The first solve of a stationary step starts from the linear part of the flow (Stokes flow) with
the other fields as they start; those of a transient step from the last instants. Direct linear
solver only. dolfinx is imported inside the functions.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from functools import partial
from itertools import accumulate
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.blocks import bcs_by_block, block_norms
from omphys.infrastructure.fenicsx.context import LowRankJacobian
from omphys.infrastructure.fenicsx.coupled import (
    CouplingStatistics,
    _accept,
    _Block,
    _data_scales,
    _Member,
    _pointwise,
    _row_scales,
    reported_residuals,
)
from omphys.infrastructure.fenicsx.fields import (
    WITHOUT_CONTINUATION,
    attach_constant,
    group_size_note,
    relative_step,
    release_constant,
)
from omphys.infrastructure.fenicsx.fields_member import FieldsMember
from omphys.infrastructure.fenicsx.mixed_member import ROUND_OFF, MixedMember
from omphys.infrastructure.fenicsx.nonlinear import LOOSE_STEP, NewtonSolver
from omphys.infrastructure.fenicsx.regular import pin_newton
from omphys.infrastructure.fenicsx.saddle import (
    GroupBlocks,
    SaddleSolver,
    without_linear_options,
)
from omphys.infrastructure.fenicsx.state_elimination import StateElimination
from omphys.infrastructure.fenicsx.state_failure import PhysicsFailedError

STATIONARY_ADVICE = (
    "a finer mesh, more iterations (solver.max_iterations), or an earlier transient step that "
    "marches close to the steady state (it may have no stable one)"
)
"""What to try when a stationary group does not converge."""


class FieldsBlock(_Block):
    """Members solved as one block system, some with several fields (see the module docstring)."""

    def __init__(
        self,
        members: Sequence[_Member],
        options: Mapping[str, Any],
        elimination: StateElimination | None = None,
    ) -> None:
        """Compile the scaled block residual and its Jacobian."""
        from dolfinx import default_scalar_type, fem

        self.members = list(members)
        self.split = None
        self.weights = [
            fem.Constant(m.context.mesh, default_scalar_type(1.0)) for m in self.members
        ]
        rows, unknowns, bcs = [], [], []
        for member, weight in zip(self.members, self.weights, strict=True):
            assert member.forms is not None
            rows += [weight * row for row in member.rows]
            unknowns += [function for function, _, _ in member.levels]
            bcs += member.forms.bcs
        self.spaces = [u.function_space for u in unknowns]
        context = self.members[0].context
        setups = [m.setup for m in self.members]
        if advice := group_size_note(context.model, setups, context.step, self.spaces):
            context.notes.append(advice)
        self.saddle: SaddleSolver | None = None
        for first, member, weight in zip(
            _GroupTest.places(self.members), self.members, self.weights, strict=True
        ):
            if isinstance(member, FieldsMember) and member.system.schur is not None:
                blocks = GroupBlocks(self.spaces, first, weight)
                self.saddle = SaddleSolver(member.context, member.system, member.u, blocks)
                options = without_linear_options(options)
        self.test = _GroupTest(self.members, unknowns, self.weights, self.saddle)
        if any(m.setup.mixed for m in self.members):
            options = {**options, "snes_linesearch_type": "basic"}
        stems = "_".join(m.stem for m in self.members)
        self.newton = NewtonSolver(
            rows,
            unknowns,
            bcs,
            options,
            f"omphys_{stems}_monolithic_",
            self.members[0].context.entity_maps,
            preconditioner=self.test,
            update=self._follow(),
            jacobians=[
                _Slopes(self.members, i, unknowns, weight, bcs)
                for i, (m, weight) in enumerate(zip(self.members, self.weights, strict=True))
                if isinstance(m, MixedMember) and m.level is not None
            ],
            pointwise=_pointwise(elimination),
            match_quadrature=self.members[0].context.axisymmetric,
        )
        if all(m.quasi_static for m in self.members):
            self.newton.advice = STATIONARY_ADVICE

    def _follow(self) -> Callable[[Any], None] | None:
        """Return the updates of the members before every evaluation, if they have any."""
        updates = [m.follows for m in self.members if m.follows is not None]
        if not updates:
            return None

        def follow(iterate: Any) -> None:
            del iterate  # the members' own functions
            for update in updates:
                update()

        return follow

    def solve(self, rtol: float, atol: float, statistics: CouplingStatistics) -> None:
        """Solve the group from its current fields, every physics converged on its own scale.

        Raises
        ------
        SimulationError
            If Newton's method and its continuation fail, or stagnate.
        """
        for member in self.members:
            member.warm_up()
        self.test.begin(rtol, atol)
        before = self.newton.statistics.iterations
        try:
            self._run()
            self._check_line_search_stop()
        except SimulationError as error:
            _accept(self.members)  # values that admit no solution are the reason, if they are
            msg = f"physics {self.labels} (monolithic): {error}"
            labels = [m.label for m in self.members]
            raise PhysicsFailedError(msg, labels, error.location) from error
        for member in self.members:
            member.settle()
        _accept(self.members)
        iterations = self.newton.statistics.iterations - before
        statistics.iterations += iterations
        statistics.largest = max(statistics.largest, iterations)
        statistics.residuals.update(self.test.reported())
        statistics.changes.update(self.test.changes)

    def _run(self) -> None:
        """Solve with the rows scaled; if that fails, as they are, with the continuation."""
        if self.saddle is not None:
            self._run_iterative(self.saddle)
            return
        if not self.newton.continuation:  # an adaptive step, which is shrunk instead
            self.newton.solve()
            return
        self.newton.continuation = False
        try:
            self.newton.solve()  # a failure leaves the fields as they were
            return
        except SimulationError:
            for weight in self.weights:
                weight.value = 1.0
        finally:
            self.newton.continuation = True
        self.newton.solve()

    def _run_iterative(self, saddle: SaddleSolver) -> None:
        """Solve with the rows scaled: the preconditioner has no terms of the continuation."""
        self.newton.continuation = False
        try:
            self.newton.solve()
        except SimulationError as error:
            if saddle.failed:  # it says why
                raise
            raise SimulationError(f"{error}; {WITHOUT_CONTINUATION}", error.location) from error

    def _check_line_search_stop(self) -> None:
        """Check a solve that the line search ended, not the test: it found no decrease.

        At round-off nothing can fall; that is the solution if every row meets the tolerance
        and the step left is small for every field.
        """
        from petsc4py import PETSc

        snes = self.newton.problem.solver
        if snes.getConvergedReason() != PETSc.SNES.ConvergedReason.CONVERGED_SNORM_RELATIVE:
            return
        moving = self.test.moving()
        step = relative_step(snes, self.spaces, moving) if moving else 0.0
        if self.test.solved and step <= LOOSE_STEP:
            return
        listing = ", ".join(f"{k} {r:.3g}" for k, r in self.test.residuals.items())
        msg = (
            "Newton's method stagnated: the line search found no decrease with a relative step "
            f"of {step:.2g} still to make (relative residuals: {listing}); try "
            f"{self.newton.advice}"
        )
        raise SimulationError(msg)


class _Slopes:
    """Derivative of the source that balances the auxiliary rows of a mixed member.

    It reads the fields of the others (:meth:`~.free_level.FreeLevel.slopes`). The members and
    the unknowns are held, not the problem (no reference cycle).
    """

    def __init__(
        self,
        members: Sequence[_Member],
        chosen: int,
        unknowns: Sequence[Any],
        weight: Any,
        bcs: Sequence[Any],
    ) -> None:
        self.member = members[chosen]
        self.place = sum(len(m.levels) for m in members[:chosen])  # its block
        self.unknowns = list(unknowns)
        self.weight = weight
        spaces = [u.function_space for u in unknowns]
        self.fixed = [[bc.dof_indices() for bc in own] for own in bcs_by_block(spaces, list(bcs))]

    def _free(self, block: int, values: Any) -> Any:
        """Return the owned values of a block with zeros at its prescribed ones."""
        for rows, owned in self.fixed[block]:
            values[rows[:owned]] = 0.0
        return values

    def __call__(self) -> LowRankJacobian:
        """Return the derivative at the present fields."""
        import numpy as np

        assert isinstance(self.member, MixedMember) and self.member.level is not None
        level = self.member.level
        sources = level.sources()
        left, right = [], []
        for block, unknown in enumerate(self.unknowns):
            if block == self.place:
                left.append([self._free(block, rows) for rows in sources])
                right.append([np.zeros(rows.size) for rows in sources])
                continue
            slopes = level.slopes(unknown)
            left.append([np.zeros(values.size) for values in slopes])
            right.append([self._free(block, values) for values in slopes])
        joined = [
            tuple(np.concatenate(parts) for parts in zip(*side, strict=True))
            for side in (left, right)
        ]
        scale = -float(self.weight.value)
        return LowRankJacobian(joined[0], scale * np.eye(len(sources)), joined[1])


class _GroupTest:
    """SNES's convergence test and null space of a :class:`FieldsBlock`.

    A ``ProblemPreconditioner`` of :class:`~.nonlinear.NewtonSolver`, which calls
    :meth:`configure` on each SNES problem it builds and :meth:`scope` around a solve. It holds
    the members, not the block's problem, which holds it (no reference cycle: see
    ``_PseudoTransient``).
    """

    def __init__(
        self,
        members: Sequence[_Member],
        unknowns: Sequence[Any],
        weights: Sequence[Any],
        saddle: SaddleSolver | None = None,
    ) -> None:
        self.members = list(members)
        self.saddle = saddle
        """The iterative solver of the linear systems, if any."""
        self.unknowns = list(unknowns)
        self.weights = list(weights)
        self.spaces = [u.function_space for u in unknowns]
        self.firsts = self.places(self.members)
        self.residuals: dict[str, float] = {}
        """Relative residual of each member at the last test."""
        self.changes: dict[str, float] = {}
        """Relative change of each member over the last iteration."""
        self.solved = False
        """Whether every residual met its tolerance at the last test."""
        self._rtol = self._atol = 0.0
        self._zero: list[float] = []
        self._scales: list[float] = []
        self._norms: list[float] = []  # of the last test
        self._judged_by_data = False
        self._attached = False
        self._steady = 0  # handle of the solver of the problem itself
        self._mixed = any(isinstance(m, MixedMember) for m in self.members)

    @staticmethod
    def places(members: Sequence[_Member]) -> list[int]:
        """Return the first block of each member."""
        ends = list(accumulate(len(m.levels) for m in members))
        return [0, *ends[:-1]]

    def begin(self, rtol: float, atol: float) -> None:
        """Measure the scales at the current fields, for the solve to come, and weight the rows."""
        self._rtol, self._atol = rtol, atol
        self._zero = [m.residual_norm(at_zero=True) for m in self.members]
        start = [m.residual_norm() for m in self.members]
        self._scales = _row_scales(self._zero, lambda: start)
        self._judged_by_data = False
        for member, weight, scale, norm in zip(
            self.members, self.weights, self._scales, start, strict=True
        ):
            size = member.line_search_scale(max(norm, rtol * scale))
            weight.value = 1.0 / size if math.isfinite(size) and size > 0 else 1.0

    def configure(self, problem: Any) -> None:
        """Set the test of a problem; the first, the solver's own, has the null space too.

        In the pseudo-transient problem the mass fixes the level of a pressure (see
        :class:`~omphys.infrastructure.fenicsx.fields.FieldControl`).
        """
        problem.solver.setConvergenceTest(self)
        if self.saddle is not None:
            self.saddle.install(problem.solver.getKSP())
        self._steady = self._steady or int(problem.solver.handle)
        for first, member in zip(self.firsts, self.members, strict=True):
            # one at most: two flows in a group would both be read, and a field has one solver
            if member.constant is not None and not self._attached:
                block, parts = first + member.constant, member.constant_parts
                iterative = self.saddle is not None
                kernel = attach_constant(problem.A, self.spaces, block, parts, singular=iterative)
                self._attached = True
                if not iterative:
                    pin_newton(problem, kernel[1])
                release_constant(kernel)

    def scope(self) -> AbstractContextManager[None]:
        """Nothing to keep during a solve."""
        return nullcontext()

    def moving(self) -> list[int]:
        """Blocks of the evolving fields whose rows are not at round-off."""
        return [
            first + i
            for first, member in zip(self.firsts, self.members, strict=True)
            if not member.at_rest()
            for i in member.evolving
        ]

    def __call__(self, snes: Any, iteration: int, norms: tuple[float, float, float]) -> int:
        """Return PETSc's reason: positive to stop converged, 0 to go on, negative to fail."""
        from dolfinx.fem.petsc import assign
        from petsc4py import PETSc

        reasons = PETSc.SNES.ConvergedReason
        if not math.isfinite(norms[2]):
            return int(reasons.DIVERGED_FNORM_NAN)
        rows = block_norms(snes.getFunction()[0], self.spaces)
        assign(snes.getSolution(), self.unknowns)
        for function in self.unknowns:  # SNES's vector may hold old values of the ghosts
            function.x.scatter_forward()
        # The pseudo-time term is as large as the stiffest member's terms: its round-off may be
        # far above the residual another member is asked for. The end is judged without it.
        marching = self._mixed and int(snes.handle) != self._steady
        own = [
            member.row_error(
                math.sqrt(sum(rows[first + i] ** 2 for i in member.evolving))
                / abs(float(w.value)),
                partial(self._rows, snes, iteration, first, w, marching),
            )
            for first, member, w in zip(self.firsts, self.members, self.weights, strict=True)
        ]
        self.changes = {m.label: m.change() for m in self.members} if iteration else {}
        for member in self.members:
            member.keep()
        agree = bool(self.changes) and all(c <= self._rtol for c in self.changes.values())
        noise = [0.0] * len(own)
        if marching and iteration:
            for k, (first, w) in enumerate(zip(self.firsts, self.weights, strict=True)):
                noise[k] = self._round_off(snes, iteration, first, w)
        self._judge(own, noise)
        if agree and not self.solved:  # nothing left to change: judged by the data too
            if not self._judged_by_data:
                self._judged_by_data = True
                self._scales = _data_scales(
                    self._scales,
                    self._zero,
                    lambda: [m.residual_norm(linearised=True) for m in self.members],
                )
            for k, (first, w) in enumerate(zip(self.firsts, self.weights, strict=True)):
                if not isinstance(self.members[k], FieldsMember | MixedMember):
                    noise[k] = max(noise[k], self._round_off(snes, iteration, first, w))
            self._judge(own, noise)
        done = agree and self.solved and self._constraint_met(rows)
        return int(reasons.CONVERGED_FNORM_RELATIVE) if done else 0

    def _constraint_met(self, rows: Sequence[float]) -> bool:
        """Whether the algebraic rows are solved, on the scale of their physics' others.

        A direct solver solves them, which are linear, to round-off with the others.
        """
        if self.saddle is None:
            return True
        for first, member, weight in zip(self.firsts, self.members, self.weights, strict=True):
            size, floor = member.judged(0.0, self._atol)
            algebraic = [i for i in range(len(member.levels)) if i not in member.evolving]
            norm = max((rows[first + i] for i in algebraic), default=0.0)
            if self.saddle.scale * norm / abs(float(weight.value)) > max(self._rtol * size, floor):
                return False
        return True

    def reported(self) -> dict[str, float]:
        """Relative residuals of the last test, for the report (:func:`.reported_residuals`)."""
        labels = [m.label for m in self.members]
        shown = reported_residuals(
            [self.residuals[label] for label in labels],
            self._norms,
            [
                m.judged(scale, self._atol)[0]
                for m, scale in zip(self.members, self._scales, strict=True)
            ],
            self._rtol,
            lambda: [
                m.judged(m.residual_norm(linearised=True), self._atol)[0] for m in self.members
            ],
        )
        return dict(zip(labels, shown, strict=True))

    def _round_off(self, snes: Any, iteration: int, block: int, weight: Any) -> float:
        """Return the norm of a block's rows that is round-off of all their terms."""
        sizes = self._rows(snes, iteration, block, weight, True)[1]
        return ROUND_OFF * math.sqrt(snes.comm.tompi4py().allreduce(float(sizes @ sizes)))

    def _rows(
        self, snes: Any, iteration: int, block: int, weight: Any, whole: bool
    ) -> tuple[Any, Any]:
        """Return the residual of a block's owned rows, and the size of what they read.

        The size of the terms of the other blocks, ``sum_j |J_ij| |x_j|``, with the last
        Jacobian, and of its own too with ``whole``; zero before the first.
        """
        import numpy as np

        sizes = [s.dofmap.index_map.size_local * s.dofmap.index_map_bs for s in self.spaces]
        own = slice(sum(sizes[:block]), sum(sizes[: block + 1]))
        scale = abs(float(weight.value))
        values = snes.getFunction()[0].getArray(readonly=True)[own] / float(weight.value)
        if iteration == 0:
            return values, np.zeros(values.size)
        matrix = snes.getJacobian()[1]  # what is factorised: the operator may be a shell
        positive, others, total = matrix.duplicate(), snes.getSolution().copy(), None
        try:
            starts, columns, entries = matrix.getValuesCSR()
            positive.setValuesCSR(starts, columns, np.abs(entries))
            positive.assemble()
            others.abs()
            if not whole:
                others.getArray()[own] = 0.0
            total = matrix.createVecLeft()
            positive.mult(others, total)
            return values, total.getArray(readonly=True)[own] / scale
        finally:
            for thing in (positive, others, total):
                if thing is not None:
                    thing.destroy()

    def _judge(self, norms: Sequence[float], noise: Sequence[float]) -> None:
        """Set each residual relative to its scale, and whether all are small enough or noise."""
        self.solved = True
        self._norms = list(norms)
        for member, scale, norm, least in zip(
            self.members, self._scales, norms, noise, strict=True
        ):
            size, floor = member.judged(scale, self._atol)
            if not isinstance(member, MixedMember):  # whose errors have it already
                floor = max(floor, least)
            self.residuals[member.label] = norm / size
            self.solved &= norm <= self._rtol * size or norm <= floor
