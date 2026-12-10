"""The ``parameters`` block of a physics in the model file (ADR 0027 section 2).

Values are read and checked at their own keys, converted to SI and recorded in
``manifest.json``. A toy physics and in-memory fakes stand in for modules.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports import SourceDocument
from omphys.application.use_cases import validate_model
from omphys.application.use_cases.run_model import _physics_entry
from omphys.domain.expressions import Dependence, Expression
from omphys.domain.materials import ConstantModel, Material, MaterialId, Property, Reference
from omphys.domain.physics import FieldVariable, ParameterSpec, PhysicsInterface
from omphys.domain.shared import Identifier, Quantity, UnknownEntityError

i = Identifier

TOY = PhysicsInterface(
    i("toy"),
    (FieldVariable(i("temperature"), "K"),),
    material_properties=(ParameterSpec(i("thermal_conductivity"), "W/(m*K)"),),
    parameters=(
        ParameterSpec(i("reference_temperature"), "K"),
        ParameterSpec(
            i("rate"),
            "1/s",
            required=False,
            minimum=Quantity.of(0, "1/s"),
            default=Quantity.of(2, "1/s"),
        ),
        ParameterSpec(i("speed"), "m/s", required=False, varies_in=frozenset({Dependence.SPACE})),
    ),
)

STONE = Material(
    MaterialId("toy/stone"),
    "Stone",
    (Property(i("thermal_conductivity"), ConstantModel(Quantity.parse("2 W/(m*K)")), i("b")),),
    (Reference(i("b"), "Book, 2020."),),
)


class Catalog:
    def names(self) -> tuple[str, ...]:
        return ("toy",)

    def get(self, name: str) -> PhysicsInterface:
        if name != "toy":
            raise UnknownEntityError(f"unknown physics type {name!r}")
        return TOY


class Library:
    def get(self, material_id: MaterialId) -> Material:
        return STONE


class Reader:
    def __init__(self, data: Any) -> None:
        self.data = data

    def read(self, path: Path) -> SourceDocument:
        return SourceDocument(self.data, str(path), {})


def document(parameters: dict[str, Any] | None) -> dict[str, Any]:
    physics: dict[str, Any] = {"type": "toy"}
    if parameters is not None:
        physics["parameters"] = parameters
    return {
        "schema_version": 1,
        "name": "block",
        "geometry": {"space": "2d", "regions": ["body"], "boundaries": ["left"]},
        "materials": {"stone": {"library": "toy/stone", "regions": "body"}},
        "physics": {"p": physics},
        "studies": {"main": {"steps": [{"type": "stationary"}]}},
    }


def run(parameters: dict[str, Any] | None):  # type: ignore[no-untyped-def]
    return validate_model(Path("m.yaml"), Reader(document(parameters)), Catalog(), Library())


def located(report: Any) -> dict[tuple[str | int, ...], str]:
    return {tuple(p.location): p.message for p in report.problems}


def test_values_are_converted_to_si_and_defaults_fill_the_rest() -> None:
    report = run({"reference_temperature": "37 degC", "speed": {"expression": "0.1[m/s]*x/1[m]"}})
    assert report.ok, [str(p) for p in report.problems]
    setup = report.model.physics_setup("p")
    reference = setup.parameter("reference_temperature")
    assert isinstance(reference, Quantity)
    assert reference.si_value == pytest.approx(310.15)
    assert setup.parameter("rate") == Quantity.of(2, "1/s")
    assert isinstance(setup.parameter("speed"), Expression)


def test_each_problem_is_reported_at_its_own_key() -> None:
    report = run({"reference_temperature": "3 m", "rate": "-1 1/s", "mass": "1 kg"})
    problems = located(report)
    block = ("physics", "p", "parameters")
    assert "dimension" in problems[(*block, "reference_temperature")]
    assert "at least 0" in problems[(*block, "rate")]
    assert "no parameter 'mass'" in problems[(*block, "mass")]
    assert "parameters: reference_temperature, rate, speed" in problems[(*block, "mass")]


def test_a_missing_required_parameter_is_reported_at_the_block_or_the_physics() -> None:
    absent = located(run(None))
    assert "missing parameters reference_temperature" in absent[("physics", "p")]
    partial = located(run({"rate": "1 1/s"}))
    assert "missing parameters reference_temperature" in partial[("physics", "p", "parameters")]


def test_an_expression_is_refused_where_only_constants_are_allowed() -> None:
    problems = located(run({"reference_temperature": {"expression": "300[K]"}}))
    message = problems[("physics", "p", "parameters", "reference_temperature")]
    assert "does not take expressions" in message


def test_the_manifest_records_every_parameter_in_si_with_defaults() -> None:
    report = run({"reference_temperature": "37 degC", "speed": {"expression": "0.1[m/s]*x/1[m]"}})
    entry = _physics_entry(report.model.physics_setup("p"))
    parameters = entry["parameters"]
    assert parameters["reference_temperature"]["value"] == pytest.approx(310.15)
    assert parameters["reference_temperature"]["unit"] == "K"
    assert parameters["rate"] == {"value": 2.0, "unit": "1/s"}
    assert parameters["speed"] == {"expression": "0.1[m/s]*x/1[m]"}


def test_a_physics_without_parameters_records_none() -> None:
    bare = PhysicsInterface(i("bare"), (FieldVariable(i("u"), "K"),))
    from omphys.domain.physics import PhysicsSetup

    assert "parameters" not in _physics_entry(PhysicsSetup(i("p"), bare))
