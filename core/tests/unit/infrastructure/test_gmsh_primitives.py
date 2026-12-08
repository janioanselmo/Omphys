"""geometry.source checks of the Gmsh primitive mesher (no Gmsh needed: they run before it)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher, parse_source
from omphys.interfaces.api import validate

TEMPLATE = """\
schema_version: 1
name: part
geometry: {{space: {space}, regions: {regions}, boundaries: [hot, cold]}}
{mesh}
materials:
  steel: {{regions: {regions}, properties: {{thermal_conductivity: 16 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [hot], temperature: 100 degC}}
      - {{type: temperature, boundaries: [cold], temperature: 0 degC}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _model(
    tmp_path: Path, space: str = "3d", regions: str = "[body]", mesh: str = ""
) -> SimulationModel:
    path = tmp_path / "model.yaml"
    path.write_text(TEMPLATE.format(space=space, regions=regions, mesh=mesh), encoding="utf-8")
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    return report.model


BOX: dict[str, Any] = {
    "primitive": "box",
    "size": ["10 cm", "10 cm", "1 cm"],
    "sides": {"hot": "zmin", "cold": ["zmax"]},
}


def test_valid_source_accepts_a_single_side_as_text(tmp_path: Path) -> None:
    spec = parse_source(_model(tmp_path), BOX)
    assert spec.primitive == "box"
    assert spec.sides == {"hot": ["zmin"], "cold": ["zmax"]}


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (None, "geometry.source is required"),
        ({**BOX, "primitive": "sphere"}, "geometry.source.primitive"),
        ({**BOX, "colour": "red"}, "geometry.source.colour"),
        ({**BOX, "sides": {"hot": "zmin", "cold": "top"}}, "geometry.source.sides.cold"),
        ({**BOX, "primitive": "rectangle"}, "primitive rectangle does not fit space 3d"),
        ({**BOX, "sides": {"hot": "zmin"}}, "missing: cold; not declared: -"),
        (
            {**BOX, "sides": {"hot": "zmin", "cold": "zmax", "side": "xmin"}},
            "missing: -; not declared: side",
        ),
        ({**BOX, "sides": {"hot": "zmin", "cold": ["zmax", "zmin"]}}, "side zmin is given to"),
    ],
)
def test_invalid_source(tmp_path: Path, source: dict[str, Any] | None, message: str) -> None:
    with pytest.raises(SimulationError, match=message.replace("(", r"\(")):
        parse_source(_model(tmp_path), source)


def test_side_must_exist_on_the_primitive(tmp_path: Path) -> None:
    source = {"primitive": "interval", "size": ["1 m"], "sides": {"hot": "xmin", "cold": "ymax"}}
    with pytest.raises(SimulationError, match="side ymax does not exist on a interval"):
        parse_source(_model(tmp_path, space="1d"), source)


def test_primitive_is_a_single_region(tmp_path: Path) -> None:
    model = _model(tmp_path, regions="[a, b]")
    with pytest.raises(SimulationError, match="single region, but the model declares 2"):
        parse_source(model, BOX)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ({**BOX, "size": ["1 cm", "1 cm"]}, "size needs 3 value"),
        ({**BOX, "size": ["1 cm", "1 cm", "1 s"]}, "geometry.source.size"),
        ({**BOX, "origin": [0, 0]}, "origin needs 3 value"),
    ],
)
def test_mesher_checks_lengths(tmp_path: Path, source: dict[str, Any], message: str) -> None:
    with pytest.raises(SimulationError, match=message):
        GmshPrimitiveMesher().mesh(_model(tmp_path), source, tmp_path)


@pytest.mark.parametrize(
    ("mesh", "message"),
    [
        ("mesh: {cell_shape: hypercube}", "only simplex cells"),
        ("mesh: {geometric_order: 2}", "only geometric_order 1"),
    ],
)
def test_mesher_rejects_unsupported_mesh_settings(tmp_path: Path, mesh: str, message: str) -> None:
    with pytest.raises(SimulationError, match=message):
        GmshPrimitiveMesher().mesh(_model(tmp_path, mesh=mesh), BOX, tmp_path)


def test_axisymmetric_rectangle_must_lie_at_non_negative_radius(tmp_path: Path) -> None:
    model = _model(tmp_path, space="2d_axisymmetric")
    source = {
        "primitive": "rectangle",
        "size": ["1 cm", "5 cm"],
        "sides": {"hot": "xmax", "cold": "ymax"},
    }
    assert parse_source(model, {**source, "origin": ["2 mm", "0 m"]}).primitive == "rectangle"
    with pytest.raises(SimulationError, match=r"must lie at r >= 0 .* r = -0.001 m"):
        parse_source(model, {**source, "origin": ["-1 mm", "0 m"]})


@pytest.mark.parametrize("size", [["-2 cm", "5 cm"], ["0 m", "5 cm"]])
def test_primitive_sizes_must_be_positive(tmp_path: Path, size: list[str]) -> None:
    source = {"primitive": "rectangle", "size": size, "sides": {"hot": "xmax", "cold": "ymax"}}
    with pytest.raises(SimulationError, match="size must be positive"):
        parse_source(_model(tmp_path, space="2d_axisymmetric"), source)
