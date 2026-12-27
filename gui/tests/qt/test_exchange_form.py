"""The fields of what a co-simulation reads, writes and how it is exchanged, in the window."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import KeyPath
from omphys_gui.model.exchange_edit import DATA, GIVEN, SENDS
from omphys_gui.model.validation import validate
from omphys_gui.qt.forms import (
    BooleanEditor,
    ChoiceEditor,
    FieldEditor,
    SuggestionEditor,
    TextEditor,
)
from omphys_gui.qt.main_window import MainWindow

pytest.importorskip("omphys_cosim")

WET = ("co_simulation", "interfaces", "wet")
READ, WRITE = (*WET, "read"), (*WET, "write")


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any], examples: Path) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.errors = []  # type: ignore[attr-defined]
    main.report_error = main.errors.append  # type: ignore[attr-defined, method-assign]
    main.show()
    assert main.open_file(examples / "cosim" / "stirred_tank" / "model.yaml")
    main.select_path(WET)
    return main


def _editor(window: MainWindow, path: KeyPath) -> FieldEditor:
    assert window.form is not None
    editor = window.form.editor(path)
    assert editor is not None, path
    return editor


def _press(window: MainWindow, qtbot: QtBot, group: KeyPath) -> None:
    old = window.form
    assert old is not None
    QTest.keyClick(old.buttons[group], Qt.Key.Key_Space)
    qtbot.waitUntil(lambda: window.form is not old)


def _type(window: MainWindow, qtbot: QtBot, path: KeyPath, text: str) -> None:
    old, editor = window.form, _editor(window, path)
    assert isinstance(editor, TextEditor | SuggestionEditor)
    editor.line.setText(text)
    editor.line.editingFinished.emit()
    if DATA in path:
        qtbot.waitUntil(lambda: window.form is not old)


def _choose(window: MainWindow, qtbot: QtBot, path: KeyPath, value: str) -> None:
    old, editor = window.form, _editor(window, path)
    assert isinstance(editor, ChoiceEditor)
    editor.choose(value)
    qtbot.waitUntil(lambda: window.form is not old)


def test_an_entry_from_the_keyboard_and_back(window: MainWindow, qtbot: QtBot) -> None:
    texts = [window.document.text]
    window.activateWindow()
    _press(window, qtbot, WRITE)
    name = _editor(window, (*WRITE, DATA, 1))
    qtbot.waitUntil(lambda: QApplication.focusWidget() is name.main)  # ready to be typed
    texts.append(window.document.text)
    _type(window, qtbot, (*WRITE, DATA, 1), "Force")
    texts.append(window.document.text)
    _choose(window, qtbot, (*WRITE, SENDS, 1), "flux")
    texts.append(window.document.text)
    _type(window, qtbot, (*WRITE, "Force", "flux"), "heat_flow")
    texts.append(window.document.text)
    _choose(window, qtbot, (*WRITE, GIVEN, 1), "density")
    assert "        Force: {flux: heat_flow, density: true}\n" in window.document.text
    errors = validate(window.document.text, window.document.base_folder).errors
    assert [f.path[-1] for f in errors] == ["configuration"]  # whose file has no such data
    last = window.document.text
    for text in reversed(texts):
        window.undo()
        assert window.document.text == text
    for _ in texts:
        window.redo()
    assert window.document.text == last
    _press(window, qtbot, (*WRITE, "Force"))
    form = window.form
    assert window.document.text == texts[0] and form is not None
    qtbot.waitUntil(lambda: QApplication.focusWidget() is form.buttons[WRITE])


def test_the_tab_key_goes_on_after_a_new_name(window: MainWindow, qtbot: QtBot) -> None:
    window.activateWindow()
    old, line = window.form, _editor(window, (*READ, DATA, 0)).main
    assert isinstance(line, QLineEdit)
    line.setFocus()
    qtbot.waitUntil(lambda: QApplication.focusWidget() is line)
    line.selectAll()
    QTest.keyClicks(line, "Bath")
    QTest.keyClick(line, Qt.Key.Key_Tab)
    qtbot.waitUntil(lambda: window.form is not old)
    qtbot.waitUntil(
        lambda: QApplication.focusWidget() is _editor(window, (*READ, "Bath", "name")).main
    )


def test_a_refused_name_gives_back_the_one_it_has(window: MainWindow, qtbot: QtBot) -> None:
    before = window.document.text
    _type(window, qtbot, (*READ, DATA, 0), "")
    assert window.errors and window.document.text == before  # type: ignore[attr-defined]
    name = _editor(window, (*READ, DATA, 0))
    assert isinstance(name, TextEditor) and name.line.text() == "Water-Temperature"


def test_the_flags_and_the_unit(window: MainWindow) -> None:
    before = window.document.text
    entry = (*READ, "Water-Temperature")
    unit, nodal = _editor(window, (*entry, "unit")), _editor(window, (*entry, "nodal"))
    assert isinstance(unit, SuggestionEditor) and isinstance(nodal, BooleanEditor)
    unit.box.setCurrentIndex(unit.box.findText("degC"))
    unit.box.activated.emit(unit.box.currentIndex())
    nodal.box.click()
    assert "{name: T_water, unit: degC, nodal: true}" in window.document.text
    nodal.box.click()
    unit.line.setText("K")
    unit.line.editingFinished.emit()
    assert window.document.text == before


def test_a_problem_is_shown_at_the_field_and_in_the_list(window: MainWindow) -> None:
    path = (*READ, "Water-Temperature", "unit")
    window.document.set_value(path, "foo")
    window._show_findings(validate(window.document.text).findings)
    assert window.form is not None and path in window.form.marked
    [row] = [row for row in window.problems.rows if row.path == path]
    line = window.document.text.splitlines()[(row.line or 0) - 1]
    assert "Water-Temperature" in line
    assert "foo" in (_editor(window, path).main or window).accessibleDescription()


def test_an_entry_edited_in_the_yaml_tab_shows_in_the_fields(window: MainWindow) -> None:
    text = window.yaml_editor.toPlainText()
    window.yaml_editor.setPlainText(text.replace("unit: K}", "unit: degC, vector: true}"))
    window.refresh()
    entry = (*READ, "Water-Temperature")
    assert _editor(window, (*entry, "unit")).value == "degC"
    vector = _editor(window, (*entry, "vector"))
    assert isinstance(vector, BooleanEditor) and vector.box.isChecked()
