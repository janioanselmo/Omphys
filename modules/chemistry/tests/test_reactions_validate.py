"""What ``omphys validate`` says of a model with the coupling ``reactions``, without solving."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.interfaces.api import installed_interfaces, model_schema, validate
from omphys_chemistry.domain import REACTIONS

LIQUID = Path(__file__).parent / "data" / "liquid_reactions.yml"

MODEL = """\
schema_version: 2
name: pot
geometry:
  space: 1d
  regions: [a, b]
  boundaries: [ends]
  interfaces: {ab: {between: [a, b]}}
  source: {primitive: interval, layers: {a: 1 mm, b: 1 mm}, sides: {ends: [xmin, xmax]}}
materials:
  medium:
    regions: [a, b]
    properties:
      diffusivity: 1e-9 m^2/s
      thermal_conductivity: 0.5 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 4000 J/(kg*K)
physics:
  c_e: {type: species_transport, field: c_e, initial: {c_e: 40 mol/m^3}}
  c_p: {type: species_transport, field: c_p, initial: {c_p: 5 mol/m^3}}
  c_q: {type: species_transport, field: c_q, initial: {c_q: 0 mol/m^3}}
  heat: {type: heat_transfer, initial: {temperature: 350 K}}
couplings:
  kinetics:
    type: reactions
    file: reactions.yml
    physics: {species: {E: c_e, P: c_p, Q: c_q}, heat: heat}
studies:
  main: {steps: [{type: transient, span: {end: 1 s, step: 0.1 s}}]}
"""

Check = Callable[[Callable[[dict[str, Any]], object]], Any]


@pytest.fixture
def check(tmp_path: Path) -> Check:
    """Validate the model after a change; the reaction file is beside it."""
    (tmp_path / "reactions.yml").write_bytes(LIQUID.read_bytes())

    def checked(change: Callable[[dict[str, Any]], object]) -> Any:
        model = yaml.safe_load(MODEL)
        change(model)
        path = tmp_path / "model.yaml"
        path.write_text(yaml.safe_dump(model, sort_keys=False), encoding="utf-8")
        return validate(path)

    return checked


def _coupling(model: dict[str, Any]) -> dict[str, Any]:
    entry: dict[str, Any] = model["couplings"]["kinetics"]
    return entry


def _species(model: dict[str, Any]) -> dict[Any, Any]:
    bound: dict[Any, Any] = _coupling(model)["physics"]["species"]
    return bound


def test_the_model_is_one_coupled_group(check: Check) -> None:
    report = check(lambda model: None)
    assert report.ok, [str(p) for p in report.problems]
    [study] = report.model.studies
    plan = report.model.solve_plan(study, study.steps[0])
    assert [sorted(map(str, group)) for group in plan.coupled] == [["c_e", "c_p", "c_q", "heat"]]
    notes = " ".join(n.message for n in report.notes)
    assert "Reverse rates come from the equilibrium constant of ideal gases" in notes
    assert "The heat of reaction goes into the density" in notes


@pytest.mark.parametrize("space", ["temperature role", "constant", "expression"])
def test_the_temperature_from_elsewhere(space: str, check: Check) -> None:
    def change(model: dict[str, Any]) -> None:
        entry = _coupling(model)
        del entry["physics"]["heat"]
        if space == "temperature role":
            entry["physics"]["temperature"] = "heat"
        elif space == "constant":
            entry["temperature"] = "77 degC"
        else:
            entry["temperature"] = {"expression": "350[K] + 5[K]*x/1[mm]"}

    report = check(change)
    assert report.ok, [str(p) for p in report.problems]
    assert not any("heat of reaction" in n.message for n in report.notes)
    [study] = report.model.studies
    [group] = report.model.solve_plan(study, study.steps[0]).coupled
    assert sorted(map(str, group)) == ["c_e", "c_p", "c_q"]


def test_rates_of_pressure_say_what_they_assume(tmp_path: Path) -> None:
    (tmp_path / "gas.yml").write_bytes((LIQUID.parent / "gas_reactions.yml").read_bytes())
    model = yaml.safe_load(MODEL)
    entry = _coupling(model)
    entry["file"] = "gas.yml"
    entry["physics"] = {"species": {"A": "c_e", "B": "c_p", "D": "c_q"}}

    def reported(temperature: str) -> tuple[str, str]:
        entry["temperature"] = temperature
        path = tmp_path / "model.yaml"
        path.write_text(yaml.safe_dump(model, sort_keys=False), encoding="utf-8")
        report = validate(path)
        assert report.ok, [str(p) for p in report.problems]
        notes, warnings = (
            " ".join(f.message for f in found) for found in (report.notes, report.warnings)
        )
        return notes, warnings

    notes, warnings = reported("1000 K")
    assert "8 of 8 rate constants hold only at 101325 Pa" in notes
    assert "from 900 K to 1100 K, with an interpolation error of at most" in notes
    assert "outside the tables" not in warnings
    _, warnings = reported("77 degC")
    assert "350.15 K is outside the tables of rate constants, from 900 K to 1100 K" in warnings


Change = Callable[[dict[str, Any]], object]

REFUSED: dict[str, tuple[Change, str, str]] = {
    "species without physics": (
        lambda m: _species(m).pop("Q"),
        "couplings.kinetics.physics.species",
        "has species bound to no physics: Q",
    ),
    "species that the file does not have": (
        lambda m: (
            _species(m).update({"Q": "c_p", "P": "c_q", "p": "extra"})
            or m["physics"].update(extra={"type": "species_transport", "field": "extra"})
        ),
        "couplings.kinetics.physics.species.p",
        "has no species 'p'; did you mean P?",
    ),
    "physics that does not exist": (
        lambda m: _species(m).update(Q="c_x"),
        "couplings.kinetics.physics.species.Q",
        "role species.Q is bound to unknown physics c_x",
    ),
    "physics bound twice": (
        lambda m: _species(m).update(Q="c_p"),
        "couplings.kinetics.physics",
        "binds physics c_p to more than one role: species.P, species.Q",
    ),
    "physics that is not of a species": (
        lambda m: _coupling(m).update(
            physics={"species": {"E": "c_e", "P": "c_p", "Q": "heat"}}, temperature="350 K"
        ),
        "couplings.kinetics.physics.species.Q",
        "role species.Q takes physics of type species_transport, but heat is heat_transfer",
    ),
    "region without one of the physics": (
        lambda m: m["physics"]["c_q"].update(regions=["a"]) or _coupling(m).update(regions=["b"]),
        "couplings.kinetics.regions",
        "region b is outside physics c_q",
    ),
    "no region with all": (
        lambda m: (
            m["physics"]["c_q"].update(regions=["a"]) or m["physics"]["c_p"].update(regions=["b"])
        ),
        "couplings.kinetics",
        "share no region",
    ),
    "one physics for several species": (
        lambda m: _coupling(m).update(physics={"species": "c_e"}),
        "couplings.kinetics.physics",
        "role species takes several physics, each under its name",
    ),
    "a name read as false": (
        lambda m: _species(m).update({False: "c_q"}),
        "couplings.kinetics.physics.species",
        "a name was read as false; write it in quotes, e.g. 'NO': c_no",
    ),
    "no temperature": (
        lambda m: _coupling(m)["physics"].pop("heat"),
        "couplings.kinetics",
        "the rates depend on the temperature: bind a physics",
    ),
    "two temperatures": (
        lambda m: _coupling(m).update(temperature="350 K"),
        "couplings.kinetics",
        "given twice: role heat and parameter temperature",
    ),
    "no file": (
        lambda m: _coupling(m).pop("file"),
        "couplings.kinetics",
        "missing file, the file it reads",
    ),
    "a file that is not there": (
        lambda m: _coupling(m).update(file="other.yml"),
        "couplings.kinetics.file",
        "other.yml: cannot read file",
    ),
    "the same reactions twice": (
        lambda m: m["couplings"].update(again=dict(_coupling(m))),
        "couplings.again",
        "is already given as coupling kinetics",
    ),
}


@pytest.mark.parametrize("case", REFUSED)
def test_refused_without_solving(case: str, check: Check) -> None:
    change, field, message = REFUSED[case]
    report = check(change)
    assert not report.ok
    problems = [p for p in report.problems if message in p.message]
    assert problems, [str(p) for p in report.problems]
    assert problems[0].field == field


def test_a_mistake_in_the_file_is_said_with_its_line(check: Check, tmp_path: Path) -> None:
    text = LIQUID.read_text(encoding="utf-8").replace("60000 J/mol", "60000 J")
    line = 1 + text[: text.index("60000 J")].count("\n")
    (tmp_path / "reactions.yml").write_text(text, encoding="utf-8")
    [problem] = check(lambda model: None).problems
    assert problem.field == "couplings.kinetics.file"
    assert f"reactions.yml:{line}: reactions[0].rate.E: " in problem.message


def test_heat_needs_thermodynamic_data(check: Check, tmp_path: Path) -> None:
    data = yaml.safe_load(LIQUID.read_text(encoding="utf-8"))
    data["reactions"] = data["reactions"][2:]
    del data["species"]["E"], data["species"]["Q"]["thermo"]
    (tmp_path / "reactions.yml").write_text(yaml.safe_dump(data), encoding="utf-8")
    [problem] = check(lambda m: _species(m).pop("E")).problems
    assert "no heat of reaction: reaction '2 P => Q': Q has no thermodynamic data" in str(problem)


def test_two_files_among_the_same_species(check: Check, tmp_path: Path) -> None:
    other = LIQUID.read_text(encoding="utf-8").replace("60000 J/mol", "65000 J/mol")
    (tmp_path / "other.yml").write_text(other, encoding="utf-8")

    def change(model: dict[str, Any]) -> None:
        entry = _coupling(model)
        entry["regions"] = ["a"]
        model["couplings"]["other"] = {**entry, "regions": ["b"], "file": "other.yml"}

    report = check(change)
    assert report.ok, [str(p) for p in report.problems]


def test_an_adaptive_mesh_was_not_verified_with_reactions(check: Check) -> None:
    def change(model: dict[str, Any]) -> None:
        model["mesh"] = {"max_size": "1 mm", "adaptive": {"target_energy_error": 0.1}}

    messages = [str(p) for p in check(change).problems]
    assert any("the coupling type reactions, whose error estimate was not" in m for m in messages)


def test_the_coupling_is_published_and_in_the_schema() -> None:
    assert REACTIONS in installed_interfaces().couplings
    jsonschema = pytest.importorskip("jsonschema")
    checker = jsonschema.Draft202012Validator(model_schema(modules=True))
    assert not list(checker.iter_errors(yaml.safe_load(MODEL)))
