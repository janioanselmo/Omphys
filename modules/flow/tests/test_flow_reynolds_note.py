"""What the flow says of its result (ADR 0086): the Reynolds number and the mesh, without one."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.physics import CoarseCells, SolvedField
from omphys.interfaces.api import validate

GRAVITY = {"type": "gravity", "acceleration_z": "-9.81 m/s^2"}
WATER = {"density": "1000 kg/m^3", "dynamic_viscosity": "1 mPa*s"}


class Pipe:
    """A pipe of 10 mm x 100 mm, with its flow at a mean speed."""

    def __init__(self, speed: float, share: float, back: float) -> None:
        self.speed = speed
        self.back = back
        self.share = share

    def area(self, boundary: str | None = None) -> float:
        areas = {"in": 7.854e-5, "out": 7.854e-5, "side": 3.1416e-3}
        return sum(areas.values()) if boundary is None else areas[boundary]

    def volume(self) -> float:
        return 7.854e-6

    def mean_magnitude(self) -> float:
        return self.speed

    def coarse_cells(self, diffusivity: float, limit: float) -> CoarseCells | None:
        assert limit == 1.25
        assert diffusivity >= 1e-6 * (1 - 1e-12)  # of the water, in m^2/s, or of its coldest
        return CoarseCells(self.share, "pipe", (0.05, 0.001, 0.0), 0.004) if self.share else None

    def crossing(self, boundary: str) -> tuple[float, float]:
        assert boundary == "out"
        return self.back, 1.0


def _said(
    tmp_path: Path,
    speed: float,
    side: str = "wall",
    name: str = "velocity",
    heated: bool = False,
    share: float = 0.0,
    back: float = 0.0,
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
    pipe = Pipe(speed, share, back)
    solved = SolvedField(name, 0.0, 2 * speed, 2 * speed, (0.0, 0.0), pipe)  # type: ignore[arg-type]
    said = [
        text
        for rule in setup.interface.result_rules
        for text in rule(model, setup, model.studies[0].steps[0], solved)
    ]
    return " | ".join(said)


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


def test_cells_too_large_for_the_flow(tmp_path: Path) -> None:
    said = _said(tmp_path, 0.1, share=0.42)
    assert "the mesh is too coarse for this flow in 42 % of its volume" in said
    assert "in region pipe (cells of 0.004 m, one of them at (0.05, 0.001, 0) m)" in said
    assert "mesh.refinements" in said and "mesh.max_size" in said
    assert "in 100 % of" in _said(tmp_path, 0.1, share=1.0)


@pytest.mark.parametrize(
    "how",
    [
        {"share": 0.09},  # the corner of a lid or the edge of an inlet
        {"share": 0.9, "options": {"inertia": "false"}},
        {"share": 0.9, "name": "pressure"},
    ],
)
def test_a_mesh_to_say_nothing_of(tmp_path: Path, how: dict[str, Any]) -> None:
    assert _said(tmp_path, 0.1, **how) == ""


def test_fluid_that_comes_back_in_through_the_outlet(tmp_path: Path) -> None:
    said = _said(tmp_path, 0.1, back=0.047)
    assert "fluid comes back in through out, 4.7 % of what leaves there" in said
    assert "further downstream" in said


@pytest.mark.parametrize(
    "how",
    [
        {"back": 0.009},
        {"back": 1.2},  # an inlet given by its pressure
        {"back": 0.99},  # the two open ends of a channel
        {"back": 0.1, "sources": [GRAVITY]},
        {"back": 0.1, "options": {"inertia": "false"}},
        {"back": 0.1, "name": "pressure"},
    ],
)
def test_an_outlet_to_say_nothing_of(tmp_path: Path, how: dict[str, Any]) -> None:
    assert _said(tmp_path, 0.1, **how) == ""
