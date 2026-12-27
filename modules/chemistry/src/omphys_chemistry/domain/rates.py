r"""The rates of a mechanism as expressions of the model file (ADR 0015, ADR 0064).

For a reaction :math:`j` with rate constant :math:`k_j` (all in SI, amounts in mol):

.. math::

    r_j = k_j(T) \Big[ \prod_i (c_i^+)^{\nu'_{ij}} -
          \prod_i (c_i^+)^{\nu''_{ij}} / K_j(T) \Big], \qquad
    \omega_i = \sum_j (\nu''_{ij} - \nu'_{ij}) \, r_j, \qquad
    q = -\sum_i h_i(T) \, \omega_i

with the second term only in reversible reactions. :math:`c^+` is the concentration where it is
not negative and 0 elsewhere, written with ``if`` so that its derivative at zero is that of a
positive concentration. The equilibrium constant is
:math:`K_j = \exp(-\Delta g_j / R T) \, (p^\circ / R T)^{\Delta n_j}`, that of ideal gases at
the standard pressure :math:`p^\circ`. The heat is written as
:math:`q = -\sum_j \Delta h_j(T) \, r_j`, the same sum with each reaction once.

A temperature that is a field enters as :math:`\max(T, 100\ \mathrm{K})`. Below that no rate means
anything, and Newton's method may go there (see
:data:`~omphys_chemistry.domain.mechanism.COLDEST`).

A tabulated rate constant is :math:`\exp(a + s/T)`, with :math:`a` and :math:`s` chosen by nested
``if`` among the intervals of its table, and its end value outside them.

The polynomials of the species of a reaction are added up, coefficient by coefficient, into one
polynomial per pair of temperature intervals. The result is a plain :class:`Expression`, with
units, which the engine differentiates exactly.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from omphys.domain.expressions import CONSTANTS, COORDINATES, FUNCTIONS, TABLE_TIME, TIME
from omphys.domain.expressions import Expression as Expr
from omphys.domain.expressions.parser import KEYWORDS
from omphys_chemistry.domain.mechanism import (
    COLDEST,
    GAS_CONSTANT,
    Mechanism,
    MechanismError,
    NasaPolynomial,
    Reaction,
    Tabulated,
)

RESERVED = frozenset({*COORDINATES, TIME, TABLE_TIME, *CONSTANTS, *FUNCTIONS, *KEYWORDS})
"""Names with a meaning of their own in an expression."""

_FIELD = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_R = f"{GAS_CONSTANT!r}[J/(mol*K)]"


def field_name(species: str) -> str:
    """Suggest a field name for the concentration of a species: ``H2O`` gives ``c_h2o``."""
    return "c_" + re.sub(r"[^a-z0-9]+", "_", species.lower()).strip("_")


@dataclass(frozen=True, slots=True)
class Variables:
    """What the expressions read.

    Parameters
    ----------
    concentrations : tuple of (str, str)
        Species and the field with its concentration (mol/m³).
    temperature : str or float, optional
        Field with the temperature, or its constant value in kelvin.

    Raises
    ------
    MechanismError
        If two species share a field or a name cannot be used in an expression.
    """

    concentrations: tuple[tuple[str, str], ...]
    temperature: str | float = "temperature"

    def __post_init__(self) -> None:
        """Validate the invariants."""
        names = [name for _, name in self.concentrations]
        if isinstance(self.temperature, str):
            names.append(self.temperature)
        elif not self.temperature > 0:
            msg = f"the temperature must be above 0 K, got {self.temperature:g} K"
            raise MechanismError(msg)
        for name in names:
            if not _FIELD.fullmatch(name) or name in RESERVED:
                msg = (
                    f"{name!r} cannot be the name of a field: use letters, digits and _, starting "
                    "with a letter, and no name of the expression language"
                )
                raise MechanismError(msg)
            if names.count(name) > 1:
                users = [s for s, field in self.concentrations if field == name]
                msg = f"the field {name} stands for more than one thing ({', '.join(users)})"
                raise MechanismError(msg)

    def positive(self, species: str) -> str:
        """Text of the concentration of a species, 0 where it is negative."""
        for name, field in self.concentrations:
            if name == species:
                return f"if({field} >= 0[mol/m^3], {field}, 0[mol/m^3])"
        msg = f"no field given for the concentration of {species}"
        raise MechanismError(msg)

    @property
    def kelvin(self) -> str:
        """Text of the temperature, not below ``COLDEST`` if it is a field."""
        if isinstance(self.temperature, str):
            floor = f"{_number(COLDEST)}[K]"
            return f"if({self.temperature} >= {floor}, {self.temperature}, {floor})"
        return f"{_number(self.temperature)}[K]"

    @property
    def number(self) -> str:
        """Text of the temperature divided by 1 K."""
        return f"({self.kelvin}/1[K])"


def _number(value: float) -> str:
    """Text of a number with 15 digits, which hides the round-off of a change of units."""
    return f"{value:.15g}"


def _times(coefficient: float, text: str) -> str:
    """Text of a signed term of a sum."""
    sign = "-" if coefficient < 0 else "+"
    size = abs(coefficient)
    return f"{sign} {text}" if size == 1 else f"{sign} {_number(size)}*{text}"


def _horner(coefficients: Iterable[float], variable: str) -> str:
    """``c1*x + c2*x^2 + ...`` in nested form, or an empty text if every one is zero."""
    values = list(coefficients)
    while values and values[-1] == 0:
        values.pop()
    if not values:
        return ""
    text = _number(values.pop())
    while values:
        text = f"({_number(values.pop())} + {variable}*{text})"
    return f"{variable}*{text}"


def _gibbs(a: tuple[float, ...], x: str) -> str:
    """``g/(R T)`` of a polynomial, without the terms that are zero."""
    parts = [
        f"{_number(a[0])}*(1 - log({x}))" if a[0] else "",
        f"{_number(a[5])}/{x}" if a[5] else "",
        _number(-a[6]) if a[6] else "",
        _horner((-a[1] / 2, -a[2] / 6, -a[3] / 12, -a[4] / 20), x),
    ]
    return " + ".join(p for p in parts if p)


def _enthalpy(a: tuple[float, ...], x: str) -> str:
    """``h/(R · 1 K)`` of a polynomial, without the terms that are zero."""
    parts = [
        _number(a[5]) if a[5] else "",
        _horner((a[0], a[1] / 2, a[2] / 3, a[3] / 4, a[4] / 5), x),
    ]
    return " + ".join(p for p in parts if p)


def _net_polynomial(
    data: Iterable[tuple[float, NasaPolynomial]],
    variables: Variables,
    write: Callable[[tuple[float, ...], str], str],
) -> str:
    """Text of the sum of net coefficient times ``f(T)``, or an empty text if it is zero.

    ``f`` is linear in the coefficients of the polynomials.

    The species whose intervals meet at the same temperature share one polynomial.
    """
    groups: dict[float | None, list[tuple[float, NasaPolynomial]]] = {}
    for nu, thermo in data:
        middle = None if thermo.low == thermo.high else thermo.middle
        groups.setdefault(middle, []).append((nu, thermo))
    x, terms = variables.number, []
    for middle, members in groups.items():
        low = write(_added((nu, t.low) for nu, t in members), x)
        high = write(_added((nu, t.high) for nu, t in members), x)
        if middle is None or low == high:
            text = low
        elif isinstance(variables.temperature, str):
            text = (
                f"if({variables.temperature} <= {_number(middle)}[K], {low or '0'}, {high or '0'})"
            )
        else:
            text = low if variables.temperature <= middle else high
        if text:
            terms.append(text)
    return " + ".join(terms)


def _added(rows: Iterable[tuple[float, tuple[float, ...]]]) -> tuple[float, ...]:
    """Sum of coefficients times rows, column by column."""
    scaled = [[nu * a for a in row] for nu, row in rows]
    return tuple(sum(column) for column in zip(*scaled, strict=True))


def factor_unit(order: float) -> str:
    """Return the unit of the rate constant of a reaction of this order."""
    above = order - 1
    if above == 0:
        return "1/s"
    amount = "mol" if above == 1 else f"mol^{_number(above)}"
    return f"m^{_number(3 * above)}/({amount}*s)"


def _logarithm(table: Tabulated, variables: Variables) -> str:
    """Text of the logarithm of a tabulated rate constant.

    The conditions halve the table each time, so they nest about ``log2`` of its points deep.
    """
    if not isinstance(variables.temperature, str):
        low, high = table.temperatures[0], table.temperatures[-1]
        if not low <= variables.temperature <= high:
            msg = (
                f"the temperature {variables.temperature:g} K is outside the tables of the rate "
                f"constants, from {low:g} K to {high:g} K"
            )
            raise MechanismError(msg)
        return _number(table.logarithm(variables.temperature))
    name, x = variables.temperature, variables.number
    pieces = [
        _number(table.logarithms[0]),
        *(
            f"{_number(constant)} {_times(slope, f'1/{x}')}" if slope else _number(constant)
            for constant, slope in table.lines
        ),
        _number(table.logarithms[-1]),
    ]

    def among(first: int, last: int) -> str:
        if first == last:
            return pieces[first]
        middle = (first + last) // 2
        limit = f"{_number(table.temperatures[middle])}[K]"
        return f"if({name} <= {limit}, {among(first, middle)}, {among(middle + 1, last)})"

    return among(0, len(pieces) - 1)


def _rate_constant(reaction: Reaction, variables: Variables) -> str:
    rate = reaction.rate
    if isinstance(rate, Tabulated):
        return f"1[{factor_unit(reaction.order)}]*exp({_logarithm(rate, variables)})"
    text = f"{_number(rate.factor)}[{factor_unit(reaction.order)}]"
    if rate.exponent:
        text += f"*{variables.number}^({_number(rate.exponent)})"
    if rate.activation_energy:
        text += f"*exp({_number(-rate.activation_energy)}[J/mol]/({_R}*{variables.kelvin}))"
    return text


def _mass_action(side: Iterable[tuple[str, float]], variables: Variables) -> str:
    return "*".join(
        variables.positive(name) + ("" if nu == 1 else f"^{_number(nu)}") for name, nu in side
    )


def reaction_rate(mechanism: Mechanism, reaction: Reaction, variables: Variables) -> str:
    """Text of the net rate of a reaction, mol/(m³·s), in parentheses."""
    constant = _rate_constant(reaction, variables)
    forward = _mass_action(reaction.reactants, variables)
    if not reaction.reversible:
        return f"({constant}*{forward})"
    data = mechanism.thermo_of(reaction)
    reverse = _mass_action(reaction.products, variables)
    if gibbs := _net_polynomial(data, variables, _gibbs):
        reverse += f"*exp({gibbs})"
    if change := sum(nu for nu, _ in data):
        pressure = data[0][1].pressure
        reverse += f"*({_R}*{variables.kelvin}/{_number(pressure)}[Pa])^({_number(change)})"
    return f"({constant}*({forward} - {reverse}))"


def depends_on_temperature(mechanism: Mechanism, reaction: Reaction) -> bool:
    """Whether the rate of a reaction reads the temperature."""
    rate = reaction.rate
    if isinstance(rate, Tabulated) or rate.exponent or rate.activation_energy:
        return True
    if not reaction.reversible:
        return False
    data = mechanism.thermo_of(reaction)
    nothing = Variables((), "temperature")
    return bool(sum(nu for nu, _ in data) or _net_polynomial(data, nothing, _gibbs))


def production_rates(mechanism: Mechanism, variables: Variables) -> dict[str, Expr]:
    """Net production rate of each species that a reaction makes or consumes.

    Returns
    -------
    dict of str to Expression
        In mol/(m³·s), by species, in the order of the mechanism; one line of text per
        reaction. A species that no reaction changes is absent.
    """
    rates = [(r.net, reaction_rate(mechanism, r, variables)) for r in mechanism.reactions]
    found = {}
    for species in mechanism.species:
        lines = [_times(net[species.name], text) for net, text in rates if species.name in net]
        if lines:
            found[species.name] = Expr.parse("\n".join(lines))
    return found


def enthalpy_of_reaction(mechanism: Mechanism, reaction: Reaction, variables: Variables) -> str:
    """Text of the enthalpy of a reaction, J/mol, or an empty text if it is zero.

    Raises
    ------
    MechanismError
        If a species it makes or consumes has no thermodynamic data.
    """
    enthalpy = _net_polynomial(mechanism.thermo_of(reaction), variables, _enthalpy)
    return f"{GAS_CONSTANT!r}[J/mol]*({enthalpy})" if enthalpy else ""


def heat_source(mechanism: Mechanism, variables: Variables) -> Expr:
    """Heat released by the reactions, W/m³, positive if exothermic; one line per reaction.

    Raises
    ------
    MechanismError
        If a species that reacts has no thermodynamic data.
    """
    lines = []
    for reaction in mechanism.reactions:
        if enthalpy := enthalpy_of_reaction(mechanism, reaction, variables):
            lines.append(f"- {enthalpy}*{reaction_rate(mechanism, reaction, variables)}")
    return Expr.parse("\n".join(lines) or "0[W/m^3]")
