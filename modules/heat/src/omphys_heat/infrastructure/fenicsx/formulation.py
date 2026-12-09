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
with contact need nothing more here (ADR 0020, PR 7). dolfinx and ufl are
imported inside the methods.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import Dependence, Expression, constant_value
from omphys.domain.materials import TabulatedModel
from omphys.domain.physics import PhysicsSetup
from omphys.domain.physics.parameters import ParameterValue
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx import (
    BoundaryIntegrand,
    BoundaryReaction,
    FenicsxContext,
    LinearForms,
    NonlinearTerms,
    NonlocalTerm,
)
from omphys_heat.infrastructure.fenicsx.enclosure import STEFAN_BOLTZMANN, radiation_enclosures

FIELD = "temperature"
TEMPERATURE_PARAMETERS = ("temperature", "external_temperature", "ambient_temperature")
"""Condition parameters that are temperatures, for Newton's starting value."""
HEAT_FLOW_UNITS = {"m^2": "W", "m": "W/m", "1": "W/m^2"}
"""Unit of the boundary heat flow, by the unit of the boundary measure."""
REFERENCE_TEMPERATURE = 298.15
"""Temperature where the enthalpy H(T) of a tabulated heat capacity is zero, in K (ADR 0024)."""
CAPACITY = ("density", "heat_capacity")
"""Material properties whose product is the heat capacity per unit volume, in J/(m^3*K)."""


def _own(tables: Iterable[TabulatedModel]) -> tuple[TabulatedModel, ...]:
    """Return the tables in the temperature itself (one in another field is linear in T)."""
    return tuple(table for table in tables if str(table.variable) == FIELD)


def _on_field(*values: ParameterValue) -> bool:
    """Whether any of the values depends on the temperature."""
    return any(Dependence.FIELD in FenicsxContext.depends_on(v) for v in values)


def _convection_is_nonlinear(h: ParameterValue, t_ext: ParameterValue) -> bool:
    """Whether a convection term goes to ``nonlinear``: h(T), h(t) or T_ext(T).

    ``h`` multiplies the unknown, so an ``h`` that depends on time would make
    the bilinear form change in time; Newton's method takes it instead.
    """
    return _on_field(h, t_ext) or Dependence.TIME in FenicsxContext.depends_on(h)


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
            For a physics on part of the domain or an unknown condition.
        """
        import ufl
        from dolfinx import default_scalar_type, fem

        context.check_whole_domain()
        space = context.function_space(("Lagrange", self.element_degree(context)))
        t, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        dx = context.dx()
        zero = fem.Constant(context.mesh, default_scalar_type(0.0))
        tables = context.material_tables("thermal_conductivity")
        if _own(tables):
            a: Any = zero * t * v * dx  # conduction with k(T) is in :meth:`nonlinear`
        else:  # constant, or tabulated in another physics' field (k(V), ADR 0018)
            k = (
                context.material_expression("thermal_conductivity", {})
                if tables
                else context.material_field("thermal_conductivity")
            )
            a = k * ufl.inner(ufl.grad(t), ufl.grad(v)) * dx
        rhs: Any = zero * v * dx
        bcs = []
        for condition in setup.boundary_conditions:
            kind = str(condition.type)
            p = condition.parameters
            if kind == "temperature":
                bcs.append(context.dirichlet(space, condition.boundaries, p.value("temperature")))
            elif kind == "heat_flux":
                q = p.value("heat_flux")
                if not _on_field(q):
                    rhs += context.value(q) * v * context.ds(condition.boundaries)
            elif kind == "convection":
                h = p.value("heat_transfer_coefficient")
                t_ext = p.value("external_temperature")
                if _convection_is_nonlinear(h, t_ext):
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
        for source in setup.sources:
            power = source.parameters.value("power_density")
            if not _on_field(power):
                rhs += context.value(power) * v * context.dx(source.regions)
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

        Raises
        ------
        SimulationError
            If a material lacks ``density`` or ``heat_capacity``.
        """
        import ufl

        t, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        rho = context.material_field("density")
        c_p = context.material_field("heat_capacity")
        return rho * c_p * t * v * context.dx()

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
        temperature, gives ``h (T - T_ext) v ds``.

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
        tables = _own(context.material_tables("thermal_conductivity"))
        if tables:
            k = context.material_expression("thermal_conductivity", fields)
            terms.append(k * ufl.inner(ufl.grad(u), ufl.grad(v)) * context.dx())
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
            elif kind == "heat_flux" and _on_field(p.value("heat_flux")):
                terms.append(-context.value(p.value("heat_flux"), fields) * v * ds)
            elif kind == "convection":
                h = p.value("heat_transfer_coefficient")
                t_ext = p.value("external_temperature")
                if _convection_is_nonlinear(h, t_ext):
                    h_ufl = context.value(h, fields)
                    terms.append(h_ufl * (u - context.value(t_ext, fields)) * v * ds)
        for source in setup.sources:
            power = source.parameters.value("power_density")
            if _on_field(power):
                terms.append(-context.value(power, fields) * v * context.dx(source.regions))
        terms.extend(e.residual(u, v) for e in radiation_enclosures(context, setup, u))
        if not terms:
            return None
        form = terms[0]
        for term in terms[1:]:
            form = form + term
        return NonlinearTerms(form, self._guess(context, setup, tables))

    def nonlocal_terms(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[NonlocalTerm]:
        """Return one term per radiation enclosure: its irradiation constants and update.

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
                lagged=e.settings.irradiation == "lagged",
                report=e.report,
            )
            for e in radiation_enclosures(context, setup, u)
        ]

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
        return 293.15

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
        """
        unit = HEAT_FLOW_UNITS[context.boundary_measure_unit]
        items: list[BoundaryIntegrand | BoundaryReaction] = [BoundaryReaction("heat_flow", unit)]
        net: dict[str, Any] = {}
        for enclosure in radiation_enclosures(context, setup, u):
            net.update(enclosure.net_radiation(u))
        if net:
            items.append(BoundaryIntegrand("net_radiation", unit, net))
        return items

    @staticmethod
    def gradient_heat_flow(
        context: FenicsxContext, u: Any, name: str = "heat_flow"
    ) -> BoundaryIntegrand:
        """Return the outward heat flow from the gradient, ``-k grad(T) . n``, as an integrand.

        Not reported by default: it converges at the rate of the gradient
        (order p for Pp elements) and is not conservative. For comparisons.
        Uses k(T) when the conductivity is tabulated.
        """
        import ufl

        if context.material_tables("thermal_conductivity"):
            k = context.material_expression("thermal_conductivity", {FIELD: u})
        else:
            k = context.material_field("thermal_conductivity")
        n = ufl.FacetNormal(context.mesh)
        flux = -k * ufl.dot(ufl.grad(u), n)
        return BoundaryIntegrand(name, HEAT_FLOW_UNITS[context.boundary_measure_unit], flux)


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
    folded = constant_value(value)
    if folded is not None:
        return folded
    if _on_field(value):
        return None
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
