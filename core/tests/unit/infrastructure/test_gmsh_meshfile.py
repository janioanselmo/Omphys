"""geometry.source checks of the Gmsh mesh-file reader (no Gmsh needed)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.infrastructure.gmsh.meshfile import parse_mesh_source
from omphys.interfaces.api import validate

TEMPLATE = """\
schema_version: 1
name: part
geometry: {space: 2d, regions: [wall], boundaries: [hot, cold]}
materials:
  steel: {regions: wall, properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [hot], temperature: 100 degC}
      - {type: temperature, boundaries: [cold], temperature: 0 degC}
studies:
  main: {steps: [{type: stationary}]}
"""


def _model(tmp_path: Path) -> SimulationModel:
    path = tmp_path / "model.yaml"
    path.write_text(TEMPLATE, encoding="utf-8")
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    return report.model


@pytest.fixture
def msh(tmp_path: Path) -> Path:
    path = tmp_path / "wall.msh"
    path.write_text("$MeshFormat\n4.1 0 8\n$EndMeshFormat\n", encoding="utf-8")
    return path


def test_valid_source_is_parsed(tmp_path: Path, msh: Path) -> None:
    source = {"mesh": "wall.msh", "unit": "mm", "regions": {"wall": "Steel"}}
    spec = parse_mesh_source(_model(tmp_path), source, tmp_path)
    assert spec.path == msh
    assert spec.scale == pytest.approx(1e-3)
    assert spec.groups("regions", "wall") == ["Steel"]
    assert spec.groups("boundaries", "hot") == ["hot"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            {"mesh": "wall.cdb"},
            "expected a mesh file .msh, .inp, .bdf, .nas, .vtk, .vtu, .xdmf, got '.cdb'",
        ),
        ({"cell_data": "material"}, "geometry.source.cell_data"),
        ({"mesh": "missing.msh"}, "file not found"),
        ({"unit": "s"}, "geometry.source.unit"),
        ({"regions": {"shell": "Shell"}}, "names undeclared regions: shell"),
        ({"boundaries": {"side": "Side"}}, "names undeclared boundaries: side"),
        ({"boundaries": {"hot": []}}, "geometry.source.boundaries.hot"),
        ({"colour": "red"}, "geometry.source.colour"),
    ],
)
def test_invalid_sources(change: dict[str, Any], message: str, tmp_path: Path, msh: Path) -> None:
    with pytest.raises(SimulationError, match=message):
        parse_mesh_source(_model(tmp_path), {"mesh": "wall.msh", **change}, tmp_path)


def test_mesher_sends_mesh_sources_to_the_reader(tmp_path: Path) -> None:
    with pytest.raises(SimulationError, match="file not found"):
        GmshMesher().mesh(_model(tmp_path), {"mesh": "nothing.msh"}, tmp_path)


def test_a_file_of_another_program_needs_its_unit(tmp_path: Path) -> None:
    (tmp_path / "wall.inp").write_text("*NODE\n", encoding="utf-8")
    model = _model(tmp_path)
    with pytest.raises(SimulationError, match=r"unit is required for a \.inp file") as caught:
        parse_mesh_source(model, {"mesh": "wall.inp"}, tmp_path)
    assert caught.value.location == ("geometry", "source")
    spec = parse_mesh_source(model, {"mesh": "wall.inp", "unit": "mm"}, tmp_path)
    assert spec.scale == pytest.approx(1e-3)
