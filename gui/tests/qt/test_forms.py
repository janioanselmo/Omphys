from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.forms import REMOVE, FieldKind, FieldSpec, form_at
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.validation import Finding, Severity
from omphys_gui.qt.forms import (
    ChoiceEditor,
    FormWidget,
    NamesEditor,
    QuantityEditor,
    TextEditor,
    YamlEditor,
)
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.panels import UnitBox


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any], examples: Path) -> MainWindow:
    main = MainWindow(schema=complete_schema)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    assert main.open_file(examples / "bio" / "muscle_slab" / "model.yaml")
    return main


def test_every_physics_condition_and_source_form_builds(
    qtbot: QtBot, complete_schema: dict[str, Any]
) -> None:
    index = SchemaIndex(complete_schema)
    kinds = index.definitions["PhysicsDoc"]["properties"]["type"]["enum"]
    built = 0
    for kind in kinds:
        for group in ("boundary_conditions", "sources"):
            base = {"geometry": {"boundaries": ["l"]}, "physics": {"p": {"type": kind}}}
            raw, _ = index.raw_at(
                {**base, "physics": {"p": {"type": kind, group: [{}]}}}, ("physics", "p", group, 0)
            )
            for name in index.variants(raw):
                data = {**base, "physics": {"p": {"type": kind, group: [{"type": name}]}}}
                spec = form_at(index, data, ("physics", "p", group, 0))
                form = FormWidget(spec, lambda path: None, lambda picks: ("l",))
                qtbot.addWidget(form)
                assert set(form.editors) == {
                    s.path for s in spec.walk() if s.kind is not FieldKind.GROUP
                }
                built += 1
    assert built >= 40


def test_selecting_a_condition_shows_its_form_and_edits_reach_the_text(
    window: MainWindow, qtbot: QtBot
) -> None:
    path = ("physics", "tissue", "boundary_conditions", 0)
    window.select_path(path)
    form = window.form
    assert form is not None
    editor = form.editor((*path, "heat_transfer_coefficient"))
    assert isinstance(editor, QuantityEditor)
    assert editor.number.text() == "10"
    assert editor.unit.currentText() == "W/(m^2*K)"
    editor.number.setText("15")
    editor.number.editingFinished.emit()
    assert "heat_transfer_coefficient: 15 W/(m^2*K)" in window.document.text
    assert "heat_transfer_coefficient: 15 W/(m^2*K)" in window.yaml_editor.toPlainText()
    assert window.isWindowModified()
    assert window.form is form  # an edit that keeps the shape keeps the form


def test_changing_the_type_rebuilds_the_form(window: MainWindow, qtbot: QtBot) -> None:
    path = ("physics", "tissue", "boundary_conditions", 0)
    window.select_path(path)
    assert window.form is not None
    kind = window.form.editor((*path, "type"))
    assert isinstance(kind, ChoiceEditor)
    kind.choose("heat_flux")
    qtbot.waitUntil(
        lambda: window.form is not None and window.form.editor((*path, "type")) is not kind,
        timeout=3000,
    )
    assert window.document.value((*path, "type")) == "heat_flux"
    assert window.document.value((*path, "external_temperature")) is None
    assert window.form.editor((*path, "boundaries")) is not None
    labels = [window.tree_model.itemFromIndex(window.tree.currentIndex()).text()]
    assert labels == ["1. Heat flux"]


def test_a_flag_choice_reads_quoted_and_plain_values(qtbot: QtBot) -> None:
    spec = FieldSpec("f", ("f",), FieldKind.CHOICE, "F", default="true", choices=(True, False))
    editor = ChoiceEditor(spec)
    qtbot.addWidget(editor)
    shown = [editor.combo.itemText(k) for k in range(editor.combo.count())]
    assert shown[0].endswith("(Yes)")
    assert shown[1:] == ["Yes", "No"]
    for value in ("false", False):
        editor.set_value(value)
        assert editor.combo.currentText() == "No"
    assert editor.combo.count() == 3
    with qtbot.waitSignal(editor.committed) as signal:
        editor.choose(True)
    assert signal.args == [True]


def test_what_is_folded_away_says_what_it_has(window: MainWindow, qtbot: QtBot) -> None:
    path = ("physics", "tissue")
    window._form_edited((*path, "discretization"), REMOVE)
    window.select_path(path)
    assert window.form is not None
    (fold,) = window.form.folds
    assert fold.button.text() == "Advanced" and not fold.button.isChecked()
    assert fold.inside.isHidden() and "Discretization" in fold.button.toolTip()
    fold.button.click()
    assert not fold.inside.isHidden()
    window._form_edited((*path, "discretization", "degree"), 2)
    fold.button.click()
    assert fold.inside.isHidden() and "Discretization" in fold.button.text()
    window.select_path(("materials", "muscle"))
    window.select_path(path)
    assert not window.form.folds[0].inside.isHidden()  # it is filled in: it opens


def test_a_problem_in_a_fold_opens_it_and_so_does_going_to_a_field(
    window: MainWindow, qtbot: QtBot
) -> None:
    path = ("physics", "tissue")
    window._form_edited((*path, "discretization"), REMOVE)
    window.select_path(path)
    assert window.form is not None
    (fold,) = window.form.folds
    degree = (*path, "discretization", "degree")
    window.form.mark([Finding(Severity.ERROR, "no such degree", degree)])
    assert not fold.inside.isHidden() and fold.button.text().startswith("✖")
    fold.button.click()
    window.form.mark([Finding(Severity.ERROR, "no such degree", degree)])
    assert fold.inside.isHidden()  # closed by hand: it stays so, with the sign
    window.form.mark([])
    assert window.form.widget_of(degree) is not None and not fold.inside.isHidden()


def test_unit_box_converts_the_number(qtbot: QtBot) -> None:
    spec = FieldSpec("t", ("t",), FieldKind.QUANTITY, "T", unit="K", varies_in=("time",))
    editor = QuantityEditor(spec)
    qtbot.addWidget(editor)
    editor.set_value("25 degC")
    with qtbot.waitSignal(editor.committed) as signal:
        editor.unit.setCurrentText("K")
    assert editor.number.text() == "298.15"
    assert signal.args == ["298.15 K"]
    editor.set_value({"expression": "20[degC] + t*1[K/s]"})
    assert editor.current_mode() == "expression"
    assert editor.expression.text().startswith("20[degC]")
    editor.set_value({"table": {"time": ["0 s"], "value": ["1 K"]}})
    assert editor.current_mode() == "yaml"


def test_a_temperature_starts_in_degrees_celsius(qtbot: QtBot) -> None:
    spec = FieldSpec("temperature", ("t",), FieldKind.QUANTITY, "T", unit="K")
    editor = QuantityEditor(spec)
    qtbot.addWidget(editor)
    editor.set_value(None)
    assert editor.unit.currentText() == "\N{DEGREE SIGN}C"
    editor.number.setText("36,5")
    editor.number.editingFinished.emit()
    assert editor.value == "36.5 degC"  # as the model file writes it
    editor.unit.setCurrentText("K")
    assert editor.value == "309.65 K"
    editor.set_value("300 K")  # a model that has kelvins keeps them
    assert (editor.number.text(), editor.unit.currentText()) == ("300", "K")


def test_a_difference_of_temperature_keeps_its_kelvins(qtbot: QtBot) -> None:
    spec = FieldSpec("tolerance", ("t",), FieldKind.QUANTITY, "Tolerance", unit="K")
    editor = QuantityEditor(spec)
    qtbot.addWidget(editor)
    editor.set_value("5 K")
    editor.unit.set_unit("degC")
    assert editor.value == "5 degC"  # which the engine reads as a difference too
    editor.unit.set_unit("degF")
    assert editor.value == "9 degF"


def _pressure(qtbot: QtBot) -> QuantityEditor:
    editor = QuantityEditor(FieldSpec("pressure", ("p",), FieldKind.QUANTITY, "P", unit="Pa"))
    qtbot.addWidget(editor)
    editor.set_value("1 kPa")
    return editor


def test_a_unit_typed_letter_by_letter_converts_the_number(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Between kPa and MPa there are M and MP, which would leave 1 MPa."""
    editor = _pressure(qtbot)
    line = editor.unit.lineEdit()
    assert line is not None
    monkeypatch.setattr(line, "hasFocus", lambda: True)
    committed: list[object] = []
    editor.committed.connect(committed.append)
    line.selectAll()
    qtbot.keyClicks(line, "MPa")
    assert editor.unit.unit() == "MPa" and editor.number.text() == "0.001"
    assert committed == ["0.001 MPa"]
    editor.unit.set_unit("kPa")
    assert editor.value == "1 kPa"  # and no figure is lost on the way back


def test_a_unit_that_does_not_fit_leaves_the_number_and_goes_to_the_check(qtbot: QtBot) -> None:
    editor = _pressure(qtbot)
    editor.unit.setCurrentText("kg")
    assert editor.value == "1 kg"  # the check says at the field what it takes
    editor.unit.set_unit("Pa")
    assert editor.value == "1000 Pa"  # from the last unit that did


def test_the_other_units_come_after_more(qtbot: QtBot) -> None:
    editor = _pressure(qtbot)
    box = editor.unit

    def listed() -> list[str]:
        return [box.itemText(i) for i in range(box.count()) if box.itemText(i)]

    assert listed() == ["MPa", "kPa", "Pa", "GPa", "bar", "More units..."]
    box.activated.emit(box.count() - 1)
    assert box.unit() == "kPa" and "psi" in listed() and "More units..." not in listed()
    mercury = next(i for i, text in enumerate(listed()) if text.startswith("mmHg"))
    assert "133.322 Pa" in listed()[mercury]  # it says which one it is
    place = box.findData("mmHg")
    box.setCurrentIndex(place)
    box.activated.emit(place)
    assert box.currentText() == "mmHg" == box.unit()


def test_what_is_typed_finds_a_unit(qtbot: QtBot) -> None:
    editor = _pressure(qtbot)
    box = editor.unit
    finder = box.completer()
    assert finder is not None
    finder.setCompletionPrefix("Hg")
    found = {finder.setCurrentRow(i) and finder.currentCompletion() for i in range(2)}
    assert {str(text).split(" ")[0] for text in found} == {"mmHg", "inHg"}


def test_names_editor_picks_from_the_geometry(qtbot: QtBot) -> None:
    spec = FieldSpec("boundaries", ("b",), FieldKind.NAMES, "Boundaries", picks="boundaries")
    editor = NamesEditor(spec, lambda picks: ("left", "right"))
    qtbot.addWidget(editor)
    editor.set_value("left")
    assert editor.choices() == ("left", "right")
    with qtbot.waitSignal(editor.committed) as signal:
        editor.toggle("right", True)
    assert signal.args == [["left", "right"]]
    with qtbot.waitSignal(editor.committed) as signal:
        editor.toggle("left", False)
    assert signal.args == ["right"]


def test_text_and_yaml_editors(qtbot: QtBot) -> None:
    text = TextEditor(FieldSpec("m", ("m",), FieldKind.TEXT, "M", allows_number=True))
    qtbot.addWidget(text)
    text.set_value("1 mm")
    with qtbot.waitSignal(text.committed) as signal:
        text.line.setText("2")
        text.line.editingFinished.emit()
    assert signal.args == [2]
    with qtbot.waitSignal(text.committed) as signal:
        text.line.setText("")
        text.line.editingFinished.emit()
    assert signal.args == [REMOVE]
    block = YamlEditor(FieldSpec("e", ("e",), FieldKind.YAML, "E"))
    qtbot.addWidget(block)
    block.set_value({"a": [1, 2]})
    block.text.setPlainText("a: [1, 2, 3]\n")
    with qtbot.waitSignal(block.committed) as signal:
        block.read()
    assert signal.args[0] == {"a": [1, 2, 3]}
    for wrong in ("a: [", "a: !!float abc"):
        block.error.setVisible(False)
        block.text.setPlainText(wrong)
        block.read()
        assert block.error.isVisibleTo(block)


def test_physics_form_of_the_pde_example(
    qtbot: QtBot, complete_schema: dict[str, Any], examples: Path
) -> None:
    main = MainWindow(schema=complete_schema)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.open_file(examples / "pde" / "manufactured" / "model.yaml")
    name = next(iter(main.document.value(("physics",))))
    main.select_path(("physics", name))
    assert main.form is not None
    assert isinstance(main.form.editor(("physics", name, "equation")), YamlEditor)


def test_the_schema_loads_in_a_worker(qtbot: QtBot) -> None:
    main = MainWindow(ModelDocument("name: x\nphysics: {}\n"))
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    qtbot.waitUntil(lambda: main.schema_index is not None, timeout=60_000)
    main.select_path(())
    assert main.form is not None


@pytest.mark.parametrize("scale", [1.0, 1.5])
def test_the_whole_unit_shows_with_any_font(qtbot: QtBot, scale: float) -> None:
    editor = QuantityEditor(FieldSpec("h", ("h",), FieldKind.QUANTITY, "h", unit="W/(m^2*K)"))
    qtbot.addWidget(editor)
    font = editor.font()
    font.setPointSizeF(font.pointSizeF() * scale)
    editor.setFont(font)
    editor.set_value("5 K")
    editor.show()
    editor.resize(editor.minimumSizeHint())
    line = editor.unit.lineEdit()
    assert line is not None
    narrow = editor.unit.minimumSizeHint().width()
    for unit in ("W/(m^2*K)", "kW/(m^2*K)"):
        editor.set_value(f"5 {unit}")
        qtbot.waitUntil(lambda: editor.unit.width() >= editor.unit.minimumSizeHint().width())
        assert line.width() > line.fontMetrics().horizontalAdvance(unit)
        assert line.cursorPosition() == 0
    assert editor.unit.minimumSizeHint().width() > narrow
    editor.set_value("5 " + "kg*m/s^2*" * 20 + "K")
    widest = line.fontMetrics().averageCharWidth() * UnitBox.LONGEST
    assert editor.unit.minimumSizeHint().width() < 2 * widest  # it does not push the form
