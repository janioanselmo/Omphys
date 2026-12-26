"""Interfaces in the geometry sources, before Gmsh (ADR 0020, PR 2).

Outer boundaries and interfaces are told apart by every source; selectors in
``geometry.source.interfaces`` are checked like those of boundaries; tags of
interfaces follow those of the outer boundaries.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from omphys.application.dto.selectors import BoxSelector, PlaneSelector
from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.cad import CadEntity, parse_cad_source
from omphys.infrastructure.gmsh.common import model_tags, outer_boundary_names
from omphys.infrastructure.gmsh.meshfile import parse_mesh_source
from omphys.infrastructure.gmsh.stl import parse_stl_source
from omphys.interfaces.api import validate
from omphys.interfaces.cli import main
from omphys.interfaces.cli.main import _mapping_lines, app

MODEL = """\
schema_version: 1
name: layered
geometry:
  space: 3d
  regions: [plate, foam, lid]
  boundaries: [hot, cold]
  interfaces:
    joint: {between: [plate, foam]}
    seal: {between: [foam, lid]}
materials:
  steel: {regions: [plate, foam, lid], properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [hot], temperature: 100 degC}
studies:
  main: {steps: [{type: stationary}]}
"""


@pytest.fixture
def model(tmp_path: Path) -> SimulationModel:
    path = tmp_path / "model.yaml"
    path.write_text(MODEL, encoding="utf-8")
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    return report.model


def test_tags_of_interfaces_follow_the_outer_boundaries(model: SimulationModel) -> None:
    regions, boundaries, interfaces = model_tags(model)
    assert regions == {"plate": 1, "foam": 2, "lid": 3}
    assert boundaries == {"hot": 1, "cold": 2}
    assert interfaces == {"joint": 3, "seal": 4}
    assert outer_boundary_names(model) == ["hot", "cold"]


# ----------------------------------------------------------------------------- CAD

CAD: dict[str, Any] = {
    "cad": "part.step",
    "boundaries": {"hot": {"plane": {"z": "0 m"}}},
    "interfaces": {"joint": {"plane": {"z": "1 mm"}}, "seal": ["Seal"]},
}


@pytest.fixture
def step(tmp_path: Path) -> Path:
    path = tmp_path / "part.step"
    path.write_text("ISO-10303-21;", encoding="utf-8")
    return path


def test_cad_source_reads_interface_selectors(
    model: SimulationModel, tmp_path: Path, step: Path
) -> None:
    cad = parse_cad_source(model, CAD, tmp_path)
    assert isinstance(cad.spec.interfaces["joint"], PlaneSelector)
    assert cad.spec.interfaces["seal"] == ["Seal"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"interfaces": {"gap": ["Gap"]}}, "names undeclared interfaces: gap"),
        ({"boundaries": {"joint": ["Joint"]}}, "names undeclared boundaries: joint"),
        ({"interfaces": {"joint": {"line": {"x": "0 m"}}}}, "interfaces.joint: line selects"),
        (
            {"interfaces": {"joint": {"box": [["0 m", "0 m"], ["1 m", "1 m"]]}}},
            "interfaces.joint: each corner needs three coordinates",
        ),
    ],
)
def test_cad_interface_selectors_are_checked(
    change: dict[str, Any], message: str, model: SimulationModel, tmp_path: Path, step: Path
) -> None:
    with pytest.raises(SimulationError, match=message):
        parse_cad_source(model, {**CAD, **change}, tmp_path)


# ----------------------------------------------------------------------------- mesh file


def test_mesh_file_source_reads_interface_groups(model: SimulationModel, tmp_path: Path) -> None:
    (tmp_path / "part.msh").write_text("$MeshFormat", encoding="utf-8")
    spec = parse_mesh_source(
        model, {"mesh": "part.msh", "interfaces": {"joint": "seam"}}, tmp_path
    )
    assert spec.groups("interfaces", "joint") == ["seam"]
    assert spec.groups("interfaces", "seal") == ["seal"]
    with pytest.raises(SimulationError, match="names undeclared interfaces: gap"):
        parse_mesh_source(model, {"mesh": "part.msh", "interfaces": {"gap": "g"}}, tmp_path)
    with pytest.raises(SimulationError, match="names undeclared boundaries: seal"):
        parse_mesh_source(model, {"mesh": "part.msh", "boundaries": {"seal": "s"}}, tmp_path)


# ----------------------------------------------------------------------------- STL


def test_stl_source_reads_interface_selectors(model: SimulationModel, tmp_path: Path) -> None:
    (tmp_path / "part.stl").write_text("solid a\nendsolid a\n", encoding="utf-8")
    source: dict[str, Any] = {"cad": "part.stl", "unit": "mm"}
    box = {"box": [["0 m", "0 m", "0 m"], ["1 m", "1 m", "0 m"]]}
    stl = parse_stl_source(model, {**source, "interfaces": {"joint": box}}, tmp_path)
    assert isinstance(stl.spec.interfaces["joint"], BoxSelector)
    with pytest.raises(SimulationError, match="names undeclared interfaces: gap"):
        parse_stl_source(model, {**source, "interfaces": {"gap": box}}, tmp_path)
    with pytest.raises(SimulationError, match=r"interfaces.joint: line selects"):
        parse_stl_source(
            model, {**source, "interfaces": {"joint": {"line": {"x": "0 m"}}}}, tmp_path
        )


# ----------------------------------------------------------------------------- reports


def test_mapping_lines_list_interfaces() -> None:
    report: dict[str, Any] = {
        "source": "cad",
        "regions": {},
        "boundaries": {},
        "unselected_outer_faces": 0,
        "interfaces": {
            "joint": {"between": ["plate", "foam"], "facets": 12, "area_m2": 1e-4},
            "seam": {"between": ["left", "right"], "facets": 5, "length_m": 0.005},
            "point": {"between": ["a", "b"], "facets": 1},
        },
    }
    assert _mapping_lines(report) == [
        "interface joint: 12 facet(s), 0.0001 m^2, from plate into foam",
        "interface seam: 5 facet(s), 0.005 m, from left into right",
        "interface point: 1 facet(s), from a into b",
    ]


def test_cad_lists_the_solids_on_each_side_of_a_shared_face(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    entities = (
        CadEntity(2, 7, "", 1e-4, (0.0, 0.0, 0.001), (0.01, 0.01, 0.001), ("Plate", "Foam")),
        CadEntity(2, 8, "", 1e-4, (0.0, 0.0, 0.0), (0.01, 0.01, 0.0)),
    )
    monkeypatch.setattr(main, "cad_entities", lambda path, unit=None: entities)
    result = CliRunner().invoke(app, ["cad", str(tmp_path / "part.step")])
    assert result.exit_code == 0, result.output
    shared, outer = result.output.splitlines()[1:]
    assert shared.endswith("between Plate and Foam")
    assert "between" not in outer
