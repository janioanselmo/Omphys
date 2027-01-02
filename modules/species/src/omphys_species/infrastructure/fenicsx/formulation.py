r"""Transport of a diluted species for FEniCSx, stationary and transient.

Weak form, for :math:`c` in mol/m³ and every test function :math:`v` vanishing
where the concentration is fixed (the advective term is integrated by parts,
so the natural condition is a zero *total* flux and the residual is that of a
conservation law in divergence form):

.. math::

    \int_\Omega \left( D \nabla c \cdot \nabla v - c \, \mathbf{u} \cdot \nabla v
    + k c v \right) dx
    + \sum_{\text{transfer}} \int_\Gamma k_m c v \, ds
    + \sum_{\text{outflow}} \int_\Gamma (\mathbf{u} \cdot \mathbf{n}) c v \, ds
    = \int_\Omega R v \, dx
    + \sum_{\text{flux}} \int_\Gamma N_0 v \, ds
    + \sum_{\text{transfer}} \int_\Gamma k_m c_\infty v \, ds

A transient step adds :math:`\int_\Omega \partial_t c \, v \, dx`; the backend
builds the θ scheme (and its adaptive step, ADR 0023). On ``2d_axisymmetric``
models the context's measures carry the weight :math:`2 \pi r`, which makes the
same integrals the weak form in cylindrical coordinates :math:`(r, z)`.

**SUPG.** With ``streamline_stabilization: s > 0`` on the advection source, the
test function of every cell term becomes :math:`v + \tau \, \mathbf{u} \cdot
\nabla v` against the strong residual

.. math::

    r(c) = \partial_t c + \mathbf{u} \cdot \nabla c + (\nabla \cdot \mathbf{u}) c
    - \nabla \cdot (D \nabla c) + k c - R,

which vanishes for the exact solution (the method stays consistent), with the
parameter of the 1D optimal scheme, on the element size :math:`h_e = h / p`
(cell diameter over the degree):

.. math::

    \tau = s \, \frac{h_e}{2 |\mathbf{u}|}
    \left( \coth \mathrm{Pe} - \frac{1}{\mathrm{Pe}} \right),
    \qquad \mathrm{Pe} = \frac{|\mathbf{u}| h_e}{2 D}.

:math:`\tau \to s h_e^2 / (12 D)` as the cell Péclet number goes to zero, so the
added term fades where diffusion dominates. With P1 elements in 1D and
:math:`s = 1` the stationary solution is exact at the nodes for any Péclet
number. Axisymmetric models take the divergences in cylindrical coordinates.
:math:`\tau` does not depend on the time step.

**Variable diffusivity.** :math:`D` is the material's ``diffusivity`` (a DG0
field, or its table interpolated in the field it depends on), replaced in the
regions of a ``diffusion`` source by that source's expression or table. When it
depends on another physics' field only (:math:`D(T)`, read through
``FenicsxContext.fields``, ADR 0018) the forms stay bilinear in :math:`c`. When
it depends on the concentration itself, :math:`D(c)`, the diffusion term
:math:`\int_\Omega D(c) \nabla c \cdot \nabla v \, dx` (and, with SUPG, the
diffusive part :math:`-\nabla \cdot (D(c) \nabla c)` of the strong residual)
moves to :meth:`SpeciesFenicsxFormulation.nonlinear` and the backend solves with
Newton's method, whose Jacobian UFL derives exactly. The SUPG parameter
:math:`\tau` then takes :math:`D` at Newton's starting concentration (a fixed
value per cell): :math:`\tau` only scales the stabilisation, the method stays
consistent, and the mass matrix of a transient step stays constant. The SUPG terms
share one quadrature degree (:mod:`omphys.infrastructure.fenicsx.streamline`).

**A velocity solved by a flow** (ADR 0063) is divergence-free only against the
polynomials of its pressure, of degree :math:`k - 1` for a velocity of degree
:math:`k`. The conservative form keeps the molar balance exact at any degree, and a
uniform concentration exactly up to degree :math:`k - 1` (the defaults, P1 on
P2-P1); above it the discrete divergence acts as a small source and sink, and the run
says so in a note. For the same reason the strong residual of SUPG leaves out
:math:`(\nabla \cdot \mathbf{u}) c` when the velocity is read whole from a
divergence-free field: it is zero for the exact velocity.

**Nonlinear kinetics.** A ``power_law_reaction`` or ``michaelis_menten``
source adds :math:`\int_\Omega r(c) \, v \, dx` to
:meth:`SpeciesFenicsxFormulation.nonlinear`, with
:math:`r = k \, c_{ref} (c^+ / c_{ref})^n` or :math:`r = V_{max} c^+ / (K_M + c^+)`,
:math:`c^+ = \max(c, 0)` (an undershoot below zero does not react, and a
fractional power stays real), times the Arrhenius factor
:math:`\exp(-E_a / R \, (1/T - 1/T_{ref}))` when ``activation_energy`` is
given; the temperature may be the field of another physics (ADR 0018). With
SUPG the same rate enters the strong residual. The backend solves with
Newton's method (exact UFL Jacobian).

**Several species** (ADR 0035). Each setup solves its own concentration, named
by the setup (``field: c_a``; ``concentration`` by default): the forms take
the name from the setup, so a ``D(c_a)`` table or an expression in ``c_a`` reads
this setup's unknown. A ``species_source`` whose production reads other
species (a reaction A -> B, :math:`R_B = k c_A`) stays on the right-hand side,
with the other concentrations from ``FenicsxContext.fields`` (ADR 0018: the
backend solves A first, or iterates a group of species that read each other).
A production that reads the species' own concentration goes to
:meth:`SpeciesFenicsxFormulation.nonlinear` as :math:`-\int_\Omega R(c) v \, dx`
(Newton's method, exact UFL Jacobian), with SUPG as the other sources.

**Conditions that read fields** (ADR 0018). A ``molar_flux`` that reads the
species' own concentration (recombination at a surface, :math:`N_0 = -K_r c^2`) goes to
:meth:`SpeciesFenicsxFormulation.nonlinear` as :math:`-\int_\Gamma N_0(c) \, v \, ds`; one
that reads other fields only stays on the right-hand side. A ``concentration`` that reads
the field of another physics is evaluated at the nodes before each solve
(``FenicsxContext.dirichlet``).

**Partition between two regions** (ADR 0070). A ``partition`` on an interface between a first
region :math:`a` and a second :math:`b` breaks the concentration along it: the backend solves
one per side (ADR 0020, J2) and :meth:`SpeciesFenicsxFormulation.contact` couples them by the
flux from :math:`a` into :math:`b`, the same on both sides,

.. math::

    \int_\Gamma k \, (c_a - K c_b)(v_a - v_b) \, dS .

Without a ``transfer_coefficient`` the sides are at equilibrium, :math:`c_a = K c_b`, by a
coefficient :data:`EQUILIBRIUM` times what the cells beside the interface conduct,

.. math::

    k = \beta \, \frac{g_a g_b}{g_a + g_b}, \qquad g_a = \frac{D_a}{h_a}, \quad
    g_b = \frac{D_b}{K h_b},

with :math:`D` along the normal. The flux is at most what the poorer side conducts over its
length :math:`L`, so :math:`c_a - K c_b` is left at about :math:`h / (\beta L)` of the
difference that drives it, far below the discretisation error, on any mesh. The state
:math:`c = 0` leaves no residual from the term, so it does not loosen Newton's test.

**No diffusion.** A diffusivity of zero, which the model takes in transient steps only,
leaves the forms as they are; the SUPG parameter is then its limit :math:`s h_e / (2
|\mathbf{u}|)`.

**Exchange with an immobile form** (ADR 0061). In a transient step each
``immobile_exchange`` source adds :math:`\int_\Omega r(c, c_t) \, v \, dx` to
:meth:`SpeciesFenicsxFormulation.nonlinear` (and :math:`r` to the stabilised residual),
with the rate of the state variable :math:`c_t` it brings
(:mod:`omphys_species.domain.immobile_exchange`). The backend solves :math:`c_t` with
:math:`c` at every point by the scheme of the step (ADR 0042), so what leaves the
species is what :math:`c_t` gains, with no unknown more. In a stationary step the rate
is zero and there is no term. The amounts in each region at the end of a step are
reported: ``<c_t>_amount``, ``<c>_amount`` and their sum, ``<c>_total_amount``.

Values that depend on time (velocity, rate constant, mass transfer coefficient)
multiply the unknown, so their terms go to :meth:`SpeciesFenicsxFormulation.nonlinear`
(the backend assembles the bilinear form once): the problem stays linear and
Newton's method converges in one iteration. A transient step refuses SUPG with
a velocity that depends on time (the stabilised mass would change in time).

SUPG is on by default (:math:`s = 1`, ``DEFAULT_STREAMLINE_STABILIZATION``) when the
advection source does not give ``streamline_stabilization``, except in a
transient step whose velocity depends on time, where the default is off
(:math:`s = 0`) and only an explicit :math:`s > 0` is refused.

After solving, the molar flow out of the domain through each named boundary,
:math:`\int_\Gamma \mathbf{N} \cdot \mathbf{n} \, ds` with
:math:`\mathbf{N} = -D \nabla c + \mathbf{u} c` (outward normal, so positive when
the species leaves), is reported as ``molar_flow``: in mol/s, or mol/(m·s) per
metre of depth on plane 2D models. It is the consistent (residual-based) flow of
the weak form (``BoundaryReaction``): the flows add up to the production minus
the consumption and the storage exactly. dolfinx and ufl are imported inside the
methods.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import Dependence, Expression, constant_value
from omphys.domain.physics import PhysicsSetup, Source, StateVariableSpec
from omphys.domain.physics.parameters import ParameterValue
from omphys.domain.shared import Identifier, Quantity
from omphys.domain.study import Eigenvalue, Stationary
from omphys.infrastructure.fenicsx import (
    RATES_MAY_BE_FAR_OFF,
    BoundaryIntegrand,
    BoundaryReaction,
    FenicsxContext,
    LinearForms,
    NonlinearTerms,
    StreamlineTest,
    divergence_note,
    largest_on_cells,
    streamline_test,
    velocity_read,
)
from omphys.infrastructure.fenicsx.coupling import RegionIntegrand
from omphys.infrastructure.fenicsx.user_state import exchange_measure, reaction_measure
from omphys_species.domain.species_transport import (
    ARRHENIUS,
    DEFAULT_STREAMLINE_STABILIZATION,
    HIGH_DEGREE,
    NONLINEAR_REACTIONS,
    PARTITION,
    eigen_needs,
    stabilised_storage,
)

FIELD = "concentration"
"""Default name of the field, and the parameter of the ``concentration`` condition."""
DIFFUSIVITY = "diffusivity"
AMOUNT_UNITS = {1: "mol/m^2", 2: "mol/m", 3: "mol"}
"""Unit of an amount, by the dimension of the model (axisymmetric models: 3)."""
MOLAR_FLOW_UNITS = {"m^2": "mol/s", "m": "mol/(m*s)", "1": "mol/(m^2*s)"}
"""Unit of the boundary molar flow, by the unit of the boundary measure."""
SMALLEST_DIFFUSIVITY = 1e-200
"""Floor of the diffusivity in the SUPG parameter, in m^2/s: no quotient by zero."""
EQUILIBRIUM = 1.0e6
"""Transfer coefficient of an equilibrium partition over the conductance of the cells beside it.

Large enough for a jump of ``c_a - K c_b`` near 1e-6 of the difference over one cell, small
enough for the direct solver's round-off (measured in ADR 0070).
"""
GAS_CONSTANT = 8.314462618
"""Molar gas constant R, in J/(mol*K) (exact since the 2019 SI)."""


def _timed(*values: ParameterValue) -> bool:
    """Whether any of the values depends on time."""
    return any(Dependence.TIME in FenicsxContext.depends_on(v) for v in values)


@dataclass(slots=True)
class _Advection:
    """The advection source of a setup, in UFL: velocity, divergence, regions and SUPG factor.

    ``divergence`` is ``None`` for a velocity read whole from a field whose equations
    make it divergence-free (ADR 0063); ``given`` holds the components as the model
    gives them, by coordinate.
    """

    velocity: Any
    divergence: Any
    regions: tuple[Identifier, ...]
    factor: float
    timed: bool
    given: dict[str, ParameterValue]


class SpeciesFenicsxFormulation:
    """Lagrange finite elements for the transport of a diluted species.

    The concentration's degree is the model's (``discretization.degree``, read
    through ``context.degree``; ADR 0017), unless the formulation is built
    with a fixed one.

    Parameters
    ----------
    degree : int or None, optional
        Fixed polynomial degree of the concentration, which then ignores the
        model's (for scripts and tests that build forms by hand). ``None``
        (the default, and the published formulation) follows the model.
    """

    supports_axisymmetric = True
    """The forms hold on 2d_axisymmetric models (weighted measures, cylindrical divergences)."""

    def __init__(self, degree: int | None = None) -> None:
        """Store the fixed element degree, if any."""
        if degree is not None and degree < 1:
            msg = f"degree must be at least 1, got {degree}"
            raise ValueError(msg)
        self.degree = degree

    def element_degree(self, context: FenicsxContext) -> int:
        """Degree of the concentration: the fixed one, or else the model's."""
        return self.degree if self.degree is not None else context.degree

    # ------------------------------------------------------------------ forms

    def stationary(self, context: FenicsxContext, setup: PhysicsSetup) -> LinearForms:
        """Build ``a(c, v) = L(v)`` and the fixed-concentration conditions.

        Terms whose coefficients depend on time, and the diffusion with a
        diffusivity that depends on the concentration, are left to :meth:`nonlinear`.

        Raises
        ------
        SimulationError
            For an unknown condition, more than one advection source or a
            velocity component the space lacks.
        """
        import ufl
        from dolfinx import default_scalar_type, fem

        for finding in eigen_needs(context.model, setup, context.step):  # the validation too
            raise SimulationError(f"physics {setup.label}: {finding.message}", finding.path)
        space = context.function_space(("Lagrange", self.element_degree(context)))
        c, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        dx = context.dx()
        zero = fem.Constant(context.mesh, default_scalar_type(0.0))
        if self.concentration_dependent(context, setup):  # D(c): in :meth:`nonlinear`
            a: Any = zero * c * v * dx
        else:
            diffusivity = self.diffusivity(context, setup, None)  # or a tensor (ADR 0048)
            a = ufl.inner(diffusivity * ufl.grad(c), ufl.grad(v)) * dx
        for term in self._operator(context, setup, c, v, timed=False):
            a = a + term
        rhs: Any = zero * v * dx
        bcs = []
        for condition in setup.boundary_conditions:
            kind = str(condition.type)
            p = condition.parameters
            if kind == "concentration":  # the condition's parameter, not the field's name
                bcs.append(context.dirichlet(space, condition.boundaries, p.value(FIELD)))
            elif kind == "molar_flux":
                if _reads_itself(setup, p.value("molar_flux")):
                    continue  # recombination: in :meth:`nonlinear`
                flux = context.value(p.value("molar_flux"))
                rhs += flux * v * context.ds(condition.boundaries)
            elif kind == "mass_transfer":
                k_m = context.value(p.value("mass_transfer_coefficient"))
                c_ext = context.value(p.value("external_concentration"))
                rhs += k_m * c_ext * v * context.ds(condition.boundaries)
            elif kind == PARTITION:
                continue  # in :meth:`contact`
            elif kind != "outflow":  # outflow and the k_m c v term are in _operator
                msg = (
                    f"physics {setup.label}: boundary condition {kind} is not supported by "
                    "the FEniCSx species transport formulation"
                )
                raise SimulationError(msg)
        advection = self._advection(context, setup)
        test = self._streamline_test(context, setup, advection, v)
        for source in setup.sources:
            if str(source.type) != "species_source" or _self_produced(setup, source):
                continue  # a production R(c) of the species' own concentration: nonlinear
            production = context.value(source.parameters.value("production_rate"))
            rhs += production * v * _reaction_dx(context, setup, source)
            shared = self._shared(context, advection, source)
            if test is not None and shared is not None:
                rhs += test.tested(context, production, shared)
        if advection is not None:
            degree = self.element_degree(context)
            if note := divergence_note(context, setup, advection.given, degree, HIGH_DEGREE):
                context.notes.append(note)
            if note := self._rates_note(context, setup, advection):
                context.notes.append(note)
        if test is not None:
            a, rhs = test.shared(context, a), test.shared(context, rhs)
        return LinearForms(field_name(setup), space, a, rhs, bcs)

    def contact(
        self, context: FenicsxContext, setup: PhysicsSetup, spaces: Mapping[Identifier, Any]
    ) -> Any:
        """Build ``k (c_a - K c_b)(v_a - v_b) dS`` over every interface with a partition.

        ``c_a``, ``v_a`` live in the space of the interface's first region (its ``'+'``
        side in :meth:`FenicsxContext.dS`), ``c_b``, ``v_b`` in that of the second; ``k``
        in m/s is the ``transfer_coefficient``, or without it one that leaves the sides
        at equilibrium (see the module docstring). ``None`` without a partition.
        """
        import ufl

        form: Any = None
        for condition in setup.boundary_conditions:
            if str(condition.type) != PARTITION:
                continue
            p = condition.parameters
            # the fields read are continuous across the interface: either side gives them
            ratio = context.value(p.value("partition_coefficient"))("+")
            if "transfer_coefficient" in p:
                k = context.value(p.value("transfer_coefficient"))("+")
            else:
                normal = ufl.FacetNormal(context.mesh)
                along = context.along(self._reference_diffusivity(context, setup), normal)
                conductance = along / context.cell_diameter
                first_side, second_side = conductance("+"), conductance("-") / ratio
                total = ufl.max_value(first_side + second_side, SMALLEST_DIFFUSIVITY)
                k = EQUILIBRIUM * first_side * second_side / total
            for name in condition.boundaries:
                first, second = context.interface_sides(name)
                c_a, v_a = ufl.TrialFunction(spaces[first]), ufl.TestFunction(spaces[first])
                c_b, v_b = ufl.TrialFunction(spaces[second]), ufl.TestFunction(spaces[second])
                flux = k * (c_a("+") - ratio * c_b("-"))
                term = flux * (v_a("+") - v_b("-")) * context.dS([name])
                form = term if form is None else form + term
        return form

    def mass(self, context: FenicsxContext, setup: PhysicsSetup, space: Any) -> Any:
        """Build ``m(c, v) = c v dx`` (plus ``c tau u . grad v`` with SUPG), in mol/m^3.

        Raises
        ------
        SimulationError
            With SUPG and a velocity that depends on time.
        """
        import ufl

        c, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        form: Any = c * v * context.dx()
        advection = self._advection(context, setup)
        test = self._streamline_test(context, setup, advection, v)
        if advection is not None and test is not None:
            for finding in stabilised_storage(setup, context.step):  # the validation too
                raise SimulationError(f"physics {setup.label}: {finding.message}", finding.path)
            form = form + test.tested(context, c, advection.regions)
            form = test.shared(context, form)
        return form

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Build the terms whose coefficients depend on time or on the concentration.

        ``None`` if there are none. Those that depend on time are linear in the
        concentration (advection with ``u(t)``, reaction with ``k(t)``, mass
        transfer with ``k_m(t)``), so Newton's method takes one iteration. A
        diffusivity that depends on the concentration adds
        ``D(c) grad(c) . grad(v) dx`` (and, with SUPG, the diffusive part of the
        stabilised residual). A nonlinear reaction (``power_law_reaction``,
        ``michaelis_menten``) adds ``r(c) v dx`` (see :meth:`reaction_rate`), and with
        SUPG ``r(c)`` in the stabilised residual. A ``species_source`` whose production
        reads the species' own concentration adds ``-R(c) v dx`` (and ``-R(c)`` in the
        stabilised residual), and a ``molar_flux`` that does, ``-N_0(c) v ds``. An
        ``immobile_exchange`` adds its rate in a transient step (ADR 0061). Newton's
        method starts from the mean of the constant concentrations given in the
        conditions, or else from 0 (from 1 mol/m^3 with a flux that reads the
        concentration: that of ``c^2`` has no slope at 0).
        """
        import ufl

        v = ufl.TestFunction(u.function_space)
        terms = self._operator(context, setup, u, v, timed=True)
        advection = self._advection(context, setup)
        test = self._streamline_test(context, setup, advection, v)
        for source in setup.sources:
            if str(source.type) not in NONLINEAR_REACTIONS:
                continue
            rate = self.reaction_rate(context, source, u)
            terms.append(rate * v * _reaction_dx(context, setup, source, on_field=True))
            shared = self._shared(context, advection, source)
            if test is not None and shared is not None:
                terms.append(test.tested(context, rate, shared))
        own = {field_name(setup): u}
        for source in setup.sources:
            if str(source.type) != "species_source" or not _self_produced(setup, source):
                continue
            production = context.value(source.parameters.value("production_rate"), own)
            terms.append(-production * v * _reaction_dx(context, setup, source))
            shared = self._shared(context, advection, source)
            if test is not None and shared is not None:
                terms.append(test.tested(context, -production, shared))
        for state, rate in _exchange_rates(context, setup, u):
            name = str(state.name)
            terms.append(rate * v * exchange_measure(context, name))
            shared = self._shared(context, advection, state.regions)
            if test is not None and shared is not None:
                terms.append(rate * test.expression * exchange_measure(context, name, shared))
        for condition in setup.boundary_conditions:
            if str(condition.type) != "molar_flux":
                continue
            inward = condition.parameters.value("molar_flux")
            if _reads_itself(setup, inward):
                terms.append(-context.value(inward, own) * v * context.ds(condition.boundaries))
        if self.concentration_dependent(context, setup):
            diffusivity = self.diffusivity(context, setup, u)
            terms.append(ufl.inner(diffusivity * ufl.grad(u), ufl.grad(v)) * context.dx())
            if advection is not None and test is not None:
                residual = _diffusive_residual(context, diffusivity, u)
                terms.append(test.tested(context, residual, advection.regions))
        if not terms:
            return None
        form = terms[0]
        for term in terms[1:]:
            form = form + term
        if test is not None:
            form = test.shared(context, form)
        return NonlinearTerms(form, _guess(setup))

    def boundary_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[BoundaryIntegrand | BoundaryReaction]:
        """Return the outward molar flow through each boundary, ``molar_flow``.

        The consistent flow of the concentration, positive when the species
        leaves: the backend derives it from the residual of the weak form, whose
        boundary terms are outflows (``k_m (c - c_ext)``, ``-N_0``, ``(u . n) c``),
        so its sign and unit are those of ``(-D grad(c) + u c) . n`` integrated
        over the boundary.
        """
        return [BoundaryReaction("molar_flow", MOLAR_FLOW_UNITS[context.boundary_measure_unit])]

    def region_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[RegionIntegrand]:
        """Return the amounts of a species with an ``immobile_exchange``, mobile and immobile.

        ``<c>_amount``, ``<c_t>_amount`` for each source and ``<c>_total_amount``, their
        sum; nothing for a species without such a source.
        """
        states = setup.source_states()
        if not states:
            return []
        dimension = 3 if context.axisymmetric else len(context.coordinates)
        unit = AMOUNT_UNITS[dimension]
        name = field_name(setup)
        held = [(str(s.name), context.state_fields[str(s.name)]) for s in states]
        total = u
        for _, value in held:
            total = total + value
        amounts = [(name, u), *held, (f"{name}_total", total)]
        return [RegionIntegrand(f"{key}_amount", unit, value) for key, value in amounts]

    # ------------------------------------------------------------- diffusivity

    def diffusivity(self, context: FenicsxContext, setup: PhysicsSetup, c: Any | None) -> Any:
        """Return the diffusivity D as a UFL expression, in m^2/s.

        The material's ``diffusivity`` (a DG0 field, or its tables interpolated
        in the field they depend on), replaced in the regions of each
        ``diffusion`` source by the source's value (a later source wins where
        regions overlap). Fields of other physics come from
        ``FenicsxContext.fields`` (ADR 0018).

        Parameters
        ----------
        context : FenicsxContext
            The physics' context.
        setup : PhysicsSetup
            The physics' setup.
        c : UFL expression or None
            The concentration, in mol/m^3, at which a D(c) is evaluated (the
            unknown, or a fixed value); ``None`` when D must not depend on it.

        Raises
        ------
        SimulationError
            If D depends on the concentration and ``c`` is ``None``, or on a
            field neither solved nor read from another physics.
        """
        import numpy as np
        import ufl

        fields = {} if c is None else {field_name(setup): c}
        if c is None and self.concentration_dependent(context, setup):
            msg = f"physics {setup.label}: the diffusivity depends on the concentration here"
            raise SimulationError(msg)
        if context.material_varies(DIFFUSIVITY):
            value: Any = context.material_tensor_expression(DIFFUSIVITY, fields)
        else:
            value = context.material_tensor_field(DIFFUSIVITY)
        for source in setup.sources:
            if str(source.type) != "diffusion":
                continue
            given = context.value(source.parameters.value(DIFFUSIVITY), fields)
            if ufl.shape(value):  # an anisotropic material's tensor (ADR 0048): D I
                given = given * ufl.Identity(ufl.shape(value)[0])
            regions = source.regions or context.regions()
            cells = np.concatenate([context.region_cells(region) for region in regions])
            value = context.in_cells(cells, given, value)
        return value

    @staticmethod
    def concentration_dependent(context: FenicsxContext, setup: PhysicsSetup) -> bool:
        """Whether the diffusivity depends on the concentration (then the problem is nonlinear)."""
        own = field_name(setup)
        if context.material_nonlinear(DIFFUSIVITY, own):  # a table or an expression (ADR 0045)
            return True
        for source in setup.sources:
            if str(source.type) != "diffusion":
                continue
            value = source.parameters.value(DIFFUSIVITY)
            if isinstance(value, Expression) and own in value.fields:
                return True
        return False

    def _reference_diffusivity(self, context: FenicsxContext, setup: PhysicsSetup) -> Any:
        """D for the SUPG parameter: a D(c) taken at Newton's starting concentration."""
        if not self.concentration_dependent(context, setup):
            return self.diffusivity(context, setup, None)
        reference = context.constant(Quantity.of(_guess(setup), "mol/m**3"))
        return self.diffusivity(context, setup, reference)

    # ------------------------------------------------------------- kinetics

    @staticmethod
    def reaction_rate(context: FenicsxContext, source: Source, c: Any) -> Any:
        """Return the consumption rate r(c) of a nonlinear reaction source, in mol/(m^3*s).

        ``power_law_reaction``: ``k c_ref (c+/c_ref)^n``; ``michaelis_menten``:
        ``V_max c+ / (K_M + c+)``, with ``c+ = max(c, 0)``; times
        ``exp(-E_a/R (1/T - 1/T_ref))`` when ``activation_energy`` is given.

        Parameters
        ----------
        context : FenicsxContext
            The physics' context (other physics' fields, e.g. the temperature).
        source : Source
            A ``power_law_reaction`` or ``michaelis_menten`` source.
        c : UFL expression
            The concentration, in mol/m^3.

        Raises
        ------
        SimulationError
            For another source type, or Arrhenius' law with parameters missing.
        """
        import ufl

        p = source.parameters
        kind = str(source.type)
        positive = ufl.max_value(c, 0.0)
        if kind == "power_law_reaction":
            k = context.value(p.value("rate_constant"))
            order = _constant(p.value("order"))
            c_ref = 1.0
            if "reference_concentration" in p:
                c_ref = _constant(p.value("reference_concentration"))
            # order 0 is a constant consumption (and 0**0 would have no derivative)
            rate: Any = k * c_ref if order == 0 else k * c_ref * (positive / c_ref) ** order
        elif kind == "michaelis_menten":
            v_max = context.value(p.value("maximum_rate"))
            k_m = _constant(p.value("michaelis_constant"))
            rate = v_max * positive / (k_m + positive)
        else:
            msg = f"source {kind} is not a nonlinear reaction"
            raise SimulationError(msg)
        given = [name for name in ARRHENIUS if name in p]
        if not given:
            return rate
        if len(given) < len(ARRHENIUS):  # the model's rule reports it first
            msg = f"source {kind}: Arrhenius' law needs {', '.join(ARRHENIUS)}"
            raise SimulationError(msg)
        energy = _constant(p.value("activation_energy"))
        reference = _constant(p.value("reference_temperature"))
        temperature = context.value(p.value("temperature"), {field_name(context.setup): c})
        return rate * ufl.exp(-energy / GAS_CONSTANT * (1 / temperature - 1 / reference))

    # ------------------------------------------------------------------ SUPG

    def streamline_test(self, context: FenicsxContext, setup: PhysicsSetup, v: Any) -> Any | None:
        """Return the SUPG perturbation ``tau u . grad v`` of the test function, or ``None``.

        ``None`` without an advection source or with ``streamline_stabilization``
        zero. It holds on the regions of the advection source. For scripts and
        tests that add terms to the forms by hand (a manufactured source must be
        tested with ``v`` plus this perturbation to keep the method consistent).
        """
        test = self._streamline_test(context, setup, self._advection(context, setup), v)
        return None if test is None else test.expression

    def with_coupling_source(
        self, context: FenicsxContext, setup: PhysicsSetup, form: Any, v: Any
    ) -> Any:
        """Return a coupling's term, tested with the SUPG perturbation too if there is one."""
        advection = self._advection(context, setup)
        test = self._streamline_test(context, setup, advection, v)
        if advection is None or test is None:
            return form
        return test.with_source(context, form, v, advection.regions)

    def advection_regions(
        self, context: FenicsxContext, setup: PhysicsSetup
    ) -> tuple[Identifier, ...]:
        """Regions of the advection source (all the physics' regions when it names none)."""
        advection = self._advection(context, setup)
        return () if advection is None else advection.regions

    def _rates_note(
        self, context: FenicsxContext, setup: PhysicsSetup, advection: _Advection
    ) -> str | None:
        """Say in an eigenvalue step that the cells are too large for the velocity (ADR 0051)."""
        import ufl

        if not isinstance(context.step, Eigenvalue):
            return None
        u = advection.velocity
        along = context.along(self._reference_diffusivity(context, setup), u)
        number = ufl.sqrt(ufl.dot(u, u)) * context.cell_diameter
        largest = largest_on_cells(
            context,
            number / (2 * ufl.max_value(along, SMALLEST_DIFFUSIVITY)),
            advection.regions,
            mean=bool(context.entity_maps),
        )
        if largest <= 1:
            return None
        factor = advection.factor
        supg = f"on (streamline_stabilization {factor:g})" if factor else "off"
        return (
            f"physics {setup.label}: advection, largest cell Péclet number {largest:.3g} "
            f"(|u| h / 2D); SUPG {supg}: {RATES_MAY_BE_FAR_OFF}"
        )

    def _streamline_test(
        self,
        context: FenicsxContext,
        setup: PhysicsSetup,
        advection: _Advection | None,
        v: Any,
    ) -> StreamlineTest | None:
        import ufl

        if advection is None or advection.factor == 0:
            return None
        u = advection.velocity
        d = self._reference_diffusivity(context, setup)
        # ADR 0048; the floor changes nothing but the quotients of a diffusivity of zero
        along = ufl.max_value(context.along(d, u), SMALLEST_DIFFUSIVITY)
        return streamline_test(
            context,
            u,
            along,
            v,
            factor=advection.factor,
            data=(u, d),
            residual=self._residual_parts(context, setup, advection, v),
        )

    def _residual_parts(
        self, context: FenicsxContext, setup: PhysicsSetup, advection: _Advection, v: Any
    ) -> list[Any]:
        """Parts of the strong residual, in mol/(m^3*s) (per unit of time, the storage).

        They only set the quadrature degree the SUPG terms share, so the
        concentration is a stand-in of the space of ``v``.
        """
        import ufl

        c = ufl.Coefficient(v.ufl_function_space())
        own = {field_name(setup): c}
        dependent = self.concentration_dependent(context, setup)
        diffusivity = self.diffusivity(context, setup, c if dependent else None)
        parts = [
            c,
            _transport_residual(advection, c),
            _diffusive_residual(context, diffusivity, c),
        ]
        for source in setup.sources:
            if self._shared(context, advection, source) is None:
                continue
            kind = str(source.type)
            if kind == "reaction":
                parts.append(context.value(source.parameters.value("rate_constant")) * c)
            elif kind == "species_source":
                parts.append(context.value(source.parameters.value("production_rate"), own))
            elif kind in NONLINEAR_REACTIONS:
                parts.append(self.reaction_rate(context, source, c))
        for state, rate in _exchange_rates(context, setup, c):
            if self._shared(context, advection, state.regions) is not None:
                parts.append(rate)
        return parts

    # ------------------------------------------------------------------ helpers

    def _operator(
        self, context: FenicsxContext, setup: PhysicsSetup, c: Any, v: Any, *, timed: bool
    ) -> list[Any]:
        """Terms bilinear in ``c`` and ``v`` other than diffusion, by time dependence.

        Advection (conservative form), first-order reaction, mass transfer and
        outflow, and the SUPG terms of the residual; ``timed`` selects those whose
        coefficients depend on time (or not).
        """
        import ufl

        terms: list[Any] = []
        advection = self._advection(context, setup)
        reactions = [s for s in setup.sources if str(s.type) == "reaction"]
        if advection is not None and advection.timed == timed:
            u = advection.velocity
            terms.append(-c * ufl.dot(u, ufl.grad(v)) * context.dx(advection.regions))
        for source in reactions:
            rate = source.parameters.value("rate_constant")
            if _timed(rate) == timed:
                dx = _reaction_dx(context, setup, source, on_field=True)
                terms.append(context.value(rate) * c * v * dx)
        for condition in setup.boundary_conditions:
            kind = str(condition.type)
            ds = context.ds(condition.boundaries)
            if kind == "mass_transfer":
                k_m = condition.parameters.value("mass_transfer_coefficient")
                if _timed(k_m) == timed:
                    terms.append(context.value(k_m) * c * v * ds)
            elif kind == "outflow" and advection is not None and advection.timed == timed:
                n = ufl.FacetNormal(context.mesh)
                terms.append(ufl.dot(advection.velocity, n) * c * v * ds)
        test = self._streamline_test(context, setup, advection, v)
        if advection is None or test is None:
            return terms
        if advection.timed == timed:  # the transport part of the strong residual
            residual = _transport_residual(advection, c)
            if not self.concentration_dependent(context, setup):  # else in :meth:`nonlinear`
                diffusivity = self.diffusivity(context, setup, None)
                residual = residual + _diffusive_residual(context, diffusivity, c)
            terms.append(test.tested(context, residual, advection.regions))
        for source in reactions:
            rate = source.parameters.value("rate_constant")
            shared = self._shared(context, advection, source)
            if shared is not None and (advection.timed or _timed(rate)) == timed:
                terms.append(test.tested(context, context.value(rate) * c, shared))
        return terms

    @staticmethod
    def _shared(
        context: FenicsxContext,
        advection: _Advection | None,
        source: Source | tuple[Identifier, ...],
    ) -> tuple[Identifier, ...] | None:
        """Regions of a source (or the given ones) the advection also covers, or ``None``."""
        if advection is None:
            return None
        mine = (source.regions if isinstance(source, Source) else source) or context.regions()
        shared = tuple(r for r in advection.regions if r in mine)
        return shared or None

    @staticmethod
    def _advection(context: FenicsxContext, setup: PhysicsSetup) -> _Advection | None:
        """Read the advection source; ``None`` without one.

        Raises
        ------
        SimulationError
            With more than one advection source, or a velocity component along
            a coordinate the model's space lacks.
        """
        import ufl

        sources = [s for s in setup.sources if str(s.type) == "advection"]
        if not sources:
            return None
        if len(sources) > 1:
            msg = f"physics {setup.label}: at most one advection source, got {len(sources)}"
            raise SimulationError(msg)
        [source] = sources
        p = source.parameters
        names = list(context.coordinates)
        given = [str(name) for name in p.names if str(name).startswith("velocity_")]
        allowed = [f"velocity_{name}" for name in names]
        if wrong := [name for name in given if name not in allowed]:
            msg = (
                f"physics {setup.label}: advection: {', '.join(wrong)} not in the model's "
                f"space; velocity components: {', '.join(allowed)}"
            )
            raise SimulationError(msg)
        values = [p.value(name) if name in given else None for name in allowed]
        components = [
            context.constant(Quantity.of(0, "m/s")) if value is None else context.value(value)
            for value in values
        ]
        velocity = ufl.as_vector(components)
        divergence: Any = None
        components_given = {c: v for c, v in zip(names, values, strict=True) if v is not None}
        read = velocity_read(context, setup, components_given)
        solenoidal = read is not None and read[0].divergence_free and len(read[1]) == len(names)
        if not solenoidal:
            divergence = ufl.div(velocity)
        if not solenoidal and context.axisymmetric:  # div u = (1/r) d(r u_r)/dr + du_z/dz
            divergence = divergence + components[0] / context.radius
        timed = _timed(*(value for value in values if value is not None))
        if "streamline_stabilization" in p:
            stabilization = p.value("streamline_stabilization")
            assert isinstance(stabilization, Quantity)  # constants only (no varies_in)
            factor = stabilization.si_value
        else:  # on by default, save where the stabilised mass would change in time
            transient = not isinstance(context.step, Stationary)
            factor = 0.0 if timed and transient else DEFAULT_STREAMLINE_STABILIZATION
        return _Advection(
            velocity,
            divergence,
            tuple(source.regions) or context.regions(),
            factor,
            timed,
            components_given,
        )


def field_name(setup: PhysicsSetup) -> str:
    """Name of the concentration a setup solves: its own (``field``, ADR 0035) or the default."""
    return str(setup.interface.variables[0].name)


def _reaction_dx(
    context: FenicsxContext, setup: PhysicsSetup, source: Source, *, on_field: bool = False
) -> Any:
    """Volume measure of a source: at the nodes of a state variable it exchanges with."""
    sources = [
        s
        for s in setup.sources
        if str(s.type) in ("reaction", "species_source", *NONLINEAR_REACTIONS)
    ]
    return reaction_measure(context, source, sources, source.regions, on_field=on_field)


def _exchange_rates(
    context: FenicsxContext, setup: PhysicsSetup, c: Any
) -> list[tuple[StateVariableSpec, Any]]:
    """State variable and rate, in mol/(m^3*s), of each ``immobile_exchange`` (ADR 0061).

    None in a stationary step, where the rate is zero.
    """
    if isinstance(context.step, Stationary):
        return []
    own = {field_name(setup): c}
    return [(s, context.value(s.definition[1], own)) for s in setup.source_states()]


def _self_produced(setup: PhysicsSetup, source: Source) -> bool:
    """Whether a ``species_source``'s production reads the species' own concentration."""
    return _reads_itself(setup, source.parameters.value("production_rate"))


def _reads_itself(setup: PhysicsSetup, value: ParameterValue) -> bool:
    """Whether a value reads the concentration the setup solves."""
    return isinstance(value, Expression) and field_name(setup) in value.fields


def _transport_residual(advection: _Advection, c: Any) -> Any:
    """Advective part of the strong residual, ``u . grad c + (div u) c``, in mol/(m^3*s).

    Without the divergence of a velocity that is divergence-free: the one of its finite
    elements is a discretisation error, which SUPG would turn into a source (ADR 0063).
    """
    import ufl

    residual = ufl.dot(advection.velocity, ufl.grad(c))
    return residual if advection.divergence is None else residual + advection.divergence * c


def _diffusive_residual(context: FenicsxContext, diffusivity: Any, c: Any) -> Any:
    """Diffusive part of the strong residual, ``-div(D grad c)``, in mol/(m^3*s).

    ``D`` is a scalar or a tensor (ADR 0048). Axisymmetric models add the
    cylindrical term of the radial flux: (1/r) d/dr (r q_r) = dq_r/dr + q_r / r.
    """
    import ufl

    flux = diffusivity * ufl.grad(c)
    residual = -ufl.div(flux)
    if context.axisymmetric:
        residual = residual - flux[0] / context.radius
    return residual


def _constant(value: ParameterValue) -> float:
    """SI value of a parameter that takes constants only."""
    assert isinstance(value, Quantity)  # no varies_in
    return value.si_value


def _guess(setup: PhysicsSetup) -> float:
    """Newton's uniform start, in mol/m^3 (see :meth:`SpeciesFenicsxFormulation.nonlinear`)."""
    found: list[float] = []
    for condition in setup.boundary_conditions:
        for name in (FIELD, "external_concentration"):
            if name not in condition.parameters:
                continue
            value = condition.parameters.value(name)
            if isinstance(value, Quantity):
                found.append(value.si_value)
            elif not isinstance(value, Expression) or value.depends_on():
                continue  # it varies, or reads a field or a variable of the model
            elif (folded := constant_value(value)) is not None:
                found.append(folded)
    if found:
        return sum(found) / len(found)
    fluxes = [
        c.parameters.value("molar_flux")
        for c in setup.boundary_conditions
        if str(c.type) == "molar_flux"
    ]
    return 1.0 if any(_reads_itself(setup, value) for value in fluxes) else 0.0


SPECIES_FENICSX = SpeciesFenicsxFormulation()
"""Formulation published in the ``omphys.fenicsx`` entry-point group; the model sets the degree."""
