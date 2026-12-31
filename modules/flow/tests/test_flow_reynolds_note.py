"""The Reynolds number that a solved flow is compared with (ADR 0086), without a mesh."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.physics import SolvedField
from omphys.interfaces.api import validate

WATER = {"density": "1000 kg/m^3", "dynamic_viscosity": "1 mPa*s"}


class Pipe:
    """A pipe of 10 mm x 100 mm, with its flow at a mean speed."""

    def __init__(self, speed: float) -> None:
        self.speed = speed

    def area(self, boundary: str | None = None) -> float:
        areas = {"in": 7.854e-5, "out": 7.854e-5, "side": 3.1416e-3}
        return sum(areas.values()) if boundary is None else areas[boundary]

    def volume(self) -> float:
        return 7.854e-6

    def mean_magnitude(self) -> float:
        return self.speed


def _said(
    tmp_path: Path,
    speed: float,
    side: str = "wall",
    name: str = "velocity",
    heated: bool = False,
    **how: Any,
) -> str:
    data: dict[str, Any] = {
        "schema_version": 1,
        "name": "pipe",
        "geometry": {"space": "3d", "regions": ["pipe"], "boundaries": ["in", "out", "side"]},
        "materials": {"m": {"regions": "pipe", "properties": dict(how.pop("water", WATER))}},
        "physics": {
            "flow": {
                "type": "laminar_flow",
                "boundary_conditions": [
                    {"type": "inlet_velocity", "boundaries": "in", "normal_velocity": "1 m/s"},
                    {"type": "outlet", "boundaries": "out"},
                    {"type": side, "boundaries": "side"},
                ],
                **how,
            }
        },
        "studies": {"main": {"steps": [{"type": "stationary"}]}},
    }
    if heated:
        data["physics"]["heat"] = {
            "type": "heat_transfer",
            "boundary_conditions": [
                {"type": "temperature", "boundaries": "in", "temperature": "20 degC"}
            ],
        }
        data["materials"]["m"]["properties"]["thermal_conductivity"] = "0.6 W/(m*K)"
    path = tmp_path / "model.yaml"
    path.write_text(json.dumps(data), encoding="utf-8")
    report = validate(path)
    assert report.ok and report.model is not None, report.problems
    model = report.model
    setup = model.physics_setup("flow")
    solved = SolvedField(name, 0.0, 2 * speed, 2 * speed, (0.0, 0.0), Pipe(speed))  # type: ignore[arg-type]
    [rule] = setup.interface.result_rules
    return " | ".join(rule(model, setup, model.studies[0].steps[0], solved))


def test_past_the_laminar_regime(tmp_path: Path) -> None:
    said = _said(tmp_path, 0.24)
    assert (
        "the Reynolds number is 2.4e+03 (mean speed 0.24 m/s, hydraulic diameter 0.01 m)" in said
    )
    assert "above 2300" in said and "no turbulence model" in said


@pytest.mark.parametrize(
    ("speed", "how"),
    [
        (0.22, {}),
        (9.0, {"side": "slip"}),  # not a duct
        (9.0, {"options": {"inertia": "false"}}),
        (9.0, {"name": "pressure"}),
    ],
)
def test_nothing_to_say(tmp_path: Path, speed: float, how: dict[str, Any]) -> None:
    assert _said(tmp_path, speed, **how) == ""


def test_a_viscosity_that_varies(tmp_path: Path) -> None:
    """The highest value of a table counts; an expression has no known range."""
    table = {"table": {"temperature": ["0 degC", "90 degC"], "value": ["2 mPa*s", "0.3 mPa*s"]}}
    formula = {"expression": "1e-3[Pa*s]*temperature/300[K]"}
    assert _said(tmp_path, 0.4, water={**WATER, "dynamic_viscosity": table}, heated=True) == ""
    assert "Reynolds" in _said(
        tmp_path, 0.5, water={**WATER, "dynamic_viscosity": table}, heated=True
    )
    assert _said(tmp_path, 9.0, water={**WATER, "dynamic_viscosity": formula}, heated=True) == ""
