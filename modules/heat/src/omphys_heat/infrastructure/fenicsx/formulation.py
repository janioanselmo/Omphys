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
time scheme.

After solving, the heat flow out of the domain through each named boundary,
:math:`\int_\Gamma -k \nabla T \cdot n \, ds` (outward normal :math:`n`,
so positive when heat leaves), is reported as ``heat_flow``: in W, or W per metre
of depth on plane 2D models. It is computed from the gradient of the discrete
field, so it converges at the rate of the gradient (order p in the mesh size
for Pp elements) and the energy balance holds up to that error. dolfinx and
ufl are imported inside the methods.
"""

from __future__ import annotations

from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import PhysicsSetup
from omphys.infrastructure.fenicsx import (
    BoundaryIntegrand,
    FenicsxContext,
    LinearForms,
    NonlinearTerms,
)

FIELD = "temperature"
STEFAN_BOLTZMANN = 5.670374419e-8
"""Stefan-Boltzmann constant, in W/(m^2*K^4) (exact in the 2019 SI)."""
TEMPERATURE_PARAMETERS = ("temperature", "external_temperature", "ambient_temperature")
"""Condition parameters that are temperatures, for Newton's starting value."""
HEAT_FLOW_UNITS = {"m^2": "W", "m": "W/m", "1": "W/m^2"}
"""Unit of the boundary heat flow, by the unit of the boundary measure."""


class HeatFenicsxFormulation:
    """Lagrange finite elements for heat conduction.

    Parameters
    ----------
    degree : int, optional
        Polynomial degree of the temperature (1 by default).
    """

    supports_axisymmetric = True
    """The forms hold on 2d_axisymmetric models (gradients only, weighted measures)."""

    def __init__(self, degree: int = 1) -> None:
        """Store the element degree."""
        if degree < 1:
            msg = f"degree must be at least 1, got {degree}"
            raise ValueError(msg)
        self.degree = degree

    def stationary(self, context: FenicsxContext, setup: PhysicsSetup) -> LinearForms:
        """Build ``a(T, v) = L(v)`` and the fixed-temperature conditions.

        Radiation is left to :meth:`nonlinear`.

        Raises
        ------
        SimulationError
            For a physics on part of the domain or an unknown condition.
        """
        import ufl
        from dolfinx import default_scalar_type, fem

        context.check_whole_domain()
        space = fem.functionspace(context.mesh, ("Lagrange", self.degree))
        t, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        dx = context.dx()
        zero = fem.Constant(context.mesh, default_scalar_type(0.0))
        if context.material_tables("thermal_conductivity"):
            a: Any = zero * t * v * dx  # conduction with k(T) is in :meth:`nonlinear`
        else:
            k = context.material_field("thermal_conductivity")
            a = k * ufl.inner(ufl.grad(t), ufl.grad(v)) * dx
        rhs: Any = zero * v * dx
        bcs = []
        for condition in setup.boundary_conditions:
            kind = str(condition.type)
            p = condition.parameters
            if kind == "temperature":
                value = default_scalar_type(p.get("temperature").si_value)
                dofs = context.boundary_dofs(space, condition.boundaries)
                bcs.append(fem.dirichletbc(value, dofs, space))
            elif kind == "heat_flux":
                q = context.constant(p.get("heat_flux"))
                rhs += q * v * context.ds(condition.boundaries)
            elif kind == "convection":
                h = context.constant(p.get("heat_transfer_coefficient"))
                t_ext = context.constant(p.get("external_temperature"))
                ds = context.ds(condition.boundaries)
                a += h * t * v * ds
                rhs += h * t_ext * v * ds
            elif kind == "radiation":
                continue
            else:
                msg = (
                    f"physics {setup.label}: boundary condition {kind} is not supported by "
                    "the stationary FEniCSx formulation yet"
                )
                raise SimulationError(msg)
        for source in setup.sources:
            power = context.constant(source.parameters.get("power_density"))
            rhs += power * v * context.dx(source.regions)
        return LinearForms(FIELD, space, a, rhs, bcs)

    def mass(self, context: FenicsxContext, setup: PhysicsSetup, space: Any) -> Any:
        """Build ``m(T, v) = rho c_p T v dx``, in J/(m^3*K) times the field.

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

    def nonlinear(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> NonlinearTerms | None:
        """Build the nonlinear terms; ``None`` without radiation or a tabulated conductivity.

        Radiation gives ``eps sigma (T^4 - T_amb^4) v ds``; a conductivity
        tabulated in temperature gives ``k(T) grad T . grad v dx``. Newton
        starts, when nothing better is known, from the highest temperature
        given in the boundary conditions (T^4 is convex, so Newton converges
        from above without going below absolute zero), or else from the middle
        of the conductivity tables.
        """
        import ufl

        radiation = [c for c in setup.boundary_conditions if str(c.type) == "radiation"]
        tables = context.material_tables("thermal_conductivity")
        if not radiation and not tables:
            return None
        v = ufl.TestFunction(u.function_space)
        terms: list[Any] = []
        if tables:
            k = context.material_expression("thermal_conductivity", {FIELD: u})
            terms.append(k * ufl.inner(ufl.grad(u), ufl.grad(v)) * context.dx())
        for condition in radiation:
            eps = context.constant(condition.parameters.get("emissivity"))
            t_amb = context.constant(condition.parameters.get("ambient_temperature"))
            ds = context.ds(condition.boundaries)
            terms.append(eps * STEFAN_BOLTZMANN * (u**4 - t_amb**4) * v * ds)
        form = terms[0]
        for term in terms[1:]:
            form = form + term
        temperatures = [
            condition.parameters.get(name).si_value
            for condition in setup.boundary_conditions
            for name in TEMPERATURE_PARAMETERS
            if name in condition.parameters
        ]
        if temperatures:
            guess = max(temperatures)
        else:
            points = [p.si_value for table in tables for p in (table.points[0], table.points[-1])]
            guess = 0.5 * (min(points) + max(points))
        return NonlinearTerms(form, guess)

    def boundary_quantities(
        self, context: FenicsxContext, setup: PhysicsSetup, u: Any
    ) -> list[BoundaryIntegrand]:
        """Return the outward heat flow ``-k grad(T) . n``, integrated over each boundary.

        Positive when heat leaves the domain. Uses k(T) when the conductivity
        is tabulated.
        """
        import ufl

        if context.material_tables("thermal_conductivity"):
            k = context.material_expression("thermal_conductivity", {FIELD: u})
        else:
            k = context.material_field("thermal_conductivity")
        n = ufl.FacetNormal(context.mesh)
        flux = -k * ufl.dot(ufl.grad(u), n)
        return [
            BoundaryIntegrand("heat_flow", HEAT_FLOW_UNITS[context.boundary_measure_unit], flux)
        ]


HEAT_FENICSX = HeatFenicsxFormulation()
"""Default formulation (P1), published in the ``omphys.fenicsx`` entry-point group."""
