"""The laws of the conductivity under electroporation (ADR 0068): text, checks and manifest."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from omphys.application.use_cases.run_model import property_model_entry
from omphys.domain.materials import ExpressionModel
from omphys.domain.shared import Quantity
from omphys.domain.sweep import evaluate
from omphys.interfaces.api import validate

MODEL = """\
schema_version: 1
name: law
parameters: {{Ec: 600 V/cm, factor: 2}}
geometry:
  space: 1d
  regions: [tissue]
  boundaries: [low, high]
  source: {{primitive: interval, size: [1 cm], sides: {{low: xmin, high: xmax}}}}
materials:
  tissue:
    regions: tissue
    properties:
      {property}: {{{law}}}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {{type: ground, boundaries: low}}
      - {{type: electric_potential, boundaries: high, electric_potential: 500 V}}
state_variables:
  peak: {{physics: electric, unit: V/m, maximum: norm(grad(electric_potential))}}
studies:
  main: {{steps: [{{type: transient, span: {{end: 1 s, step: 1 s}}}}]}}
"""

SIGMOID = "model: electroporation_sigmoid, initial: 0.1 S/m, permeabilized: 0.4 S/m"
LINEAR = "model: electroporation_linear, initial: 0.1 S/m, permeabilized: 0.4 S/m"


def check(tmp_path: Path, law: str, name: str = "electrical_conductivity") -> Any:
    path = tmp_path / "law.yaml"
    path.write_text(MODEL.format(law=law, property=name), encoding="utf-8")
    return validate(path)


def conductivity(tmp_path: Path, law: str, **fields: str) -> float:
    """Conductivity in S/m of a valid law that reads state variables, at some values."""
    report = check(tmp_path, law)
    assert report.ok, [str(p) for p in report.problems]
    model = report.model.materials[0].material.get_property("electrical_conductivity").model
    assert isinstance(model, ExpressionModel)
    values = {name: Quantity.parse(text) for name, text in fields.items()}
    return evaluate(model.expression.text, values).to("S/m")


@pytest.mark.parametrize("field", [400, 600, 630, 5000])
def test_the_sigmoid(tmp_path: Path, field: float) -> None:
    law = f"{SIGMOID}, center: $Ec, width: 30 V/cm, field: peak"
    expected = 0.1 + 0.3 / (1 + math.exp(-(field - 600) / 30))
    assert conductivity(tmp_path, law, peak=f"{field} V/cm") == pytest.approx(expected, rel=1e-12)


@pytest.mark.parametrize(
    ("field", "fraction"), [(100, 0), (400, 0), (550, 0.5), (700, 1), (9e3, 1)]
)
def test_the_line(tmp_path: Path, field: float, fraction: float) -> None:
    law = f"{LINEAR}, reversible: 400 V/cm, irreversible: 700 V/cm, field: peak"
    found = conductivity(tmp_path, law, peak=f"{field} V/cm")
    assert found == pytest.approx(0.1 + 0.3 * fraction, rel=1e-12)


def test_the_temperature_factor(tmp_path: Path) -> None:
    law = (
        f"{SIGMOID}, center: 600 V/cm, width: 30 V/cm, field: peak, "
        'temperature: "300[K] + 10[K]", temperature_coefficient: 0.02 1/K, '
        "reference_temperature: 300 K"
    )
    assert conductivity(tmp_path, law, peak="600 V/cm") == pytest.approx(0.25 * 1.2, rel=1e-12)


def test_by_default_it_reads_the_electric_field_and_the_manifest_says_so(tmp_path: Path) -> None:
    report = check(tmp_path, f"{SIGMOID}, center: 600 V/cm, width: 30 V/cm")
    assert report.ok, [str(p) for p in report.problems]
    entry = property_model_entry(report.model)["tissue"]["electrical_conductivity"]
    assert entry["model"] == "electroporation_sigmoid"
    assert entry["parameters"]["center"] == "600 V/cm"
    assert "norm(grad(electric_potential))" in entry["expression"]


def test_the_field_may_be_an_expression_with_parameters(tmp_path: Path) -> None:
    law = f'{SIGMOID}, center: 600 V/cm, width: 30 V/cm, field: "factor*peak"'
    assert conductivity(tmp_path, law, peak="300 V/cm") == pytest.approx(0.25, rel=1e-12)


@pytest.mark.parametrize(
    ("law", "message"),
    [
        (f"{SIGMOID}, center: 600 V/cm", "missing parameters width"),
        (f"{SIGMOID}, centre: 600 V/cm, width: 30 V/cm", "did you mean center?"),
        (f"{SIGMOID}, center: 600 V, width: 30 V/cm", "center must have the dimension of"),
        (f"{SIGMOID}, center: 600 V/cm, width: 0 V/cm", "width must be greater than"),
        (f"{SIGMOID}, center: 600 V/cm, width: 3 blorbs", "width"),
        (f"{SIGMOID}, center: 600 V/cm, width: 30 V/cm, field: peak +", "electrical_conductivity"),
        (f"{SIGMOID}, center: 600 V/cm, width: 30 V/cm, value: 1 S/m", "give exactly one of"),
        (
            f"{SIGMOID}, center: 600 V/cm, width: 30 V/cm, temperature_coefficient: 0.02 1/K",
            "give both temperature_coefficient and reference_temperature",
        ),
        (f"{LINEAR}, reversible: 700 V/cm, irreversible: 400 V/cm", "must be above reversible"),
        ("model: electroporation_sigmoidal", "did you mean electroporation_sigmoid"),
    ],
)
def test_problems(tmp_path: Path, law: str, message: str) -> None:
    report = check(tmp_path, law)
    assert not report.ok
    assert message in "\n".join(str(p) for p in report.problems)


def test_it_is_a_law_of_the_electrical_conductivity(tmp_path: Path) -> None:
    law = f"{SIGMOID}, center: 600 V/cm, width: 30 V/cm"
    report = check(tmp_path, law, "thermal_conductivity")
    assert "gives electrical_conductivity, not thermal_conductivity" in str(report.problems[0])
