"""Model parameters resolved in the document, and validation with them (ADR 0031)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys.application.dto.parameters import resolve_parameters
from omphys.application.use_cases.validate_model import validate_model
from omphys.domain.shared import Quantity
from omphys.domain.sweep import Combination
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader
from omphys.infrastructure.material_db.yaml_library import YamlMaterialLibrary
from omphys.infrastructure.plugins.physics_catalog import EntryPointPhysicsCatalog


def q(text: str) -> Quantity:
    return Quantity.parse(text)


def doc(**extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "schema_version": 1,
        "name": "m",
        "parameters": {"k": "15 W/(m*K)", "L": "10 cm", "h": "$(L/10)", "n": 11},
    }
    base.update(extra)
    return base


def messages(resolution: Any) -> list[str]:
    return [p.message for p in resolution.problems]


def test_references_are_replaced_everywhere() -> None:
    data = doc(
        geometry={"source": {"size": ["$L", "$(2*L)", "5 cm"]}},
        mesh={"max_size": "$h"},
        materials={"m": {"properties": {"thermal_conductivity": " $k "}}},
        probes={"line": {"line": {"points": "$n"}}},
    )
    resolution = resolve_parameters(data)
    assert not resolution.problems
    out = resolution.data
    assert out["geometry"]["source"]["size"] == ["0.1 m", "0.2 m", "5 cm"]
    assert out["mesh"]["max_size"] == "0.01 m"
    assert out["materials"]["m"]["properties"]["thermal_conductivity"] == "15.0 W/(m*K)"
    assert out["probes"]["line"]["line"]["points"] == 11
    assert out["parameters"] == {
        "k": "15.0 W/(m*K)",
        "L": "0.1 m",
        "h": "0.01 m",
        "n": 11,
    }
    assert data["mesh"]["max_size"] == "$h"  # the input is not changed
    assert resolution.values["h"] == q("1 cm")


def test_expressions_get_the_values() -> None:
    data = doc(
        physics={
            "p": {
                "boundary_conditions": [
                    {
                        "type": "temperature",
                        "temperature": {"expression": "300[K] + k*x/L*1[K*m/W]"},
                    }
                ]
            }
        },
        verification={"solution": "sin(pi*x/L)*1[K]"},
    )
    out = resolve_parameters(data).data
    condition = out["physics"]["p"]["boundary_conditions"][0]
    assert condition["temperature"]["expression"] == (
        "300[K] + (15.0[W/(m*K)])*x/(0.1[m])*1[K*m/W]"
    )
    assert out["verification"]["solution"] == "sin(pi*x/(0.1[m]))*1[K]"


def test_overrides_change_derived_parameters() -> None:
    resolution = resolve_parameters(doc(mesh={"max_size": "$h"}), {"L": q("50 cm")})
    assert resolution.data["mesh"]["max_size"] == "0.05 m"
    assert {p.name: p.value for p in resolution.declared}["h"] == q("1 cm")
    resolution = resolve_parameters(doc(mesh={"max_size": "$h"}), {"h": q("3 mm")})
    assert resolution.data["mesh"]["max_size"] == "0.003 m"


@pytest.mark.parametrize(
    ("data", "overrides", "expected"),
    [
        (doc(mesh={"max_size": "$M"}), {}, "unknown parameter 'M'; parameters: k, L, h, n"),
        (doc(mesh={"max_size": "$L m"}), {}, "a parameter is written $name or $(expression)"),
        (doc(), {"M": q("1 m")}, "no parameter 'M' to set"),
        (doc(), {"L": q("1 s")}, "parameter L is declared in m, but is given a value in s"),
        (doc(parameters={"x": "1 m"}), {}, "cannot name a parameter"),
        (doc(parameters={"a": "$(b)"}), {}, "unknown parameter 'b'"),
        (doc(parameters="5 m"), {}, "parameters must be a mapping"),
        (doc(parameters={"a": "5 bogons"}), {}, "unknown unit"),
    ],
)
def test_problems(data: dict[str, Any], overrides: dict[str, Quantity], expected: str) -> None:
    resolution = resolve_parameters(data, overrides)
    assert any(expected in m for m in messages(resolution)), messages(resolution)
    assert resolution.data is data


def test_a_broken_parameter_is_reported_once() -> None:
    data = doc(parameters={"a": "$(b)", "c": "$(2*a)", "d": "$a"})
    assert messages(resolve_parameters(data)) == ["unknown parameter 'b'; parameters: none"]


def test_expression_problems_are_located() -> None:
    data = doc(physics={"p": {"sources": [{"q": {"expression": "1 $ 2"}}]}})
    resolution = resolve_parameters(data)
    (problem,) = resolution.problems
    assert problem.location == ("physics", "p", "sources", 0, "q", "expression")


def test_without_parameters_expressions_are_kept() -> None:
    data = {"physics": {"p": {"initial": {"T": {"expression": "1 $ 2"}}}}}
    assert resolve_parameters(data).data == data


# --------------------------------------------------------------------------- sweep block


def test_sweep_lists_and_ranges() -> None:
    sweep = resolve_parameters(
        doc(
            sweep={
                "parameters": {
                    "k": ["10 W/(m*K)", "$k", "$(2*k)"],
                    "L": {"start": "5 cm", "stop": "20 cm", "num": 4},
                    "n": {"start": 1, "stop": 3, "step": 1},
                },
                "results": "probe.*",
            }
        )
    ).sweep
    assert sweep is not None
    assert sweep.combination is Combination.PRODUCT
    assert [v.si_value for v in sweep.axes[0].values] == [10, 15, 30]
    assert len(sweep.axes[1].values) == 4
    assert [v.si_value for v in sweep.axes[2].values] == [1, 2, 3]
    assert sweep.results == ("probe.*",)
    assert sweep.size == 36


def test_sweep_temperature_step_is_a_difference() -> None:
    data = doc(
        parameters={"T0": "20 degC"},
        sweep={"parameters": {"T0": {"start": "20 degC", "stop": "30 degC", "step": "5 degC"}}},
    )
    sweep = resolve_parameters(data).sweep
    assert sweep is not None
    assert [v.si_value for v in sweep.axes[0].values] == pytest.approx([293.15, 298.15, 303.15])


@pytest.mark.parametrize(
    ("block", "expected", "location"),
    [
        ({"parameters": {"M": ["1 m"]}}, "no such parameter", ("sweep",)),
        ({"parameters": {"L": ["1 s"]}}, "declared in m", ("sweep",)),
        (
            {"parameters": {"L": ["1 m", "1 s"]}},
            "different dimensions",
            ("sweep", "parameters", "L"),
        ),
        (
            {"parameters": {"L": {"start": "1 m", "stop": "2 m"}}},
            "give either 'num' or 'step'",
            ("sweep", "parameters", "L"),
        ),
        (
            {"parameters": {"L": {"start": "1 m", "stop": "2 m", "step": "1 m", "scale": "log"}}},
            "log scale takes 'num'",
            ("sweep", "parameters", "L"),
        ),
        (
            {"parameters": {"L": ["1 m"], "k": ["1 W/(m*K)", "2 W/(m*K)"]}, "combine": "zip"},
            "same number of values",
            ("sweep",),
        ),
        ({"parameters": {}}, "at least 1 item", ("sweep", "parameters")),
        ({"parameters": {"L": ["1 m"]}, "mode": "zip"}, "Extra inputs", ("sweep", "mode")),
    ],
)
def test_sweep_problems(block: dict[str, Any], expected: str, location: tuple[Any, ...]) -> None:
    resolution = resolve_parameters(doc(sweep=block))
    assert any(expected in m for m in messages(resolution)), messages(resolution)
    assert any(p.location[: len(location)] == location for p in resolution.problems)


# --------------------------------------------------------------------------- validation


MODEL = """\
schema_version: 1
name: bar
parameters:
  k: 16 W/(m*K)
  L: 1 m
  T_hot: 100 degC
sweep:
  parameters:
    k: [10 W/(m*K), 20 W/(m*K)]
    L: {start: 1 m, stop: 2 m, num: 3}
geometry:
  space: 1d
  regions: [rod]
  boundaries: [left, right]
  source: {primitive: interval, size: [$L], sides: {left: xmin, right: xmax}}
mesh: {max_size: $(L/20)}
materials:
  steel: {regions: rod, properties: {thermal_conductivity: $k}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left], temperature: {expression: "T_hot + 1[K/m]*x"}}
      - {type: temperature, boundaries: [right], temperature: 0 degC}
studies:
  main: {steps: [{type: stationary}]}
"""


def validate(path: Path, overrides: dict[str, Quantity] | None = None) -> Any:
    return validate_model(
        path,
        YamlDocumentReader(),
        EntryPointPhysicsCatalog(),
        YamlMaterialLibrary({}),
        overrides=overrides,
    )


def test_validation_reports_parameters_and_sweep(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    path.write_text(MODEL, encoding="utf-8")
    report = validate(path)
    assert report.ok, report.problems
    assert [p.name for p in report.parameters] == ["k", "L", "T_hot"]
    assert report.sweep is not None
    assert report.sweep.size == 6
    assert report.document.mesh.max_size == "0.05 m"
    assert report.source["mesh"]["max_size"] == "$(L/20)"
    report = validate(path, {"L": q("4 m")})
    assert report.ok
    assert report.document.mesh.max_size == "0.2 m"
    assert report.document.geometry.source["size"] == ["4.0 m"]


def test_validation_locates_parameter_problems(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    path.write_text(MODEL.replace("$(L/20)", "$(L/M)"), encoding="utf-8")
    report = validate(path)
    assert not report.ok
    (problem,) = report.problems
    assert problem.line == 16
    assert problem.location == ("mesh", "max_size")
    assert "unknown parameter 'M'" in problem.message


def test_a_parameter_cannot_hide_a_field(tmp_path: Path) -> None:
    path = tmp_path / "bar.yaml"
    path.write_text(
        MODEL.replace("  T_hot: 100 degC", "  temperature: 100 degC").replace(
            "T_hot + ", "temperature + "
        ),
        encoding="utf-8",
    )
    report = validate(path)
    assert any("name of a field" in p.message for p in report.problems)
    assert any(p.line == 6 for p in report.problems)


@pytest.mark.parametrize(
    ("text", "value", "angular"),
    [
        ("$(2*w)", "2000.0 1/s", True),
        ("$(w + 1[1/s])", "1001.0 1/s", True),
        ("$(sqrt(w^2))", "1000.0 1/s", True),
        ("$(1[rad]/(2[s]))", "0.5 1/s", True),
        ("$(w/(2*pi))", "159.15494309189535 1/s", False),
        ("$(2*pi*f)", "314.1592653589793 1/s", False),  # in rad/s, and typed without it
        ("$(w*arm)", "500.0 m/s", False),
        ("$(w^2*arm)", "500000.0 m/s**2", False),
        ("$(torque*1[rad])", "3.0 J", False),
        ("$(torque*w)", "3000.0 W", False),
        ("$(f*sin(1[rad]))", "42.073549240394826 1/s", False),
        ("$(w*arm/(1[m]))", "500.0 1/s", True),
    ],
)
def test_an_angle_over_a_time_is_remembered_and_its_value_stays(
    text: str, value: str, angular: bool
) -> None:
    parameters = {"w": "1000 rad/s", "f": "50 Hz", "arm": "50 cm"}
    data = {"parameters": {**parameters, "torque": "3 N*m"}, "place": {"value": text}}
    found = resolve_parameters(data)
    assert found.problems == () and found.data["place"]["value"] == value
    assert list(found.angular) == ([("place", "value")] if angular else [])


def test_the_text_of_an_expression_is_no_reference() -> None:
    for text in ("$(x)", "$gone"):
        found = resolve_parameters({"place": {"expression": text}})
        assert found.problems == () and found.angular == {}
