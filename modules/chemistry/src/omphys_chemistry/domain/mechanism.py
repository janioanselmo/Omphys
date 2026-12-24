r"""A reaction mechanism: species, their thermodynamic data and mass-action reactions.

Everything is in SI, with the mole as the unit of amount: concentrations in mol/m³, energies
in J/mol. Reactions follow the law of mass action, with a rate constant of modified Arrhenius
form, :math:`k = A T^b \exp(-E / R T)`; other rate laws are not represented (ADR 0064,
decision 5). This module is pure Python.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from omphys.domain.shared import DomainError

GAS_CONSTANT = 8.31446261815324
"""Molar gas constant, J/(mol·K) (exact in the SI since 2019)."""

BALANCE_TOLERANCE = 1e-4
"""Largest imbalance of an element, relative to its amount in the reactants (Cantera's own)."""

NASA_COEFFICIENTS = 7


class MechanismError(DomainError):
    """Raised when a mechanism is inconsistent or outside what this module represents."""


@dataclass(frozen=True, slots=True)
class NasaPolynomial:
    r"""Seven-coefficient NASA polynomials of one species, in two temperature intervals.

    With the temperature in kelvin, :math:`c_p/R = a_0 + a_1 T + a_2 T^2 + a_3 T^3 + a_4 T^4`,
    :math:`h/RT = a_0 + a_1 T/2 + a_2 T^2/3 + a_3 T^3/4 + a_4 T^4/5 + a_5/T` and
    :math:`s/R = a_0 \ln T + a_1 T + a_2 T^2/2 + a_3 T^3/3 + a_4 T^4/4 + a_6`.

    Parameters
    ----------
    low, high : tuple of float
        Coefficients up to ``middle`` (included) and above it.
    minimum, middle, maximum : float
        Limits of the two intervals, K; 0 and infinity if the source gives none.
    pressure : float
        Pressure of the standard state, Pa.
    """

    low: tuple[float, ...]
    high: tuple[float, ...]
    minimum: float
    middle: float
    maximum: float
    pressure: float

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if len(self.low) != NASA_COEFFICIENTS or len(self.high) != NASA_COEFFICIENTS:
            msg = f"a NASA polynomial has {NASA_COEFFICIENTS} coefficients per interval"
            raise MechanismError(msg)
        if not all(math.isfinite(a) for a in (*self.low, *self.high)):
            msg = "the coefficients of a NASA polynomial must be finite"
            raise MechanismError(msg)
        if not 0 <= self.minimum <= self.middle <= self.maximum:
            msg = (
                "the temperatures of a NASA polynomial must be in order and not negative, got "
                f"{self.minimum:g}, {self.middle:g} and {self.maximum:g} K"
            )
            raise MechanismError(msg)
        if not self.pressure > 0:
            msg = f"the standard pressure must be positive, got {self.pressure:g} Pa"
            raise MechanismError(msg)

    @classmethod
    def constant_heat_capacity(
        cls,
        temperature: float,
        enthalpy: float,
        entropy: float,
        heat_capacity: float,
        limits: tuple[float, float],
        pressure: float,
    ) -> NasaPolynomial:
        """Write a constant heat capacity as a NASA polynomial, exactly.

        The enthalpy (J/mol) and the entropy (J/(mol·K)) are those at ``temperature`` (K); the
        heat capacity is in J/(mol·K), the limits in K and the standard pressure in Pa.
        """
        a = heat_capacity / GAS_CONSTANT
        coefficients = (
            a,
            0.0,
            0.0,
            0.0,
            0.0,
            enthalpy / GAS_CONSTANT - a * temperature,
            entropy / GAS_CONSTANT - a * math.log(temperature),
        )
        low, high = limits
        return cls(coefficients, coefficients, low, high, high, pressure)


@dataclass(frozen=True, slots=True)
class Species:
    """A chemical species.

    Parameters
    ----------
    name : str
        Its name in the mechanism.
    composition : tuple of (str, float)
        Atoms of each element (the electron counts as one, which balances the charge).
    thermo : NasaPolynomial or None, optional
        Needed by reversible reactions and by the heat of reaction.
    """

    name: str
    composition: tuple[tuple[str, float], ...]
    thermo: NasaPolynomial | None = None


@dataclass(frozen=True, slots=True)
class Arrhenius:
    """Rate constant ``A T^b exp(-E / R T)``.

    Parameters
    ----------
    factor : float
        ``A``, for a temperature in kelvin and a rate in mol/(m³·s): (m³/mol)^(n-1)/s for a
        reaction of order n. Negative in some duplicate reactions, whose sum is a fit.
    exponent : float
        ``b``.
    activation_energy : float
        ``E``, J/mol; may be negative.
    """

    factor: float
    exponent: float
    activation_energy: float

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if not all(math.isfinite(v) for v in (self.factor, self.exponent, self.activation_energy)):
            msg = "the constants of Arrhenius' law must be finite"
            raise MechanismError(msg)


@dataclass(frozen=True, slots=True)
class Reaction:
    """An irreversible or reversible reaction that follows the law of mass action.

    A species that takes part without being consumed (a named collision partner, a catalyst)
    is on both sides.

    Parameters
    ----------
    equation : str
        As written in the mechanism; it names the reaction in messages.
    reactants, products : tuple of (str, float)
        Stoichiometric coefficients. Those of a side that sets a rate (the reactants, and the
        products of a reversible reaction) are its orders, and must be at least 1: below it
        the derivative of the rate has no limit when the species runs out.
    rate : Arrhenius
        Forward rate constant.
    reversible : bool
        Whether the reverse rate follows from the equilibrium constant.
    """

    equation: str
    reactants: tuple[tuple[str, float], ...]
    products: tuple[tuple[str, float], ...]
    rate: Arrhenius
    reversible: bool = False

    def __post_init__(self) -> None:
        """Validate the invariants."""
        for side in (self.reactants, self.products):
            names = [name for name, _ in side]
            if len(set(names)) != len(names):
                raise self._error("a side names a species twice")
            if not all(math.isfinite(nu) and nu > 0 for _, nu in side):
                raise self._error("stoichiometric coefficients must be positive")
        if not self.reactants:
            raise self._error("it has no reactants")
        if self.reversible and not self.products:
            raise self._error("it is reversible but has no products")
        ordered = (*self.reactants, *(self.products if self.reversible else ()))
        for name, nu in ordered:
            if nu < 1:
                raise self._error(f"the order {nu:g} of {name} is below 1")

    def _error(self, problem: str) -> MechanismError:
        return MechanismError(f"reaction {self.equation!r}: {problem}")

    @property
    def order(self) -> float:
        """Order of the forward rate."""
        return math.fsum(nu for _, nu in self.reactants)

    @property
    def species(self) -> tuple[str, ...]:
        """Names of the species that take part, reactants first."""
        return tuple(dict.fromkeys(n for n, _ in (*self.reactants, *self.products)))

    @property
    def net(self) -> dict[str, float]:
        """Moles of each species made per mole of reaction; those left unchanged are absent."""
        made = dict.fromkeys(self.species, 0.0)
        for name, nu in self.products:
            made[name] += nu
        for name, nu in self.reactants:
            made[name] -= nu
        return {name: nu for name, nu in made.items() if nu}


@dataclass(frozen=True, slots=True)
class Mechanism:
    """Species and the reactions among them.

    Parameters
    ----------
    species : tuple of Species
        Every species a reaction names, and perhaps others.
    reactions : tuple of Reaction
        Each one conserves the elements.

    Raises
    ------
    MechanismError
        If a species is repeated or missing, a reaction does not balance, or a reversible one
        lacks thermodynamic data.
    """

    species: tuple[Species, ...]
    reactions: tuple[Reaction, ...]

    def __post_init__(self) -> None:
        """Validate the invariants."""
        known = self.by_name
        if len(known) != len(self.species):
            msg = "a mechanism names each species once"
            raise MechanismError(msg)
        for reaction in self.reactions:
            for name in reaction.species:
                if name not in known:
                    msg = f"reaction {reaction.equation!r}: unknown species {name!r}"
                    raise MechanismError(msg)
            self._check_balance(reaction, known)
            if reaction.reversible:
                self.thermo_of(reaction)

    @property
    def by_name(self) -> dict[str, Species]:
        """The species, by name."""
        return {s.name: s for s in self.species}

    def thermo_of(self, reaction: Reaction) -> tuple[tuple[float, NasaPolynomial], ...]:
        """Net coefficient and thermodynamic data of each species a reaction makes or consumes.

        Raises
        ------
        MechanismError
            If one has no data, or their standard pressures differ.
        """
        known = self.by_name
        found = []
        for name, nu in reaction.net.items():
            thermo = known[name].thermo
            if thermo is None:
                msg = (
                    f"reaction {reaction.equation!r}: {name} has no thermodynamic data in the "
                    "form of NASA polynomials of 7 coefficients"
                )
                raise MechanismError(msg)
            found.append((nu, thermo))
        if len({thermo.pressure for _, thermo in found}) > 1:
            msg = f"reaction {reaction.equation!r}: its species have different standard pressures"
            raise MechanismError(msg)
        return tuple(found)

    @staticmethod
    def _check_balance(reaction: Reaction, known: Mapping[str, Species]) -> None:
        def atoms(side: Iterable[tuple[str, float]]) -> dict[str, float]:
            count: dict[str, float] = {}
            for name, nu in side:
                for element, number in known[name].composition:
                    count[element] = count.get(element, 0.0) + nu * number
            return count

        before, after = atoms(reaction.reactants), atoms(reaction.products)
        for element in {**before, **after}:
            left, right = before.get(element, 0.0), after.get(element, 0.0)
            if abs(left - right) > BALANCE_TOLERANCE * max(abs(left), abs(right)):
                msg = (
                    f"reaction {reaction.equation!r} does not conserve {element}: "
                    f"{left:g} before, {right:g} after"
                )
                raise MechanismError(msg)
