"""The table of the zones with smaller cells, in the form of the mesh."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.refinement_table import REFINEMENTS
from omphys_gui.model.validation import Finding, Severity, ValidationResult
from omphys_gui.qt.forms import YamlEditor
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.refinement_table import RefinementsEditor

PLATE = """\
schema_version: 2
name: plate
geometry:
  space: 2d
  regions: [plate]
  boundaries: [hole, edge]
mesh:
  max_size: 1 cm
  refinements:
    around: {boundaries: hole, size: 1 mm, transition: 5 mm}   # by hand
"""


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any]) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    errors: list[str] = []
    main.report_error = errors.append  # type: ignore[method-assign]
    main.errors = errors  # type: ignore[attr-defined]
    main.set_document(ModelDocument(PLATE))
    main.select_path(("mesh",))
    return main


def _table(window: MainWindow) -> RefinementsEditor:
    assert window.form is not None
    editor = window.form.editor(REFINEMENTS)
    assert isinstance(editor, RefinementsEditor)
    return editor


def test_a_row_is_added_changed_and_taken_out(window: MainWindow, qtbot: QtBot) -> None:
    table = _table(window)
    assert table.box(0, 0).currentText() == "hole" and "around" in table.box(0, 0).toolTip()
    assert (table.line(0, 1).text(), table.line(0, 2).text()) == ("1 mm", "5 mm")
    table.add_button.click()
    new = (*REFINEMENTS, "refinement")
    assert window.document.value(new) == {"boundaries": "edge", "size": "0.25 cm"}
    size = table.line(1, 1)
    size.setFocus()
    size.selectAll()
    qtbot.keyClicks(size, "2 mm")
    qtbot.keyClick(size, Qt.Key.Key_Return)
    assert window.document.value((*new, "size")) == "2 mm"
    box = table.box(1, 0)
    box.setCurrentIndex(box.findData("plate"))
    box.activated.emit(box.currentIndex())
    assert window.document.value(new) == {"size": "2 mm", "regions": "plate"}
    window.undo()
    assert window.document.value(new) == {"boundaries": "edge", "size": "2 mm"}  # one step each
    _table(window).remove_row(1)
    assert window.document.text == PLATE


def test_what_is_not_a_place_or_a_size_does_not_stay(window: MainWindow, qtbot: QtBot) -> None:
    table = _table(window)
    line = table.box(0, 0).lineEdit()
    assert line is not None
    line.selectAll()
    qtbot.keyClicks(line, "nowhere")
    qtbot.keyClick(line, Qt.Key.Key_Return)
    assert "nowhere is not a region" in window.errors[-1]  # type: ignore[attr-defined]
    assert table.box(0, 0).currentText() == "hole"
    size = table.line(0, 1)
    size.selectAll()
    qtbot.keyClick(size, Qt.Key.Key_Delete)
    qtbot.keyClick(size, Qt.Key.Key_Return)
    assert size.text() == "1 mm"
    assert window.document.text == PLATE


def test_a_zone_with_a_distance_stays_a_text(window: MainWindow) -> None:
    window.set_document(ModelDocument(PLATE.replace("transition", "distance")))
    window.select_path(("mesh",))
    assert window.form is not None
    editor = window.form.editor(REFINEMENTS)
    assert isinstance(editor, YamlEditor) and "distance: 5 mm" in editor.text.toPlainText()


def test_a_geometry_that_lacks_leads_to_create(window: MainWindow, qtbot: QtBot) -> None:
    window.set_document(ModelDocument("schema_version: 2\nname: a\ngeometry: {space: 3d}\n"))
    window.show()
    window.activateWindow()
    window.select_path(("geometry",))
    finding = Finding(Severity.MISSING, "Add a shape", ("geometry", "source"))
    window._validated(window._generation, ValidationResult((finding,), 0.1))
    window.go_to_problem(window.problems.rows[0])
    qtbot.waitUntil(window.geometry_bar.buttons["create"].hasFocus)
