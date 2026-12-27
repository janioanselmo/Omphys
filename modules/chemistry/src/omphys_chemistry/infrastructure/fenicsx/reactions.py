r"""The coupling ``reactions`` for FEniCSx: one rate per reaction, in every equation it changes.

With the net rate :math:`r_j` of each reaction (mol/(m³·s)), as UFL of the concentrations and
the temperature, the coupling adds over its regions :math:`\Omega_c`

.. math::

    -\int_{\Omega_c} \sum_j (\nu''_{ij} - \nu'_{ij}) \, r_j \, v_i \, dx
    \qquad\text{and}\qquad
    +\int_{\Omega_c} \sum_j \Delta h_j(T) \, r_j \, v \, dx

to the residual of each species :math:`i` and, where the role ``heat`` is bound, to that of the
temperature. Every equation has the same :math:`r_j`, so what one species loses the others gain
and the heat follows, to the round-off of the assembly. The expressions are those of the model
fragment (:mod:`omphys_chemistry.domain.rates`).

After the solve the coupling reports, per region and in total, :math:`\int r_j \, dx` of each
reaction (``reaction_rate_1``, ..., in the order of the file, with its equation) and the heat
released, :math:`-\int \sum_j \Delta h_j r_j \, dx` (``reaction_heat``). If the file has tables of
rate constants and the temperature is not a constant, it also reports the volume where the
temperature is outside them (``outside_rate_tables``), where the end values are held. That is at
the output instants; a temperature that some physics solves is also followed at every time step
(:meth:`ReactionsFenicsx.tables`), and the run warns if it left them.

ufl is imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from typing import Any

from omphys.domain.coupling import CouplingSetup
from omphys.domain.expressions import Expression
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.coupling import (
    CoupledGroup,
    CouplingTable,
    CouplingTerm,
    RegionIntegrand,
    RolePart,
)
from omphys.infrastructure.fenicsx.expressions import UflScope, to_ufl
from omphys_chemistry.domain import (
    Mechanism,
    Variables,
    enthalpy_of_reaction,
    reaction_rate,
    reactions_of,
    table_range,
)

RATE_UNITS = {"m^2": "mol/s", "m": "mol/(m*s)", "1": "mol/(m^2*s)"}
"""Unit of a volume integral of mol/(m^3 s), by the unit of the boundary measure."""
HEAT_UNITS = {"m^2": "W", "m": "W/m", "1": "W/m^2"}
"""Unit of a volume integral of W/m^3, by the unit of the boundary measure."""
VOLUME_UNITS = {"m^2": "m^3", "m": "m^2", "1": "m"}
"""Unit of a volume integral of 1, by the unit of the boundary measure."""

T = "temperature"


def _names(mechanism: Mechanism) -> dict[str, str]:
    """Name of the concentration of each species in the expressions, only used here."""
    return {species.name: f"c_{i}" for i, species in enumerate(mechanism.species)}


def _variables(mechanism: Mechanism) -> Variables:
    return Variables(tuple(_names(mechanism).items()), T)


@lru_cache(maxsize=4)
def _rates(mechanism: Mechanism) -> tuple[Expression, ...]:
    """Net rate of each reaction, mol/(m³·s)."""
    variables = _variables(mechanism)
    return tuple(
        Expression.parse(reaction_rate(mechanism, r, variables)) for r in mechanism.reactions
    )


@lru_cache(maxsize=4)
def _enthalpies(mechanism: Mechanism) -> tuple[Expression | None, ...]:
    """Enthalpy of each reaction, J/mol; ``None`` where it is zero."""
    variables = _variables(mechanism)
    texts = [enthalpy_of_reaction(mechanism, r, variables) for r in mechanism.reactions]
    return tuple(Expression.parse(text) if text else None for text in texts)


class _Sources:
    """The rates of a setup as UFL, for the equations of one context."""

    def __init__(self, group: CoupledGroup, setup: CouplingSetup, context: FenicsxContext) -> None:
        self.mechanism = reactions_of(setup).mechanism
        names, parts = _names(self.mechanism), group.members("species")
        fields = {names[species]: part.u for species, part in parts.items()}
        warm = group.roles.get("heat") or group.roles.get("temperature")
        if warm is not None:
            fields[T] = warm.u
        elif T in setup.parameters:
            fields[T] = context.value(setup.parameters.value(T))
        self._scope = UflScope(context.coordinates, context.time, fields)
        self.rates = [to_ufl(rate, self._scope) for rate in _rates(self.mechanism)]

    def production(self, species: str) -> Any | None:
        """Net production of a species, or ``None`` if no reaction changes it."""
        return _total(
            [
                nu * rate
                for reaction, rate in zip(self.mechanism.reactions, self.rates, strict=True)
                if (nu := reaction.net.get(species))
            ]
        )

    def outside_tables(self) -> Any | None:
        """1 where the temperature is outside the tables, 0 elsewhere; ``None`` without tables."""
        span = table_range(self.mechanism)
        if span is None:
            return None
        low, high = span
        text = f"if({T} < {low!r}[K], 1, if({T} > {high!r}[K], 1, 0))"
        return to_ufl(Expression.parse(text), self._scope)

    def heat(self) -> Any | None:
        """Heat released, or ``None`` if no reaction releases any."""
        return _total(
            [
                -to_ufl(enthalpy, self._scope) * rate
                for enthalpy, rate in zip(_enthalpies(self.mechanism), self.rates, strict=True)
                if enthalpy is not None
            ]
        )


def _total(terms: Sequence[Any]) -> Any | None:
    return sum(terms[1:], terms[0]) if terms else None


def _varies(setup: CouplingSetup) -> bool:
    """Whether the temperature is given by an expression."""
    return T in setup.parameters and isinstance(setup.parameters.value(T), Expression)


class ReactionsFenicsx:
    """FEniCSx terms of ``reactions``, published in ``omphys.fenicsx.couplings``."""

    supports_contact = True
    """The temperature may jump across contact interfaces (ADR 0020); nothing reacts on them."""

    def terms(self, group: CoupledGroup, setup: CouplingSetup) -> list[CouplingTerm]:
        """Return the source of each species and of the heat, with the minus sign of a source."""
        varies = _varies(setup)
        shared: _Sources | None = None
        found = []
        for slot in setup.written_slots:
            part: RolePart = group[slot.name]
            applies = part.context.regions()  # one side of an interface, for a broken field
            regions = [r for r in part.context.model.coupling_regions(setup) if r in applies]
            if not regions:
                continue
            if shared is None or varies:  # coordinates belong to the mesh of one physics
                shared = _Sources(group, setup, part.context)
            source = shared.heat() if slot.key is None else shared.production(slot.key)
            if source is not None:
                found.append(
                    CouplingTerm(slot.name, -source * part.test * part.context.dx(regions))
                )
        return found

    def tables(self, group: CoupledGroup, setup: CouplingSetup) -> list[CouplingTable]:
        """Return the temperatures that every table of rate constants covers, as one table.

        Nothing without tables, or if no physics solves the temperature.
        """
        span = table_range(reactions_of(setup).mechanism)
        role = next((name for name in ("heat", T) if name in group.roles), None)
        if span is None or role is None:
            return []
        return [CouplingTable("rate_constants", role, span)]

    def region_quantities(
        self, group: CoupledGroup, setup: CouplingSetup
    ) -> list[RegionIntegrand]:
        """Return the rate of each reaction and, with the role ``heat``, the heat released."""
        context = group[setup.written_slots[0].name].context
        measure = context.boundary_measure_unit
        sources = _Sources(group, setup, context)
        found = [
            RegionIntegrand(
                f"reaction_rate_{number}", RATE_UNITS[measure], rate, reaction.equation
            )
            for number, (reaction, rate) in enumerate(
                zip(sources.mechanism.reactions, sources.rates, strict=True), start=1
            )
        ]
        if setup.binds("heat") and (heat := sources.heat()) is not None:
            found.append(RegionIntegrand("reaction_heat", HEAT_UNITS[measure], heat))
        constant = T in setup.parameters and not _varies(setup)
        if not constant and (outside := sources.outside_tables()) is not None:
            found.append(
                RegionIntegrand(
                    "outside_rate_tables",
                    VOLUME_UNITS[measure],
                    outside,
                    "Where the temperature is outside the tables of rate constants",
                )
            )
        return found


REACTIONS_FENICSX = ReactionsFenicsx()
"""Published in the ``omphys.fenicsx.couplings`` entry-point group."""
