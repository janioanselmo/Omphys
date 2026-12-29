"""The tables of the sides and of the interfaces, in the form of the geometry."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QToolButton
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry_tables import BOUNDARIES, INTERFACES, SIDES
from omphys_gui.model.validation import Finding, Severity
from omphys_gui.qt.forms import YamlEditor
from omphys_gui.qt.geometry_tables import InterfacesEditor, SidesEditor
from omphys_gui.qt.main_window import MainWindow

LAYERS = """\
name: layers
geometry:
  space: 2d
  regions: [core, shell, cap]
  boundaries: []
  interfaces:
    joint: {between: [core, shell]}   # from the core
  source: {cad: layers.step}
"""


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any], examples: Path) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.errors = []  # type: ignore[attr-defined]
    main.report_error = main.errors.append  # type: ignore[attr-defined, method-assign]
    qtbot.addWidget(main)
    main.open_file(examples / "thermal" / "heated_plate" / "model.yaml")
    main.select_path(("geometry",))
    main.show()
    main.activateWindow()
    return main


def sides(window: MainWindow) -> SidesEditor:
    assert window.form is not None
    editor = window.form.editor(SIDES)
    assert isinstance(editor, SidesEditor)
    return editor


def interfaces(window: MainWindow) -> InterfacesEditor:
    assert window.form is not None
    editor = window.form.editor(INTERFACES)
    assert isinstance(editor, InterfacesEditor)
    return editor


def shown(editor: SidesEditor | InterfacesEditor) -> list[list[str]]:
    columns = range(editor.table.columnCount() - 1)
    rows = range(editor.table.rowCount())
    return [[editor.box(row, column).currentText() for column in columns] for row in rows]


def pick(editor: SidesEditor | InterfacesEditor, row: int, column: int, choice: str) -> None:
    """Choose in a list, as the user does."""
    box = editor.box(row, column)
    index = box.findData(choice)
    assert index >= 0, choice
    box.setCurrentIndex(index)
    box.activated.emit(index)


def write(qtbot: QtBot, editor: SidesEditor | InterfacesEditor, row: int, name: str) -> None:
    line = editor.box(row, 0).lineEdit()
    assert line is not None
    line.setFocus()
    qtbot.waitUntil(line.hasFocus, timeout=5_000)
    line.selectAll()
    qtbot.keyClicks(line, name)
    qtbot.keyClick(line, Qt.Key.Key_Return)


def test_the_sides_are_a_table_of_lists(window: MainWindow) -> None:
    editor = sides(window)
    assert shown(editor) == [["heated_face", "ymin (bottom)"], ["cooled_face", "ymax (top)"]]
    box = editor.box(0, 1)
    assert [box.itemData(i) for i in range(box.count())] == ["xmin", "xmax", "ymin", "ymax"]
    assert box.accessibleName() == "Side of heated_face"
    assert editor.box(0, 0).isEditable() and not box.isEditable()


def test_a_choice_is_one_change_to_undo(window: MainWindow) -> None:
    before = window.document.text
    pick(sides(window), 0, 1, "xmax")
    assert window.document.value((*SIDES, "heated_face")) == "xmax"
    assert "# the ends (xmin, xmax) are insulated" in window.document.text
    after = window.document.text
    window.undo()
    assert window.document.text == before
    assert shown(sides(window))[0][1] == "ymin (bottom)"
    window.redo()
    assert window.document.text == after


def test_a_new_name_is_one_change_too(qtbot: QtBot, window: MainWindow) -> None:
    before = window.document.text
    write(qtbot, sides(window), 0, "hot")
    assert "heated_face" not in str(window.document.data)
    assert window.form is not None
    names = window.form.editor(BOUNDARIES)
    assert names is not None and names.line.text() == "hot, cooled_face"  # type: ignore[attr-defined]
    window.undo()
    assert window.document.text == before


def test_a_name_that_starts_as_another_stays_as_typed(qtbot: QtBot, window: MainWindow) -> None:
    write(qtbot, sides(window), 0, "cooled")
    assert window.document.value(BOUNDARIES) == ["cooled", "cooled_face"]


def test_a_name_refused_leaves_the_one_before(qtbot: QtBot, window: MainWindow) -> None:
    window.set_document(ModelDocument(LAYERS))
    window.select_path(("geometry",))
    before = window.document.text
    window.document.set_value(BOUNDARIES, "wall")
    window._document_changed()
    before = window.document.text
    editor = interfaces(window)
    write(qtbot, editor, 0, "wall")
    assert "taken" in window.errors[0]  # type: ignore[attr-defined]
    assert window.document.text == before and shown(editor)[0][0] == "joint"
    line = editor.box(0, 0).lineEdit()
    assert line is not None
    line.clear()
    line.editingFinished.emit()
    assert line.text() == "joint", "an empty name is not one"


def test_rows_with_the_keyboard(qtbot: QtBot, window: MainWindow) -> None:
    before = window.document.text
    editor = sides(window)
    editor.add_button.setFocus()
    qtbot.waitUntil(editor.add_button.hasFocus, timeout=5_000)
    qtbot.keyClick(editor.add_button, Qt.Key.Key_Space)
    assert shown(editor)[2] == ["boundary", "xmin (left)"]
    focus = QApplication.focusWidget()
    assert focus is not None
    assert focus in (editor.box(2, 0), editor.box(2, 0).lineEdit())
    qtbot.keyClicks(focus, "end")
    qtbot.keyClick(focus, Qt.Key.Key_Tab)  # on to the side of the same row
    assert QApplication.focusWidget() is editor.box(2, 1)
    assert window.document.value((*SIDES, "end")) == "xmin"
    assert window.document.value(BOUNDARIES) == ["heated_face", "cooled_face", "end"]
    remove = editor.table.cellWidget(2, 2)
    assert isinstance(remove, QToolButton) and remove.accessibleName() == "Remove xmin from end"
    remove.click()
    assert window.document.data == ModelDocument(before).data
    assert len(shown(editor)) == 2


def test_the_wheel_over_a_list_changes_nothing(window: MainWindow) -> None:
    before = window.document.text
    box = sides(window).box(0, 1)
    middle = QPointF(box.rect().center())
    turn = QWheelEvent(
        middle,
        box.mapToGlobal(middle),
        QPoint(0, 0),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(box, turn)
    assert box.currentData() == "ymin" and window.document.text == before


def test_a_problem_marks_its_row(window: MainWindow) -> None:
    assert window.form is not None
    window.form.mark((Finding(Severity.ERROR, "no such side", (*SIDES, "cooled_face")),))
    header = sides(window).table.verticalHeaderItem(1)
    assert header is not None and header.text() == "✖ 2" and "no such side" in header.toolTip()


def test_every_side_named_leaves_none_to_add(window: MainWindow) -> None:
    editor = sides(window)
    editor.add_row()
    editor.add_row()
    assert not editor.add_button.isEnabled()
    assert editor.add_button.toolTip() == "Every side has a boundary."


def test_another_primitive_has_other_sides(qtbot: QtBot, window: MainWindow) -> None:
    window._form_edited(("geometry", "source", "primitive"), "disk")
    qtbot.waitUntil(
        lambda: sides(window).sides == ("outer",) and sides(window).isVisible(), timeout=5_000
    )
    assert shown(sides(window))[0] == ["heated_face", "ymin (bottom)"], "what it had is seen"


def test_the_interfaces(qtbot: QtBot, window: MainWindow) -> None:
    editor = interfaces(window)
    assert not editor.add_button.isEnabled() and editor.message.isVisible()
    assert editor.table.isHidden() and "two regions" in editor.message.text()
    window.set_document(ModelDocument(LAYERS))
    window.select_path(("geometry",))
    editor = interfaces(window)
    assert shown(editor) == [["joint", "core", "shell"]]
    pick(editor, 0, 1, "shell")
    assert shown(editor) == [["joint", "shell", "core"]], "the two change places"
    editor.add_row()
    assert shown(editor)[1] == ["core_cap", "core", "cap"]
    write(qtbot, editor, 1, "lid")
    assert list(window.document.value(INTERFACES)) == ["joint", "lid"]
    editor.remove_row(0)
    assert shown(editor) == [["lid", "core", "cap"]]


def test_what_a_table_cannot_hold_is_a_text(window: MainWindow) -> None:
    text = LAYERS.replace("[core, shell]}", "[core, shell], why: x}")
    window.set_document(ModelDocument(text))
    window.select_path(("geometry",))
    assert window.form is not None
    editor = window.form.editor(INTERFACES)
    assert isinstance(editor, YamlEditor) and "why: x" in editor.text.toPlainText()
    assert window.document.text == text
