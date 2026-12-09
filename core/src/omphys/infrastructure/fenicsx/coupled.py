r"""Physics that read each other's fields, solved segregated or monolithic (ADR 0018).

The backend hands this module a **cluster**: the physics of a study step that
are linked by dependences (coupling terms, material tables or expressions that
read another physics' field), as the coupled groups of the step's
:class:`~omphys.domain.model.SolvePlan`, in solve order. Every physics keeps its
own formulation, space, degree, output files and Dirichlet conditions.

Building the forms
------------------
Each formulation builds its forms once per step with a context whose
``fields`` hold the other members' fields. A member's space exists only after
its ``stationary`` has run, so the forms are first built on placeholders
(cell-wise constants of the right shape) and the placeholders are then
replaced (``ufl.replace``) by the members' functions; the contexts then hold
the functions themselves, for the coupling terms, the boundary quantities and
the derived fields. All members share one time constant. A coupling term
(:class:`~omphys.infrastructure.fenicsx.coupling.CouplingTerm`) is added to the
residual of the physics it belongs to. Every member is solved with Newton's
method (one iteration when its residual is affine in its field): the matrix of
a physics whose coefficients depend on another field changes in every
iteration anyway.

Residuals
---------
With :math:`R_i(u_i; u_j, t) = a_i(u_i) - L_i(t) + N_i(u_i) + C_i(u)` the
stationary residual of member :math:`i` and its coupling terms, a stationary
step solves :math:`R_i = 0`; a transient step solves, for a physics with a time
derivative,

.. math::

    \frac{m_i(u_i^{n+1} - u_i^n)}{\Delta t}
    + \theta R_i(u^{n+1}, t_{n+1}) + (1 - \theta) R_i(u^n, t_n) = 0

(the difference of the stored quantity :math:`S_i` in place of :math:`m_i` when
it is nonlinear, ADR 0024), where the old level replaces *every* member's
field by its value at :math:`t_n` (the old Joule source uses the old potential
and temperature), and :math:`R_i(u^{n+1}, t_{n+1}) = 0` for a quasi-static
physics (no time derivative). Crank-Nicolson starts with the Rannacher
half-steps of backward Euler for the group as a whole. At the first instant
of a transient step the quasi-static members are solved with the others held
at their initial values.

The segregated loop
-------------------
At each instant the groups are solved in order. A group of one physics is
solved once. A larger group is swept, member after member in group order,
each with the others frozen at their latest values; after member :math:`i` is
solved its field is relaxed, :math:`u_i \leftarrow \omega u_i + (1 - \omega)
u_i^{prev}`. After each sweep the loop has converged when, for every member,
the relative change of its field over the sweep,
:math:`\|u_i - u_i^{prev}\|_{L^2} / \|u_i\|_{L^2}`, and its residual relative to
the residual at the zero field, :math:`\|R_i(u)\| / \|R_i(0)\|`, are both below
the tolerance (a row with no data of its own, :math:`\|R_i(0)\| = 0`, is
measured against its residual at the start). With an iterative linear solver
each member's Krylov solve stops by the true residual, the norm the loop
measures (:func:`_member_options`). The zero-field residual carries the data of
the problem (sources, Dirichlet values, the previous time level) in the residual's own
units, so the test is scale-free and does not loosen with a poor start, as in
:mod:`~omphys.infrastructure.fenicsx.nonlinear`. Every norm is reduced over
the processes, so every rank takes the same decision. Not converging within
``max_iterations`` sweeps is an error that names the physics with the largest
relative residual.

The monolithic strategy
-----------------------
With ``coupling_strategy: monolithic`` a coupled group is solved as one block
system: the residuals :math:`R_i` above (time scheme and coupling terms
included, the quasi-static rows without mass) are the rows, the members'
functions the unknowns, and one Newton's method
(:class:`~omphys.infrastructure.fenicsx.nonlinear.NewtonSolver` with a list of
residuals, the block machinery of :mod:`~omphys.infrastructure.fenicsx.blocks`)
solves them together. UFL derives every block of the Jacobian,
:math:`J_{ij} = \partial R_i / \partial u_j`, so the cross terms (the Joule
source's derivative in the potential, the conductivity's derivative in the
temperature) are exact and the convergence is quadratic. Each physics keeps its
own space and degree; the PETSc matrix and vector are single objects (``kind =
"mpi"``) and the linear solver is the step's, except that the block Jacobian
is not symmetric, so the iterative solver's conjugate gradients become GMRES
(:func:`block_options`). The step's solver settings apply
(``solver.relative_tolerance``, ``absolute_tolerance``, ``max_iterations``);
``coupling:`` (the segregated loop's settings) does not. The rows of the
physics have different units (ampere and watt for Joule heating), so after
Newton's method has stopped by the norm of the whole residual, each row is also
checked against its own data: :math:`\|R_i(u)\| \le \mathrm{rtol}\,
\|R_i(0)\|` (its residual at the start when :math:`\|R_i(0)\|` is zero,
as in the segregated loop; or below ``absolute_tolerance``, 1e-10 when not
given), measured with
:func:`~omphys.infrastructure.fenicsx.blocks.block_norms`; a row that is not
converged gets more Newton iterations (at most :data:`ROW_RETRIES` more runs,
from the accepted state and without the continuation; a run that cannot
improve ends them).
At the first instant of a transient step the quasi-static members are solved
together the same way, the others held at their initial values. Newton's
iterations are reported as the group's iterations.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import FieldSummary, MeshedGeometry, SimulationError
from omphys.domain.model import SimulationModel, SolvePlan
from omphys.domain.physics import FieldRank, PhysicsSetup
from omphys.domain.study import CouplingSettings, CouplingStrategy, Step, Transient
from omphys.infrastructure.fenicsx.blocks import block_norms, contact_interfaces
from omphys.infrastructure.fenicsx.context import (
    BoundaryIntegrand,
    BoundaryReaction,
    FenicsxContext,
    FenicsxFormulation,
    LinearForms,
    NonlinearTerms,
)
from omphys.infrastructure.fenicsx.coupling import (
    CoupledGroup,
    RegionIntegrand,
    RolePart,
    load_coupling,
)
from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, NewtonStatistics, newton_options
from omphys.infrastructure.fenicsx.nonlocal_terms import refuse_nonlocal
from omphys.infrastructure.fenicsx.output import FieldOutput
from omphys.infrastructure.fenicsx.probes import ProbeOutput, ProbePoints
from omphys.infrastructure.fenicsx.table_range import TableDeparture, TableRangeMonitor
from omphys.infrastructure.fenicsx.transient import STARTUP_STEPS, THETA

_TINY = 1e-300

ROW_RETRIES = 3
"""Extra Newton runs of a monolithic group whose rows are not all converged on their own."""


def clusters(plan: SolvePlan) -> list[list[tuple[str, ...]]]:
    """Split the groups of a step into clusters: groups linked by a dependence, in solve order.

    Two groups are in the same cluster when a physics of one reads a field of
    the other, directly or through other groups. A cluster keeps the solve
    order of its groups; clusters come in the order of their first group.
    """
    groups = [tuple(str(label) for label in group) for group in plan.groups]
    owner = {label: index for index, group in enumerate(groups) for label in group}
    parent = list(range(len(groups)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for label, needed in plan.needs:
        for other in needed:
            a, b = root(owner[str(label)]), root(owner[str(other)])
            if a != b:
                parent[max(a, b)] = min(a, b)
    result: dict[int, list[tuple[str, ...]]] = {}
    for index, group in enumerate(groups):
        result.setdefault(root(index), []).append(group)
    return list(result.values())


@dataclass(slots=True)
class CouplingStatistics:
    """Work done by the segregated loop, or the monolithic Newton, over the instants of a step.

    Attributes
    ----------
    solves : int
        Instants solved (one for a stationary step; every time level of a
        transient step, the Crank-Nicolson half-steps included).
    iterations : int
        Sweeps over the coupled groups (groups of more than one physics), or
        Newton iterations of the monolithic block systems, all instants
        together; 0 when no group is coupled (one-way dependences).
    largest : int
        Most sweeps (or Newton iterations) one coupled group needed at one instant.
    residuals : dict of str to float
        Relative residual of each member at the last convergence test.
    changes : dict of str to float
        Relative change of each member's field at the last convergence test
        (segregated only).
    """

    solves: int = 0
    iterations: int = 0
    largest: int = 0
    residuals: dict[str, float] = field(default_factory=dict)
    changes: dict[str, float] = field(default_factory=dict)


@dataclass(slots=True)
class MemberResult:
    """What the backend records of one member of a cluster: as ``_solve_one`` returns it."""

    setup: PhysicsSetup
    output: FieldOutput
    summary: FieldSummary
    dofs: int
    statistics: NewtonStatistics
    quantities: list[tuple[str, str, str, float, float | None, tuple[str, str] | None]]
    sampler: ProbeOutput | None
    departures: list[TableDeparture]
    solution: Any
    store: dict[str, Any] = field(default_factory=dict)
    """The member context's ``store``, for its derived fields (e.g. a solid's eigenstrains)."""


@dataclass(slots=True)
class ClusterResult:
    """The members' results and the report of the coupling, for the manifest."""

    members: list[MemberResult]
    report: dict[str, Any]
    dynamics: list[dict[str, Any]] = field(default_factory=list)
    """Per member solved with inertia (ADR 0028): scheme, spectral radius, Rayleigh
    coefficients, energies and (key ``files``) its velocity and acceleration files."""
    notes: list[str] = field(default_factory=list)
    """What the members' formulations left in :attr:`FenicsxContext.notes` (e.g. Péclet)."""


class _Member:
    """One physics of a cluster: its forms, unknown, residual and Newton solver."""

    def __init__(
        self,
        model: SimulationModel,
        mesh: MeshedGeometry,
        setup: PhysicsSetup,
        step: Step,
        formulation: FenicsxFormulation,
        clock: Any,
        stem: str,
    ) -> None:
        """Create the context; the forms come in :meth:`build`."""
        self.setup = setup
        self.label = str(setup.label)
        self.formulation = formulation
        self.step = step
        self.stem = stem
        self.context = FenicsxContext(model, mesh, setup, step)
        self.context.time = clock  # one time constant for the whole cluster
        self.variable = setup.interface.variables[0]
        self.quasi_static = not isinstance(step, Transient) or setup.quasi_static
        self.dynamic = not self.quasi_static and any(
            v.time_order == 2 for v in setup.interface.variables
        )
        """Solved with inertia by generalized-alpha (ADR 0028), see :class:`_Inertia`."""
        self.inertia: _Inertia | None = None
        self.placeholder = _placeholder(self.context, self.variable.rank)
        self.forms: LinearForms | None = None
        self.terms: NonlinearTerms | None = None
        self.u: Any = None
        self.mass: Any = None
        self.storage: Any = None
        self.couplings: list[Any] = []  # coupling terms written into this physics
        self.residual: Any = None
        self.newton: NewtonSolver | None = None
        self.previous: Any = None  # u^n, the old time level
        self.iterate: Any = None  # u before the last solve, for relaxation and change

    @property
    def field_name(self) -> str:
        """Name of the solved field."""
        return str(self.variable.name)

    def build(self) -> None:
        """Build the forms, on the placeholders of the other members (see the module docstring)."""
        from dolfinx import fem

        forms = self.formulation.stationary(self.context, self.setup)
        self.forms = forms
        self.u = fem.Function(forms.space, name=forms.field_name)
        self.previous = fem.Function(forms.space)
        self.iterate = fem.Function(forms.space)
        self.terms = self.formulation.nonlinear(self.context, self.setup, self.u)
        refuse_nonlocal(
            self.formulation, self.context, self.setup, self.u, "in a coupled group (ADR 0018)"
        )
        if self.dynamic:
            if self.terms is not None:
                msg = (
                    "a nonlinear second-order physics is not solved in time yet (ADR 0028: "
                    "Newton on the generalized-alpha update comes later)"
                )
                raise SimulationError(msg)
            self.mass = self.formulation.mass(self.context, self.setup, forms.space)
            assert isinstance(self.step, Transient)
            damping = self.setup.damping
            self.inertia = _Inertia(
                forms.space,
                self.step.spectral_radius,
                (0.0, 0.0) if damping is None else damping.coefficients,
            )
        elif not self.quasi_static:
            storage_of = getattr(self.formulation, "storage", None)
            if storage_of is not None:
                self.storage = storage_of(self.context, self.setup, self.u)
            if self.storage is None:
                self.mass = self.formulation.mass(self.context, self.setup, forms.space)

    def replace(self, mapping: Mapping[Any, Any]) -> None:
        """Replace the placeholders by the members' functions in every form built."""
        import ufl

        assert self.forms is not None
        self.forms.a = ufl.replace(self.forms.a, dict(mapping))
        self.forms.L = ufl.replace(self.forms.L, dict(mapping))
        if self.terms is not None:
            self.terms.form = ufl.replace(self.terms.form, dict(mapping))
        if self.mass is not None:
            self.mass = ufl.replace(self.mass, dict(mapping))
        if self.storage is not None:
            self.storage = ufl.replace(self.storage, dict(mapping))

    def compile(
        self,
        old: Mapping[Any, Any],
        rate: Any,
        old_time: Any,
        theta: Any,
        options: Mapping[str, Any],
    ) -> None:
        """Build the residual of the step (see the module docstring) and its Newton solver.

        ``old`` maps every member's function to its old level; ``theta`` is a
        constant for Crank-Nicolson, ``None`` for backward Euler (no old level).
        """
        import ufl

        assert self.forms is not None
        spatial = ufl.action(self.forms.a, self.u) - self.forms.L
        if self.terms is not None:
            spatial = spatial + self.terms.form
        for term in self.couplings:
            spatial = spatial + term
        if self.quasi_static:
            residual = spatial
        elif self.inertia is not None:
            residual = self.inertia.residual(
                self.mass, self.forms.a, self.u, spatial, {**old, self.context.time: old_time}
            )
        else:
            to_old = {**old, self.context.time: old_time}
            if self.storage is not None:
                change = rate * (self.storage - ufl.replace(self.storage, dict(old)))
            else:
                change = rate * (
                    ufl.action(self.mass, self.u) - ufl.action(self.mass, self.previous)
                )
            if theta is None:
                residual = change + spatial
            else:
                residual = change + theta * spatial + (1 - theta) * ufl.replace(spatial, to_old)
        self.residual = residual
        self.newton = NewtonSolver(
            residual,
            self.u,
            self.forms.bcs,
            options,
            f"omphys_{self.stem}_",
            self.context.entity_maps,
        )
        self._diff = None
        self._size = None

    def start(self, previous: Any, previous_velocity: Any = None) -> None:
        """Fill the unknown with the start of the step (see ``backend._set_start``).

        A member solved with inertia starts at rest unless given (ADR 0028); its
        velocity is the previous dynamic step's, else its initial rate, else zero.
        """
        from omphys.infrastructure.fenicsx.backend import _apply_initial, _set_start

        guess: float | None = None
        if self.quasi_static or self.dynamic:
            guess = self.terms.guess if self.terms is not None else 0.0
        _set_start(self.u, self.context, previous, guess)
        self.u.x.scatter_forward()
        self.fix()
        if self.inertia is not None:
            velocity = self.inertia.velocity
            if previous is not None and previous_velocity is not None:
                velocity.interpolate(previous_velocity)
            elif previous is None:
                _apply_initial(velocity, self.context, self.field_name, rate=True)
            velocity.x.scatter_forward()

    def fix(self) -> None:
        """Put the Dirichlet values (at the current time) into the unknown."""
        assert self.forms is not None
        for bc in self.forms.bcs:
            bc.set(self.u.x.array)
        self.u.x.scatter_forward()

    def solve(self, relaxation: float) -> None:
        """Solve the member from its current value, the others frozen; relax the result."""
        assert self.newton is not None
        self.iterate.x.array[:] = self.u.x.array
        self.newton.solve()
        if relaxation != 1.0:
            self.u.x.array[:] = relaxation * self.u.x.array + (1 - relaxation) * (
                self.iterate.x.array
            )
            self.u.x.scatter_forward()

    def change(self) -> float:
        """Relative L2 change of the field over the last solve, on every process."""
        import ufl
        from dolfinx import fem
        from mpi4py import MPI

        if self._diff is None:
            dx = ufl.dx(domain=self.context.mesh)
            delta = self.u - self.iterate
            self._diff = fem.form(ufl.inner(delta, delta) * dx)
            self._size = fem.form(ufl.inner(self.u, self.u) * dx)
        comm = self.context.mesh.comm
        diff = comm.allreduce(float(fem.assemble_scalar(self._diff)), op=MPI.SUM)
        size = comm.allreduce(float(fem.assemble_scalar(self._size)), op=MPI.SUM)
        if diff <= 0.0:
            return 0.0
        return math.sqrt(diff) / max(math.sqrt(max(size, 0.0)), _TINY)

    def residual_norm(self, at_zero: bool = False) -> float:
        """Norm of the residual (Dirichlet rows ``u - g``) at the current fields, or at u = 0.

        Global, so equal on every process. The unknown is left as it was.
        """
        from dolfinx.fem.petsc import assign

        assert self.newton is not None
        problem = self.newton.problem
        saved = self.u.x.array.copy()
        x = problem.x
        residual = x.duplicate()
        try:
            assign(self.u, x)
            if at_zero:
                x.set(0.0)
            problem.solver.computeFunction(x, residual)
            norm = float(residual.norm())
        finally:
            residual.destroy()
            self.u.x.array[:] = saved
        return norm


class _Inertia:
    r"""The generalized-alpha part of a member solved with inertia (ADR 0028).

    The step balances, for the unknown :math:`u = u_{n+1}`,

    .. math::

        M a_{n+1-\alpha_m} + C v_{n+1-\alpha_f}
        + (1 - \alpha_f) R(u^{n+1}, t_{n+1}) + \alpha_f R(u^n, t_n) = 0

    with :math:`R` the member's stationary residual and coupling terms (the old
    level replaces every member's field, as for a θ step), Rayleigh damping
    :math:`C = a_M M + b_K K` and Newmark's updates, so that
    :math:`a_{n+1} = c_0 (u - u_n) - c_1 v_n - c_2 a_n` and :math:`v_{n+1}` are
    affine in :math:`u` (as in :class:`~.transient.GeneralizedAlphaStepper`,
    whose loads are taken at :math:`t_{n+1-\alpha_f}` instead: both are second
    order). The known parts live in two functions, refreshed by :meth:`prepare`.
    """

    def __init__(self, space: Any, spectral_radius: float, rayleigh: tuple[float, float]) -> None:
        """Create the velocity, acceleration and the known parts of the step."""
        from dolfinx import default_scalar_type, fem

        from omphys.infrastructure.fenicsx.transient import alpha_parameters

        self.spectral_radius = spectral_radius
        self.alpha_m, self.alpha_f, self.beta, self.gamma = alpha_parameters(spectral_radius)
        self.rayleigh = (float(rayleigh[0]), float(rayleigh[1]))
        mesh = space.mesh
        self.velocity = fem.Function(space, name="velocity")
        self.acceleration = fem.Function(space, name="acceleration")
        self.on_mass = fem.Function(space)  # known part of M a_{n+1-alpha_m}
        self.on_damping = fem.Function(space)  # known part of v_{n+1-alpha_f}
        self.mass_weight = fem.Constant(mesh, default_scalar_type(1.0))
        self.velocity_weight = fem.Constant(mesh, default_scalar_type(1.0))
        self.old_velocity: Any = None
        self.old_acceleration: Any = None
        self.mass: Any = None
        self.forms: tuple[Any, Any] | None = None

    def residual(self, mass: Any, stiffness: Any, u: Any, spatial: Any, to_old: Any) -> Any:
        """Return the UFL residual of a step, for the unknown ``u`` (see the class docstring)."""
        import ufl

        self.mass = mass
        a_f = self.alpha_f
        residual = self.mass_weight * ufl.action(mass, u) + ufl.action(mass, self.on_mass)
        a_m, b_k = self.rayleigh
        damping = None
        for coefficient, form in ((a_m, mass), (b_k, stiffness)):
            if coefficient:
                residual += coefficient * (
                    self.velocity_weight * ufl.action(form, u) + ufl.action(form, self.on_damping)
                )
                term = coefficient * ufl.action(form, self.velocity)
                damping = term if damping is None else damping + term
        residual += (1 - a_f) * spatial
        if a_f:
            residual += a_f * ufl.replace(spatial, dict(to_old))
        self.forms = (mass, -spatial if damping is None else -spatial - damping)
        return residual

    def start(
        self, bcs: Sequence[Any], options: Mapping[str, Any], prefix: str, maps: Any
    ) -> None:
        """Solve ``M a0 = -R(u0, t0) - C v0`` (zero on constrained degrees of freedom)."""
        from dolfinx import fem
        from dolfinx.fem.petsc import assemble_matrix, assemble_vector, create_vector
        from petsc4py import PETSc

        assert self.forms is not None
        mass, start = self.forms
        matrix = assemble_matrix(fem.form(mass, entity_maps=maps), bcs=list(bcs))
        matrix.assemble()
        space = self.acceleration.function_space
        vector = create_vector(space)
        solution = vector.duplicate()
        with vector.localForm() as local:
            local.set(0.0)
        assemble_vector(vector, fem.form(start, entity_maps=maps))
        vector.ghostUpdate(addv=PETSc.InsertMode.ADD_VALUES, mode=PETSc.ScatterMode.REVERSE)
        with vector.localForm() as local:
            for bc in bcs:
                local.array[bc.dof_indices()[0]] = 0.0
        solver = PETSc.KSP().create(space.mesh.comm)
        solver.setOptionsPrefix(prefix)
        settings = PETSc.Options()
        for key, value in options.items():
            settings[f"{prefix}{key}"] = value
        solver.setFromOptions()
        for key in options:
            del settings[f"{prefix}{key}"]
        solver.setOperators(matrix)
        try:
            solver.solve(vector, solution)
            if solver.getConvergedReason() < 0:
                msg = "the initial acceleration did not converge"
                raise SimulationError(msg)
            solution.ghostUpdate(addv=PETSc.InsertMode.INSERT, mode=PETSc.ScatterMode.FORWARD)
            with solution.localForm() as local:
                self.acceleration.x.array[:] = local.array_r
        finally:
            solver.destroy()
            matrix.destroy()
            vector.destroy()
            solution.destroy()

    def prepare(self, previous: Any, dt: float) -> None:
        """Set the weights and known parts of a step ``dt`` (s) from the old level."""
        a_m, a_f, beta, gamma = self.alpha_m, self.alpha_f, self.beta, self.gamma
        u0 = previous.x.array
        v0 = self.velocity.x.array.copy()
        a0 = self.acceleration.x.array.copy()
        self.old_velocity, self.old_acceleration = v0, a0
        c0, c1, c2 = 1 / (beta * dt**2), 1 / (beta * dt), 1 / (2 * beta) - 1
        g0, g1, g2 = gamma / (beta * dt), 1 - gamma / beta, dt * (1 - gamma / (2 * beta))
        self.mass_weight.value = (1 - a_m) * c0
        self.velocity_weight.value = (1 - a_f) * g0
        self.on_mass.x.array[:] = (1 - a_m) * (-c0 * u0 - c1 * v0 - c2 * a0) + a_m * a0
        self.on_damping.x.array[:] = (1 - a_f) * (-g0 * u0 + g1 * v0 + g2 * a0) + a_f * v0

    def finish(self, previous: Any, u: Any, dt: float) -> None:
        """Update the acceleration and velocity once the step ``dt`` (s) is solved."""
        beta, gamma = self.beta, self.gamma
        v0, a0 = self.old_velocity, self.old_acceleration
        c0, c1, c2 = 1 / (beta * dt**2), 1 / (beta * dt), 1 / (2 * beta) - 1
        a = self.acceleration.x.array
        a[:] = c0 * (u.x.array - previous.x.array) - c1 * v0 - c2 * a0
        self.velocity.x.array[:] = v0 + dt * ((1 - gamma) * a0 + gamma * a)

    def energies(self, stiffness: Any, u: Any, maps: Any) -> tuple[float, float]:
        """Kinetic ``1/2 v.M v`` and ``1/2 u.K u`` energies, in J (J/m in plane 2D).

        ``K`` is the member's own bilinear form: with a coupling term (a thermal
        strain) ``1/2 u.K u`` is not the stored elastic energy.
        """
        import ufl
        from dolfinx import fem
        from mpi4py import MPI

        comm = u.function_space.mesh.comm
        kinetic = ufl.action(ufl.action(self.mass, self.velocity), self.velocity)
        strain = ufl.action(ufl.action(stiffness, u), u)
        values = [
            comm.allreduce(fem.assemble_scalar(fem.form(0.5 * f, entity_maps=maps)), op=MPI.SUM)
            for f in (kinetic, strain)
        ]
        return float(values[0]), float(values[1])


def block_options(options: Mapping[str, Any]) -> dict[str, Any]:
    """Return the SNES options of a monolithic block system: no conjugate gradients.

    The block Jacobian is not symmetric (its cross terms, such as the Joule
    source's derivative in the potential and the conductivity's in the
    temperature, are not transposes of each other), so ``cg`` (the iterative
    linear solver's Krylov method) becomes ``gmres``, with the same
    preconditioner and tolerances. Measured (09/12/2026): with ``cg`` the
    Kohlrausch bar of ``test_joule_monolithic`` failed in 1D (the linear solve
    diverged, PETSc reason -3, and so did the continuation) and did not finish
    in 15 minutes in 3D.
    """
    settings = dict(options)
    if settings.get("ksp_type") == "cg":
        settings["ksp_type"] = "gmres"
    return settings


class _Block:
    """Members of a coupled group solved as one block system by one Newton's method (monolithic).

    The rows are the members' residuals as :meth:`_Member.compile` built them;
    the unknowns their functions; the Dirichlet conditions all of theirs.
    """

    def __init__(self, members: Sequence[_Member], options: Mapping[str, Any]) -> None:
        """Compile the block residual and its Jacobian (every block derived by UFL)."""
        self.members = list(members)
        bcs = []
        for member in self.members:
            assert member.forms is not None
            bcs.extend(member.forms.bcs)
        stems = "_".join(m.stem for m in self.members)
        self.spaces = [m.u.function_space for m in self.members]
        self.newton = NewtonSolver(
            [m.residual for m in self.members],
            [m.u for m in self.members],
            bcs,
            block_options(options),
            f"omphys_{stems}_monolithic_",
            self.members[0].context.entity_maps,
        )

    @property
    def labels(self) -> str:
        """The members' labels, for messages."""
        return ", ".join(m.label for m in self.members)

    def row_norms(self, at_zero: bool = False) -> list[float]:
        """Norm of each row (member) of the residual at the current fields, or at zero.

        Global, so equal on every process. The unknowns are left as they were.
        """
        from dolfinx.fem.petsc import assign

        problem = self.newton.problem
        unknowns = [m.u for m in self.members]
        saved = [u.x.array.copy() for u in unknowns]
        x = problem.x
        residual = x.duplicate()
        try:
            assign(unknowns, x)
            if at_zero:
                x.set(0.0)
            problem.solver.computeFunction(x, residual)
            return block_norms(residual, self.spaces)
        finally:
            residual.destroy()
            for u, values in zip(unknowns, saved, strict=True):
                u.x.array[:] = values

    def solve(self, rtol: float, atol: float, statistics: CouplingStatistics) -> None:
        """Solve the group from its current fields; every row converged on its own scale.

        A row's scale is its zero-field residual or, when that is zero or not
        finite, its residual at the start, as in the segregated loop
        (:func:`_row_scales`). The extra runs start from a state Newton's method
        has already accepted, so they run without the continuation: one that
        fails (a line search that cannot reduce a residual at round-off) leaves
        the fields as they were and ends the retries.

        Raises
        ------
        SimulationError
            If Newton's method fails, or a row is still not converged after
            :data:`ROW_RETRIES` more runs.
        """
        scales = _row_scales(self.row_norms(at_zero=True), self.row_norms)
        iterations = 0
        relative: list[float] = []
        continuation = self.newton.continuation
        try:
            for retry in range(ROW_RETRIES + 1):
                if retry:
                    self.newton.continuation = False
                stuck = False
                try:
                    iterations += self.newton.solve()
                except SimulationError as error:
                    if not retry:
                        msg = f"physics {self.labels} (monolithic): {error}"
                        raise SimulationError(msg) from error
                    stuck = True  # the accepted fields are left as they were
                norms = self.row_norms()
                relative = [n / scale for n, scale in zip(norms, scales, strict=True)]
                if all(r <= rtol or n <= atol for r, n in zip(relative, norms, strict=True)):
                    break
                if stuck:
                    self._not_converged(relative, rtol)
            else:
                self._not_converged(relative, rtol)
        finally:
            self.newton.continuation = continuation
        statistics.iterations += iterations
        statistics.largest = max(statistics.largest, iterations)
        statistics.residuals.update(
            {m.label: r for m, r in zip(self.members, relative, strict=True)}
        )

    def _not_converged(self, relative: Sequence[float], rtol: float) -> None:
        """Raise the error of rows that do not converge on their own scale."""
        listing = ", ".join(
            f"{m.label} {r:.3g}" for m, r in zip(self.members, relative, strict=True)
        )
        msg = (
            f"physics {self.labels} (monolithic): Newton's method stopped by the whole "
            f"residual, but not every physics' rows converged (relative residuals "
            f"{listing}; solver.relative_tolerance {rtol:g}); try a smaller "
            "solver.absolute_tolerance or coupling_strategy: segregated"
        )
        raise SimulationError(msg)


def _row_scales(zero: Sequence[float], current: Callable[[], Sequence[float]]) -> list[float]:
    """Scale of each row's residual: its zero-field norm, else its current one, else 1.

    A row whose zero-field residual is zero or not finite (no data of its own)
    is measured against its residual at the start, as the segregated loop
    does; ``current`` is evaluated only if some row needs it.
    """
    scales = list(zero)
    now: Sequence[float] | None = None
    for i, value in enumerate(scales):
        if math.isfinite(value) and value > 0:
            continue
        if now is None:
            now = current()
        value = now[i]
        scales[i] = value if math.isfinite(value) and value > 0 else 1.0
    return scales


def _placeholder(context: FenicsxContext, rank: FieldRank) -> Any:
    """Return a cell-wise constant standing for a member's field until its space exists."""
    from dolfinx import fem

    mesh = context.mesh
    if rank is FieldRank.VECTOR:
        return fem.Function(fem.functionspace(mesh, ("DG", 0, (mesh.geometry.dim,))))
    return fem.Function(fem.functionspace(mesh, ("DG", 0)))


def _others(
    names: Mapping[str, Any], own: str, extra: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Fields a member reads: everything known but its own field."""
    merged = {**(extra or {}), **names}
    merged.pop(own, None)
    return merged


def solve_cluster(
    model: SimulationModel,
    meshes: Mapping[str, MeshedGeometry],
    step: Step,
    groups: Sequence[tuple[str, ...]],
    settings: CouplingSettings,
    strategy: str,
    output_dir: Path,
    stems: Mapping[str, str],
    states: dict[str, Any],
    frozen: Mapping[str, Any],
    now: float,
    points: Mapping[str, ProbePoints | None],
    nonlinear_storage: list[str],
    entity_maps: Sequence[Any] = (),
) -> ClusterResult:
    """Solve the physics of a cluster together over a step (see the module docstring).

    Parameters
    ----------
    model : SimulationModel
        The model.
    meshes : mapping of str to MeshedGeometry
        The mesh of every physics of the model, by label: the whole mesh, or
        the sub-mesh of its regions (ADR 0025).
    step : Step
        The study step.
    groups : sequence of tuple of str
        The coupled groups of the cluster, in solve order (physics labels).
    settings : CouplingSettings
        Tolerance, iterations and relaxation of the segregated loop.
    strategy : str
        ``segregated`` (fixed point) or ``monolithic`` (one Newton's method
        per coupled group; see the module docstring).
    output_dir : Path
        Results folder.
    stems : mapping of str to str
        File stem of each physics.
    states : dict
        Solutions by label: the start of each physics, if an earlier step solved
        it; receives the new solutions.
    frozen : mapping of str to Any
        Fields of physics outside the cluster (earlier groups and steps), by
        field name.
    now : float
        Time of a stationary step, in s.
    points : mapping of str to ProbePoints or None
        The model's probes located on each member's mesh.
    nonlinear_storage : list of str
        Receives the labels of members whose stored quantity is nonlinear.
    entity_maps : sequence, optional
        Entity maps relating the sub-meshes to the whole mesh, when the members
        (or the fields they read) live on different meshes: every form is
        compiled with them (ADR 0025, PR 3).

    Raises
    ------
    SimulationError
        If a member cannot be formulated or solved, or the loop does not converge.
    """
    from dolfinx import default_scalar_type, fem
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.backend import (
        VELOCITY_KEY,
        integrate_over_boundaries,
        load_formulation,
        petsc_options,
    )
    from omphys.infrastructure.fenicsx.reaction import boundary_reactions, interface_reactions

    labels = [label for group in groups for label in group]
    setups = {label: model.physics_setup(label) for label in labels}
    for label, setup in setups.items():
        if contact_interfaces(setup):
            msg = (
                f"physics {label}: a physics with a condition that breaks its field on an "
                "interface cannot be coupled to other physics yet (ADR 0018, ADR 0020)"
            )
            raise SimulationError(msg)
    transient = isinstance(step, Transient)
    start_time = step.span.start.si_value if isinstance(step, Transient) else now
    # Constants may sit on any mesh of the family when the forms carry the entity maps.
    base = meshes[labels[0]].handle.mesh
    clock = fem.Constant(base, default_scalar_type(start_time))
    members = {
        label: _Member(
            model,
            meshes[label],
            setups[label],
            step,
            load_formulation(str(setups[label].interface.name)),
            clock,
            stems[label],
        )
        for label in labels
    }
    for member in members.values():
        member.context.entity_maps = list(entity_maps)
    placeholders = {m.field_name: m.placeholder for m in members.values()}
    for member in members.values():
        member.context.fields = _others(placeholders, member.field_name, frozen)
        try:
            member.build()
        except SimulationError as error:
            raise SimulationError(f"physics {member.label}: {error}") from error
    real = {m.field_name: m.u for m in members.values()}
    mapping = {m.placeholder: m.u for m in members.values()}
    for member in members.values():
        member.replace(mapping)
        member.context.fields = _others(real, member.field_name, frozen)
        if member.storage is not None and member.label not in nonlinear_storage:
            nonlinear_storage.append(member.label)
    couplings = _add_coupling_terms(model, meshes, step, members, states, frozen, entity_maps)
    # Residuals and solvers.
    options = newton_options(step.solver, petsc_options(step.solver))
    rate = fem.Constant(base, default_scalar_type(1.0))
    old_time = fem.Constant(base, default_scalar_type(start_time))
    scheme = THETA[step.scheme] if isinstance(step, Transient) else 1.0
    theta = fem.Constant(base, default_scalar_type(scheme)) if scheme != 1 else None
    old = {m.u: m.previous for m in members.values()}
    for member in members.values():
        member.compile(old, rate, old_time, theta, _member_options(options))
    statistics = CouplingStatistics()
    member_groups = [[members[label] for label in group] for group in groups]
    monolithic = strategy == CouplingStrategy.MONOLITHIC.value
    blocks: dict[tuple[str, ...], _Block] = {}  # by the labels of the members solved together

    def solve_instant(only: Callable[[_Member], bool] = lambda _: True) -> None:
        statistics.solves += 1
        for group in member_groups:
            active = [m for m in group if only(m)]
            if not active:
                continue
            if len(active) == 1:
                _solve_member(active[0], 1.0)
                continue
            if monolithic:
                key = tuple(m.label for m in active)
                if key not in blocks:
                    blocks[key] = _Block(active, options)
                blocks[key].solve(
                    step.solver.relative_tolerance, step.solver.absolute_floor, statistics
                )
                continue
            _iterate(active, settings, step.solver.absolute_floor, statistics)

    def set_time(new: float) -> None:
        clock.value = new
        for member in members.values():
            if member.context.time_dependent_conditions:
                member.context.update()
            member.fix()

    outputs: dict[str, FieldOutput] = {}
    rates: dict[str, list[tuple[FieldOutput, str]]] = {}  # velocity, acceleration
    energies: dict[str, list[dict[str, float]]] = {}
    samplers: dict[str, ProbeOutput] = {}
    monitors = {
        label: TableRangeMonitor(m.context, m.field_name, m.variable.si_unit)
        for label, m in members.items()
    }
    instants: dict[str, float | None] = dict.fromkeys(labels)
    flows_at: dict[str, float | None] = dict.fromkeys(labels)
    with ExitStack() as stack:
        for label, member in members.items():
            assert member.forms is not None
            outputs[label] = stack.enter_context(
                FieldOutput(
                    output_dir,
                    stems[label],
                    member.forms.space,
                    member.field_name,
                    model.output.formats,
                )
            )
            if member.inertia is not None:
                kinds = ["velocity", *(["acceleration"] if model.output.acceleration else [])]
                rates[label] = [
                    (
                        stack.enter_context(
                            FieldOutput(
                                output_dir,
                                f"{stems[label]}_{kind}",
                                member.forms.space,
                                kind,
                                model.output.formats,
                            )
                        ),
                        kind,
                    )
                    for kind in kinds
                ]
                energies[label] = []
            located = points.get(label)
            if located is not None:
                samplers[label] = stack.enter_context(
                    ProbeOutput(
                        output_dir,
                        stems[label],
                        located,
                        member.field_name,
                        member.variable.si_symbol,
                    )
                )

        def write(at: float) -> None:
            for label, member in members.items():
                outputs[label].write(member.u, at)
                if label in samplers:
                    samplers[label].write(member.u, at)
                if member.inertia is not None:
                    for output, kind in rates[label]:
                        output.write(getattr(member.inertia, kind), at)
                    assert member.forms is not None
                    kinetic, strain = member.inertia.energies(
                        member.forms.a, member.u, member.context.entity_maps or None
                    )
                    energies[label].append(
                        {"time_s": at, "kinetic_J": kinetic, "strain_J": strain}
                    )

        def observe() -> None:
            for label, member in members.items():
                monitors[label].observe(member.u)

        try:
            for member in members.values():
                member.start(states.get(member.label), states.get(member.label + VELOCITY_KEY))
            if not isinstance(step, Transient):
                solve_instant()
                observe()
                for label, member in members.items():
                    outputs[label].write(member.u)
                    if label in samplers:
                        samplers[label].write(member.u, now)
            else:
                times = step.span.times
                last = len(times) - 1
                set_time(times[0])
                solve_instant(lambda m: m.quasi_static)  # the others hold their initial values
                for member in members.values():
                    if member.inertia is not None:
                        assert member.forms is not None
                        member.inertia.start(
                            member.forms.bcs,
                            petsc_options(step.solver),
                            f"omphys_{member.stem}_initial_",
                            member.context.entity_maps or None,
                        )
                observe()
                write(times[0])
                startup = STARTUP_STEPS if theta is not None else 0

                def advance(new: float, dt: float, weight: float) -> None:
                    for member in members.values():
                        member.previous.x.array[:] = member.u.x.array
                    rate.value = 1.0 / dt
                    old_time.value = new - dt
                    if theta is not None:
                        theta.value = weight
                    for member in members.values():
                        if member.inertia is not None:
                            member.inertia.prepare(member.previous, dt)
                    set_time(new)
                    try:
                        solve_instant()
                    except SimulationError as error:
                        raise SimulationError(f"at t = {new:g} s: {error}") from error
                    for member in members.values():
                        if member.inertia is not None:
                            member.inertia.finish(member.previous, member.u, dt)
                    for label, member in members.items():
                        flows_at[label] = new if member.quasi_static else new - (1 - weight) * dt

                for number, (before, after) in enumerate(pairwise(times), start=1):
                    if number <= startup:  # Rannacher: two backward Euler half-steps
                        half = (after - before) / 2
                        advance(before + half, half, 1.0)
                        advance(after, half, 1.0)
                    else:
                        advance(after, after - before, scheme)
                    observe()
                    if number % step.output_every == 0 or number == last:
                        write(after)
                for label in labels:
                    instants[label] = step.span.end.si_value
        except SimulationError as error:
            raise SimulationError(f"coupled physics {', '.join(labels)}: {error}") from error
    results: list[MemberResult] = []
    # A block's Newton iterations count once, with its first member.
    block_statistics: dict[str, NewtonStatistics] = {}
    for block in blocks.values():
        first = block.members[0].label
        block_statistics.setdefault(first, NewtonStatistics()).add(block.newton.statistics)
    dynamics: list[dict[str, Any]] = []
    for label, member in members.items():
        states[label] = member.u
        if member.inertia is not None:
            states[label + VELOCITY_KEY] = member.inertia.velocity
            a_m, b_k = member.inertia.rayleigh
            dynamics.append(
                {
                    "physics": label,
                    "scheme": "generalized_alpha",
                    "spectral_radius": member.inertia.spectral_radius,
                    "rayleigh": {"mass_1/s": a_m, "stiffness_s": b_k},
                    "energies": energies[label],
                    "files": [f for output, _ in rates[label] for f in output.files],
                }
            )
        u = member.u
        space = u.function_space
        comm = space.mesh.comm
        owned = space.dofmap.index_map.size_local * space.dofmap.index_map_bs
        local = u.x.array[:owned]
        low = comm.allreduce(float(local.min(initial=float("inf"))), op=MPI.MIN)
        high = comm.allreduce(float(local.max(initial=float("-inf"))), op=MPI.MAX)
        summary = FieldSummary(
            label, member.field_name, member.variable.si_symbol, low, high, instants[label]
        )
        assert member.forms is not None and member.newton is not None
        report = getattr(member.formulation, "boundary_quantities", None)
        items: list[BoundaryIntegrand | BoundaryReaction] = (
            [] if report is None else report(member.context, member.setup, u)
        )
        quantities: list[tuple[str, str, str, float, float | None, tuple[str, str] | None]] = []
        for item in items:
            if isinstance(item, BoundaryReaction):
                sign = -1.0 if item.inward else 1.0
                try:
                    flows = boundary_reactions(
                        member.context, member.residual, member.forms.bcs, item.component
                    )
                    inner = interface_reactions(
                        member.context, member.residual, member.forms.bcs, item.component
                    )
                except SimulationError as error:
                    raise SimulationError(f"physics {label}: {error}") from error
                at = flows_at[label] if transient else None
                quantities.extend(
                    (item.name, b, item.unit, sign * v + 0.0, at, None) for b, v in flows
                )
                quantities.extend(
                    (item.name, b, item.unit, sign * v + 0.0, at, (leaves, enters))
                    for b, leaves, enters, v in inner
                )
            else:
                values = integrate_over_boundaries(member.context, item.integrand)
                quantities.extend(
                    (item.name, b, item.unit, v, instants[label], None) for b, v in values
                )
        results.append(
            MemberResult(
                member.setup,
                outputs[label],
                summary,
                space.dofmap.index_map.size_global * space.dofmap.index_map_bs,
                _with_block(member.newton.statistics, block_statistics.get(label)),
                quantities,
                samplers.get(label),
                monitors[label].departures(),
                u,
                member.context.store,
            )
        )
    report_entry: dict[str, Any] = {
        "groups": [list(group) for group in groups],
        "strategy": strategy,
    }
    if monolithic:  # one Newton's method per group, with the step's solver settings
        report_entry["tolerance"] = step.solver.relative_tolerance
        report_entry["max_iterations"] = step.solver.max_iterations
    else:
        report_entry["tolerance"] = settings.tolerance
        report_entry["max_iterations"] = settings.max_iterations
        report_entry["relaxation"] = settings.relaxation
    report_entry["solves"] = statistics.solves
    report_entry["iterations"] = statistics.iterations
    report_entry["max_iterations_per_solve"] = statistics.largest
    if statistics.residuals:
        report_entry["residuals"] = dict(statistics.residuals)
    if statistics.changes:
        report_entry["changes"] = dict(statistics.changes)
    if couplings:
        report_entry["couplings"] = [str(c.label) for c, _ in couplings]
        quantities_of = _region_quantities(model, couplings)
        if quantities_of:
            report_entry["quantities"] = quantities_of
    notes = [n for member in members.values() for n in member.context.notes]
    return ClusterResult(results, report_entry, dynamics, list(dict.fromkeys(notes)))


def _with_block(own: NewtonStatistics, block: NewtonStatistics | None) -> NewtonStatistics:
    """Return a member's Newton counts, plus those of the monolithic block it leads, if any."""
    if block is None:
        return own
    total = NewtonStatistics()
    total.add(own)
    total.add(block)
    return total


def _member_options(options: Mapping[str, Any]) -> dict[str, Any]:
    r"""PETSc options of a member's own Newton solver: a Krylov solve stops by the true residual.

    By default PETSc's conjugate gradient stops by the *preconditioned*
    residual, whose ``ksp_atol`` is reached long before the true residual
    meets the segregated loop's tolerance relative to :math:`\|R_i(0)\|` (a
    Kohlrausch bar whose zero-field residual is 4e8 A stalled at a relative
    residual of 2.7e-11 against a tolerance of 1e-11: every sweep's linear
    solve stopped at 0 iterations and changed nothing). Stopping by the
    unpreconditioned norm, the norm Newton's method and the loop measure,
    makes each solve reduce the residual the loop checks. A direct solve
    (``preonly``) is left as it is.
    """
    member = dict(options)
    if member.get("ksp_type", "preonly") != "preonly":
        member["ksp_norm_type"] = "unpreconditioned"
    return member


def _solve_member(member: _Member, relaxation: float) -> None:
    """Solve one member, naming it in the error."""
    try:
        member.solve(relaxation)
    except SimulationError as error:
        raise SimulationError(f"physics {member.label}: {error}") from error


def _iterate(
    group: list[_Member],
    settings: CouplingSettings,
    floor: float,
    statistics: CouplingStatistics,
) -> None:
    """Sweep a coupled group until its fields and residuals agree (see the module docstring).

    Raises
    ------
    SimulationError
        If it does not converge within ``settings.max_iterations`` sweeps.
    """
    zero = [m.residual_norm(at_zero=True) for m in group]
    start = _row_scales(zero, lambda: [m.residual_norm() for m in group])
    scales = {m.label: scale for m, scale in zip(group, start, strict=True)}
    residuals: dict[str, float] = {}
    changes: dict[str, float] = {}
    for sweep in range(1, settings.max_iterations + 1):
        for member in group:
            _solve_member(member, settings.relaxation)
        changes = {m.label: m.change() for m in group}
        norms = {m.label: m.residual_norm() for m in group}
        residuals = {label: norms[label] / scales[label] for label in norms}
        statistics.iterations += 1
        statistics.residuals.update(residuals)
        statistics.changes.update(changes)
        converged = all(
            changes[m.label] <= settings.tolerance
            and (residuals[m.label] <= settings.tolerance or norms[m.label] <= floor)
            for m in group
        )
        if converged:
            statistics.largest = max(statistics.largest, sweep)
            return
    worst = max(group, key=lambda m: residuals.get(m.label, 0.0))
    listing = ", ".join(
        f"{m.label}: residual {residuals[m.label]:.3g}, change {changes[m.label]:.3g}"
        for m in group
    )
    msg = (
        f"the segregated loop did not converge in {settings.max_iterations} iterations "
        f"(tolerance {settings.tolerance:g}; {listing}); the largest residual is that of "
        f"{worst.label}; try coupling.relaxation below 1, more coupling.max_iterations or, "
        "in a transient step, a smaller time step"
    )
    raise SimulationError(msg)


def _add_coupling_terms(
    model: SimulationModel,
    meshes: Mapping[str, MeshedGeometry],
    step: Step,
    members: Mapping[str, _Member],
    states: Mapping[str, Any],
    frozen: Mapping[str, Any],
    entity_maps: Sequence[Any] = (),
) -> list[tuple[Any, CoupledGroup]]:
    """Ask each coupling that writes into a member for its terms; add them to the residuals.

    A role bound to a physics outside the cluster (solved by an earlier group
    or step) gets a context of its own, on that physics' mesh, and its result.
    """
    import ufl

    done: list[tuple[Any, CoupledGroup]] = []
    seen: set[str] = set()
    fields = {**frozen, **{m.field_name: m.u for m in members.values()}}
    for member in members.values():
        for coupling in model.couplings_into(member.label):
            if str(coupling.label) in seen:
                continue
            seen.add(str(coupling.label))
            roles: dict[str, RolePart] = {}
            for role, bound in coupling.bindings:
                label = str(bound)
                if label in members:
                    part = members[label]
                    assert part.forms is not None
                    roles[str(role)] = RolePart(
                        label,
                        part.context,
                        part.u,
                        ufl.TestFunction(part.forms.space),
                        part.forms.space,
                    )
                    continue
                result = states.get(label)
                if result is None:  # pragma: no cover - the model checks the steps
                    msg = f"coupling {coupling.label}: physics {label} has not been solved"
                    raise SimulationError(msg)
                setup = model.physics_setup(label)
                context = FenicsxContext(model, meshes[label], setup, step)
                context.entity_maps = list(entity_maps)
                context.time = members[member.label].context.time
                own = str(setup.interface.variables[0].name)
                context.fields = _others(fields, own)
                roles[str(role)] = RolePart(
                    label,
                    context,
                    result,
                    ufl.TestFunction(result.function_space),
                    result.function_space,
                )
            group = CoupledGroup(roles, dict(fields))
            terms_of = load_coupling(str(coupling.interface.name))
            try:
                terms = terms_of.terms(group, coupling)
            except SimulationError as error:
                raise SimulationError(f"coupling {coupling.label}: {error}") from error
            for term in terms:
                label = str(coupling.physics_of(term.role))
                if label not in members:
                    msg = (
                        f"coupling {coupling.label}: a term for role {term.role} goes to "
                        f"physics {label}, which is not solved in this step"
                    )
                    raise SimulationError(msg)
                members[label].couplings.append(term.form)
            done.append((coupling, group))
    return done


def _region_quantities(
    model: SimulationModel, couplings: list[tuple[Any, CoupledGroup]]
) -> list[dict[str, Any]]:
    """Evaluate the couplings' ``region_quantities`` over each of their regions, and the total."""
    from dolfinx import fem
    from mpi4py import MPI

    entries: list[dict[str, Any]] = []
    for coupling, group in couplings:
        terms_of = load_coupling(str(coupling.interface.name))
        report = getattr(terms_of, "region_quantities", None)
        if report is None:
            continue
        target = group[str(coupling.interface.writes[0])]
        context = target.context
        comm = context.mesh.comm
        items: list[RegionIntegrand] = report(group, coupling)
        for item in items:
            total = 0.0
            for region in model.coupling_regions(coupling):
                form = context.form(item.integrand * context.dx([region]))
                value = comm.allreduce(float(fem.assemble_scalar(form)), op=MPI.SUM)
                total += value
                entries.append(
                    {
                        "coupling": str(coupling.label),
                        "name": item.name,
                        "region": str(region),
                        "unit": item.unit,
                        "value": value,
                    }
                )
            entries.append(
                {
                    "coupling": str(coupling.label),
                    "name": item.name,
                    "region": None,
                    "unit": item.unit,
                    "value": total,
                }
            )
    return entries
