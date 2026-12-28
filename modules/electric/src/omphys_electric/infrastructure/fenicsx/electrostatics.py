r"""Electrostatics for FEniCSx (ADR 0049).

Weak form, for :math:`V` in V and every test function :math:`v` vanishing
where the potential is fixed:

.. math::

    \int_\Omega \varepsilon_0 \varepsilon_r \nabla V \cdot \nabla v \, dx
    = \int_\Omega \rho_v v \, dx
    + \sum_{\text{outer}} \int_{\Gamma} \rho_s v \, ds
    + \sum_{\text{interface}} \int_{\Gamma} \rho_s v \, dS

with :math:`\varepsilon_0 \varepsilon_r` the permittivity (F/m), :math:`\rho_v`
the space charge density (C/m³) and :math:`\rho_s` the surface charge density
(C/m²). Integrating by parts leaves :math:`\int (\varepsilon \nabla V \cdot
\mathbf{n}) v \, ds` with :math:`\varepsilon \nabla V \cdot \mathbf{n} =
-\mathbf{D} \cdot \mathbf{n}`: on an outer boundary :math:`-\mathbf{n} \cdot
\mathbf{D} = \rho_s`, and on an interface the jump of the normal displacement is
:math:`\rho_s` (the potential stays continuous, so :math:`v` is one-valued there).
Boundaries without a condition have :math:`\mathbf{n} \cdot \mathbf{D} = 0`
(``zero_charge``). On ``2d_axisymmetric`` models the context's measures carry the
weight :math:`2 \pi r`.

A permittivity that reads the potential (a table or an expression of it or of
its gradient) or the time goes to the residual, :math:`\int \varepsilon(V)
\nabla V \cdot \nabla v \, dx`, and the backend uses Newton's method; so does a
space charge density that reads the potential. The permittivity helper is the
one of ``electric_currents`` (:meth:`ElectricFenicsxFormulation.permittivity`).

**Floating conductors** (``floating_potential``, ADR 0049, decision 4): for a
permittivity that does not read the potential the problem is linear, and with
:math:`n` floating conductors

.. math::

    V = V_0 + \sum_{k=1}^{n} V_{f,k} \varphi_k ,

where :math:`V_0` solves the model with every floating conductor at 0 V and
:math:`\varphi_k` solves it with conductor :math:`k` at 1 V, the other floating
conductors and the fixed boundaries at 0 V and no charges. The consistent charges
(below) are linear in the unknowns, :math:`Q_k = Q_{0,k} + \sum_j C_{kj}
V_{f,j}`, and :math:`C V_f = Q - Q_0` gives the potentials: :math:`n + 1` solves
with one matrix and one LU factorisation, before the forms are returned; the
backend then solves the model with each floating conductor at its potential,
which is :math:`V` above, and reports its charge (:math:`Q` to the solver's
tolerance). Each :math:`V_f` goes to the run's notes.

In a transient step with data that vary in time, the potentials are computed at each
instant (:class:`_MovingPotentials`). :math:`C` does not change, and :math:`Q_0(t)` needs no
solve: with :math:`\psi_k` the solution without charges held at conductor :math:`k`'s
share of the charge of each node (1 on the conductor, 0 on the other held boundaries), and
:math:`A` the symmetric matrix before the conditions are applied,

.. math::

    Q_{0,k}(t) = \psi_k \cdot (A V_0 - L(t)) = (A \psi_k) \cdot g(t) - \psi_k \cdot L(t) ,

since :math:`A \psi_k` is zero off the held nodes, where :math:`V_0` is the given
:math:`g(t)`. That is one load vector per instant.

**Thin dielectric layers** (``thin_dielectric_layer``, thickness :math:`d`, relative
permittivity :math:`\varepsilon_l`) break the potential on an interface between a
first region :math:`a` and a second :math:`b`, as a contact resistance does for
``electric_currents`` (ADR 0020): one potential per continuity group, coupled by

.. math::

    \int_\Gamma c_l (V_a - V_b)(v_a - v_b) \, dS, \qquad
    c_l = \varepsilon_0 \varepsilon_l / d ,

so the normal displacement is continuous and equal to :math:`c_l (V_a - V_b)` from
:math:`a` into :math:`b`. The energy stored in the layer, :math:`\tfrac12 \int_\Gamma
c_l (V_a - V_b)^2 dS`, is the boundary quantity ``layer_energy``. With floating
conductors or terminals, the superposition above runs on the block system of every
group: the charge of a conductor is the sum over the groups it touches.

With ``options: {maxwell_force: conductors}``, the boundary quantities
``maxwell_force_x``, ``_y``, ``_z`` give the electrostatic force on each conductor
(:mod:`~omphys_electric.infrastructure.fenicsx.maxwell_force`), and with ``bodies`` the
region quantities of the same names give the force on each of these groups of dielectric
regions.

**Outputs.** The boundary quantity ``charge`` (C; C/m on plane 2D models, per unit
depth; C/m² in 1D, per unit area), on every named boundary: the consistent
(residual-based) charge, :math:`Q = -\int_\Gamma \mathbf{D} \cdot \mathbf{n} \,
ds` with :math:`\mathbf{n}` the outward normal of the dielectric, the charge on
the electrode; on a boundary with a surface charge, the charge given there. The
derived fields ``electric_field`` :math:`\mathbf{E} = -\nabla V` (V/m),
``electric_field_norm`` (V/m), ``electric_displacement`` :math:`\mathbf{D} =
\varepsilon_0 \varepsilon_r \mathbf{E}` (C/m²) and ``electric_energy_density``
:math:`w = \tfrac12 \mathbf{E} \cdot \mathbf{D}` (J/m³); the region quantity
``electric_energy`` :math:`W = \tfrac12 \int \mathbf{E} \cdot \mathbf{D} \, dx`
per region and in total (J; J/m on plane 2D models). With a permittivity that
reads the field, :math:`\tfrac12 \mathbf{E} \cdot \mathbf{D}` is the stored
energy only for a linear medium (ADR 0049, open question 3).

dolfinx, ufl and petsc4py are imported inside the methods.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from weakref import WeakKeyDictionary

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import Dependence, Expression
from omphys.domain.physics import BoundaryCondition, PhysicsSetup
from omphys.domain.shared import Identifier, Quantity
from omphys.domain.study import Stationary
from omphys.infrastructure.fenicsx import (
    BoundaryIntegrand,
    BoundaryReaction,
    DerivedField,
    FenicsxContext,
    LinearForms,
    MatrixReport,
    NonlinearTerms,
    StateQuantity,
)
from omphys.infrastructure.fenicsx.blocks import (
    BrokenField,
    GroupContext,
    add_forms,
    bcs_by_block,
    block_action,
    split_blocks,
)
from omphys.infrastructure.fenicsx.coupling import RegionIntegrand
from omphys.infrastructure.fenicsx.direct import retry_with_more_memory
from omphys_electric.domain.electrostatics import (
    FIXED,
    FLOATING,
    LAYER,
    ON_OUTER_FACES,
    linear_superposition,
    provisional_reads,
    terminal_of,
    terminals,
)
from omphys_electric.domain.force_permittivity import reports_forces
from omphys_electric.infrastructure.fenicsx.formulation import (
    PERMITTIVITY,
    VACUUM_PERMITTIVITY,
    ElectricFenicsxFormulation,
    _guess,
    project,
)
from omphys_electric.infrastructure.fenicsx.maxwell_force import (
    body_forces,
    check_permittivity,
    conductor_forces,
)

CHARGE_UNITS = {"m^2": "C", "m": "C/m", "1": "C/m^2"}
"""Unit of the boundary charge, by the unit of the boundary measure."""
ENERGY_UNITS = {"m^3": "J", "m^2": "J/m", "m": "J/m^2"}
"""Unit of the electric energy, by the unit of the volume measure."""
LAYER_ENERGY_UNITS = {"m^2": "J", "m": "J/m", "1": "J/m^2"}
"""Unit of the energy stored in a thin layer, by the unit of the boundary measure."""
CAPACITANCE_UNITS = {"m^2": "F", "m": "F/m", "1": "F/m^2"}
"""Unit of the capacitance matrix, by the unit of the boundary measure."""
CAPACITANCE = "capacitance_matrix"
"""Name of the matrix: manifest ``engine.matrices``, file ``*_capacitance_matrix.csv``."""
ENCLOSED = 1e-9
"""Relative row sum below which two terminals have no capacitance to ground (round-off)."""
SINGULAR = 1e12
"""Largest condition number accepted for the matrix of the floating conductors."""


def _field(setup: PhysicsSetup) -> str:
    """Name of the solved field (``electric_potential``, unless the model renames it)."""
    return str(setup.interface.variables[0].name)


def _reads_field(value: Any, field: str) -> bool:
    """Whether a parameter value is an expression or table that reads ``field``."""
    return isinstance(value, Expression) and field in value.fields


def _moving(setup: PhysicsSetup) -> bool:
    """Whether a value of the conditions or sources may change during a transient step."""
    changing = {Dependence.TIME, Dependence.FIELD}
    given = [c.parameters for c in setup.boundary_conditions]
    given += [s.parameters for s in setup.sources]
    return any(changing & value.depends_on() for p in given for _, value in p.varying)


@dataclass(slots=True)
class _Held:
    """Potentials of the floating conductors, and what holds them in the forms."""

    potentials: list[float]
    """One per conductor, in V, at the present time."""
    functions: list[list[Any]] | None = None
    """The functions of each conductor's conditions, if the potentials change in the step."""

    def condition(self, index: int, space: Any, dofs: Any) -> Any:
        """Return the condition that holds conductor ``index`` on ``dofs`` of ``space``."""
        from dolfinx import default_scalar_type, fem

        potential = self.potentials[index]
        if self.functions is None:
            return fem.dirichletbc(default_scalar_type(potential), dofs, space)
        prescribed = fem.Function(space)
        prescribed.x.array[:] = potential
        self.functions[index].append(prescribed)
        return fem.dirichletbc(prescribed, dofs)

    def set(self, potentials: Sequence[float]) -> None:
        """Change the potentials (V) and write them into the conditions."""
        self.potentials = list(potentials)
        for value, functions in zip(potentials, self.functions or (), strict=True):
            for prescribed in functions:
                prescribed.x.array[:] = value


@dataclass(frozen=True, slots=True)
class _Part:
    """The forms on one context (the whole mesh or a continuity group), before superposition."""

    forms: LinearForms
    nonlinear: bool
    """Whether the permittivity goes to Newton's residual."""
    charged: bool
    """Whether a space charge density reads the potential."""


class ElectrostaticsFenicsxFormulation:
    """Lagrange finite elements for electrostatics.

    Parameters
    ----------
    degree : int or None, optional
        Fixed polynomial degree of the potential, which then ignores the
        model's (for scripts and tests that build forms by hand). ``None``
        (the default, and the published formulation) follows the model.
    """

    supports_axisymmetric = True
    """The forms hold on 2d_axisymmetric models (gradients only, weighted measures)."""

    def __init__(self, degree: int | None = None) -> None:
        """Store the fixed element degree, if any."""
        if degree is not None and degree < 1:
            msg = f"degree must be at least 1, got {degree}"
            raise ValueError(msg)
        self.degree = degree
        self._superposed: WeakKeyDictionary[BrokenField, _Held] = WeakKeyDictionary()
        # potentials of the floating conductors of a broken field, from its first group's call

    def element_degree(self, context: FenicsxContext) -> int:
        """Degree of the potential: the fixed one, or else the model's."""
        return self.degree if self.degree is not None else context.degree

    def stationary(self, context: FenicsxContext, setup: PhysicsSetup) -> LinearForms:
        """Build ``a(V, v) = L(v)`` and the fixed-potential conditions.

        A permittivity or a space charge that reads the potential (or a permittivity
        that reads the time) is left to :meth:`nonlinear`. Floating conductors are
        solved here by superposition and enter as fixed potentials, computed again at each
        instant of a transient step whose data vary (``context.follow``). Thin layers are
        left to :meth:`contact`; the backend then calls this once per continuity group,
        and the first call solves the superposition on the groups together.

        Raises
        ------
        SimulationError
            For an unknown condition, a floating conductor that cannot be solved, or a
            permittivity for which ``maxwell_force`` does not hold.
        """
        part = self._part(context, setup)
        floating = [c for c in setup.boundary_conditions if str(c.type) == FLOATING]
        if not floating and not terminals(setup):
            return part.forms
        if not isinstance(context, GroupContext):
            held = self._superpose(context, setup, [context], [part], floating)
        elif context.index == 0 or context.broken not in self._superposed:
            broken = context.broken
            parts = [
                part if group is context else self._part(group, setup) for group in broken.contexts
            ]
            held = self._superpose(broken.parent, setup, broken.contexts, parts, floating)
            self._superposed[broken] = held
        else:
            held = self._superposed[context.broken]
        space = part.forms.space
        for index, condition in enumerate(floating):
            dofs = context.boundary_dofs(space, condition.boundaries)
            part.forms.bcs.append(held.condition(index, space, dofs))
        return part.forms

    def _part(self, context: FenicsxContext, setup: PhysicsSetup) -> _Part:
        """Build the forms on one context, without the floating conductors' potentials."""
        import ufl
        from dolfinx import default_scalar_type, fem

        field = _field(setup)
        space = context.function_space(("Lagrange", self.element_degree(context)))
        u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        dx = context.dx()
        zero = fem.Constant(context.mesh, default_scalar_type(0.0))
        nonlinear = context.material_nonlinear(PERMITTIVITY, field)
        if nonlinear:
            a: Any = zero * u * v * dx  # eps(V, |grad V|, t, ...) is in :meth:`nonlinear`
        else:
            eps = ElectricFenicsxFormulation.permittivity(context, {})  # or a tensor (ADR 0048)
            a = ufl.inner(eps * ufl.grad(u), ufl.grad(v)) * dx
        rhs: Any = zero * v * dx
        bcs: list[Any] = []
        if reports_forces(setup) or setup.bodies:
            check_permittivity(context, setup, PERMITTIVITY)
        outer = {str(name) for name in context.outer_faces()}
        for condition in setup.boundary_conditions:
            kind = str(condition.type)
            p = condition.parameters
            if kind == "electric_potential":
                bcs.append(context.dirichlet(space, condition.boundaries, p.value(kind)))
            elif kind == "ground":
                bcs.append(context.dirichlet(space, condition.boundaries, Quantity.of(0, "V")))
            elif kind == "zero_charge":
                continue  # the natural condition
            elif kind == "surface_charge_density":
                rho_s = context.value(p.value(kind))
                on_outer = [b for b in condition.boundaries if str(b) in outer]
                inner = [b for b in condition.boundaries if str(b) not in outer]
                if on_outer:
                    rhs += rho_s * v * context.ds(on_outer)
                inner = _inside(context, inner)
                if inner:  # V is continuous: v('+') = v('-')
                    rhs += rho_s * v("+") * context.dS(inner)
            elif kind == FLOATING:
                continue  # in :meth:`stationary`, once its potential is known
            elif kind == LAYER:
                continue  # in :meth:`contact`
            else:
                msg = (
                    f"physics {setup.label}: boundary condition {kind} is not supported by "
                    "the FEniCSx electrostatics formulation"
                )
                raise SimulationError(msg)
        charged = False
        for source in setup.sources:
            value = source.parameters.value("space_charge_density")
            if _reads_field(value, field):
                charged = True  # in :meth:`nonlinear`
                continue
            rhs += context.value(value) * v * context.dx(source.regions)
        return _Part(LinearForms(field, space, a, rhs, bcs), nonlinear, charged)

    def _superpose(
        self,
        context: FenicsxContext,
        setup: PhysicsSetup,
        contexts: Sequence[FenicsxContext],
        parts: Sequence[_Part],
        floating: Sequence[BoundaryCondition],
    ) -> _Held:
        """Return the floating conductors' potentials; report the capacitance matrix.

        ``context`` is the physics', which takes the matrix and the notes; ``contexts`` and
        ``parts`` are its continuity groups', or itself and its own part without thin layers.

        Raises
        ------
        SimulationError
            For a nonlinear problem, a value that reads a field solved in the same step,
            periodic sides, a conductor inside the physics' regions, or a singular matrix.
        """
        import ufl

        for rule in (provisional_reads, linear_superposition):  # the validation's rules
            for finding in rule(context.model, setup, context.step):
                raise SimulationError(
                    finding.message, finding.path
                )  # the solver names the physics
        named = terminals(setup)
        if any(part.nonlinear or (floating and part.charged) for part in parts):
            msg = (
                f"physics {setup.label}: a floating_potential or a terminal needs a linear "
                "problem (ADR 0049, open question 2)"
            )
            raise SimulationError(msg)
        outer = {str(name) for name in context.outer_faces()}
        for condition in floating:
            _refuse_inner("floating_potential", condition.boundaries, outer)
        for name, boundaries in named:
            _refuse_inner(f"terminal {name}", boundaries, outer)
        spaces = [part.forms.space for part in parts]
        by_region = {
            region: space
            for group, space in zip(contexts, spaces, strict=True)
            for region in group.regions()
        }
        blocks = split_blocks(
            self.contact(context, setup, by_region),
            [ufl.TrialFunction(space) for space in spaces],
            [ufl.TestFunction(space) for space in spaces],
        )
        for i, part in enumerate(parts):
            blocks[i][i] = add_forms(part.forms.a, blocks[i][i])
        fixed = [c for c in setup.boundary_conditions if str(c.type) in FIXED]
        bcs = [bc for part in parts for bc in part.forms.bcs]
        solves = _UnitSolves(contexts, spaces, blocks, [*fixed, *floating], bcs)
        potentials: list[float] = []
        charges: list[float] = []
        follower: _MovingPotentials | None = None
        try:
            if named:
                report = _capacitance_matrix(
                    solves, named, floating, CAPACITANCE_UNITS[context.boundary_measure_unit]
                )
                context.matrices.append(report)
                listing = ", ".join(report.rows)
                context.notes.append(
                    f"physics {setup.label}: capacitance matrix of {listing} in {report.unit} "
                    f"(symmetry error {report.extra['symmetry_error']:.1e}), written to "
                    f"the run's {CAPACITANCE}.csv"
                )
            if floating:
                loads = [part.forms.L for part in parts]
                given = _Charges(context, floating)
                capacitance, potentials = _floating_potentials(
                    solves, loads, bcs, floating, given.now()
                )
                charges = given.now()
                if not isinstance(context.step, Stationary) and _moving(setup):
                    follower = _MovingPotentials(solves, loads, bcs, floating, capacitance, given)
        finally:
            solves.destroy()
        held = _Held(potentials, None if follower is None else [[] for _ in floating])
        when = "" if follower is None else f" at t = {float(context.time.value)!r} s"
        notes = _note(setup, context, floating, potentials, charges, when)
        context.notes.extend(notes)
        if follower is not None:
            context.follow(follower.bind(held, setup, notes))
        return held

    def contact(
        self, context: FenicsxContext, setup: PhysicsSetup, spaces: Mapping[Identifier, Any]
    ) -> Any:
        """Build ``c_l (V_a - V_b)(v_a - v_b) dS`` over every thin dielectric layer.

        ``V_a``, ``v_a`` live in the space of the interface's first region (its
        ``'+'`` side in :meth:`FenicsxContext.dS`), ``V_b``, ``v_b`` in that of the
        second; ``c_l = eps_0 eps_l / d`` in F/m^2. ``None`` without layers.
        """
        import ufl

        form: Any = None
        for name, c_l in _layers(context, setup).items():
            first, second = context.interface_sides(name)
            v_a, w_a = ufl.TrialFunction(spaces[first]), ufl.TestFunction(spaces[first])
            v_b, w_b = ufl.TrialFunction(spaces[second]), ufl.TestFunction(spaces[second])
            jump = (v_a("+") - v_b("-")) * (w_a("+") - w_b("-"))
            term = c_l * jump * context.dS([name])
            form = term if form is None else form + term
        return form

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Build the terms that read the potential: ``eps(V)`` and ``rho_v(V)``.

        ``eps(V) grad V . grad v dx`` for a permittivity in the residual
        (``FenicsxContext.material_nonlinear``) and ``-rho_v(V) v dx`` for a space
        charge density that reads the potential. ``None`` when there is neither.
        Newton starts from the mean of the constant potentials given in the
        conditions (ground counts as 0 V), or else from 0 V.
        """
        import ufl

        field = _field(setup)
        v = ufl.TestFunction(u.function_space)
        form: Any = None
        if context.material_nonlinear(PERMITTIVITY, field):
            eps = ElectricFenicsxFormulation.permittivity(context, {field: u})
            form = ufl.inner(eps * ufl.grad(u), ufl.grad(v)) * context.dx()
        for source in setup.sources:
            value = source.parameters.value("space_charge_density")
            if _reads_field(value, field):
                term = -context.value(value, {field: u}) * v * context.dx(source.regions)
                form = term if form is None else form + term
        return None if form is None else NonlinearTerms(form, _guess(setup))

    def boundary_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[BoundaryIntegrand | BoundaryReaction]:
        """Return the consistent ``charge`` on each boundary (C, C/m or C/m^2).

        The inward flow of the electric displacement: the residual of the weak
        form tested with the boundary's shape functions, ``-integral of D . n``
        with ``n`` the outward normal of the dielectric, the charge on an electrode
        (positive when ``D`` leaves it into the dielectric). On a boundary with a
        surface charge, the charge given there. Through an interface, one value for
        each side.

        With thin dielectric layers, also ``layer_energy`` on each one, the energy
        stored in it, ``(1/2) c_l (V_a - V_b)^2`` integrated (``u`` is then the broken
        potential on the whole mesh, whose ``'+'`` side is the first region). With
        ``maxwell_force: conductors``, also the force on each conductor's boundary.
        """
        unit = context.boundary_measure_unit
        items: list[BoundaryIntegrand | BoundaryReaction] = [
            BoundaryReaction("charge", CHARGE_UNITS[unit], inward=True)
        ]
        energy = {
            str(name): 0.5 * c_l * (u("+") - u("-")) ** 2
            for name, c_l in _layers(context, setup).items()
        }
        if energy:
            items.append(BoundaryIntegrand("layer_energy", LAYER_ENERGY_UNITS[unit], energy))
        if reports_forces(setup):
            eps = ElectricFenicsxFormulation.permittivity(context, {_field(setup): u})
            items.extend(conductor_forces(context, setup, u, eps))
        return items

    def derived_fields(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[DerivedField]:
        """Return E, ``|E|`` (V/m), D (C/m^2) and the energy density (J/m^3).

        The fields are ``electric_field``, ``electric_field_norm``,
        ``electric_displacement`` and ``electric_energy_density``.
        ``E = -grad V`` and ``D = eps E`` are in discontinuous Lagrange elements of
        one degree less than the potential's (DG0 for P1), one component per
        coordinate (``(E_r, E_z)`` on axisymmetric models, a scalar in 1D): exact
        for ``E``, and for ``D`` with a permittivity constant in each cell
        (otherwise its L2 projection). ``|E|`` is interpolated in the same space
        from ``E``. ``w = (1/2) E . D`` is projected on discontinuous elements of
        twice that degree (exact with a permittivity constant in each cell).

        Raises
        ------
        SimulationError
            If a projection does not converge.
        """
        import ufl
        from dolfinx import fem

        field = _field(setup)
        eps = ElectricFenicsxFormulation.permittivity(context, {field: u})
        gradient = ufl.grad(u)
        degree = u.function_space.ufl_element().embedded_superdegree - 1
        dimension = len(gradient)
        electric, displacement = -gradient, -eps * gradient
        if dimension == 1:
            element: Any = ("DG", degree)
            electric, displacement = electric[0], displacement[0]
        else:
            element = ("DG", degree, (dimension,))
        label = setup.label
        e_field = project(context, electric, element, f"omphys_es_e_{label}_")
        d_field = project(context, displacement, element, f"omphys_es_d_{label}_")
        norm_space = fem.functionspace(context.mesh, ("DG", degree))
        norm = fem.Function(norm_space)
        magnitude = abs(e_field) if dimension == 1 else ufl.sqrt(ufl.dot(e_field, e_field))
        norm.interpolate(fem.Expression(magnitude, norm_space.element.interpolation_points))
        density = 0.5 * ufl.inner(eps * gradient, gradient)
        energy = project(context, density, ("DG", 2 * degree), f"omphys_es_w_{label}_")
        return [
            DerivedField("electric_field", "V/m", e_field),
            DerivedField("electric_field_norm", "V/m", norm),
            DerivedField("electric_displacement", "C/m^2", d_field),
            DerivedField("electric_energy_density", "J/m^3", energy),
        ]

    def region_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[RegionIntegrand]:
        """Return ``electric_energy``, ``(1/2) integral of E . D``, per region and in total.

        In J (J/m on plane 2D models, per unit depth; J/m^2 in 1D).
        """
        import ufl

        eps = ElectricFenicsxFormulation.permittivity(context, {_field(setup): u})
        gradient = ufl.grad(u)
        density = 0.5 * ufl.inner(eps * gradient, gradient)  # eps may be a tensor (ADR 0048)
        return [
            RegionIntegrand("electric_energy", ENERGY_UNITS[context.volume_measure_unit], density)
        ]

    def scalar_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[StateQuantity]:
        """Return ``maxwell_force_x``, ``_y``, ``_z`` on each of the setup's ``bodies``.

        In N (N/m on plane 2D models, N/m^2 in 1D); only ``_z`` on axisymmetric models.
        """
        if not setup.bodies:
            return []
        eps = ElectricFenicsxFormulation.permittivity(context, {_field(setup): u})
        return body_forces(context, setup, u, eps)


def _layers(context: FenicsxContext, setup: PhysicsSetup) -> dict[Identifier, Any]:
    """Capacitance per unit area ``eps_0 eps_l / d`` of each thin layer, in F/m^2 (UFL)."""
    found: dict[Identifier, Any] = {}
    for condition in setup.boundary_conditions:
        if str(condition.type) != LAYER:
            continue
        p = condition.parameters
        relative = context.value(p.value("relative_permittivity"))
        c_l = VACUUM_PERMITTIVITY * relative / context.value(p.value("thickness"))
        found.update(dict.fromkeys(condition.boundaries, c_l))
    return found


def _inside(context: FenicsxContext, interfaces: Sequence[Identifier]) -> list[Identifier]:
    """Interfaces with both sides in the context's regions (all of them, or a continuity group's).

    A model with a surface charge on a thin layer's own interface is refused before
    (the core's rule for contact conditions).
    """
    regions = set(context.regions())
    return [name for name in interfaces if regions.issuperset(context.interface_sides(name))]


class _UnitSolves:
    """Solves of the dielectric's matrix with every fixed and floating boundary held (ADR 0049).

    The unknown is one potential per context: the whole mesh's, or one for each continuity
    group when thin layers break it, coupled by the off-diagonal blocks. The matrix is
    assembled and factorised (LU, MUMPS) once; each solve changes only the right-hand side
    and the held values. :meth:`raised` solves with a set of boundaries at 1 V and every
    other held boundary at 0 V, with no charges, and caches the consistent outward flows by
    boundary.
    """

    def __init__(
        self,
        contexts: Sequence[FenicsxContext],
        spaces: Sequence[Any],
        a: Sequence[Sequence[Any | None]],
        held: Sequence[BoundaryCondition],
        bcs: Sequence[Any],
    ) -> None:
        """Assemble and factorise the matrix with ``bcs`` and the ``held`` boundaries fixed."""
        import ufl
        from dolfinx import default_scalar_type, fem
        from dolfinx.fem import petsc
        from petsc4py import PETSc

        self.contexts, self.spaces, self.a = contexts, spaces, a
        self.held = [tuple(c.boundaries) for c in held]
        self.zeros = [self.condition(0.0, boundaries) for boundaries in self.held]
        self.bilinear = contexts[0].form(a)
        every = [*bcs, *(bc for group in self.zeros for bc in group)]
        self.matrix = petsc.assemble_matrix(self.bilinear, bcs=every, kind="mpi")
        self.matrix.assemble()
        self.solver = PETSc.KSP().create(contexts[0].mesh.comm)
        self.solver.setOperators(self.matrix)
        self.solver.setType("preonly")
        preconditioner = self.solver.getPC()
        preconditioner.setType("lu")
        preconditioner.setFactorSolverType("mumps")
        retry_with_more_memory(self.solver)
        zero = fem.Constant(contexts[0].mesh, default_scalar_type(0.0))
        self.nothing = [
            zero * ufl.TestFunction(space) * context.dx()
            for context, space in zip(contexts, spaces, strict=True)
        ]
        self.cache: dict[frozenset[str], dict[str, float]] = {}
        self.solves = 0

    def condition(self, value: float, boundaries: Sequence[Identifier]) -> list[Any]:
        """Return one Dirichlet condition per space, holding ``boundaries`` at ``value`` V."""
        from dolfinx import default_scalar_type, fem

        return [
            fem.dirichletbc(
                default_scalar_type(value), context.boundary_dofs(space, boundaries), space
            )
            for context, space in zip(self.contexts, self.spaces, strict=True)
        ]

    def solve(self, linear: Sequence[Any], conditions: Sequence[Any]) -> list[Any]:
        """Solve with ``conditions`` held; return the potential, one function per context.

        ``linear`` has one form per space.

        Raises
        ------
        SimulationError
            If the solve fails.
        """
        from dolfinx import fem
        from dolfinx.fem import petsc
        from petsc4py import PETSc

        by_block = bcs_by_block(self.spaces, conditions)
        vector = petsc.assemble_vector(self.contexts[0].form(list(linear)), kind="mpi")
        petsc.apply_lifting(vector, self.bilinear, bcs=by_block)
        vector.ghostUpdate(addv=PETSc.InsertMode.ADD, mode=PETSc.ScatterMode.REVERSE)
        petsc.set_bc(vector, by_block)
        # Solve into a vector destroyed here, not into ``w.x.petsc_vec``: a PETSc object
        # left to Python's garbage collector is freed at different times on different
        # processes, and the collective calls that follow it no longer match (MPI hang).
        solution = self.matrix.createVecRight()
        self.solver.solve(vector, solution)
        vector.destroy()
        self.solves += 1
        reason = self.solver.getConvergedReason()
        functions = [fem.Function(space) for space in self.spaces]
        values = solution.getArray(readonly=True)
        start = 0
        for w in functions:  # the owned values of each block, one after the other
            owned = w.function_space.dofmap.index_map.size_local
            w.x.array[:owned] = values[start : start + owned]
            start += owned
        solution.destroy()
        if reason < 0:
            msg = f"electrostatics: a superposition solve failed (PETSc reason {reason})"
            raise SimulationError(msg)
        for w in functions:
            w.x.scatter_forward()
        return functions

    def flows(self, linear: Sequence[Any], conditions: Sequence[Any]) -> dict[str, float]:
        """Solve as :meth:`solve`; return the consistent outward flow by boundary.

        The flows are added over the contexts.
        """
        from omphys.infrastructure.fenicsx.reaction import boundary_reactions

        functions = self.solve(linear, conditions)
        by_block = bcs_by_block(self.spaces, conditions)
        found: dict[str, float] = {}
        rows = zip(self.contexts, block_action(self.a, functions), linear, by_block, strict=True)
        for context, row, load, held in rows:
            for name, flow in boundary_reactions(context, row - load, held):
                found[name] = found.get(name, 0.0) + flow
        return found

    def raised(self, boundaries: Sequence[Identifier]) -> dict[str, float]:
        """Flows with ``boundaries`` at 1 V, every other held boundary at 0 V, no charges."""
        key = frozenset(str(b) for b in boundaries)
        if key not in self.cache:
            zeros = [
                bc
                for bcs, group in zip(self.zeros, self.held, strict=True)
                if not {str(b) for b in group} <= key
                for bc in bcs
            ]
            self.cache[key] = self.flows(self.nothing, [*zeros, *self.condition(1.0, boundaries)])
        return self.cache[key]

    def shares(self, boundaries: Sequence[Identifier]) -> list[Any]:
        """Solve with every held node at the part of its charge that ``boundaries`` report.

        The charge of a node on several held boundaries is split equally among them (the
        convention of :mod:`~omphys.infrastructure.fenicsx.reaction`): 1 on ``boundaries``, 0
        on the others and a fraction on a node they share. No charges.
        """
        import numpy as np
        from dolfinx import fem, la

        names = dict.fromkeys(b for group in self.held for b in group)
        conditions = []
        for context, space in zip(self.contexts, self.spaces, strict=True):
            share, count = fem.Function(space), fem.Function(space)
            for name in names:
                on = fem.Function(space)
                on.x.array[context.boundary_dofs(space, [name])] = 1.0
                on.x.scatter_reverse(la.InsertMode.add)  # flagged by any process
                on.x.scatter_forward()
                count.x.array[:] += on.x.array > 0
                if name in boundaries:
                    share.x.array[:] += on.x.array > 0
            share.x.array[:] /= np.maximum(count.x.array.real, 1.0)
            conditions.append(fem.dirichletbc(share, context.boundary_dofs(space, list(names))))
        return self.solve(self.nothing, conditions)

    def destroy(self) -> None:
        """Free the PETSc objects."""
        self.solver.destroy()
        self.matrix.destroy()


def _charge_on(flows: dict[str, float], boundaries: Sequence[Identifier]) -> float:
    """Charge on a set of boundaries: minus their consistent outward flow."""
    return -sum(flows[str(b)] for b in boundaries)


def _refuse_inner(what: str, boundaries: Sequence[Identifier], outer: set[str]) -> None:
    """Refuse boundaries that are not outer faces of the physics' regions.

    Raises
    ------
    SimulationError
        If one of ``boundaries`` is an interface inside the physics' regions.
    """
    if inside := [str(b) for b in boundaries if str(b) not in outer]:
        raise SimulationError(f"{what} on {', '.join(inside)}: {ON_OUTER_FACES}")


def _floating_potentials(
    solves: _UnitSolves,
    rhs: Sequence[Any],
    bcs: Sequence[Any],
    floating: Sequence[BoundaryCondition],
    given: Sequence[float],
) -> tuple[Any, list[float]]:
    """Capacitance matrix and potentials (V) of the floating conductors (ADR 0049).

    ``V_0`` (floating conductors at 0 V) and each ``phi_k`` (conductor ``k`` at
    1 V, the rest at 0 V, no charges) are solved with the one factorisation of
    ``solves``; their consistent charges give ``C V_f = Q - Q_0``, with ``Q`` the charges
    ``given``.

    Raises
    ------
    SimulationError
        If the system is singular or a solve fails.
    """
    import numpy as np

    grounded = [bc for c in floating for bc in solves.condition(0.0, c.boundaries)]
    flows = solves.flows(rhs, [*bcs, *grounded])
    base = [_charge_on(flows, c.boundaries) for c in floating]
    capacitance = np.array(
        [
            [_charge_on(solves.raised(j.boundaries), k.boundaries) for j in floating]
            for k in floating
        ]
    )  # C[k, j]: charge on k with conductor j at 1 V
    if not np.all(np.isfinite(capacitance)) or np.linalg.cond(capacitance) > SINGULAR:
        msg = (
            "floating conductors: their capacitance matrix is singular; each one needs a path "
            "to a fixed potential (an electric_potential or ground condition) through the "
            "dielectric"
        )
        raise SimulationError(msg)
    potentials = np.linalg.solve(capacitance, np.array(given) - np.array(base))
    return capacitance, [float(x) for x in potentials]


class _MovingPotentials:
    """Potentials of the floating conductors at each instant of a transient step (ADR 0049).

    Keeps the capacitance matrix and, for each conductor ``k``, ``psi_k`` and ``A psi_k`` (see
    the module docstring): numbers only, no PETSc object. A call evaluates the charges, the
    fixed potentials and the loads as they are now, and writes the potentials into the
    conditions.

    Parameters
    ----------
    solves : _UnitSolves
        The factorised problem; used here only.
    loads : sequence
        The linear form of each context.
    bcs : sequence
        The conditions of the fixed potentials, updated before this is called.
    floating : sequence of BoundaryCondition
        The floating conductors.
    capacitance : Any
        Their matrix, ``C[k, j]`` the charge on ``k`` with ``j`` at 1 V.
    given : _Charges
        Their charges.
    """

    def __init__(
        self,
        solves: _UnitSolves,
        loads: Sequence[Any],
        bcs: Sequence[Any],
        floating: Sequence[BoundaryCondition],
        capacitance: Any,
        given: _Charges,
    ) -> None:
        """Solve for each ``psi_k`` and compile the loads."""
        context = solves.contexts[0]
        self.comm = context.mesh.comm
        self.capacitance, self.floating, self.given = capacitance, floating, given
        self.fixed = bcs_by_block(solves.spaces, bcs)
        self.loads = [context.form(load) for load in loads]
        self.owned = [space.dofmap.index_map.size_local for space in solves.spaces]
        self.lengths = [
            size + space.dofmap.index_map.num_ghosts
            for size, space in zip(self.owned, solves.spaces, strict=True)
        ]
        self.grounded = [
            group.boundary_dofs(space, [b for c in floating for b in c.boundaries])
            for group, space in zip(solves.contexts, solves.spaces, strict=True)
        ]
        self.weights: list[list[Any]] = []
        self.reactions: list[list[Any]] = []
        for condition in floating:
            psi = solves.shares(condition.boundaries)
            rows = [context.form(row) for row in block_action(solves.a, psi)]
            self.weights.append(
                [w.x.array[:n].copy() for w, n in zip(psi, self.owned, strict=True)]
            )
            self.reactions.append(self._assembled(rows))

    def bind(self, held: _Held, setup: PhysicsSetup, notes: list[str]) -> _MovingPotentials:
        """Set where the potentials are written, with the notes of the start; return itself."""
        self.held, self.setup, self.first = held, setup, notes
        self.start = float(self.given.context.time.value)
        self.last: list[str] = []
        return self

    def __call__(self) -> None:
        """Compute the potentials at the present time (collective)."""
        import numpy as np
        from mpi4py import MPI

        prescribed = []
        for length, conditions, dofs in zip(self.lengths, self.fixed, self.grounded, strict=True):
            values = np.zeros(length)
            for bc in conditions:
                bc.set(values)
            values[dofs] = 0.0
            prescribed.append(values)
        loads = self._assembled(self.loads)
        local = np.zeros(len(self.floating))
        for k, (weights, reactions) in enumerate(zip(self.weights, self.reactions, strict=True)):
            for i, owned in enumerate(self.owned):
                local[k] += reactions[i] @ prescribed[i][:owned] - weights[i] @ loads[i]
        base = self.comm.allreduce(local, op=MPI.SUM)
        charges = self.given.now()
        potentials = [
            float(x) for x in np.linalg.solve(self.capacitance, np.array(charges) - base)
        ]
        self.held.set(potentials)
        self._note(potentials, charges)

    def _assembled(self, forms: Sequence[Any]) -> list[Any]:
        """Return the owned entries of each linear form's vector."""
        from dolfinx import fem, la

        found = []
        for form, owned in zip(forms, self.owned, strict=True):
            vector = fem.assemble_vector(form)
            vector.scatter_reverse(la.InsertMode.add)
            found.append(vector.array[:owned].copy())
        return found

    def _note(self, potentials: list[float], charges: list[float]) -> None:
        """Keep a note of the last instant, next to that of the start.

        The start is noted again: data read from another program (ADR 0053) have no values yet
        when the forms are built.
        """
        context = self.given.context
        now = float(context.time.value)
        when = f" at t = {now!r} s"
        notes = _note(self.setup, context, self.floating, potentials, charges, when)
        if now == self.start:
            for old, new in zip(self.first, notes, strict=True):
                context.notes[context.notes.index(old)] = new
            self.first = notes
            return
        for note in self.last:
            context.notes.remove(note)
        self.last = notes
        context.notes.extend(notes)


def _note(
    setup: PhysicsSetup,
    context: FenicsxContext,
    floating: Sequence[BoundaryCondition],
    potentials: Sequence[float],
    charges: Sequence[float],
    when: str,
) -> list[str]:
    """One line per floating conductor for the run's notes; ``when`` ends it."""
    unit = CHARGE_UNITS[context.boundary_measure_unit]
    return [
        f"physics {setup.label}: floating conductor "
        f"({', '.join(str(b) for b in condition.boundaries)}) at {potential!r} V, "
        f"charge {charge!r} {unit}{when}"
        for condition, potential, charge in zip(floating, potentials, charges, strict=True)
    ]


def _capacitance_matrix(
    solves: _UnitSolves,
    named: Sequence[tuple[str, tuple[Identifier, ...]]],
    floating: Sequence[BoundaryCondition],
    unit: str,
) -> MatrixReport:
    r"""Return the Maxwell capacitance matrix of the terminals, by superposition (ADR 0049).

    Column ``j`` is the solve with terminal ``j`` at 1 V, every other held
    boundary at 0 V and no charges; ``C_ij`` is the consistent charge on
    terminal ``i``. Floating conductors that are not terminals stay floating and
    uncharged: with ``M`` the matrix over the terminals ``T`` and those conductors
    ``F``, :math:`C = M_{TT} - M_{TF} M_{FF}^{-1} M_{FT}` (their potentials
    eliminated). Also reported: the symmetry error ``max |C - C^T| / max |C_ii|``,
    the mutual capacitances ``-C_ij`` (``i != j``), the capacitances to ground
    (row sums: to the fixed potentials that are not terminals) and, for two
    terminals, :math:`C = (C_{11} C_{22} - C_{12}^2) / (C_{11} + C_{22} + 2 C_{12})`,
    computed as :math:`-C_{12} + C_{1g} C_{2g} / (C_{1g} + C_{2g})` with the row
    sums :math:`C_{ig}` (just :math:`-C_{12}` when both vanish: no ground).

    Raises
    ------
    SimulationError
        If the floating conductors that are not terminals have a singular matrix.
    """
    import numpy as np

    left = [c for c in floating if terminal_of(c) is None]
    groups = [boundaries for _, boundaries in named] + [tuple(c.boundaries) for c in left]
    full = np.array(
        [[_charge_on(solves.raised(j), i) for j in groups] for i in groups]
    )  # full[i, j]: charge on group i with group j at 1 V
    n = len(named)
    matrix = full[:n, :n]
    if left:
        block = full[n:, n:]
        if not np.all(np.isfinite(block)) or np.linalg.cond(block) > SINGULAR:
            msg = (
                "capacitance matrix: the floating conductors that are not terminals have a "
                "singular matrix; each one needs a path to a fixed potential or a terminal"
            )
            raise SimulationError(msg)
        matrix = matrix - full[:n, n:] @ np.linalg.solve(block, full[n:, :n])
    scale = float(np.max(np.abs(np.diag(matrix)))) or 1.0
    symmetry = float(np.max(np.abs(matrix - matrix.T))) / scale
    mutual = -matrix.copy()
    np.fill_diagonal(mutual, 0.0)
    extra: dict[str, Any] = {
        "terminals": {name: [str(b) for b in boundaries] for name, boundaries in named},
        "symmetry_error": symmetry,
        "mutual_capacitance": mutual.tolist(),
        "ground_capacitance": matrix.sum(axis=1).tolist(),
        "solves": solves.solves,
    }
    if n == 2:  # C = -C12 + C1g C2g / (C1g + C2g), C_ig the row sums
        c12 = 0.5 * (matrix[0, 1] + matrix[1, 0])
        c1g, c2g = matrix[0, 0] + c12, matrix[1, 1] + c12
        grounded = abs(c1g) + abs(c2g) > ENCLOSED * scale  # else no path to ground
        extra["two_terminal_capacitance"] = float(
            -c12 + (c1g * c2g / (c1g + c2g) if grounded else 0.0)
        )
    names = [name for name, _ in named]
    return MatrixReport(CAPACITANCE, unit, names, names, matrix.tolist(), extra)


class _Charges:
    """Given charges of the floating conductors, in SI units, at the context's time."""

    def __init__(self, context: FenicsxContext, floating: Sequence[BoundaryCondition]) -> None:
        """Compile the charges that are expressions or tables of the time."""
        self.context = context
        self._values = [_charge(context, condition) for condition in floating]

    def now(self) -> list[float]:
        """Return the charge of each conductor at the present time (collective)."""
        return [value() for value in self._values]


def _charge(context: FenicsxContext, condition: BoundaryCondition) -> Callable[[], float]:
    """Return a function that gives a conductor's charge, in SI units (0 when not given)."""
    if "charge" not in condition.parameters:
        return lambda: 0.0
    value = condition.parameters.value("charge")
    if isinstance(value, Quantity):
        constant = value.si_value
        return lambda: constant
    from dolfinx import fem
    from mpi4py import MPI

    # UFL has no value of a scalar on its own: the mean over the regions, which is uniform.
    nothing = context.constant(Quantity.dimensionless(0))  # keeps a mesh in a constant
    one = context.constant(Quantity.dimensionless(1))
    comm = context.mesh.comm
    total = context.form((context.value(value) + nothing) * context.dx())
    size = float(comm.allreduce(fem.assemble_scalar(context.form(one * context.dx())), op=MPI.SUM))
    return lambda: float(comm.allreduce(fem.assemble_scalar(total), op=MPI.SUM)) / size


ELECTROSTATICS_FENICSX = ElectrostaticsFenicsxFormulation()
"""Formulation published in the ``omphys.fenicsx`` entry-point group; the model sets the degree."""
