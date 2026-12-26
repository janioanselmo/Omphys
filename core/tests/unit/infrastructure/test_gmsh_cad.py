"""geometry.source checks of the CAD mesher and the mesher dispatch (no Gmsh needed)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys.application.dto.selectors import BoxSelector
from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.cad import (
    LineSelector,
    PlaneSelector,
    cad_name,
    describe,
    inventory,
    matches,
    parse_cad_source,
)
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.interfaces.api import validate

TEMPLATE = """\
schema_version: 1
name: part
geometry: {{space: {space}, regions: [plate, foam], boundaries: [hot, cold]}}
materials:
  steel: {{regions: [plate, foam], properties: {{thermal_conductivity: 16 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [hot], temperature: 100 degC}}
      - {{type: temperature, boundaries: [cold], temperature: 0 degC}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _model(tmp_path: Path, space: str = "3d") -> SimulationModel:
    path = tmp_path / "model.yaml"
    path.write_text(TEMPLATE.format(space=space), encoding="utf-8")
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    return report.model


@pytest.fixture
def step(tmp_path: Path) -> Path:
    path = tmp_path / "part.step"
    path.write_text("ISO-10303-21;", encoding="utf-8")
    return path


SOURCE: dict[str, Any] = {
    "cad": "part.step",
    "regions": {
        "plate": "Plate",
        "foam": {"box": [["0 m", "0 m", "1 mm"], ["1 m", "1 m", "3 mm"]]},
    },
    "boundaries": {"hot": {"plane": {"z": "0 m"}}, "cold": ["Top", "Lid"]},
}


def test_valid_source_is_parsed(tmp_path: Path, step: Path) -> None:
    cad = parse_cad_source(_model(tmp_path), SOURCE, tmp_path)
    assert cad.path == step
    assert cad.format == "step"
    assert cad.scale == 1.0
    assert cad.spec.regions["plate"] == "Plate"
    assert isinstance(cad.spec.regions["foam"], BoxSelector)
    assert isinstance(cad.spec.boundaries["hot"], PlaneSelector)
    assert cad.spec.boundaries["cold"] == ["Top", "Lid"]


def test_brep_needs_a_unit_and_gets_its_scale(tmp_path: Path) -> None:
    (tmp_path / "part.brep").write_text("DBRep_DrawableShape", encoding="utf-8")
    model = _model(tmp_path)
    with pytest.raises(SimulationError, match="unit is required for BREP"):
        parse_cad_source(model, {"cad": "part.brep"}, tmp_path)
    cad = parse_cad_source(model, {"cad": "part.brep", "unit": "mm"}, tmp_path)
    assert cad.scale == pytest.approx(1e-3)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"cad": "part.obj"}, "unknown CAD format '.obj'"),
        ({"cad": "missing.step"}, "file not found"),
        ({"unit": "mm"}, "only for BREP"),
        ({"regions": {"shell": "Shell"}}, "names undeclared regions: shell"),
        ({"boundaries": {"side": {"plane": {"x": "0 m"}}}}, "names undeclared boundaries: side"),
        (
            {"boundaries": {"hot": {"plane": {"z": "0 m", "x": "1 m"}}}},
            "geometry.source.boundaries",
        ),
        ({"boundaries": {"hot": {"box": [["0 m", "0 m"], ["1 m", "1 m"]]}}}, "three coordinates"),
        ({"regions": {"plate": {"plane": {"z": "0 m"}}}}, "geometry.source.regions.plate"),
        ({"colour": "red"}, "geometry.source.colour"),
    ],
)
def test_invalid_sources(change: dict[str, Any], message: str, tmp_path: Path, step: Path) -> None:
    with pytest.raises(SimulationError, match=message):
        parse_cad_source(_model(tmp_path), {**SOURCE, **change}, tmp_path)


def test_cad_geometry_is_not_1d(tmp_path: Path, step: Path) -> None:
    with pytest.raises(SimulationError, match="needs space 3d, 2d or 2d_axisymmetric, not 1d"):
        parse_cad_source(_model(tmp_path, "1d"), SOURCE, tmp_path)


SOURCE_2D: dict[str, Any] = {
    "cad": "part.step",
    "regions": {"plate": "Plate", "foam": {"box": [["0 m", "1 mm"], ["1 m", "3 mm"]]}},
    "boundaries": {
        "hot": {"line": {"x": "0 m"}},
        "cold": {"box": [["0 m", "0 m"], ["1 m", "0 m"]]},
    },
}


@pytest.mark.parametrize(("space", "axis"), [("2d", "x"), ("2d", "y"), ("2d_axisymmetric", "r")])
def test_2d_sources_take_lines_and_flat_boxes(
    space: str, axis: str, tmp_path: Path, step: Path
) -> None:
    source = {**SOURCE_2D, "boundaries": {"hot": {"line": {axis: "0 m"}}}}
    cad = parse_cad_source(_model(tmp_path, space), source, tmp_path)
    assert cad.dim == 2
    assert isinstance(cad.spec.boundaries["hot"], LineSelector)
    assert isinstance(cad.spec.regions["foam"], BoxSelector)


@pytest.mark.parametrize(
    ("space", "boundary", "message"),
    [
        ("2d", {"plane": {"z": "0 m"}}, r"boundaries.hot: plane selects faces of 3d models"),
        ("2d", {"line": {"r": "0 m"}}, r"line in 2d is x or y, not r"),
        ("2d_axisymmetric", {"line": {"x": "0 m"}}, r"line in 2d_axisymmetric is r or z, not x"),
        ("2d", {"box": [["0 m", "0 m", "0 m"], ["1 m", "1 m", "0 m"]]}, "two coordinates in 2d"),
        ("3d", {"line": {"x": "0 m"}}, "line selects edges of 2d models"),
        ("3d", {"box": [["0 m", "0 m", "0 m"], ["1 m", "1 m"]]}, "geometry.source.boundaries"),
    ],
)
def test_selectors_must_fit_the_space(
    space: str, boundary: dict[str, Any], message: str, tmp_path: Path, step: Path
) -> None:
    source = {**(SOURCE if space == "3d" else SOURCE_2D), "boundaries": {"hot": boundary}}
    with pytest.raises(SimulationError, match=message):
        parse_cad_source(_model(tmp_path, space), source, tmp_path)


def test_names_match_the_last_part_of_the_label_or_the_whole_label() -> None:
    label = "Shapes/Assembly/1/Plate"
    assert cad_name(label) == "Plate"
    assert cad_name("Plate") == "Plate"
    assert matches(label, ["Plate"])
    assert matches(label, [label])
    assert not matches(label, ["Assembly"])
    assert not matches("", ["Plate"])


def test_selectors_are_described_for_the_report() -> None:
    assert describe("Plate") == "Plate"
    assert describe(["A", "B"]) == ["A", "B"]
    assert describe(PlaneSelector(plane={"z": "0 m"})) == {"plane": {"z": "0 m"}}


def test_inventory_checks_the_file_before_gmsh(tmp_path: Path) -> None:
    with pytest.raises(SimulationError, match="unknown CAD format"):
        inventory(tmp_path / "part.obj")
    with pytest.raises(SimulationError, match="file not found"):
        inventory(tmp_path / "part.step")
    (tmp_path / "part.brep").write_text("x", encoding="utf-8")
    with pytest.raises(SimulationError, match="carries no unit"):
        inventory(tmp_path / "part.brep")


@pytest.mark.parametrize("source", [None, {}, {"shape": "box"}])
def test_mesher_needs_a_primitive_or_a_cad_file(source: Any, tmp_path: Path) -> None:
    with pytest.raises(SimulationError, match=r"a primitive .*, a CAD file .* or a mesh file"):
        GmshMesher().mesh(_model(tmp_path), source, tmp_path)


def test_mesher_sends_cad_sources_to_the_cad_mesher(tmp_path: Path) -> None:
    with pytest.raises(SimulationError, match="file not found"):
        GmshMesher().mesh(_model(tmp_path), {"cad": "nothing.step"}, tmp_path)
