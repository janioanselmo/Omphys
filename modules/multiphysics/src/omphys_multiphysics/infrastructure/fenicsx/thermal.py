r"""Thermal expansion for FEniCSx: the thermal strain of a temperature field in a solid.

With :math:`T` the temperature of the physics bound to the role ``heat`` and
:math:`\mathbf{v}` the test function of the physics bound to ``solid``, the
coupling adds to the solid's residual

.. math::

    -\int_{\Omega_c} \boldsymbol{\sigma}^*(\boldsymbol{\varepsilon}_{th}) :
    \boldsymbol{\varepsilon}(\mathbf{v}) \, dx, \qquad
    \boldsymbol{\varepsilon}_{th} = \alpha (T - T_{ref}) \mathbf{I}

over the coupling's regions :math:`\Omega_c`, so that the solid's stress is
:math:`\boldsymbol{\sigma}(\mathbf{u}) - \boldsymbol{\sigma}^*`.
:math:`\boldsymbol{\sigma}^*` is the stress of the fully restrained thermal
strain, which the solid formulation computes for its own hypothesis (3D,
axisymmetric and plane strain: :math:`(3\lambda + 2\mu)\,\alpha\,\Delta T`
on the diagonal; plane stress: :math:`E \alpha \Delta T / (1 - \nu)`). The coupling
hands the strain to the solid through the extension point it publishes in its
context's ``store`` (key ``solid.eigenstrain``; the coupling does not import the
solid module, ADR 0018), and the solid's von Mises stress and reactions then
include it. With a hyperelastic solid the integrand is that of the
multiplicative split :math:`\mathbf{F} = \mathbf{F}_e \mathbf{F}_\theta`,
:math:`\mathbf{F}_\theta = (1 + \alpha \Delta T) \mathbf{I}` (the solid's
formulation documents it), integrated with the measure the solid publishes under
``solid.eigenstrain.measure`` (the quadrature of its nonlinear forms).

alpha is zero outside the coupling's regions; in each region it is the
material's constant, its table in the temperature, linearly interpolated and held
constant outside the table, or its expression. All three are the secant coefficient about
:math:`T_{ref}`, which multiplies :math:`T - T_{ref}` as it stands. The run says when the
temperature leaves the table, or the ``valid_for`` range of a constant or an expression.

The integrand is evaluated cell by cell, so either field may jump on an interface (ADR
0020): each side of a ``thermal_contact`` strains with its own temperature. A solid whose
displacement jumps is asked for once per group of regions, with that group's measure and
test function, and once as a whole, whose eigenstrain its stresses subtract. dolfinx and
ufl are imported inside the methods.
"""

from __future__ import annotations

from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.coupling import CouplingSetup
from omphys.domain.materials import (
    ConstantModel,
    ExpressionModel,
    Property,
    TabulatedModel,
)
from omphys.infrastructure.fenicsx.coupling import (
    CoupledGroup,
    CouplingEnergy,
    CouplingTable,
    CouplingTerm,
)
from omphys.infrastructure.fenicsx.expressions import interpolate_table
from omphys_multiphysics.domain.thermal_expansion import expansion_refusal

EIGENSTRAIN_KEY = "solid.eigenstrain"
"""Where the solid formulation publishes its eigenstrain function (``omphys_solid``)."""
MEASURE_KEY = EIGENSTRAIN_KEY + ".measure"
"""Where it publishes ``measure(regions)``, the measure of its integrand (optional)."""
EXPANSION = "thermal_expansion_coefficient"
PLANE_STRESS = "solid_mechanics_plane_stress"
"""The solid interface in plane stress, whose restrained thermal strain stores less energy."""


def _limits(alpha: Property) -> tuple[float, float] | None:
    """Temperatures, in K, for which alpha is given: its table, or else its ``valid_for``."""
    if isinstance(alpha.model, TabulatedModel):
        points = [point.si_value for point in alpha.model.points]
        return min(points), max(points)
    for valid in alpha.valid_for:
        if str(valid.variable) == "temperature" and valid.minimum.si_unit == "K":
            return valid.minimum.si_value, valid.maximum.si_value
    return None


class ThermalExpansionFenicsx:
    """FEniCSx terms of ``thermal_expansion``, published in ``omphys.fenicsx.couplings``."""

    supports_contact = True
    """The temperature and the displacement may jump on interfaces (module docstring)."""

    @staticmethod
    def expansion_coefficient(group: CoupledGroup, setup: CouplingSetup, temperature: Any) -> Any:
        """Return alpha (1/K) as a UFL expression: per region, zero outside the coupling's.

        Raises
        ------
        SimulationError
            If a region's material gives an alpha that the coupling does not take
            (:func:`~omphys_multiphysics.domain.thermal_expansion.expansion_refusal`).
        """
        from dolfinx import fem

        context = group["solid"].context
        space = fem.functionspace(context.mesh, ("DG", 0))
        constant = fem.Function(space, name=EXPANSION)
        expression: Any = constant
        for region in context.model.coupling_regions(setup):
            material = context.model.material_of(region)
            if material is None:  # pragma: no cover - the model checks this
                msg = f"region {region} has no material"
                raise SimulationError(msg)
            model = material.get_property(EXPANSION).model
            cells = context.cell_tags.find(context.region_tag(region))
            if isinstance(model, ConstantModel):
                constant.x.array[cells] = model.value.si_value
                continue
            if refusal := expansion_refusal(context.model, setup, region):
                raise SimulationError(refusal)  # the validation says it too
            if isinstance(model, ExpressionModel):
                value = context.value(model.expression, {"temperature": temperature})
                expression = expression + context.in_cells(cells, value)
                continue
            assert isinstance(model, TabulatedModel)
            indicator = fem.Function(space)
            indicator.x.array[cells] = 1.0
            indicator.x.scatter_forward()
            expression = expression + indicator * interpolate_table(model, temperature)
        constant.x.scatter_forward()
        return expression

    def thermal_strain(self, group: CoupledGroup, setup: CouplingSetup) -> Any:
        """Return the 3x3 thermal strain alpha (T - T_ref) I as a UFL tensor (dimensionless)."""
        import ufl

        solid = group["solid"]
        temperature = group["heat"].u
        alpha = self.expansion_coefficient(group, setup, temperature)
        reference = solid.context.value(setup.parameters.value("reference_temperature"))
        return alpha * (temperature - reference) * ufl.Identity(3)

    def terms(self, group: CoupledGroup, setup: CouplingSetup) -> list[CouplingTerm]:
        """Return the thermal stress on the solid role, with the minus sign of a load.

        Raises
        ------
        SimulationError
            If the solid physics publishes no eigenstrain extension point.
        """
        solid = group["solid"]
        add = solid.context.store.get(EIGENSTRAIN_KEY)
        if add is None:
            msg = (
                f"physics {solid.label} takes no eigenstrain (its formulation does not "
                f"publish {EIGENSTRAIN_KEY!r}); thermal_expansion needs solid_mechanics"
            )
            raise SimulationError(msg)
        regions = solid.context.model.coupling_regions(setup)
        integrand = add(self.thermal_strain(group, setup), solid.test)
        measure_of = solid.context.store.get(MEASURE_KEY)
        dx = solid.context.dx(regions) if measure_of is None else measure_of(regions)
        return [CouplingTerm("solid", -integrand * dx)]

    def tables(self, group: CoupledGroup, setup: CouplingSetup) -> list[CouplingTable]:
        """Return the table, or the ``valid_for`` range, of each material's alpha in T."""
        model = group["solid"].context.model
        found: dict[str, CouplingTable] = {}
        for region in model.coupling_regions(setup):
            material = model.material_of(region)
            if material is None:  # pragma: no cover - the model checks this
                continue
            alpha = material.get_property(EXPANSION)
            limits = _limits(alpha)
            if limits is None:
                continue
            earlier = found.get(str(material.id))
            regions = (region,) if earlier is None else (*earlier.regions, region)
            constant = not isinstance(alpha.model, TabulatedModel)
            found[str(material.id)] = CouplingTable(EXPANSION, "heat", limits, regions, constant)
        return list(found.values())

    def zero_field_energy(self, group: CoupledGroup, setup: CouplingSetup) -> list[CouplingEnergy]:
        r"""Return the elastic energy of the fully restrained thermal strain, in J (J/m in 2D).

        With :math:`s = \alpha (T - T_{ref})` and the isotropic strain :math:`s
        \mathbf{I}`, :math:`\tfrac12 \varepsilon_{th} : C : \varepsilon_{th} =
        \tfrac32 E s^2 / (1 - 2\nu)` (3D, axisymmetric and plane strain, where
        :math:`\varepsilon_{zz}` is restrained) and :math:`E s^2 / (1 - \nu)` in plane
        stress (:math:`\sigma_{zz} = 0`). With the term :math:`g(\mathbf{u})` it makes
        the solid's stored energy :math:`\tfrac12 a(\mathbf{u}, \mathbf{u}) + g(\mathbf{u})
        + c = \tfrac12 \int (\varepsilon - \varepsilon_{th}) : C : (\varepsilon -
        \varepsilon_{th})`, for the energy balance of a dynamic solid (ADR 0028).
        """
        solid = group["solid"]
        context = solid.context
        regions = context.model.coupling_regions(setup)
        strain = self.thermal_strain(group, setup)[0, 0]
        young = context.material_field("youngs_modulus")
        nu = context.material_field("poissons_ratio")
        if str(context.setup.interface.name) == PLANE_STRESS:
            density = young * strain**2 / (1 - nu)
        else:
            density = 1.5 * young * strain**2 / (1 - 2 * nu)
        return [CouplingEnergy("solid", density * context.dx(regions))]


THERMAL_EXPANSION_FENICSX = ThermalExpansionFenicsx()
"""Published in the ``omphys.fenicsx.couplings`` entry-point group."""
