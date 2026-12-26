"""``omphys cad`` and the CAD mapping lines of ``omphys run`` (no Gmsh needed)."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.gmsh.cad import CadEntity
from omphys.interfaces.cli import main
from omphys.interfaces.cli.main import _mapping_lines, app

runner = CliRunner()

ENTITIES = (
    CadEntity(3, 1, "Plate", 1e-7, (0.0, 0.0, 0.0), (0.01, 0.01, 0.001)),
    CadEntity(2, 7, "", 1e-4, (0.0, 0.0, 0.0), (0.01, 0.01, 0.0)),
)


def test_cad_lists_solids_and_faces(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[tuple[Path, str | None]] = []

    def fake(path: Path, unit: str | None = None) -> tuple[CadEntity, ...]:
        calls.append((path, unit))
        return ENTITIES

    monkeypatch.setattr(main, "cad_entities", fake)
    result = runner.invoke(app, ["cad", str(tmp_path / "part.brep"), "--unit", "mm"])
    assert result.exit_code == 0, result.output
    assert calls == [(tmp_path / "part.brep", "mm")]
    assert "Solids (1):" in result.stdout
    assert "#1    Plate" in result.stdout
    assert "Faces (1):" in result.stdout
    assert "#7    -" in result.stdout
    assert "[0, 0, 0] to [0.01, 0.01, 0]" in result.stdout


def test_cad_reports_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(path: Path, unit: str | None = None) -> tuple[CadEntity, ...]:
        msg = "file not found: x.step"
        raise SimulationError(msg)

    monkeypatch.setattr(main, "cad_entities", fake)
    result = runner.invoke(app, ["cad", "x.step"])
    assert result.exit_code == 1
    assert "file not found" in result.stderr


def test_mapping_lines_only_for_cad() -> None:
    assert _mapping_lines({}) == []
    report = {
        "source": "cad",
        "regions": {"plate": {"cad_names": ["Plate"], "solids": 1}},
        "boundaries": {"hot": {"faces": 2, "area_m2": 2e-4}},
        "unselected_outer_faces": 4,
    }
    assert _mapping_lines(report) == [
        "region plate: 1 solid(s) (Plate)",
        "boundary hot: 2 face(s), 0.0002 m^2",
        "4 outer face(s) without a boundary: natural condition",
    ]


def test_mapping_lines_name_the_solids_of_a_freecad_document_left_out() -> None:
    report = {"source": "cad", "format": "freecad", "solids_not_used": ["Pin", "Cap"]}
    assert _mapping_lines(report) == ["not in the model: Pin, Cap"]


def test_mapping_lines_for_a_2d_section() -> None:
    report = {
        "source": "cad",
        "regions": {"wall": {"cad_names": ["Brick"], "faces": 1, "area_m2": 1e-3}},
        "boundaries": {"hot": {"edges": 1, "length_m": 0.05}},
        "unselected_outer_edges": 2,
    }
    assert _mapping_lines(report) == [
        "region wall: 1 face(s) (Brick)",
        "boundary hot: 1 edge(s), 0.05 m",
        "2 outer edge(s) without a boundary: natural condition",
    ]


def test_cad_lists_faces_and_edges_of_a_2d_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    entities = (
        CadEntity(2, 1, "Brick", 1e-3, (0.0, 0.0, 0.0), (0.02, 0.05, 0.0)),
        CadEntity(1, 4, "", 0.05, (0.0, 0.0, 0.0), (0.0, 0.05, 0.0)),
    )
    monkeypatch.setattr(main, "cad_entities", lambda path, unit=None: entities)
    result = runner.invoke(app, ["cad", str(tmp_path / "wall.step")])
    assert result.exit_code == 0, result.output
    assert "Solids" not in result.stdout
    assert "Faces (1):" in result.stdout
    assert "#1    Brick" in result.stdout
    assert "Edges (1):" in result.stdout
    assert "0.05         m " in result.stdout


def test_mapping_lines_for_a_mesh_file() -> None:
    report = {
        "source": "mesh",
        "regions": {"wall": {"groups": ["Steel"], "cells": 120}},
        "boundaries": {"hot": {"groups": ["Inner", "Lip"], "facets": 6}},
        "note": "mesh.max_size and mesh.min_size do not apply to a mesh file",
    }
    assert _mapping_lines(report) == [
        "region wall: 120 cell(s) (groups Steel)",
        "boundary hot: 6 facet(s) (groups Inner, Lip)",
        "mesh.max_size and mesh.min_size do not apply to a mesh file",
    ]


def test_cad_lists_the_groups_of_a_mesh_file(monkeypatch: pytest.MonkeyPatch) -> None:
    from omphys.infrastructure.gmsh.meshfile import MeshGroup

    groups = (MeshGroup(2, 1, "Steel", 400), MeshGroup(1, 2, "", 20))
    monkeypatch.setattr(main, "mesh_groups", lambda path, cell_data: groups)
    result = runner.invoke(app, ["cad", "wall.msh"])
    assert result.exit_code == 0, result.output
    assert "Physical groups (2):" in result.stdout
    assert "surface  #1    Steel" in result.stdout
    assert "400 element(s)" in result.stdout
    assert "curve    #2    -" in result.stdout


def test_mesh_groups_check_the_file_before_gmsh(tmp_path: Path) -> None:
    from omphys.infrastructure.gmsh.meshfile import mesh_groups

    with pytest.raises(SimulationError, match=r"expected a mesh file \.msh"):
        mesh_groups(tmp_path / "wall.cdb")
    with pytest.raises(SimulationError, match="file not found"):
        mesh_groups(tmp_path / "wall.msh")
