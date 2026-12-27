"""Rates, heat and derivatives against Cantera, point by point (ADR 0064, verification 1).

The mechanisms are those of Cantera's own tests of the reactor Jacobian: two reversible
reactions among A, B, C and D (the gas of its ``simple_surface.yaml``, written here), and the
elementary reactions of its ``h2o2.yaml``. The derivatives of the expressions are exact (an
imaginary step). By the concentrations they are compared with Cantera's, which are analytical
for these reactions. By the temperature Cantera perturbs the equilibrium constant (relative
step 1e-8), so it agrees to about 1e-7 and says nothing at 1000 K, where the polynomials of two
intervals meet; the sharp comparison is with van 't Hoff's equation applied to Cantera's rates
and enthalpies.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from omphys.domain.expressions import Expression
from omphys.interfaces.api import validate
from omphys_chemistry.domain import MechanismError, Variables, field_name, heat_source
from omphys_chemistry.domain import production_rates as rates_of
from omphys_chemistry.infrastructure.cantera_reader import read_mechanism
from omphys_chemistry.interfaces.cli import app

ct = pytest.importorskip("cantera")
np = pytest.importorskip("numpy")

Evaluate = Callable[[Expression, Mapping[str, complex]], complex]
STEP = 1e-30

ZERO = "{model: NASA7, temperature-ranges: [300.0, 1000.0, 3000.0], data: [[0,0,0,0,0,0,0], [0,0,0,0,0,0,0]]}"  # noqa: E501
ABCD = f"""
units: {{length: cm, quantity: mol, activation-energy: J/mol}}
phases:
- {{name: gas, thermo: ideal-gas, species: [A, B, C, D], kinetics: gas, reactions: all}}
species:
- {{name: A, composition: {{C: 1}}, thermo: {ZERO}}}
- {{name: B, composition: {{C: 1}}, thermo: {ZERO}}}
- {{name: C, composition: {{C: 1}}, thermo: {ZERO}}}
- {{name: D, composition: {{C: 1}}, thermo: {ZERO}}}
reactions:
- {{equation: A + B <=> C + D, rate-constant: {{A: 1200, b: 0, Ea: 0}}}}
- {{equation: A + C <=> B + D, rate-constant: {{A: 800, b: 0, Ea: 0}}}}
"""

LIQUID = """
units: {length: m, quantity: mol, activation-energy: J/mol}
phases:
- {name: solution, thermo: ideal-gas, species: [E, P, Q], kinetics: gas, reactions: all}
species:
- {name: E, composition: {C: 1}, thermo: {model: constant-cp, h0: 0, s0: 100, cp0: 75}}
- {name: P, composition: {C: 1}, thermo: {model: constant-cp, h0: -3.0e+4, s0: 90, cp0: 80}}
- {name: Q, composition: {C: 2}, thermo: {model: constant-cp, h0: -5.0e+4, s0: 60, cp0: 110}}
reactions:
- {equation: E <=> P, rate-constant: {A: 1.0e+9, b: 0, Ea: 6.0e+4}}
- {equation: E + P <=> Q, rate-constant: {A: 2.0, b: 1.2, Ea: 1.5e+4}}
- {equation: 2 P => Q, rate-constant: {A: 3.0e-4, b: 0, Ea: -2.0e+3}}
"""


def _elementary(folder: Path) -> Path:
    """The reactions of ``h2o2.yaml`` without a third body M or falloff, as a file."""
    whole = ct.Solution("h2o2.yaml")
    kept = [
        r
        for r in whole.reactions()
        if r.reaction_type == "Arrhenius"
        or (r.third_body.name != "M" and r.third_body.mass_action)
    ]
    assert len(kept) == 23
    part = ct.Solution(
        name="elementary",
        thermo="ideal-gas",
        kinetics="gas",
        species=whole.species(),
        reactions=kept,
    )
    path = folder / "h2o2_elementary.yaml"
    part.write_yaml(path)
    return path


@pytest.fixture(params=["abcd", "h2o2", "liquid"])
def mechanism(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    if request.param == "h2o2":
        return _elementary(tmp_path)
    path = tmp_path / f"{request.param}.yaml"
    path.write_text(ABCD if request.param == "abcd" else LIQUID, encoding="utf-8")
    return path


def _states(solution: Any) -> Iterator[None]:
    """Set sampled states, some with species absent; 1000 K is where the polynomials meet."""
    random = np.random.default_rng(20261224)
    for temperature in (300.0, 450.0, 1000.0, 1000.5, 1800.0, 2900.0):
        for absent in (0, 0, 2):
            x = random.uniform(0.01, 1.0, solution.n_species)
            x[random.permutation(solution.n_species)[:absent]] = 0.0
            solution.TPX = temperature, 10 ** random.uniform(4, 6.5), x
            yield


def _values(solution: Any) -> dict[str, complex]:
    values: dict[str, complex] = {"temperature": solution.T}
    for name, c in zip(solution.species_names, solution.concentrations, strict=True):
        values[field_name(name)] = 1e3 * float(c)
    return values


def _temperature_slopes(solution: Any) -> Any:
    """``dω/dT`` at constant concentrations, from Cantera's rates of progress and enthalpies."""
    t, rt2 = solution.T, ct.gas_constant * solution.T**2
    laws = [r.rate for r in solution.reactions()]
    forward = np.array([k.temperature_exponent / t + k.activation_energy / rt2 for k in laws])
    change = (solution.product_stoich_coeffs - solution.reactant_stoich_coeffs).sum(axis=0)
    reverse = forward - solution.delta_enthalpy / rt2 + change / t
    slopes = (
        solution.forward_rates_of_progress * forward - solution.reverse_rates_of_progress * reverse
    )
    net = solution.product_stoich_coeffs - solution.reactant_stoich_coeffs
    return 1e3 * net @ slopes


def test_rates_heat_and_derivatives_match_cantera(mechanism: Path, evaluate: Evaluate) -> None:
    solution = ct.Solution(str(mechanism))
    names = solution.species_names
    found = read_mechanism(mechanism, names).mechanism
    variables = Variables(tuple((n, field_name(n)) for n in names))
    rates, heat = rates_of(found, variables), heat_source(found, variables)
    zero = Expression.parse("0[mol/(m^3*s)]")
    worst = dict.fromkeys(("rate", "heat", "by concentration", "by temperature", "its own"), 0.0)

    for _ in _states(solution):
        values = _values(solution)
        gross = 1e3 * (solution.creation_rates + solution.destruction_rates)
        scale = max(float(gross.max()), 1e-300)
        expected = 1e3 * solution.net_production_rates
        got = np.array([evaluate(rates.get(n, zero), values).real for n in names])
        worst["rate"] = max(worst["rate"], np.abs(got - expected).max() / scale)

        enthalpies = np.abs(solution.partial_molar_enthalpies / 1e3)
        difference = abs(evaluate(heat, values).real - solution.heat_release_rate)
        worst["heat"] = max(
            worst["heat"], difference / max(float((enthalpies * gross).sum()), 1e-300)
        )

        def slope(variable: str, at: dict[str, complex] = values) -> Any:
            moved = {**at, variable: at[variable] + 1j * STEP}
            return np.array([evaluate(rates.get(n, zero), moved).imag / STEP for n in names])

        matrix = np.column_stack([slope(field_name(n)) for n in names])
        reference = np.asarray(solution.net_production_rates_ddCi)
        worst["by concentration"] = max(
            worst["by concentration"], np.abs(matrix - reference).max() / np.abs(reference).max()
        )
        by_temperature = slope("temperature")
        for key, reference in (
            ("by temperature", _temperature_slopes(solution)),
            ("its own", 1e3 * np.asarray(solution.net_production_rates_ddT)),
        ):
            if key == "its own" and solution.T == 1000.0:
                continue
            size = max(np.abs(reference).max(), scale / solution.T)
            worst[key] = max(worst[key], np.abs(by_temperature - reference).max() / size)
    print(mechanism.name, {k: f"{v:.1e}" for k, v in worst.items()})
    assert worst["rate"] < 1e-12
    assert worst["heat"] < 1e-12
    assert worst["by concentration"] < 1e-11
    assert worst["by temperature"] < 1e-11
    assert worst["its own"] < 1e-5


def test_elements_are_conserved(mechanism: Path, evaluate: Evaluate) -> None:
    solution = ct.Solution(str(mechanism))
    names = solution.species_names
    found = read_mechanism(mechanism, names).mechanism
    rates = rates_of(found, Variables(tuple((n, field_name(n)) for n in names)))
    for _ in _states(solution):
        values = _values(solution)
        made = {n: evaluate(rate, values).real for n, rate in rates.items()}
        for element in solution.element_names:
            terms = [solution.n_atoms(n, element) * rate for n, rate in made.items()]
            scale = 1e3 * float((solution.creation_rates + solution.destruction_rates).max())
            assert abs(sum(terms)) <= 1e-13 * max(scale, 1e-300) * 10


def test_rate_laws_outside_the_slice_are_refused_by_name() -> None:
    names = ct.Solution("h2o2.yaml").species_names
    with pytest.raises(MechanismError) as error:
        read_mechanism("h2o2.yaml", names)
    text = str(error.value)
    assert "2 OH (+M) <=> H2O2 (+M) (rate of type falloff-Troe: give the pressure" in text
    assert "2 O + M <=> O2 + M (third body M: give the pressure" in text
    assert "H + O2 + AR" not in text, "a named partner is an ordinary reaction"


def test_explicit_orders_and_other_phases_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "m.yaml"
    path.write_text(
        LIQUID.replace("{equation: 2 P => Q,", "{equation: 2 P => Q, orders: {P: 1.5},"),
        encoding="utf-8",
    )
    with pytest.raises(MechanismError, match=r"2 P => Q \(orders other than"):
        read_mechanism(path, ["E", "P", "Q"])
    with pytest.raises(MechanismError, match="only 'ideal-gas' phases are read"):
        read_mechanism("water.yaml", ["H2O"])


def test_species_outside_the_list_are_refused_or_dropped(tmp_path: Path) -> None:
    path = _elementary(tmp_path)
    names = ["H2", "H", "O", "OH", "H2O"]
    with pytest.raises(MechanismError, match=r"H \+ O2 <=> O \+ OH \(O2\)"):
        read_mechanism(path, names)
    found = read_mechanism(path, names, drop_others=True)
    kept = [r.equation for r in found.mechanism.reactions]
    assert "H2 + O <=> H + OH" in kept
    assert "H + O2 <=> O + OH" in found.dropped
    assert len(kept) + len(found.dropped) == 23


def test_messages_for_what_cannot_be_read(tmp_path: Path) -> None:
    with pytest.raises(MechanismError, match=r"no mechanism file 'none\.yaml'"):
        read_mechanism("none.yaml", ["H2"])
    with pytest.raises(MechanismError, match="no species 'h2'"):
        read_mechanism("h2o2.yaml", ["h2"])
    with pytest.raises(MechanismError, match=r"cannot read h2o2\.yaml: .*'nope'"):
        read_mechanism("h2o2.yaml", ["H2"], phase="nope")


BASE = """
schema_version: 1
name: reacting_layer
geometry:
  space: 1d
  regions: [layer]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 mm], sides: {left: xmin, right: xmax}}
mesh: {max_size: 0.1 mm}
materials:
  medium:
    regions: layer
    properties:
      diffusivity: 1e-9 m^2/s
      thermal_conductivity: 0.6 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 4180 J/(kg*K)
physics:
  c_e: {initial: {c_e: 10 mol/m^3}}
  c_p: {initial: {c_p: 0 mol/m^3}}
  c_q: {initial: {c_q: 0 mol/m^3}}
  heat: {initial: {temperature: 350 K}}
studies:
  run: {steps: [{type: transient, span: {end: 1 s, step: 0.1 s}}]}
"""


def test_the_command_writes_a_fragment_that_validates_in_a_model(tmp_path: Path) -> None:
    mechanism = tmp_path / "liquid.yaml"
    mechanism.write_text(LIQUID, encoding="utf-8", newline="\n")
    output = tmp_path / "fragment.yaml"
    arguments = [str(mechanism), "-s", "E", "-s", "P", "-s", "Q", "--heat", "-o", str(output)]
    result = CliRunner().invoke(app, arguments)
    assert result.exit_code == 0, result.output
    text = output.read_text(encoding="utf-8")
    assert hashlib.sha256(mechanism.read_bytes()).hexdigest() in text
    assert f"Cantera {ct.__version__}" in text
    assert "# R1: E <=> P" in text
    assert str(tmp_path) not in text, "no folder of the machine in the file"
    assert max(len(line) for line in text.splitlines() if line.startswith("#")) <= 99

    fragment, model = yaml.safe_load(text), yaml.safe_load(BASE)
    for label, physics in fragment["physics"].items():
        model["physics"][label].update(physics)
    path = tmp_path / "model.yaml"
    path.write_text(yaml.safe_dump(model, width=10**6), encoding="utf-8")
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]

    assert CliRunner().invoke(app, arguments).exit_code == 0, "the same content may be rewritten"
    output.write_text("mine", encoding="utf-8")
    refused = CliRunner().invoke(app, arguments)
    assert refused.exit_code == 1
    assert "exists with other content" in refused.output
    assert output.read_text(encoding="utf-8") == "mine"


def test_the_command_says_what_it_dropped(tmp_path: Path) -> None:
    path = _elementary(tmp_path)
    species = [a for name in ("H2", "H", "O", "OH=c_hydroxyl") for a in ("-s", name)]
    result = CliRunner().invoke(app, [str(path), *species, "--drop-others", "-t", "1200 K"])
    assert result.exit_code == 0, result.output
    assert "DROPPED" in result.stdout
    assert "#   H + O2 <=> O + OH" in result.stdout
    physics = yaml.safe_load(result.stdout)["physics"]
    assert set(physics) == {"c_h2", "c_h", "c_o", "c_hydroxyl"}
    rate = physics["c_h2"]["sources"][0]["production_rate"]["expression"]
    assert "temperature" not in Expression.parse(rate).variables
