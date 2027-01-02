"""What the heat transfer says of its data and of its result (ADR 0086), without a mesh."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.physics import SolvedField
from omphys.interfaces.api import validate

FIXED = {"type": "temperature", "boundaries": "left", "temperature": "20 degC"}
CONVECTION = {
    "type": "convection",
    "boundaries": "right",
    "heat_transfer_coefficient": "10 W/(m^2*K)",
    "external_temperature": "120 degC",
}
STEADY = {"type": "stationary"}
IN_TIME = {"type": "transient", "span": {"end": "1 s", "step": "1 s"}}
LOW, HIGH = 293.15, 393.15  # K, of FIXED and CONVECTION


class NoMeasures:
    """Measures that no rule of the heat transfer asks for."""


def _report(
    tmp_path: Path,
    *conditions: dict[str, Any],
    sources: tuple[dict[str, Any], ...] = (),
    step: dict[str, Any] = STEADY,
    antiperiodic: bool = False,
    **physics: Any,
) -> Any:
    data = {
        "schema_version": 2,
        "name": "wall",
        "geometry": {
            "space": "1d",
            "regions": ["wall"],
            "boundaries": ["left", "right"],
        },
        "materials": {
            "m": {
                "regions": "wall",
                "properties": {
                    "thermal_conductivity": "1 W/(m*K)",
                    "density": "1 kg/m^3",
                    "heat_capacity": "1 J/(kg*K)",
                },
            }
        },
        "physics": {
            "heat": {
                "type": "heat_transfer",
                "boundary_conditions": list(conditions),
                "sources": [{"regions": "wall", **s} for s in sources],
                **physics,
            }
        },
        "studies": {"main": {"steps": [step]}},
    }
    if antiperiodic:
        sides = {"source": "left", "target": "right", "translation": ["1 m"]}
        data["constraints"] = {"flip": {"type": "periodic", "antiperiodic": True, **sides}}
    path = tmp_path / "model.yaml"
    path.write_text(json.dumps(data), encoding="utf-8")
    report = validate(path)
    assert report.ok, report.problems
    return report


def _said(report: Any, low: float, high: float, start: tuple[float, float] | None = None) -> str:
    model = report.model
    setup = model.physics[0]
    solved = SolvedField("temperature", low, high, high - low, start or (low, high), NoMeasures())  # type: ignore[arg-type]
    step = model.studies[0].steps[0]
    return " | ".join(
        text for rule in setup.interface.result_rules for text in rule(model, setup, step, solved)
    )


def test_temperatures_given_below_zero(tmp_path: Path) -> None:
    cold = {"type": "temperature", "boundaries": "left", "temperature": "-300 degC"}
    table = {"table": {"time": ["0 s", "9 s"], "value": ["20 degC", "-1 K"]}}
    report = _report(
        tmp_path,
        cold,
        {**CONVECTION, "external_temperature": table},
        initial={"temperature": "-5 K"},
        step=IN_TIME,
    )
    places = [w.location[2:] for w in report.warnings]
    assert places == [
        ("boundary_conditions", 0, "temperature"),
        ("boundary_conditions", 1, "external_temperature"),
        ("initial", "temperature"),
    ]
    assert "-26.85 K is below absolute zero (0 K, -273.15 degC)" in report.warnings[0].message


@pytest.mark.parametrize("value", ["-273.15 degC", "0 K", "-40 degC", {"expression": "20[degC]"}])
def test_temperatures_that_exist(tmp_path: Path, value: Any) -> None:
    assert _report(tmp_path, {**FIXED, "temperature": value}).warnings == ()


def test_a_result_below_zero(tmp_path: Path) -> None:
    flux = {"type": "heat_flux", "boundaries": "right", "heat_flux": "-1 MW/m^2"}
    report = _report(tmp_path, FIXED, flux)
    assert "goes down to -700 K, below absolute zero" in _said(report, -700.0, LOW)
    assert _said(report, 5.0, LOW) == ""
    assert _said(report, -1e-10, 300.0) == ""  # the round-off of a body at 0 K


def test_a_difference_of_temperature_has_no_absolute_zero(tmp_path: Path) -> None:
    source = {"type": "heat_source", "power_density": "1 W/m^3"}
    report = _report(tmp_path, sources=(source,), antiperiodic=True)
    assert _said(report, -5.0, 5.0) == ""


def test_a_field_out_of_its_data(tmp_path: Path) -> None:
    report = _report(tmp_path, FIXED, CONVECTION)
    assert "out of its data (293.15 to 393.15 K)" in _said(report, LOW - 6, HIGH)
    assert "out of its data" in _said(report, LOW, HIGH + 6)
    assert _said(report, LOW - 4, HIGH + 4) == ""  # 5 % of the range


def test_the_start_is_part_of_the_data(tmp_path: Path) -> None:
    initial = {"temperature": "300 degC"}
    report = _report(tmp_path, FIXED, CONVECTION, step=IN_TIME, initial=initial)
    assert _said(report, LOW, 573.15, (LOW, 573.15)) == ""
    assert "293.15 to 573.15 K" in _said(report, LOW - 30, 573.15, (LOW, 573.15))


@pytest.mark.parametrize(
    ("conditions", "sources"),
    [
        ([{"type": "heat_flux", "boundaries": "right", "heat_flux": "1 W/m^2"}], []),
        ([{**CONVECTION, "external_temperature": {"expression": "20[degC] + 1[K/m]*x"}}], []),
        ([CONVECTION], [{"type": "heat_source", "power_density": "1 W/m^3"}]),
    ],
)
def test_nothing_is_said_where_the_range_is_not_known(
    tmp_path: Path, conditions: list[dict[str, Any]], sources: list[dict[str, Any]]
) -> None:
    report = _report(tmp_path, FIXED, *conditions, sources=tuple(sources))
    assert _said(report, 100.0, 9e3) == ""


def test_what_adds_nothing_keeps_the_range(tmp_path: Path) -> None:
    """A source of zero and a flow that carries the heat: the rule still speaks."""
    sources = (
        {"type": "heat_source", "power_density": "0 W/m^3"},
        {"type": "advection", "velocity_x": "1 m/s"},
    )
    report = _report(tmp_path, FIXED, CONVECTION, sources=sources)
    assert "out of its data" in _said(report, 100.0, HIGH)


def test_one_temperature_everywhere(tmp_path: Path) -> None:
    report = _report(tmp_path, FIXED)
    assert _said(report, LOW - 1e-9, LOW + 1e-9) == ""
