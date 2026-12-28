"""Joule heating: the resistive losses of electric currents heat the material (ADR 0018).

The coupling has two roles, bound to physics by the fields they solve (not by
their type): ``electric`` (``electric_potential`` in V, reading the material's
``electrical_conductivity`` in S/m) and ``heat`` (``temperature`` in K, whose
residual is a power per unit volume, W/m^3). It writes the Joule source
``sigma |grad V|^2`` into the heat equation. A conductivity that depends on the
temperature needs nothing here: a table of ``electrical_conductivity`` in
``temperature`` makes the electric physics read the temperature, and the two
physics become one coupled group.

``duty_factor`` (dimensionless, in [0, 1], 1 by default; ADR 0040) multiplies the
source: the heat of a pulsed field averaged over its cycle, ``D sigma |grad V|^2``
with ``V`` the potential *during* a pulse. Over times much longer than the period
the temperature follows that mean source. It may be written as the product of the
pulse width and the repetition rate with their units (``100 us * 1 kHz`` is 0.1),
or as an expression in space and time (a train of pulses switched on later).
"""

from __future__ import annotations

from collections.abc import Iterator

from omphys.domain.coupling import CouplingInterface, CouplingRole, CouplingSetup, RoleField
from omphys.domain.expressions import Dependence
from omphys.domain.model import SimulationModel
from omphys.domain.physics import FieldVariable, Finding, ParameterSpec
from omphys.domain.shared import Identifier, Quantity
from omphys.domain.study import Step

ELECTRIC = Identifier("electric")
"""Role of the physics that solves the electric potential."""
HEAT = Identifier("heat")
"""Role of the physics that solves the temperature and receives the Joule heat."""
POTENTIAL = Identifier("electric_potential")
TEMPERATURE = Identifier("temperature")
CONDUCTIVITY = Identifier("electrical_conductivity")
DUTY_FACTOR = Identifier("duty_factor")
CONTACTS = ("electrical_contact", "thin_resistive_layer")
"""Conditions of electric currents that dissipate heat on an interface (ADR 0020)."""


def one_sided_heat_refusal(
    model: SimulationModel, setup: CouplingSetup, heat: Identifier, interface: Identifier
) -> str | None:
    """Refuse the heat of a contact with the temperature on one side only, or ``None``.

    Half of it goes to each side. An interface away from the regions of the coupling
    gives it no heat.
    """
    sides = model.geometry.boundary(interface).sides or ()
    covered = model.regions_of(model.physics_setup(heat))
    missing = [side for side in sides if side not in covered]
    if not missing or not set(sides) & set(model.coupling_regions(setup)):
        return None
    return (
        f"the heat of the contact on interface {interface} needs physics {heat} on "
        f"both sides, and it does not apply in {', '.join(map(str, missing))}"
    )


def contact_needs(model: SimulationModel, setup: CouplingSetup, step: Step) -> Iterator[Finding]:
    """Refuse an electric contact whose heat has the temperature on one side only."""
    del step
    electric, heat = (dict(setup.bindings)[role] for role in (ELECTRIC, HEAT))
    for index, condition in enumerate(model.physics_setup(electric).boundary_conditions):
        if str(condition.type) not in CONTACTS:
            continue
        for interface in condition.boundaries:
            if refusal := one_sided_heat_refusal(model, setup, heat, interface):
                where = ("physics", str(electric), "boundary_conditions", index, "boundaries")
                yield Finding(refusal, where)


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
                    description="Electrical conductivity sigma; may be a tensor (ADR 0048).",
                    minimum=Quantity.of(0, "S/m"),
                    tensor=True,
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
    supports_contact=True,
    model_rules=(contact_needs,),
    adaptive_mesh=True,
    reads=(RoleField(ELECTRIC, POTENTIAL),),
    parameters=(
        ParameterSpec(
            DUTY_FACTOR,
            "",
            description=(
                "Fraction of the time the field is on (pulse width times repetition "
                "rate): the source is D sigma |grad V|^2, averaged over the cycle; 1 by "
                "default."
            ),
            required=False,
            minimum=Quantity.dimensionless(0),
            maximum=Quantity.dimensionless(1),
            varies_in=frozenset({Dependence.SPACE, Dependence.TIME}),
        ),
    ),
    description="Joule (resistive) heating: the loss sigma |grad V|^2 of a current, times the "
    "duty factor D, as a heat source.",
    synonyms=("resistive", "ohmic", "electrothermal"),
)
"""Published in the ``omphys.couplings`` entry-point group."""
