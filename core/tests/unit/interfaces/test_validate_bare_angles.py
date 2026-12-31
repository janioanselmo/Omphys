"""An angle without a unit is read in radians: ``omphys validate`` says so where it looks wrong."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.physics import Rotation
from omphys.interfaces.api import validate


def _model(space: str = "2d", **orientation: Any) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "name": "ply",
        "geometry": {"space": space, "regions": ["a"], "boundaries": ["hot", "low", "high"]},
        "materials": {
            "ply": {
                "regions": "a",
                "orientation": orientation,
                "properties": {
                    "thermal_conductivity": {
                        "principal": ["5 W/(m*K)", *["1 W/(m*K)"] * (space == "3d"), "1 W/(m*K)"]
                    }
                },
            }
        },
        "physics": {
            "heat": {
                "type": "heat_transfer",
                "boundary_conditions": [
                    {"type": "temperature", "boundaries": "hot", "temperature": "100 degC"}
                ],
            }
        },
        "studies": {"main": {"steps": [{"type": "stationary"}]}},
    }


def _report(tmp_path: Path, data: dict[str, Any]) -> Any:
    path = tmp_path / "model.yaml"
    path.write_text(json.dumps(data), encoding="utf-8")
    report = validate(path)
    assert report.ok, report.problems
    return report


@pytest.mark.parametrize(
    ("angle", "read"),
    [
        (45, "2578.31 deg"),
        ("45", "2578.31 deg"),
        (-30, "-1718.87 deg"),
        (22.5, "1289.16 deg"),
        (5, "286.479 deg"),
    ],
)
def test_a_number_that_looks_like_degrees(tmp_path: Path, angle: Any, read: str) -> None:
    [warning] = _report(tmp_path, _model(angle=angle)).warnings
    assert warning.location == ("materials", "ply", "orientation", "angle")
    assert f"has no unit and is read as {float(angle):g} rad ({read})" in warning.message
    assert f"write {float(angle):g} deg" in warning.message


@pytest.mark.parametrize(
    "angle",
    [
        "45 deg",
        "45 rad",
        0,
        "0",
        0.7854,
        1.5708,
        -0.5,
        "pi/4",
        {"expression": "pi/4"},
        {"expression": "atan2(y, x)"},
    ],
)
def test_an_angle_that_says_what_it_is(tmp_path: Path, angle: Any) -> None:
    assert _report(tmp_path, _model(angle=angle)).warnings == ()


def test_the_value_stays_the_same(tmp_path: Path) -> None:
    """The warning changes nothing: 45 is still 45 rad."""
    [entry] = _report(tmp_path, _model(angle=45)).model.materials
    [prop] = entry.material.properties
    assert prop.model.orientation.angle.si_value == 45


def test_the_three_angles_and_a_property_of_its_own(tmp_path: Path) -> None:
    data = _model("3d", angles=["10 deg", 20, 30])
    places = [w.location[-2:] for w in _report(tmp_path, data).warnings]
    assert places == [("angles", 1), ("angles", 2)]
    data = _model(angle="45 deg")
    entry = data["materials"]["ply"]["properties"]["thermal_conductivity"]
    entry["orientation"] = {"angle": 90}
    [warning] = _report(tmp_path, data).warnings
    assert warning.location[2:] == (
        "properties",
        "thermal_conductivity",
        "orientation",
        "angle",
    )


@pytest.mark.parametrize(("angle", "count"), [(30, 1), ("30 deg", 0), (0.5236, 0)])
def test_the_rotation_of_periodic_sides(tmp_path: Path, angle: Any, count: int) -> None:
    data = _model(angle="45 deg")
    data["constraints"] = {
        "sector": {
            "type": "periodic",
            "source": "low",
            "target": "high",
            "rotation": {"angle": angle, "center": ["0 m", "0 m"]},
        }
    }
    report = _report(tmp_path, data)
    found = [w for w in report.warnings if "has no unit" in w.message]
    assert len(found) == count
    assert all(w.location == ("constraints", "sector", "rotation", "angle") for w in found)
    assert isinstance(report.model.constraints[0].transform, Rotation)
