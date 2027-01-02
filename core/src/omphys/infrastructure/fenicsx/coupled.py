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
(continuous P1 functions of the right shape, not cell-wise constants, whose
gradient UFL folds to zero, which would drop a ``diff`` of another field,
ADR 0026) and the placeholders are then
replaced (``ufl.replace``) by the members' functions; the contexts then hold
the functions themselves, for the coupling terms, the boundary quantities and
the derived fields. All members share one time constant. A coupling term
(:class:`~omphys.infrastructure.fenicsx.coupling.CouplingTerm`) is added to the
residual of the physics it belongs to. Every member is solved with Newton's
method, in one iteration when its residual is affine in its field; such a member
keeps its matrix, with its factorisation, and its load while nothing in them
changes (:mod:`~omphys.infrastructure.fenicsx.affine`). In a monolithic block
system every Jacobian is assembled.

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
half-steps of backward Euler for the group as a whole. With ``bdf2`` (for the groups
with a physics of several fields, below) every physics takes
:math:`m_i(c_0 u_i^{n+1} - c_1 u_i^n + c_2 u_i^{n-1}) / \Delta t + R_i(u^{n+1}, t_{n+1}) = 0`,
with the weights and the first step of
:mod:`~omphys.infrastructure.fenicsx.fields_transient`: all have order 2. At the first instant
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
the tolerance (a row whose :math:`\|R_i(0)\|` is zero or not finite, such as
that of a rate that divides by the temperature, is measured against its residual at the
start or, if larger, that of its linearisation at the zero field:
:func:`_data_scales`); a residual at the round-off of its own terms is accepted too
(:func:`round_off_norms`; the report then gives it relative to the data of its equations,
:func:`reported_residuals`), unless it is above :math:`\|R_i(0)\|` and the residual itself has no
such round-off (:func:`_refuse_unsolved`). A field that nothing drives, such as a potential
whose electrodes went back to zero, would be compared with itself, and its change never falls: its
solution is zero, which it is given (:meth:`_Member.rest_if_undriven`). With an iterative
linear solver
each member's Krylov solve stops by the true residual, the norm the loop
measures (:func:`_member_options`). The zero-field residual carries the data of
the problem (sources, Dirichlet values, the previous time level) in the residual's own
units, so the test is scale-free and does not loosen with a poor start, as in
:mod:`~omphys.infrastructure.fenicsx.nonlinear`. Every norm is reduced over
the processes, so every rank takes the same decision. Not converging within
``max_iterations`` sweeps is an error that names the physics with the largest
relative residual. With ``coupling.acceleration: aitken`` or ``anderson`` the
sweep is taken without relaxation, as a fixed-point map of all the group's
fields, and the start of the next sweep is mixed from the last sweeps
(:class:`_Accelerator`).

Adaptive time steps
-------------------
With ``Transient.adaptive`` a cluster marches with the step-doubling
controller of ADR 0023, each attempt solving the whole cluster (either
strategy); the error is the largest of the members' relative errors, each
field measured on its own scale, a member with inertia by the
Zienkiewicz-Xie estimate of ADR 0028 (:func:`_march_adaptive`).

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
(:func:`block_options`); with ``linear_solver: fieldsplit`` or ``iterative`` the linear
systems are solved by flexible GMRES with a field split, one block per
member (:mod:`~omphys.infrastructure.fenicsx.fieldsplit`). The manifest's
``coupling`` entry records the linear solver and its iterations
(``linear_solver``). The step's solver settings apply
(``solver.relative_tolerance``, ``absolute_tolerance``, ``max_iterations``);
``coupling:`` (the segregated loop's settings) does not. The rows of the
physics have different units (ampere and watt for Joule heating), so after
Newton's method has stopped by the norm of the whole residual, each row is also
checked against its own data: :math:`\|R_i(u)\| \le \mathrm{rtol}\,
\|R_i(0)\|` (when :math:`\|R_i(0)\|` is zero or not finite, the scale is that
of the segregated loop; or below ``absolute_tolerance``, if given; or at the
round-off of the row's own terms, :func:`round_off_norms`; a field that nothing drives is
given its solution, zero, as in the segregated loop), measured with
:func:`~omphys.infrastructure.fenicsx.blocks.block_norms`; a row that is not
converged gets more Newton iterations (at most :data:`ROW_RETRIES` more runs,
from the accepted state, with whole steps and without the continuation; a run
that fails ends them). That zero-field residual has the prescribed values in it, in the unit
of the field, and where the equations of a physics are far smaller than those (a
permittivity, the diffusivity of a liquid) they would pass it unsolved. So the equations of
the free values alone are then judged by what drives them, :meth:`_Block._finish`.
A group with a physics of several fields, or with one solved
in a mixed space, has other scales and one test for all its rows
(:mod:`~omphys.infrastructure.fenicsx.fields_block`).
At the first instant of a transient step the quasi-static members are solved
together the same way, the others held at their initial values. Newton's
iterations are reported as the group's iterations.

Several fields
--------------
A physics with several fields (the velocity and the pressure of a flow, ADR 0033) is a
member too (:class:`~omphys.infrastructure.fenicsx.fields_member.FieldsMember`). In a
segregated group its own Newton's method solves its fields
together, the others held; what the loop relaxes, mixes and tests is described there. In a
monolithic group each of its fields has its row and its column in the block system
(:class:`~omphys.infrastructure.fenicsx.fields_block.FieldsBlock`). A
transient step with one takes backward Euler or BDF2, as such a physics on its own; its
fields at the start are made consistent with the others at their initial values, and
with a fixed step every solve starts from the line through the last two instants, not from
the last one. Measured (27/12/2026: a side-heated cavity, Rayleigh number 1e4, 20 cells per
side, BDF2, no relaxation): with 180 steps per diffusion time 3.1 sweeps an instant
against 3.4; with 18 steps, too long to follow the start, 5.5 against 5.0.

A field solved in a mixed space
-------------------------------
A solid solved for its displacement and its pressure (ADR 0037) is a member too
(:class:`~omphys.infrastructure.fenicsx.mixed_member.MixedMember`). In a monolithic group its
function is one block, with its two kinds of rows judged apart
(:class:`~omphys.infrastructure.fenicsx.fields_block.FieldsBlock`).

Periodic conditions
-------------------
A member with periodic conditions (ADR 0052) is solved, like a physics on its own,
for an unknown on the constrained space of
:class:`~omphys.infrastructure.fenicsx.constraints.PeriodicSpace`. Its field ``u``
stays on the formulation's space and is what the other members, the coupling
terms, the convergence test, the acceleration and the outputs read: after every
solve, and after every relaxation or mix, the dependent values are set from the
values they follow (:meth:`_Member.tie`), so nobody reads an incomplete field. The
residual measured is that of the constrained equations. Members without such a
condition are solved as before. A monolithic group with one is refused.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from functools import partial
from itertools import pairwise
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import FieldSummary, MeshedGeometry, SimulationError
from omphys.domain.coupling import CouplingInterface
from omphys.domain.model import SimulationModel
from omphys.domain.physics import FieldRank, PhysicsSetup
from omphys.domain.study import (
    CouplingAcceleration,
    CouplingSettings,
    CouplingStrategy,
    LinearSolver,
    SolverSettings,
    Step,
    StepController,
    StepStatistics,
    TimeScheme,
    Transient,
)
from omphys.infrastructure.fenicsx import clocks, progress
from omphys.infrastructure.fenicsx.adaptive import Estimator, TimeEstimate
from omphys.infrastructure.fenicsx.affine import AffineResidual, keep_affine
from omphys.infrastructure.fenicsx.blocks import block_norms, contact_interfaces
from omphys.infrastructure.fenicsx.boundary_series import (
    BoundaryEntry,
    BoundarySeries,
    output_instants,
)
from omphys.infrastructure.fenicsx.components import with_components
from omphys.infrastructure.fenicsx.constraints import (
    ConstrainedAssembly,
    PeriodicSpace,
    copy_owned,
    periodic_space,
    refuse_constraints,
)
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
    CouplingTerm,
    RolePart,
    load_coupling,
)
from omphys.infrastructure.fenicsx.derived import DerivedOutput
from omphys.infrastructure.fenicsx.events import GlobalValues
from omphys.infrastructure.fenicsx.fields import FieldRecord, FieldResult
from omphys.infrastructure.fenicsx.fieldsplit import FieldSplit
from omphys.infrastructure.fenicsx.floating_parts import (
    FloatingParts,
    floating_parts,
    newton_system,
)
from omphys.infrastructure.fenicsx.krylov import prepare_linear_solver
from omphys.infrastructure.fenicsx.level_support import Block, require_level
from omphys.infrastructure.fenicsx.matrices import MatrixReport
from omphys.infrastructure.fenicsx.mixed import FieldView, MixedSteps, carry
from omphys.infrastructure.fenicsx.near_nullspace import near_nullspace
from omphys.infrastructure.fenicsx.nonlinear import (
    JITTER,
    NO_ROUND_OFF,
    NO_SOLUTION,
    ROUND_OFF,
    STEP_TOLERANCE,
    NewtonFailedError,
    NewtonSolver,
    NewtonStatistics,
    newton_options,
    round_off_of,
    worse_than_zero,
)
from omphys.infrastructure.fenicsx.nonlocal_terms import refuse_nonlocal
from omphys.infrastructure.fenicsx.output import BrokenFieldOutput, FieldOutput, value_range
from omphys.infrastructure.fenicsx.probes import ProbeOutput, ProbePoints
from omphys.infrastructure.fenicsx.region_series import CouplingSeries, RegionSeries
from omphys.infrastructure.fenicsx.state import StateVariableOutput, state_variables_of
from omphys.infrastructure.fenicsx.state_elimination import (
    StateElimination,
    eliminate_states,
    stand_in,
)
from omphys.infrastructure.fenicsx.state_failure import (
    PhysicsFailedError,
    failed_physics,
    newton_failed,
    with_state_faults,
)
from omphys.infrastructure.fenicsx.streamline import TakesStreamlineTest
from omphys.infrastructure.fenicsx.supports import RigidMotions, SupportCheck, supports_of_one
from omphys.infrastructure.fenicsx.table_range import (
    CouplingTableMonitor,
    Departure,
    TableDeparture,
    TableRangeMonitor,
)
from omphys.infrastructure.fenicsx.transient import (
    STARTUP_STEPS,
    THETA,
    ReactionWork,
    alpha_parameters,
    energy_entry,
    energy_unit,
    prescribed,
    viscous_form,
    work_of,
)
from omphys.infrastructure.fenicsx.user_state import (
    SHARED_KEY,
    implicit_states,
    prepare_user_states,
    settle_steady,
    user_states,
)

_TINY = 1e-300

LEAST_NORM = 1e-150
"""A norm below this is zero: double precision does not hold its square, so nothing measures it."""

ROW_RETRIES = 3
"""Extra Newton runs of a monolithic group whose rows are not all converged on their own."""

MOST_RUNS = 12
"""Most further runs while the equations of a monolithic group improve (:meth:`_Block._finish`)."""

SETTLED_FIELD = 1e-6
"""Relative change of a field over a further Newton run of a monolithic group from which, if its
equations do not meet the tolerance, the run warns; that of the fields of a segregated group."""

AITKEN_LIMIT = 2.0
"""Bound on the magnitude of Aitken's relaxation factor: a near-zero denominator (two
sweeps with almost equal changes) would otherwise throw the fields far away."""

SAME_STEP = 1e-12
"""Relative difference below which two consecutive time steps are the same but for the
rounding of their instants: the second is then given the first's value, so an affine
member's matrix is unchanged (as :class:`~.transient.ThetaStepper` does)."""

ANDERSON_RCOND = 1e-10
"""Relative cut-off of the singular values in Anderson's least-squares problem (on its
Gram matrix): columns that are nearly dependent do not blow the coefficients up."""


ADVICE_UNSOLVED = (
    "make that change more gradual, or try a smaller time step, a finer mesh or "
    "discretization.degree: 1"
)
"""What to try when the fields of a group settle far from a solution."""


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
        Relative residual of each member at the last convergence test
        (:func:`reported_residuals`).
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
    output: FieldOutput | BrokenFieldOutput
    summary: FieldSummary
    dofs: int
    statistics: NewtonStatistics
    quantities: list[tuple[str, str, str, float, float | None, tuple[str, str] | None]]
    sampler: ProbeOutput | None
    departures: list[Departure]
    solution: Any
    store: dict[str, Any] = field(default_factory=dict)
    """The member context's ``store``, for its derived fields (e.g. a solid's eigenstrains)."""
    accumulated: DerivedOutput = field(default_factory=DerivedOutput)
    """Files and ranges of the member's state variables in a transient step (ADR 0038)."""
    further: list[FieldResult] = field(default_factory=list)
    """The fields of the physics after its first (the pressure of a flow, ADR 0033)."""
    spaces: dict[str, Any] = field(default_factory=dict)
    """Space of each field of the physics, for its finite elements in the manifest."""
    primary: int | None = None
    """The field's sub-space, when its space is mixed (:attr:`LinearForms.primary`)."""


@dataclass(slots=True)
class ClusterResult:
    """The members' results and the report of the coupling, for the manifest."""

    members: list[MemberResult]
    report: dict[str, Any]
    dynamics: list[dict[str, Any]] = field(default_factory=list)
    """Per member solved with inertia (ADR 0028): scheme, spectral radius, Rayleigh
    coefficients, energies and (key ``files``) its velocity and acceleration files."""
    stepping: StepStatistics | None = None
    """Counts of adaptive time stepping (ADR 0023), for an adaptive transient step."""
    notes: list[str] = field(default_factory=list)
    """What the members' formulations left in :attr:`FenicsxContext.notes` (e.g. Péclet)."""
    matrices: list[tuple[str, MatrixReport]] = field(default_factory=list)
    """What the members' formulations left in :attr:`FenicsxContext.matrices`, by label."""
    constraints: list[dict[str, Any]] = field(default_factory=list)
    """Manifest entry of each member with periodic conditions (ADR 0052)."""
    departures: list[tuple[FieldSummary, TableDeparture]] = field(default_factory=list)
    """The tables of the couplings that a field left (ADR 0064), with that field."""


@dataclass(frozen=True, slots=True)
class _Bdf2:
    """What BDF2 adds to the residuals of a step: its weights and the level before the last."""

    weights: tuple[Any, Any, Any]
    """The constants ``c`` of ``(c_0 u^{n+1} - c_1 u^n + c_2 u^{n-1}) / dt``."""
    older: Mapping[Any, Any]
    """The function that holds ``u^{n-1}``, by every function solved in the cluster."""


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
        self.placeholders = {self.field_name: _placeholder(self.context, self.variable.rank)}
        """What stands for each field of the physics, by name, until its space exists."""
        self.forms: LinearForms | None = None
        self.terms: NonlinearTerms | None = None
        self.u: Any = None
        self.periodic: PeriodicSpace | None = None
        """The constrained space of the member's periodic conditions (ADR 0052), if any."""
        self.unknown: Any = None
        """What Newton's method solves for: :attr:`u`, or a function on the constrained space."""
        self.mass: Any = None
        self.storage: Any = None
        self.couplings: list[Any] = []  # coupling terms written into this physics
        self.stored: list[Any] = []  # those of them whose coupling gives a zero-field energy
        self.zero_energies: list[Any] = []  # and those energies (CouplingEnergy.form)
        self.residual: Any = None
        self.spatial: Any = None  # the residual without the time derivative
        self.newton: NewtonSolver | None = None
        self.affine: AffineResidual | None = None
        """The matrix and load kept by a residual affine in the field, else ``None``."""
        self.previous: Any = None  # u^n, the old time level
        self.older: Any = None  # u^{n-1}, where the step keeps it
        self.iterate: Any = None  # u before the last solve, for relaxation and change

    @property
    def field_name(self) -> str:
        """Name of the solved field."""
        return str(self.variable.name)

    @property
    def solved(self) -> dict[str, Any]:
        """The functions the member solves, by field name."""
        return {self.field_name: self.u}

    @property
    def shown(self) -> Any:
        """The field as a function of its own space, for outputs, probes and summaries."""
        return self.u

    def start_view(self) -> FieldView | None:
        """Return the view of the field in a mixed space, for the initial values (ADR 0037)."""
        return None

    def flow_rows(self, residual: Any) -> tuple[Any, list[Any]]:
        """Return the residual and the conditions the boundary reactions are taken from."""
        assert self.forms is not None
        return residual, self.forms.bcs

    @property
    def own_names(self) -> tuple[str, ...]:
        """Names of its own fields, which it does not read as those of other physics."""
        return (self.field_name,)

    def build(self) -> None:
        """Build the forms, on the placeholders of the other members (see the module docstring)."""
        from dolfinx import fem

        forms = self.formulation.stationary(self.context, self.setup)
        self.forms = forms
        self.u = fem.Function(forms.space, name=forms.field_name)
        self.previous = fem.Function(forms.space)
        self.iterate = fem.Function(forms.space)
        self.periodic = periodic_space(self.context.model, self.context, self.setup, forms)
        self.unknown = self.u
        if self.periodic is not None:
            self.unknown = fem.Function(self.periodic.space, name=forms.field_name)
            self.context.notes.extend(self.periodic.notes)
        self.terms = self.formulation.nonlinear(self.context, self.setup, self.u)
        refuse_nonlocal(
            self.formulation, self.context, self.setup, self.u, "in a coupled group (ADR 0018)"
        )
        if self.dynamic:
            self.mass = self.formulation.mass(self.context, self.setup, forms.space)
            assert isinstance(self.step, Transient)
            damping = self.setup.damping
            self.inertia = _Inertia(
                forms.space,
                self.step.spectral_radius,
                (0.0, 0.0) if damping is None else damping.coefficients,
                viscous_form(self.formulation, self.context, self.setup, forms.space),
            )
            if self.terms is not None:
                self._keep_energy(self.inertia)
        elif not self.quasi_static:
            storage_of = getattr(self.formulation, "storage", None)
            if storage_of is not None:
                self.storage = storage_of(self.context, self.setup, self.u)
            if self.storage is None:
                self.mass = self.formulation.mass(self.context, self.setup, forms.space)

    def _keep_energy(self, inertia: _Inertia) -> None:
        """Ask for the energy of the nonlinear terms and the internal force that conserves it."""
        energy_of = getattr(self.formulation, "stored_energy", None)
        if energy_of is not None:
            inertia.energy = energy_of(self.context, self.setup, self.u)
        gradient_of = getattr(self.formulation, "discrete_gradient", None)
        if gradient_of is not None and inertia.spectral_radius == 1:
            inertia.gradient = gradient_of(self.context, self.setup, self.u, self.previous)

    def replace(self, mapping: Mapping[Any, Any]) -> None:
        """Replace the placeholders by the members' functions in every form built."""
        import ufl

        assert self.forms is not None
        self.forms.a = ufl.replace(self.forms.a, dict(mapping))
        self.forms.L = ufl.replace(self.forms.L, dict(mapping))
        if self.terms is not None:
            self.terms.form = ufl.replace(self.terms.form, dict(mapping))
            if self.terms.loads is not None:
                self.terms.loads = ufl.replace(self.terms.loads, dict(mapping))
        if self.mass is not None:
            self.mass = ufl.replace(self.mass, dict(mapping))
        if self.inertia is not None:
            for name in ("viscous", "energy", "gradient"):
                form = getattr(self.inertia, name)
                if form is not None:
                    setattr(self.inertia, name, ufl.replace(form, dict(mapping)))
        if self.storage is not None:
            self.storage = ufl.replace(self.storage, dict(mapping))

    @property
    def solved_functions(self) -> list[Any]:
        """The functions it is solved in."""
        return [function for function, _, _ in self.levels]

    @property
    def prescribed(self) -> list[tuple[Any, Sequence[Any]]]:
        """Each function it is solved in, with its Dirichlet conditions."""
        assert self.forms is not None
        return [(self.u, self.forms.bcs)]

    @property
    def levels(self) -> list[tuple[Any, Any, Any]]:
        """Each function solved with those of its two old levels."""
        return [(self.u, self.previous, self.older)]

    # What a monolithic group with a physics of several fields asks of its members
    # (:mod:`~omphys.infrastructure.fenicsx.fields_block`).

    evolving: Sequence[int] = (0,)
    """Which of the functions solved are judged: all but those of algebraic fields."""
    constant: int | None = None
    """Which of them the equations give up to a constant, if any."""
    constant_parts: Sequence[Any] = ()
    """The parts of that field with a constant of their own; empty for one constant."""

    @property
    def rows(self) -> list[Any]:
        """The residual of each function solved."""
        return [self.residual]

    def warm_up(self) -> None:
        """Improve the start of the first solve; nothing for one field."""

    def keep(self) -> None:
        """Keep the present solution, for :meth:`change`."""
        self.iterate.x.array[:] = self.u.x.array

    def settle(self) -> None:
        """Set the level of a field known up to a constant; nothing for one field."""

    follows: Callable[[], None] | None = None
    """Called before every residual evaluation: what the rows hold that follows the others."""

    def row_error(self, norm: float, rows: Callable[[], tuple[Any, Any]]) -> float:
        """Residual of the rows, for :meth:`judged`; ``norm`` is theirs in the group's system.

        ``rows`` gives their values, and the size of what each adds of the others' fields.
        """
        del rows
        return norm

    def at_rest(self) -> bool:
        """Whether the rows are at round-off, so that a change of the field is noise."""
        return False

    def line_search_scale(self, start: float) -> float:
        """Size the rows are divided by; ``start`` is the residual at the start."""
        return start

    def keep_older(self) -> None:
        """Keep two old levels from here on (after :meth:`build`)."""
        from dolfinx import fem

        self.older = fem.Function(self.previous.function_space)

    def begin(self, reach: float | None) -> None:
        """Make the solution the old level of a step about to be solved.

        With ``reach``, the step over the last one, the level before is kept too, and the solve
        starts from the line through both (from the last one if ``reach`` is 0).
        """
        for solution, last, before in self.levels:
            if reach is not None:
                before.x.array[:] = last.x.array
            last.x.array[:] = solution.x.array
            if reach:
                solution.x.array[:] += reach * (last.x.array - before.x.array)

    def values(self) -> list[Any]:
        """Copy of the values of every function solved, ghosts included."""
        return [function.x.array.copy() for function, _, _ in self.levels]

    def restore(self, values: Sequence[Any]) -> None:
        """Put values of :meth:`values` back."""
        for (function, _, _), array in zip(self.levels, values, strict=True):
            function.x.array[:] = array

    def further_records(self, directory: Path, points: ProbePoints | None) -> list[FieldRecord]:
        """Files, probes and aggregates of the fields after the first; none for one field."""
        del directory, points
        return []

    def further_states(self) -> dict[str, Any]:
        """Solutions of the fields after the first, by their key in the solved states."""
        return {}

    def field_spaces(self) -> dict[str, Any]:
        """Space of each field; of a field broken on contact interfaces, that of one group."""
        assert self.forms is not None
        return {self.field_name: self.forms.space}

    def written_parts(self) -> list[tuple[int | None, RolePart]]:
        """Return what a coupling writing into the physics sees, with the row its terms go to.

        One part, and no row to choose (``None``); one per continuity group for a field
        broken on contact interfaces (:class:`~.broken_member.BrokenMember`).
        """
        import ufl

        assert self.forms is not None
        space = self.forms.space
        return [(None, RolePart(self.label, self.context, self.u, ufl.TestFunction(space), space))]

    def add_coupling(self, form: Any, row: int | None) -> None:
        """Add a coupling term to the residual (``row`` as :meth:`written_parts` gave it)."""
        del row
        self.couplings.append(form)

    @property
    def dofs(self) -> int:
        """Unknowns of the member, over the processes."""
        dofmap = self.u.function_space.dofmap
        return int(dofmap.index_map.size_global * dofmap.index_map_bs)

    def output(self, directory: Path) -> FieldOutput | BrokenFieldOutput:
        """Files of the field."""
        return FieldOutput(
            directory,
            self.stem,
            self.u.function_space,
            self.field_name,
            self.context.model.output.formats,
        )

    @property
    def written(self) -> Any:
        """What :meth:`output` writes: the field."""
        return self.shown

    def level_blocks(self) -> list[Block]:
        """Return the equations whose field needs its value fixed (:mod:`.level_support`)."""
        assert self.forms is not None
        return [Block(self.residual, self.u, self.forms.space, self.forms.bcs)]

    def compile(
        self,
        old: Mapping[Any, Any],
        rate: Any,
        old_time: Any,
        theta: Any,
        options: Mapping[str, Any],
        elimination: StateElimination | None = None,
        bdf2: _Bdf2 | None = None,
    ) -> None:
        """Build the residual of the step (see the module docstring) and its Newton solver.

        ``old`` maps every member's function to its old level; ``theta`` is a
        constant for Crank-Nicolson, ``None`` for backward Euler (no old level) and ``bdf2``.
        """
        import ufl

        assert self.forms is not None
        spatial = ufl.action(self.forms.a, self.u) - self.forms.L
        if self.terms is not None:
            spatial = spatial + self.terms.form
        for term in self.couplings:
            spatial = spatial + term
        self.spatial = spatial
        if self.quasi_static:
            residual = spatial
        elif self.inertia is not None:
            to_old = {**old, self.context.time: old_time}
            nonlinear = None if self.terms is None else self.terms.form
            residual = self.inertia.residual(
                self.mass, self.forms.a, self.u, spatial, to_old, nonlinear
            )
            stored = [] if self.inertia.nonlinear else self.stored
            loads = self.working(stored)
            self.inertia.balance(
                self.forms.a,
                self.u,
                self.previous,
                loads,
                [ufl.action(t, self.u) for t in stored] + (self.zero_energies if stored else []),
                to_old,
                self.context.entity_maps or None,
                None if self.terms is None else self.terms.loads,
            )
            mixed = self.inertia.mixed
            self.inertia.reactions = ReactionWork(
                residual,
                self.forms.space,
                self.forms.bcs if mixed is None else mixed.conditions(self.forms.bcs),
                self.periodic,
                self.context.entity_maps or None,
            )
        else:
            to_old = {**old, self.context.time: old_time}
            if bdf2 is not None:
                new, last, before = bdf2.weights
                if self.storage is not None:
                    stored = [
                        self.storage,
                        *(ufl.replace(self.storage, dict(m)) for m in (old, bdf2.older)),
                    ]
                else:
                    stored = [
                        ufl.action(self.mass, u) for u in (self.u, self.previous, self.older)
                    ]
                change = rate * (new * stored[0] - last * stored[1] + before * stored[2])
            elif self.storage is not None:
                change = rate * (self.storage - ufl.replace(self.storage, dict(old)))
            else:
                change = rate * (
                    ufl.action(self.mass, self.u) - ufl.action(self.mass, self.previous)
                )
            if theta is None:
                residual = change + spatial
            else:
                residual = change + theta * spatial + (1 - theta) * ufl.replace(spatial, to_old)
        if elimination is not None:  # a storage that reads an eliminated state variable
            residual = elimination.replace(residual)
        self.residual = residual
        if self.periodic is not None:  # the same equations, for the constrained unknown
            residual = ufl.replace(residual, {self.u: self.unknown})
        self.newton = NewtonSolver(
            residual,
            self.unknown,
            self.forms.bcs,
            options,
            f"omphys_{self.stem}_",
            self.context.entity_maps,
            preconditioner=near_nullspace(
                self.formulation,
                self.context,
                self.setup,
                self.unknown.function_space,
                options,
            ),
            constraint=self.periodic,
            pointwise=_pointwise(elimination, None if self.periodic is None else self.u),
            match_quadrature=self.context.axisymmetric,
        )
        self.affine = keep_affine(self.newton)
        self._diff = None
        self._size = None

    def working(self, stored: Sequence[Any]) -> list[Any]:
        """Return the residual's terms that do work: the loads and the couplings not stored."""
        assert self.forms is not None
        coupled = [t for t in self.couplings if not any(t is s for s in stored)]
        return [-self.forms.L, *coupled]

    def start_motion(self, options: Mapping[str, Any]) -> None:
        """Find the initial acceleration of a member with inertia (:meth:`_Inertia.start`)."""
        assert self.forms is not None and self.inertia is not None
        self.inertia.start(
            self.forms.bcs,
            options,
            f"omphys_{self.stem}_initial_",
            self.context.entity_maps or None,
            self.periodic,
        )

    def measured(self, values: Any) -> Any:
        """Return the values of the field this process owns, of an array of the member's."""
        dofmap = self.u.function_space.dofmap
        return values[: dofmap.index_map.size_local * dofmap.index_map_bs]

    def over_time(self, estimator: Estimator, start: float) -> TimeEstimate:
        """Begin the estimate of the error of the mesh in a transient step (ADR 0071)."""
        import ufl

        content = self.storage
        if self.quasi_static:
            content = None
        elif content is None:
            content = ufl.action(self.mass, self.u)
        return estimator.over_time(
            self.context, self.forms, self.spatial, content, self.setup, self.u, start
        )

    def supports(self, motions: RigidMotions | None) -> SupportCheck | None:
        """Return the check that the supports stop some motions (:mod:`.supports`).

        What the couplings write into the member counts where it depends on its own field.
        """
        import ufl

        assert self.forms is not None
        terms = [
            ufl.derivative(term, self.u)
            for term in self.couplings
            if self.terms is None and self.u in term.coefficients()
        ]
        return supports_of_one(self.context, motions, self.forms, self.periodic, terms)

    def start(self, previous: Any, previous_velocity: Any = None) -> None:
        """Fill the unknown with the start of the step (see ``backend._set_start``).

        A member solved with inertia starts at rest unless given (ADR 0028); its
        velocity is the previous dynamic step's, else its initial rate, else zero.

        A member integrated in time with the θ scheme keeps its start as given,
        without the Dirichlet values of the first instant, as in a step of one
        physics (``backend.integrate``): the start is the old level of the first
        step, and an electroquasistatic potential switched on at the first instant
        must start uncharged (ADR 0044). The first step puts the values in.
        """
        from omphys.infrastructure.fenicsx.backend import _set_start, set_rate

        guess: float | None = None
        if self.quasi_static or self.dynamic:
            guess = self.terms.guess if self.terms is not None else 0.0
        _set_start(self.u, self.context, previous, guess, self.start_view())
        self.u.x.scatter_forward()
        if self.quasi_static or self.dynamic:
            self.fix()
        if self.inertia is not None:
            velocity = self.inertia.velocity
            if previous is not None and previous_velocity is not None:
                carry(previous_velocity, velocity)
            elif previous is None:
                set_rate(velocity, self.context, self.start_view() or FieldView.whole(self.u))
            velocity.x.scatter_forward()

    def fix(self) -> None:
        """Put the Dirichlet values (at the current time) into the unknown."""
        assert self.forms is not None
        self.context.refresh_conditions(start=True)
        self.impose()

    def impose(self) -> None:
        """Put the Dirichlet values as they are into the unknown."""
        assert self.forms is not None
        for bc in self.forms.bcs:
            bc.set(self.u.x.array)
        self.u.x.scatter_forward()
        self.tie()

    def tie(self) -> None:
        """Set the dependent values of a periodic condition from those they follow (ADR 0052).

        With the present Dirichlet values; nothing without such a condition. Collective.
        """
        if self.periodic is None:
            return
        copy_owned(self.unknown, self.u)
        self.periodic.refresh()
        self.periodic.complete(self.unknown)
        copy_owned(self.u, self.unknown)

    def solve(self, relaxation: float) -> None:
        """Solve the member from its current value, the others frozen; relax the result."""
        assert self.newton is not None
        self.keep()
        if self.context.refresh_conditions():
            self.impose()
        if self.periodic is None:
            self.newton.solve()
        else:
            copy_owned(self.unknown, self.u)
            self.newton.solve()
            copy_owned(self.u, self.unknown)
        if relaxation != 1.0:
            self.u.x.array[:] = relaxation * self.u.x.array + (1 - relaxation) * (
                self.iterate.x.array
            )
            self.u.x.scatter_forward()
            self.tie()

    def accept(self) -> None:
        """Check what only the final fields of the others can tell; nothing for one field."""

    def rest_if_undriven(self) -> bool:
        """Set the field to zero if nothing drives it; say if so.

        Zero is then its solution, whatever its present values are. Its residual at zero, with the
        other fields as they are, is exactly zero: no source, no prescribed value, nothing of the
        last instant nor of the other fields. And its equations are linear there, so there is no
        other solution: their load (:func:`linearised_zero_norms`) is round-off of their terms.
        However small, a field that something drives has a residual at zero, and is solved and
        judged as any other.
        """
        if not self.residual_norm(linearised=True) <= self.round_off():
            return False
        saved = self.u.x.array.copy()
        self.rest()
        if self.residual_norm() == 0.0:
            return True
        self.u.x.array[:] = saved
        return False

    def rest(self) -> None:
        """Set the field to zero."""
        self.u.x.array[:] = 0.0
        self.tie()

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
        if diff <= LEAST_NORM**2:
            return 0.0
        return math.sqrt(diff) / max(math.sqrt(max(size, 0.0)), _TINY)

    def judged(self, scale: float, floor: float) -> tuple[float, float]:
        """Scale and floor of the member's residual in the segregated loop, after a sweep.

        Those of the group: ``scale`` is the residual at zero fields, ``floor`` the step's
        absolute tolerance.
        """
        return scale, floor

    def round_off(self) -> float:
        """Residual that is round-off of the terms in the member's own field, at its present."""
        from dolfinx.fem.petsc import assign

        assert self.newton is not None
        problem = self.newton.problem
        saved = self.u.x.array.copy()
        if self.periodic is not None:
            self.periodic.refresh()
            copy_owned(self.unknown, self.u)
        try:
            assign(self.unknown, problem.x)
            return round_off_norms(problem, problem.x, [problem.x.getLocalSize()])[0]
        finally:
            self.u.x.array[:] = saved

    def is_round_off(self, norm: float) -> bool:
        """Whether a residual ``norm`` at the present fields may be round-off of the residual.

        Not of the terms of the Jacobian, as in :meth:`round_off`: those may be huge where the
        residual is not evaluated (:meth:`~.nonlinear.NewtonSolver.left_unsolved`).
        """
        from dolfinx.fem.petsc import assign

        assert self.newton is not None
        saved = self.u.x.array.copy()
        if self.periodic is not None:
            self.periodic.refresh()
            copy_owned(self.unknown, self.u)
        try:
            assign(self.unknown, self.newton.problem.x)
            return not norm > NO_ROUND_OFF * self.newton.change_of_free_values()[0]
        finally:
            self.u.x.array[:] = saved

    def residual_norm(self, at_zero: bool = False, linearised: bool = False) -> float:
        """Norm of the residual (Dirichlet rows ``u - g``) at the current fields, or at u = 0.

        ``linearised``: at u = 0, of the residual linearised at the current fields
        (:func:`linearised_zero_norms`). Global, so equal on every process. The unknown is
        left as it was. With a periodic condition it is the residual of the constrained
        equations, whose evaluation sets the dependent values from those they follow.
        """
        from dolfinx.fem.petsc import assign

        assert self.newton is not None
        self.context.refresh_conditions(start=True)
        problem = self.newton.problem
        saved = self.u.x.array.copy()
        if self.periodic is not None:
            self.periodic.refresh()
            copy_owned(self.unknown, self.u)
        x = problem.x
        residual = x.duplicate()
        try:
            assign(self.unknown, x)
            if linearised:
                slaves = () if self.periodic is None else self.periodic.mpc.slaves
                return linearised_zero_norms(problem, x, [x.getLocalSize()], slaves)[0]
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
    :math:`C = a_M M + b_K K`, the formulation's own ``viscous`` term and Newmark's updates,
    so that
    :math:`a_{n+1} = c_0 (u - u_n) - c_1 v_n - c_2 a_n` and :math:`v_{n+1}` are
    affine in :math:`u` (as in :class:`~.transient.GeneralizedAlphaStepper`,
    whose loads are taken at :math:`t_{n+1-\alpha_f}` instead: both are second
    order). A member with nonlinear terms is balanced as by
    :class:`~.transient.NewtonAlphaStepper`, by the generalized midpoint rule: :math:`R` once, with
    every field and the time at :math:`(1 - \alpha_f) (\cdot)_{n+1} + \alpha_f (\cdot)_n`, and,
    with :math:`\rho_\infty = 1`, the ``gradient`` of the formulation in place of its own
    nonlinear terms. The known parts live in two functions, refreshed by :meth:`prepare`.
    In a ``mixed`` space (ADR 0037) the constraint is taken at :math:`t_{n+1}`
    (:class:`~.mixed.MixedSteps`).
    """

    def __init__(
        self,
        space: Any,
        spectral_radius: float,
        rayleigh: tuple[float, float],
        viscous: Any = None,
    ) -> None:
        """Create the velocity, acceleration and the known parts of the step."""
        from dolfinx import default_scalar_type, fem

        self.spectral_radius = spectral_radius
        self.alpha_m, self.alpha_f, self.beta, self.gamma = alpha_parameters(spectral_radius)
        self.rayleigh = (float(rayleigh[0]), float(rayleigh[1]))
        self.viscous = viscous
        self.mixed: MixedSteps | None = None
        self.unknown: Any = None
        self.energy: Any = None
        """Energy ``E(u)`` of the nonlinear terms (:class:`~.context.StoredEnergy`), if given."""
        self.gradient: Any = None
        """Their force over a step that conserves it (:class:`~.context.DiscreteGradient`)."""
        self.nonlinear = False
        self.tangent: Any = None
        """Their derivative at ``u = 0``, for the stiffness-proportional damping."""
        self.internal_work = 0.0
        """Work of the nonlinear terms since the start, where no ``energy`` is given."""
        self._internal: list[tuple[float, Any]] = []
        self._force: Any = None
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
        self.increment: Any = None
        self.mean: Any = None
        self.mid_velocity: Any = None
        self.work = 0.0
        """Work of the loads, the couplings and the reactions of moving prescribed values since
        the start, in J (J/m in plane 2D)."""
        self.reactions: Any = None
        """That of the reactions (:class:`~.transient.ReactionWork`), from :meth:`compile`."""
        self.dissipated = 0.0
        """Energy taken out by the damping since the start, in J (J/m in plane 2D)."""
        self._work: list[tuple[float, Any]] = []
        self._dissipation: list[tuple[float, Any]] = []
        self._kinetic: list[tuple[float, Any]] = []
        self._strain: list[tuple[float, Any]] = []
        self._comm: Any = None

    def _damped(self, stiffness: Any) -> list[tuple[float, Any]]:
        """Return the damping forms with their coefficients, without those that are zero."""
        if self.tangent is not None:
            stiffness = stiffness + self.tangent
        pairs = [(self.rayleigh[0], self.mass), (self.rayleigh[1], stiffness), (1.0, self.viscous)]
        return [(c, form) for c, form in pairs if c and form is not None]

    def residual(
        self,
        mass: Any,
        stiffness: Any,
        u: Any,
        spatial: Any,
        to_old: Mapping[Any, Any],
        nonlinear: Any = None,
    ) -> Any:
        """Return the UFL residual of a step, for the unknown ``u`` (see the class docstring).

        ``spatial`` includes the member's own ``nonlinear`` terms.
        """
        import ufl
        from dolfinx import fem

        self.mass = mass
        self.unknown = u
        a_f = self.alpha_f
        if nonlinear is not None:
            self.nonlinear = True
            if self.rayleigh[1]:
                space = self.velocity.function_space
                tangent = ufl.derivative(nonlinear, u, ufl.TrialFunction(space))
                self.tangent = ufl.replace(tangent, {u: fem.Function(space)})
        residual = self.mass_weight * ufl.action(mass, u) + ufl.action(mass, self.on_mass)
        damping = None
        for coefficient, form in self._damped(stiffness):
            residual += coefficient * (
                self.velocity_weight * ufl.action(form, u) + ufl.action(form, self.on_damping)
            )
            term = coefficient * ufl.action(form, self.velocity)
            damping = term if damping is None else damping + term
        if nonlinear is not None:
            middle = self._middle(to_old)
            force = ufl.replace(nonlinear, middle)
            residual += ufl.replace(spatial - nonlinear, middle)
            if self.gradient is not None:  # it holds both levels of ``u``
                others = {now: mean for now, mean in middle.items() if now is not u}
                force = ufl.replace(self.gradient, others)
            residual += force
            self._force = force
        else:
            residual += (1 - a_f) * spatial
        if a_f and nonlinear is None:
            residual += a_f * ufl.replace(spatial, dict(to_old))
        if self.mixed is not None:
            residual = self.mixed.split(residual, (1 - a_f) * spatial)
        self.forms = (mass, -spatial if damping is None else -spatial - damping)
        return residual

    def _middle(self, to_old: Mapping[Any, Any]) -> dict[Any, Any]:
        """Map each function and the time to its value where a step is balanced."""
        a_f = self.alpha_f
        return {now: (1 - a_f) * now + a_f * then for now, then in to_old.items()}

    def start(
        self,
        bcs: Sequence[Any],
        options: Mapping[str, Any],
        prefix: str,
        maps: Any,
        periodic: PeriodicSpace | None = None,
    ) -> None:
        """Solve ``M a0 = -R(u0, t0) - C v0`` (zero where the displacement is prescribed).

        With a ``periodic`` condition (ADR 0052) on the constrained space, as
        :class:`~.transient.GeneralizedAlphaStepper` does.
        """
        from dolfinx import fem
        from dolfinx.fem.petsc import assemble_matrix, assemble_vector, create_vector
        from petsc4py import PETSc

        assert self.forms is not None
        mass, start = self.forms
        if self.mixed is not None:
            functions = (self.unknown, self.velocity, self.acceleration)
            self.mixed.start(mass, start, *functions, bcs, options, prefix, self.beta, maps)
            return
        space = self.acceleration.function_space
        mass_form = fem.form(mass, entity_maps=maps)
        load = fem.form(clocks.settled(start), entity_maps=maps)
        constrained = None if periodic is None else ConstrainedAssembly(periodic)
        if constrained is None:
            matrix = assemble_matrix(mass_form, bcs=list(bcs))
            matrix.assemble()
            vector = create_vector(space)
            with vector.localForm() as local:
                local.set(0.0)
            assemble_vector(vector, load)
        else:
            matrix = constrained.assemble_matrix(mass_form, list(bcs))
            vector = constrained.create_vector()
            constrained.assemble_vector(vector, load)
        solution = vector.duplicate()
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
        prepare_linear_solver(solver)
        try:
            solver.solve(vector, solution)
            if solver.getConvergedReason() < 0:
                msg = "the initial acceleration did not converge"
                raise SimulationError(msg)
            if constrained is not None:
                constrained.assign(solution, self.acceleration, offset=False)
                return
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

    def balance(
        self,
        stiffness: Any,
        u: Any,
        previous: Any,
        loads: Sequence[Any],
        stored: Sequence[Any],
        to_old: Mapping[Any, Any],
        maps: Any,
        follower: Any = None,
    ) -> None:
        r"""Compile the energies and the work of a step (ADR 0028, energy balance).

        With :math:`R(u) = K u + g(t) - F(t)`, :math:`F` the loads (``loads`` is
        :math:`g_l - F`, the terms of couplings without a zero-field energy
        counted as loads) and :math:`E_s(u) = g_s(u) + c` the energy of the
        other coupling terms (``stored``, :class:`~.coupling.CouplingEnergy`), the
        stored energy is :math:`S = \tfrac12 u^T K u + E_s(u)` and a step adds the
        work

        .. math::

            W = -\Delta u \cdot \bigl((1 - \alpha_f)\, \ell_{n+1} + \alpha_f \ell_n\bigr)
                + E_s(\text{fields}_{n+1}, \bar u) - E_s(\text{fields}_n, \bar u),
            \qquad \bar u = \tfrac12 (u_n + u_{n+1}),

        the second part being the work of a coupling that changes in time (the
        heating of a thermal strain). With :math:`\rho_\infty = 1` the balance
        :math:`\Delta(\text{kinetic} + S) + D = W` (:math:`D` the Rayleigh
        dissipation :math:`\Delta u \cdot C v_{n+1-\alpha_f}`) is exact for
        each step, whatever the time dependence of the loads and couplings.

        With nonlinear terms every coupling counts as a load, taken where the step is
        balanced, and the stored energy is :math:`\tfrac12 u^T K u` plus ``energy``, or plus
        the work of those terms where the formulation gives none; ``follower``, the part of
        them that is a load, counts with the loads.
        """
        import ufl
        from dolfinx import fem

        space = u.function_space
        self.increment = fem.Function(space)  # u_{n+1} - u_n
        self.mean = fem.Function(space)  # (u_n + u_{n+1}) / 2
        self.mid_velocity = fem.Function(space)  # v_{n+1-alpha_f}
        a_f = self.alpha_f
        if self.mixed is not None:  # the constraint does no work
            loads = [self.mixed.field_rows(load) for load in loads]
            self._force = None if self._force is None else self.mixed.field_rows(self._force)
        terms: list[tuple[float, Any]] = []  # (weight, form) of a step's work
        if self.nonlinear:
            middle_of = self._middle(to_old)
            every = [*loads, *(() if follower is None else (follower,))]
            terms = [(-1.0, ufl.action(ufl.replace(f, middle_of), self.increment)) for f in every]
            loads = ()
        for load in loads:
            work = ufl.action(load, self.increment)
            terms.append((-(1 - a_f), work))
            if a_f:
                terms.append((-a_f, ufl.replace(work, dict(to_old))))
        for energy in stored:
            middle = ufl.replace(energy, {u: self.mean})
            terms += [(1.0, middle), (-1.0, ufl.replace(middle, dict(to_old)))]
        dissipation = [
            (coefficient, ufl.action(ufl.action(form, self.mid_velocity), self.increment))
            for coefficient, form in self._damped(stiffness)
        ]

        def compiled(pairs: Sequence[tuple[float, Any]]) -> list[tuple[float, Any]]:
            return [(w, fem.form(clocks.settled(f), entity_maps=maps)) for w, f in pairs]

        assert self.mass is not None
        self._work = compiled(terms)
        self._dissipation = compiled(dissipation)
        self._kinetic = compiled(
            [(0.5, ufl.action(ufl.action(self.mass, self.velocity), self.velocity))]
        )
        self._strain = compiled(
            [(0.5, ufl.action(ufl.action(stiffness, u), u)), *((1.0, e) for e in stored)]
        )
        if self.energy is not None:
            self._strain += compiled([(1.0, self.energy)])
        elif self.nonlinear:
            force = [(1.0, ufl.action(self._force, self.increment))]
            if follower is not None:
                force.append((-1.0, ufl.action(ufl.replace(follower, middle_of), self.increment)))
            self._internal = compiled(force)
        self._comm = space.mesh.comm

    def _total(self, pairs: Sequence[tuple[float, Any]]) -> float:
        """Weighted sum of assembled scalar forms, over every process."""
        from dolfinx import fem
        from mpi4py import MPI

        local = sum(w * float(fem.assemble_scalar(f)) for w, f in pairs)
        return float(self._comm.allreduce(local, op=MPI.SUM))

    def finish(self, previous: Any, u: Any, dt: float) -> None:
        """Update the acceleration, velocity, work and dissipation once the step is solved.

        ``dt`` in s; the fields of the other members are at the new level,
        their ``previous`` at the old one (see :meth:`balance`).
        """
        a_f, beta, gamma = self.alpha_f, self.beta, self.gamma
        v0, a0 = self.old_velocity, self.old_acceleration
        c0, c1, c2 = 1 / (beta * dt**2), 1 / (beta * dt), 1 / (2 * beta) - 1
        a = self.acceleration.x.array
        a[:] = c0 * (u.x.array - previous.x.array) - c1 * v0 - c2 * a0
        v = self.velocity.x.array
        v[:] = v0 + dt * ((1 - gamma) * a0 + gamma * a)
        if self.mixed is not None:
            self.mixed.clear(self.acceleration, self.velocity)
        self.increment.x.array[:] = u.x.array - previous.x.array
        self.mean.x.array[:] = 0.5 * (u.x.array + previous.x.array)
        self.mid_velocity.x.array[:] = (1 - a_f) * v + a_f * v0
        self.work += self._total(self._work) + self.reactions.add(self.increment)
        if self._internal:
            self.internal_work += self._total(self._internal)
        if self._dissipation:
            self.dissipated += self._total(self._dissipation)

    def energies(self) -> tuple[float, float]:
        """Kinetic ``1/2 v.M v`` and stored energies, in J (J/m in plane 2D), on every process.

        The stored energy is ``1/2 u.K u`` plus the energy of the coupling terms
        that give one (see :meth:`balance`): with a thermal strain, the elastic
        energy of the strain left after the thermal one.
        """
        return self._total(self._kinetic), self._total(self._strain) + self.internal_work

    @property
    def totals(self) -> tuple[float, float, float, float]:
        """The running works (all, prescribed), dissipation and internal work.

        To put back after a rejected step.
        """
        return self.work, self.reactions.work, self.dissipated, self.internal_work

    @totals.setter
    def totals(self, values: tuple[float, float, float, float]) -> None:
        self.work, self.reactions.work, self.dissipated, self.internal_work = values

    @property
    def motion(self) -> tuple[Any, Any, tuple[float, float, float, float]]:
        """Copies of the velocity and the acceleration, and :attr:`totals`: what a step changes."""
        return self.velocity.x.array.copy(), self.acceleration.x.array.copy(), self.totals

    @motion.setter
    def motion(self, values: tuple[Any, Any, tuple[float, float, float, float]]) -> None:
        self.velocity.x.array[:], self.acceleration.x.array[:], self.totals = values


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

    def __init__(
        self,
        members: Sequence[_Member],
        options: Mapping[str, Any],
        solver: SolverSettings,
        elimination: StateElimination | None = None,
    ) -> None:
        """Compile the block residual and its Jacobian (every block derived by UFL).

        With ``solver.linear_solver`` fieldsplit or iterative, the linear systems are solved
        by flexible GMRES with a field split, one block per member
        (:mod:`~omphys.infrastructure.fenicsx.fieldsplit`), each on its own scale. One
        multigrid over all the rows, which ``iterative`` was, mixes the fields on its coarse
        levels: a field of zeros got a part of the others', too large for its own equations.
        """
        self.members = list(members)
        self._fixed: list[Any] | None = None  # the prescribed values of each member, by place
        bcs = []
        for member in self.members:
            assert member.forms is not None
            bcs.extend(member.forms.bcs)
        stems = "_".join(m.stem for m in self.members)
        self.spaces = [m.u.function_space for m in self.members]
        settings = block_options(options)
        self.split: FieldSplit | None = None
        if solver.linear_solver is not LinearSolver.DIRECT:
            self.split = FieldSplit(
                solver.split, [m.label for m in self.members], self.spaces, self._prescribed()
            )
            settings = self.split.options(settings)
        self.newton = NewtonSolver(
            [m.residual for m in self.members],
            [m.u for m in self.members],
            bcs,
            settings,
            f"omphys_{stems}_monolithic_",
            self.members[0].context.entity_maps,
            preconditioner=self.split,
            pointwise=_pointwise(elimination),
            match_quadrature=self.members[0].context.axisymmetric,
        )

    @property
    def labels(self) -> str:
        """The members' labels, for messages."""
        return ", ".join(m.label for m in self.members)

    def _prescribed(self) -> list[Any]:
        """Return the prescribed values of each member, by their places on this process."""
        if self._fixed is None:
            self._fixed = [
                prescribed(m.forms.bcs, _owned(m.u)) if m.forms is not None else []
                for m in self.members
            ]
        return self._fixed

    def row_norms(self, at_zero: bool = False, linearised: bool = False) -> list[float]:
        """Norm of each row (member) of the residual at the current fields, or at zero.

        ``linearised``: of each row linearised at the current fields, with its own field at
        zero (:func:`linearised_zero_norms`). Global, so equal on every process. The unknowns
        are left as they were.
        """
        from dolfinx.fem.petsc import assign

        problem = self.newton.problem
        unknowns = [m.u for m in self.members]
        saved = [u.x.array.copy() for u in unknowns]
        x = problem.x
        residual = x.duplicate()
        try:
            assign(unknowns, x)
            if linearised:
                return linearised_zero_norms(problem, x, [_owned(u) for u in unknowns])
            if at_zero:
                x.set(0.0)
            problem.solver.computeFunction(x, residual)
            return block_norms(residual, self.spaces)
        finally:
            residual.destroy()
            for u, values in zip(unknowns, saved, strict=True):
                u.x.array[:] = values

    def round_off(self) -> list[float]:
        """Residual of each row that is round-off of its terms, at the current fields."""
        from dolfinx.fem.petsc import assign

        problem = self.newton.problem
        unknowns = [m.u for m in self.members]
        saved = [u.x.array.copy() for u in unknowns]
        try:
            assign(unknowns, problem.x)
            return round_off_norms(problem, problem.x, [_owned(u) for u in unknowns])
        finally:
            for u, values in zip(unknowns, saved, strict=True):
                u.x.array[:] = values

    def _rest_undriven(self, zero: Sequence[float]) -> None:
        """Set the fields that nothing drives to zero, as :meth:`_Member.rest_if_undriven`.

        The linear solver leaves in them the round-off of the whole system, which is that of the
        other fields, and no scale of their own equations allows it. ``zero`` holds the residuals
        at zero fields; only a row without one is looked at.
        """
        lacking = [i for i, value in enumerate(zero) if value == 0.0]
        if not lacking:
            return
        now = self.row_norms()
        lacking = [i for i in lacking if now[i] > 0.0]
        if not lacking:
            return
        loads, noise = self.row_norms(linearised=True), self.round_off()
        for i in lacking:
            if not loads[i] <= noise[i]:
                continue
            member = self.members[i]
            saved = member.u.x.array.copy()
            member.rest()
            if self.row_norms()[i] != 0.0:
                member.u.x.array[:] = saved

    def balances(self, rtol: float) -> list[RowBalance]:
        """Measure each member's equations of its free values, at the current fields.

        After two iterations or more the last matrix is that of a state solved once already,
        good enough for the size of a load; that of the start may be of any size.
        """
        from dolfinx.fem.petsc import assign

        problem = self.newton.problem
        unknowns = [m.u for m in self.members]
        sizes = [_owned(u) for u in unknowns]
        fixed = self._prescribed()
        saved = [u.x.array.copy() for u in unknowns]
        try:
            assign(unknowns, problem.x)
            recent = problem.solver.getIterationNumber() > 1
            return row_balances(problem, problem.x, sizes, fixed, rtol, recent)
        finally:
            for u, values in zip(unknowns, saved, strict=True):
                u.x.array[:] = values

    def _owned_values(self) -> list[Any]:
        """Copy this process' values of each member's field."""
        return [m.u.x.array[: _owned(m.u)].copy() for m in self.members]

    def _moved(self, before: Sequence[Any]) -> list[float]:
        """Relative change of each member's values since ``before``, on every process."""
        import numpy as np
        from mpi4py import MPI

        now = self._owned_values()
        squares = np.array(
            [[np.dot(b - a, b - a), np.dot(b, b)] for a, b in zip(before, now, strict=True)]
        )
        total = self.members[0].context.mesh.comm.allreduce(squares, op=MPI.SUM)
        return [math.sqrt(d / n) if n > 0 else float(d > 0) for d, n in total.tolist()]

    def _finish(self, rtol: float, atol: float) -> int:
        """Solve on until the equations of every member meet the tolerance; return the iterations.

        The scales of :meth:`solve` have the prescribed values in them, in the unit of the
        field. Equations far smaller than those, such as the ones of a potential in an insulator,
        meet them unsolved when Newton's method stops by the rows of another physics. Here each
        member's equations of its free values are judged alone, by what drives them
        (:func:`row_balances`). The runs are those of the retries of :meth:`solve`, from a state
        that it has accepted. They go on while they help, and end when no field moves any more:
        the residual left is then round-off that its terms do not show. If a field still moves
        and its equations do not get there, a warning says so.
        """
        iterations = 0
        last = math.inf
        runs = 0
        moved = [math.inf] * len(self.members)
        stuck = False
        while True:
            left = [
                0.0
                if b.residual <= max(atol, b.round_off) or b.load <= b.round_off
                # nothing drives the field: solve has judged it already
                else b.residual / b.load
                for b in self.balances(rtol)
            ]
            worst = max(left)
            if worst <= rtol or max(moved) <= STEP_TOLERANCE:
                return iterations
            if stuck or (runs >= ROW_RETRIES and worst > last / 2) or runs >= MOST_RUNS:
                break
            last = min(last, worst)
            before = self._owned_values()
            self.newton.continuation = False
            self.newton.full_steps = True
            try:
                iterations += self.newton.solve()
            except SimulationError:
                stuck = True  # the accepted fields are left as they were
            else:
                moved = self._moved(before)
            runs += 1
        poor = [
            f"{m.label} {value:.2g}"
            for m, value, change in zip(self.members, left, moved, strict=True)
            if value > max(rtol, SETTLED_FIELD) and change > SETTLED_FIELD
        ]
        if poor:
            progress.warn_once(
                f"physics {self.labels} (monolithic): the equations of some physics are not "
                f"solved to solver.relative_tolerance {rtol:g}; what is left of them, relative to "
                f"what drives them: {', '.join(poor)}. Do not trust the results from there on "
                "without a comparison: try coupling_strategy: segregated or "
                "linear_solver: direct",
                "monolithic",
            )
        return iterations

    def solve(self, rtol: float, atol: float, statistics: CouplingStatistics) -> None:
        """Solve the group from its current fields; every row converged on its own scale.

        A row's scale is its zero-field residual or, when that is zero or not
        finite, its residual at the start, as in the segregated loop
        (:func:`_row_scales`). That one vanishes as a transient step comes to rest, so
        a row that does not meet it is measured against its data too
        (:func:`_data_scales`), and accepted at the round-off of its own terms
        (:func:`round_off_norms`). The extra runs start from a state Newton's method
        has already accepted, so they run without the continuation and take whole
        steps: where a row is at round-off and larger than the others in its units,
        a line search on the norm of all of them would refuse the step that the
        others still need. One that fails leaves the fields as they were and ends
        the retries. What they accept is then judged without the prescribed values
        (:meth:`_finish`).

        Raises
        ------
        SimulationError
            If Newton's method fails, or a row is still not converged after
            :data:`ROW_RETRIES` more runs.
        """
        atol = max(atol, LEAST_NORM)
        zero = self.row_norms(at_zero=True)
        data = scales = _row_scales(zero, self.row_norms)

        def converged() -> bool:
            return all(
                r <= rtol or n <= max(atol, least)
                for r, n, least in zip(relative, norms, noise, strict=True)
            )

        iterations = 0
        noise = [0.0] * len(scales)
        norms: list[float] = []
        relative: list[float] = []
        continuation = self.newton.continuation
        try:
            for retry in range(ROW_RETRIES + 1):
                if retry:
                    self.newton.continuation = False
                    self.newton.full_steps = True
                stuck = False
                try:
                    iterations += self.newton.solve()
                except SimulationError as error:
                    if not retry:
                        msg = f"physics {self.labels} (monolithic): {error}"
                        labels = [m.label for m in self.members]
                        raise PhysicsFailedError(msg, labels, error.location) from error
                    stuck = True  # the accepted fields are left as they were
                self._rest_undriven(zero)
                norms = self.row_norms()
                relative = [n / scale for n, scale in zip(norms, scales, strict=True)]
                if not retry and not converged():
                    scales = _data_scales(scales, zero, lambda: self.row_norms(linearised=True))
                    relative = [n / scale for n, scale in zip(norms, scales, strict=True)]
                if not converged():
                    noise = self.round_off()
                if converged():
                    break
                if stuck:
                    self._not_converged(relative, rtol)
            else:
                self._not_converged(relative, rtol)
            if more := self._finish(rtol, atol):
                iterations += more
                self._rest_undriven(zero)
                norms = self.row_norms()
                relative = [n / s for n, s in zip(norms, scales, strict=True)]
            self._refuse_unsolved(norms, data, atol)
            relative = reported_residuals(
                relative, norms, scales, rtol, lambda: self.row_norms(linearised=True)
            )
        finally:
            self.newton.continuation = continuation
            self.newton.full_steps = False
        statistics.iterations += iterations
        statistics.largest = max(statistics.largest, iterations)
        statistics.residuals.update(
            {m.label: r for m, r in zip(self.members, relative, strict=True)}
        )

    def _refuse_unsolved(self, norms: Sequence[float], data: Sequence[float], atol: float) -> None:
        """Refuse fields that only a huge Jacobian makes pass (see :func:`_refuse_unsolved`)."""
        doubtful = [n > atol and worse_than_zero(n, d) for n, d in zip(norms, data, strict=True)]
        if not any(doubtful):
            return
        from dolfinx.fem.petsc import assign

        unknowns = [m.u for m in self.members]
        saved = [u.x.array.copy() for u in unknowns]
        try:
            assign(unknowns, self.newton.problem.x)
            changes = self.newton.change_of_free_values([_owned(u) for u in unknowns])
        finally:
            for u, values in zip(unknowns, saved, strict=True):
                u.x.array[:] = values
        for m, doubt, norm, size, change in zip(
            self.members, doubtful, norms, data, changes, strict=True
        ):
            if doubt and norm > NO_ROUND_OFF * change:
                raise _unsolved(m.label, norm, size)

    def _not_converged(self, relative: Sequence[float], rtol: float) -> None:
        """Raise the error of rows that do not converge on their own scale."""
        listing = ", ".join(
            f"{m.label} {r:.3g}" for m, r in zip(self.members, relative, strict=True)
        )
        msg = (
            f"physics {self.labels} (monolithic): Newton's method stopped by the whole "
            f"residual, but not every physics' rows converged (relative residuals "
            f"{listing}; solver.relative_tolerance {rtol:g}); try a larger "
            "solver.relative_tolerance or coupling_strategy: segregated"
        )
        raise NewtonFailedError(msg)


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


def _data_scales(
    scales: Sequence[float], zero: Sequence[float], data: Callable[[], Sequence[float]]
) -> list[float]:
    """Raise the scales that come from the start (:func:`_row_scales`) to those of the data.

    Near rest the start of a time step is already its solution: its residual is
    round-off, and no solve lowers it. ``data`` gives the norms of
    :func:`linearised_zero_norms`, which do not depend on the start; it is evaluated
    only if some row has no zero-field residual ``zero`` to use.
    """
    lacking = [not (math.isfinite(value) and value > 0) for value in zero]
    if not any(lacking):
        return list(scales)
    return [
        max(scale, value) if lacks and math.isfinite(value) else scale
        for scale, lacks, value in zip(scales, lacking, data(), strict=True)
    ]


def reported_residuals(
    relative: Sequence[float],
    norms: Sequence[float],
    scales: Sequence[float],
    tolerance: float,
    data: Callable[[], Sequence[float]],
) -> list[float]:
    """Return the relative residuals to report of rows that have been accepted.

    One above the ``tolerance`` was accepted at round-off: the residual at the zero field,
    its scale, may be next to nothing, as that of a product of a reaction, whose rate is nil
    where every field is zero. It is given relative to its ``data`` instead, if those are larger:
    the norms of :func:`linearised_zero_norms`, with the other fields as they are. Only what is
    reported changes, not what is accepted.
    """
    above = [value > tolerance for value in relative]
    if not any(above):
        return list(relative)
    return [
        norm / size if high and math.isfinite(size) and size > scale else value
        for value, norm, scale, high, size in zip(
            relative, norms, scales, above, data(), strict=True
        )
    ]


def linearised_zero_norms(
    problem: Any, x: Any, sizes: Sequence[int], slaves: Sequence[int] = ()
) -> list[float]:
    r"""Norm of each row at the zero of its own field, linearised at the state ``x``.

    :math:`\|R_i(u) - J_{ii}(u)\, u_i\|`: for a row affine in its field this is its
    zero-field residual with the other fields as they are (sources, Dirichlet values, the
    previous time level). For any other row it is of that size and, unlike it, finite
    wherever Newton's method can work: a rate such as ``c*exp(E/(R*T))`` has no value at
    0 K. The terms it adds up are those whose round-off limits the residual.

    Parameters
    ----------
    problem : Any
        The problem of a :class:`~omphys.infrastructure.fenicsx.nonlinear.NewtonSolver`.
        Its unknowns are overwritten with ``x``, its matrix with the Jacobian there.
    x : Any
        PETSc vector with the state.
    sizes : sequence of int
        Entries of each row owned by this process, in order.
    slaves : sequence of int
        Local indices that a periodic condition ties to others, whose rows are no equations.

    Returns
    -------
    list of float
        Global norms, the same on every process, each in the unit of its row.
    """
    import numpy as np
    from mpi4py import MPI

    residual, own, product = x.duplicate(), x.duplicate(), x.duplicate()
    try:
        problem.solver.computeFunction(x, residual)
        problem.solver.computeJacobian(x, problem.A)
        state = x.getArray(readonly=True).copy()
        state[[i for i in slaves if i < len(state)]] = 0.0
        squares = []
        for a, b in pairwise(np.cumsum([0, *sizes])):
            block = np.zeros_like(state)
            block[a:b] = state[a:b]
            own.setArray(block)
            problem.A.mult(own, product)
            row = residual.getArray(readonly=True)[a:b] - product.getArray(readonly=True)[a:b]
            squares.append(float(np.dot(row, row)))
        total = x.comm.tompi4py().allreduce(np.array(squares), op=MPI.SUM)
        return [math.sqrt(float(value)) for value in total]
    finally:
        for vector in (residual, own, product):
            vector.destroy()


@dataclass(frozen=True, slots=True)
class RowBalance:
    """The equations of the free values of one field at a state (:func:`row_balances`).

    Parameters
    ----------
    residual : float
        Norm of what is left of them.
    load : float
        Norm of what drives them: sources, prescribed values, the other fields, the last instant.
    round_off : float
        Norm of what is round-off of their terms.
    """

    residual: float
    load: float
    round_off: float


def row_balances(
    problem: Any,
    x: Any,
    sizes: Sequence[int],
    fixed: Sequence[Any],
    rtol: float,
    recent: bool = False,
) -> list[RowBalance]:
    r"""Measure each row of blocks at the state ``x``, without the rows of prescribed values.

    Those read ``u - g``, in the unit of the field, and the others in that of a flow: a norm of
    both says nothing of the smaller. The load is that of :func:`linearised_zero_norms`,
    :math:`\|R_i(u) - J_{ii}(u)\, u_i\|`, over the free rows: the matrix has no columns of
    prescribed values, so what these add is in it, in the unit of the equations. Collective.

    Parameters
    ----------
    problem, x, sizes
        As in :func:`linearised_zero_norms`, with the same effects on ``problem``.
    fixed : sequence
        For each row of blocks, its entries owned by this process that are prescribed values.
    rtol : float
        Where every residual is below this part of its load, the round-off, which costs a copy
        of the matrix, is left at zero.
    recent : bool, optional
        Whether the matrix is that of a state close to ``x``: the load is then first taken with
        it, and the matrix assembled at ``x`` only if some residual is not below that part.
    """
    import numpy as np
    from mpi4py import MPI

    free = np.ones(sum(sizes), dtype=bool)
    ends = np.cumsum([0, *sizes])
    for first, places in zip(ends, fixed, strict=False):
        free[first + np.asarray(places, dtype=np.int64)] = False
    residual, product = x.duplicate(), x.duplicate()
    own, size = x.duplicate(), x.copy()
    positive = None
    try:
        problem.solver.computeFunction(x, residual)
        state = x.getArray(readonly=True).copy()
        left = residual.getArray(readonly=True).copy()
        comm = x.comm.tompi4py()
        squares = np.zeros((len(sizes), 3))
        for present in (False, True) if recent else (True,):
            if present:
                problem.solver.computeJacobian(x, problem.A)
            for i, (a, b) in enumerate(pairwise(ends)):
                block = np.zeros_like(state)
                block[a:b] = state[a:b]
                own.setArray(block)
                problem.A.mult(own, product)
                kept = free[a:b]
                row = left[a:b][kept]
                load = row - product.getArray(readonly=True)[a:b][kept]
                squares[i, :2] = np.dot(row, row), np.dot(load, load)
            total = np.sqrt(comm.allreduce(squares, op=MPI.SUM))
            if np.all(total[:, 0] <= rtol * total[:, 1]):
                return [RowBalance(r, load, 0.0) for r, load, _ in total.tolist()]
        positive = problem.A.copy()
        starts, columns, entries = positive.getValuesCSR()
        positive.setValuesCSR(starts, columns, np.abs(entries))
        positive.assemble()
        size.abs()
        positive.mult(size, product)
        terms = product.getArray(readonly=True)
        for i, (a, b) in enumerate(pairwise(ends)):
            row = terms[a:b][free[a:b]]
            squares[i, 2] = np.dot(row, row)
        # what the matrix does not show, such as sources that cancel: the change of the
        # residual when the fields change in their last digit (as NewtonSolver does)
        signs = np.random.default_rng(0).choice([-1.0, 1.0], len(state))
        size.setArray(state * (1.0 + 4 * np.finfo(float).eps * signs))
        problem.solver.computeFunction(size, product)
        problem.solver.computeFunction(x, residual)
        change = product.getArray(readonly=True) - residual.getArray(readonly=True)
        jitter = [float(np.sum(change[a:b][free[a:b]] ** 2)) for a, b in pairwise(ends)]
        noise = JITTER * np.sqrt(comm.allreduce(np.array(jitter), op=MPI.SUM))
        total = np.sqrt(comm.allreduce(squares, op=MPI.SUM))
        return [
            RowBalance(r, load, max(ROUND_OFF * t, n))
            for (r, load, t), n in zip(total.tolist(), noise.tolist(), strict=True)
        ]
    finally:
        for thing in (residual, product, own, size, positive):
            if thing is not None:
                thing.destroy()


def round_off_norms(problem: Any, x: Any, sizes: Sequence[int]) -> list[float]:
    r"""Norm of each row that is round-off of its terms at the state ``x``.

    :func:`~omphys.infrastructure.fenicsx.nonlinear.round_off_of` the Jacobian there: the size of
    what the row adds up, which cancels at the solution, so no solve lowers a residual below that.
    It follows the problem's own scale, as no fixed number does. Parameters as in
    :func:`linearised_zero_norms`, and the same effects on ``problem``.
    """
    snes = problem.solver
    snes.computeJacobian(x, problem.A)
    # what is factorised: the operator may be a shell
    return round_off_of(snes.getJacobian()[1], x, sizes)


def _placeholder(context: FenicsxContext, rank: FieldRank, degree: int = 1) -> Any:
    """Return a function standing for a member's field until its space exists.

    Continuous, of degree 1 unless something reads its degree, not a cell-wise constant:
    UFL simplifies the gradient of a cell-wise constant to zero when the form is written, so
    a coefficient reading ``diff`` of another member's field would lose it before the
    placeholder is replaced (ADR 0026, PR 7).
    """
    from dolfinx import fem

    mesh = context.mesh
    if rank is FieldRank.VECTOR:
        return fem.Function(fem.functionspace(mesh, ("Lagrange", degree, (mesh.geometry.dim,))))
    return fem.Function(fem.functionspace(mesh, ("Lagrange", degree)))


def _pointwise(
    elimination: StateElimination | None, field: Any = None
) -> Callable[[Any], None] | None:
    """Return what a member's Newton solver calls before every residual evaluation (ADR 0042).

    ``field`` is given when the solver's unknown is another function, on the constrained
    space of a periodic condition: the states read the field, so it takes the iterate first.
    (The closure must not hold the member: see ``_PseudoTransient`` on reference cycles.)
    """
    if elimination is None or elimination.affine:
        return None
    settle = elimination.settle
    if field is None:
        return settle

    def settle_at(iterate: Any) -> None:
        copy_owned(field, iterate)
        settle(field)

    return settle_at


def _others(
    names: Mapping[str, Any], own: Sequence[str], extra: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Fields a member reads: everything known but its own fields."""
    merged = {**(extra or {}), **names}
    return {name: value for name, value in merged.items() if name not in own}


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
    global_values: GlobalValues | None = None,
    estimator: Estimator | None = None,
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
    global_values : GlobalValues or None, optional
        The study's global variables (ADR 0043), which the forms and rates may read.
    estimator : Estimator or None, optional
        Given the residual of each member once a stationary step is solved, or after each
        time step (``mesh.adaptive``, ADR 0062 and 0071).

    Raises
    ------
    SimulationError
        If a member cannot be formulated or solved, or the loop does not converge.
    """
    from dolfinx import default_scalar_type, fem

    from omphys.infrastructure.fenicsx.backend import (
        RATE_KEY,
        VELOCITY_KEY,
        integrate_over_boundaries,
        load_formulation,
        petsc_options,
    )
    from omphys.infrastructure.fenicsx.broken_member import BrokenMember
    from omphys.infrastructure.fenicsx.fields_block import FieldsBlock
    from omphys.infrastructure.fenicsx.fields_member import FieldsMember
    from omphys.infrastructure.fenicsx.fields_transient import PROBE_STEP, bdf2_weights
    from omphys.infrastructure.fenicsx.mixed_member import MixedMember
    from omphys.infrastructure.fenicsx.reaction import Reactions

    labels = [label for group in groups for label in group]
    setups = {label: model.physics_setup(label) for label in labels}
    for label, setup in setups.items():
        if contact_interfaces(setup):
            _check_broken(model, label, groups, strategy)
            refuse_constraints(model, [label], "a field broken on contact interfaces")
    if strategy == CouplingStrategy.MONOLITHIC.value:
        refuse_constraints(
            model,
            [label for group in groups if len(group) > 1 for label in group],
            "a monolithic coupled group (use coupling_strategy: segregated)",
        )
    for refusal, location in model.state_reads_across_meshes(step, labels):
        raise SimulationError(refusal, location)  # the validation says it too
    transient = isinstance(step, Transient)
    start_time = step.span.start.si_value if isinstance(step, Transient) else now
    # Constants may sit on any mesh of the family when the forms carry the entity maps.
    base = meshes[labels[0]].handle.mesh
    clock = clocks.clock(base, start_time)

    def kind(setup: PhysicsSetup) -> type[_Member]:
        if setup.several_fields:
            return FieldsMember
        if setup.mixed:
            return MixedMember
        return BrokenMember if contact_interfaces(setup) else _Member

    members = {
        label: kind(setups[label])(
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
    for label in labels:
        if isinstance(step, Transient):
            for refusal in model.transient_refusals(label, coupled=True):
                raise SimulationError(refusal)  # the validation says it too
    for member in members.values():
        member.context.entity_maps = list(entity_maps)
        if global_values is not None:
            member.context.global_fields = global_values.fields_for(member.context.mesh)
        marched = step if isinstance(step, Transient) else None
        prepare_user_states(model, member.context, member.setup, states, marched)
        member.context.fields = _others({}, member.own_names, frozen)
    elimination = eliminate_states(
        [m.context for m in members.values()],
        lambda: {
            m.field_name: stand_in(m.context.mesh, m.variable.rank is FieldRank.VECTOR)
            for m in members.values()
        },
    )
    for member in members.values():  # members on the same mesh read each other's (ADR 0042)
        for other in members.values():
            if other is not member and other.context.mesh is member.context.mesh:
                for name, value in other.context.state_fields.items():
                    member.context.state_fields.setdefault(name, value)
                shared = member.context.store.setdefault(SHARED_KEY, [])
                shared.extend(user_states(other.context))
    placeholders = {name: p for m in members.values() for name, p in m.placeholders.items()}
    for member in members.values():
        member.context.fields = _others(
            with_components(placeholders, member.context.coordinates), member.own_names, frozen
        )
        try:
            member.build()
        except SimulationError as error:
            raise SimulationError(f"physics {member.label}: {error}", error.location) from error
    real = {name: u for m in members.values() for name, u in m.solved.items()}
    mapping = {placeholders[name]: u for name, u in real.items()}
    if elimination is not None:
        elimination.bind(real)
    for member in members.values():
        member.replace(mapping)
        if elimination is not None:
            assert member.forms is not None
            member.forms.L = elimination.replace(member.forms.L)
            if member.terms is not None:
                member.terms.form = elimination.replace(member.terms.form)
        member.context.fields = _others(
            with_components(real, member.context.coordinates), member.own_names, frozen
        )
        if member.storage is not None and member.label not in nonlinear_storage:
            nonlinear_storage.append(member.label)
    if elimination is not None:  # from here on, of the members' own functions
        for member in members.values():
            state_fields = member.context.state_fields
            for name, value in state_fields.items():
                state_fields[name] = elimination.replace(value)
    couplings = _add_coupling_terms(model, meshes, step, members, states, frozen, entity_maps)
    # Residuals and solvers.
    options = newton_options(step.solver, petsc_options(step.solver))
    rate = fem.Constant(base, default_scalar_type(1.0))
    old_time = clocks.clock(base, start_time)
    scheme = THETA.get(step.scheme, 1.0) if isinstance(step, Transient) else 1.0
    theta = fem.Constant(base, default_scalar_type(scheme)) if scheme != 1 else None
    several = [m for m in members.values() if isinstance(m, FieldsMember)] if transient else []
    if several:
        for member in members.values():
            member.keep_older()
    levels = [level for m in members.values() for level in m.levels]
    old = {u: last for u, last, _ in levels}
    bdf2 = None
    if isinstance(step, Transient) and step.scheme is TimeScheme.BDF2:
        constants = [fem.Constant(base, default_scalar_type(c)) for c in (1.0, 1.0, 0.0)]
        bdf2 = _Bdf2((constants[0], constants[1], constants[2]), {u: b for u, _, b in levels})
    varying_supports: list[tuple[_Member, SupportCheck]] = []
    for member in members.values():
        if isinstance(member, MixedMember):
            others = [m for m in members.values() if m is not member]
            member.others = [f for m in others for f in (*m.solved_functions, m.u)]
            member.starts = [partial(_started, others, states, more) for more in (False, True)]
        member.compile(old, rate, old_time, theta, _member_options(options), elimination, bdf2)
        if member.quasi_static:  # stationary, or without storage in a transient step
            _require_level(member, members, groups, strategy)
        check = _support_check(member)
        if check is None:
            continue
        if isinstance(step, Transient) and check.varies:  # springs k(t): at every instant
            varying_supports.append((member, check))
        else:
            _require_supports(member, check)
    if elimination is not None:
        elimination.show_stored()
    statistics = CouplingStatistics()
    member_groups = [[members[label] for label in group] for group in groups]
    monolithic = strategy == CouplingStrategy.MONOLITHIC.value
    blocks: dict[tuple[str, ...], _Block] = {}  # by the labels of the members solved together
    continued = [True]  # Newton's continuation allowed (off inside adaptive steps, ADR 0023)

    def set_continuation(on: bool) -> None:
        continued[0] = on
        for member in members.values():
            assert member.newton is not None
            member.newton.continuation = on
        for block in blocks.values():
            block.newton.continuation = on

    def solve_instant(only: Callable[[_Member], bool] = lambda _: True) -> None:
        statistics.solves += 1
        for member, check in varying_supports:
            if only(member):
                _require_supports(member, check)
        for group in member_groups:
            active = [m for m in group if only(m)]
            if not active:
                continue
            if len(active) == 1:
                _solve_member(active[0], 1.0)
                _accept(active)
                continue
            if monolithic:
                key = tuple(m.label for m in active)
                if key not in blocks:
                    if any(isinstance(m, FieldsMember | MixedMember) for m in active):
                        blocks[key] = FieldsBlock(active, options, elimination)
                    else:
                        blocks[key] = _Block(active, options, step.solver, elimination)
                    blocks[key].newton.continuation = continued[0]
                for member in active:  # reading fields solved before the group (model check)
                    if member.context.refresh_conditions():
                        member.impose()
                blocks[key].solve(
                    step.solver.relative_tolerance, step.solver.absolute_floor, statistics
                )
                continue
            _iterate(active, settings, step.solver.absolute_floor, statistics)

    def set_time(new: float, start: bool = False) -> None:
        clock.value = new
        for member in members.values():
            if member.context.time_dependent_conditions:
                member.context.update()
            if not start or member.quasi_static or member.dynamic or member in several:
                member.fix()  # a member integrated with theta keeps its start (see start)

    outputs: dict[str, FieldOutput | BrokenFieldOutput] = {}
    rates: dict[str, list[tuple[FieldOutput, FieldView]]] = {}  # velocity, acceleration
    energies: dict[str, list[dict[str, float]]] = {}
    samplers: dict[str, ProbeOutput] = {}
    monitors = {
        label: TableRangeMonitor(m.context, m.field_name, m.variable.si_unit)
        for label, m in members.items()
    }
    coupling_tables = CouplingTableMonitor(model, couplings)
    instants: dict[str, float | None] = dict.fromkeys(labels)
    stepping: StepStatistics | None = None  # adaptive time steps (ADR 0023)
    history: list[float] = []  # accepted adaptive steps, in s
    flows_at: dict[str, float | None] = dict.fromkeys(labels)
    tracked: dict[str, StateVariableOutput] = {}  # state variables (ADR 0038)
    accumulated: dict[str, DerivedOutput] = {}
    series: dict[str, RegionSeries] = {}  # region aggregates and integrals (ADR 0041)
    powers = CouplingSeries(model, couplings)  # what the couplings report per region
    histories: dict[str, BoundarySeries] = {}  # output.boundary_series
    further: dict[str, list[FieldRecord]] = {}  # the fields of a member after its first
    reactions: dict[str, Reactions] = {}
    # a reaction has no meaning where the degrees of freedom were eliminated (ADR 0052)
    periodic_sides = {
        label: {str(b) for c in model.constraints_of(label) for b in c.boundaries}
        for label in labels
    }

    def boundary_values(
        label: str, residual: Any, flow_at: float | None, at: float | None
    ) -> list[BoundaryEntry]:
        """Return a member's boundary quantities; its flows from ``residual``."""
        member = members[label]
        assert member.forms is not None
        if isinstance(member, BrokenMember | FieldsMember):
            try:
                return member.quantities(at, flow_at)
            except SimulationError as error:
                raise SimulationError(f"physics {label}: {error}", error.location) from error
        report = getattr(member.formulation, "boundary_quantities", None)
        items: list[BoundaryIntegrand | BoundaryReaction] = (
            [] if report is None else report(member.context, member.setup, member.u)
        )
        quantities: list[BoundaryEntry] = []
        for item in items:
            if not isinstance(item, BoundaryReaction):
                values = integrate_over_boundaries(member.context, item.integrand)
                quantities.extend((item.name, b, item.unit, v, at, None) for b, v in values)
                continue
            sign = -1.0 if item.inward else 1.0
            if label not in reactions:  # compiled once: the residual is one form
                reactions[label] = Reactions(member.context, *member.flow_rows(residual))
            try:
                flows, inner = reactions[label](item.component)
            except SimulationError as error:
                raise SimulationError(f"physics {label}: {error}", error.location) from error
            quantities.extend(
                (item.name, b, item.unit, sign * v + 0.0, flow_at, None)
                for b, v in flows
                if b not in periodic_sides[label]
            )
            quantities.extend(
                (item.name, b, item.unit, sign * v + 0.0, flow_at, (leaves, enters))
                for b, leaves, enters, v in inner
            )
        return quantities

    weak = [_MemberParts(member, petsc_options(step.solver)) for member in members.values()]

    with ExitStack() as stack:
        for label, member in members.items():
            assert member.forms is not None
            written: FieldOutput | BrokenFieldOutput = member.output(output_dir)
            outputs[label] = written
            stack.enter_context(written)
            if member.inertia is not None:
                kinds = ["velocity", *(["acceleration"] if model.output.acceleration else [])]
                space, primary = member.forms.space, member.forms.primary
                rates[label] = [
                    (
                        stack.enter_context(
                            FieldOutput(
                                output_dir,
                                f"{stems[label]}_{kind}",
                                (rate_view := FieldView(space, primary, kind)).space,
                                kind,
                                model.output.formats,
                            )
                        ),
                        rate_view,
                    )
                    for kind in kinds
                ]
                energies[label] = []
            series[label] = stack.enter_context(
                RegionSeries(
                    model,
                    member.context,
                    member.setup,
                    member.field_name,
                    member.variable.si_symbol,
                    output_dir,
                    stems[label],
                )
            )
            if model.output.boundary_series and isinstance(step, Transient):
                histories[label] = stack.enter_context(
                    BoundarySeries(
                        output_dir,
                        stems[label],
                        output_instants(step),
                        partial(boundary_values, label),
                        root=member.u.function_space.mesh.comm.rank == 0,
                    )
                )
            located = points.get(label)
            further[label] = member.further_records(output_dir, located)
            for record in further[label]:
                stack.enter_context(record.open())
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

        def together() -> dict[str, Any]:
            """Return the fields of the group, by name, for the region integrals."""
            return {name: u for m in members.values() for name, u in m.solved.items()}

        def write(at: float) -> None:
            for label, member in members.items():
                outputs[label].write(member.written, at)
                if label in samplers:
                    samplers[label].write(member.shown, at)
                for record in further[label]:
                    record.write(at)
                series[label].write(at, member.shown, together())
                if label in tracked:
                    tracked[label].write(at)
                if label in histories:
                    histories[label].record(at)
                if member.inertia is not None:
                    for output, view in rates[label]:
                        output.write(view.of(getattr(member.inertia, view.name)), at)
                    inertia = member.inertia
                    unit = energy_unit(member.context, member.setup)
                    energies[label].append(energy_entry(at, inertia, unit, inertia.energies()))
            powers.evaluate(at)

        def measure(at: float) -> None:
            """Evaluate the boundary series, before the states change the coefficients."""
            for label, history in histories.items():
                member = members[label]
                balanced = not member.quasi_static and member.inertia is None
                flow_at = flows_at[label]
                if flow_at is None:  # the start of the span: only a quasi-static one is solved
                    if not member.quasi_static:
                        continue
                    flow_at = at
                length = 1 / float(rate.value) if balanced and bdf2 is None else None
                history.measure(at, member.residual, flow_at, length)

        estimates: dict[str, TimeEstimate] = {}

        def observe() -> None:
            measure(float(clock.value))
            for one in weak:
                one.check()
            for label, estimate in estimates.items():
                member = members[label]
                dt = None if member.quasi_static else 1 / float(rate.value)
                estimate.add(float(clock.value), member.residual, dt)
            coupling_tables.observe()
            for label, member in members.items():
                monitors[label].observe(member.shown)
                for record in further[label]:
                    record.observe()
                if label in tracked:
                    tracked[label].advance(float(clock.value), member.shown)

        try:
            for fields in several:
                fields.earlier = states
            for member in members.values():
                member.start(states.get(member.label), states.get(member.label + VELOCITY_KEY))
            if not isinstance(step, Transient):
                solve_instant()
                if estimator is not None:
                    for m in members.values():
                        estimator(m.context, m.forms, m.residual, m.setup, m.u)
                observe()
                for label, member in members.items():
                    outputs[label].write(member.written)
                    if label in samplers:
                        samplers[label].write(member.shown, now)
                    for record in further[label]:
                        record.write(now, stationary=True)
                solved: list[Any] = []
                for member in members.values():  # a broken field has a row per group
                    rows = member.residual
                    solved.extend(rows if isinstance(rows, list) else [rows])
                for label, member in members.items():  # ADR 0061: before the series read them
                    accumulated[label] = StateVariableOutput(
                        settle_steady(member.context, member.shown, solved),
                        label,
                        output_dir,
                        member.stem,
                        model.output.formats,
                        states,
                        points.get(label),
                        partial(_state_series, model, member.context, member.setup, output_dir),
                    ).once(now)
                for label, member in members.items():
                    series[label].write(now, member.shown, together())
                powers.evaluate(now)
            else:
                times = step.span.times
                last = len(times) - 1
                set_time(times[0], start=True)
                if several:  # as FieldStepper.start: a tiny step gives the algebraic fields
                    probe = PROBE_STEP * min(times[1] - times[0], step.span.step.si_value)
                    for fields in several:
                        fields.make_consistent()
                    rate.value = 1.0 / probe
                    set_time(times[0] + probe, start=True)
                    solve_instant(lambda m: m.quasi_static or m in several)
                    for fields in several:
                        fields.keep_algebraic()
                    set_time(times[0], start=True)
                solve_instant(lambda m: m.quasi_static)  # the others hold their initial values
                for member in members.values():
                    if member.inertia is not None:
                        member.start_motion(petsc_options(step.solver))
                for label, member in members.items():
                    variables = state_variables_of(
                        member.formulation, member.context, member.setup, member.shown
                    )
                    if not variables:
                        continue
                    if member.inertia is not None:
                        names = ", ".join(v.name for v in variables)
                        msg = (
                            f"physics {label}: state variables ({names}) are not available "
                            "with inertia yet (ADR 0038)"
                        )
                        raise SimulationError(msg)
                    tracked[label] = stack.enter_context(
                        StateVariableOutput(
                            variables,
                            label,
                            output_dir,
                            stems[label],
                            model.output.formats,
                            states,
                            points.get(label),
                            partial(
                                _state_series, model, member.context, member.setup, output_dir
                            ),
                        )
                    )
                    tracked[label].start(times[0], member.shown)
                if estimator is not None:
                    for label, member in members.items():
                        estimates[label] = member.over_time(estimator, times[0])
                observe()
                write(times[0])
                startup = STARTUP_STEPS if theta is not None else 0

                last_step = [0.0]  # in s

                def advance(new: float, dt: float, weight: float) -> None:
                    if abs(dt - last_step[0]) <= SAME_STEP * dt:
                        dt = last_step[0]
                    reach = dt / last_step[0] if last_step[0] else 0.0
                    last_step[0] = dt
                    for member in members.values():
                        member.begin(reach if several and step.adaptive is None else None)
                    if bdf2 is not None and reach:
                        for constant, c in zip(bdf2.weights, bdf2_weights(reach), strict=True):
                            constant.value = c
                    if elimination is not None:  # the members hold their old values
                        elimination.begin(new, dt, weight)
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
                        raise SimulationError(
                            f"at t = {new:g} s: {error}", error.location
                        ) from error
                    for member in members.values():
                        if member.inertia is not None:
                            member.inertia.finish(member.previous, member.u, dt)
                    for label, member in members.items():
                        old = 1 - weight if member.inertia is None else member.inertia.alpha_f
                        flows_at[label] = new if member.quasi_static else new - old * dt

                implicit = implicit_states([(m.context, _current(m)) for m in members.values()])

                def together_with_states(new: float, dt: float, weight: float) -> None:
                    """Solve the step with the implicitly coupled states (ADR 0042)."""
                    start = [m.values() for m in members.values()]
                    moving = [m.inertia for m in members.values() if m.inertia is not None]
                    motions = [inertia.motion for inertia in moving]

                    def again() -> None:
                        if moving:  # the step starts from u^n and its rates: all of it again
                            for m, values in zip(members.values(), start, strict=True):
                                m.restore(values)
                            for inertia, motion in zip(moving, motions, strict=True):
                                inertia.motion = motion
                            advance(new, dt, weight)
                            return
                        try:  # from the last solution, u^n kept in previous
                            solve_instant()
                        except SimulationError as error:
                            raise SimulationError(
                                f"at t = {new:g} s: {error}", error.location
                            ) from error

                    implicit.solve(new, lambda: advance(new, dt, weight), again)

                def together_with_eliminated(new: float, dt: float, weight: float) -> None:
                    """Solve the step with the eliminated states, and the iterated ones."""
                    assert elimination is not None
                    (together_with_states if implicit else advance)(new, dt, weight)
                    elimination.finish(new)

                march = together_with_states if implicit else advance
                if elimination is not None:
                    march = together_with_eliminated

                if step.adaptive is not None:
                    stepping = _march_adaptive(
                        step,
                        list(members.values()),
                        march,
                        observe,
                        write,
                        scheme,
                        set_continuation,
                        history,
                    )
                else:
                    for number, (before, after) in enumerate(pairwise(times), start=1):
                        if number <= startup:  # Rannacher: two backward Euler half-steps
                            half = (after - before) / 2
                            march(before + half, half, 1.0)
                            march(after, half, 1.0)
                        else:
                            march(after, after - before, scheme)
                        progress.time_step(number, last, after, after - before, times[-1])
                        observe()
                        if number % step.output_every == 0 or number == last:
                            write(after)
                for one in weak:
                    one.check(last=True)
                if implicit:
                    leader = next(iter(members.values()))
                    leader.context.notes.append(implicit.note((times[0], times[-1])))
                if elimination is not None:
                    leader = next(iter(members.values()))
                    leader.context.notes.extend(elimination.notes((times[0], times[-1])))
                for label in labels:
                    instants[label] = step.span.end.si_value
                for label, tracker in tracked.items():
                    accumulated[label] = tracker.keep(step.span.end.si_value)
            for label, recorder in histories.items():
                kept = accumulated.setdefault(label, DerivedOutput())
                kept.files.append(recorder.file)
                kept.histories.extend((recorder.file, h) for h in recorder.histories)
            for label, found in series.items():
                if found:
                    kept = accumulated.setdefault(label, DerivedOutput())
                    kept.files.extend(found.files)
                    kept.quantities.extend(found.keep(instants[label]))
                    kept.faces.extend(found.faces.keep(instants[label]))
        except SimulationError as error:
            said = with_state_faults(error, [m.context for m in members.values()])
            if newton_failed(error):  # on every process
                failed = failed_physics(error) or labels  # the contrast of another is no reason
                blamed = [one for one in weak if one.label in failed]
                reasons = [text for one in blamed if (text := one.explain())]
                said = "; ".join([str(said), *reasons])
            raise SimulationError(
                f"coupled physics {', '.join(labels)}: {said}", error.location
            ) from error
    results: list[MemberResult] = []
    # A block's Newton iterations count once, with its first member.
    block_statistics: dict[str, NewtonStatistics] = {}
    for block in blocks.values():
        first = block.members[0].label
        block_statistics.setdefault(first, NewtonStatistics()).add(block.newton.statistics)
    dynamics: list[dict[str, Any]] = []
    for label, member in members.items():
        states[label] = member.u
        states.pop(label + RATE_KEY, None)  # not kept in coupled groups yet (ADR 0044)
        if member.inertia is not None:
            states[label + VELOCITY_KEY] = member.inertia.velocity
            a_m, b_k = member.inertia.rayleigh
            unit = energy_unit(member.context, member.setup)
            conserves = getattr(member.formulation, "conserves_energy", None)
            dynamics.append(
                {
                    "physics": label,
                    "scheme": "generalized_alpha",
                    "spectral_radius": member.inertia.spectral_radius,
                    "rayleigh": {"mass_1/s": a_m, "stiffness_s": b_k},
                    "nonlinear": member.inertia.nonlinear,
                    "energy_conserving": member.inertia.spectral_radius == 1
                    and (not member.inertia.nonlinear or member.inertia.gradient is not None)
                    and (conserves is None or conserves(member.setup)),
                    "work_of": work_of(member.terms, member.couplings),
                    **({} if unit is None else {"energy_unit": unit}),
                    "energies": energies[label],
                    "files": [f for output, _ in rates[label] for f in output.files],
                }
            )
        low, high = value_range(member.shown)
        summary = FieldSummary(
            label, member.field_name, member.variable.si_symbol, low, high, instants[label]
        )
        assert member.forms is not None and member.newton is not None
        quantities = boundary_values(
            label, member.residual, flows_at[label] if transient else None, instants[label]
        )
        results.append(
            MemberResult(
                member.setup,
                outputs[label],
                summary,
                member.dofs,
                _with_block(member.newton.statistics, block_statistics.get(label)),
                quantities,
                samplers.get(label),
                monitors[label].departures(),
                member.u,
                member.context.store,
                accumulated.get(label, DerivedOutput()),
                [record.result(instants[label]) for record in further[label]],
                member.field_spaces(),
                member.forms.primary,
            )
        )
        states.update(member.further_states())
    report_entry: dict[str, Any] = {
        "groups": [list(group) for group in groups],
        "strategy": strategy,
    }
    if monolithic:  # one Newton's method per group, with the step's solver settings
        report_entry["tolerance"] = step.solver.relative_tolerance
        report_entry["max_iterations"] = step.solver.max_iterations
        report_entry["linear_solver"] = _linear_report(step.solver, list(blocks.values()))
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
    if not monolithic and settings.acceleration is not CouplingAcceleration.NONE:
        report_entry["acceleration"] = settings.acceleration.value
        if settings.acceleration is CouplingAcceleration.ANDERSON:
            report_entry["history"] = settings.history
    if stepping is not None:
        report_entry["adaptive"] = {
            "accepted": stepping.accepted,
            "rejected": stepping.rejected,
            "failed": stepping.failed,
            "step_min_s": stepping.smallest,
            "step_max_s": stepping.largest,
            "steps_s": list(history),
        }
    affine = {m.label: m.affine.report() for m in members.values() if m.affine is not None}
    if any(counts["jacobian_evaluations"] for counts in affine.values()):
        report_entry["affine"] = affine
    if couplings:
        report_entry["couplings"] = [str(c.label) for c, _ in couplings]
        if powers:
            report_entry["quantities"] = powers.last()
            if transient:
                report_entry["quantity_series"] = powers.report()
    notes = [n for member in members.values() for n in member.context.notes]
    notes += [
        m.system.schur.work.note(m.label)
        for m in members.values()
        if isinstance(m, FieldsMember) and m.system.schur is not None
    ]
    matrices = [(m.label, r) for m in members.values() for r in m.context.matrices]
    constraints = [m.periodic.entry for m in members.values() if m.periodic is not None]
    return ClusterResult(
        results,
        report_entry,
        dynamics,
        stepping,
        list(dict.fromkeys(notes)),
        matrices,
        constraints,
        coupling_tables.departures(),
    )


def _linear_report(solver: SolverSettings, blocks: Sequence[_Block]) -> dict[str, Any]:
    """Return what the manifest records of the monolithic blocks' linear solver and its work.

    The solver (``direct``: LU with MUMPS; ``iterative`` and ``fieldsplit``:
    flexible GMRES with the field split and each block's solver), then the Newton
    iterations of every block system and the linear iterations inside them, in
    total and per Newton iteration.
    """
    entry: dict[str, Any] = {"type": solver.linear_solver.value}
    if solver.linear_solver is LinearSolver.DIRECT:
        entry["method"] = "lu (mumps)"
    elif any(getattr(block, "saddle", None) is not None for block in blocks):  # ADR 0080
        entry["krylov"], entry["preconditioner"] = "fgmres", "block triangle"
    else:
        entry["krylov"] = "fgmres"
        entry["fieldsplit_type"] = solver.split.type.value
        entry["blocks"] = {
            label: name
            for block in blocks
            if block.split is not None
            for label, name in block.split.describe()["blocks"].items()
        }
    newton = sum(block.newton.statistics.iterations for block in blocks)
    linear = sum(block.newton.statistics.linear_iterations for block in blocks)
    entry["newton_iterations"] = newton
    entry["linear_iterations"] = linear
    if newton:
        entry["linear_iterations_per_newton"] = round(linear / newton, 2)
    return entry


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
        msg = f"physics {member.label}: {error}"
        raise PhysicsFailedError(msg, [member.label], error.location) from error


@contextmanager
def _started(members: Sequence[_Member], states: Mapping[str, Any], more: bool) -> Iterator[None]:
    """Give the members' fields values they may have before anything is solved, for a while.

    Those of the start of the step; where nothing gives them, the mean of the prescribed values
    around the solved field, not the zero Newton's method starts from. With ``more`` these are
    raised by 1 % and one unit, so that what depends on a field is seen to. A physics of several
    fields stays at zero, or at one.
    """
    from omphys.infrastructure.fenicsx.backend import VELOCITY_KEY
    from omphys.infrastructure.fenicsx.fields_member import FieldsMember

    kept: dict[Any, Any] = {}
    for member in members:
        functions = [*member.solved_functions, member.u]
        if member.inertia is not None:
            functions.append(member.inertia.velocity)
        kept.update((f, f.x.array.copy()) for f in functions)
    try:
        for member in members:
            if not isinstance(member, FieldsMember):
                given = states.get(member.label)
                member.start(given, states.get(member.label + VELOCITY_KEY))
                if given is None and not member.setup.initial_conditions:
                    _fill_with_prescribed(member)
            if more:
                for function in (*member.solved_functions, member.u):
                    function.x.array[:] = 1.01 * function.x.array + 1.0
        yield
    finally:
        for function, values in kept.items():
            function.x.array[:] = values


def _fill_with_prescribed(member: _Member) -> None:
    """Fill a member's field with the mean of its prescribed values, if it has any. Collective."""
    import numpy as np
    from mpi4py import MPI

    given = []
    for function, bcs in member.prescribed:
        values = np.full(len(function.x.array), np.nan)
        for bc in bcs:
            bc.set(values)
        given.append(values[np.isfinite(values)])
    comm = member.context.mesh.comm
    count = comm.allreduce(sum(map(len, given)), op=MPI.SUM)
    if count:
        total = comm.allreduce(float(sum(values.sum() for values in given)), op=MPI.SUM)
        for function in (*member.solved_functions, member.u):
            function.x.array[:] = total / count


def _accept(group: Sequence[_Member]) -> None:
    """Let each member check its solve against the final fields (:meth:`_Member.accept`)."""
    for member in group:
        try:
            member.accept()
        except SimulationError as error:
            raise SimulationError(f"physics {member.label}: {error}", error.location) from error


def _unsolved(label: str, left: float, data: float) -> NewtonFailedError:
    """Return the error of a field that passed the tests of its group and is no solution."""
    msg = (
        f"physics {label}: {NO_SOLUTION}; {ADVICE_UNSOLVED}; the two residuals are "
        f"{left:.3g} and {data:.3g}"
    )
    return NewtonFailedError(msg, physics=(label,))


def _refuse_unsolved(
    group: Sequence[_Member],
    norms: Mapping[str, float],
    data: Sequence[float],
    floor: float,
) -> None:
    """Refuse fields that stopped changing far from a solution of their equations (ADR 0029).

    A huge Jacobian makes every step tiny, and the round-off of its terms larger than any residual.
    What is left is then compared with the ``data``, the residuals at zero fields (or at the start
    of the instant), and, only if it is larger, with its own round-off.

    Raises
    ------
    NewtonFailedError
        If a residual is larger than its data, and not round-off.
    """
    for member, size in zip(group, data, strict=True):
        left = norms[member.label]
        if (
            left > member.judged(size, floor)[1]
            and worse_than_zero(left, size)
            and not member.is_round_off(left)
        ):
            raise _unsolved(member.label, left, size)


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
        If it does not converge within ``settings.max_iterations`` sweeps, or where it does is no
        solution (:func:`_refuse_unsolved`).
    """
    floor = max(floor, LEAST_NORM)
    zero = [m.residual_norm(at_zero=True) for m in group]
    data = start = _row_scales(zero, lambda: [m.residual_norm() for m in group])
    scales = {m.label: scale for m, scale in zip(group, start, strict=True)}
    settled = False
    norms: dict[str, float] = {}
    residuals: dict[str, float] = {}
    changes: dict[str, float] = {}

    floors: dict[str, float] = {}
    noise: dict[str, float] = {}

    def measure() -> None:
        """Set each residual relative to its scale."""
        for m in group:
            scale, least = m.judged(scales[m.label], floor)
            floors[m.label] = max(least, noise.get(m.label, 0.0), LEAST_NORM)
            residuals[m.label] = norms[m.label] / scale

    def converged() -> bool:
        return all(residuals[k] <= settings.tolerance or norms[k] <= floors[k] for k in norms)

    accelerator = (
        None
        if settings.acceleration is CouplingAcceleration.NONE
        else _Accelerator(group, settings)
    )
    # An accelerated loop takes the plain sweep as its map and mixes after it.
    relaxation = settings.relaxation if accelerator is None else 1.0
    resting: set[str] = set()  # the fields that nothing drives, at zero
    for sweep in range(1, settings.max_iterations + 1):
        for member in group:
            _solve_member(member, relaxation)
        changes = {m.label: m.change() for m in group}
        for m, size in zip(group, zero, strict=True):
            if changes[m.label] == 0.0:
                continue
            resting.discard(m.label)
            if size == 0.0 and changes[m.label] > settings.tolerance and m.rest_if_undriven():
                resting.add(m.label)
        norms = {m.label: m.residual_norm() for m in group}
        measure()
        agree = all(change <= settings.tolerance for change in changes.values())
        if agree and not settled and not converged():
            settled = True  # nothing left to change: the residuals are judged by the data too
            start = _data_scales(
                start, zero, lambda: [m.residual_norm(linearised=True) for m in group]
            )
            scales = {m.label: scale for m, scale in zip(group, start, strict=True)}
            noise = {m.label: m.round_off() for m in group}
            measure()
        done = agree and converged()
        if done:
            shown = reported_residuals(
                [residuals[m.label] for m in group],
                [norms[m.label] for m in group],
                [m.judged(scales[m.label], floor)[0] for m in group],
                settings.tolerance,
                lambda: [m.judged(m.residual_norm(linearised=True), floor)[0] for m in group],
            )
            residuals = {m.label: value for m, value in zip(group, shown, strict=True)}
        statistics.iterations += 1
        statistics.residuals.update(residuals)
        statistics.changes.update(changes)
        progress.emit(
            "coupling_iteration",
            iteration=sweep,
            residual=max(residuals.values(), default=0.0),
            change=max(changes.values(), default=0.0),
        )
        if done:
            statistics.largest = max(statistics.largest, sweep)
            _refuse_unsolved(group, norms, data, floor)
            _accept(group)
            return
        if accelerator is not None:
            accelerator.mix()
            for m in group:
                if m.label in resting:  # not a mixture with what it was before
                    m.rest()
    _accept(group)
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


def _owned(u: Any) -> int:
    """Return the number of owned entries of a function's array (block size included)."""
    index_map = u.function_space.dofmap.index_map
    return int(index_map.size_local * u.function_space.dofmap.index_map_bs)


class _Accelerator:
    r"""Aitken or Anderson acceleration of the segregated fixed point of a group.

    A plain sweep (no relaxation) over the group is the fixed-point map
    :math:`x \mapsto G(x)` of all the group's fields together, :math:`x` the
    fields at the start of the sweep and :math:`f = G(x) - x` the change. After
    a sweep that has not converged, :meth:`mix` replaces the fields by

    - Aitken (Irons and Tuck, 1969; Küttler and Wall, 2008):
      :math:`x_{k+1} = x_k + \omega_k f_k`, with
      :math:`\omega_k = -\omega_{k-1} f_{k-1} \cdot (f_k - f_{k-1}) / |f_k - f_{k-1}|^2`
      and :math:`\omega_0` the ``relaxation``;
    - Anderson (Anderson, 1965; Walker and Ni, 2011), with the differences
      :math:`\Delta x_j, \Delta f_j` of the last ``history`` sweeps as
      columns of :math:`X_k, F_k`:
      :math:`\gamma = \arg\min |f_k - F_k \gamma|` and
      :math:`x_{k+1} = x_k + \beta f_k - (X_k + \beta F_k)\gamma`, with
      :math:`\beta` the ``relaxation``.

    The fields have different units (volt and kelvin for Joule heating), so
    each member's values are divided by the Euclidean norm of its field after
    the first sweep: the inner products then add relative changes, the measure
    the loop's convergence test uses. Both updates are affine combinations of
    iterates whose coefficients add to one, so the Dirichlet values are kept.
    Inner products run over the owned degrees of freedom and are summed over
    the processes, so every process computes the same factors.
    """

    def __init__(
        self,
        group: Sequence[_Member],
        settings: CouplingSettings,
    ) -> None:
        """Start with no history; the scales come from the first sweep."""
        self.group = list(group)
        self.anderson = settings.acceleration is CouplingAcceleration.ANDERSON
        self.relaxation = float(settings.relaxation)
        self.depth = settings.history
        self.owned = [_owned(m.u) for m in self.group]
        self.comm = self.group[0].u.function_space.mesh.comm
        self.scales: list[float] | None = None
        self.omega = self.relaxation
        self.last_start: Any = None
        self.last_change: Any = None
        self.steps: list[Any] = []  # Delta x
        self.changes: list[Any] = []  # Delta f

    def _sum(self, local: Any) -> Any:
        """Sum an array of partial inner products over the processes."""
        import numpy as np
        from mpi4py import MPI

        local = np.ascontiguousarray(local, dtype=float)
        total = np.empty_like(local)
        self.comm.Allreduce(local, total, op=MPI.SUM)
        return total

    def _gather(self, arrays: Sequence[Any]) -> Any:
        """Concatenate the members' owned values, each divided by its scale."""
        import numpy as np

        assert self.scales is not None
        return np.concatenate(
            [a[:n] / scale for a, n, scale in zip(arrays, self.owned, self.scales, strict=True)]
        )

    def mix(self) -> None:
        """Set the start of the next sweep from the last sweeps (see the class docstring)."""
        import numpy as np

        if self.scales is None:
            squares = self._sum(
                [
                    float(np.dot(m.u.x.array[:n], m.u.x.array[:n]))
                    for m, n in zip(self.group, self.owned, strict=True)
                ]
            )
            self.scales = [math.sqrt(v) if v > 0 else 1.0 for v in squares]
        start = self._gather([m.iterate.x.array for m in self.group])
        change = self._gather([m.u.x.array for m in self.group]) - start
        new = self._anderson(start, change) if self.anderson else self._aitken(change, start)
        self.last_start, self.last_change = start, change
        offset = 0
        for member, n, scale in zip(self.group, self.owned, self.scales, strict=True):
            member.u.x.array[:n] = new[offset : offset + n] * scale
            member.u.x.scatter_forward()
            member.tie()  # the start of the step may not have satisfied a periodic condition
            offset += n

    def _aitken(self, change: Any, start: Any) -> Any:
        import numpy as np

        if self.last_change is not None:
            difference = change - self.last_change
            products = self._sum(
                [
                    float(np.dot(self.last_change, difference)),
                    float(np.dot(difference, difference)),
                ]
            )
            if products[1] > 0:
                omega = -self.omega * float(products[0]) / float(products[1])
                if math.isfinite(omega) and omega != 0.0:
                    self.omega = min(max(omega, -AITKEN_LIMIT), AITKEN_LIMIT)
        return start + self.omega * change

    def _anderson(self, start: Any, change: Any) -> Any:
        import numpy as np

        beta = self.relaxation
        if self.last_change is not None:
            self.steps.append(start - self.last_start)
            self.changes.append(change - self.last_change)
            del self.steps[: -self.depth]
            del self.changes[: -self.depth]
        if not self.changes:
            return start + beta * change
        columns = np.array(self.changes).T  # (owned values, history)
        size = columns.shape[1]
        gram = self._sum((columns.T @ columns).ravel()).reshape(size, size)
        right = self._sum(columns.T @ change)
        gamma = np.linalg.lstsq(gram, right, rcond=ANDERSON_RCOND)[0]
        steps = np.array(self.steps).T
        return start + beta * change - (steps + beta * columns) @ gamma


def _current(member: _Member) -> Callable[[], Any]:
    """Return a function giving the member's current solution (the implicit coupling reads it)."""
    return lambda: member.shown


def _march_adaptive(
    step: Transient,
    members: Sequence[_Member],
    advance: Callable[[float, float, float], None],
    accepted: Callable[[], None],
    write: Callable[[float], None],
    theta: float,
    continuation: Callable[[bool], None],
    history: list[float],
) -> StepStatistics:
    r"""March a coupled transient step with adaptive steps (ADR 0023 on the whole group).

    Each attempt from :math:`t` with step :math:`h` solves the cluster (the
    segregated loop or the monolithic Newton's method, as for a fixed step)
    once with :math:`h` and twice with :math:`h/2`, from the same start. The
    error of member :math:`i` is ADR 0023's estimate on its own field,

    .. math::

        e_i = \frac{\|u_{i,h/2} - u_{i,h}\|_\infty / (2^p - 1)}
                   {\max(\|u_{i,h/2}\|_\infty, \|u_i(t)\|_\infty)
                    + \text{atol} / \text{tol}}

    and the step's error is :math:`\max_i e_i`. Each field is measured on its
    own scale, in its own unit: one norm over the concatenated values would let
    the larger number (a temperature of 300 K) hide the error of the smaller
    (a potential of a few millivolts). The maximum (a weighted maximum norm
    with one weight per field, as SUNDIALS weights per component) asks every
    field to meet the tolerance; the quasi-static members (no time derivative)
    are measured too, since their error at :math:`t + h` is what the
    time-dependent fields' error makes of them. ``absolute_tolerance`` is in
    the unit of its field: with fields of several units it bounds those of its
    unit only, the others being measured relative to their size.

    A member solved with inertia (generalized-alpha, ADR 0028) is measured by
    the Zienkiewicz-Xie estimate of the attempt with :math:`h`, as
    :func:`~omphys.infrastructure.fenicsx.transient._march_second_order` does
    for a lone physics,

    .. math::

        e_i = \frac{h^2 |\beta - 1/6| \, \|a_{i,n+1} - a_{i,n}\|_\infty}
                   {\max(\|u_{i,n+1}\|_\infty, \|u_{i,n}\|_\infty)
                    + \text{atol} / \text{tol}}.

    When every other member is quasi-static, that one solve is the attempt (no
    halves; the quasi-static fields follow the inertial ones and are not
    measured) and the order is 2. When a member has a first time derivative,
    the halves are solved as above for the others, the accepted state is the
    halves' (the inertial members' estimate, of a step :math:`h`, is then on
    the safe side) and the order is that of the first-order scheme. A rejected
    or failed attempt also restores the velocities, accelerations, work and
    dissipation of the inertial members.

    The rest is :func:`~omphys.infrastructure.fenicsx.transient._march_adaptive`:
    the controller, the output instants hit exactly, the backward Euler start
    of Crank-Nicolson, a failed solve (Newton, the linear solver or the
    segregated loop not converging) retried with a quarter of the step, and
    Newton's continuation off except for one last attempt at ``min_step``.
    ``history`` receives the accepted steps, in s.

    Raises
    ------
    SimulationError
        If the step falls below ``min_step``.
    """
    import numpy as np
    from mpi4py import MPI

    assert step.adaptive is not None
    span = step.span
    controller = StepController.over(step.adaptive, span)
    inertial = [m for m in members if m.inertia is not None]
    # Step doubling for the others, all of them (quasi-static ones too) when a member has a
    # first time derivative; with only inertial members (and quasi-static ones), one solve.
    first_order = any(not m.quasi_static and m.inertia is None for m in members)
    doubled = [m for m in members if m.inertia is None] if first_order or not inertial else []
    owned = {m.label: _owned(m.u) for m in members}
    comm = members[0].u.function_space.mesh.comm
    floors = {}  # absolute tolerance of each member, in SI: only in its own unit
    for m in members:
        bound = step.adaptive.for_unit(m.variable.unit).absolute_tolerance
        floors[m.label] = 0.0 if bound is None else bound.si_value

    def values() -> list[Any]:
        return [m.u.x.array[: owned[m.label]].copy() for m in doubled]

    def snapshot() -> tuple[list[Any], list[tuple[Any, Any, tuple[float, float, float, float]]]]:
        rates = [m.inertia.motion for m in inertial if m.inertia is not None]
        return [m.values() for m in members], rates

    def restore(
        saved: tuple[list[Any], list[tuple[Any, Any, tuple[float, float, float, float]]]],
    ) -> None:
        fields, rates = saved
        for member, arrays in zip(members, fields, strict=True):
            member.restore(arrays)
        for member, motion in zip(inertial, rates, strict=True):
            assert member.inertia is not None
            member.inertia.motion = motion

    def zienkiewicz_xie(
        saved: tuple[list[Any], list[tuple[Any, Any, tuple[float, float, float, float]]]],
    ) -> list[Any]:
        """Largest change of acceleration and size of the displacement of each inertial member."""
        fields = dict(zip((m.label for m in members), saved[0], strict=True))
        result = []
        for member, (_, a0, _) in zip(inertial, saved[1], strict=True):
            assert member.inertia is not None
            n = owned[member.label]
            change = member.inertia.acceleration.x.array[:n] - a0[:n]
            assert member.forms is not None
            change[prescribed(member.forms.bcs, n)] = 0.0
            result += [
                np.max(np.abs(change), initial=0.0),
                max(
                    np.max(np.abs(member.measured(member.u.x.array)), initial=0.0),
                    np.max(np.abs(member.measured(fields[member.label][0])), initial=0.0),
                ),
            ]
        return result

    startup = STARTUP_STEPS if theta != 1 else 0
    times = span.times
    last = len(times) - 1
    now = times[0]
    rescue = False  # the continuation's one attempt at min_step
    continuation(False)
    try:
        for number, target in enumerate(times[1:], start=1):
            while now < target:
                new = controller.propose(now, target)
                progress.warn_once(controller.dragging())
                dt = new - now
                weight = 1.0 if controller.statistics.accepted < startup else theta
                order = 1 if weight == 1 and doubled else 2
                start = snapshot()
                begin = values()
                try:
                    advance(new, dt, weight)
                    accelerations = zienkiewicz_xie(start)
                    coarse = values()
                    if doubled:
                        restore(start)
                        advance(now + dt / 2, dt / 2, weight)
                        advance(new, dt / 2, weight)
                except SimulationError as error:
                    restore(start)
                    controller.fail(dt)
                    if controller.exhausted and not rescue:
                        rescue = True
                        continuation(True)
                        controller.step = controller.min_step
                        continue
                    if controller.exhausted:
                        msg = controller.why_stopped(now, failure=error)
                        raise SimulationError(msg, error.location) from error
                    continue
                if rescue:
                    rescue = False
                    continuation(False)
                fine = values()
                local = np.array(
                    [
                        value
                        for f, c, b in zip(fine, coarse, begin, strict=True)
                        for value in (
                            np.max(np.abs(f - c), initial=0.0),
                            max(np.max(np.abs(f), initial=0.0), np.max(np.abs(b), initial=0.0)),
                        )
                    ]
                    + accelerations
                )
                norms = np.empty_like(local)
                comm.Allreduce(local, norms, op=MPI.MAX)
                errors = [
                    controller.relative_error(
                        float(norms[2 * i]) / (2**order - 1),
                        float(norms[2 * i + 1]),
                        floors[member.label],
                    )
                    for i, member in enumerate(doubled)
                ]
                shift = 2 * len(doubled)
                for i, member in enumerate(inertial):
                    assert member.inertia is not None
                    factor = abs(member.inertia.beta - 1 / 6)
                    errors.append(
                        controller.relative_error(
                            dt**2 * factor * float(norms[shift + 2 * i]),
                            float(norms[shift + 2 * i + 1]),
                            floors[member.label],
                        )
                    )
                error_estimate = max(errors)
                if controller.judge(dt, error_estimate, order):
                    now = new
                    history.append(dt)
                    progress.time_step(controller.statistics.accepted, None, now, dt, times[-1])
                    accepted()
                    continue
                restore(start)
                if controller.exhausted:
                    msg = controller.why_stopped(now, error=error_estimate)
                    raise SimulationError(msg)
            if number % step.output_every == 0 or number == last:
                write(target)
    finally:
        continuation(True)
    return controller.statistics


def _support_check(member: _Member) -> SupportCheck | None:
    """Return the check of the supports of a member solved without inertia (:mod:`.supports`).

    See :meth:`_Member.supports`; a coupling that holds the member only through another
    field would not be seen.
    """
    hook = getattr(member.formulation, "rigid_motions", None)
    if hook is None or not member.quasi_static:
        return None
    return member.supports(hook(member.context, member.setup))


class _MemberParts:
    """Checks the levels of the weakly held parts of a member (:mod:`.floating_parts`).

    The matrix is that of the member alone, assembled at its solution. It is looked at after the
    first solve and, where that showed nothing, after the last one; in between only a member with
    such parts is measured.
    """

    def __init__(self, member: _Member, options: Mapping[str, Any]) -> None:
        from omphys.infrastructure.fenicsx.broken_member import BrokenMember
        from omphys.infrastructure.fenicsx.fields_member import FieldsMember
        from omphys.infrastructure.fenicsx.mixed_member import MixedMember

        self._member = member
        self.label = member.label
        self._parts: FloatingParts | None = None
        self._has = False
        self._looked = False
        self._starting = isinstance(member.step, Transient) and not member.quasi_static
        # a system of several fields has no level of its own to measure
        if isinstance(member, FieldsMember | MixedMember) or member.inertia is not None:
            return
        broken = isinstance(member, BrokenMember)
        self._parts = floating_parts(
            member.context,
            member.residual,
            member.solutions if isinstance(member, BrokenMember) else [member.u],
            options,
            member.periodic,
            member.broken.parent_cells if isinstance(member, BrokenMember) else (),
            correct=False,
            adds_up=not member.quasi_static and not broken,
        )

    def check(self, last: bool = False) -> None:
        """Measure the present solution, at the ``last`` instant if not yet. Collective."""
        if self._starting:  # the initial value: nothing was solved
            self._starting = False
            return
        if self._parts is None or (self._looked and self._has == last):
            return
        self._looked = True
        from dolfinx.fem.petsc import assign

        newton = self._member.newton
        assert newton is not None
        problem = newton.problem
        if self._member.periodic is not None:
            copy_owned(self._member.unknown, self._member.u)
        assign(newton.u, problem.x)
        problem.solver.computeJacobian(problem.x, problem.A)
        try:
            self._parts.settle(*newton_system(newton))
        except SimulationError as error:
            raise SimulationError(f"physics {self._member.label}: {error}") from error
        self._has = self._parts.found

    def explain(self) -> str:
        """Return what to say of a solve of the member that Newton's method gave up. Collective."""
        newton = self._member.newton
        if self._parts is None or newton is None:
            return ""
        problem = newton.problem
        try:
            problem.solver.computeJacobian(problem.x, problem.A)
        except SimulationError:  # no value of the coefficients there
            return ""
        return self._parts.explain(problem.solver.getJacobian()[1])


def _require_level(
    member: _Member,
    members: Mapping[str, _Member],
    groups: Sequence[tuple[str, ...]],
    strategy: str,
) -> None:
    """Raise if nothing fixes the value of a part of a scalar member (:mod:`.level_support`).

    Members solved one at a time each need it. In one system the balance of a member may be held
    through the unknown of another, which the check is told.
    """
    if not member.setup.interface.level_advice:
        return
    others: list[Any] = []
    if strategy == CouplingStrategy.MONOLITHIC.value:
        [group] = [g for g in groups if member.label in g]
        for label in group:
            if label != member.label:
                others += [members[label].u, *members[label].solved_functions]
    try:
        require_level(member.context, member.level_blocks(), others)
    except SimulationError as error:
        raise SimulationError(f"physics {member.label}: {error}") from error


def _require_supports(member: _Member, check: SupportCheck) -> None:
    """Raise if a rigid motion of a member is free at the present time; note a warning once."""
    try:
        warning = check()
    except SimulationError as error:
        raise SimulationError(f"physics {member.label}: {error}") from error
    note = f"physics {member.label}: {warning}"
    if warning is not None and note not in member.context.notes:
        member.context.notes.append(note)


def _check_broken(
    model: SimulationModel, label: str, groups: Sequence[tuple[str, ...]], strategy: str
) -> None:
    """Refuse a field broken on contact interfaces where the cluster cannot solve it.

    Raises
    ------
    SimulationError
        In a monolithic group, with state variables, or bound to a coupling whose terms do
        not say they take such a field (``supports_contact``,
        :class:`~.coupling.FenicsxCoupling`).
    """

    def takes(interface: CouplingInterface) -> bool:
        return bool(getattr(load_coupling(str(interface.name)), "supports_contact", False))

    if refusal := model.broken_group_refusal(label, groups, CouplingStrategy(strategy)):
        raise SimulationError(refusal)  # the validation says it too
    if refusal := model.broken_states_refusal(label):  # the validation too
        raise SimulationError(refusal)
    for refusal in model.broken_coupling_refusals(label, takes):  # and it, where declared
        raise SimulationError(refusal)


def _terms_by_row(
    terms_of: Any, group: CoupledGroup, coupling: Any, members: Mapping[str, _Member]
) -> list[tuple[CouplingTerm, int | None]]:
    """Return a coupling's terms, each with the row of its physics' residual it goes to.

    A physics with a broken field has one row per continuity group: the coupling is
    asked for its terms once per group, seeing that group's part (``written_parts``).
    A source into a physics with streamline stabilisation is tested with its perturbation too.
    """

    def whole(term: CouplingTerm, part: RolePart) -> CouplingTerm:
        member = members.get(part.label)
        if member is None or not isinstance(member.formulation, TakesStreamlineTest):
            return term
        form = member.formulation.with_coupling_source(
            part.context, member.setup, term.form, part.test
        )
        return CouplingTerm(term.role, form)

    placed: list[tuple[CouplingTerm, int | None]] = []
    several: dict[str, list[tuple[int | None, RolePart]]] = {}
    for role, part in group.roles.items():
        if part.label in members and contact_interfaces(members[part.label].setup):
            several[role] = members[part.label].written_parts()
    placed += [
        (whole(t, group[t.role]), None)
        for t in terms_of.terms(group, coupling)
        if t.role not in several
    ]
    for role in (slot.name for slot in coupling.written_slots):
        for row, part in several.get(role, []):
            seen = CoupledGroup({**group.roles, role: part}, group.fields)
            placed += [
                (whole(t, part), row) for t in terms_of.terms(seen, coupling) if t.role == role
            ]
    return placed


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
    fields = {**frozen, **{name: u for m in members.values() for name, u in m.solved.items()}}
    for member in members.values():
        for coupling in model.couplings_into(member.label):
            if str(coupling.label) in seen:
                continue
            seen.add(str(coupling.label))
            roles: dict[str, RolePart] = {}
            for slot in coupling.slots:
                role, label = slot.name, str(slot.physics)
                if label in members:
                    part = members[label]
                    assert part.forms is not None
                    space = part.forms.space
                    field_now = part.solved[part.field_name]
                    roles[role] = RolePart(
                        label, part.context, field_now, ufl.TestFunction(space), space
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
                context.fields = _others(fields, (own,))
                roles[role] = RolePart(
                    label,
                    context,
                    result,
                    ufl.TestFunction(result.function_space),
                    result.function_space,
                )
            group = CoupledGroup(roles, dict(fields))
            terms_of = load_coupling(str(coupling.interface.name))
            try:
                placed = _terms_by_row(terms_of, group, coupling, members)
            except SimulationError as error:
                raise SimulationError(
                    f"coupling {coupling.label}: {error}", error.location
                ) from error
            # A physics held at the result of an earlier step has no equation here.
            placed = [(t, row) for t, row in placed if str(coupling.physics_of(t.role)) in members]
            terms = [term for term, _ in placed]
            for term, row in placed:
                members[str(coupling.physics_of(term.role))].add_coupling(term.form, row)
            energy_of = getattr(terms_of, "zero_field_energy", None)
            dynamic = {t.role for t in terms if members[str(coupling.physics_of(t.role))].dynamic}
            if energy_of is not None and dynamic:
                for energy in energy_of(group, coupling):
                    if energy.role not in dynamic:
                        continue
                    receiver = members[str(coupling.physics_of(energy.role))]
                    receiver.zero_energies.append(energy.form)
                    receiver.stored.extend(t.form for t in terms if t.role == energy.role)
            done.append((coupling, group))
    return done


def _state_series(
    model: SimulationModel,
    context: FenicsxContext,
    setup: PhysicsSetup,
    output_dir: Path,
    name: str,
    unit: str,
    regions: tuple[Any, ...],
    stem: str,
) -> RegionSeries | None:
    """Region aggregates of a user's state variable, if asked for (ADR 0041, ADR 0042)."""
    if not model.output.aggregates(name):
        return None
    return RegionSeries(
        model, context, setup, name, unit, output_dir, stem, regions=regions, integrals=False
    )
