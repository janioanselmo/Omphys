"""Joule heating: the resistive losses of electric currents heat the material (ADR 0018).

The coupling has two roles, bound to physics by the fields they solve (not by
their type): ``electric`` (``electric_potential`` in V, reading the material's
``electrical_conductivity`` in S/m) and ``heat`` (``temperature`` in K, whose
residual is a power per unit volume, W/m^3). It writes the Joule source
``sigma |grad V|^2`` into the heat equation. A conductivity that depends on the
temperature needs nothing here: a table of ``electrical_conductivity`` in
``temperature`` makes the electric physics read the temperature, and the two
physics become one coupled group.
"""

from __future__ import annotations

from omphys.domain.coupling import CouplingInterface, CouplingRole, RoleField
from omphys.domain.physics import FieldVariable, ParameterSpec
from omphys.domain.shared import Identifier, Quantity

ELECTRIC = Identifier("electric")
"""Role of the physics that solves the electric potential."""
HEAT = Identifier("heat")
"""Role of the physics that solves the temperature and receives the Joule heat."""
POTENTIAL = Identifier("electric_potential")
TEMPERATURE = Identifier("temperature")
CONDUCTIVITY = Identifier("electrical_conductivity")

JOULE_HEATING = CouplingInterface(
    name=Identifier("joule_heating"),
    roles=(
        CouplingRole(
            ELECTRIC,
            (FieldVariable(POTENTIAL, "V", description="Electric potential."),),
            material_properties=(
                ParameterSpec(
                    CONDUCTIVITY,
                    "S/m",
                    description="Electrical conductivity sigma.",
                    minimum=Quantity.of(0, "S/m"),
                ),
            ),
        ),
        CouplingRole(
            HEAT,
            (FieldVariable(TEMPERATURE, "K", description="Temperature."),),
            residual_unit="W/m^3",
        ),
    ),
    writes=(HEAT,),
    reads=(RoleField(ELECTRIC, POTENTIAL),),
    description="Joule (resistive) heating: sigma |grad V|^2 into the heat equation",
)
"""Published in the ``omphys.couplings`` entry-point group."""
