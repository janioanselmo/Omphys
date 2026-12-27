"""What a FreeCAD document offers a model, for the lists of the graphical interface (ADR 0067)."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.interfaces.api import freecad_document

DATA = Path(__file__).parents[2] / "data" / "freecad"


def test_the_labels_of_a_document() -> None:
    report = freecad_document(DATA / "part.FCStd")
    assert report.program.startswith("1.1")
    solids = {item.label: item for item in report.solids}
    assert set(solids) == {"Block", "Drill", "Plate", "Foam", "Stack", "Holder", "Arm", "Pin"}
    assert solids["Stack"].group and solids["Stack"].solids == ("Plate", "Foam")
    assert not solids["Plate"].group and solids["Plate"].solids == ("Plate",)
    assert [label for label, item in solids.items() if item.operand] == ["Block", "Drill"]
    faces = {item.label: item.count for item in report.faces}
    assert (faces["Heated"], faces["Front"]) == (1, 2) and len(faces) == 7
    cells = [(cell.key, cell.value, cell.unit) for cell in report.cells]
    assert cells == [("width", "40 mm", "mm"), ("hole_radius", "3 mm", "mm")]
    assert not any(item.problem for item in (*report.solids, *report.faces, *report.cells))


def test_what_is_refused_is_listed_with_the_reason() -> None:
    report = freecad_document(DATA / "broken.FCStd")
    solids = {item.label: item.problem for item in report.solids}
    assert "Radius of cylinder too small" in solids["Plate"]
    assert "not recomputed" in solids["Stale"]
    assert "is a link" in solids["Copy"]
    assert solids["Good"] == ""
    faces = {item.label: (item.count, item.problem) for item in report.faces}
    assert faces["Lost"][0] == 0 and "create the binder again" in faces["Lost"][1]
    assert faces["Side"] == (1, "")


def test_cells_with_an_alias_in_two_sheets_have_the_label() -> None:
    cells = {cell.key: cell for cell in freecad_document(DATA / "cells.FCStd").cells}
    assert (cells["Sizes.size"].value, cells["Extra.size"].value) == ("10 mm", "5 mm")
    assert (cells["turn"].unit, cells["layers"].value, cells["layers"].unit) == ("deg", "3", "")
    assert "the formula =size * 2" in cells["double"].problem
    assert "the text" in cells["note"].problem


def test_a_file_that_is_no_document(tmp_path: Path) -> None:
    path = tmp_path / "part.FCStd"
    path.write_text("nothing", encoding="utf-8")
    for file in (path, tmp_path / "none.FCStd"):
        with pytest.raises(SimulationError, match="is not a FreeCAD document"):
            freecad_document(file)
