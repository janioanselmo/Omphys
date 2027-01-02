"""The table of an outline in the window: typing, drawing, undo and the 3D view (ADR 0066)."""

from __future__ import annotations

import subprocess
import sys
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QLineEdit
from pytestqt.qtbot import QtBot

from omphys_gui.model.builder import SHAPES
from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.outline_edit import OUTLINE
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.outline_form import OutlineEditor

PREVIEW_TIMEOUT_MS = 180_000


@cache
def gmsh_loads() -> bool:
    done = subprocess.run(
        [sys.executable, "-c", "import gmsh"], capture_output=True, timeout=120, check=False
    )
    return done.returncode == 0


needs_gmsh = pytest.mark.skipif(not gmsh_loads(), reason="Gmsh does not load here")

PLATE: KeyPath = (*SHAPES, "plate")
MODEL = """\
schema_version: 2
name: plate   # with a round end
parameters: {w: 4 cm}
geometry:
  space: 2d
  regions: [plate]
  boundaries: [far]
  source:
    shapes:
      plate:
        primitive: polygon
        points:
          - [0 cm, 0 cm]
          - [$w, 0 cm]
          - [$w, 2 cm]   # the corner
          - [0 cm, 2 cm]
    regions: {plate: plate}
    boundaries: {far: plate.side2}
"""


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any]) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.set_document(ModelDocument(MODEL))
    main.select_path(PLATE)
    return main


def _editor(window: MainWindow) -> OutlineEditor:
    assert window.form is not None
    path = window.form.spec.path
    editor = window.form.editor((*path, OUTLINE))
    assert isinstance(editor, OutlineEditor)
    return editor


def _type(window: MainWindow, row: int, column: int, text: str) -> None:
    item = _editor(window).table.item(row, column)
    assert item is not None
    item.setText(text)


def test_the_table_shows_the_corners_and_the_drawing(window: MainWindow) -> None:
    editor = _editor(window)
    assert editor.table.rowCount() == 4
    assert [editor.table.item(2, c).text() for c in range(4)] == ["$w", "2 cm", "", ""]  # type: ignore[union-attr]
    assert editor.message.text() == "Area 8 cm²"
    editor.drawing.resize(400, 300)
    lines = editor.drawing.lines()
    assert [line.size() for line in lines] == [2, 2, 2, 2]
    width = lines[0].at(1).x() - lines[0].at(0).x()
    height = lines[1].at(0).y() - lines[1].at(1).y()
    assert width == pytest.approx(2 * height)  # to scale, up is up
    assert all(0 <= p.x() <= 400 and 0 <= p.y() <= 300 for line in lines for p in line.toList())
    assert not editor.drawing.grab().toImage().isNull()


def test_the_drawing_follows_the_typing(window: MainWindow, qtbot: QtBot) -> None:
    window.show()
    editor = _editor(window)
    editor.choose(2, 1)
    editor.table.editItem(editor.table.item(2, 1))
    line = editor.table.findChild(QLineEdit)
    assert line is not None
    line.selectAll()
    qtbot.keyClicks(line, "6 cm")
    assert editor.message.text() == "Area 16 cm²"  # a trapezium of 6 and 2 cm
    assert window.document.text == MODEL  # nothing written yet
    qtbot.keyClick(line, Qt.Key.Key_Escape)
    assert editor.message.text() == "Area 8 cm²"
    _type(window, 2, 1, "6 cm")
    assert window.document.text == MODEL.replace("[$w, 2 cm]", "[$w, 6 cm]")
    assert editor.message.text() == "Area 16 cm²"
    window.undo()
    assert window.document.text == MODEL
    assert _editor(window).message.text() == "Area 8 cm²"


def test_a_crossing_is_said_at_once(window: MainWindow) -> None:
    _type(window, 2, 0, "-1 cm")
    editor = _editor(window)
    assert "✖" in editor.message.text() and "cross" in editor.message.text()
    assert editor.drawing.outline is not None and editor.drawing.outline.at is not None
    assert not editor.drawing.grab().toImage().isNull()


@needs_gmsh
def test_the_preview_marks_the_row_at_fault(window: MainWindow, qtbot: QtBot) -> None:
    _type(window, 2, 0, "-1 cm")
    before = window.last_preview
    window.update_preview()
    qtbot.waitUntil(lambda: window.last_preview is not before, timeout=PREVIEW_TIMEOUT_MS)
    editor = _editor(window)
    assert window.form is not None
    assert list(window.form.marked) == [(*PLATE, OUTLINE)]
    headers = [editor.table.verticalHeaderItem(row) for row in range(4)]
    marked = [h for h in headers if h is not None and h.toolTip()]
    assert len(marked) == 1 and "cross" in marked[0].toolTip()


def test_an_arc_makes_the_polygon_a_profile_in_one_step(window: MainWindow, qtbot: QtBot) -> None:
    form = window.form
    _editor(window).choose(1, 2)
    _type(window, 1, 2, "5 cm, 1 cm")
    qtbot.waitUntil(lambda: window.form is not form)
    editor = _editor(window)
    assert window.document.value((*PLATE, "primitive")) == "profile"
    assert (editor.row, editor.table.currentColumn()) == (1, 2)
    assert editor.message.text() == "Area 9.571 cm²"
    form = window.form
    _type(window, 1, 3, "tip")
    assert window.form is form  # a profile stays one
    assert "far: plate.tip" in window.document.text
    window.undo()
    window.undo()
    assert window.document.text == MODEL


def test_corners_are_added_and_removed(window: MainWindow, qtbot: QtBot) -> None:
    editor = _editor(window)
    editor.choose(1)
    qtbot.mouseClick(editor.add_button, Qt.MouseButton.LeftButton, pos=QPoint(3, 3))
    assert editor.table.rowCount() == 5 and editor.row == 2
    assert window.document.value((*PLATE, "points", 2)) == ["4 cm", "1 cm"]
    assert window.document.value(("geometry", "source", "boundaries", "far")) == [
        "plate.side2",
        "plate.side3",
    ]
    assert editor.message.text() == "Area 8 cm²"
    editor.remove_corner()
    assert editor.table.rowCount() == 4
    assert window.document.value(("geometry", "source", "boundaries", "far")) == "plate.side2"
    editor.choose(0)
    editor.remove_corner()
    assert not editor.remove_button.isEnabled()  # three are the least


def test_an_empty_coordinate_is_not_taken(window: MainWindow) -> None:
    _type(window, 1, 1, "")
    assert window.document.text == MODEL
    item = _editor(window).table.item(1, 1)
    assert item is not None and item.text() == "0 cm"


def test_an_open_profile_has_a_button_to_close_it(window: MainWindow) -> None:
    text = MODEL.replace("primitive: polygon", "primitive: profile").replace(
        "        points:\n          - [0 cm, 0 cm]\n",
        "        start: [0 cm, 0 cm]\n        segments:\n",
    )
    for corner in ("[$w, 0 cm]", "[$w, 2 cm]", "[0 cm, 2 cm]"):
        text = text.replace(f"- {corner}", f"- {{to: {corner}}}")
    window.set_document(ModelDocument(text))
    window.select_path(PLATE)
    editor = _editor(window)
    assert "does not close" in editor.message.text()
    assert not editor.close_button.isHidden()
    editor.close_outline()
    assert editor.close_button.isHidden() and editor.message.text() == "Area 8 cm²"


def test_a_shape_is_added_from_the_panel(window: MainWindow) -> None:
    before = window.document.text
    assert window.add_shape("profile")
    assert _editor(window).table.rowCount() == 4
    assert window.document.value((*SHAPES, "profile", "primitive")) == "profile"
    window.undo()
    assert window.document.text == before


@needs_gmsh
def test_a_solid_of_an_outline_is_seen_and_picked(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    text = "schema_version: 2\nname: solid\ngeometry: {space: 3d}\n"
    window.set_document(ModelDocument(text))
    assert window.add_shape("extrude")
    form = window.form
    _type(window, 1, 3, "slope")
    assert window.form is form  # still an extrude
    before = window.last_preview
    window.update_preview()
    qtbot.waitUntil(lambda: window.last_preview is not before, timeout=PREVIEW_TIMEOUT_MS)
    outcome = window.last_preview
    assert outcome is not None and outcome.preview is not None, outcome
    names = {name for face in outcome.preview.faces for name in face.names}
    wanted = {f"extrude.{side}" for side in ("side1", "slope", "side3", "start", "end")}
    assert wanted <= names
    file = window.document.save(tmp_path / "solid.yaml")
    assert ModelDocument.open(file).text == window.document.text


def test_no_title_of_the_table_is_cut(window: MainWindow) -> None:
    window.show()
    table = _editor(window).table
    header = table.horizontalHeader()
    column = table.columnCount() - 1
    table.horizontalHeaderItem(column).setText("Nome do lado, o mais comprido")
    table.resize(360, table.height())
    QApplication.processEvents()
    assert header.sectionSize(column) >= header.sectionSizeHint(column)
