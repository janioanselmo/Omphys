r"""Heat conduction for FEniCSx, stationary and transient.

Weak form, for :math:`T` in K and every test function :math:`v` vanishing
where the temperature is fixed:

.. math::

    \int_\Omega k \nabla T \cdot \nabla v \, dx
    + \sum_{\text{conv}} \int_{\Gamma} h T v \, ds
    = \int_\Omega Q v \, dx
    + \sum_{\text{flux}} \int_{\Gamma} q v \, ds
    + \sum_{\text{conv}} \int_{\Gamma} h T_\infty v \, ds

Boundaries without a condition are insulated. Surface radiation adds the
nonlinear term

.. math::

    N(T; v) = \sum_{\text{rad}} \int_{\Gamma} \varepsilon \sigma (T^4 - T_{amb}^4) v \, ds

and the backend then uses Newton's method. A thermal conductivity tabulated in
temperature, :math:`k(T)`, moves the conduction term into :math:`N` as
:math:`\int_\Omega k(T) \nabla T \cdot \nabla v \, dx`. On ``2d_axisymmetric`` models the
context's measures carry the weight :math:`2 \pi r`, which is all the scalar
conduction operator needs in cylindrical coordinates :math:`(r, z)`. A
transient step adds the mass term
:math:`\int_\Omega \rho c_p \, \partial_t T \, v \, dx`; the backend builds the
time scheme. When the density or the heat capacity is tabulated in temperature
the storage is written in enthalpy form (ADR 0024): with

.. math::

    H(T) = \int_{T_{ref}}^{T} \rho(s) c_p(s) \, ds, \qquad T_{ref} = 298.15 \text{ K}

(J/m³, exact from the tables, cubic between their points), a step of the θ
scheme takes :math:`\int_\Omega (H(T^{n+1}) - H(T^n)) v \, dx / \Delta t` in place
of :math:`\int_\Omega \rho c_p (T^{n+1} - T^n) v \, dx / \Delta t` and is solved
with Newton's method. It conserves the stored heat :math:`\int_\Omega H \, dx`
exactly and accounts for a latent-heat peak whatever the step.

Heat flux, convection (``h`` and :math:`T_\infty`), radiation (:math:`\varepsilon`
and :math:`T_{amb}`) and sources may be expressions or tables in space, time
and temperature (ADR 0015), turned into UFL by ``FenicsxContext.value``. Data
in space and time stay in the linear forms: time-dependent loads are
evaluated by the time scheme at the instants it needs. A term moves into
:math:`N`, where Newton's method handles it, when a value depends on the
temperature (:math:`q(T)`, :math:`Q(T)`, :math:`h(T)`, ...) and also when the
convection coefficient depends on time: :math:`h(t) T v` belongs to the
bilinear form, which the backend assembles once. So a linear problem whose
data vary only in time or space keeps the linear path (one factorisation,
right-hand side reassembled at each step).

After solving, the heat flow out of the domain through each named boundary,
:math:`\int_\Gamma -k \nabla T \cdot n \, ds` (outward normal :math:`n`,
so positive when heat leaves), is reported as ``heat_flow``: in W, or W per metre
of depth on plane 2D models. It is the consistent (residual-based) flow that the
backend derives from the weak form (``BoundaryReaction``), not the gradient of
the discrete field: the flows add up to the sources minus the stored heat
exactly, and through a fixed-temperature face they converge faster than the
gradient. :meth:`HeatFenicsxFormulation.gradient_heat_flow` gives the flow from
the gradient, for comparison.

Surface-to-surface radiation (ADR 0022) adds, on each surface :math:`\Gamma_i` of an
enclosure,

.. math::

    \int_{\Gamma_i} \varepsilon_i \sigma T^4 v \, ds - \int_{\Gamma_i} \varepsilon_i G_i v \, ds

to :math:`N`, with the irradiation :math:`G_i` of the patch (one per named boundary,
``patches: boundaries``) a constant that the radiosity balance computes from the
temperature of every surface: a non-local term
(:meth:`HeatFenicsxFormulation.nonlocal_terms`, see
:mod:`~omphys_heat.infrastructure.fenicsx.enclosure`), which the backend updates before
every residual evaluation of Newton's method. Its net radiation per surface is
reported as ``net_radiation``.

A thermal contact resistance :math:`R_c` on an interface :math:`\Gamma` between a
first region :math:`a` and a second :math:`b` (ADR 0020, class 2) breaks the
temperature there: the backend solves one temperature per continuity group
(:math:`T_a`, :math:`T_b`, on sub-meshes) and :meth:`HeatFenicsxFormulation.contact`
couples them with

.. math::

    \int_\Gamma h_c (T_a - T_b)(v_a - v_b) \, dS, \qquad h_c = 1/R_c,

which makes the flux continuous and equal to :math:`h_c (T_a - T_b)` from
:math:`a` into :math:`b`. The other methods (``mass``, ``storage``, ``nonlinear``)
are then called once per group as well, so transient and nonlinear problems
with contact need nothing more here (ADR 0020, PR 7).

**Advection** (ADR 0040). An ``advection`` source with a given velocity
:math:`\mathbf{u}` (m/s) adds the non-conservative transport term

.. math::

    \int_{\Omega_u} \rho c_p \, (\mathbf{u} \cdot \nabla T) \, v \, dx

over its regions :math:`\Omega_u`, so the natural condition of an outlet stays a zero
*conductive* flux, :math:`-k \nabla T \cdot \mathbf{n} = 0`, and ``heat_flow`` stays
the conductive flow. With ``streamline_stabilization: s > 0`` (1 by default) the
streamline-upwind Petrov-Galerkin method (SUPG; Brooks and Hughes 1982, Donea and
Huerta 2003, §2.3 and §5.4) tests the strong residual

.. math::

    r(T) = \rho c_p (\partial_t T + \mathbf{u} \cdot \nabla T) - \nabla \cdot (k \nabla T) - Q

with :math:`\tau \, \mathbf{u} \cdot \nabla v` on every cell, which keeps the method
consistent. These terms share one quadrature degree, that of the rest of their
integrands plus what :math:`\tau` counts for
(:mod:`omphys.infrastructure.fenicsx.streamline`), so that an
elaborate :math:`\tau` does not raise the degree of every cell term.
:math:`\tau` is that of the 1D optimal scheme (exact at the nodes for P1 in 1D at
any Péclet number), on the element size :math:`h_e = h / p` (cell diameter over the
degree) and the thermal diffusivity :math:`\alpha = k / (\rho c_p)`:

.. math::

    \tau = s \, \frac{h_e}{2 |\mathbf{u}|}
    \left( \coth \mathrm{Pe} - \frac{1}{\mathrm{Pe}} \right),
    \qquad \mathrm{Pe} = \frac{|\mathbf{u}| h_e}{2 \alpha},

which tends to :math:`s h_e^2 / (12 \alpha)` where conduction dominates, so the
stabilisation fades there; it does not depend on the time step. It is the same
choice as ``species_transport`` (ADR 0040 explains why). The run notes the largest
cell Péclet number :math:`\rho c_p |\mathbf{u}| h / (2 k)` of the advection and
whether SUPG is on; where the velocity or a material reads another field, it is
evaluated after the solve, at the end of the step
(:meth:`HeatFenicsxFormulation.scalar_quantities`), because a field solved in the same
step has no values yet while the forms are built. An eigenvalue step has the fields of the
steps before it from the start, so there the number is noted at once. Axisymmetric models add the
cylindrical term of the diffusive residual. A velocity that depends on time
multiplies the unknown, so its terms go to :meth:`HeatFenicsxFormulation.nonlinear`
(Newton's method converges in one iteration); in a transient step SUPG is then off
by default and refused when asked for (the stabilised mass would change in time).
Advection refuses :math:`\rho` or :math:`c_p` tabulated in the temperature (the
enthalpy form of ADR 0024 has no advective counterpart yet).

With advection, ``enthalpy_flow`` reports, for each named boundary, the outward
flow of enthalpy carried by the velocity,
:math:`\int_\Gamma \rho c_p T \, \mathbf{u} \cdot \mathbf{n} \, ds` (relative to 0 K;
in the unit of ``heat_flow``). For a divergence-free velocity the energy balance
of a stationary solution is then exact: the sum over the boundaries of
``heat_flow`` plus ``enthalpy_flow`` equals the heat generated.

**A velocity solved by a flow** (ADR 0063) is divergence-free only against the
polynomials of its pressure, of degree :math:`k - 1` for a velocity of degree
:math:`k`. The non-conservative term keeps a uniform temperature exactly at any
degree; its balance is off by :math:`\int \rho c_p T \, \nabla \cdot \mathbf{u} \, dx`,
which is zero to round-off for a temperature of degree up to :math:`k - 1` (the
defaults, P1 on P2-P1, where :math:`\rho c_p` is uniform) and small, not zero, above it;
the run then says so in a note.

dolfinx and ufl are imported inside the methods.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import Expression, constant_value
from omphys.domain.materials import TabulatedModel
from omphys.domain.physics import ModelRule, PhysicsSetup, Source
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
    NonlocalTerm,
    StateQuantity,
    StreamlineTest,
    divergence_note,
    largest_on_cells,
    streamline_test,
)
from omphys.infrastructure.fenicsx.user_state import reaction_measure
from omphys_heat.domain.heat_transfer import HIGH_DEGREE
from omphys_heat.domain.needs import (
    CAPACITY,
    advection_needs,
    convection_is_nonlinear,
    eigen_needs,
    expressed_in_field,
    reads_field,
    reads_time,
    stabilisation,
    storage_needs,
    velocity_given,
)
from omphys_heat.infrastructure.fenicsx.enclosure import STEFAN_BOLTZMANN, radiation_enclosures

FIELD = "temperature"
CONDUCTIVITY = "thermal_conductivity"
TEMPERATURE_PARAMETERS = ("temperature", "external_temperature", "ambient_temperature")
"""Condition parameters that are temperatures, for Newton's starting value."""
START = 293.15
"""Newton's starting temperature when the model gives none, in K."""
HEAT_FLOW_UNITS = {"m^2": "W", "m": "W/m", "1": "W/m^2"}
"""Unit of the boundary heat flow, by the unit of the boundary measure."""
REFERENCE_TEMPERATURE = 298.15
"""Temperature where the enthalpy H(T) of a tabulated heat capacity is zero, in K (ADR 0024)."""


def _own(tables: Iterable[TabulatedModel]) -> tuple[TabulatedModel, ...]:
    """Return the tables in the temperature itself (one in another field is linear in T)."""
    return tuple(table for table in tables if str(table.variable) == FIELD)


@dataclass(slots=True)
class _Advection:
    """The advection source of a setup, in UFL (ADR 0040).

    ``velocity`` in m/s, ``capacity`` the heat capacity per unit volume
    ``rho c_p`` in J/(m^3*K), ``regions`` where it applies, ``factor`` the SUPG
    factor ``s`` and ``timed`` whether the velocity depends on time; ``given`` the
    components as the model gives them, by coordinate.
    """

    velocity: Any
    capacity: Any
    regions: tuple[Identifier, ...]
    factor: float
    timed: bool
    given: dict[str, ParameterValue]


class HeatFenicsxFormulation:
    """Lagrange finite elements for heat conduction.

    The temperature's degree is the model's (``discretization.degree``, read
    through ``context.degree``; ADR 0017), unless the formulation is built
    with a fixed one.

    Parameters
    ----------
    degree : int or None, optional
        Fixed polynomial degree of the temperature, which then ignores the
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

    def element_degree(self, context: FenicsxContext) -> int:
        """Degree of the temperature: the fixed one, or else the model's."""
        return self.degree if self.degree is not None else context.degree

    def stationary(self, context: FenicsxContext, setup: PhysicsSetup) -> LinearForms:
        """Build ``a(T, v) = L(v)`` and the fixed-temperature conditions.

        Radiation, and the terms whose data depend on the temperature (or a
        convection coefficient that depends on time), are left to :meth:`nonlinear`.

        Raises
        ------
        SimulationError
            For an unknown condition.
        """
        import ufl
        from dolfinx import default_scalar_type, fem

        _refuse(eigen_needs, context, setup)
        space = context.function_space(("Lagrange", self.element_degree(context)))
        t, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        dx = context.dx()
        zero = fem.Constant(context.mesh, default_scalar_type(0.0))
        if context.material_nonlinear(CONDUCTIVITY, FIELD):
            a: Any = zero * t * v * dx  # k(T, |grad T|, t, ...) is in :meth:`nonlinear`
        else:  # constant, in space, or in another physics' field (k(V), ADR 0018, 0045)
            k = (  # a scalar, or a tensor K (anisotropic, ADR 0048): K grad T
                context.material_tensor_expression(CONDUCTIVITY, {})
                if context.material_varies(CONDUCTIVITY)
                else context.material_tensor_field(CONDUCTIVITY)
            )
            a = ufl.inner(k * ufl.grad(t), ufl.grad(v)) * dx
        advection = self._advection(context, setup)
        test = self._streamline_test(context, setup, advection, v)
        if advection is not None and not advection.timed:
            for term in self._advection_terms(context, setup, advection, test, t, v, own=False):
                a = a + term
        rhs: Any = zero * v * dx
        bcs = []
        for condition in setup.boundary_conditions:
            kind = str(condition.type)
            p = condition.parameters
            if kind == "temperature":
                bcs.append(context.dirichlet(space, condition.boundaries, p.value("temperature")))
            elif kind == "heat_flux":
                q = p.value("heat_flux")
                if not reads_field(q):
                    rhs += context.value(q) * v * context.ds(condition.boundaries)
            elif kind == "total_power":
                degree = self.element_degree(context)
                [q_n] = context.spread([p.value("power")], condition.boundaries, kind, degree)
                rhs += q_n * v * context.ds(condition.boundaries)
            elif kind == "convection":
                h = p.value("heat_transfer_coefficient")
                t_ext = p.value("external_temperature")
                if convection_is_nonlinear(h, t_ext):
                    continue
                h_ufl = context.value(h)
                ds = context.ds(condition.boundaries)
                a += h_ufl * t * v * ds
                rhs += h_ufl * context.value(t_ext) * v * ds
            elif kind in ("radiation", "surface_to_surface", "thermal_contact"):
                continue  # in :meth:`nonlinear` and :meth:`contact`
            elif kind == "surface_heat_source":
                # Heat deposited on an interface (ADR 0020): T is continuous, so v('+') = v('-').
                q_s = context.value(p.value("heat_flux"))
                rhs += q_s * v("+") * context.dS(condition.boundaries)
            else:
                msg = (
                    f"physics {setup.label}: boundary condition {kind} is not supported by "
                    "the stationary FEniCSx formulation yet"
                )
                raise SimulationError(msg)
        heat_sources = _heat_sources(setup)
        for source in setup.sources:
            if str(source.type) != "heat_source":
                continue
            power = source.parameters.value("power_density")
            if not reads_field(power):
                dx_s = reaction_measure(context, source, heat_sources, source.regions)
                rhs += context.value(power) * v * dx_s
                shared = _shared(context, advection, source.regions)
                if test is not None and shared:  # the source in the SUPG residual
                    rhs += test.tested(context, context.value(power), shared)
        if advection is not None:
            reads = _peclet_reads(context, setup)
            if reads and isinstance(context.step, Eigenvalue):  # what it reads is known already
                context.notes.append(_peclet_of_fields(context, setup, reads))
            elif reads:  # noted in :meth:`scalar_quantities`
                self._reference_conductivity(context)  # refused now, not after the solve
            else:
                context.notes.append(_peclet_note(context, setup, advection))
            degree = self.element_degree(context)
            if note := divergence_note(context, setup, advection.given, degree, HIGH_DEGREE):
                context.notes.append(note)
        if test is not None:
            a, rhs = test.shared(context, a), test.shared(context, rhs)
        return LinearForms(FIELD, space, a, rhs, bcs)

    def contact(
        self, context: FenicsxContext, setup: PhysicsSetup, spaces: Mapping[Identifier, Any]
    ) -> Any:
        """Build ``h_c (T_a - T_b)(v_a - v_b) dS`` over every thermal contact interface.

        ``T_a``, ``v_a`` live in the space of the interface's first region (its
        ``'+'`` side in :meth:`FenicsxContext.dS`), ``T_b``, ``v_b`` in that of the
        second; ``h_c = 1/R_c`` in W/(m^2*K), from ``contact_resistance`` in
        m^2*K/W (it may vary in space and time; the backend moves a term that
        depends on time into Newton's residual in transient steps). ``None``
        without thermal contact.
        """
        import ufl

        form: Any = None
        for condition in setup.boundary_conditions:
            if str(condition.type) != "thermal_contact":
                continue
            h_c = 1.0 / context.value(condition.parameters.value("contact_resistance"))
            for name in condition.boundaries:
                first, second = context.interface_sides(name)
                t_a, v_a = ufl.TrialFunction(spaces[first]), ufl.TestFunction(spaces[first])
                t_b, v_b = ufl.TrialFunction(spaces[second]), ufl.TestFunction(spaces[second])
                jump = (t_a("+") - t_b("-")) * (v_a("+") - v_b("-"))
                term = h_c * jump * context.dS([name])
                form = term if form is None else form + term
        return form

    def mass(self, context: FenicsxContext, setup: PhysicsSetup, space: Any) -> Any:
        """Build ``m(T, v) = rho c_p T v dx``, in J/(m^3*K) times the field.

        Used when ``rho`` and ``c_p`` are constant; tabulated ones go through
        :meth:`storage`, and the backend then does not call this method.

        With SUPG (ADR 0040) the stabilised mass ``rho c_p T tau u . grad v dx`` is
        added over the advection's regions.

        Raises
        ------
        SimulationError
            If a material lacks ``density`` or ``heat_capacity``, or SUPG is asked
            for with a velocity that depends on time.
        """
        import ufl

        t, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        _refuse(storage_needs, context, setup)
        rho = context.material_field("density")
        c_p = context.material_field("heat_capacity")
        form = rho * c_p * t * v * context.dx()
        advection = self._advection(context, setup)
        test = self._streamline_test(context, setup, advection, v)
        if advection is not None and test is not None:
            form = form + test.tested(context, advection.capacity * t, advection.regions)
            form = test.shared(context, form)
        return form

    def storage(self, context: FenicsxContext, setup: PhysicsSetup, u: Any) -> Any | None:
        """Build ``S(T; v) = H(T) v dx`` when ``rho`` or ``c_p`` is tabulated; else ``None``.

        ``H(T)`` is the enthalpy per unit volume relative to
        :data:`REFERENCE_TEMPERATURE`, in J/m^3: the exact integral of the
        product of the tables (``FenicsxContext.material_integral``), and
        ``rho c_p (T - T_ref)`` in regions where both are constant. The backend
        takes ``(S(T^{n+1}; v) - S(T^n; v)) / dt`` (ADR 0024).

        Raises
        ------
        SimulationError
            If a material lacks ``density`` or ``heat_capacity``, or tabulates
            one in a variable other than the temperature, or refuses
            extrapolation.
        """
        import ufl

        if not any(context.material_tables(name) for name in CAPACITY):
            return None
        _refuse(storage_needs, context, setup)
        v = ufl.TestFunction(u.function_space)
        h = context.material_integral(CAPACITY, {FIELD: u}, REFERENCE_TEMPERATURE)
        return h * v * context.dx()

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Build the nonlinear terms; ``None`` when the problem is linear.

        Radiation gives ``eps sigma (T^4 - T_amb^4) v ds``; surface-to-surface
        radiation gives ``eps (sigma T^4 - G) v ds`` on each surface of an enclosure,
        ``G`` set by :meth:`nonlocal_terms`; a conductivity
        tabulated in temperature gives ``k(T) grad T . grad v dx``; a heat
        flux or source that depends on the temperature gives ``-q(T) v ds``
        or ``-Q(T) v dx``; a convection whose coefficient depends on the
        temperature or on time, or whose external temperature depends on the
        temperature, gives ``h (T - T_ext) v ds``. Advection (ADR 0040) with a
        velocity that depends on time gives ``rho c_p u . grad T v dx`` and its SUPG
        terms; with ``k(T)`` the diffusive part of the SUPG residual is here too.

        Newton starts, when nothing better is known, from the highest
        temperature given in the boundary conditions (T^4 is convex, so Newton
        converges from above without going below absolute zero); a temperature
        given as an expression in space or time counts with its mean over its
        boundaries at the current time. Without any, it starts from the middle
        of the conductivity tables, or else from 293.15 K.
        """
        import ufl

        v = ufl.TestFunction(u.function_space)
        fields = {FIELD: u}
        terms: list[Any] = []
        tables = _own(context.material_tables(CONDUCTIVITY))
        if context.material_nonlinear(CONDUCTIVITY, FIELD):  # tables or ADR 0045 expressions
            k = context.material_tensor_expression(CONDUCTIVITY, fields)
            terms.append(ufl.inner(k * ufl.grad(u), ufl.grad(v)) * context.dx())
        for condition in setup.boundary_conditions:
            kind = str(condition.type)
            p = condition.parameters
            if kind not in ("radiation", "heat_flux", "convection"):
                continue  # linear, or on an interface (temperature, surface source, contact)
            ds = context.ds(condition.boundaries)
            if kind == "radiation":
                eps = context.value(p.value("emissivity"), fields)
                t_amb = context.value(p.value("ambient_temperature"), fields)
                terms.append(eps * STEFAN_BOLTZMANN * (u**4 - t_amb**4) * v * ds)
            elif kind == "heat_flux" and reads_field(p.value("heat_flux")):
                terms.append(-context.value(p.value("heat_flux"), fields) * v * ds)
            elif kind == "convection":
                h = p.value("heat_transfer_coefficient")
                t_ext = p.value("external_temperature")
                if convection_is_nonlinear(h, t_ext):
                    h_ufl = context.value(h, fields)
                    terms.append(h_ufl * (u - context.value(t_ext, fields)) * v * ds)
        advection = self._advection(context, setup)
        test = self._streamline_test(context, setup, advection, v)
        heat_sources = _heat_sources(setup)
        for source in setup.sources:
            if str(source.type) != "heat_source":
                continue
            power = source.parameters.value("power_density")
            if reads_field(power):
                power_ufl = context.value(power, fields)
                dx_s = reaction_measure(context, source, heat_sources, source.regions)
                terms.append(-power_ufl * v * dx_s)
                shared = _shared(context, advection, source.regions)
                if test is not None and shared:
                    terms.append(test.tested(context, -power_ufl, shared))
        if advection is not None:
            terms.extend(self._advection_terms(context, setup, advection, test, u, v, own=True))
        terms.extend(e.residual(u, v) for e in radiation_enclosures(context, setup, u))
        if not terms:
            return None
        form = terms[0]
        for term in terms[1:]:
            form = form + term
        if test is not None:
            form = test.shared(context, form)
        return NonlinearTerms(form, self._guess(context, setup, tables))

    def nonlocal_terms(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[NonlocalTerm]:
        """Return one term per radiation enclosure: its irradiation constants, update and Jacobian.

        Cheap: the geometry and the view factors wait for the first update (see
        :mod:`~omphys_heat.infrastructure.fenicsx.enclosure`). ``irradiation: lagged``
        in ``discretization.surface_to_surface`` makes the terms lagged (ADR 0022
        option A).
        """
        return [
            NonlocalTerm(
                e.name,
                tuple(e.irradiation),
                e.update,
                jacobian=e.jacobian,
                lagged=e.settings.irradiation == "lagged",
                report=e.report,
            )
            for e in radiation_enclosures(context, setup, u)
        ]

    # ------------------------------------------------------------------ advection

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

    def stabilised(
        self,
        context: FenicsxContext,
        setup: PhysicsSetup,
        v: Any,
        parts: Iterable[tuple[Any, Iterable[Identifier]]],
        form: Any,
    ) -> Any:
        """Add the SUPG terms of parts of the strong residual that a derived physics has.

        Parameters
        ----------
        context, setup
            As in :meth:`stationary`.
        v : Any
            The test function.
        parts : iterable of (expression, regions)
            Parts of the residual, in W/m^3, among those of :meth:`_residual_parts`, and
            where they act (empty: everywhere).
        form : Any
            The form they go to, which gets the shared quadrature degree. Returned as it is
            without an advection or its stabilisation.
        """
        advection = self._advection(context, setup)
        test = self._streamline_test(context, setup, advection, v)
        if test is None:
            return form
        for part, regions in parts:
            if shared := _shared(context, advection, regions):
                form = form + test.tested(context, part, shared)
        return test.shared(context, form)

    def _streamline_test(
        self,
        context: FenicsxContext,
        setup: PhysicsSetup,
        advection: _Advection | None,
        v: Any,
    ) -> StreamlineTest | None:
        if advection is None or advection.factor == 0:
            return None
        u = advection.velocity
        k = self._reference_conductivity(context)
        diffusivity = context.along(k, u) / advection.capacity  # ADR 0048
        return streamline_test(
            context,
            u,
            diffusivity,
            v,
            factor=advection.factor,
            data=(u, k, advection.capacity),
            residual=self._residual_parts(context, setup, advection, v),
        )

    def _residual_parts(
        self, context: FenicsxContext, setup: PhysicsSetup, advection: _Advection, v: Any
    ) -> list[Any]:
        """Parts of the strong residual, in W/m^3 (per unit of time, the storage).

        They only set the quadrature degree the SUPG terms share, so the unknown is
        a stand-in of the space of ``v``.
        """
        import ufl

        t = ufl.Coefficient(v.ufl_function_space())
        fields = {FIELD: t}
        if context.material_nonlinear(CONDUCTIVITY, FIELD):
            k = context.material_tensor_expression(CONDUCTIVITY, fields)
        else:
            k = self._reference_conductivity(context)
        parts = [
            advection.capacity * t,
            advection.capacity * ufl.dot(advection.velocity, ufl.grad(t)),
            _diffusive_residual(context, k, t),
        ]
        for source in setup.sources:
            if str(source.type) == "heat_source" and _shared(context, advection, source.regions):
                parts.append(context.value(source.parameters.value("power_density"), fields))
        return parts

    def _advection_terms(
        self,
        context: FenicsxContext,
        setup: PhysicsSetup,
        advection: _Advection,
        test: StreamlineTest | None,
        t: Any,
        v: Any,
        *,
        own: bool,
    ) -> list[Any]:
        """Advective term and SUPG residual terms, bilinear (``own=False``) or in ``u``.

        ``own=False`` (for :meth:`stationary`, ``t`` a trial function): the
        terms of a velocity that does not depend on time, with the diffusive
        residual when ``k`` is not tabulated in the temperature. ``own=True``
        (for :meth:`nonlinear`, ``t`` the solution): the terms of a velocity
        that depends on time, and the diffusive residual with ``k(T)``.
        """
        import ufl

        terms: list[Any] = []
        dx = context.dx(advection.regions)
        u = advection.velocity
        transport = advection.capacity * ufl.dot(u, ufl.grad(t))
        k_of_t = context.material_nonlinear(CONDUCTIVITY, FIELD)
        if advection.timed == own:
            terms.append(transport * v * dx)
        if test is None:
            return terms
        if advection.timed == own:
            terms.append(test.tested(context, transport, advection.regions))
        if not k_of_t and advection.timed == own:
            k = self._reference_conductivity(context)
            residual = _diffusive_residual(context, k, t)
            terms.append(test.tested(context, residual, advection.regions))
        elif k_of_t and own:
            k = context.material_tensor_expression(CONDUCTIVITY, {FIELD: t})
            residual = _diffusive_residual(context, k, t)
            terms.append(test.tested(context, residual, advection.regions))
        return terms

    @staticmethod
    def _reference_conductivity(context: FenicsxContext) -> Any:
        """K for SUPG: the DG0 field, or its tables at Newton's start when it depends on T.

        An expression of the temperature, which SUPG does not take, is at the same temperature
        as the tables, or at :data:`START` without any. A conductivity tabulated in another
        physics' field reads that field. A
        tensor (ADR 0048) is returned as such; SUPG takes its value along the
        velocity (``FenicsxContext.along``).
        """
        if not context.material_varies(CONDUCTIVITY):
            return context.material_tensor_field(CONDUCTIVITY)
        if not context.material_nonlinear(CONDUCTIVITY, FIELD):
            return context.material_tensor_expression(CONDUCTIVITY, {})
        tables = _own(context.material_tables(CONDUCTIVITY))
        points = [p.si_value for table in tables for p in (table.points[0], table.points[-1])]
        start = 0.5 * (min(points) + max(points)) if points else START
        middle = context.constant(Quantity.of(start, "K"))
        return context.material_tensor_expression(CONDUCTIVITY, {FIELD: middle})

    @staticmethod
    def _advection(context: FenicsxContext, setup: PhysicsSetup) -> _Advection | None:
        """Read the advection source; ``None`` without one.

        Raises
        ------
        SimulationError
            With more than one advection source, a velocity component along a
            coordinate the model's space lacks, or ``rho`` or ``c_p`` tabulated
            in the temperature.
        """
        import ufl

        sources = [s for s in setup.sources if str(s.type) == "advection"]
        if not sources:
            return None
        if len(sources) > 1:
            msg = f"physics {setup.label}: at most one advection source, got {len(sources)}"
            raise SimulationError(msg)
        _refuse(advection_needs, context, setup)
        [source] = sources
        p = source.parameters
        allowed = [f"velocity_{name}" for name in context.coordinates]
        given = [str(name) for name in p.names if str(name).startswith("velocity_")]
        if wrong := [name for name in given if name not in allowed]:
            msg = (
                f"physics {setup.label}: advection: {', '.join(wrong)} not in the model's "
                f"space; velocity components: {', '.join(allowed)}"
            )
            raise SimulationError(msg)
        values = [p.value(name) if name in given else None for name in allowed]
        if any(isinstance(value, Expression) and FIELD in value.fields for value in values):
            msg = f"physics {setup.label}: advection: the velocity may not depend on {FIELD}"
            raise SimulationError(msg)
        components = [
            context.constant(Quantity.of(0, "m/s")) if value is None else context.value(value)
            for value in values
        ]
        timed = reads_time(*(value for value in values if value is not None))
        return _Advection(
            ufl.as_vector(components),
            _capacity(context, setup),
            tuple(source.regions) or context.regions(),
            _supg_factor(context, setup),
            timed,
            {c: v for c, v in zip(context.coordinates, values, strict=True) if v is not None},
        )

    @staticmethod
    def _guess(
        context: FenicsxContext, setup: PhysicsSetup, tables: Iterable[TabulatedModel]
    ) -> float:
        """Newton's uniform starting value, in K (see :meth:`nonlinear`)."""
        temperatures = []
        for condition in setup.boundary_conditions:
            for name in TEMPERATURE_PARAMETERS:
                if name not in condition.parameters:
                    continue
                value = condition.parameters.value(name)
                known = _known_value(context, value, condition.boundaries)
                if known is not None:
                    temperatures.append(known)
        if temperatures:
            return max(temperatures)
        points = [p.si_value for table in tables for p in (table.points[0], table.points[-1])]
        if points:
            return 0.5 * (min(points) + max(points))
        return START

    def boundary_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[BoundaryIntegrand | BoundaryReaction]:
        """Return the outward heat flow through each boundary, ``heat_flow``.

        The consistent flow of the temperature, positive when heat leaves the
        domain: the backend derives it from the residual of the weak form, whose
        boundary terms are outflows (``h (T - T_inf)``, ``-q``, radiation), so its
        sign and unit are those of ``-k grad(T) . n`` integrated over the boundary.

        With surface-to-surface radiation, also ``net_radiation`` on each radiating
        boundary: the net radiation leaving it, ``eps (sigma T^4 - G)`` integrated, in
        the same unit (it is part of ``heat_flow``).

        With advection (ADR 0040), also ``enthalpy_flow``: the outward enthalpy
        flow ``rho c_p T u . n`` integrated over each boundary (relative to 0 K),
        in the same unit; it is not part of ``heat_flow``, which is conductive.
        """
        unit = HEAT_FLOW_UNITS[context.boundary_measure_unit]
        items: list[BoundaryIntegrand | BoundaryReaction] = [BoundaryReaction("heat_flow", unit)]
        net: dict[str, Any] = {}
        for enclosure in radiation_enclosures(context, setup, u):
            net.update(enclosure.net_radiation(u))
        if net:
            items.append(BoundaryIntegrand("net_radiation", unit, net))
        advection = self._advection(context, setup)
        if advection is not None:
            import numpy as np
            import ufl

            n = ufl.FacetNormal(context.mesh)
            carried = advection.capacity * u * ufl.dot(advection.velocity, n)
            if set(advection.regions) != set(context.regions()):
                cells = np.concatenate([context.region_cells(r) for r in advection.regions])
                carried = context.in_cells(cells, carried)
            items.append(BoundaryIntegrand("enthalpy_flow", unit, carried))
        return items

    def scalar_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[StateQuantity]:
        """Note the cell Péclet number of an advection that reads fields; report no quantity.

        Also where the conductivity is an expression of the temperature.

        The backend calls it after the solve, with the fields solved. While the forms
        are built, those of the same step are still zero (ADR 0018), and so would be
        the velocity.
        """
        if not any(str(source.type) == "advection" for source in setup.sources):
            return []
        reads = _peclet_reads(context, setup)
        if not reads:  # noted in :meth:`stationary`
            return []
        context.notes.append(_peclet_of_fields(context, setup, reads, solved=u))
        return []

    @staticmethod
    def gradient_heat_flow(
        context: FenicsxContext, u: Any, name: str = "heat_flow"
    ) -> BoundaryIntegrand:
        """Return the outward heat flow from the gradient, ``-K grad(T) . n``, as an integrand.

        Not reported by default: it converges at the rate of the gradient
        (order p for Pp elements) and is not conservative. For comparisons.
        Uses k(T) when the conductivity is tabulated, and the tensor ``K`` of an
        anisotropic one (ADR 0048).
        """
        import ufl

        if context.material_varies(CONDUCTIVITY):
            k = context.material_tensor_expression(CONDUCTIVITY, {FIELD: u})
        else:
            k = context.material_tensor_field(CONDUCTIVITY)
        n = ufl.FacetNormal(context.mesh)
        flux = -ufl.dot(k * ufl.grad(u), n)
        return BoundaryIntegrand(name, HEAT_FLOW_UNITS[context.boundary_measure_unit], flux)


def _refuse(rule: ModelRule, context: FenicsxContext, setup: PhysicsSetup) -> None:
    """Raise what a rule of the domain finds; the validation says it too."""
    for finding in rule(context.model, setup, context.step):
        raise SimulationError(f"physics {setup.label}: {finding.message}", finding.path)


def _velocity_given(setup: PhysicsSetup) -> list[ParameterValue]:
    """Return the velocity components the advection source of a setup gives."""
    return [
        value
        for source in setup.sources
        if str(source.type) == "advection"
        for value in velocity_given(source)
    ]


def _supg_factor(context: FenicsxContext, setup: PhysicsSetup) -> float:
    """Return the SUPG factor ``s`` of the advection of a setup, given or by default."""
    [source] = [s for s in setup.sources if str(s.type) == "advection"]
    return stabilisation(source, context.step)


def _capacity(context: FenicsxContext, setup: PhysicsSetup) -> Any:
    """Heat capacity per unit volume ``rho c_p`` for advection, in J/(m^3*K).

    Raises
    ------
    SimulationError
        If ``rho`` or ``c_p`` is missing, or tabulated in the temperature.
    """
    parts = []
    for name in CAPACITY:
        parts.append(
            context.material_expression(name, {})
            if context.material_varies(name)
            else context.material_field(name)
        )
    return parts[0] * parts[1]


def _heat_sources(setup: PhysicsSetup) -> list[Source]:
    """Return the ``heat_source`` sources: the terms an exchange with a state is written with."""
    return [s for s in setup.sources if str(s.type) == "heat_source"]


def _shared(
    context: FenicsxContext, advection: _Advection | None, regions: Iterable[Identifier]
) -> tuple[Identifier, ...]:
    """Regions of a source that the advection also covers (empty without advection)."""
    if advection is None:
        return ()
    mine = tuple(regions) or context.regions()
    return tuple(r for r in advection.regions if r in mine)


def _diffusive_residual(context: FenicsxContext, k: Any, t: Any) -> Any:
    """Diffusive part of the strong residual, ``-div(K grad T)``, in W/m^3.

    ``k`` is a scalar or a tensor (ADR 0048). Axisymmetric models add the
    cylindrical term of the radial flux: (1/r) d/dr (r q_r) = dq_r/dr + q_r / r.
    """
    import ufl

    flux = k * ufl.grad(t)
    residual = -ufl.div(flux)
    if context.axisymmetric:
        residual = residual - flux[0] / context.radius
    return residual


def _peclet_reads(context: FenicsxContext, setup: PhysicsSetup) -> frozenset[str]:
    """Names the cell Péclet number reads, besides the coordinates and the time.

    Fields of other physics, state and global variables and external data, read by the
    velocity, the heat capacity or the conductivity; the temperature too if the conductivity
    is an expression of it (a table of it counts at its reference value).
    """
    found: set[str] = set()
    for value in _velocity_given(setup):
        if isinstance(value, Expression):
            found.update(str(name) for name in value.fields)
            found.update(datum.name for datum in value.external)
    for name in (*CAPACITY, CONDUCTIVITY):
        found.update(context.material_reads(name))
    own = {FIELD} if expressed_in_field(context.model, setup) else set()
    return frozenset(found - {FIELD, "t"} | own)


def _peclet_of_fields(
    context: FenicsxContext, setup: PhysicsSetup, reads: frozenset[str], *, solved: Any = None
) -> str:
    """Return the Péclet note of an advection that reads fields, or that it is not evaluated."""
    known = {FIELD, *context.fields, *context.state_fields, *context.global_fields}
    if missing := sorted(reads - known):  # external data (ADR 0053)
        return (
            f"physics {setup.label}: advection, largest cell Péclet number not evaluated "
            f"(it reads {', '.join(missing)}, not kept after the solve); "
            f"{_supg_note(_supg_factor(context, setup))}"
        )
    advection = HeatFenicsxFormulation._advection(context, setup)
    assert advection is not None
    return _peclet_note(context, setup, advection, solved=solved)


def _peclet_note(
    context: FenicsxContext, setup: PhysicsSetup, advection: _Advection, *, solved: Any = None
) -> str:
    """Return the run's note on the largest cell Péclet number rho c_p |u| h / (2 k) (ADR 0040).

    Over the owned cells of the advection's regions, at the context's time,
    with the conductivity SUPG uses, or that of the solved temperature where it is an
    expression of it; at the middle of each cell, or its mean over
    the cell when the velocity is solved on another mesh (part of the regions,
    ADR 0025), which only an integral reads. ``solved`` is the temperature, after the
    solve: the note then names the time of a transient step.
    """
    import ufl

    u = advection.velocity
    if solved is not None and expressed_in_field(context.model, setup):
        k = context.along(context.material_tensor_expression(CONDUCTIVITY, {FIELD: solved}), u)
    else:
        k = context.along(HeatFenicsxFormulation._reference_conductivity(context), u)
    number = advection.capacity * ufl.sqrt(ufl.dot(u, u)) * context.cell_diameter
    largest = largest_on_cells(
        context, number / (2 * k), advection.regions, mean=bool(context.entity_maps)
    )
    if isinstance(context.step, Eigenvalue) and largest > 1:
        supg = f"on (streamline_stabilization {advection.factor:g})" if advection.factor else "off"
        how = f"SUPG {supg}: {RATES_MAY_BE_FAR_OFF}"
    else:
        how = _supg_note(advection.factor) if advection.factor > 0 or largest > 1 else "SUPG off"
    at = f" at t = {float(context.time.value):g} s"
    when = at if solved is not None and not isinstance(context.step, Stationary) else ""
    return (
        f"physics {setup.label}: advection, largest cell Péclet number {largest:.3g}{when} "
        f"(rho c_p |u| h / 2k); {how}"
    )


def _supg_note(factor: float) -> str:
    """Return what the Péclet note says of SUPG where the number is, or may be, above 1."""
    if factor > 0:
        return f"SUPG on (streamline_stabilization {factor:g})"
    return "SUPG off: the solution may oscillate where it is above 1; refine or turn SUPG on"


def _known_value(
    context: FenicsxContext, value: ParameterValue, boundaries: Iterable[Identifier]
) -> float | None:
    """SI value of a temperature for Newton's start: the constant, or a boundary mean.

    An expression in space or time gives its mean over ``boundaries`` at the
    context's current time; one that depends on the temperature gives ``None``.
    """
    if isinstance(value, Quantity):
        return value.si_value
    assert isinstance(value, Expression)
    if reads_field(value):  # a variable of the model too, which constant_value does not know
        return None
    folded = constant_value(value)
    if folded is not None:
        return folded
    from dolfinx import fem
    from mpi4py import MPI

    ds = context.ds(boundaries)
    comm = context.mesh.comm
    total = comm.allreduce(fem.assemble_scalar(fem.form(context.value(value) * ds)), op=MPI.SUM)
    one = context.constant(Quantity.dimensionless(1))
    area = comm.allreduce(fem.assemble_scalar(fem.form(one * ds)), op=MPI.SUM)
    return float(total / area) if area > 0 else None


HEAT_FENICSX = HeatFenicsxFormulation()
"""Formulation published in the ``omphys.fenicsx`` entry-point group; the model sets the degree."""
