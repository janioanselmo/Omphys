"""geometry.source checks of the Gmsh mesh-file reader (no Gmsh needed)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from omphys.application.dto.selectors import LineSelector
from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.infrastructure.gmsh.meshfile import mesh_groups, parse_mesh_source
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
        ({"boundaries": {"hot": {"plane": {"x": "0 m"}}}}, "in 2d select edges with line"),
        ({"boundaries": {"hot": {"line": {"z": "0 m"}}}}, "is x or y, not z"),
        ({"boundaries": {"hot": {"line": {"x": "3 s"}}}}, "hot.line.x"),
        ({"regions": {"wall": {"box": [["0 m", "0 m"], ["1 m", "1 m"]]}}}, "regions.wall"),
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


def test_a_boundary_by_place_is_parsed(tmp_path: Path, msh: Path) -> None:
    source = {"mesh": "wall.msh", "boundaries": {"hot": {"line": {"x": "0 m"}}, "cold": "Cold"}}
    spec = parse_mesh_source(_model(tmp_path), source, tmp_path)
    assert spec.places("boundaries") == {"hot": LineSelector(line={"x": "0 m"})}
    assert spec.groups("boundaries", "hot") == []
    assert spec.groups("boundaries", "cold") == ["Cold"]


@pytest.mark.parametrize(
    ("space", "source", "field", "message"),
    [
        ("2d", "boundaries: {hot: {plane: {x: 0 m}}}", "boundaries.hot", "select edges with line"),
        ("3d", "boundaries: {hot: {line: {x: 0 m}}}", "boundaries.hot", "select faces with plane"),
        ("2d", "boundaries: {hot: {line: {r: 0 m}}}", "boundaries.hot", "is x or y, not r"),
        ("2d_axisymmetric", "boundaries: {hot: {line: {x: 0 m}}}", "boundaries.hot", "is r or z"),
        ("1d", "boundaries: {hot: {line: {x: 0 m}}}", "boundaries.hot", "not of 1d"),
        ("2d", "boundaries: {hot: {line: {x: 3 s}}}", "boundaries.hot.line.x", "a length with"),
        ("2d", "boundaries: {hot: {line: {x: 3}}}", "boundaries.hot.line.x", "a length with"),
        ("3d", "boundaries: {hot: {plane: {w: 0 m}}}", "boundaries.hot.plane.w", "'x', 'y' or"),
        ("3d", "boundaries: {hot: {plane: {x: [1]}}}", "boundaries.hot.plane.x", "valid"),
        ("3d", "boundaries: {hot: {box: [[0 m, 0 m], [1 m, 1 m]]}}", "boundaries.hot", "three"),
        ("3d", "boundaries: {hot: {sphere: 1 m}}", "boundaries.hot", "got sphere"),
        ("2d", "boundaries: {top: {line: {x: 0 m}}}", "boundaries.top", "undeclared"),
        ("2d", "regions: {wall: {box: []}}", "regions.wall", "names of its groups"),
        ("2d", "regions: {shell: Shell}", "regions.shell", "undeclared"),
        (
            "2d",
            "boundaries: {hot: {line: {x: 1 cm}}, cold: {line: {x: 10 mm}}}",
            "boundaries.cold",
            "the same facets as boundary hot",
        ),
    ],
)
def test_validate_checks_the_selectors_without_the_file(
    tmp_path: Path, space: str, source: str, field: str, message: str
) -> None:
    path = tmp_path / "model.yaml"
    block = f"{{space: {space}, source: {{mesh: not-there.vtu, unit: mm, {source}}},"
    path.write_text(TEMPLATE.replace("{space: 2d,", block), encoding="utf-8")
    [problem] = validate(path).problems
    assert problem.field == f"geometry.source.{field}"
    assert message in problem.message
    assert not problem.message.startswith("geometry")
    assert problem.line == 3


def test_validate_accepts_good_selectors(tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    cold = "{box: [[0 m, 0 m], [1 m, 1 m]]}"
    source = f"mesh: a.vtu, boundaries: {{hot: {{line: {{x: 0 m}}}}, cold: {cold}}}"
    path.write_text(
        TEMPLATE.replace("{space: 2d,", f"{{space: 2d, source: {{{source}}},"), encoding="utf-8"
    )
    assert validate(path).ok


HEADERS = {
    "text": b"$MeshFormat\n%s 0 8\n$EndMeshFormat\n",
    "text, Windows line ends": b"$MeshFormat\r\n%s 0 8\r\n$EndMeshFormat\r\n",
    "binary": b"$MeshFormat\n%s 1 8\n\x01\x00\x00\x00\n$EndMeshFormat\n$Entities\n\xff\x00",
}
"""Headers as Gmsh writes them; ``%s`` is the version of the format."""


@pytest.mark.parametrize("header", HEADERS.values(), ids=HEADERS.keys())
def test_a_newer_format_is_refused(header: bytes, tmp_path: Path) -> None:
    (tmp_path / "wall.msh").write_bytes(header % b"4.2")
    message = r"wall\.msh is in the MSH format 4\.2, .* with Mesh\.MshFileVersion = 4\.1"
    path = tmp_path / "model.yaml"
    source = "cold], source: {mesh: wall.msh}}"
    path.write_text(TEMPLATE.replace("cold]}", source, 1), encoding="utf-8")
    [problem] = validate(path).problems
    assert re.search(message, problem.message)
    assert problem.location == ("geometry", "source", "mesh")
    with pytest.raises(SimulationError, match=message):  # the run
        GmshMesher().mesh(_model(tmp_path), {"mesh": "wall.msh"}, tmp_path)
    with pytest.raises(SimulationError, match=message):  # omphys cad
        mesh_groups(tmp_path / "wall.msh")


@pytest.mark.parametrize("version", [b"2.2", b"4", b"4.1"])
@pytest.mark.parametrize("header", HEADERS.values(), ids=HEADERS.keys())
def test_the_formats_that_gmsh_4_reads_pass(header: bytes, version: bytes, tmp_path: Path) -> None:
    (tmp_path / "wall.msh").write_bytes(header % version)
    assert parse_mesh_source(_model(tmp_path), {"mesh": "wall.msh"}, tmp_path).scale == 1.0
