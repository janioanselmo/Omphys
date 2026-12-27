r"""A reaction mechanism: species, their thermodynamic data and mass-action reactions.

Everything is in SI, with the mole as the unit of amount: concentrations in mol/m³, energies
in J/mol. Reactions follow the law of mass action, with a rate constant that depends on the
temperature alone: of modified Arrhenius form, :math:`k = A T^b \exp(-E / R T)`, or a table of
:math:`\ln k`. A rate law that also depends on the pressure or on collision partners is one of
these two at a fixed pressure and bath composition, its :class:`Conditions` (ADR 0064, decision 5).
This module is pure Python.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import pairwise

from omphys.domain.shared import DomainError

GAS_CONSTANT = 8.31446261815324
"""Molar gas constant, J/(mol·K) (exact in the SI since 2019)."""

BALANCE_TOLERANCE = 1e-4
"""Largest imbalance of an element, relative to its amount in the reactants (Cantera's own)."""

NASA_COEFFICIENTS = 7

BATH_TOLERANCE = 1e-6
"""How far from 1 the mole fractions of a bath may add up."""

COLDEST = 100.0
"""Temperature below which the rates stay at their value there, K; no table starts below it.

Near 0 K the exponentials overflow or divide by zero, and Newton's method can pass there. Without
this limit the stationary manufactured solutions of ``test_reaction_mms.py`` with the coupling
``reactions`` do not converge (P1 and P2, segregated and monolithic; measured on 2026-12-26); the
probable cause, not confirmed, is that a stationary step without an initial value starts from 0 K.
Transient runs that come to rest needed it too, until the solver got a scale of its own for the
residuals (#492). At 100 K an exponential of a Gibbs energy of reaction up to 580 kJ/mol is still
finite in double precision.
"""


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
class Tabulated:
    r"""Rate constant as a table of its logarithm in the temperature.

    Between two points :math:`\ln k` is a straight line in :math:`1/T`, which is Arrhenius' law
    with constants of that interval; outside the points :math:`k` keeps its end value.

    Parameters
    ----------
    temperatures : tuple of float
        Points, K, increasing, from :data:`COLDEST` up.
    logarithms : tuple of float
        :math:`\ln k` at the points, with :math:`k` in the unit of :class:`Arrhenius`' ``factor``.
    error : float
        Largest relative difference between ``k`` of the table and that of the rate law,
        measured between the points.
    """

    temperatures: tuple[float, ...]
    logarithms: tuple[float, ...]
    error: float

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if len(self.temperatures) != len(self.logarithms) or len(self.temperatures) < 2:
            msg = (
                "a table of rate constants needs two points or more, with a value for each; got "
                f"{len(self.temperatures)} temperatures and {len(self.logarithms)} values"
            )
            raise MechanismError(msg)
        if not all(math.isfinite(v) for v in (*self.temperatures, *self.logarithms)):
            msg = "the temperatures and values of a table must be finite"
            raise MechanismError(msg)
        if any(b <= a for a, b in pairwise(self.temperatures)):
            msg = "the temperatures of a table must increase"
            raise MechanismError(msg)
        if self.temperatures[0] < COLDEST:
            msg = f"a table starts at {COLDEST:g} K or above, got {self.temperatures[0]:g} K"
            raise MechanismError(msg)
        if not (math.isfinite(self.error) and self.error >= 0):
            msg = f"the interpolation error of a table cannot be {self.error:g}"
            raise MechanismError(msg)

    @property
    def lines(self) -> tuple[tuple[float, float], ...]:
        r"""``(a, s)`` of each interval, where :math:`\ln k = a + s / T`."""
        found = []
        points = zip(self.temperatures, self.logarithms, strict=True)
        for (t0, y0), (t1, y1) in pairwise(points):
            slope = (y1 - y0) / (1 / t1 - 1 / t0)
            found.append((y0 - slope / t0, slope))
        return tuple(found)

    def logarithm(self, temperature: float) -> float:
        r"""Return :math:`\ln k` at a temperature in kelvin."""
        if temperature <= self.temperatures[0]:
            return self.logarithms[0]
        for limit, (constant, slope) in zip(self.temperatures[1:], self.lines, strict=True):
            if temperature <= limit:
                return constant + slope / temperature
        return self.logarithms[-1]


@dataclass(frozen=True, slots=True)
class Conditions:
    """Pressure and mixture at which the rate laws that depend on them were taken.

    Parameters
    ----------
    pressure : float
        Pa.
    bath : tuple of (str, float), optional
        Mole fractions of the mixture that is the collision partner (the carrier gas), which
        add up to 1; empty if no reaction needed it.
    """

    pressure: float
    bath: tuple[tuple[str, float], ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if not (math.isfinite(self.pressure) and self.pressure > 0):
            msg = f"the pressure must be positive, got {self.pressure:g} Pa"
            raise MechanismError(msg)
        if len({name for name, _ in self.bath}) != len(self.bath):
            msg = "the bath names a species twice"
            raise MechanismError(msg)
        if not all(math.isfinite(x) and x > 0 for _, x in self.bath):
            msg = "the mole fractions of the bath must be positive"
            raise MechanismError(msg)
        total = math.fsum(x for _, x in self.bath)
        if self.bath and abs(total - 1) > BATH_TOLERANCE:
            msg = f"the mole fractions of the bath add up to {total:g}, not 1"
            raise MechanismError(msg)

    @property
    def mixture(self) -> str:
        """The bath in words, or an empty text."""
        return ", ".join(f"{x:.6g} {name}" for name, x in self.bath)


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
    rate : Arrhenius or Tabulated
        Forward rate constant.
    reversible : bool
        Whether the reverse rate follows from the equilibrium constant.
    law : str, optional
        Rate law of the mechanism that ``rate`` stands for at the :class:`Conditions` of its file,
        for one that depends on the pressure or on collision partners. These partners are
        then in ``rate``, not among the reactants. Empty if ``rate`` is the law itself.
    """

    equation: str
    reactants: tuple[tuple[str, float], ...]
    products: tuple[tuple[str, float], ...]
    rate: Arrhenius | Tabulated
    reversible: bool = False
    law: str = ""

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
        if isinstance(self.rate, Tabulated) and not self.law:
            raise self._error("a table needs the name of the rate law it was made from")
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
