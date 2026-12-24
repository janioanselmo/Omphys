r"""Joule heating for FEniCSx: the source :math:`\sigma |\nabla V|^2` in the heat equation.

An anisotropic conductivity (a tensor, ADR 0048) gives
:math:`\nabla V \cdot \sigma \nabla V = E \cdot \sigma E` instead.

With :math:`V` the potential of the physics bound to the role ``electric`` and
:math:`v` the test function of the physics bound to ``heat``, the coupling adds
to the heat residual

.. math::

    -\int_{\Omega_c} \sigma \, \nabla V \cdot \nabla V \; v \, dx

over the coupling's regions :math:`\Omega_c` (by default where both physics
apply), a source of power per unit volume in W/m³. :math:`\sigma` is the
electric physics' conductivity, read with its context: a constant, a table in
the potential, or a table in the temperature (then the term depends on the
unknown of the heat physics, and Newton's method has its derivative). On
``2d_axisymmetric`` models the heat context's measure carries the weight
:math:`2 \pi r`.

A ``duty_factor`` :math:`D` (ADR 0040) multiplies the source: the heat of a
pulsed field averaged over its cycle, :math:`D \sigma |\nabla V|^2`, with
:math:`V` the potential during a pulse. It may depend on space and time
(evaluated by the heat context).

A contact of the electric physics (``electrical_contact``, ``thin_resistive_layer``;
ADR 0020) dissipates :math:`q_c = g_c (V_a - V_b)^2` (W/m²) on its interface
:math:`\Gamma` between the regions :math:`a` and :math:`b`. Half of it is deposited on
each side (on a side left out of the coupling's regions, nothing):

.. math::

    -\int_\Gamma D \, q_c \, \tfrac12 (v_a + v_b) \, dS .

With a continuous temperature :math:`v_a = v_b` and the partition does not matter; with a
thermal resistance on the same interface it does: the two sides then differ by
:math:`R_{th}` times the heat that crosses.

After the solve the coupling reports, per region and in total, the Joule
power :math:`P = \int D \sigma |\nabla V|^2 dx` (``joule_power``: W, or W per
metre of depth on plane 2D models): with insulated sides and :math:`D = 1` it equals the
electric power :math:`\sum V I` of the terminals (with :math:`D < 1`, :math:`D` times
it, the mean power over the cycle). The power of the contacts is not in it: the electric
physics reports it, per interface, as ``contact_power`` (without :math:`D`).
dolfinx and ufl are imported inside the methods.
"""

from __future__ import annotations

from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.coupling import CouplingSetup
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx.backend import load_formulation
from omphys.infrastructure.fenicsx.coupling import CoupledGroup, CouplingTerm, RegionIntegrand

POWER_UNITS = {"m^2": "W", "m": "W/m", "1": "W/m^2"}
"""Unit of a volume integral of W/m^3, by the unit of the boundary measure."""


class JouleHeatingFenicsx:
    """FEniCSx terms of ``joule_heating``, published in ``omphys.fenicsx.couplings``."""

    supports_contact = True
    """Either field may jump across contact interfaces (ADR 0020)."""

    @staticmethod
    def power_density(group: CoupledGroup) -> Any:
        r"""Return :math:`\nabla V \cdot \sigma \nabla V = E \cdot \sigma E`, in W/m^3, as UFL.

        :math:`\sigma |\nabla V|^2` for a scalar conductivity; a tensor one
        (anisotropic, ADR 0048) gives the quadratic form.
        """
        import ufl

        electric = group["electric"]
        potential = electric.u
        sigma = electric.context.material_tensor_expression(
            "electrical_conductivity", {"electric_potential": potential}
        )
        return ufl.inner(sigma * ufl.grad(potential), ufl.grad(potential))

    @staticmethod
    def duty_factor(group: CoupledGroup, setup: CouplingSetup) -> Any:
        """Return the duty factor ``D`` (dimensionless) as UFL; 1 when not given."""
        context = group["heat"].context
        if "duty_factor" not in setup.parameters:
            return context.constant(Quantity.dimensionless(1))
        return context.value(setup.parameters.value("duty_factor"))

    def terms(self, group: CoupledGroup, setup: CouplingSetup) -> list[CouplingTerm]:
        """Return the Joule source on the heat role, with the minus sign of a source."""
        heat = group["heat"]
        regions = heat.context.model.coupling_regions(setup)
        source = self.duty_factor(group, setup) * self.power_density(group)
        terms = [CouplingTerm("heat", -source * heat.test * heat.context.dx(regions))]
        return terms + self.contact_terms(group, setup)

    def contact_terms(self, group: CoupledGroup, setup: CouplingSetup) -> list[CouplingTerm]:
        """Return the heat of the electric contacts, half on each side in the coupling.

        Only the sides the heat role has: one continuity group of a broken temperature
        may have one side alone, and gets that side's half.
        """
        electric, heat = group["electric"], group["heat"]
        formulation = load_formulation(str(electric.context.setup.interface.name))
        heat_of = getattr(formulation, "contact_heat", None)
        if heat_of is None:
            return []
        context = heat.context
        regions = context.model.coupling_regions(setup)
        terms = []
        for name, power in heat_of(context, electric.context.setup, electric.u).items():
            interface = Identifier(name)
            sides = context.interface_sides(interface)
            missing = [s for s in sides if s not in context.model.regions_of(context.setup)]
            if missing and any(side in regions for side in sides):
                msg = (
                    f"the heat of the contact on interface {name} needs physics {heat.label} on "
                    f"both sides, and it does not apply in {', '.join(map(str, missing))}"
                )
                raise SimulationError(msg)
            tests = [
                heat.test(sign)
                for sign, side in zip("+-", sides, strict=True)
                if side in context.regions() and side in regions
            ]
            source = self.duty_factor(group, setup) * power
            terms += [
                CouplingTerm("heat", -0.5 * source * test * context.dS([interface]))
                for test in tests
            ]
        return terms

    def region_quantities(
        self, group: CoupledGroup, setup: CouplingSetup
    ) -> list[RegionIntegrand]:
        """Return the (cycle-mean) Joule power, integrated over each region of the coupling."""
        unit = POWER_UNITS[group["heat"].context.boundary_measure_unit]
        power = self.duty_factor(group, setup) * self.power_density(group)
        return [RegionIntegrand("joule_power", unit, power)]


JOULE_HEATING_FENICSX = JouleHeatingFenicsx()
"""Published in the ``omphys.fenicsx.couplings`` entry-point group."""
