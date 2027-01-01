r"""Time integration of a physics with the θ scheme.

A formulation gives ``a(u, v)``, ``L(v)`` (from ``stationary``) and ``m(u, v)``
(from ``mass``) for :math:`m(\partial_t u, v) + a(u, v) = L(v)`. One step from
:math:`t_n` to :math:`t_{n+1} = t_n + \Delta t` solves

.. math::

    \frac{m(u^{n+1}, v)}{\Delta t} + \theta\, a(u^{n+1}, v)
    = \frac{m(u^n, v)}{\Delta t} - (1 - \theta)\, a(u^n, v)
    + \theta L(v; t_{n+1}) + (1 - \theta) L(v; t_n)

with θ = 1 (backward Euler) or θ = ½ (Crank-Nicolson). The matrix is assembled
once and its factorisation reused; only a change of step or of θ (the
Crank-Nicolson start-up, a shorter last step) assembles it again. With nonlinear
terms each step is solved with Newton's method (:class:`NewtonThetaStepper`).
A formulation whose stored quantity is nonlinear in the field (``storage``,
ADR 0024) replaces :math:`m(u^{n+1} - u^n, v)` by the difference
:math:`S(u^{n+1}; v) - S(u^n; v)`, not θ-weighted, and also goes through
Newton.
Time-dependent data enter ``L`` and the nonlinear terms through the context's
time constant (ADR 0015); ``a`` must not depend on time, since its matrix is
reused. Dirichlet data that vary in time are interpolated again at each new time
level through an ``update`` hook. dolfinx is imported lazily.

The step is fixed (the instants of the span) or, with ``Transient.adaptive``,
chosen by step doubling between the instants of the span, which are then
output instants (:func:`_march_adaptive`, ADR 0023).

A field broken along contact interfaces (ADR 0020, J2) is integrated the same
way, block by block: ``forms`` is then a
:class:`~omphys.infrastructure.fenicsx.blocks.BlockForms` (``a[i][j]``, ``L[i]``,
the coupling across the contacts in the off-diagonal blocks), the mass, the
storage and the nonlinear terms are lists with one entry per group (``m[i]`` on
the diagonal), and the state is the list of the groups' functions. The matrix
and vectors are single PETSc objects (``kind="mpi"``), so the factorisation is
reused, and the adaptive step measures the error over every group.

Crank-Nicolson start-up (Rannacher). Crank-Nicolson does not damp the
high-frequency part of the error: its amplification factor tends to -1 for stiff
modes. Non-smooth initial data (a body at 400 K whose faces are held at 300 K,
so that the initial field does not meet the Dirichlet conditions) then spoil its
second order: the error at the centre of such a slab was first order in Δt and
as large as backward Euler's. Following Rannacher, the first
:data:`STARTUP_STEPS` Crank-Nicolson steps are each replaced by two backward
Euler half-steps. The strongly damping implicit Euler steps smooth the data, and
a fixed number of them adds only :math:`O(\Delta t^2)` to the error, so the
scheme stays second order for smooth data too. The half-steps keep the time grid
(the variant analysed by Giles and Carter), so output instants do not change.

References
----------
R. Rannacher, "Finite element solution of diffusion problems with irregular
data", Numer. Math. 43 (1984) 309-327.

M. B. Giles and R. Carter, "Convergence analysis of Crank-Nicolson and Rannacher
time-marching", J. Comput. Finance 9 (2006) 89-112.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import fields, replace
from functools import partial
from itertools import pairwise
from types import TracebackType
from typing import TYPE_CHECKING, Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import PhysicsSetup
from omphys.domain.shared import si_symbol
from omphys.domain.study import StepController, StepStatistics, TimeScheme, Transient
from omphys.infrastructure.fenicsx import progress
from omphys.infrastructure.fenicsx.blocks import (
    BlockForms,
    add_forms,
    bcs_by_block,
    block_action,
)
from omphys.infrastructure.fenicsx.clocks import clock, settled
from omphys.infrastructure.fenicsx.context import (
    FenicsxContext,
    LinearForms,
    NonlinearTerms,
    NonlocalTerm,
)
from omphys.infrastructure.fenicsx.floating_parts import (
    FloatingSteps,
    floating_parts,
    newton_system,
)
from omphys.infrastructure.fenicsx.free_level import FreeLevel, LevelledSteps
from omphys.infrastructure.fenicsx.krylov import prepare_linear_solver
from omphys.infrastructure.fenicsx.mixed import MixedSteps, first_step
from omphys.infrastructure.fenicsx.near_nullspace import NearNullspace
from omphys.infrastructure.fenicsx.nonlinear import (
    NewtonSolver,
    NewtonStatistics,
    copy_field,
    newton_options,
    parts,
    restore,
    snapshot,
)
from omphys.infrastructure.fenicsx.refinement import RefinedMotion, refined_motion
from omphys.infrastructure.fenicsx.state_elimination import StateElimination
from omphys.infrastructure.fenicsx.user_state import ImplicitStates

if TYPE_CHECKING:
    from omphys.infrastructure.fenicsx.cosimulation import WindowMarch

THETA = {TimeScheme.BACKWARD_EULER: 1.0, TimeScheme.CRANK_NICOLSON: 0.5}
"""Weight of the new time level in each scheme."""

STARTUP_STEPS = 2
"""Crank-Nicolson steps replaced by two backward Euler half-steps each (Rannacher)."""

_SAME_STEP = 1e-12

QUASI_STATIC_STEP = 1.0
"""Step, in s, given to the stepper of a quasi-static physics: with a zero mass it changes
nothing, and keeping it fixed keeps the one factorised matrix (see :func:`integrate`)."""


class ThetaStepper:
    """Advance one physics in time; use it as a context manager to free PETSc objects.

    Parameters
    ----------
    forms : LinearForms
        ``a``, ``L`` and the Dirichlet conditions, from the formulation.
    mass : Any
        UFL bilinear form ``m(u, v)``, from the formulation.
    time : Any
        The dolfinx constant that ``L`` uses for the time (``FenicsxContext.time``).
    state : Any
        dolfinx function with :math:`u^n`; each step overwrites it with :math:`u^{n+1}`.
    theta : float
        1 for backward Euler, 0.5 for Crank-Nicolson. With θ ≠ 1 the forms are
        compiled with θ as a constant, so :meth:`advance` may also take
        backward Euler steps (the Crank-Nicolson start-up).
    petsc_options : Mapping
        PETSc options of the linear solver.
    prefix : str
        PETSc options prefix, unique per solve.
    update : callable, optional
        Called after the time is set to a new level and before assembling, to
        interpolate time-dependent Dirichlet data (``FenicsxContext.update``).
    keep : int, optional
        Factorised matrices kept, one per (step, θ), most recently used first;
        1 (the default) for a fixed step. Adaptive stepping alternates a step and
        its half and keeps two, so neither is factorised again while the step
        does not change.
    constraint : Any, optional
        The :class:`~omphys.infrastructure.fenicsx.constraints.PeriodicSpace` of the
        physics' periodic conditions (ADR 0052): each step is solved on the constrained space and
        the state, on the formulation's space, receives the solution with the
        target values set from the source.
    """

    def __init__(
        self,
        forms: LinearForms | BlockForms,
        mass: Any,
        time: Any,
        state: Any,
        theta: float,
        petsc_options: Mapping[str, Any],
        prefix: str,
        update: Callable[[], None] | None = None,
        keep: int = 1,
        constraint: Any = None,
        nearly_null: NearNullspace | None = None,
    ) -> None:
        """Compile the forms and set up the solver."""
        import ufl
        from dolfinx import default_scalar_type, fem

        system = _System(forms, constraint)
        self.system = system
        self.nearly_null = nearly_null
        mesh = system.mesh
        self.time = time
        self.state = state
        self.bcs = system.bcs
        self.prefix = prefix
        self.update = update
        self.options = dict(petsc_options)
        self.rate = fem.Constant(mesh, default_scalar_type(1.0))  # 1/dt, in 1/s
        self.old_time = clock(mesh)
        self.theta = _Theta(mesh, theta)
        rate = self.rate  # UFL multiplies forms by constants but does not divide them
        states = parts(state)
        masses = system.blocks(mass)
        self.previous = system.unwrap([fem.Function(V) for V in system.spaces])
        """u^n, copied from the state before each step (a list for a broken field)."""
        previous = parts(self.previous)
        size = len(states)
        stored = [ufl.action(m, u) for m, u in zip(masses, states, strict=True)]
        old_stored = [ufl.action(m, u) for m, u in zip(masses, previous, strict=True)]
        acted = block_action(system.a, states)
        acted_old = block_action(system.a, previous)
        if not self.theta.variable:  # backward Euler leaves out the old time level
            lhs = [
                [
                    add_forms(rate * masses[i] if i == j else None, system.a[i][j])
                    for j in range(size)
                ]
                for i in range(size)
            ]
            rhs = [rate * stored[i] + system.L[i] for i in range(size)]
            residual = [
                rate * (stored[i] - old_stored[i]) + acted[i] - system.L[i] for i in range(size)
            ]
        else:
            weight = self.theta.constant
            old_load = [ufl.replace(L, {time: self.old_time}) for L in system.L]
            lhs = [
                [
                    add_forms(
                        rate * masses[i] if i == j else None,
                        None if system.a[i][j] is None else weight * system.a[i][j],
                    )
                    for j in range(size)
                ]
                for i in range(size)
            ]
            rhs = [
                rate * stored[i]
                - (1 - weight) * acted[i]
                + weight * system.L[i]
                + (1 - weight) * old_load[i]
                for i in range(size)
            ]
            residual = [
                rate * (stored[i] - old_stored[i])
                + weight * (acted[i] - system.L[i])
                + (1 - weight) * (acted_old[i] - old_load[i])
                for i in range(size)
            ]
        self.lhs = system.compile_lhs(lhs)
        self.rhs = system.compile(rhs)
        self.residual = system.unwrap(residual)
        """UFL residual of the last step at its solution, for the consistent boundary flows.

        ``m(u1 - u0, v) / dt + θ R(u1; v) + (1 - θ) R(u0; v)`` with ``R = a - L``,
        the constants (dt, θ, times) of the last step, ``u0`` in :attr:`previous`
        and ``u1`` in ``state`` after :meth:`advance`. A list (one row per group)
        for a broken field.
        """
        self.instant = 0.0
        """Time, in s, the last step's flows refer to: ``t_n + θ dt``."""
        self.vector = system.create_vector()
        self.solution = system.create_vector()
        self.keep = keep
        self.operators: list[_Operator] = []  # most recently used last
        self.comm = mesh.comm

    def __enter__(self) -> ThetaStepper:
        """Return the stepper."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Free the PETSc objects."""
        self.close()

    def close(self) -> None:
        """Free the PETSc objects."""
        for operator in self.operators:
            operator.destroy()
        self.operators.clear()
        self.vector.destroy()
        self.solution.destroy()

    def _solver_for(self, dt: float, theta: float) -> Any:
        """KSP with the matrix of step ``dt`` and ``theta``, assembled if not kept.

        Sets :attr:`rate` to the inverse of the step the matrix was assembled
        for, which may differ from ``dt`` by rounding (``_SAME_STEP``), so that
        the right-hand side matches the matrix.
        """
        from petsc4py import PETSc

        for index, operator in enumerate(self.operators):
            if abs(dt - operator.dt) <= _SAME_STEP * dt and theta == operator.theta:
                self.operators.append(self.operators.pop(index))
                self.rate.value = 1 / operator.dt
                return operator.solver
        self.rate.value = 1 / dt
        if len(self.operators) >= self.keep:
            self.operators.pop(0).destroy()
        matrix = self.system.assemble_matrix(self.lhs)
        if self.nearly_null is not None:
            self.nearly_null.attach(matrix)
        solver = PETSc.KSP().create(self.comm)
        solver.setOptionsPrefix(self.prefix)
        options = PETSc.Options()
        for key, value in self.options.items():
            options[f"{self.prefix}{key}"] = value
        solver.setFromOptions()
        for key in self.options:
            del options[f"{self.prefix}{key}"]
        solver.setOperators(matrix)
        prepare_linear_solver(solver)
        self.operators.append(_Operator(dt, theta, matrix, solver))
        return solver

    def advance(self, new_time: float, dt: float, theta: float | None = None) -> Any:
        """Solve for the state at ``new_time`` (s), one step ``dt`` (s) after the current one.

        Parameters
        ----------
        new_time : float
            Time of the new level, in s.
        dt : float
            Step, in s.
        theta : float, optional
            θ of this step; by default the one given to the constructor.

        Returns
        -------
        Any
            The state function, now holding :math:`u^{n+1}`.

        Raises
        ------
        SimulationError
            If the linear solver does not converge.
        ValueError
            If the stepper was built for backward Euler and ``theta`` is not 1.
        """
        weight = self.theta.set(theta)
        copy_field(self.previous, self.state)
        self.instant = new_time - (1 - weight) * dt
        solver = self._solver_for(dt, weight)
        self.old_time.value = new_time - dt
        self.time.value = new_time
        if self.update is not None:  # Dirichlet data at the new time level
            self.update()
        self.system.assemble_vector(self.vector, self.rhs, self.lhs)
        solver.solve(self.vector, self.solution)
        reason = solver.getConvergedReason()
        if reason < 0:
            msg = f"linear solver did not converge at t = {new_time:g} s (PETSc reason {reason})"
            raise SimulationError(msg)
        self.system.assign(self.solution, self.state)
        return self.state


class NewtonThetaStepper:
    r"""Advance a nonlinear physics in time with the θ scheme and Newton's method.

    The residual of one step adds the nonlinear terms :math:`N` to the linear
    scheme of :class:`ThetaStepper`, weighted like :math:`a`:
    :math:`\theta N(u^{n+1}) + (1 - \theta) N(u^n)`. With a nonlinear stored
    quantity :math:`S` (ADR 0024) the change term is
    :math:`(S(u^{n+1}; v) - S(u^n; v)) / \Delta t` in place of
    :math:`m(u^{n+1} - u^n, v) / \Delta t`:

    .. math::

        \frac{S(u^{n+1}; v) - S(u^n; v)}{\Delta t}
        + \theta [a(u^{n+1}, v) - L(v; t_{n+1}) + N(u^{n+1}; v)]
        + (1 - \theta) [a(u^n, v) - L(v; t_n) + N(u^n; v)] = 0

    Parameters
    ----------
    forms, mass, time, state, theta
        As in :class:`ThetaStepper`; ``mass`` is not used (and may be ``None``)
        when ``storage`` is given.
    unknown : Any
        dolfinx function on which ``nonlinear`` and ``storage`` are built;
        holds :math:`u^{n+1}`. A list (one per group) for a broken field.
    nonlinear : Any
        UFL form ``N(u; v)`` built on ``unknown``, or ``None`` (no nonlinear terms).
        For a broken field, a list with one form (or ``None``) per group; there
        the old level replaces every group's unknown and the time in the whole
        of :math:`a`, :math:`L` and :math:`N` (the coupling may depend on time).
    options : Mapping
        PETSc SNES options (see ``newton_options``).
    prefix : str
        PETSc options prefix, unique per solve.
    update : callable, optional
        As in :class:`ThetaStepper`; Newton then starts from the new Dirichlet values.
    storage : Any, optional
        UFL form ``S(u; v)`` of the stored quantity, built on ``unknown``; its old
        level is ``ufl.replace(S, {unknown: previous})``. For a broken field, a
        list with one form per group, ``None`` where ``mass`` applies.
    nonlocal_terms : sequence of NonlocalTerm, optional
        Non-local terms of ``nonlinear`` (ADR 0022, §3; single field only). Their
        coefficients are updated from the iterate before every residual
        evaluation and, with a θ < 1 step, copied at the start of each step from
        an update at :math:`u^n`, so that :math:`N(u^n)` uses the coefficients of
        :math:`u^n`; their ``jacobian``, weighted by θ, makes the Jacobian exact.
        ``lagged`` terms are refused (a lag over a time step loses stability and
        order, ADR 0022 §3).
    entity_maps : sequence, optional
        Entity maps the forms need (e.g. the sub-mesh of the radiating facets).
    constraint : Any, optional
        The :class:`~omphys.infrastructure.fenicsx.constraints.PeriodicSpace`
        (ADR 0052): ``unknown`` then lives on its space, the forms' test functions
        on the formulation's, and Newton's method solves the constrained system.
    elimination : StateElimination, optional
        The state variables eliminated inside the forms (ADR 0042). A stored quantity
        that reads one takes its new value at both time levels.
    match_quadrature : bool, optional
        As in :class:`~omphys.infrastructure.fenicsx.nonlinear.NewtonSolver`.
    """

    def __init__(
        self,
        forms: LinearForms | BlockForms,
        mass: Any,
        time: Any,
        state: Any,
        unknown: Any,
        nonlinear: Any,
        theta: float,
        options: Mapping[str, Any],
        prefix: str,
        update: Callable[[], None] | None = None,
        storage: Any = None,
        nonlocal_terms: Sequence[NonlocalTerm] = (),
        entity_maps: Sequence[Any] = (),
        constraint: Any = None,
        nearly_null: NearNullspace | None = None,
        elimination: StateElimination | None = None,
        match_quadrature: bool = False,
    ) -> None:
        """Build the residual of one step and the Newton solver."""
        import ufl
        from dolfinx import default_scalar_type, fem

        from omphys.infrastructure.fenicsx.nonlocal_terms import combined_update, scaled

        system = _System(forms)
        if constraint is not None and system.blocked:
            msg = "periodic constraints are not available on a field broken on interfaces"
            raise SimulationError(msg)
        if nonlocal_terms and system.blocked:
            msg = "non-local terms are not solved with a field broken on interfaces"
            raise SimulationError(msg)
        lagged = [t.name for t in nonlocal_terms if t.lagged]
        if lagged:
            msg = (
                f"{', '.join(lagged)}: the lagged irradiation is not available in transient "
                "steps (a lag over a time step loses stability and order); use the exact one "
                "(the default)"
            )
            raise SimulationError(msg)
        self.nonlocal_terms = list(nonlocal_terms)
        self.coefficients: list[tuple[Any, Any]] = []
        """(coefficient, its copy at the old time level) of every non-local term."""
        for term in self.nonlocal_terms:
            for c in term.coefficients:
                if hasattr(c, "x"):
                    old_c = fem.Function(c.function_space)
                else:
                    old_c = fem.Constant(system.mesh, default_scalar_type(0.0))
                self.coefficients.append((c, old_c))
        mesh = system.mesh
        self.time = time
        self.state = state
        self.unknown = unknown
        self.update = update
        self.bcs = system.bcs
        self.iterations = 0
        self.rate = fem.Constant(mesh, default_scalar_type(1.0))  # 1/dt, in 1/s
        self.old_time = clock(mesh)
        self.theta = _Theta(mesh, theta)
        self.previous = system.unwrap([fem.Function(V) for V in system.spaces])
        """u^n, copied from the state before each step (a list for a broken field)."""
        self.instant = 0.0
        unknowns = parts(unknown)
        previous = parts(self.previous)
        size = len(unknowns)
        masses = system.blocks(mass) if mass is not None else [None] * size
        stores = system.blocks(storage) if storage is not None else [None] * size
        terms = system.blocks(nonlinear) if nonlinear is not None else [None] * size
        to_old = dict(zip(unknowns, previous, strict=True))
        acted = block_action(system.a, unknowns)
        acted_old = block_action(system.a, previous)
        residual = []
        for i in range(size):
            u, old_u = unknowns[i], previous[i]
            if stores[i] is None:
                change = self.rate * (ufl.action(masses[i], u) - ufl.action(masses[i], old_u))
            else:
                change = self.rate * (stores[i] - ufl.replace(stores[i], {u: old_u}))
            new_part = acted[i] - system.L[i]
            if terms[i] is not None:
                new_part = new_part + terms[i]
            row = change + new_part
            if self.theta.variable:  # backward Euler leaves out the old time level
                weight = self.theta.constant
                old = {time: self.old_time}
                if system.blocked:  # the coupling may depend on time and on every group
                    old_part = ufl.replace(acted_old[i] - system.L[i], {**old, **to_old})
                    if terms[i] is not None:
                        old_part = old_part + ufl.replace(terms[i], {**old, **to_old})
                else:
                    # L reads the field where it reads a maximum (ADR 0068)
                    old_part = acted_old[i] - ufl.replace(system.L[i], {**old, u: old_u})
                    if terms[i] is not None:
                        at_old = {**old, u: old_u, **dict(self.coefficients)}
                        old_part = old_part + ufl.replace(terms[i], at_old)
                row = change + weight * new_part + (1 - weight) * old_part
            residual.append(row if elimination is None else elimination.replace(row))
        self.residual = system.unwrap(residual)
        """UFL residual of the last step at its solution (see :class:`ThetaStepper`)."""
        self._update_nonlocal = combined_update(self.nonlocal_terms)
        theta_constant = self.theta.constant if self.theta.variable else None

        def theta_now() -> float:
            return 1.0 if theta_constant is None else float(theta_constant.value)

        jacobians = [t.jacobian for t in self.nonlocal_terms if t.jacobian is not None]
        exact = bool(jacobians) and len(jacobians) == len(self.nonlocal_terms)
        self.newton = NewtonSolver(
            self.residual,
            unknown,
            system.bcs,
            options,
            prefix,
            list(system.entity_maps) or list(entity_maps),
            system.measures,
            mesh,
            update=self._update_nonlocal if self.nonlocal_terms else None,
            jacobians=[scaled(j, theta_now) for j in jacobians] if exact else (),
            preconditioner=nearly_null,
            constraint=constraint,
            pointwise=None if elimination is None or elimination.affine else elimination.settle,
            match_quadrature=match_quadrature,
        )
        self.newton.tells = True
        self._bcs = system.bcs_by_block()
        self.guess: Any = None
        """Values (:func:`snapshot`) Newton starts the next step from, if set; then cleared.

        The implicit coupling of the state variables (ADR 0042) solves a step
        again from the same :math:`u^n` and starts Newton from the last solution.
        """

    def __enter__(self) -> NewtonThetaStepper:
        """Return the stepper."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Nothing to free: dolfinx releases the SNES objects."""

    def advance(self, new_time: float, dt: float, theta: float | None = None) -> Any:
        """Solve for the state at ``new_time`` (s), starting Newton from the current state.

        The parameters are those of :meth:`ThetaStepper.advance`.

        Raises
        ------
        SimulationError
            If Newton's method does not converge.
        ValueError
            If the stepper was built for backward Euler and ``theta`` is not 1.
        """
        weight = self.theta.set(theta)
        self.instant = new_time - (1 - weight) * dt
        copy_field(self.previous, self.state)
        self.rate.value = 1 / dt
        self.old_time.value = new_time - dt
        self.time.value = new_time
        if self.update is not None:  # Dirichlet data at the new time level
            self.update()
        copy_field(self.unknown, self.state)
        if self.coefficients:  # the non-local coefficients of u^n, for N(u^n)
            self._update_nonlocal(self.unknown)
            for c, old_c in self.coefficients:
                if hasattr(c, "x"):
                    old_c.x.array[:] = c.x.array
                else:
                    old_c.value = c.value
        if self.guess is not None:  # a step solved again: from its last solution
            restore(self.unknown, self.guess)
            self.guess = None
            for u, x in zip(parts(self.unknown), parts(self.state), strict=True):
                if u.function_space is not x.function_space:  # constrained (ADR 0052)
                    u.x.scatter_forward()
        for function, bcs in zip(parts(self.unknown), self._bcs, strict=True):
            for bc in bcs:  # start Newton from the new Dirichlet values
                bc.set(function.x.array)
        self.newton.time = new_time
        try:
            self.iterations += self.newton.solve()
        except SimulationError as error:
            raise SimulationError(f"at t = {new_time:g} s: {error}", error.location) from error
        copy_field(self.state, self.unknown)
        return self.state


def for_field(step: Transient, context: FenicsxContext) -> Transient:
    """Return ``step`` with the adaptive settings of the physics' field (its unit).

    An ``absolute_tolerance`` of another unit (meant for another physics of the
    step) is dropped: the field is then measured relative to its size.
    """
    setup = getattr(context, "setup", None)  # scripts and tests may pass a bare context
    if step.adaptive is None or setup is None:
        return step
    adaptive = step.adaptive.for_unit(setup.interface.variables[0].unit)
    return step if adaptive is step.adaptive else replace(step, adaptive=adaptive)


def integrate(
    context: FenicsxContext,
    forms: LinearForms | BlockForms,
    mass: Any,
    state: Any,
    step: Transient,
    petsc_options: Mapping[str, Any],
    prefix: str,
    write: Callable[[float, Any], None] | None = None,
    nonlinear: NonlinearTerms | None = None,
    unknown: Any = None,
    last_step: Callable[[Any, float], None] | None = None,
    statistics: NewtonStatistics | None = None,
    steps: StepStatistics | None = None,
    storage: Any = None,
    observe: Callable[[float, Any], None] | None = None,
    nonlocal_terms: Sequence[NonlocalTerm] = (),
    rate: Any = None,
    instants: Sequence[float] = (),
    states: ImplicitStates | None = None,
    constraint: Any = None,
    window: WindowMarch | None = None,
    nearly_null: NearNullspace | None = None,
    solved: Callable[[float, Any, float, float | None], None] | None = None,
    elimination: StateElimination | None = None,
    level: FreeLevel | None = None,
    before: Callable[[float], None] | None = None,
    parents: Sequence[Any] = (),
) -> int:
    """Integrate a physics over a transient step, from the initial ``state``.

    Parameters
    ----------
    context : FenicsxContext
        Context of the physics; its ``time`` follows the integration.
    forms, mass
        As in :class:`ThetaStepper`; ``mass`` is not used (and may be ``None``)
        when ``storage`` is given. ``None`` without ``storage``: a quasi-static
        physics (see the notes), broken or not. For a broken field, ``forms`` is a
        :class:`~omphys.infrastructure.fenicsx.blocks.BlockForms` and ``mass`` a
        list (one form per group, ``None`` where ``storage`` applies).
    state : Any
        dolfinx function holding the initial value; it ends with the final one.
        The list of the groups' functions for a broken field.
    step : Transient
        Time span, scheme, output frequency and solver settings.
    petsc_options : Mapping
        PETSc options of the linear solver.
    prefix : str
        PETSc options prefix, unique per solve.
    write : callable, optional
        Called with ``(time, state)`` at the start, every ``output_every`` steps
        and at the end. Steps are those of the span: the backward Euler
        half-steps of the Crank-Nicolson start-up (see the module docstring)
        do not change the output instants.
    nonlinear : NonlinearTerms, optional
        Nonlinear terms of the formulation; Newton's method is used when given.
        For a broken field its ``form`` is a list (one form or ``None`` per group).
    unknown : Any, optional
        The function ``nonlinear`` and ``storage`` are built on; required with either.
    last_step : callable, optional
        Called once at the end with the UFL residual of the last step at its
        solution and the time, in s, its flows refer to (``residual`` and
        ``instant`` of the stepper): what the consistent boundary flows need.
    statistics : NewtonStatistics, optional
        Receives the counts of Newton's method over the step (iterations,
        solves and continuation fallbacks, see ``NewtonSolver``).
    steps : StepStatistics, optional
        Receives the counts of adaptive time stepping (accepted, rejected and
        failed steps, smallest and largest step); untouched with a fixed step.
    storage : Any, optional
        UFL form ``S(u; v)`` of a stored quantity nonlinear in the field, built on
        ``unknown`` (the formulation's ``storage``, ADR 0024); it replaces ``mass``
        and Newton's method is used. For a broken field, a list (``None`` where
        ``mass`` applies).
    observe : callable, optional
        Called with ``(time, state)`` at the start and after every accepted step
        (every step of the span with a fixed step; Crank-Nicolson's start-up
        half-steps count as one), whether or not it is written. It must not
        change ``state``.
    nonlocal_terms : sequence of NonlocalTerm, optional
        Non-local terms of ``nonlinear`` (ADR 0022): see :class:`NewtonThetaStepper`;
        the forms are compiled with the context's entity maps.
    rate : Any, optional
        dolfinx function on the field's space that receives, at the end, the
        rate of change of the last step, ``(u1 - u0) / dt``
        (ADR 0044: the displacement current of the electroquasistatic
        formulation). Left untouched for a quasi-static physics or a broken
        field.
    instants : sequence of float, optional
        Other instants (s) the march must land on, such as those of events
        (ADR 0043): steps end there too, ``observe`` is called there, and the
        output instants do not change.
    states : ImplicitStates, optional
        User state variables with ``coupling: implicit`` (ADR 0042): every step
        (and half-step, and adaptive attempt) is solved again until they agree
        with the field (:class:`_CoupledSteps`).
    constraint : Any, optional
        The :class:`~omphys.infrastructure.fenicsx.constraints.PeriodicSpace` of the
        physics' periodic conditions (ADR 0052). ``state`` stays on the formulation's space;
        ``unknown``, when given, lives on the constrained space.
    window : WindowMarch, optional
        The co-simulation of the step (ADR 0053), already started: the steps end at
        its time windows too, a window may be solved again from its start, and
        ``write`` sees only accepted ones.
    solved : callable, optional
        Called right before ``observe``, except at the start of the span if nothing was
        solved there, with the time (s), the UFL residual of the last step at its
        solution, the instant (s) its flows refer to and the length (s) of that step,
        ``None`` for a quasi-static physics. With a ``window`` it also sees the steps
        of a window that is then repeated.
    elimination : StateElimination, optional
        User state variables solved with the field by the step's scheme (ADR 0042), bound to
        ``unknown`` (required with it). If the forms read them, Newton's method is used.
    level : FreeLevel, optional
        The undetermined constants of the auxiliary field of a mixed problem (ADR 0037),
        settled in every solution.
    before : callable, optional
        Called with the time, in s, before the solve to it, with the context's time at it.
    parents : sequence of array, optional
        For each group of a broken field, the cell of the whole mesh of each of its cells.

    Returns
    -------
    int
        Newton iterations over the whole step (0 for a linear problem).

    Notes
    -----
    Essential conditions that depend on time (``FenicsxContext.dirichlet``) are
    interpolated again each time a step sets the context's time to its new
    level, half-steps of the Crank-Nicolson start-up included.

    With ``step.adaptive`` the instants of the span are output instants, each
    reached exactly, and the steps between them are chosen by step doubling
    (see :func:`_march_adaptive` and ADR 0023).

    Without ``mass`` and ``storage`` the physics is quasi-static (no time
    derivative, ``PhysicsInterface.quasi_static``; ADR 0018): it is solved as a
    stationary problem, ``a(u, v) = L(v; t)``, at every instant of the span,
    the first included, with the data of that instant. Internally that is a
    backward Euler step with a zero mass (so the matrix is factorised once);
    the scheme and ``adaptive`` of the step do not apply to it, and ``state``
    is only the starting value of Newton's method.
    """
    step = for_field(step, context)  # the absolute tolerance only in its unit
    times = step.span.times
    last = len(times) - 1
    outputs = set(times)
    marched = _with_instants(times, instants)
    context.time.value = times[0]
    quasi_static = mass is None and storage is None
    if quasi_static:  # no time derivative: a zero mass and backward Euler give a(u) = L(t)
        if isinstance(forms, BlockForms):
            groups = zip(forms.spaces, forms.measures, strict=True)
            mass = [_zero_mass(space, forms.mesh, dx) for space, dx in groups]
        else:
            mass = _zero_mass(forms.space, forms.space.mesh)
    elif write is not None:
        write(times[0], state)
    if observe is not None and not quasi_static:
        observe(times[0], state)
    theta = 1.0 if quasi_static else THETA[step.scheme]
    update = context.update if context.time_dependent_conditions else None
    if level is not None:
        update = level.follow(context.update)
    stepper: ThetaStepper | NewtonThetaStepper
    reads = elimination is not None and elimination.reads(forms.L)
    if nonlinear is None and storage is None and not reads:
        keep = 1 if step.adaptive is None else 2
        stepper = ThetaStepper(
            forms,
            mass,
            context.time,
            state,
            theta,
            petsc_options,
            prefix,
            update,
            keep,
            constraint,
            nearly_null=nearly_null,
        )
    else:
        if unknown is None:
            msg = "integrate needs the unknown function of the nonlinear terms or storage"
            raise ValueError(msg)
        options = newton_options(step.solver, petsc_options)
        stepper = NewtonThetaStepper(
            forms,
            mass,
            context.time,
            state,
            unknown,
            None if nonlinear is None else nonlinear.form,
            theta,
            options,
            prefix,
            update,
            storage,
            nonlocal_terms,
            context.entity_maps,
            constraint,
            nearly_null=nearly_null,
            elimination=elimination,
            match_quadrature=getattr(context, "axisymmetric", False),
        )
    if solved is not None:
        observe = _after(solved, stepper, quasi_static, observe)
    startup = STARTUP_STEPS if theta != 1 else 0
    marcher: Any = stepper
    watched = None
    primary = None if isinstance(forms, BlockForms) else forms.primary
    if not nonlocal_terms and not (elimination and elimination.solves):
        watched = _floating_steps(
            stepper, context, petsc_options, constraint, parents, quasi_static, primary
        )
    if watched is not None:
        marcher = watched
    if states:
        marcher = _CoupledSteps(stepper, state, states, marcher.advance)
    # Never with ``states``, which a quasi-static physics has; a maximum has nothing to march.
    if elimination is not None and elimination.solves:
        marcher = _EliminatedSteps(stepper, state, unknown, elimination, theta)
    if level is not None:  # the residual of Newton's method is written on ``unknown``
        solutions = (state, unknown) if isinstance(stepper, NewtonThetaStepper) else (state,)
        marcher = LevelledSteps(marcher, level, solutions)
    if before is not None:
        marcher = _CheckedSteps(marcher, context.time, before)
    with stepper, window or nullcontext():
        if quasi_static:  # the first state solves the problem at the start of the span too
            marcher.advance(times[0], QUASI_STATIC_STEP)
            if observe is not None:
                observe(times[0], state)
            if write is not None:
                write(times[0], state)
        if window is not None:
            marcher = window.attach(
                marcher,
                state,
                step,
                write,
                observe,
                instants,
                QUASI_STATIC_STEP if quasi_static else None,
                _work_counters(stepper, states),
            )
        if step.adaptive is not None and not quasi_static:
            counts = _march_adaptive(marcher, step, state, theta, write, observe, instants, window)
            if steps is not None:
                steps.add(counts)
        elif window is not None:
            window.march(marcher, theta, startup)
        else:
            number = 0
            for taken, (old, new) in enumerate(pairwise(marched), start=1):
                if quasi_static:
                    marcher.advance(new, QUASI_STATIC_STEP)
                elif taken <= startup:  # Rannacher: two backward Euler half-steps
                    half = (new - old) / 2
                    marcher.advance(old + half, half, theta=1.0)
                    marcher.advance(new, half, theta=1.0)
                else:
                    marcher.advance(new, new - old)
                if new not in outputs:  # an instant of an event, not an output (ADR 0043)
                    if observe is not None:
                        observe(new, state)
                    continue
                number += 1
                progress.time_step(number, last, new, new - old, times[-1])
                if observe is not None:
                    observe(new, state)
                if write is not None and (number % step.output_every == 0 or number == last):
                    write(new, state)
        if last_step is not None:
            last_step(stepper.residual, stepper.instant)
        if rate is not None and not quasi_static and not isinstance(forms, BlockForms):
            last_rate(stepper, state, rate)
    if statistics is not None and isinstance(stepper, NewtonThetaStepper):
        statistics.add(stepper.newton.statistics)
    return stepper.iterations if isinstance(stepper, NewtonThetaStepper) else 0


def _floating_steps(
    stepper: ThetaStepper | NewtonThetaStepper,
    context: FenicsxContext,
    options: Mapping[str, Any],
    constraint: Any,
    parents: Sequence[Any],
    quasi_static: bool,
    primary: int | None = None,
) -> FloatingSteps | None:
    """Return the stepper with what round-off spoils corrected, or checked.

    ``None`` for a field that is not measured (:func:`~.floating_parts.floating_parts`).
    """
    linear = isinstance(stepper, ThetaStepper)
    solved = stepper.state if isinstance(stepper, ThetaStepper) else stepper.unknown
    found = floating_parts(
        context,
        stepper.residual,
        parts(solved),
        options,
        constraint,
        parents,
        correct=linear,
        adds_up=not quasi_static,
        primary=primary,
    )
    if found is None:
        return None

    def system() -> tuple[Any, Any]:
        if isinstance(stepper, ThetaStepper):
            return stepper.operators[-1].matrix, stepper.operators[-1].solver
        return newton_system(stepper.newton)

    return FloatingSteps(stepper, found, system)


def _after(
    solved: Callable[[float, Any, float, float | None], None],
    stepper: ThetaStepper | NewtonThetaStepper,
    quasi_static: bool,
    observe: Callable[[float, Any], None] | None,
) -> Callable[[float, Any], None]:
    """Return an ``observe`` that first gives ``solved`` the step just taken (see integrate)."""

    def both(at: float, state: Any) -> None:
        length = None if quasi_static else 1 / float(stepper.rate.value)
        solved(at, stepper.residual, stepper.instant, length)
        if observe is not None:
            observe(at, state)

    return both


def _work_counters(
    stepper: ThetaStepper | NewtonThetaStepper | SecondOrderStepper,
    states: ImplicitStates | None,
) -> list[tuple[Any, dict[str, str | None]]]:
    """Return the counts of work a repeated time window takes back (ADR 0053)."""
    found: list[tuple[Any, dict[str, str | None]]] = []
    if isinstance(stepper, NewtonThetaStepper):
        found.append((stepper, {"iterations": "newton_iterations_repeated"}))
        counts = stepper.newton.statistics
        found.append((counts, dict.fromkeys(f.name for f in fields(counts))))
    elif isinstance(stepper, NewtonAlphaStepper):
        counts = stepper.newton.statistics
        names: dict[str, str | None] = dict.fromkeys(f.name for f in fields(counts))
        found.append((counts, names | {"iterations": "newton_iterations_repeated"}))
    if states:
        found.append((states, dict.fromkeys(("solves", "steps", "most"))))
    return found


class _CheckedSteps:
    """A stepper that calls ``before`` with the time of every solve, set in the forms' ``time``."""

    def __init__(self, stepper: Any, time: Any, before: Callable[[float], None]) -> None:
        """Wrap ``stepper``."""
        self.stepper = stepper
        self.time = time
        self.before = before

    def __getattr__(self, name: str) -> Any:
        """Read the wrapped stepper's attributes (``newton``, ``residual``, ...)."""
        return getattr(self.stepper, name)

    def advance(self, new_time: float, dt: float, theta: float | None = None) -> Any:
        """Call ``before``, then solve the step to ``new_time`` (s) from the time it was at."""
        start = float(self.time.value)
        self.time.value = new_time
        try:
            self.before(new_time)
        finally:
            self.time.value = start
        return self.stepper.advance(new_time, dt, theta)


class _CoupledSteps:
    """A stepper whose every step is iterated with the implicit user state variables.

    :meth:`advance` solves the step, and while the states do not agree with
    the field (:meth:`ImplicitStates.solve`) puts :math:`u^n` back and solves it
    again; Newton starts again from the last solution. Everything else is the
    wrapped stepper's.
    """

    def __init__(
        self,
        stepper: ThetaStepper | NewtonThetaStepper,
        state: Any,
        states: ImplicitStates,
        solve: Callable[..., Any] | None = None,
    ) -> None:
        """Wrap ``stepper``, whose state is ``state``; ``solve`` is its ``advance`` if wrapped."""
        self.solve = stepper.advance if solve is None else solve
        self.stepper = stepper
        self.state = state
        self.states = states

    def __getattr__(self, name: str) -> Any:
        """Read the wrapped stepper's attributes (``newton``, ``residual``, ...)."""
        return getattr(self.stepper, name)

    def advance(self, new_time: float, dt: float, theta: float | None = None) -> Any:
        """Solve the step to ``new_time`` (s) together with the states (see the class)."""
        start = snapshot(self.state)
        stepper = self.stepper

        def first() -> None:
            self.solve(new_time, dt, theta)

        def again() -> None:
            if isinstance(stepper, NewtonThetaStepper):
                stepper.guess = snapshot(self.state)
            restore(self.state, start)
            self.solve(new_time, dt, theta)

        self.states.solve(new_time, first, again)
        return self.state


class _EliminatedSteps:
    """A stepper whose forms solve the eliminated user state variables with the field.

    :meth:`advance` gives them the level the solve starts from and keeps what it ends with
    (:class:`~omphys.infrastructure.fenicsx.state_elimination.StateElimination`). Everything
    else is the wrapped stepper's.
    """

    def __init__(
        self,
        stepper: ThetaStepper | NewtonThetaStepper,
        state: Any,
        unknown: Any,
        elimination: StateElimination,
        theta: float,
    ) -> None:
        """Wrap ``stepper``; the variables read the field from ``unknown``."""
        self.stepper = stepper
        self.state = state
        self.unknown = unknown
        self.elimination = elimination
        self.default = theta

    def __getattr__(self, name: str) -> Any:
        """Read the wrapped stepper's attributes (``newton``, ``residual``, ...)."""
        return getattr(self.stepper, name)

    def advance(self, new_time: float, dt: float, theta: float | None = None) -> Any:
        """Solve the step to ``new_time`` (s) together with the variables (see the class)."""
        copy_field(self.unknown, self.state)
        self.elimination.begin(new_time, dt, self.default if theta is None else theta)
        self.stepper.advance(new_time, dt, theta)
        copy_field(self.unknown, self.state)
        self.elimination.finish(new_time)
        return self.state


def last_rate(
    stepper: ThetaStepper | NewtonThetaStepper | _CoupledSteps, state: Any, rate: Any
) -> None:
    r"""Set ``rate`` to :math:`(u^{n+1} - u^n)/\Delta t` of the stepper's last step (ADR 0044).

    The backward difference of the last step (of its last half-step with
    adaptive steps or the Crank-Nicolson start-up): the rate at the new level
    to first order in the step, at its middle to second order. ``state`` and
    ``rate`` live on the same space, as does the stepper's :attr:`previous`.
    """
    previous = stepper.previous
    factor = float(stepper.rate.value)
    rate.x.array[:] = (state.x.array - previous.x.array) * factor


def _zero_mass(space: Any, mesh: Any, dx: Any = None) -> Any:
    """Return the zero bilinear form ``0 u v dx`` on ``space``: a quasi-static physics' mass.

    ``dx`` is the measure on ``mesh``, of one group of a broken field; the whole mesh without it.
    """
    import ufl
    from dolfinx import default_scalar_type, fem

    zero = fem.Constant(mesh, default_scalar_type(0.0))
    u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
    return zero * ufl.inner(u, v) * (ufl.dx(domain=mesh) if dx is None else dx)


def _march_adaptive(
    stepper: ThetaStepper | NewtonThetaStepper | _CoupledSteps | _EliminatedSteps,
    step: Transient,
    state: Any,
    theta: float,
    write: Callable[[float, Any], None] | None,
    observe: Callable[[float, Any], None] | None = None,
    instants: Sequence[float] = (),
    window: WindowMarch | None = None,
) -> StepStatistics:
    r"""Integrate over ``step.span`` with adaptive steps chosen by step doubling.

    Each attempt from :math:`t` with step :math:`h` takes one step of :math:`h`
    (:math:`u_h`) and, from the same start, two of :math:`h/2`
    (:math:`u_{h/2}`). For a scheme of order :math:`p` the local error of
    :math:`u_{h/2}` is estimated by Richardson's
    :math:`\|u_{h/2} - u_h\|_\infty / (2^p - 1)`, divided by the size of the
    field :math:`\max(\|u_{h/2}\|_\infty, \|u(t)\|_\infty)`; both norms are
    reduced over the processes, so every process takes the same decision.
    An accepted attempt keeps :math:`u_{h/2}` (not extrapolated: local
    extrapolation would make Crank-Nicolson unstable for stiff modes). A
    rejected one, or one whose solve failed (``SimulationError``: Newton or the
    linear solver did not converge), starts again from :math:`u(t)` with the
    smaller step the :class:`~omphys.domain.study.StepController` proposes.

    With Newton's method the pseudo-transient continuation is off: a step
    whose Newton solve fails is retried smaller, which is the natural
    continuation of a transient (ADR 0023, answer 3). Only if the step would
    fall below ``min_step`` is the continuation turned on, for one attempt at
    ``min_step``, as a last resort.

    With Crank-Nicolson the first :data:`STARTUP_STEPS` accepted steps are
    backward Euler (order 1), as in the Rannacher start-up of the fixed step.
    The instants of the span are hit exactly and written as with a fixed step
    (every ``output_every`` instants and the last). With a ``window`` (ADR 0053) it
    sets the instants to land on, observes and writes, and may send the march back
    to the start of a time window.

    Raises
    ------
    SimulationError
        If the step falls below the smallest allowed (``min_step``).
    """
    import numpy as np
    from mpi4py import MPI

    assert step.adaptive is not None
    span = step.span
    controller = StepController.over(step.adaptive, span)
    functions = parts(state)
    owned = [
        f.function_space.dofmap.index_map.size_local * f.function_space.dofmap.index_map_bs
        for f in functions
    ]
    comm = functions[0].function_space.mesh.comm

    def values() -> Any:
        """Return the owned values of every group, end to end."""
        return np.concatenate([f.x.array[:n] for f, n in zip(functions, owned, strict=True)])

    startup = STARTUP_STEPS if theta != 1 else 0
    times = span.times
    last = len(times) - 1
    outputs = set(times)
    now = times[0]
    number = 0
    newton = getattr(stepper, "newton", None)  # NewtonSolver of a NewtonThetaStepper
    if newton is not None:
        newton.continuation = False
        newton.holds = True  # what it warns of, until the step is accepted
    if window is not None:
        window.follow(controller)
    for target in _with_instants(times, instants)[1:] if window is None else [times[-1]]:
        while now < target:
            limit = target if window is None else window.bound(now)
            if limit is None:  # the co-simulation ends before the span
                break
            new = controller.propose(now, limit)
            if window is None:  # which may go back to its start, and is not slow for that
                progress.warn_once(controller.dragging())
            dt = new - now
            weight = 1.0 if controller.statistics.accepted < startup else theta
            order = 1 if weight == 1 else 2
            start = snapshot(state)
            begin = values()
            try:
                stepper.advance(new, dt, weight)
                coarse = values()
                restore(state, start)
                if newton is not None:  # the whole step only estimates the error
                    newton.early = None
                stepper.advance(now + dt / 2, dt / 2, weight)
                stepper.advance(new, dt / 2, weight)
            except SimulationError as error:
                restore(state, start)
                controller.fail(dt)
                if controller.exhausted and newton is not None and not newton.continuation:
                    newton.continuation = True  # last resort, one attempt at min_step
                    controller.step = controller.min_step
                    continue
                if controller.exhausted:
                    msg = controller.why_stopped(now, failure=error)
                    raise SimulationError(msg, error.location) from error
                continue
            fine = values()
            local = np.array(
                [
                    np.max(np.abs(fine - coarse), initial=0.0),
                    max(np.max(np.abs(fine), initial=0.0), np.max(np.abs(begin), initial=0.0)),
                ]
            )
            norms = np.empty_like(local)
            comm.Allreduce(local, norms, op=MPI.MAX)
            difference, size = (float(v) for v in norms)
            error_estimate = controller.relative_error(difference / (2**order - 1), size)
            if newton is not None:
                newton.continuation = False
            if controller.judge(dt, error_estimate, order):
                if newton is not None:
                    newton.tell()
                if window is not None:
                    now = window.accept(new, dt)
                    if window.finished:
                        break
                    continue
                now = new
                progress.time_step(controller.statistics.accepted, None, now, dt, times[-1])
                if observe is not None:
                    observe(now, state)
                continue
            restore(state, start)
            if controller.exhausted:
                msg = controller.why_stopped(now, error=error_estimate)
                raise SimulationError(msg)
        if window is not None or target not in outputs:  # written by the window, or an event's
            continue
        number += 1
        if write is not None and (number % step.output_every == 0 or number == last):
            write(target, state)
    return controller.statistics


def _with_instants(times: Sequence[float], instants: Sequence[float]) -> list[float]:
    """Return the span's instants and the others inside it, sorted, near duplicates merged."""
    if not instants:
        return list(times)
    from omphys.infrastructure.fenicsx.events import merge_instants

    step = (times[-1] - times[0]) / max(len(times) - 1, 1)
    return merge_instants(times, instants, step)


class _System:
    """The forms of a stepper as blocks: one for a continuous field, one per group if broken.

    The steppers build their forms row by row on lists; :meth:`unwrap` and
    :meth:`compile` give dolfinx a single form for a continuous field (as
    before blocks existed) and the nested lists, with the sub-meshes' entity
    maps, for a broken one. Matrices and vectors of a broken field are single
    PETSc objects (``kind="mpi"``). With a periodic ``constraint`` (ADR 0052)
    the matrices and vectors are those of the constrained space
    (:class:`~omphys.infrastructure.fenicsx.constraints.ConstrainedAssembly`);
    the state stays on the formulation's space.
    """

    def __init__(self, forms: LinearForms | BlockForms, constraint: Any = None) -> None:
        """Read the blocks of ``forms``; ``constraint`` is a ``PeriodicSpace``."""
        self.blocked = isinstance(forms, BlockForms)
        self.constrained: Any = None
        if constraint is not None:
            if self.blocked:
                msg = "periodic constraints are not available on a field broken on interfaces"
                raise SimulationError(msg)
            from omphys.infrastructure.fenicsx.constraints import ConstrainedAssembly

            self.constrained = ConstrainedAssembly(constraint)
        if isinstance(forms, BlockForms):
            self.a: list[list[Any]] = [list(row) for row in forms.a]
            self.L: list[Any] = list(forms.L)
            self.spaces: list[Any] = list(forms.spaces)
            self.entity_maps: list[Any] = list(forms.entity_maps)
            self.measures: list[Any] = list(forms.measures)
            self.mesh: Any = forms.mesh
        else:
            self.a, self.L, self.spaces = [[forms.a]], [forms.L], [forms.space]
            self.entity_maps, self.measures = [], []
            self.mesh = forms.space.mesh
        self.bcs: list[Any] = list(forms.bcs)

    def blocks(self, value: Any) -> list[Any]:
        """Return a per-block value as a list (``[value]`` for a continuous field)."""
        return list(value) if self.blocked else [value]

    def unwrap(self, rows: list[Any]) -> Any:
        """Return rows as dolfinx takes them: the list if broken, the only row otherwise."""
        return rows if self.blocked else rows[0]

    def compile(self, rows: list[Any]) -> Any:
        """Compile rows (a vector) or rows of blocks (a matrix) with dolfinx."""
        from dolfinx import fem

        if self.blocked:
            return fem.form(settled(rows), entity_maps=self.entity_maps or None)
        first = rows[0]
        return fem.form(settled(first[0] if isinstance(first, list) else first))

    def compile_lhs(self, rows: list[Any]) -> Any:
        """Compile the matrix of the steps, through which their Dirichlet values are lifted."""
        if self.constrained is not None:
            self.constrained.lift_through(rows[0][0])
        return self.compile(rows)

    def bcs_by_block(self) -> list[list[Any]]:
        """Return the Dirichlet conditions of each block."""
        return bcs_by_block(self.spaces, self.bcs) if self.blocked else [self.bcs]

    def create_vector(self) -> Any:
        """Create a PETSc vector for the right-hand side or the solution."""
        from dolfinx.fem.petsc import create_vector

        if self.constrained is not None:
            return self.constrained.create_vector()
        if self.blocked:
            return create_vector(self.spaces, kind="mpi")
        return create_vector(self.spaces[0])

    def assemble_matrix(self, lhs: Any) -> Any:
        """Assemble the compiled left-hand side with the Dirichlet conditions."""
        from dolfinx.fem.petsc import assemble_matrix

        if self.constrained is not None:
            return self.constrained.assemble_matrix(lhs, self.bcs)
        if self.blocked:
            matrix = assemble_matrix(lhs, bcs=self.bcs, kind="mpi")
        else:
            matrix = assemble_matrix(lhs, bcs=self.bcs)
        matrix.assemble()
        return matrix

    def assemble_vector(self, vector: Any, rhs: Any, lhs: Any) -> None:
        """Assemble the right-hand side into ``vector``, lifted by the Dirichlet conditions."""
        from dolfinx.fem import bcs_by_block, extract_function_spaces
        from dolfinx.fem.petsc import apply_lifting, assemble_vector, set_bc
        from petsc4py import PETSc

        if self.constrained is not None:
            self.constrained.assemble_vector(vector, rhs)
            self.constrained.apply_lifting(vector, lhs, self.bcs)
            vector.ghostUpdate(addv=PETSc.InsertMode.ADD_VALUES, mode=PETSc.ScatterMode.REVERSE)
            set_bc(vector, self.bcs)
            return
        with vector.localForm() as local:
            local.set(0.0)
        assemble_vector(vector, rhs)
        if self.blocked:
            apply_lifting(vector, lhs, bcs=bcs_by_block(extract_function_spaces(lhs, 1), self.bcs))
            vector.ghostUpdate(addv=PETSc.InsertMode.ADD_VALUES, mode=PETSc.ScatterMode.REVERSE)
            set_bc(vector, bcs_by_block(extract_function_spaces(rhs), self.bcs))
            return
        apply_lifting(vector, [lhs], [self.bcs])
        vector.ghostUpdate(addv=PETSc.InsertMode.ADD_VALUES, mode=PETSc.ScatterMode.REVERSE)
        set_bc(vector, self.bcs)

    def assemble_load(self, vector: Any, form: Any) -> None:
        """Assemble a compiled linear ``form`` into ``vector``, without lifting (ghosts summed)."""
        from dolfinx.fem.petsc import assemble_vector
        from petsc4py import PETSc

        if self.constrained is not None:
            self.constrained.assemble_vector(vector, form)
        else:
            with vector.localForm() as local:
                local.set(0.0)
            assemble_vector(vector, form)
        vector.ghostUpdate(addv=PETSc.InsertMode.ADD_VALUES, mode=PETSc.ScatterMode.REVERSE)

    def assign(self, vector: Any, state: Any, *, offset: bool = True) -> None:
        """Copy a solved PETSc vector into the state (ghosts updated).

        With a constraint the slaves are set from their masters first;
        ``offset=False`` for a field that is zero where the solution is prescribed.
        """
        from dolfinx.fem.petsc import assign
        from petsc4py import PETSc

        if self.constrained is not None:
            self.constrained.assign(vector, state, offset=offset)
            return
        vector.ghostUpdate(addv=PETSc.InsertMode.INSERT, mode=PETSc.ScatterMode.FORWARD)
        assign(vector, list(parts(state)) if self.blocked else state)


class _Operator:
    """A matrix of :class:`ThetaStepper` for one (step, θ) and the KSP that factorised it."""

    def __init__(self, dt: float, theta: float, matrix: Any, solver: Any) -> None:
        """Keep the step (s), θ, the PETSc matrix and its KSP."""
        self.dt = dt
        self.theta = theta
        self.matrix = matrix
        self.solver = solver

    def destroy(self) -> None:
        """Free the KSP and the matrix."""
        self.solver.destroy()
        self.matrix.destroy()


class _Theta:
    """θ of a stepper: fixed for backward Euler, a dolfinx constant otherwise.

    With θ = 1 the terms of the old time level are left out of the forms
    (cheaper, and UFL does not allow a zero multiple of a form). Any other θ is
    compiled as a constant, so the same forms also take backward Euler steps.
    """

    def __init__(self, mesh: Any, theta: float) -> None:
        """Create the constant on ``mesh`` with the value ``theta``."""
        from dolfinx import default_scalar_type, fem

        self.default = theta
        self.variable = theta != 1
        self.constant = fem.Constant(mesh, default_scalar_type(theta))

    def set(self, theta: float | None) -> float:
        """Use ``theta`` (the default if ``None``) for the next step; return it.

        Raises
        ------
        ValueError
            If the forms were compiled for backward Euler and ``theta`` is not 1.
        """
        value = self.default if theta is None else theta
        if not self.variable and value != 1:
            msg = f"a backward Euler stepper cannot take a step with theta = {value:g}"
            raise ValueError(msg)
        self.constant.value = value
        return value


def alpha_parameters(spectral_radius: float) -> tuple[float, float, float, float]:
    r"""Return :math:`(\alpha_m, \alpha_f, \beta, \gamma)` of generalized-alpha for ``rho_inf``.

    Chung and Hulbert (1993): :math:`\alpha_m = (2\rho_\infty - 1)/(\rho_\infty + 1)`,
    :math:`\alpha_f = \rho_\infty/(\rho_\infty + 1)`,
    :math:`\gamma = 1/2 - \alpha_m + \alpha_f`,
    :math:`\beta = (1 - \alpha_m + \alpha_f)^2/4`. ``rho_inf = 1`` gives
    :math:`\alpha_m = \alpha_f = 1/2`, :math:`\beta = 1/4`, :math:`\gamma = 1/2`:
    Newmark's average acceleration, which conserves the energy.
    """
    rho = float(spectral_radius)
    alpha_m = (2 * rho - 1) / (rho + 1)
    alpha_f = rho / (rho + 1)
    gamma = 0.5 - alpha_m + alpha_f
    beta = 0.25 * (1 - alpha_m + alpha_f) ** 2
    return alpha_m, alpha_f, beta, gamma


def at_the_end(new: Any, old: Any, alpha_m: float, alpha_f: float) -> Any:
    r"""Acceleration at :math:`t_{n+1}`, of second order, from two of generalized-alpha's.

    The scheme's :math:`a_{n+1}` follows the acceleration of the instant
    :math:`t_{n+1} - (\alpha_f - \alpha_m) \Delta t`, so it is of first order at
    :math:`t_{n+1}` unless :math:`\alpha_m = \alpha_f` (:math:`\rho_\infty = 1`).
    """
    return new + (alpha_f - alpha_m) * (new - old)


def newmark_rates(
    u: Any, start: Sequence[Any], dt: float, beta: float, gamma: float
) -> tuple[Any, Any]:
    """Return the velocity and the acceleration at the end of a step ``dt`` (s), by Newmark.

    ``u`` is the displacement there and ``start`` the displacement, velocity and acceleration the
    step started from, as arrays.
    """
    u0, v0, a0 = start
    c0, c1, c2 = 1 / (beta * dt**2), 1 / (beta * dt), 1 / (2 * beta) - 1
    a = c0 * (u - u0) - c1 * v0 - c2 * a0
    return v0 + dt * ((1 - gamma) * a0 + gamma * a), a


def viscous_form(
    formulation: Any, context: FenicsxContext, setup: PhysicsSetup, space: Any
) -> Any | None:
    """Return the formulation's own damping form (:class:`~.context.ViscousDamping`), if any."""
    build = getattr(formulation, "viscous_damping", None)
    return None if build is None else build(context, setup, space)


def energy_unit(context: FenicsxContext, setup: PhysicsSetup) -> str | None:
    """SI unit of the energies of a physics with inertia; ``None`` for joules by definition.

    An equation that declares the unit of its residual (a ``pde``) has energies in that unit
    times the field's times a volume, which need not be joules.
    """
    residual = setup.interface.residual_unit
    if residual is None:
        return None
    field = setup.interface.variables[0].unit
    return si_symbol(f"({residual})*({field})*{context.volume_measure_unit}") or "1"


def energy_entry(
    at: float, stepper: Any, unit: str | None, energies: tuple[float, float]
) -> dict[str, float]:
    """Return the energies of an instant for the manifest, named with ``_J`` where they are J.

    ``prescribed_work`` is the part of ``work`` done by the prescribed values that move.
    """
    names = ("kinetic", "strain", "work", "dissipated", "prescribed_work")
    values = (*energies, stepper.work, stepper.dissipated, stepper.reactions.work)
    suffix = "_J" if unit is None else ""
    entry = {name + suffix: value for name, value in zip(names, values, strict=True)}
    return {"time_s": at, **entry}


def work_of(terms: NonlinearTerms | None, couplings: Sequence[Any] = ()) -> list[str]:
    """Say in the manifest what the work of a physics with inertia counts."""
    found = ["loads"]
    if terms is not None and terms.loads is not None:
        found.append("follower loads")
    if couplings:
        found.append("couplings")
    return [*found, "prescribed values"]


def prescribed(bcs: Sequence[Any], owned: int) -> Any:
    """Return this process's own degrees of freedom that Dirichlet conditions fix.

    Their values are exact at every instant, so an error estimate leaves them out. With
    ``rho_inf = 1`` nothing damps the alternation of their acceleration, which Newmark's
    updates take from the prescribed values: read as an error, it shrinks the steps without
    end (ADR 0028, note of 2026-12-27).
    """
    import numpy as np

    fixed = [np.asarray(bc.dof_indices()[0]) for bc in bcs]
    every = np.concatenate(fixed) if fixed else np.zeros(0, dtype=np.int32)
    return every[every < owned]


class ReactionWork:
    r"""Work of the reactions of prescribed values that move, step by step (ADR 0028).

    A step that balanced the residual :math:`r` (:attr:`GeneralizedAlphaStepper.step_residual`)
    needed the reaction :math:`r_i` at each prescribed degree of freedom, which moved by
    :math:`\Delta u_i`: the work is :math:`\sum_i r_i \Delta u_i`, over those only, so what
    the solver left at the free ones is not hidden in it. With a periodic condition the
    prescribed part is what is left of :math:`\Delta u` without the motion that the free
    degrees of freedom give, to themselves and to the ones that follow them: the forces that
    tie two sides do no work over the free motion and are counted once over the prescribed one.

    Parameters
    ----------
    residual : Any
        UFL residual of the last step solved.
    space : Any
        The formulation's space, of ``residual``'s test function.
    bcs : sequence
        The Dirichlet conditions.
    constraint : PeriodicSpace, optional
        The periodic conditions of the physics.
    maps : Any, optional
        Entity maps of the forms.
    """

    def __init__(
        self,
        residual: Any,
        space: Any,
        bcs: Sequence[Any],
        constraint: Any = None,
        maps: Any = None,
    ) -> None:
        """Keep the parts; the form is compiled at the first step that moves a value."""
        from dolfinx import fem

        self.work = 0.0
        """Work since the start, in the unit of the energies."""
        self._residual, self._maps, self._constraint = residual, maps, constraint
        self._moved = fem.Function(space)
        dofmap = space.dofmap
        self._fixed = prescribed(
            bcs, (dofmap.index_map.size_local + dofmap.index_map.num_ghosts) * dofmap.index_map_bs
        )
        self._owned = dofmap.index_map.size_local * dofmap.index_map_bs
        self._form: Any = None

    def add(self, increment: Any) -> float:
        """Return the work of the step that moved the field by ``increment``, and count it."""
        import numpy as np
        from dolfinx import fem
        from mpi4py import MPI

        comm = increment.function_space.mesh.comm
        fixed = increment.x.array[self._fixed]
        if not comm.allreduce(bool(np.any(fixed)), op=MPI.LOR):
            return 0.0
        moved = self._moved.x.array
        if self._constraint is None:
            moved[:] = 0.0
            moved[self._fixed] = fixed
        else:
            from omphys.infrastructure.fenicsx.constraints import copy_owned

            free = fem.Function(self._constraint.space)
            copy_owned(free, increment)
            free.x.array[self._fixed[self._fixed < self._owned]] = 0.0
            free.x.scatter_forward()
            self._constraint.complete(free, offset=False)
            copy_owned(self._moved, free)
            moved[:] = increment.x.array - moved
        if self._form is None:
            import ufl

            moved = settled(ufl.action(self._residual, self._moved))
            self._form = fem.form(moved, entity_maps=self._maps)
        work = float(comm.allreduce(fem.assemble_scalar(self._form), op=MPI.SUM))
        self.work += work
        return work


class GeneralizedAlphaStepper:
    r"""Advance a linear second-order physics in time by generalized-alpha (ADR 0028).

    Solves :math:`M \ddot u + C \dot u + K u = F(t)` with :math:`K` from ``forms.a``,
    :math:`F(t)` from ``forms.L``, :math:`M` from the formulation's ``mass`` and
    damping :math:`C = a_M M + b_K K + C_v`, Rayleigh's and the formulation's own. Each step
    balances
    :math:`M a_{n+1-\alpha_m} + C v_{n+1-\alpha_f} + K u_{n+1-\alpha_f} =
    F(t_{n+1-\alpha_f})` with Newmark's updates, written for the unknown
    displacement :math:`u_{n+1}` so that Dirichlet conditions (at
    :math:`t_{n+1}`) apply to it directly; velocity and acceleration follow from
    the updates. The effective matrix
    :math:`(1-\alpha_m) M/(\beta\Delta t^2) + (1-\alpha_f)\gamma C/(\beta\Delta t)
    + (1-\alpha_f) K` is factorised once per step size.

    Parameters
    ----------
    forms : LinearForms
        ``a``, ``L`` and the Dirichlet conditions, from the formulation.
    mass : Any
        UFL bilinear form ``m(u, v)`` (for a displacement, ``rho u . v dx``).
    time : Any
        The dolfinx constant that ``L`` and the Dirichlet data use for the time.
    state : Any
        dolfinx function with :math:`u^n`; each step overwrites it with :math:`u^{n+1}`.
    velocity : Any
        dolfinx function with :math:`\dot u^n` (field unit per second); updated each step.
    spectral_radius : float
        :math:`\rho_\infty` in [0, 1].
    petsc_options : Mapping
        PETSc options of the linear solver.
    prefix : str
        PETSc options prefix, unique per solve.
    update : callable, optional
        Interpolates time-dependent Dirichlet data at the constant ``time``.
    rayleigh : tuple of float, optional
        :math:`(a_M, b_K)`, in 1/s and s; no damping by default.
    viscous : Any, optional
        UFL bilinear form of :math:`C_v`, of a term in the first time derivative
        (:class:`~.context.ViscousDamping`).
    constraint : Any, optional
        The :class:`~omphys.infrastructure.fenicsx.constraints.PeriodicSpace` of the
        physics' periodic conditions (ADR 0052): the initial acceleration and every step are solved
        on the constrained space; state, velocity and acceleration stay on the
        formulation's space, with the target values set from the source.
    """

    def __init__(
        self,
        forms: LinearForms,
        mass: Any,
        time: Any,
        state: Any,
        velocity: Any,
        spectral_radius: float,
        petsc_options: Mapping[str, Any],
        prefix: str,
        update: Callable[[], None] | None = None,
        rayleigh: tuple[float, float] = (0.0, 0.0),
        constraint: Any = None,
        nearly_null: NearNullspace | None = None,
        viscous: Any = None,
        mixed: MixedSteps | None = None,
    ) -> None:
        """Compile the forms; :meth:`start` computes the initial acceleration."""
        import ufl
        from dolfinx import default_scalar_type, fem

        self.system = _System(forms, constraint)
        self.nearly_null = nearly_null
        space = forms.space
        mesh = space.mesh
        self.comm = mesh.comm
        self.time = time
        self.state = state
        self.velocity = velocity
        self.acceleration = fem.Function(space, name="acceleration")
        self.end_acceleration = fem.Function(space)  # see at_the_end
        self.update = update
        self.options = dict(petsc_options)
        self.prefix = prefix
        self.bcs = list(forms.bcs)
        self.alpha_m, self.alpha_f, self.beta, self.gamma = alpha_parameters(spectral_radius)
        self.damping_mass, self.damping_stiffness = (float(c) for c in rayleigh)
        self.mass_weight = fem.Constant(mesh, default_scalar_type(1.0))
        self.stiffness_weight = fem.Constant(mesh, default_scalar_type(1.0))
        self.on_mass = fem.Function(space)  # known part of the step that M acts on
        self.on_stiffness = fem.Function(space)  # and the part K acts on
        effective = self.mass_weight * mass + self.stiffness_weight * forms.a
        known = forms.L + ufl.action(mass, self.on_mass) + ufl.action(forms.a, self.on_stiffness)
        self.on_viscous: Any = None  # and the part C_v acts on
        if viscous is not None:
            self.viscous_weight = fem.Constant(mesh, default_scalar_type(1.0))
            self.on_viscous = fem.Function(space)
            effective += self.viscous_weight * viscous
            known += ufl.action(viscous, self.on_viscous)
        self.mixed = mixed
        self.end_time = clock(mesh)  # t_{n+1}
        loads = forms.L
        if mixed is not None:  # the constraint at the end of the step
            at_end = ufl.replace(forms.L, {time: self.end_time})
            known = mixed.split(known, self.stiffness_weight * at_end)
            loads = mixed.field_rows(loads)
        self.lhs = self.system.compile_lhs([[effective]])
        self.rhs = fem.form(settled(known))
        self.load_time = clock(mesh)  # t_{n+1-alpha_f}
        self.step_residual = ufl.replace(
            ufl.action(effective, state) - known, {time: self.load_time}
        )
        """What the last step balanced, inertia and damping included, for the reactions.

        It is of the instant :attr:`load_time` and zero, to round-off, off the fixed
        degrees of freedom: the reactions add up to the loads minus the rate of momentum.
        """
        initial = forms.L - ufl.action(forms.a, state)
        if self.damping_mass:
            initial -= self.damping_mass * ufl.action(mass, velocity)
        if self.damping_stiffness:
            initial -= self.damping_stiffness * ufl.action(forms.a, velocity)
        if viscous is not None:
            initial -= ufl.action(viscous, velocity)
        self._initial = (mass, initial)
        self.initial_rhs = fem.form(settled(initial))
        self.mass_form = fem.form(mass)
        self.kinetic = fem.form(0.5 * ufl.action(ufl.action(mass, velocity), velocity))
        self.strain = fem.form(0.5 * ufl.action(ufl.action(forms.a, state), state))
        self.increment = fem.Function(space)  # u_{n+1} - u_n
        self.mid_velocity = fem.Function(space)  # v_{n+1-alpha_f}
        self.load_work = fem.form(settled(ufl.action(loads, self.increment)))
        dissipation = None
        if self.damping_mass:
            dissipation = self.damping_mass * ufl.action(
                ufl.action(mass, self.mid_velocity), self.increment
            )
        if self.damping_stiffness:
            stiffness = self.damping_stiffness * ufl.action(
                ufl.action(forms.a, self.mid_velocity), self.increment
            )
            dissipation = stiffness if dissipation is None else dissipation + stiffness
        if viscous is not None:
            lost = ufl.action(ufl.action(viscous, self.mid_velocity), self.increment)
            dissipation = lost if dissipation is None else dissipation + lost
        self.dissipation = None if dissipation is None else fem.form(dissipation)
        self.work = 0.0
        """Work of the loads and of the reactions of moving prescribed values since the start,
        in J (J/m in plane 2D)."""
        moved = self.bcs if mixed is None else mixed.conditions(self.bcs)
        self.reactions = ReactionWork(self.step_residual, space, moved, constraint)
        self.dissipated = 0.0
        """Energy taken out by the damping since the start, in J (J/m in plane 2D)."""
        self.residual = ufl.action(forms.a, state) - forms.L
        """UFL residual ``a(u) - L`` at the state, without inertia."""
        self.balance = self.residual + ufl.action(mass, self.end_acceleration)
        """The same with inertia and damping at the end of the step (co-simulation)."""
        if self.damping_mass:
            self.balance += self.damping_mass * ufl.action(mass, velocity)
        if self.damping_stiffness:
            self.balance += self.damping_stiffness * ufl.action(forms.a, velocity)
        if viscous is not None:
            self.balance += ufl.action(viscous, velocity)
        self.vector = self.system.create_vector()
        self.solution = self.system.create_vector()
        self.operator: _Operator | None = None
        self.refined: RefinedMotion | None = None
        """Takes out what the round-off of the matrix does to the steps, if set."""

    def __enter__(self) -> GeneralizedAlphaStepper:
        """Return the stepper."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Free the PETSc objects."""
        self.close()

    def close(self) -> None:
        """Free the PETSc objects."""
        if self.operator is not None:
            self.operator.destroy()
            self.operator = None
        self.vector.destroy()
        self.solution.destroy()

    def _ksp(self, matrix: Any) -> Any:
        """Return a KSP with this stepper's options on ``matrix``."""
        from petsc4py import PETSc

        solver = PETSc.KSP().create(self.comm)
        solver.setOptionsPrefix(self.prefix)
        options = PETSc.Options()
        for key, value in self.options.items():
            options[f"{self.prefix}{key}"] = value
        solver.setFromOptions()
        for key in self.options:
            del options[f"{self.prefix}{key}"]
        solver.setOperators(matrix)
        prepare_linear_solver(solver)
        return solver

    def _solve(self, solver: Any, at: float) -> None:
        """Solve into :attr:`solution`, raising if the solver did not converge."""
        solver.solve(self.vector, self.solution)
        reason = solver.getConvergedReason()
        if reason < 0:
            msg = f"linear solver did not converge at t = {at:g} s (PETSc reason {reason})"
            raise SimulationError(msg)

    def start(self, at: float) -> None:
        """Compute the initial acceleration from ``M a0 = F(t0) - C v0 - K u0``.

        ``at`` is the initial time, in s. Constrained degrees of freedom start
        with zero acceleration.
        """
        self.time.value = at
        if self.update is not None:
            self.update()
        if self.mixed is not None:
            mass, load = self._initial
            functions = (self.state, self.velocity, self.acceleration)
            self.mixed.prescribe(*functions[1:], self.bcs, self.time, self.update)
            self.mixed.start(
                mass, load, *functions, self.bcs, self.options, self.prefix, self.beta
            )
            return
        matrix = self.system.assemble_matrix(self.mass_form)
        self.system.assemble_load(self.vector, self.initial_rhs)
        with self.vector.localForm() as local:
            for bc in self.bcs:
                local.array[bc.dof_indices()[0]] = 0.0
        solver = self._ksp(matrix)
        try:
            self._solve(solver, at)
        finally:
            solver.destroy()
            matrix.destroy()
        self.system.assign(self.solution, self.acceleration, offset=False)

    def _solver_for(self, dt: float) -> tuple[Any, float]:
        """KSP of the effective matrix for step ``dt`` (s) and the step it was built for."""
        operator = self.operator
        if operator is not None and abs(dt - operator.dt) <= _SAME_STEP * dt:
            return operator.solver, operator.dt
        if operator is not None:
            operator.destroy()
        a_m, a_f, beta, gamma = self.alpha_m, self.alpha_f, self.beta, self.gamma
        damping = (1 - a_f) * gamma / (beta * dt)
        self.mass_weight.value = (1 - a_m) / (beta * dt**2) + damping * self.damping_mass
        self.stiffness_weight.value = (1 - a_f) + damping * self.damping_stiffness
        if self.on_viscous is not None:
            self.viscous_weight.value = damping
        matrix = self.system.assemble_matrix(self.lhs)
        if self.nearly_null is not None:
            self.nearly_null.attach(matrix)
        self.operator = _Operator(dt, 0.0, matrix, self._ksp(matrix))
        return self.operator.solver, dt

    def _show(self, dt: float, u0: Any, v0: Any, a0: Any) -> None:
        """Write the displacement, velocity and acceleration a step starts from in its forms."""
        a_m, a_f, beta, gamma = self.alpha_m, self.alpha_f, self.beta, self.gamma
        c0, c1, c2 = 1 / (beta * dt**2), 1 / (beta * dt), 1 / (2 * beta) - 1
        g0, g1, g2 = gamma / (beta * dt), 1 - gamma / beta, dt * (1 - gamma / (2 * beta))
        on_damping = (1 - a_f) * (g0 * u0 - g1 * v0 - g2 * a0) - a_f * v0
        self.on_mass.x.array[:] = (
            (1 - a_m) * (c0 * u0 + c1 * v0 + c2 * a0) - a_m * a0 + self.damping_mass * on_damping
        )
        self.on_stiffness.x.array[:] = self.damping_stiffness * on_damping - a_f * u0
        if self.on_viscous is not None:
            self.on_viscous.x.array[:] = on_damping

    def _rates(self, dt: float, u: Any, *start: Any) -> tuple[Any, Any]:
        """Return :func:`newmark_rates`, zero in the auxiliary unknown of a mixed form."""
        v, a = newmark_rates(u, start, dt, self.beta, self.gamma)
        if self.mixed is not None:
            self.mixed.clear_arrays(v, a)
        return v, a

    def advance(self, new_time: float, dt: float) -> Any:
        r"""Solve for the state at ``new_time`` (s), one step ``dt`` (s) after the current one.

        Returns
        -------
        Any
            The state function, now holding :math:`u^{n+1}`; :attr:`velocity` and
            :attr:`acceleration` hold :math:`\dot u^{n+1}` and :math:`\ddot u^{n+1}`.

        Raises
        ------
        SimulationError
            If the linear solver does not converge.
        """
        a_m, a_f = self.alpha_m, self.alpha_f
        solver, dt = self._solver_for(dt)
        u0 = self.state.x.array.copy()
        v0 = self.velocity.x.array.copy()
        a0 = self.acceleration.x.array.copy()
        self._show(dt, u0, v0, a0)
        self.time.value = new_time
        if self.update is not None:  # Dirichlet data at the new time level
            self.update()
        self.time.value = new_time - a_f * dt  # loads at t_{n+1-alpha_f}
        self.load_time.value = self.time.value
        self.end_time.value = new_time
        if self.mixed is not None:
            self.mixed.hold(self.state)
        self.system.assemble_vector(self.vector, self.rhs, self.lhs)
        self._solve(solver, new_time)
        self.system.assign(self.solution, self.state)
        if self.refined is not None:
            assert self.operator is not None
            u0, v0, a0 = self.refined.follow(
                self.operator.matrix,
                solver,
                (u0, v0, a0),
                partial(self._show, dt),
                partial(self._rates, dt),
            )
        if self.mixed is not None:
            self.mixed.settle(self.state)
        u, v, a = self.state.x.array, self.velocity.x.array, self.acceleration.x.array
        v[:], a[:] = newmark_rates(u, (u0, v0, a0), dt, self.beta, self.gamma)
        self.end_acceleration.x.array[:] = at_the_end(a, a0, a_m, a_f)
        if self.mixed is not None:
            self.mixed.clear(self.acceleration, self.end_acceleration, self.velocity)
        self.increment.x.array[:] = u - u0
        self.mid_velocity.x.array[:] = (1 - a_f) * v + a_f * v0
        self.work += self._total(self.load_work)  # with the loads still at t_{n+1-alpha_f}
        self.work += self.reactions.add(self.increment)
        if self.dissipation is not None:
            self.dissipated += self._total(self.dissipation)
        self.time.value = new_time
        return self.state

    def _total(self, form: Any) -> float:
        """Assemble a scalar form over every process."""
        from dolfinx import fem
        from mpi4py import MPI

        return float(self.comm.allreduce(fem.assemble_scalar(form), op=MPI.SUM))

    def energies(self) -> tuple[float, float]:
        r"""Return the kinetic and strain energies, in J (J/m in plane 2D), over every process.

        ``1/2 v.M v`` and ``1/2 u.K u`` from the forms (without the Dirichlet
        rows), so constrained degrees of freedom count too. With :attr:`work` and
        :attr:`dissipated` they make the energy balance
        ``kinetic + strain + dissipated = kinetic_0 + strain_0 + work``, exact
        for ``rho_inf = 1`` (each step: the step's displacement times the
        balance at :math:`t_{n+1/2}`); below 1, the difference is the energy the
        scheme's numerical dissipation removed. :attr:`work` is the work of the
        loads in ``L`` (sources, tractions) at :math:`t_{n+1-\alpha_f}` and of
        the reactions of a moving prescribed displacement (:class:`ReactionWork`).
        """
        return self._total(self.kinetic), self._total(self.strain)


class NewtonAlphaStepper:
    r"""Advance a nonlinear second-order physics in time by generalized-alpha and Newton.

    The nonlinear counterpart of :class:`GeneralizedAlphaStepper` (ADR 0028, its
    note of 2026-12-11): each step solves, for the unknown displacement
    :math:`u = u_{n+1}`,

    .. math::

        M a_{n+1-\alpha_m} + C v_{n+1-\alpha_f}
        + R(u_{n+1-\alpha_f}; t_{n+1-\alpha_f}) = 0,
        \qquad R(u) = a(u, \cdot) - L + N(u),

    with Newmark's updates (:math:`a_{n+1}` and :math:`v_{n+1}` affine in
    :math:`u`) and :math:`u_{n+1-\alpha_f} = (1 - \alpha_f) u + \alpha_f u_n`: the
    generalized midpoint rule, which is :class:`GeneralizedAlphaStepper` when
    :math:`N = 0`. ``rho_inf = 1`` gives the implicit midpoint rule
    (:math:`\alpha_m = \alpha_f = 1/2`, Newmark's average acceleration), second
    order, but for a nonlinear physics it does not conserve the energy and is not
    unconditionally stable: the change of strain energy over a step is only the
    midpoint quadrature of the internal work, and stiff modes the step does not
    resolve can feed energy in (Simo and Tarnow, 1992). Measured on a cantilever
    swinging its tip 0.2 m (neo-Hookean, plane stress, P2): the energy grew 6.3 % in
    20 periods at T/80, faster every period, and blew up at T/40. So with
    ``rho_inf = 1`` and a formulation that gives a discrete gradient
    (``conserving``), the internal force of the step is
    :math:`\bar N(u_n, u_{n+1})`, with :math:`(u_{n+1} - u_n) \cdot \bar N =
    E(u_{n+1}) - E(u_n)` (Gonzalez, 2000): the step then conserves
    :math:`\tfrac12 v \cdot M v + E(u)` exactly up to Newton's tolerance, still to
    second order. Below 1, the generalized midpoint rule above. Newton's method
    (:class:`~.nonlinear.NewtonSolver`, with the Jacobian UFL derives) starts each
    step from :math:`u_n` with the Dirichlet values of :math:`t_{n+1}`: a
    configuration known to be admissible. (A prediction with the old acceleration,
    :math:`u_n + \Delta t v_n + \tfrac12 \Delta t^2 a_n`, inverted cells of the P1
    space MMS at its first step, where the initial acceleration of the interpolated
    state is large: ``ln J`` of NaN.)

    Rayleigh damping is :math:`C = a_M M + b_K K_0`, with :math:`K_0` the tangent
    stiffness of the reference configuration (:math:`a` plus the derivative of
    :math:`N` at :math:`u = 0`): a constant matrix, so the damping stays linear
    viscous and matches that of the linearised physics.

    Parameters
    ----------
    forms, mass, time, velocity, spectral_radius, update, rayleigh, viscous
        As in :class:`GeneralizedAlphaStepper`.
    state : Any
        The dolfinx function ``nonlinear`` is built on, with :math:`u^n`; each
        step overwrites it with :math:`u^{n+1}`.
    nonlinear : Any
        UFL form ``N(u; v)`` built on ``state``.
    options : Mapping
        PETSc SNES options (see ``newton_options``).
    prefix : str
        PETSc options prefix, unique per solve.
    energy : Any, optional
        UFL functional :math:`E(u)` built on ``state`` whose derivative is the
        conservative part of ``nonlinear`` (the strain energy of a hyperelastic
        solid): :meth:`energies` reports :math:`\tfrac12 u \cdot K u + E(u)`.
        Without it the stored energy is the internal work done so far,
        :math:`\sum \Delta u \cdot N_{step}`.
    conserving : callable, optional
        ``conserving(previous)`` returns the formulation's discrete gradient
        :math:`\bar N(u_n, u_{n+1}; v)` (or ``None``), built on ``state`` and ``previous``, with
        :math:`(u_{n+1} - u_n) \cdot \bar N = E(u_{n+1}) - E(u_n)` exactly. With
        ``rho_inf = 1`` it replaces :math:`N(u_{n+1/2})`, and the step conserves
        the energy to Newton's tolerance (see the class docstring); otherwise it is
        not used.
    unknown : Any, optional
        With a ``constraint``: the function on the constrained space that
        ``nonlinear``, ``energy`` and ``conserving`` are built on (in place of
        ``state``); it holds :math:`u^{n+1}` while Newton's method solves a step,
        and ``state`` (on the formulation's space) receives it.
    constraint : Any, optional
        The :class:`~omphys.infrastructure.fenicsx.constraints.PeriodicSpace` of the
        physics' periodic conditions (ADR 0052); needs ``unknown``.
    follower : Any, optional
        The part of ``nonlinear`` that is a load (:attr:`~.context.NonlinearTerms.loads`):
        its work goes to :attr:`work`.
    """

    def __init__(
        self,
        forms: LinearForms,
        mass: Any,
        time: Any,
        state: Any,
        velocity: Any,
        nonlinear: Any,
        spectral_radius: float,
        options: Mapping[str, Any],
        prefix: str,
        update: Callable[[], None] | None = None,
        rayleigh: tuple[float, float] = (0.0, 0.0),
        energy: Any = None,
        conserving: Callable[[Any], Any] | None = None,
        unknown: Any = None,
        constraint: Any = None,
        nearly_null: NearNullspace | None = None,
        viscous: Any = None,
        follower: Any = None,
        mixed: MixedSteps | None = None,
    ) -> None:
        """Build the residual of a step, its Newton solver and the energy forms."""
        import ufl
        from dolfinx import default_scalar_type, fem

        if constraint is not None and unknown is None:
            msg = "a constrained generalized-alpha Newton step needs its unknown"
            raise ValueError(msg)
        self.system = _System(forms, constraint)
        self.unknown = state if unknown is None else unknown
        space = forms.space
        mesh = space.mesh
        self.comm = mesh.comm
        self.time = time
        self.state = state
        self.velocity = velocity
        self.acceleration = fem.Function(space, name="acceleration")
        self.end_acceleration = fem.Function(space)  # see at_the_end
        self.update = update
        self.options = dict(options)
        self.prefix = prefix
        self.bcs = list(forms.bcs)
        self.alpha_m, self.alpha_f, self.beta, self.gamma = alpha_parameters(spectral_radius)
        self.damping_mass, self.damping_stiffness = (float(c) for c in rayleigh)
        self.previous = fem.Function(space)  # u_n
        self.mass_weight = fem.Constant(mesh, default_scalar_type(1.0))
        self.velocity_weight = fem.Constant(mesh, default_scalar_type(1.0))
        self.on_mass = fem.Function(space)  # known part of a_{n+1-alpha_m}
        self.on_damping = fem.Function(space)  # known part of v_{n+1-alpha_f}
        self.increment = fem.Function(space)  # u_{n+1} - u_n
        self.mid_velocity = fem.Function(space)  # v_{n+1-alpha_f}
        u = self.unknown
        internal = ufl.action(forms.a, u) + nonlinear
        spatial = internal - forms.L
        middle = {u: (1 - self.alpha_f) * u + self.alpha_f * self.previous}
        stiffness = forms.a
        if self.damping_stiffness:  # K_0: the tangent at the reference configuration
            tangent = ufl.derivative(nonlinear, u, ufl.TrialFunction(space))
            stiffness = forms.a + ufl.replace(tangent, {u: fem.Function(space)})
        residual = self.mass_weight * ufl.action(mass, u) + ufl.action(mass, self.on_mass)
        start = -spatial
        dissipation = None
        damped = [(self.damping_mass, mass), (self.damping_stiffness, stiffness)]
        if viscous is not None:
            damped.append((1.0, viscous))
        for coefficient, form in damped:
            if not coefficient:
                continue
            residual += coefficient * (
                self.velocity_weight * ufl.action(form, u) + ufl.action(form, self.on_damping)
            )
            start -= coefficient * ufl.action(form, velocity)
            term = coefficient * ufl.action(ufl.action(form, self.mid_velocity), self.increment)
            dissipation = term if dissipation is None else dissipation + term
        gradient = None
        if conserving is not None and spectral_radius == 1:
            gradient = conserving(self.previous)
        self.conserving = gradient is not None
        """Whether the step uses the formulation's discrete gradient (see the class docstring)."""
        internal_step = ufl.replace(nonlinear, middle) if gradient is None else gradient
        linear_part = ufl.action(forms.a, u) - forms.L
        residual += ufl.replace(linear_part, middle) + internal_step
        self.mixed = mixed
        self.end_time = clock(mesh)  # t_{n+1}
        if mixed is not None:  # the constraint at the end of the step
            at_end = ufl.replace(spatial, {time: self.end_time})
            residual = mixed.split(residual, (1 - self.alpha_f) * at_end)
        self.load_time = clock(mesh)  # t_{n+1-alpha_f}
        self.step_residual = ufl.replace(residual, {time: self.load_time})
        """As in :class:`GeneralizedAlphaStepper` (to Newton's tolerance)."""
        self.newton = NewtonSolver(
            residual,
            u,
            self.bcs,
            self.options,
            prefix,
            preconditioner=nearly_null,
            constraint=constraint,
        )
        self.newton.tells = True
        if u is not state:
            copy_field(u, state)  # the energies at the start are those of the state
        self._initial = (mass, start)
        self.mass_form = fem.form(mass)
        self.initial_rhs = fem.form(settled(start))
        self.kinetic = fem.form(0.5 * ufl.action(ufl.action(mass, velocity), velocity))
        quadratic = 0.5 * ufl.action(ufl.action(forms.a, u), u)
        self.stored = fem.form(quadratic + energy if energy is not None else quadratic)
        self.internal_work = None
        loads = forms.L
        if follower is not None:  # like the other terms, at the generalized midpoint
            follower = ufl.replace(follower, middle)
            loads = loads - follower
        if mixed is not None:
            loads = mixed.field_rows(loads)
        if energy is None:  # the internal work of the nonlinear terms, step by step
            internal = internal_step if follower is None else internal_step - follower
            if mixed is not None:
                internal = mixed.field_rows(internal)
            self.internal_work = fem.form(settled(ufl.action(internal, self.increment)))
        self.accumulated = 0.0
        self.load_work = fem.form(settled(ufl.action(loads, self.increment)))
        self.dissipation = None if dissipation is None else fem.form(dissipation)
        self.work = 0.0
        """Work of the loads and of the reactions of moving prescribed values since the start,
        in J (J/m in plane 2D)."""
        moved = self.bcs if mixed is None else mixed.conditions(self.bcs)
        self.reactions = ReactionWork(self.step_residual, space, moved, constraint)
        self.dissipated = 0.0
        """Energy taken out by the damping since the start, in J (J/m in plane 2D)."""
        self.residual = spatial
        """UFL residual ``a(u) - L + N(u)`` at the state, without inertia."""
        self.balance = ufl.action(mass, self.end_acceleration) - start
        """The same with inertia and damping at the end of the step (co-simulation)."""
        self.refined: RefinedMotion | None = None
        """Measures what the round-off of the matrix does to the steps, if set."""

    def __enter__(self) -> NewtonAlphaStepper:
        """Return the stepper."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Free the PETSc objects."""
        self.close()

    def close(self) -> None:
        """Free the PETSc objects of the Newton solver."""
        self.newton.close()

    @property
    def statistics(self) -> NewtonStatistics:
        """Counts of Newton's method over every step."""
        return self.newton.statistics

    def start(self, at: float) -> None:
        """Compute the initial acceleration from ``M a0 = L(t0) - a(u0) - N(u0) - C v0``.

        ``at`` is the initial time, in s. Constrained degrees of freedom start
        with zero acceleration.

        Raises
        ------
        SimulationError
            If the linear solver does not converge.
        """
        from petsc4py import PETSc

        self.time.value = at
        if self.update is not None:
            self.update()
        if self.unknown is not self.state:
            copy_field(self.unknown, self.state)  # initial_rhs is built on the unknown
        if self.mixed is not None:
            mass, load = self._initial
            linear = {k: v for k, v in self.options.items() if not k.startswith("snes_")}
            functions = (self.state, self.velocity, self.acceleration)
            self.mixed.prescribe(*functions[1:], self.bcs, self.time, self.update)
            prefix = self.prefix + "initial_"
            self.mixed.start(mass, load, *functions, self.bcs, linear, prefix, self.beta)
            return
        matrix = self.system.assemble_matrix(self.mass_form)
        vector = self.system.create_vector()
        solution = vector.duplicate()
        self.system.assemble_load(vector, self.initial_rhs)
        with vector.localForm() as local:
            for bc in self.bcs:
                local.array[bc.dof_indices()[0]] = 0.0
        solver = PETSc.KSP().create(self.comm)
        solver.setOptionsPrefix(self.prefix + "initial_")
        settings = PETSc.Options()
        linear = {k: v for k, v in self.options.items() if not k.startswith("snes_")}
        for key, value in linear.items():
            settings[f"{self.prefix}initial_{key}"] = value
        solver.setFromOptions()
        for key in linear:
            del settings[f"{self.prefix}initial_{key}"]
        solver.setOperators(matrix)
        prepare_linear_solver(solver)
        try:
            solver.solve(vector, solution)
            reason = solver.getConvergedReason()
            if reason < 0:
                msg = f"linear solver did not converge at t = {at:g} s (PETSc reason {reason})"
                raise SimulationError(msg)
            self.system.assign(solution, self.acceleration, offset=False)
        finally:
            solver.destroy()
            matrix.destroy()
            vector.destroy()
            solution.destroy()

    def _show(self, dt: float, u0: Any, v0: Any, a0: Any) -> None:
        """Write the displacement, velocity and acceleration a step starts from in its forms."""
        a_m, a_f, beta, gamma = self.alpha_m, self.alpha_f, self.beta, self.gamma
        c0, c1, c2 = 1 / (beta * dt**2), 1 / (beta * dt), 1 / (2 * beta) - 1
        g0, g1, g2 = gamma / (beta * dt), 1 - gamma / beta, dt * (1 - gamma / (2 * beta))
        self.on_mass.x.array[:] = (1 - a_m) * (-c0 * u0 - c1 * v0 - c2 * a0) + a_m * a0
        self.on_damping.x.array[:] = (1 - a_f) * (-g0 * u0 + g1 * v0 + g2 * a0) + a_f * v0
        self.previous.x.array[:] = u0

    def _rates(self, dt: float, u: Any, *start: Any) -> tuple[Any, Any]:
        """Return :func:`newmark_rates`, zero in the auxiliary unknown of a mixed form."""
        v, a = newmark_rates(u, start, dt, self.beta, self.gamma)
        if self.mixed is not None:
            self.mixed.clear_arrays(v, a)
        return v, a

    def advance(self, new_time: float, dt: float) -> Any:
        r"""Solve for the state at ``new_time`` (s), one step ``dt`` (s) after the current one.

        Returns
        -------
        Any
            The state function, now holding :math:`u^{n+1}`; :attr:`velocity` and
            :attr:`acceleration` hold :math:`\dot u^{n+1}` and :math:`\ddot u^{n+1}`.

        Raises
        ------
        SimulationError
            If Newton's method does not converge, or the round-off of its matrix spoils the
            solution.
        """
        a_m, a_f = self.alpha_m, self.alpha_f
        u0 = self.state.x.array.copy()
        v0 = self.velocity.x.array.copy()
        a0 = self.acceleration.x.array.copy()
        self.mass_weight.value = (1 - a_m) * (1 / (self.beta * dt**2))
        self.velocity_weight.value = (1 - a_f) * (self.gamma / (self.beta * dt))
        self._show(dt, u0, v0, a0)
        self.time.value = new_time
        if self.update is not None:  # Dirichlet data at the new time level
            self.update()
        if self.mixed is not None:
            self.mixed.hold(self.state)
        for bc in self.bcs:  # Newton starts from u_n with the new Dirichlet values
            bc.set(self.state.x.array)
        self.state.x.scatter_forward()
        self.time.value = new_time - a_f * dt  # loads at t_{n+1-alpha_f}
        self.load_time.value = self.time.value
        self.end_time.value = new_time
        if self.unknown is not self.state:
            copy_field(self.unknown, self.state)
        self.newton.time = new_time
        try:
            self.newton.solve()
            if self.refined is not None:
                self.refined.follow(
                    *newton_system(self.newton),
                    (u0, v0, a0),
                    partial(self._show, dt),
                    partial(self._rates, dt),
                )
        except SimulationError as error:
            self.state.x.array[:] = u0
            raise SimulationError(f"at t = {new_time:g} s: {error}", error.location) from error
        if self.unknown is not self.state:
            copy_field(self.state, self.unknown)
        if self.mixed is not None:
            self.mixed.settle(self.state)
        u, v, a = self.state.x.array, self.velocity.x.array, self.acceleration.x.array
        v[:], a[:] = newmark_rates(u, (u0, v0, a0), dt, self.beta, self.gamma)
        self.end_acceleration.x.array[:] = at_the_end(a, a0, a_m, a_f)
        if self.mixed is not None:
            self.mixed.clear(self.acceleration, self.end_acceleration, self.velocity)
        self.increment.x.array[:] = u - u0
        self.mid_velocity.x.array[:] = (1 - a_f) * v + a_f * v0
        self.work += self._total(self.load_work)  # with the loads still at t_{n+1-alpha_f}
        self.work += self.reactions.add(self.increment)
        if self.internal_work is not None:
            self.accumulated += self._total(self.internal_work)
        if self.dissipation is not None:
            self.dissipated += self._total(self.dissipation)
        self.time.value = new_time
        return self.state

    def _total(self, form: Any) -> float:
        """Assemble a scalar form over every process."""
        from dolfinx import fem
        from mpi4py import MPI

        return float(self.comm.allreduce(fem.assemble_scalar(form), op=MPI.SUM))

    def energies(self) -> tuple[float, float]:
        r"""Return the kinetic and stored energies, in J (J/m in plane 2D), over every process.

        ``1/2 v.M v`` and ``1/2 u.K u + E(u)`` (or the internal work done, without
        ``energy``). With :attr:`work` and :attr:`dissipated` the balance
        ``kinetic + stored + dissipated = kinetic_0 + stored_0 + work`` holds to the
        scheme's accuracy: the step's change of :math:`E` is approximated by the
        internal work at :math:`u_{n+1-\alpha_f}` (see the class docstring).
        """
        stored = self._total(self.stored)
        if self.internal_work is not None:
            stored += self.accumulated
        return self._total(self.kinetic), stored


SecondOrderStepper = GeneralizedAlphaStepper | NewtonAlphaStepper
"""A stepper of :func:`integrate_second_order`: linear, or with Newton's method."""


def integrate_second_order(
    context: FenicsxContext,
    forms: LinearForms,
    mass: Any,
    state: Any,
    velocity: Any,
    step: Transient,
    petsc_options: Mapping[str, Any],
    prefix: str,
    write: Callable[[float, SecondOrderStepper], None] | None = None,
    rayleigh: tuple[float, float] = (0.0, 0.0),
    observe: Callable[[float, Any], None] | None = None,
    steps: StepStatistics | None = None,
    nonlinear: NonlinearTerms | None = None,
    energy: Any = None,
    conserving: Callable[[Any], Any] | None = None,
    unknown: Any = None,
    constraint: Any = None,
    nearly_null: NearNullspace | None = None,
    window: WindowMarch | None = None,
    viscous: Any = None,
    level: FreeLevel | None = None,
) -> SecondOrderStepper:
    """Integrate a second-order physics over a transient step (ADR 0028).

    Parameters
    ----------
    context : FenicsxContext
        Context of the physics; its ``time`` follows the integration.
    forms, mass, state, velocity, rayleigh, viscous
        As in :class:`GeneralizedAlphaStepper`; ``state`` and ``velocity`` hold
        the initial values and end with the final ones.
    step : Transient
        Time span, output frequency and ``spectral_radius``.
    petsc_options : Mapping
        PETSc options of the linear solver.
    prefix : str
        PETSc options prefix, unique per solve.
    write : callable, optional
        Called with ``(time, stepper)`` at the start, every ``output_every``
        steps and at the end; the stepper holds the state, velocity,
        acceleration and energies.
    observe : callable, optional
        Called with ``(time, state)`` at the start and after every accepted step.
    steps : StepStatistics, optional
        Receives the counts of adaptive time stepping (see :func:`_march_second_order`).
    nonlinear : NonlinearTerms, optional
        Nonlinear terms of the formulation, built on ``state``: each step is then
        solved by Newton's method (:class:`NewtonAlphaStepper`, with the SNES
        options of ``step.solver``).
    energy, conserving : optional
        The functional ``E(u)`` of the nonlinear terms, built on ``state``, and the
        discrete gradient (see :class:`NewtonAlphaStepper`).
    unknown, constraint : optional
        A periodic constraint (ADR 0052) and, with ``nonlinear``, the function on
        its space that the nonlinear terms are built on (see
        :class:`NewtonAlphaStepper`); ``state`` and ``velocity`` stay on the
        formulation's space.
    window : WindowMarch, optional
        The time windows of a co-simulation (ADR 0053), started: it bounds the steps,
        repeats those of a window that has not converged and writes the accepted ones.
    level : FreeLevel, optional
        Of a mixed form (ADR 0037): the constant of its auxiliary unknown, if it is free.

    Returns
    -------
    SecondOrderStepper
        The closed stepper (its PETSc objects freed; its dolfinx functions,
        such as the final acceleration, stay usable).

    Raises
    ------
    SimulationError
        If a solve fails, or the adaptive step falls below ``min_step``.
    """
    step = for_field(step, context)  # the absolute tolerance only in its unit
    times = step.span.times
    last = len(times) - 1
    update = context.update if context.time_dependent_conditions else None
    mixed = None
    if forms.primary is not None:
        mixed = MixedSteps(forms.space, forms.primary, first_step(step), level)
        if level is not None:
            update = level.follow(context.update)
    stepper: SecondOrderStepper
    if nonlinear is not None:
        stepper = NewtonAlphaStepper(
            forms,
            mass,
            context.time,
            state,
            velocity,
            nonlinear.form,
            step.spectral_radius,
            newton_options(step.solver, petsc_options),
            prefix,
            update,
            rayleigh,
            energy,
            conserving,
            unknown,
            constraint,
            nearly_null=nearly_null,
            viscous=viscous,
            follower=nonlinear.loads,
            mixed=mixed,
        )
        stepper.newton.continuation = step.adaptive is None  # adaptive: shrink the step
    else:
        stepper = GeneralizedAlphaStepper(
            forms,
            mass,
            context.time,
            state,
            velocity,
            step.spectral_radius,
            petsc_options,
            prefix,
            update,
            rayleigh,
            constraint,
            nearly_null=nearly_null,
            viscous=viscous,
            mixed=mixed,
        )
    solved = stepper.unknown if isinstance(stepper, NewtonAlphaStepper) else state
    stepper.refined = refined_motion(
        context,
        stepper.step_residual,
        solved,
        state,
        petsc_options,
        constraint,
        correct=nonlinear is None,
        primary=forms.primary,
    )
    with stepper, window or nullcontext():
        stepper.start(times[0])
        if observe is not None:
            observe(times[0], state)
        if write is not None:
            write(times[0], stepper)
        marcher: Any = stepper
        if window is not None:
            marcher = window.attach(
                stepper,
                state,
                step,
                None if write is None else lambda at, _: write(at, stepper),
                observe,
                (),
                None,
                _work_counters(stepper, None),
                _Motion(stepper),
            )
        if step.adaptive is not None:
            counts = _march_second_order(stepper, step, write, observe, window, marcher)
            if steps is not None:
                steps.add(counts)
            return stepper
        if window is not None:
            window.march(marcher)
            return stepper
        for number, (old, new) in enumerate(pairwise(times), start=1):
            stepper.advance(new, new - old)
            progress.time_step(number, last, new, new - old, times[-1])
            if observe is not None:
                observe(new, state)
            if write is not None and (number % step.output_every == 0 or number == last):
                write(new, stepper)
    return stepper


def _march_second_order(
    stepper: SecondOrderStepper,
    step: Transient,
    write: Callable[[float, SecondOrderStepper], None] | None,
    observe: Callable[[float, Any], None] | None,
    window: WindowMarch | None = None,
    marcher: Any = None,
) -> StepStatistics:
    r"""Integrate over ``step.span`` with adaptive steps and the Zienkiewicz-Xie estimate.

    The local error of a step :math:`h` is estimated from the change of the
    acceleration, :math:`h^2 |\beta - 1/6| \|a_{n+1} - a_n\|_\infty`
    (Zienkiewicz and Xie, 1991; ADR 0028) off the prescribed values
    (:func:`prescribed`), one solve per attempt, divided by the
    size of the displacement :math:`\max(\|u_{n+1}\|_\infty, \|u_n\|_\infty)` with
    the controller of ADR 0023 (order 2, so the step follows the local error to the
    power 1/3). A rejected attempt, or one whose solve failed, restores the
    displacement, velocity and acceleration and retries smaller. The instants of
    the span are hit exactly and written as with a fixed step; for ``window`` (ADR 0053)
    see :func:`_march_adaptive`: ``marcher`` is what it gave to advance ``stepper`` with, and
    the running totals are put back in ``stepper`` itself.

    Raises
    ------
    SimulationError
        If the step falls below the smallest allowed (``min_step``).
    """
    import numpy as np
    from mpi4py import MPI

    assert step.adaptive is not None
    marcher = marcher or stepper
    newton = getattr(stepper, "newton", None)  # of a NewtonAlphaStepper
    if newton is not None:
        newton.holds = True  # what it warns of, until the step is accepted
    span = step.span
    controller = StepController.over(step.adaptive, span)
    if window is not None:
        window.follow(controller)
    functions = (stepper.state, stepper.velocity, stepper.acceleration)
    space = stepper.state.function_space
    owned = space.dofmap.index_map.size_local * space.dofmap.index_map_bs
    fixed = prescribed(stepper.bcs, owned)
    factor = abs(stepper.beta - 1 / 6)
    mixed = stepper.mixed

    def field(values: Any) -> Any:  # of the field alone, on this process
        return values[:owned] if mixed is None else mixed.measured(values)

    times = span.times
    last = len(times) - 1
    now = times[0]
    for number, target in enumerate(times[1:] if window is None else times[-1:], start=1):
        while now < target:
            limit = target if window is None else window.bound(now)
            if limit is None:  # the co-simulation ends before the span
                break
            new = controller.propose(now, limit)
            if window is None:  # which may go back to its start, and is not slow for that
                progress.warn_once(controller.dragging())
            dt = new - now
            start = [f.x.array.copy() for f in functions]
            totals = _totals(stepper)
            if newton is not None:
                newton.early = None
            try:
                marcher.advance(new, dt)
            except SimulationError as error:
                for f, values in zip(functions, start, strict=True):
                    f.x.array[:] = values
                _restore_totals(stepper, totals)
                controller.fail(dt)
                if controller.exhausted:
                    msg = controller.why_stopped(now, failure=error)
                    raise SimulationError(msg, error.location) from error
                continue
            change = stepper.acceleration.x.array[:owned] - start[2][:owned]
            change[fixed] = 0.0
            local = np.array(
                [
                    np.max(np.abs(change), initial=0.0),
                    max(
                        np.max(np.abs(field(stepper.state.x.array)), initial=0.0),
                        np.max(np.abs(field(start[0])), initial=0.0),
                    ),
                ]
            )
            norms = np.empty_like(local)
            stepper.comm.Allreduce(local, norms, op=MPI.MAX)
            difference, size = (float(v) for v in norms)
            estimate = controller.relative_error(dt**2 * factor * difference, size)
            if controller.judge(dt, estimate, 2):
                if newton is not None:
                    newton.tell()
                if window is not None:
                    now = window.accept(new, dt)
                    if window.finished:
                        break
                    continue
                now = new
                progress.time_step(controller.statistics.accepted, None, now, dt, times[-1])
                if observe is not None:
                    observe(now, stepper.state)
                continue
            for f, values in zip(functions, start, strict=True):
                f.x.array[:] = values
            _restore_totals(stepper, totals)
            if controller.exhausted:
                msg = controller.why_stopped(now, error=estimate)
                raise SimulationError(msg)
        if window is not None:  # it has written the instants
            continue
        if write is not None and (number % step.output_every == 0 or number == last):
            write(target, stepper)
    return controller.statistics


class _Motion:
    """What a second-order stepper carries besides its state, for a window's checkpoint."""

    name = "motion"

    def __init__(self, stepper: SecondOrderStepper) -> None:
        self._stepper = stepper
        self._functions = (stepper.velocity, stepper.acceleration)

    def snapshot(self) -> Any:
        """Copy the velocity, the acceleration and the running totals."""
        return [f.x.array.copy() for f in self._functions], _totals(self._stepper)

    def restore(self, saved: Any) -> None:
        """Put them back."""
        arrays, totals = saved
        for function, values in zip(self._functions, arrays, strict=True):
            function.x.array[:] = values
        _restore_totals(self._stepper, totals)


def _totals(stepper: SecondOrderStepper) -> tuple[float, float, float, float, Any]:
    """Return the running works (all, prescribed), dissipation and (Newton) internal work.

    And the error since the start that :attr:`~GeneralizedAlphaStepper.refined` follows.
    """
    internal = getattr(stepper, "accumulated", 0.0)
    error = None if stepper.refined is None else stepper.refined.kept()
    return stepper.work, stepper.reactions.work, stepper.dissipated, internal, error


def _restore_totals(
    stepper: SecondOrderStepper, totals: tuple[float, float, float, float, Any]
) -> None:
    """Put back the totals of :func:`_totals` after a rejected step."""
    stepper.work, stepper.reactions.work, stepper.dissipated, internal, error = totals
    if stepper.refined is not None:
        stepper.refined.give_back(error)
    if isinstance(stepper, NewtonAlphaStepper):
        stepper.accumulated = internal
