"""The mechanism and its closed-form rates, without Cantera."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import replace

import pytest

from omphys.domain.expressions import Expression, Scope, check
from omphys.domain.shared import Quantity
from omphys_chemistry.domain import (
    GAS_CONSTANT,
    Arrhenius,
    Mechanism,
    MechanismError,
    NasaPolynomial,
    Reaction,
    Species,
    Variables,
    field_name,
    heat_source,
    production_rates,
)

Evaluate = Callable[[Expression, Mapping[str, complex]], complex]

T0, P0 = 298.15, 1e5


def _thermo(enthalpy: float, entropy: float, heat_capacity: float) -> NasaPolynomial:
    return NasaPolynomial.constant_heat_capacity(
        T0, enthalpy, entropy, heat_capacity, (200.0, 2000.0), P0
    )


A2 = Species("A2", (("X", 2.0),), _thermo(0.0, 200.0, 30.0))
B = Species("B", (("Y", 1.0),), _thermo(5e3, 150.0, 21.0))
AB = Species("AB", (("X", 1.0), ("Y", 1.0)), _thermo(-4e4, 210.0, 33.0))
FORMATION = Reaction(
    "A2 + 2 B <=> 2 AB",
    (("A2", 1.0), ("B", 2.0)),
    (("AB", 2.0),),
    Arrhenius(3.0, 0.5, 2e4),
    reversible=True,
)
EXCHANGE = Reaction(
    "A2 + B => AB + 0.5 A2",
    (("A2", 1.0), ("B", 1.0)),
    (("AB", 1.0), ("A2", 0.5)),
    Arrhenius(1e-3, 0.0, 0.0),
)
MECHANISM = Mechanism((A2, B, AB), (FORMATION, EXCHANGE))
VARIABLES = Variables((("A2", "c_a2"), ("B", "c_b"), ("AB", "c_ab")))
STATE = {"c_a2": 2.0, "c_b": 3.0, "c_ab": 5.0, "temperature": 450.0}


def test_expressions_have_the_units_of_the_sources() -> None:
    fields = {name: Quantity.of(1, "mol/m^3").dimension for name in ("c_a2", "c_b", "c_ab")}
    scope = Scope.of({**fields, "temperature": Quantity.of(1, "K").dimension})
    for rate in production_rates(MECHANISM, VARIABLES).values():
        assert check(rate, scope).dimension == Quantity.of(1, "mol/(m^3*s)").dimension
    heat = check(heat_source(MECHANISM, VARIABLES), scope)
    assert heat.dimension == Quantity.of(1, "W/m^3").dimension


def test_rates_and_heat_follow_the_law_of_mass_action(evaluate: Evaluate) -> None:
    t = STATE["temperature"]
    k = 3.0 * t**0.5 * math.exp(-2e4 / (GAS_CONSTANT * t))
    dh = 2 * (-4e4) - 2 * 5e3 + (2 * 33 - 30 - 2 * 21) * (t - T0)
    ds = 2 * 210 - 200 - 2 * 150 + (2 * 33 - 30 - 2 * 21) * math.log(t / T0)
    equilibrium = math.exp(-(dh - t * ds) / (GAS_CONSTANT * t)) * GAS_CONSTANT * t / P0
    first = k * (2.0 * 3.0**2 - 5.0**2 / equilibrium)
    second = 1e-3 * 2.0 * 3.0
    rates = production_rates(MECHANISM, VARIABLES)
    assert evaluate(rates["A2"], STATE) == pytest.approx(-first - 0.5 * second, rel=1e-12)
    assert evaluate(rates["B"], STATE) == pytest.approx(-2 * first - second, rel=1e-12)
    assert evaluate(rates["AB"], STATE) == pytest.approx(2 * first + second, rel=1e-12)
    dh2 = (-4e4 + 33 * (t - T0)) - (5e3 + 21 * (t - T0)) - 0.5 * 30 * (t - T0)
    heat = evaluate(heat_source(MECHANISM, VARIABLES), STATE)
    assert heat == pytest.approx(-dh * first - dh2 * second, rel=1e-12)
    assert heat.real > 0, "formation is exothermic"


def test_elements_are_conserved(evaluate: Evaluate) -> None:
    rates = production_rates(MECHANISM, VARIABLES)
    a2, b, ab = (evaluate(rates[s], STATE).real for s in ("A2", "B", "AB"))
    assert abs(2 * a2 + ab) < 1e-14 * abs(ab)
    assert abs(b + ab) < 1e-14 * abs(ab)


def test_a_negative_concentration_does_not_react(evaluate: Evaluate) -> None:
    empty = {**STATE, "c_a2": -1.0, "c_ab": -1.0}
    for rate in production_rates(MECHANISM, VARIABLES).values():
        assert evaluate(rate, empty) == 0


def test_the_derivative_at_zero_is_that_of_a_positive_concentration(evaluate: Evaluate) -> None:
    h = 1e-30
    rate = production_rates(MECHANISM, VARIABLES)["AB"]
    at_zero = evaluate(rate, {**STATE, "c_a2": 1j * h}).imag / h
    above = evaluate(rate, {**STATE, "c_a2": 1e-9 + 1j * h}).imag / h
    assert at_zero == pytest.approx(above, rel=1e-9)
    assert at_zero > 0


def test_rates_are_finite_where_every_field_is_zero(evaluate: Evaluate) -> None:
    """The solver takes the scale of each equation from there; without one no run comes to rest."""
    zero = dict.fromkeys(STATE, 0.0)
    for expression in (
        *production_rates(MECHANISM, VARIABLES).values(),
        heat_source(MECHANISM, VARIABLES),
    ):
        assert evaluate(expression, zero) == 0.0
        cold, colder = ({**STATE, "temperature": t} for t in (100.0, 20.0))
        assert evaluate(expression, colder) == evaluate(expression, cold)


def test_a_constant_temperature_gives_the_same_values(evaluate: Evaluate) -> None:
    constant = replace(VARIABLES, temperature=STATE["temperature"])
    for species, rate in production_rates(MECHANISM, constant).items():
        assert "temperature" not in rate.variables
        expected = evaluate(production_rates(MECHANISM, VARIABLES)[species], STATE)
        assert evaluate(rate, STATE) == pytest.approx(expected, rel=1e-13)


def test_a_catalyst_sets_the_rate_and_has_no_source(evaluate: Evaluate) -> None:
    cat = Species("Cat", (("Z", 1.0),))
    p = Species("P", (("X", 2.0),))
    reaction = Reaction(
        "A2 + Cat => P + Cat",
        (("A2", 1.0), ("Cat", 1.0)),
        (("P", 1.0), ("Cat", 1.0)),
        Arrhenius(2.0, 0.0, 0.0),
    )
    names = Variables((("A2", "c_a2"), ("Cat", "c_cat"), ("P", "c_p")))
    rates = production_rates(Mechanism((A2, cat, p), (reaction,)), names)
    assert set(rates) == {"A2", "P"}
    assert evaluate(rates["P"], {"c_a2": 3.0, "c_cat": 0.5}) == pytest.approx(3.0)


def test_a_reaction_that_does_not_balance_is_refused() -> None:
    wrong = Reaction("A2 => AB", (("A2", 1.0),), (("AB", 1.0),), Arrhenius(1.0, 0.0, 0.0))
    with pytest.raises(MechanismError, match=r"'A2 => AB' does not conserve X: 2 before, 1 after"):
        Mechanism((A2, AB), (wrong,))


def test_a_reversible_reaction_and_the_heat_need_thermodynamic_data() -> None:
    bare = tuple(replace(s, thermo=None) for s in (A2, B, AB))
    with pytest.raises(MechanismError, match="A2 has no thermodynamic data"):
        Mechanism(bare, (FORMATION,))
    irreversible = Mechanism(bare, (EXCHANGE,))
    assert production_rates(irreversible, VARIABLES)
    with pytest.raises(MechanismError, match="has no thermodynamic data"):
        heat_source(irreversible, VARIABLES)


def test_different_standard_pressures_are_refused() -> None:
    assert AB.thermo is not None
    other = replace(AB, thermo=replace(AB.thermo, pressure=101325.0))
    with pytest.raises(MechanismError, match="different standard pressures"):
        Mechanism((A2, B, other), (FORMATION,))


def test_an_order_below_one_is_refused() -> None:
    with pytest.raises(MechanismError, match=r"the order 0\.5 of A2 is below 1"):
        Reaction("0.5 A2 => A", (("A2", 0.5),), (("A", 1.0),), Arrhenius(1.0, 0.0, 0.0))


@pytest.mark.parametrize(
    ("species", "field"), [("H2O", "c_h2o"), ("CH2(S)", "c_ch2_s"), ("1-C4H8", "c_1_c4h8")]
)
def test_field_names(species: str, field: str) -> None:
    assert field_name(species) == field


def test_fields_must_be_distinct_and_usable() -> None:
    with pytest.raises(MechanismError, match=r"more than one thing \(CO, Co\)"):
        Variables((("CO", "c_co"), ("Co", "c_co")))
    with pytest.raises(MechanismError, match="'exp' cannot be the name of a field"):
        Variables((("A", "exp"),))
    with pytest.raises(MechanismError, match="above 0 K"):
        Variables((("A", "c_a"),), 0.0)
