r"""The coupling ``reactions``: the reactions of a file among the species of a model (ADR 0064).

The model names a reaction file (:mod:`omphys_chemistry.domain.reaction_file`) and binds each
species of it to the physics that solves its concentration, so each reaction is said once::

    couplings:
      kinetics:
        type: reactions
        file: reactions.yml
        physics: {species: {E: c_e, P: c_p}, heat: heat}

With the rates :math:`r_j` of :mod:`omphys_chemistry.domain.rates`, the coupling writes
:math:`\omega_i = \sum_j (\nu''_{ij} - \nu'_{ij}) r_j` (mol/(m³·s)) into each species and, where
the role ``heat`` is bound, :math:`q = -\sum_j \Delta h_j r_j` (W/m³) into its equation. The
temperature of the rates comes from one place: the physics of the role ``heat``, that of the
role ``temperature`` (read only: its equation does not get the heat), or the parameter
``temperature``.
"""

from __future__ import annotations

from collections.abc import Iterable

from omphys.domain.coupling import (
    CouplingDataFile,
    CouplingInterface,
    CouplingRole,
    CouplingSetup,
    RoleField,
)
from omphys.domain.expressions import Dependence
from omphys.domain.physics import FieldVariable, Finding, ParameterSpec, Severity
from omphys.domain.shared import Identifier, Quantity, did_you_mean
from omphys_chemistry.domain.mechanism import Mechanism, MechanismError
from omphys_chemistry.domain.rates import depends_on_temperature
from omphys_chemistry.domain.reaction_file import (
    MechanismFile,
    cautions,
    read_reactions,
    table_range,
)

SPECIES = Identifier("species")
"""Role of the physics that solve the concentrations, one for each species of the file."""
HEAT = Identifier("heat")
"""Role of the physics that solves the temperature and receives the heat of reaction."""
TEMPERATURE = Identifier("temperature")
"""Role of a physics whose temperature the rates read and that receives nothing; also the
field of both roles, and the parameter that gives the temperature without a physics."""
CONCENTRATION = Identifier("concentration")


def reactions_of(setup: CouplingSetup) -> MechanismFile:
    """Return the reactions of a setup, as read from its file."""
    assert setup.data is not None
    assert isinstance(setup.data.content, MechanismFile)
    return setup.data.content


def _species_bound(setup: CouplingSetup) -> Iterable[Finding]:
    """Check that every species of the file has its physics, and that there is no other."""
    assert setup.data is not None
    names = [s.name for s in reactions_of(setup).mechanism.species]
    bound = setup.members_of(SPECIES)
    if missing := [name for name in names if name not in bound]:
        yield Finding(
            f"{setup.data.file} has species bound to no physics: {', '.join(missing)}; give the "
            "physics that solves the concentration of each one, "
            f"species: {{{missing[0]}: physics label, ...}}",
            ("physics", str(SPECIES)),
        )
    for name in bound:
        if name not in names:
            hint = did_you_mean(name, names) or f"species: {', '.join(names)}"
            yield Finding(
                f"{setup.data.file} has no species {name!r}; {hint}",
                ("physics", str(SPECIES), name),
            )


def _one_temperature(setup: CouplingSetup) -> Iterable[Finding]:
    """Check that the temperature comes from one place, and from some if a rate needs it."""
    given = [f"role {role}" for role in (HEAT, TEMPERATURE) if setup.binds(role)]
    if TEMPERATURE in setup.parameters:
        given.append("parameter temperature")
    if len(given) > 1:
        yield Finding(f"the temperature of the rates is given twice: {' and '.join(given)}")
    mechanism = reactions_of(setup).mechanism
    if not given and any(depends_on_temperature(mechanism, r) for r in mechanism.reactions):
        yield Finding(
            "the rates depend on the temperature: bind a physics that solves it to the role heat "
            "(which gets the heat of reaction) or temperature (which does not), or give "
            "temperature: 350 K"
        )


def _inside_the_tables(setup: CouplingSetup) -> Iterable[Finding]:
    """Warn of a constant temperature where the tables of rate constants hold their end value."""
    span = table_range(reactions_of(setup).mechanism)
    if span is None or TEMPERATURE not in setup.parameters:
        return
    given = setup.parameters.value(TEMPERATURE)
    if isinstance(given, Quantity) and not span[0] <= given.to("K") <= span[1]:
        yield Finding(
            f"the temperature {given} is outside the tables of rate constants, from {span[0]:g} K "
            f"to {span[1]:g} K: the rate constants keep the value at the end of the table",
            (str(TEMPERATURE),),
            severity=Severity.WARNING,
        )


def _heat_known(mechanism: Mechanism) -> str | None:
    """Why the heat of reaction cannot be computed, or ``None``."""
    for reaction in mechanism.reactions:
        try:
            mechanism.thermo_of(reaction)
        except MechanismError as error:
            return str(error)
    return None


def _heat_and_notes(setup: CouplingSetup) -> Iterable[Finding]:
    """Check the data of the heat, and note where the thermodynamic data hold."""
    source = reactions_of(setup)
    mechanism, heat = source.mechanism, setup.binds(HEAT)
    if heat and (problem := _heat_known(mechanism)):
        yield Finding(f"no heat of reaction: {problem}", ("physics", str(HEAT)))
    for text in cautions(source, heat=heat):
        yield Finding(text, severity=Severity.NOTE)


REACTIONS = CouplingInterface(
    name=Identifier("reactions"),
    roles=(
        CouplingRole(
            SPECIES,
            (FieldVariable(CONCENTRATION, "mol/m^3", description="Molar concentration."),),
            residual_unit="mol/(m^3*s)",
            physics_types=(Identifier("species_transport"),),
            several=True,
        ),
        CouplingRole(
            HEAT,
            (FieldVariable(TEMPERATURE, "K", description="Temperature."),),
            residual_unit="W/m^3",
            optional=True,
        ),
        CouplingRole(
            TEMPERATURE,
            (FieldVariable(TEMPERATURE, "K", description="Temperature."),),
            optional=True,
        ),
    ),
    writes=(SPECIES, HEAT),
    supports_contact=True,
    reads=(
        RoleField(SPECIES, CONCENTRATION),
        RoleField(HEAT, TEMPERATURE),
        RoleField(TEMPERATURE, TEMPERATURE),
    ),
    parameters=(
        ParameterSpec(
            TEMPERATURE,
            "K",
            description=(
                "Temperature of the rates where no physics gives it: a constant, or an "
                "expression or table in space and time."
            ),
            required=False,
            minimum=Quantity.of(0, "K"),
            exclusive_minimum=True,
            varies_in=frozenset({Dependence.SPACE, Dependence.TIME}),
        ),
    ),
    description="Reactions of a file among the species: sources, and the heat of reaction",
    data_file=CouplingDataFile(
        Identifier("file"),
        read_reactions,
        "Reaction file (YAML), written by python -m omphys_chemistry --reactions",
    ),
    rules=(_species_bound, _one_temperature, _inside_the_tables, _heat_and_notes),
    title="Reactions from a file",
    synonyms=("cantera", "combustion", "kinetics"),
)
"""Published in the ``omphys.couplings`` entry-point group."""
