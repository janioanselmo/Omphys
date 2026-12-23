"""``mesh.refinements`` (RF-05) in the model file: reading, located problems and refusals."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.gmsh.meshfile import GmshMeshFileReader
from omphys.interfaces.api import validate_text

MODEL = """\
schema_version: 1
name: plate
geometry:
  space: 2d
  regions: [plate]
  boundaries: [hot, cold]
  source: {source}
mesh:
  max_size: 5 mm
  min_size: 0.1 mm
  refinements:
    zone: {zone}
materials:
  m: {{regions: plate, properties: {{thermal_conductivity: 1 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 300 K}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""
RECTANGLE = "{primitive: rectangle, size: [1 cm, 1 cm], sides: {hot: xmin, cold: xmax}}"


def _text(zone: str, source: str = RECTANGLE) -> str:
    return MODEL.format(zone=zone, source=source)


def test_refinements_are_read_in_si() -> None:
    zone = "{boundaries: hot, distance: 1 mm, size: 0.2 mm, transition: 0.4 cm}"
    model = validate_text(_text(zone)).model
    assert model is not None
    [refinement] = model.mesh.refinements
    assert [str(b) for b in refinement.boundaries] == ["hot"]
    assert refinement.size.meters == pytest.approx(2e-4)
    assert refinement.distance is not None and refinement.transition is not None
    assert refinement.distance.si_value == pytest.approx(1e-3)
    assert refinement.transition.si_value == pytest.approx(4e-3)
    box = validate_text(_text("{box: [[0 m, 1 mm], [2 mm, 0 m]], size: 0.2 mm}")).model
    assert box is not None and box.mesh.refinements[0].box is not None
    assert box.mesh.refinements[0].box.high == pytest.approx((2e-3, 1e-3))


@pytest.mark.parametrize(
    ("zone", "field", "message"),
    [
        ("{regions: plat, size: 1 mm}", "regions", "unknown region 'plat'; regions: plate"),
        ("{boundaries: hott, size: 1 mm}", "boundaries", "unknown boundary 'hott'"),
        ("{boundaries: hot, size: 1 s}", "size", "mesh size must have the dimension"),
        ("{boundaries: hot, size: 6 mm}", "size", "must not exceed mesh.max_size"),
        ("{boundaries: hot, size: 0.01 mm}", "size", "must not be below mesh.min_size"),
        ("{boundaries: hot, size: 1 mm, distance: 3}", "distance", "distance must have"),
        ("{boundaries: hot, size: 1 mm, transition: 1 K}", "transition", "transition must have"),
        ("{box: [[0 m], [1 m]], size: 1 mm}", "box", "2 coordinate(s) (x, y), got 1"),
        ("{box: [[0 m, 0 m], [1 m, 0 m]], size: 1 mm}", "box", "differ in every coordinate"),
        ("{size: 1 mm}", "", "exactly one of regions, boundaries and box"),
        ("{regions: plate, distance: 1 mm, size: 1 mm}", "", "only with boundaries"),
        ("{regions: plate}", "size", "Field required"),
        ("{region: plate, size: 1 mm}", "region", "did you mean regions"),
    ],
)
def test_problems_are_located(zone: str, field: str, message: str) -> None:
    [problem] = validate_text(_text(zone)).problems
    assert problem.field == "mesh.refinements.zone" + (f".{field}" if field else "")
    assert problem.line == 12
    assert message in problem.message


def test_a_mesh_file_refuses_refinements(tmp_path: Path) -> None:
    zone = "{regions: plate, size: 1 mm}"
    [problem] = validate_text(_text(zone, "{mesh: plate.msh}"), tmp_path).problems
    assert problem.field == "mesh.refinements"
    assert "ready-made mesh" in problem.message
    model = validate_text(_text(zone)).model  # a model built in Python has no such check
    assert model is not None
    (tmp_path / "plate.msh").touch()
    with pytest.raises(SimulationError, match="ready-made mesh"):
        GmshMeshFileReader().plan(model, {"mesh": "plate.msh"}, tmp_path)


def test_verify_refuses_refinements() -> None:
    block = 'verification: {solution: "300[K] + 1[K/m]*x"}\n'
    [problem] = validate_text(_text("{regions: plate, size: 1 mm}") + block).problems
    assert problem.field == "mesh.refinements"
    assert "halves only mesh.max_size" in problem.message
