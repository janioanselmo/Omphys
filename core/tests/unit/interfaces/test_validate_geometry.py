"""``omphys validate`` checks every kind of ``geometry.source`` without Gmsh (RNF-11)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from omphys.interfaces.api import validate, validate_text
from omphys.interfaces.cli.main import app

MODEL = """\
schema_version: 2
name: plate
geometry:
  space: 2d
  regions: [plate]
  boundaries: [hot, cold]
  source: SOURCE
mesh: MESH
materials:
  steel:
    regions: plate
    properties: {thermal_conductivity: 50 W/(m*K)}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 100 degC}
studies:
  main:
    steps: [{type: stationary}]
"""
RECTANGLE = "{primitive: rectangle, size: [4 cm, 3 cm], sides: {hot: xmin, cold: xmax}}"


def model(source: str, mesh: str = "{max_size: 1 cm}") -> str:
    return MODEL.replace("SOURCE", source).replace("MESH", mesh)


def test_a_good_primitive_passes_without_gmsh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "gmsh", None)
    report = validate_text(model(RECTANGLE))
    assert report.ok, report.problems


@pytest.mark.parametrize(
    ("source", "field", "message"),
    [
        (RECTANGLE.replace("3 cm", "-3 cm"), "geometry.source.size", "must be positive"),
        (RECTANGLE.replace("3 cm]", "3 cm, 1 cm]"), "geometry.source.size", "needs 2 value(s)"),
        (RECTANGLE.replace("rectangle", "box"), "geometry.source.primitive", "does not fit"),
        (RECTANGLE.replace(", cold: xmax", ""), "geometry.source.sides", "missing: cold"),
        (RECTANGLE.replace("primitive", "primitve"), "geometry.source", "is required"),
        ("{mesh: plate.obj}", "geometry.source.mesh", "obj"),
        ("{cad: plate.dwg}", "geometry.source.cad", "unknown CAD format"),
    ],
)
def test_a_wrong_source_is_a_problem_at_its_line(source: str, field: str, message: str) -> None:
    report = validate_text(model(source))
    [problem] = report.problems
    assert problem.field == field
    assert message in problem.message
    assert problem.line == 7


def test_the_file_and_the_text_say_the_same(tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    path.write_text(model(RECTANGLE.replace("3 cm", "0 cm")), encoding="utf-8")
    [problem] = validate(path).problems
    assert problem.field == "geometry.source.size"


@pytest.mark.parametrize("source", ["{mesh: plate.msh}", "{cad: plate.step}"])
def test_a_file_not_written_yet_is_left_to_the_run(source: str, tmp_path: Path) -> None:
    good = validate_text(model(source), tmp_path)
    assert good.ok, good.problems
    # but what the model says of the mesh is checked without the file
    [problem] = validate_text(model(source, "{cell_shape: hypercube}"), tmp_path).problems
    assert problem.field == "mesh.cell_shape"


def test_a_model_without_a_source_is_still_valid() -> None:
    assert validate_text(model(RECTANGLE).replace(f"  source: {RECTANGLE}\n", "")).ok


def test_a_ready_made_mesh_takes_no_refinements(tmp_path: Path) -> None:
    (tmp_path / "plate.msh").write_text("$MeshFormat\n4.1 0 8\n$EndMeshFormat\n", "utf-8")
    fine = "{refinements: {edge: {boundaries: hot, size: 1 mm, distance: 1 mm}}}"
    assert validate_text(model("{mesh: plate.msh}", "{}"), tmp_path).ok
    [problem] = validate_text(model("{mesh: plate.msh}", fine), tmp_path).problems
    assert problem.location[:2] == ("mesh", "refinements")


def test_cells_other_than_simplices_are_refused() -> None:
    [problem] = validate_text(model(RECTANGLE, "{cell_shape: hypercube}")).problems
    assert problem.field == "mesh.cell_shape"


def test_what_the_run_still_needs_is_said_and_changes_nothing_else(tmp_path: Path) -> None:
    without = model(RECTANGLE).replace(f"  source: {RECTANGLE}\n", "")
    report = validate_text(without)
    [note] = report.notes
    assert (note.field, report.warnings) == ("geometry", ())
    assert "geometry.source" in note.message
    report = validate_text(model("{cad: plate.step}"), tmp_path)
    [warning] = report.warnings
    assert (warning.field, warning.line, report.notes) == ("geometry.source.cad", 7, ())
    assert "file not found" in warning.message
    path = tmp_path / "model.yaml"
    for text in (without, model("{cad: plate.step}")):
        path.write_text(text, encoding="utf-8")
        assert CliRunner().invoke(app, ["validate", str(path)]).exit_code == 0
