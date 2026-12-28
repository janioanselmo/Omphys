r"""Electromagnetic heating for FEniCSx: the losses of a wave in the heat equation (ADR 0072).

With :math:`\mathbf{E}` the complex peak value of the field of the role ``electric`` and
:math:`v` the test function of ``heat``, the coupling adds to the heat residual

.. math::

    -\int_{\Omega_c} D \, Q \, v \, dx, \qquad
    Q = \tfrac12 \left( \omega \varepsilon_0 \varepsilon'' + \sigma \right) |\mathbf{E}|^2 ,

over its regions :math:`\Omega_c`. :math:`Q` (W/m³) comes from the formulation of the wave
(``loss_density``), so that the physics that knows the frequency and the medium writes it once.
After the solve the coupling reports :math:`\int D \, Q \, dx` per region and in total
(``electromagnetic_power``, W). dolfinx and ufl are imported by what it calls.
"""

from __future__ import annotations

from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.coupling import CouplingSetup
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx.backend import load_formulation
from omphys.infrastructure.fenicsx.coupling import CoupledGroup, CouplingTerm, RegionIntegrand
from omphys_multiphysics.domain.electromagnetic_heating import (
    FIELDS,
    lossless_refusal,
    lossless_regions,
)
from omphys_multiphysics.infrastructure.fenicsx.joule import JouleHeatingFenicsx


class ElectromagneticHeatingFenicsx:
    """FEniCSx terms of ``electromagnetic_heating``, in ``omphys.fenicsx.couplings``."""

    supports_contact = True
    """The temperature may jump across contact interfaces (ADR 0020)."""

    @staticmethod
    def heat_density(group: CoupledGroup, setup: CouplingSetup) -> Any:
        """Return ``D Q`` in W/m^3 as UFL.

        Raises
        ------
        SimulationError
            If no region has losses, or the physics of the wave gives no ``loss_density``.
        """
        context = group["electric"].context
        if refusal := lossless_refusal(context.model, setup):
            raise SimulationError(refusal)  # the validation says it too
        name = str(context.setup.interface.name)
        density_of = getattr(load_formulation(name), "loss_density", None)
        if density_of is None:
            msg = f"physics of type {name} gives no loss_density, the heat of its field"
            raise SimulationError(msg)
        real, imag = (group.fields[str(field)] for field in FIELDS)
        density = density_of(context, context.setup, real, imag)
        return JouleHeatingFenicsx.duty_factor(group, setup) * density

    def terms(self, group: CoupledGroup, setup: CouplingSetup) -> list[CouplingTerm]:
        """Return the source on the heat role; note the regions that nothing heats."""
        heat = group["heat"]
        model = heat.context.model
        term = -self.heat_density(group, setup) * heat.test
        if cold := lossless_regions(model, setup):
            note = (
                f"coupling {setup.label}: no losses in {', '.join(map(str, cold))} "
                "(neither dielectric_loss nor electrical_conductivity), so the wave does not "
                "heat there"
            )
            if note not in heat.context.notes:
                heat.context.notes.append(note)
        for note in self.wall_notes(group, setup):
            if note not in heat.context.notes:
                heat.context.notes.append(note)
        return [CouplingTerm("heat", term * heat.context.dx(model.coupling_regions(setup)))]

    @staticmethod
    def wall_notes(group: CoupledGroup, setup: CouplingSetup) -> list[str]:
        """Say the power that the walls of the wave take, which the coupling does not give."""
        from dolfinx import fem
        from mpi4py import MPI

        context = group["electric"].context
        loss_of = getattr(load_formulation(str(context.setup.interface.name)), "wall_loss", None)
        if loss_of is None:
            return []
        notes = []
        fields = (group.fields[str(field)] for field in FIELDS)
        for name, density in loss_of(context, context.setup, *fields).items():
            form = context.form(density * context.ds([Identifier(name)]))
            power = context.mesh.comm.allreduce(float(fem.assemble_scalar(form)), op=MPI.SUM)
            notes.append(
                f"coupling {setup.label}: the wall {name} takes {power:.4g} W from the wave, "
                "which is not given to the temperature: only the losses inside the regions are"
            )
        return notes

    def region_quantities(
        self, group: CoupledGroup, setup: CouplingSetup
    ) -> list[RegionIntegrand]:
        """Return the heat given to each region of the coupling."""
        about = (
            "heat of the wave given to the temperature, with the duty_factor of the coupling; "
            "dissipated_power, of the physics of the wave, is without it"
        )
        density = self.heat_density(group, setup)
        return [RegionIntegrand("electromagnetic_power", "W", density, about)]


ELECTROMAGNETIC_HEATING_FENICSX = ElectromagneticHeatingFenicsx()
"""Published in the ``omphys.fenicsx.couplings`` entry-point group."""
