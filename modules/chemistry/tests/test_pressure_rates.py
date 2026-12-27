"""Rate laws of pressure and collision partners at fixed conditions (ADR 0064, decision 5).

The reference is Cantera itself: its rates for A, B and D diluted (mole fraction 1e-9) in the bath,
where what the reaction file assumes is true. ``data/gas.yaml`` has one reaction of each law;
the published mechanisms are those that come with Cantera.
"""

from __future__ import annotations

import collections
import math
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from omphys_chemistry.domain import (
    GAS_CONSTANT,
    Conditions,
    Mechanism,
    MechanismError,
    Tabulated,
    Variables,
    field_name,
    heat_source,
    production_rates,
    read_reactions,
)
from omphys_chemistry.infrastructure.cantera_reader import read_mechanism
from omphys_chemistry.infrastructure.fragment import reaction_file
from omphys_chemistry.interfaces.cli import app

ct = pytest.importorskip("cantera")
np = pytest.importorskip("numpy")

GAS = Path(__file__).parent / "data" / "gas.yaml"
BATH = (("G", 0.9), ("W", 0.1))
FIELDS = Variables((("A", "c_a"), ("B", "c_b"), ("D", "c_d")))
ATM = 101325.0
AMMONIA = "example_data/ammonia-CO-H2-Alzueta-2023.yaml"


def _written_and_read(*args: Any, **options: Any) -> Mechanism:
    source = read_mechanism(*args, **options)
    found = read_reactions(yaml.safe_load(reaction_file(source)))
    assert found.conditions == source.conditions
    return found.mechanism


@pytest.mark.parametrize("tolerance", [1e-3, 1e-4])
@pytest.mark.parametrize("pressure", [0.02 * ATM, ATM, 50 * ATM])
def test_rates_and_heat_against_cantera(
    pressure: float, tolerance: float, evaluate: Callable[..., complex]
) -> None:
    span = (500.0, 2000.0) if tolerance < 1e-3 else (300.0, 2500.0)
    mechanism = _written_and_read(
        GAS,
        ["A", "B", "D"],
        conditions=Conditions(pressure, BATH),
        temperatures=span,
        tolerance=tolerance,
    )
    rates, heat = production_rates(mechanism, FIELDS), heat_source(mechanism, FIELDS)
    gas, worst = ct.Solution(str(GAS)), 0.0
    random = np.random.default_rng(20261226)
    for temperature in np.linspace(*span, 41):
        x = {name: 1e-9 * random.uniform(0.1, 1) for name in "ABD"}
        gas.TPX = temperature, pressure, {**dict(BATH), **x}
        names = gas.species_names
        state = {field_name(n): 1e3 * gas.concentrations[names.index(n)] for n in "ABD"}
        state["temperature"] = temperature
        gross = 1e3 * (gas.creation_rates + gas.destruction_rates).max()
        for name in "ABD":
            exact = 1e3 * gas.net_production_rates[names.index(name)]
            worst = max(worst, abs(evaluate(rates[name], state).real - exact) / gross)
        released = np.abs(gas.delta_enthalpy / 1e3) @ (
            1e3 * (gas.forward_rates_of_progress + gas.reverse_rates_of_progress)
        )
        difference = abs(evaluate(heat, state).real - gas.heat_release_rate)
        worst = max(worst, difference / released)
    points = [len(r.rate.temperatures) for r in mechanism.reactions if hasattr(r.rate, "error")]
    print(f"{pressure:g} Pa, tolerance {tolerance:g}: {worst:.1e}, points {points}")
    assert worst < 1.01 * tolerance


@pytest.mark.parametrize("name", ["h2o2.yaml", AMMONIA])
def test_every_rate_constant_of_a_published_mechanism(name: str) -> None:
    bath, span = (("N2", 0.78), ("O2", 0.21), ("AR", 0.01)), (300.0, 2500.0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # the polynomials of two species do not quite meet
        gas = ct.Solution(name)
        source = read_mechanism(
            name, gas.species_names, conditions=Conditions(ATM, bath), temperatures=span
        )
    assert not source.dropped
    left_out = collections.Counter(source.idle)
    pairs = zip(
        [
            (i, r)
            for i, r in enumerate(gas.reactions())
            if not left_out[r.equation] or left_out.subtract([r.equation])
        ],
        source.mechanism.reactions,
        strict=True,
    )
    pairs, worst = list(pairs), collections.defaultdict(float)
    for temperature in np.linspace(*span, 23):
        gas.TPX = temperature, ATM, dict(bath)
        constants = gas.forward_rate_constants
        for (number, reference), reaction in pairs:
            assert reference.equation == reaction.equation
            exact = constants[number] / 1e3 ** (reaction.order - 1)
            body = reference.third_body
            if body is not None and body.name == "M" and body.mass_action:
                partners = sum(
                    x * body.efficiencies.get(n, body.default_efficiency) for n, x in bath
                )
                exact *= partners * ATM / (GAS_CONSTANT * temperature) / 1e3
            rate = reaction.rate
            if isinstance(rate, Tabulated):
                found = math.exp(rate.logarithm(temperature))
            else:
                found = rate.factor * temperature**rate.exponent
                found *= math.exp(-rate.activation_energy / (GAS_CONSTANT * temperature))
            kind = "table" if isinstance(rate, Tabulated) else "closed"
            worst[kind] = max(worst[kind], abs(found / exact - 1))
    print(name, {k: f"{v:.1e}" for k, v in worst.items()})
    assert worst["table"] < 1.01e-3
    assert worst["closed"] < 1e-12


def test_what_the_file_says() -> None:
    source = read_mechanism(
        GAS, ["A", "B", "D"], conditions=Conditions(ATM, BATH), temperatures=(500.0, 1500.0)
    )
    text = reaction_file(source)
    data = yaml.safe_load(text)
    assert data["schema_version"] == 2
    assert data["conditions"] == {"pressure": "101325 Pa", "bath": {"G": 0.9, "W": 0.1}}
    laws = [r["rate"]["law"] for r in data["reactions"]]
    assert laws == [
        "falloff-Troe",
        "falloff-SRI",
        "falloff-Lindemann",
        "chemically-activated-Troe",
        "pressure-dependent-Arrhenius",
        "Chebyshev",
        "three-body-Arrhenius",
        "three-body-Arrhenius",
    ]
    assert "A" in data["reactions"][6]["rate"], "a third body keeps Arrhenius' law"
    table = data["reactions"][0]["rate"]
    assert (table["temperatures_K"][0], table["temperatures_K"][-1]) == (500, 1500)
    assert 0 < table["error"] <= 1e-3
    assert f"Cantera {ct.__version__}" in text
    flat = " ".join(line.lstrip("# ") for line in text.splitlines() if line.startswith("#"))
    assert "8 of 8 rate constants hold only at 101325 Pa" in flat
    assert "(0.9 G, 0.1 W)" in flat
    assert "go from 500 K to 1500 K" in flat
    record = source.record()
    assert record["conditions"] == data["conditions"]
    assert record["tables"]["temperatures_K"] == [500, 1500]  # type: ignore[index]


def test_a_partner_among_the_species_stays_a_reactant() -> None:
    source = read_mechanism(
        GAS, ["A", "B", "D", "G"], conditions=Conditions(ATM, BATH), temperatures=(500.0, 1500.0)
    )
    last = source.mechanism.reactions[-1]
    assert (last.reactants, last.law) == ((("A", 1.0), ("G", 1.0)), "")


def test_a_bath_without_a_partner_leaves_the_reaction_out() -> None:
    source = read_mechanism(
        GAS,
        ["A", "B", "D"],
        conditions=Conditions(ATM, (("G", 1.0),)),
        temperatures=(500.0, 900.0),
    )
    assert source.idle == ("B (+W) <=> A (+W)",)
    text = reaction_file(source)
    assert read_reactions(yaml.safe_load(text)).idle == source.idle


def test_a_pressure_past_the_ends_of_a_p_log_rate_is_said() -> None:
    source = read_mechanism(
        GAS,
        ["A", "B", "D"],
        conditions=Conditions(50 * ATM, BATH),
        temperatures=(500.0, 900.0),
    )
    law = source.mechanism.reactions[4].law
    assert law == "pressure-dependent-Arrhenius, at its end pressure of 1.01325e+06 Pa"


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({}, r"A <=> B \(rate of type pressure-dependent-Arrhenius: give the pressure, the temp"),
        ({}, r"B \+ M => A \+ M \(third body M: give the pressure, the bath composition\)"),
        (
            {"conditions": Conditions(ATM), "temperatures": (500.0, 900.0)},
            r"2 A \(\+M\) <=> D \(\+M\) \(rate of type falloff-Troe: give the bath composition\)",
        ),
        (
            {"conditions": Conditions(ATM, BATH), "temperatures": (200.0, 900.0)},
            "its Chebyshev polynomial has no temperature outside 300 K to 2500 K",
        ),
        (
            {"conditions": Conditions(200 * ATM, BATH), "temperatures": (500.0, 900.0)},
            "its Chebyshev polynomial has no pressure outside 1013.25 Pa",
        ),
        (
            {"conditions": Conditions(ATM, (("X", 1.0),)), "temperatures": (500.0, 900.0)},
            "no species 'X'",
        ),
        (
            {
                "conditions": Conditions(ATM, BATH),
                "temperatures": (300.0, 2500.0),
                "tolerance": 1e-6,
            },
            r"reaction '.*': an interpolation error of 1e-06 needs more than 200 points",
        ),
        (
            {"conditions": Conditions(ATM, BATH), "temperatures": (900.0, 500.0)},
            "from 900 K to 500 K is empty",
        ),
    ],
)
def test_what_is_refused(options: dict[str, Any], message: str) -> None:
    with pytest.raises(MechanismError, match=message):
        read_mechanism(GAS, ["A", "B", "D", "G"], **options)


def test_laws_of_the_composition_itself_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "m.yaml"
    head, _ = GAS.read_text(encoding="utf-8").split("reactions:\n- ")
    path.write_text(
        head + "reactions:\n- equation: A <=> B\n  type: Blowers-Masel\n"
        "  rate-constant: {A: 1, b: 0, Ea0: 1.0e+4, w: 1.0e+6}\n",
        encoding="utf-8",
    )
    with pytest.raises(MechanismError, match=r"A <=> B \(rate of type Blowers-Masel\)"):
        read_mechanism(
            path, ["A", "B"], conditions=Conditions(ATM, BATH), temperatures=(500.0, 900.0)
        )


def _command(*more: str) -> Any:
    species = ["-s", "A", "-s", "B", "-s", "D"]
    return CliRunner().invoke(app, [str(GAS), *species, *more])


def test_the_command() -> None:
    given = ["--pressure", "1 atm", "--bath", "G=9", "--bath", "W=1"]
    span = ["--table-range", "500 K", "1500 K"]
    result = _command("--reactions", *given, *span, "--tolerance", "0.01")
    assert result.exit_code == 0, result.output
    data = yaml.safe_load(result.stdout)
    assert data["conditions"]["bath"] == {"G": 0.9, "W": 0.1}
    comments = " ".join(x.lstrip("# ") for x in result.stdout.splitlines() if x[0] == "#")
    assert "--pressure '1 atm' --bath G=9 --bath W=1 --table-range '500 K' '1500 K'" in comments

    fragment = _command("--heat", *given, *span)
    assert fragment.exit_code == 0, fragment.output
    assert "(falloff-Troe)" in fragment.stdout
    constant = _command("-t", "1000 K", *given, *span)
    assert constant.exit_code == 0, constant.output
    assert "if(temperature" not in constant.stdout

    for arguments, message in (
        (["--bath", "G=1"], "--bath needs --pressure"),
        (["--pressure", "1 atm", "--bath", "G"], "--bath takes NAME=MOLE_FRACTION"),
        ([*given, *span, "--tolerance", "0.5"], "--tolerance must be between"),
        ([*given, *span, "-t", "400 K"], "400 K is outside the tables"),
    ):
        refused = _command(*arguments)
        assert refused.exit_code == 1
        assert message in " ".join(refused.output.split())
