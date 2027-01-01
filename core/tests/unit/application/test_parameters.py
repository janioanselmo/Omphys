"""Model parameters resolved in the document, and validation with them (ADR 0031)."""

from __future__ import annotations

import math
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
        "schema_version": 2,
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
schema_version: 2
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
        ("$(w*57.3)", "57300.0 1/s", True),  # degrees per second, no cycles
        ("$((w - 2*pi*f)/(2*pi))", "109.15494309189533 1/s", False),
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


def _resolved(text: str, place: str = "value", **parameters: object) -> object:
    data = {"parameters": parameters, "place": {place: text}}
    found = resolve_parameters(data)
    assert not found.problems, found.problems
    return found.data["place"][place]


@pytest.mark.parametrize("angle", ["30 deg", f"{math.pi / 6!r} rad", f"{1 / 12!r} turn"])
def test_a_calculation_takes_an_angle_in_any_unit(angle: str) -> None:
    for text, radians in (
        ("$(a)", math.pi / 6),
        ("$(2*a)", math.pi / 3),
        ("$(a + 30[deg])", math.pi / 3),
        ("$(pi/2 - a)", math.pi / 3),
        ("$(max(a, 45[deg]))", math.pi / 4),
    ):
        value = Quantity.parse(str(_resolved(text, a=angle)))
        assert value.si_unit == "rad" and value.si_value == pytest.approx(radians)
    for text, number in (
        ("$(sin(a))", 0.5),
        ("$(sin(a + 0))", 0.5),
        ("$(cos(2*a))", 0.5),
        ("$(a/(1[deg]))", 30),
        ("$(a/360[deg])", 1 / 12),
        ("$(1 - a^2/2)", 1 - (math.pi / 6) ** 2 / 2),
    ):
        assert _resolved(text, a=angle) == pytest.approx(number)
    assert _resolved("$(arm*a)", a=angle, arm="6 m") == f"{math.pi!r} m"


def test_an_expression_takes_an_angle() -> None:
    text = _resolved("sin(a + x/L)", "expression", a="30 deg", L="2 m")
    assert text == "sin((0.5235987755982988[rad]) + x/(2.0[m]))"


@pytest.mark.parametrize(
    ("unit", "number"),
    [("%", 0.04), ("ppm", 4e-6), ("count", 4), ("dimensionless", 4), ("m/m", 4), ("mm/m", 0.004)],
)
def test_a_calculation_takes_any_unit_without_dimension(unit: str, number: float) -> None:
    assert _resolved("$(2*n)", n=f"2 {unit}") == pytest.approx(number)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("$(a + 30)", "write the unit"),
        ("$(45[deg] - 30)", "write the unit"),
        ("$(a - n)", "write the unit"),
        ("$(min(a, 45))", "write the unit"),
        ("$(if(a < 30, 1, 2))", "write the unit"),
        ("$(sin(a*pi/180))", "needs no conversion"),
        ("$(a*180/pi)", "needs no conversion"),
        ("$(a/57.3)", "needs no conversion"),
        ("$(2*pi*arm*a/360)", "needs no conversion"),
    ],
)
def test_an_angle_is_no_number_of_degrees(text: str, message: str) -> None:
    parameters = {"a": "30 deg", "n": 30, "arm": "2 m"}
    places = [{"value": text}]
    if "45[deg]" not in text:  # an expression was always free to add numbers of its own
        places.append({"expression": text[2:-1]})
    for place in places:
        (problem,) = resolve_parameters({"parameters": parameters, "place": place}).problems
        assert message in problem.message


def test_a_number_made_with_an_angular_frequency_stays_a_number() -> None:
    values = {"w": "10 rad/s", "L": "2 m", "v": "4 m/s", "T": "3 s"}
    assert _resolved("$(w*L/v)", **values) == 5
    assert _resolved("$(1 + w*T)", **values) == 31


def test_an_angle_over_a_time_is_no_frequency() -> None:
    parameters = {"a": "90 deg", "T": "1 s"}
    for text, angular in (("$(a/T)", True), ("$((pi/2 - a/2)/T)", True), ("$(a/(2*pi)/T)", False)):
        found = resolve_parameters({"parameters": parameters, "place": {"value": text}})
        assert not found.problems and bool(found.angular) is angular


def test_an_angle_is_swept_in_any_unit() -> None:
    data = {
        "parameters": {"a": "30 deg", "b": "$(2*a)"},
        "sweep": {"parameters": {"b": ["10 deg", "0.5 rad", "$(a/2)"]}},
    }
    found = resolve_parameters(data)
    assert not found.problems and found.sweep is not None
    values = [v.si_value for v in found.sweep.axes[0].values]
    assert values == pytest.approx([math.radians(10), 0.5, math.radians(15)])
    data["sweep"] = {"parameters": {"b": [10, 20]}}
    assert resolve_parameters(data).problems  # degrees or radians?


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("$(40[deg])", f"{math.radians(40)!r} rad"),
        ("$(2*a)", f"{math.radians(60)!r} rad"),
        ("$(2*20)", 40),
        ("$n", 40),
        ("$(180/pi*atan2(1, 1))", 45),
        ("$(pi/4)", None),
        ("$(atan2(1, 1))", None),
        ("$quarter", None),
    ],
)
def test_radians_do_not_pass_for_degrees(text: str, kept: object) -> None:
    data = {
        "parameters": {"a": "30 deg", "n": 40, "quarter": "$(pi/4)"},
        "geometry": {"source": {"feature_angle": text}},
    }
    found = resolve_parameters(data)
    if kept is None:
        (problem,) = found.problems
        assert "in radians" in problem.message
        assert problem.location == ("geometry", "source", "feature_angle")
    else:
        value = found.data["geometry"]["source"]["feature_angle"]
        assert not found.problems and value == (
            pytest.approx(kept) if isinstance(kept, int) else kept
        )
