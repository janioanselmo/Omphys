"""The table of values in the form: typed, pasted, read from a file, and undone."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.qt.forms import FormWidget, QuantityEditor
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.value_table import ValuesTable

MODEL = """\
schema_version: 1
name: bar
geometry:
  space: 2d
  regions: [bar]
  boundaries: [hot]
  source:
    shapes: {plate: {primitive: rectangle, size: [1 m, 1 m]}}
    regions: {bar: plate}
    boundaries: {hot: plate.xmin}
mesh: {level: normal}
materials:
  mine: {regions: bar, properties: {thermal_conductivity: 1 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: heat_flux, boundaries: hot, heat_flux: 1 kW/m^2}
studies: {steady: {steps: [{type: stationary}]}}
"""
PROPERTY = ("materials", "mine", "properties", "thermal_conductivity")
FLUX = ("physics", "heat", "boundary_conditions", 0, "heat_flux")


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any]) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.report_error = pytest.fail  # type: ignore[method-assign,assignment]
    main.set_document(ModelDocument(MODEL))
    return main


def _editor(window: MainWindow, path: tuple[Any, ...]) -> QuantityEditor:
    form = window.settings.form
    assert isinstance(form, FormWidget)
    editor = form.editors[path]
    assert isinstance(editor, QuantityEditor)
    return editor


def _table(window: MainWindow, path: tuple[Any, ...], node: int) -> ValuesTable:
    """Choose *table* in the box of a field."""
    window.select_path(path[:node])
    editor = _editor(window, path)
    editor.mode.setCurrentIndex(editor.mode.findData(editor.TABLE))
    editor.mode.activated.emit(editor.mode.currentIndex())
    assert editor.table is not None and not editor.table.isHidden()
    return editor.table


def _copy(text: str) -> None:
    QApplication.clipboard().setText(text)


def test_paste_a_property_and_undo_it(window: MainWindow) -> None:
    before = window.document.text
    table = _table(window, PROPERTY, 2)
    assert window.document.text == before, "nothing is written until there is a table"
    _copy("T (K)\tk (W/(m*K))\n293\t1,5\n393\t2,25\n")
    table.paste_button.click()
    assert window.document.value(PROPERTY) == {
        "table": {
            "temperature": ["293 K", "393 K"],
            "value": ["1.5 W/(m*K)", "2.25 W/(m*K)"],
        }
    }
    assert table.units[0].unit() == "K" and table.message.text() == "2 rows read."
    window.undo()
    assert window.document.text == before
    assert _editor(window, PROPERTY).current_mode() == "value"


def test_what_is_refused_leaves_the_rows(window: MainWindow) -> None:
    table = _table(window, PROPERTY, 2)
    _copy("20\t1\n30\t2")
    assert table.paste()
    assert "Temperature in °C" in table.message.text(), "no unit was given: it says which"
    text = window.document.text
    _copy("20\t1\n30\tabc")
    assert not table.paste()
    assert 'Line 2: "abc" is not a number' in table.message.text()
    assert table.rows == (("20", "1"), ("30", "2")) and window.document.text == text


def test_type_in_the_rows(window: MainWindow) -> None:
    table = _table(window, FLUX, 4)
    assert table.variable.itemData(0) == "time"
    assert table.units[1].unit() == "kW/m^2", "that of the value there was"
    for row, cells in enumerate((("0", "1,5"), ("60", "2"))):
        for column, text in enumerate(cells):
            item = table.table.item(row, column)
            assert item is not None
            item.setText(text)
            if (row, column) == (1, 0):
                assert table.pending and "Row 2 needs both" in table.message.text()
    flux = window.document.value(FLUX)
    assert flux == {"table": {"time": ["0 s", "60 s"], "value": ["1.5 kW/m^2", "2 kW/m^2"]}}
    table = _editor(window, FLUX).table  # type: ignore[assignment]
    table.units[0].set_unit("min")
    assert window.document.value(FLUX)["table"]["time"] == ["0 min", "1 min"]
    table.table.selectRow(1)
    table._empty()
    assert table.pending and table.rows == (("0", "1.5"),)
    assert window.document.value(FLUX)["table"]["time"] == ["0 min", "1 min"], "still whole there"


def test_ctrl_v_pastes_rows_or_one_number(window: MainWindow, qtbot: QtBot) -> None:
    table = _table(window, FLUX, 4)
    _copy("0;1\n5;2\n")
    table.table.setCurrentCell(0, 0)
    qtbot.keyClick(table.table, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert table.rows == (("0", "1"), ("5", "2"))
    _copy("3,5")
    table.table.setCurrentCell(1, 1)
    qtbot.keyClick(table.table, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert table.rows == (("0", "1"), ("5", "3.5"))


def test_read_a_file_and_keep_what_is_beside(window: MainWindow, tmp_path: Path) -> None:
    window.document.set_value(
        PROPERTY,
        ModelDocument(
            "a: {table: {temperature: [1 K, 2 K], value: [1 W/(m*K), 2 W/(m*K)]},"
            " extrapolation: error, reference: R}\n"
        ).value(("a",)),
    )
    window.refresh()
    window.select_path(PROPERTY[:2])
    editor = _editor(window, PROPERTY)
    assert editor.current_mode() == "table"
    table = editor.table
    assert table is not None and table.rows == (("1", "1"), ("2", "2"))
    file = tmp_path / "k.csv"
    file.write_text("T (degC),k\n20,0.5\n30,0.75\n", encoding="utf-8")
    table.ask_file = lambda: file
    table.file_button.click()
    value = window.document.value(PROPERTY)
    assert value["table"]["temperature"] == ["20 degC", "30 degC"]
    assert (value["extrapolation"], value["reference"]) == ("error", "R")
    table.ask_file = lambda: None
    assert not table.read_file()


def test_mixed_units_stay_as_yaml(window: MainWindow) -> None:
    window.document.set_value(
        PROPERTY,
        ModelDocument(
            "a: {table: {temperature: [1 K, 2 degC], value: [1 W/(m*K), 2 W/(m*K)]}}\n"
        ).value(("a",)),
    )
    window.refresh()
    window.select_path(PROPERTY[:2])
    assert _editor(window, PROPERTY).current_mode() == "yaml"


def test_no_table_where_none_is_taken(window: MainWindow) -> None:
    window.select_path(("mesh",))
    form = window.settings.form
    assert isinstance(form, FormWidget)
    quantities = [e for e in form.editors.values() if isinstance(e, QuantityEditor)]
    assert all(e.table is None for e in quantities)
