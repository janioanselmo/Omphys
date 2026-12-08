r"""Heat conduction for FEniCSx, stationary and transient.

Weak form, for :math:`T` in K and every test function :math:`v` vanishing
where the temperature is fixed:

.. math::

    \int_\Omega k \nabla T \cdot \nabla v \, dx
    + \sum_{\text{conv}} \int_{\Gamma} h T v \, ds
    = \int_\Omega Q v \, dx
    + \sum_{\text{flux}} \int_{\Gamma} q v \, ds
    + \sum_{\text{conv}} \int_{\Gamma} h T_\infty v \, ds

Boundaries without a condition are insulated. A transient step adds the mass
term :math:`\int_\Omega \rho c_p \, \partial_t T \, v \, dx`; the backend builds the
time scheme. Radiation is nonlinear and comes with the nonlinear solver. dolfinx
and ufl are imported inside the methods.
"""

from __future__ import annotations

from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import PhysicsSetup
from omphys.infrastructure.fenicsx import FenicsxContext, LinearForms

FIELD = "temperature"


class HeatFenicsxFormulation:
    """Lagrange finite elements for heat conduction.

    Parameters
    ----------
    degree : int, optional
        Polynomial degree of the temperature (1 by default).
    """

    def __init__(self, degree: int = 1) -> None:
        """Store the element degree."""
        if degree < 1:
            msg = f"degree must be at least 1, got {degree}"
            raise ValueError(msg)
        self.degree = degree

    def stationary(self, context: FenicsxContext, setup: PhysicsSetup) -> LinearForms:
        """Build ``a(T, v) = L(v)`` and the fixed-temperature conditions.

        Raises
        ------
        SimulationError
            For radiation (not supported yet) or a physics on part of the domain.
        """
        import ufl
        from dolfinx import default_scalar_type, fem

        context.check_whole_domain()
        space = fem.functionspace(context.mesh, ("Lagrange", self.degree))
        t, v = ufl.TrialFunction(space), ufl.TestFunction(space)
        k = context.material_field("thermal_conductivity")
        dx = context.dx()
        a: Any = k * ufl.inner(ufl.grad(t), ufl.grad(v)) * dx
        rhs: Any = fem.Constant(context.mesh, default_scalar_type(0.0)) * v * dx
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


HEAT_FENICSX = HeatFenicsxFormulation()
"""Default formulation (P1), published in the ``omphys.fenicsx`` entry-point group."""
