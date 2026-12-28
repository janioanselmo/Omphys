"""Electromagnetic heating: the losses of a time-harmonic wave heat the material (ADR 0072).

The coupling has two roles, bound to physics by the fields they solve: ``electric``
(``electric_field_real`` and ``electric_field_imag`` in V/m, the peak values of a wave at one
frequency) and ``heat`` (``temperature`` in K, whose residual is a power per unit volume,
W/m^3). It writes the mean power over a period that the medium absorbs,
``(omega eps_0 eps'' + sigma) |E|^2 / 2``, into the heat equation; the physics of the wave gives
that expression. What the walls of a real metal take (``surface_impedance``) enters as heat of the
surface. With constant properties the heat goes one way, and the wave is solved first. Where a
property of the wave reads the temperature, each reads the other and the two are one coupled group.

``duty_factor`` (dimensionless, in [0, 1], 1 by default) multiplies the source, as in
``joule_heating``: a generator that is pulsed much faster than the temperature changes, or,
as an expression in time, one that is switched on and off.
"""

from __future__ import annotations

from collections.abc import Iterator

from omphys.domain.coupling import CouplingInterface, CouplingRole, CouplingSetup, RoleField
from omphys.domain.expressions import Dependence
from omphys.domain.model import SimulationModel
from omphys.domain.physics import FieldRank, FieldVariable, Finding, ParameterSpec
from omphys.domain.shared import Identifier, Quantity
from omphys.domain.study import Step

ELECTRIC = Identifier("electric")
"""Role of the physics that solves the electric field of the wave."""
HEAT = Identifier("heat")
"""Role of the physics that solves the temperature and receives the heat."""
FIELDS = (Identifier("electric_field_real"), Identifier("electric_field_imag"))
LOSSES = (("dielectric_loss", ""), ("electrical_conductivity", "S/m"))
"""Properties that make the medium absorb, with their units."""


WALL = Identifier("surface_impedance")
"""Condition of the wave whose boundaries take power, which heats the surface."""


def lossless_regions(model: SimulationModel, setup: CouplingSetup) -> tuple[Identifier, ...]:
    """Return the regions of the coupling whose material gives no losses: nothing heats them."""
    found = []
    for region in model.coupling_regions(setup):
        material = model.material_of(region)
        if material is None or not any(material.has_property(name) for name, _ in LOSSES):
            found.append(region)
    return tuple(found)


def heated_walls(model: SimulationModel, setup: CouplingSetup) -> tuple[Identifier, ...]:
    """Return the walls of a real metal whose heat the coupling may give.

    An interface with the metal counts if the region of the wave beside it is of the coupling.
    Which regions an outer boundary touches is known only on the mesh, so all of those count.
    """
    wave = model.physics_setup(dict(setup.bindings)[ELECTRIC])
    regions = model.coupling_regions(setup)
    return tuple(
        name
        for condition in wave.boundary_conditions
        if str(condition.type) == str(WALL)
        for name in condition.boundaries
        if model.geometry.boundary(name).sides is None or model.inner_side(wave, name) in regions
    )


def lossless_refusal(model: SimulationModel, setup: CouplingSetup) -> str | None:
    """Refuse a coupling that heats none of its regions nor a wall, or ``None``."""
    regions = model.coupling_regions(setup)
    if set(lossless_regions(model, setup)) != set(regions) or heated_walls(model, setup):
        return None
    return (
        f"no material of {', '.join(map(str, regions))} has losses, so the wave heats nothing: "
        f"give {' or '.join(name for name, _ in LOSSES)}, or a {WALL} at a wall"
    )


def losses_rule(model: SimulationModel, setup: CouplingSetup, step: Step) -> Iterator[Finding]:
    """Refuse a coupling that heats nothing (:func:`lossless_refusal`)."""
    del step
    if refusal := lossless_refusal(model, setup):
        yield Finding(refusal, ("couplings", str(setup.label)))


ELECTROMAGNETIC_HEATING = CouplingInterface(
    name=Identifier("electromagnetic_heating"),
    roles=(
        CouplingRole(
            ELECTRIC,
            tuple(
                FieldVariable(
                    name,
                    "V/m",
                    rank=FieldRank.VECTOR,
                    description=f"{part} part of the electric field (peak value).",
                )
                for name, part in zip(FIELDS, ("Real", "Imaginary"), strict=True)
            ),
            material_properties=tuple(
                ParameterSpec(
                    Identifier(name),
                    unit,
                    required=False,
                    minimum=Quantity.of(0, unit),
                    description="Losses of the medium; 0 when left out.",
                )
                for name, unit in LOSSES
            ),
            hint=(
                "the physics that solves a wave is electromagnetic_waves, of the module "
                "omphys-rf, which is in development and in no release yet"
            ),
        ),
        CouplingRole(
            HEAT,
            (FieldVariable(Identifier("temperature"), "K", description="Temperature."),),
            residual_unit="W/m^3",
        ),
    ),
    writes=(HEAT,),
    supports_contact=True,
    model_rules=(losses_rule,),
    reads=tuple(RoleField(ELECTRIC, name) for name in FIELDS),
    parameters=(
        ParameterSpec(
            Identifier("duty_factor"),
            "",
            description=(
                "Fraction of the time the wave is on: it multiplies the heat; 1 by default. An "
                "expression in time switches the generator."
            ),
            required=False,
            minimum=Quantity.dimensionless(0),
            maximum=Quantity.dimensionless(1),
            varies_in=frozenset({Dependence.SPACE, Dependence.TIME}),
        ),
    ),
    description=(
        "Losses of a wave, D (omega eps0 eps'' + sigma) |E|^2 / 2, and of the walls of a real "
        "metal into the heat equation; needs "
        "a physics that solves electric_field_real and electric_field_imag (omphys-rf, in "
        "development)"
    ),
    synonyms=("microwave", "dielectric loss", "sar"),
)
"""Published in the ``omphys.couplings`` entry-point group."""
