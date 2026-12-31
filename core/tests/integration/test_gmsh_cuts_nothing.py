"""A shape that a difference takes away and that removes nothing is told, with its name.

Built with Gmsh alone, through the measure of the mesh: ``cuts_nothing`` in the report.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys.application.use_cases.geometry_notes import cut_warning
from omphys.interfaces.api import mesh_quality

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")  # where Gmsh has the libraries it needs
pytest.importorskip("gmsh")

TEMPLATE = """\
schema_version: 1
name: part
geometry:
  space: 2d
  regions: [part]
  boundaries: [left]
  source:
    shapes:
      plate: {{primitive: rectangle, size: [4 cm, 2 cm]}}
      inside: {{primitive: disk, radius: 2 mm, center: [1 cm, 1 cm]}}
      far: {{primitive: disk, radius: 2 mm, center: [1 m, 1 cm]}}
      corner: {{primitive: disk, radius: 5 mm, center: [4.4 cm, 2.4 cm]}}
      beside: {{primitive: rectangle, size: [1 cm, 1 cm], origin: [4 cm, 0 cm]}}
    regions: {{part: {{difference: [plate, {taken}]}}}}
    boundaries: {{left: plate.xmin}}
mesh: {{max_size: 5 mm}}
materials:
  steel: {{regions: part, properties: {{thermal_conductivity: 16 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions: [{{type: temperature, boundaries: left, temperature: 100 degC}}]
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _report(tmp_path: Path, taken: str) -> dict[str, Any]:
    file = tmp_path / "model.yaml"
    file.write_text(TEMPLATE.format(taken=taken), encoding="utf-8")
    measured = mesh_quality(file)
    assert measured.ok, measured.problems
    return dict(measured.quality)


@pytest.mark.parametrize(
    ("taken", "idle"),
    [
        ("inside", []),
        ("far", ["far"]),
        ("inside, far", ["far"]),
        ("corner", ["corner"]),  # the boxes meet, the shapes do not
        ("inside, corner, far", ["corner", "far"]),
        ("beside", ["beside"]),  # it only touches the plate
    ],
)
def test_shapes_that_remove_nothing(tmp_path: Path, taken: str, idle: list[str]) -> None:
    report = _report(tmp_path, taken)
    assert report.get("cuts_nothing", {}) == ({"part": idle} if idle else {})
    warning = cut_warning(report)
    assert (warning is None) == (not idle)
    if warning is not None:
        assert f"{', '.join(idle)} (region part)" in warning
