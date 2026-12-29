"""Geometry preview (ADR 0036 §6) without Gmsh: use case, VTU writer, ``api.preview``, CLI."""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from omphys.application.ports.preview import NO_TAG, GeometryPreview
from omphys.application.ports.simulation import SimulationError
from omphys.application.use_cases.preview_model import preview_model
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.preview import GmshPreviewer
from omphys.infrastructure.io.vtu import VtuPreviewWriter, preview_vtu
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader
from omphys.infrastructure.material_db.yaml_library import YamlMaterialLibrary
from omphys.infrastructure.plugins.physics_catalog import EntryPointPhysicsCatalog
from omphys.interfaces import api
from omphys.interfaces.cli.main import app

runner = CliRunner()

MODEL = """\
schema_version: 1
name: joined_bar
geometry:
  space: 1d
  regions: [rod, wire]
  boundaries: [left, right]
  interfaces:
    joint: {between: [rod, wire]}
  source:
    primitive: interval
    layers: {rod: 1 m, wire: 1 m}
    sides: {left: xmin, right: xmax}
materials:
  steel: {regions: [rod, wire], properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left], temperature: 100 degC}
      - {type: temperature, boundaries: [right], temperature: 0 degC}
studies:
  main: {steps: [{type: stationary}]}
"""

# Two segments (rod, wire) and their three end points: left, joint, right.
PREVIEW = GeometryPreview(
    dimension=1,
    points=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (2.0, 0.0, 0.0)),
    cells=((0, 1), (1, 2), (0,), (1,), (2,)),
    cell_dimension=(1, 1, 0, 0, 0),
    entity=(1, 2, 1, 2, 3),
    region=(1, 2, 1, 1, 2),
    boundary=(NO_TAG, NO_TAG, 1, NO_TAG, 2),
    interface=(NO_TAG, NO_TAG, NO_TAG, 3, NO_TAG),
    region_tags={"rod": 1, "wire": 2},
    boundary_tags={"left": 1, "right": 2},
    interface_tags={"joint": 3},
)


class Previewer:
    def __init__(self, error: str | None = None) -> None:
        self.error = error
        self.calls: list[tuple[Mapping[str, Any] | None, Path]] = []

    def preview(
        self,
        model: SimulationModel,
        source: Mapping[str, Any] | None,
        base_dir: Path,
        *,
        full_mesh: bool = False,
    ) -> GeometryPreview:
        self.calls.append((source, base_dir))
        if self.error:
            raise SimulationError(self.error)
        return PREVIEW


@pytest.fixture
def model_file(tmp_path: Path) -> Path:
    path = tmp_path / "model.yaml"
    path.write_text(MODEL, encoding="utf-8")
    return path


def _preview(path: Path, output: Path | None, previewer: Previewer) -> Any:
    return preview_model(
        path,
        output,
        reader=YamlDocumentReader(),
        catalog=EntryPointPhysicsCatalog(),
        materials=YamlMaterialLibrary([]),
        previewer=previewer,
        writer=VtuPreviewWriter(),
    )


def test_preview_passes_the_source_and_folder_and_writes_the_file(
    model_file: Path, tmp_path: Path
) -> None:
    previewer = Previewer()
    out = tmp_path / "out" / "preview.vtu"
    report = _preview(model_file, out, previewer)
    assert report.ok, report.problems
    assert report.preview is PREVIEW
    assert report.output == out and out.is_file()
    source, base_dir = previewer.calls[0]
    assert source is not None and source["primitive"] == "interval"
    assert base_dir == model_file.parent


def test_preview_without_output_writes_nothing(model_file: Path) -> None:
    report = _preview(model_file, None, Previewer())
    assert report.ok and report.output is None


def test_an_invalid_model_is_not_previewed(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text(MODEL.replace("boundaries: [left], ", "boundaries: [nowhere], "), "utf-8")
    previewer = Previewer()
    report = _preview(path, None, previewer)
    assert not report.ok and report.preview is None
    assert "nowhere" in str(report.problems[0])
    assert previewer.calls == []


def test_a_geometry_problem_is_reported(model_file: Path) -> None:
    report = _preview(model_file, None, Previewer("no CAD face matches"))
    assert not report.ok
    assert str(report.problems[0]).endswith("geometry: no CAD face matches")


def test_names_count_the_cells_of_each_name() -> None:
    assert PREVIEW.names("region") == {"rod": 1, "wire": 1}  # segments only, in 1D
    assert PREVIEW.names("boundary") == {"left": 1, "right": 1}
    assert PREVIEW.names("interface") == {"joint": 1}
    with pytest.raises(ValueError, match="kind"):
        PREVIEW.names("material")


def _arrays(root: ET.Element, section: str) -> dict[str, list[str]]:
    found = root.find(f".//{section}")
    assert found is not None
    return {a.attrib["Name"]: (a.text or "").split() for a in found.iter("DataArray")}


def test_vtu_has_the_cells_the_tags_and_the_names() -> None:
    root = ET.fromstring(preview_vtu(PREVIEW))
    piece = root.find(".//Piece")
    assert piece is not None
    assert piece.attrib == {"NumberOfPoints": "3", "NumberOfCells": "5"}
    cells = _arrays(root, "Cells")
    assert cells["connectivity"] == ["0", "1", "1", "2", "0", "1", "2"]
    assert cells["offsets"] == ["2", "4", "5", "6", "7"]
    assert cells["types"] == ["3", "3", "1", "1", "1"]  # lines, then vertices
    data = _arrays(root, "CellData")
    assert data["region"] == ["1", "2", "1", "1", "2"]
    assert data["boundary"] == ["0", "0", "1", "0", "2"]
    assert data["interface"] == ["0", "0", "0", "3", "0"]
    assert data["entity"] == ["1", "2", "1", "2", "3"]
    assert data["dimension"] == ["1", "1", "0", "0", "0"]
    names = _arrays(root, "FieldData")
    text = bytes(int(c) for c in names["region_names"]).decode().split("\0")
    assert text == ["rod", "wire", ""]
    assert names["interface_tags"] == ["3"]


def test_the_previewer_says_when_gmsh_is_missing(
    model_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "gmsh", None)
    report = api.validate(model_file)
    assert report.model is not None and report.document is not None
    with pytest.raises(SimulationError, match="needs Gmsh"):
        GmshPreviewer().preview(report.model, report.document.geometry.source, model_file.parent)


def test_the_previewer_checks_the_source_before_gmsh(model_file: Path) -> None:
    report = api.validate(model_file)
    assert report.model is not None
    with pytest.raises(SimulationError, match=r"geometry\.source is required"):
        GmshPreviewer().preview(report.model, None, model_file.parent)


def test_api_preview_reports_a_missing_gmsh(
    model_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "gmsh", None)
    report = api.preview(model_file, tmp_path / "p.vtu")
    assert not report.ok
    assert "needs Gmsh" in str(report.problems[0])
    assert not (tmp_path / "p.vtu").exists()


def test_cli_mesh_writes_the_preview_and_lists_the_names(
    model_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("omphys.interfaces.api.GmshPreviewer", lambda: Previewer(), raising=True)
    out = tmp_path / "preview.vtu"
    result = runner.invoke(app, ["mesh", str(model_file), "--preview", str(out)])
    assert result.exit_code == 0, result.output
    assert out.is_file()
    assert "5 cell(s), 3 point(s)" in result.output
    assert "joint" in result.output and "interface 3" in result.output


def test_cli_mesh_needs_preview(model_file: Path) -> None:
    result = runner.invoke(app, ["mesh", str(model_file)])
    assert result.exit_code == 1
    assert "--preview" in result.output


def test_cli_mesh_reports_problems(
    model_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "omphys.interfaces.api.GmshPreviewer", lambda: Previewer("bad face"), raising=True
    )
    result = runner.invoke(app, ["mesh", str(model_file), "-p", str(tmp_path / "p.vtu")])
    assert result.exit_code == 1
    assert "geometry: bad face" in result.output


# ---------------------------------------------------------------- geometry only (ADR 0036)
BROKEN_PHYSICS = """\
schema_version: 1
name: joined_bar
parameters: {L: 1 m}
geometry:
  space: 1d
  regions: [rod, wire]
  boundaries: [left, right]
  interfaces:
    joint: {between: [rod, wire]}
  source:
    primitive: interval
    layers: {rod: $L, wire: 1 m}
    sides: {left: xmin, right: xmax}
materials:
  steel: {regions: [nowhere]}
physics:
  heat:
    type: not_a_physics
    boundary_conditions: [{type: temperature, boundaries: [nowhere]}]
"""
"""Geometry and mesh right; a material on an unknown region, an unknown physics, no study."""


def _geometry_only(path: Path, previewer: Previewer) -> Any:
    return preview_model(
        path,
        None,
        reader=YamlDocumentReader(),
        catalog=EntryPointPhysicsCatalog(),
        materials=YamlMaterialLibrary([]),
        previewer=previewer,
        geometry_only=True,
    )


@pytest.fixture
def broken_physics(tmp_path: Path) -> Path:
    path = tmp_path / "draft.yaml"
    path.write_text(BROKEN_PHYSICS, encoding="utf-8")
    return path


def test_a_model_with_broken_physics_is_previewed_geometry_only(broken_physics: Path) -> None:
    assert not _preview(broken_physics, None, Previewer()).ok  # the whole model is invalid
    previewer = Previewer()
    report = _geometry_only(broken_physics, previewer)
    assert report.ok, report.problems
    assert report.preview is PREVIEW
    source, base_dir = previewer.calls[0]
    assert source is not None and source["layers"]["rod"] == "1.0 m"  # the parameter, resolved
    assert base_dir == broken_physics.parent
    model = report.validation.model
    assert model is not None and str(model.name) == "joined_bar"
    assert model.physics == () and model.studies == () and model.materials == ()
    assert [str(n) for n in model.geometry.region_names] == ["rod", "wire"]
    assert [str(n) for n in model.geometry.interface_names] == ["joint"]


def test_geometry_only_needs_no_name_and_ignores_the_unknown_blocks(tmp_path: Path) -> None:
    path = tmp_path / "draft.yaml"
    path.write_text(
        "schema_version: 1\nwhatever: [1, 2]\ngeometry:\n  space: 2d\n  regions: [plate]\n"
        "  source: {primitive: rectangle, size: [1 m, 1 m]}\n",
        encoding="utf-8",
    )
    report = _geometry_only(path, Previewer())
    assert report.ok, report.problems
    assert report.validation.model is not None
    assert str(report.validation.model.name) == "geometry"


def test_a_broken_geometry_is_reported_with_its_line_geometry_only(tmp_path: Path) -> None:
    path = tmp_path / "draft.yaml"
    text = BROKEN_PHYSICS.replace("joint: {between: [rod, wire]}", "joint: {between: [rod, x]}")
    path.write_text(text, encoding="utf-8")
    previewer = Previewer()
    report = _geometry_only(path, previewer)
    assert not report.ok and report.preview is None and previewer.calls == []
    problem = report.problems[0]
    assert problem.location[:3] == ("geometry", "interfaces", "joint")
    assert problem.line == text.splitlines().index("    joint: {between: [rod, x]}") + 1
    assert problem.origin == str(path)
    assert "x" in problem.message


def test_a_missing_regions_list_is_located_geometry_only(tmp_path: Path) -> None:
    path = tmp_path / "draft.yaml"
    path.write_text("schema_version: 1\ngeometry:\n  space: 3d\n", encoding="utf-8")
    report = _geometry_only(path, Previewer())
    assert not report.ok
    assert report.problems[0].location == ("geometry", "regions")
    assert report.problems[0].line == 2  # the closest located parent: geometry


def test_a_broken_mesh_and_parameter_are_reported_geometry_only(tmp_path: Path) -> None:
    path = tmp_path / "draft.yaml"
    path.write_text(BROKEN_PHYSICS + "mesh: {max_size: 3 kg}\n", encoding="utf-8")
    report = _geometry_only(path, Previewer())
    assert not report.ok and report.problems[0].location == ("mesh", "max_size")
    path.write_text(BROKEN_PHYSICS.replace("$L", "$nothing"), encoding="utf-8")
    report = _geometry_only(path, Previewer())
    assert not report.ok and "nothing" in report.problems[0].message
    assert report.problems[0].line is not None


def test_an_unreadable_file_is_reported_geometry_only(tmp_path: Path) -> None:
    path = tmp_path / "draft.yaml"
    path.write_text("geometry: [unclosed\n", encoding="utf-8")
    report = _geometry_only(path, Previewer())
    assert not report.ok and report.problems[0].origin == str(path)


def test_api_and_cli_preview_geometry_only(
    broken_physics: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("omphys.interfaces.api.GmshPreviewer", lambda: Previewer(), raising=True)
    assert not api.preview(broken_physics).ok
    report = api.preview(broken_physics, tmp_path / "a.vtu", geometry_only=True)
    assert report.ok, report.problems
    out = tmp_path / "b.vtu"
    plain = runner.invoke(app, ["mesh", str(broken_physics), "-p", str(out)])
    assert plain.exit_code == 1
    result = runner.invoke(app, ["mesh", str(broken_physics), "-p", str(out), "--geometry-only"])
    assert result.exit_code == 0, result.output
    assert out.is_file() and "region" in result.output
