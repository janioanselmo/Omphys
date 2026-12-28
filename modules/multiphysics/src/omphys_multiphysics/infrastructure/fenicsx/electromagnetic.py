r"""Electromagnetic heating for FEniCSx: the losses of a wave in the heat equation (ADR 0072).

With :math:`\mathbf{E}` the complex peak value of the field of the role ``electric`` and
:math:`v` the test function of ``heat``, the coupling adds to the heat residual

.. math::

    -\int_{\Omega_c} D \, Q \, v \, dx, \qquad
    Q = \tfrac12 \left( \omega \varepsilon_0 \varepsilon'' + \sigma \right) |\mathbf{E}|^2 ,

over its regions :math:`\Omega_c`. :math:`Q` (W/m³) comes from the formulation of the wave
(``loss_density``), so that the physics that knows the frequency and the medium writes it once.

The walls of a real metal (``surface_impedance``) take :math:`q_w` (W/m², ``wall_loss`` of the
same formulation) in a skin depth, which is a heat of the surface,

.. math::

    -\int_{\Gamma_w} D \, q_w \, v \, ds ,

on the walls :math:`\Gamma_w` beside the regions of the coupling. On an interface with a metal in
which the heat is solved, :math:`v` is that of the side of the metal, where the current flows; it
matters only if the temperature jumps there (a thermal contact). The metal is no region of the
wave there, so its loss cannot enter as :math:`Q` too.

After the solve the coupling reports :math:`\int D \, Q \, dx` per region and in total
(``electromagnetic_power``, W) and :math:`\int D \, q_w \, ds` per wall and in total
(``electromagnetic_wall_power``, W). dolfinx and ufl are imported by what it calls.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.coupling import CouplingSetup
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx.backend import load_formulation
from omphys.infrastructure.fenicsx.coupling import (
    BoundaryIntegrals,
    CoupledGroup,
    CouplingTerm,
    RegionIntegrand,
)
from omphys_multiphysics.domain.electromagnetic_heating import (
    FIELDS,
    heated_walls,
    lossless_refusal,
    lossless_regions,
)
from omphys_multiphysics.infrastructure.fenicsx.joule import JouleHeatingFenicsx

MISSING = 1e-6
"""Part of the power of a wall above which the run says that the temperature does not get it."""


@dataclass(frozen=True, slots=True)
class WallHeat:
    """The heat of one wall, on the mesh of the temperature.

    Parameters
    ----------
    name : str
        The boundary or interface.
    density : Any
        Power given to the temperature, without the duty factor, in W/m^2.
    measure : Any
        Where it is integrated.
    side : str or None
        Side of the interface (``"+"`` or ``"-"``) that receives it; ``None`` on an outer face.
    """

    name: str
    density: Any
    measure: Any
    side: str | None


class ElectromagneticHeatingFenicsx:
    """FEniCSx terms of ``electromagnetic_heating``, in ``omphys.fenicsx.couplings``."""

    supports_contact = True
    """The temperature may jump across contact interfaces (ADR 0020)."""

    @staticmethod
    def heat_density(group: CoupledGroup, setup: CouplingSetup) -> Any | None:
        """Return ``D Q`` in W/m^3 as UFL; ``None`` if only walls have losses.

        Raises
        ------
        SimulationError
            If nothing has losses, or the physics of the wave gives no ``loss_density``.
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
        if density is None:
            return None
        return JouleHeatingFenicsx.duty_factor(group, setup) * density

    @staticmethod
    def _wall_loss(group: CoupledGroup, mesh: Any) -> dict[str, Any]:
        """Return the power that each wall takes, in W/m^2, to be integrated on ``mesh``."""
        import ufl

        context = group["electric"].context
        loss_of = getattr(load_formulation(str(context.setup.interface.name)), "wall_loss", None)
        if loss_of is None:
            return {}
        fields = (group.fields[str(field)] for field in FIELDS)
        found: dict[str, Any] = loss_of(context, context.setup, *fields, ufl.FacetNormal(mesh))
        return found

    def walls(
        self, group: CoupledGroup, setup: CouplingSetup, losses: dict[str, Any] | None = None
    ) -> list[WallHeat]:
        """Return the heat of the walls beside the regions of the coupling.

        ``losses`` stands for the power that each wall takes, in W/m^2.
        """
        context, wave = group["heat"].context, group["electric"].context.setup
        model = context.model
        regions = model.coupling_regions(setup)
        reached = {str(name) for name in heated_walls(model, setup)}
        found = []
        for name, density in (losses or self._wall_loss(group, context.mesh)).items():
            if name not in reached:
                continue
            wall = Identifier(name)
            near = model.inner_side(wave, wall)
            sides = model.geometry.boundary(wall).sides
            if near is None or sides is None:  # an outer boundary of the model
                part = density * self._inside(context, regions) if setup.regions else density
                found.append(WallHeat(name, part, context.ds([wall]), None))
                continue
            metal = next(side for side in sides if side != near)
            if metal not in model.regions_of(context.setup):  # outer for the temperature too
                if near in context.regions():
                    found.append(WallHeat(name, density, context.ds([wall]), None))
            elif metal in context.regions():  # of its continuity group, if the field is broken
                here, there = ("+", "-") if sides[0] == near else ("-", "+")
                found.append(WallHeat(name, density(here), context.dS([wall]), there))
        return found

    @staticmethod
    def _inside(context: Any, regions: tuple[Identifier, ...]) -> Any:
        """Return 1 in the cells of some regions and 0 in the others."""
        import numpy as np
        from dolfinx import fem

        inside = fem.Function(fem.functionspace(context.mesh, ("DG", 0)))
        tags = [context.region_tag(region) for region in regions]
        cells = context.cell_tags.indices[np.isin(context.cell_tags.values, tags)]
        inside.x.array[inside.function_space.dofmap.list[cells, 0]] = 1.0
        return inside

    def terms(self, group: CoupledGroup, setup: CouplingSetup) -> list[CouplingTerm]:
        """Return the sources on the heat role; note what the wave does not heat."""
        heat = group["heat"]
        model = heat.context.model
        notes = []
        if cold := lossless_regions(model, setup):
            notes.append(
                f"coupling {setup.label}: no losses in {', '.join(map(str, cold))} "
                "(neither dielectric_loss nor electrical_conductivity), so the wave does not "
                "heat there"
            )
        if heat.context.regions() == model.regions_of(heat.context.setup):  # not one group of it
            notes += self.missing_heat(group, setup)
        heat.context.notes.extend(note for note in notes if note not in heat.context.notes)

        terms = []
        if (density := self.heat_density(group, setup)) is not None:
            dx = heat.context.dx(model.coupling_regions(setup))
            terms.append(CouplingTerm("heat", -density * heat.test * dx))
        duty = JouleHeatingFenicsx.duty_factor(group, setup)
        for wall in self.walls(group, setup):
            test = heat.test if wall.side is None else heat.test(wall.side)
            terms.append(CouplingTerm("heat", -duty * wall.density * test * wall.measure))
        return terms

    def missing_heat(self, group: CoupledGroup, setup: CouplingSetup) -> list[str]:
        """Say the power of the walls that the temperature does not receive.

        Before the wave is solved, in one coupled group with the temperature, the area instead.
        """
        from dolfinx import fem
        from mpi4py import MPI

        def power(context: Any, form: Any) -> float:
            value = fem.assemble_scalar(context.form(form))
            return float(context.mesh.comm.allreduce(value, op=MPI.SUM))

        wave, heat = group["electric"].context, group["heat"].context
        given = {w.name: power(heat, w.density * w.measure) for w in self.walls(group, setup)}
        notes = []
        for name, density in self._wall_loss(group, wave.mesh).items():
            taken = power(wave, density * wave.ds([Identifier(name)]))
            if taken == 0:
                notes += self._bare_area(group, setup, name, power)
                continue
            missing = taken - given.get(name, 0.0)
            if missing > MISSING * taken:
                notes.append(
                    f"coupling {setup.label}: of the {taken:.4g} W that the wall {name} takes "
                    f"from the wave, {missing:.4g} W are not given to the temperature: that part "
                    "of the wall is beside no region of the coupling"
                )
        return notes

    def _bare_area(
        self,
        group: CoupledGroup,
        setup: CouplingSetup,
        name: str,
        integral: Callable[[Any, Any], float],
    ) -> list[str]:
        """Say the part of a wall that is beside no region of the coupling."""
        from dolfinx import fem

        wave, heat = group["electric"].context, group["heat"].context

        def one(mesh: Any) -> Any:
            """Return a density that the side of an interface may restrict."""
            found = fem.Function(fem.functionspace(mesh, ("DG", 0)))
            found.x.array[:] = 1.0
            return found

        whole = integral(wave, one(wave.mesh) * wave.ds([Identifier(name)]))
        flat = {name: one(heat.mesh)}
        beside = sum(integral(heat, w.density * w.measure) for w in self.walls(group, setup, flat))
        missing = 1 - beside / whole
        if missing <= MISSING:
            return []
        return [
            f"coupling {setup.label}: {100 * missing:.3g} % of the wall {name} is beside no "
            "region of the coupling, and its heat is not given to the temperature"
        ]

    def region_quantities(
        self, group: CoupledGroup, setup: CouplingSetup
    ) -> list[RegionIntegrand]:
        """Return the heat given to each region of the coupling."""
        density = self.heat_density(group, setup)
        if density is None:
            return []
        about = (
            "heat of the wave given to the temperature, with the duty_factor of the coupling; "
            "dissipated_power, of the physics of the wave, is without it"
        )
        return [RegionIntegrand("electromagnetic_power", "W", density, about)]

    def boundary_integrals(
        self, group: CoupledGroup, setup: CouplingSetup
    ) -> list[BoundaryIntegrals]:
        """Return the heat given by each wall."""
        duty = JouleHeatingFenicsx.duty_factor(group, setup)
        forms = {w.name: duty * w.density * w.measure for w in self.walls(group, setup)}
        if not forms:
            return []
        about = (
            "heat of the walls given to the temperature, with the duty_factor of the coupling; "
            "wall_dissipated_power, of the physics of the wave, is without it"
        )
        return [BoundaryIntegrals("electromagnetic_wall_power", "W", forms, about)]


ELECTROMAGNETIC_HEATING_FENICSX = ElectromagneticHeatingFenicsx()
"""Published in the ``omphys.fenicsx.couplings`` entry-point group."""
