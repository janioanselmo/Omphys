"""Adding, renaming and removing nodes of the model in the window, without the YAML tab."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from PySide6.QtCore import QModelIndex, QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMenu, QWidget
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import NEW_MODEL, KeyPath, ModelDocument
from omphys_gui.model.exchange_edit import DATA
from omphys_gui.model.library import library_materials
from omphys_gui.model.validation import validate
from omphys_gui.qt.forms import (
    ChoiceEditor,
    ListEditor,
    NamesEditor,
    QuantityEditor,
    TextEditor,
    YamlEditor,
)
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.materials import MaterialDialog
from omphys_gui.qt.search import SearchDialog

WALL = NEW_MODEL.replace("regions: []", "regions: [wall]").replace("ies: []", "ies: [hot, cold]")


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any]) -> MainWindow:
    main = MainWindow(
        ModelDocument(WALL), schema=complete_schema, live_validation=False, render_3d=False
    )
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    errors: list[str] = []
    main.report_error = errors.append  # type: ignore[method-assign]
    main.errors = errors  # type: ignore[attr-defined]
    main.show()
    return main


def _menu(window: MainWindow, kind: str) -> QMenu:
    """Open a menu of the button Add."""
    window.model_panel.add_menu.aboutToShow.emit()
    for action in window.model_panel.add_menu.actions():
        if action.text().replace("&", "").startswith(kind):
            inner = action.menu()
            assert isinstance(inner, QMenu)
            inner.aboutToShow.emit()
            return inner
    raise AssertionError(kind)


def _add(window: MainWindow, kind: str, text: str) -> None:
    """Choose from a menu by its text, or by the name in the file that its help ends with."""
    action = next(
        a
        for a in _menu(window, kind).actions()
        if a.text().replace("&", "") == text or a.toolTip().endswith(f"In the file: {text}")
    )
    action.trigger()


def _quantity(window: MainWindow, path: KeyPath, number: str, unit: str) -> None:
    assert window.form is not None
    editor = window.form.editor(path)
    assert isinstance(editor, QuantityEditor), path
    editor.unit.setCurrentText(unit)
    editor.number.setText(number)
    editor.number.editingFinished.emit()


def _names(window: MainWindow, path: KeyPath, text: str) -> None:
    assert window.form is not None
    editor = window.form.editor(path)
    assert isinstance(editor, NamesEditor), path
    editor.line.setText(text)
    editor.line.editingFinished.emit()


def test_a_model_from_the_buttons_and_the_forms_alone(window: MainWindow, qtbot: QtBot) -> None:
    window.tabs.setCurrentWidget(window.yaml_editor)
    _add(window, "Material", "With its own properties")
    assert window.selected_path == ("materials", "material")
    assert window.tabs.currentWidget() is window.settings
    _add(window, "Physics", "heat_transfer")
    assert window.selected_path == ("physics", "heat_transfer")
    _add(window, "Boundary condition", "temperature")
    here: KeyPath = ("physics", "heat_transfer", "boundary_conditions", 0)
    assert window.selected_path == here
    _names(window, (*here, "boundaries"), "hot")
    _quantity(window, (*here, "temperature"), "200", "degC")
    _add(window, "Boundary condition", "convection")
    here = (*here[:-1], 1)
    _names(window, (*here, "boundaries"), "cold")
    _quantity(window, (*here, "heat_transfer_coefficient"), "50", "W/(m^2*K)")
    _quantity(window, (*here, "external_temperature"), "20", "degC")
    _add(window, "Study", "stationary")
    assert window.selected_path == ("studies", "study", "steps", 0)
    window.select_path(("materials", "material"))
    _quantity(
        window, ("materials", "material", "properties", "thermal_conductivity"), "15", "W/(m*K)"
    )
    assert validate(window.document.text).ok, window.document.text
    assert window.errors == []  # type: ignore[attr-defined]


def test_the_keyboard_goes_to_what_is_missing(window: MainWindow, qtbot: QtBot) -> None:
    window.activateWindow()
    _add(window, "Physics", "heat_transfer")
    _add(window, "Boundary condition", "temperature")
    path = (*(window.selected_path or ()), "boundaries")
    asked: list[QWidget] = []
    window.settings.keep_in_sight = asked.append  # type: ignore[method-assign]
    qtbot.waitUntil(lambda: bool(asked))
    assert window.form is not None and asked[-1] is window.form.widget_of(path)


def test_each_action_is_one_undo(window: MainWindow) -> None:
    texts = [window.document.text]
    _add(window, "Physics", "heat_transfer")
    texts.append(window.document.text)
    _add(window, "Source", "heat_source")
    texts.append(window.document.text)
    window.select_path(("physics", "heat_transfer"))
    window.ask_new_name = lambda _old: "heat"  # type: ignore[method-assign]
    assert window.rename_selected()
    assert window.selected_path == ("physics", "heat")
    texts.append(window.document.text)
    assert window.remove_selected()
    assert window.selected_path == ("physics",)
    assert window.document.text == WALL
    for text in reversed(texts):
        window.undo()
        assert window.document.text == text


def test_the_menus_follow_the_selection(window: MainWindow) -> None:
    def texts() -> dict[str, bool]:
        window.model_panel.add_menu.aboutToShow.emit()
        return {
            a.text().replace("&", ""): a.isEnabled() for a in window.model_panel.add_menu.actions()
        }

    assert texts()["Boundary condition (select a physics)"] is False
    _add(window, "Physics", "heat_transfer")
    _add(window, "Physics", "electrostatics")
    assert texts()["Boundary condition of Electrostatics"] is True
    window.select_path(("geometry",))
    assert texts()["Source (select a physics)"] is False
    _add(window, "Study", "stationary")
    assert texts()["Step of study"] is True  # the only study, named "study"


def test_what_can_be_done_with_the_selected_node(window: MainWindow) -> None:
    panel = window.model_panel
    _add(window, "Physics", "heat_transfer")
    assert panel.rename_button.isEnabled() and panel.remove_button.isEnabled()
    _add(window, "Boundary condition", "temperature")
    assert not panel.rename_button.isEnabled() and panel.remove_button.isEnabled()
    window.select_path(("mesh",))
    assert not panel.rename_button.isEnabled() and not panel.remove_button.isEnabled()
    window.model_menu.aboutToShow.emit()
    actions = window.model_menu.actions()
    menu = QMenu()
    panel.fill_context(menu)
    assert not [action for action in menu.actions() if not action.isSeparator()]
    assert [a.text().replace("&", "") for a in actions][:4] == [
        "Search...",
        "",
        "Material",
        "Physics",
    ]


def test_the_keys_of_the_tree(window: MainWindow, qtbot: QtBot) -> None:
    _add(window, "Physics", "heat_transfer")
    window.ask_new_name = lambda _old: "heat"  # type: ignore[method-assign]
    window.activateWindow()
    window.tree.setFocus()
    qtbot.waitUntil(window.tree.hasFocus)
    qtbot.keyClick(window.tree, Qt.Key.Key_F2)
    assert window.selected_path == ("physics", "heat")
    window.tree.setFocus()
    qtbot.keyClick(window.tree, Qt.Key.Key_Delete)
    assert window.document.text == WALL


def test_the_shapes_are_renamed_and_removed_from_the_tree_too(window: MainWindow) -> None:
    window.new_model()
    assert window.add_shape("box")
    window.ask_new_name = lambda _old: "block"  # type: ignore[method-assign]
    assert window.rename_selected()
    assert window.document.value(("geometry", "source", "regions", "box")) == "block"
    assert window.remove_selected()
    assert not window.document.value(("geometry", "source", "shapes"))


def test_a_right_click_selects_and_offers(window: MainWindow, qtbot: QtBot) -> None:
    _add(window, "Physics", "heat_transfer")
    chosen = window.selected_path
    place = window.tree.visualRect(window.tree.currentIndex()).center()
    window.tree.setCurrentIndex(QModelIndex())
    window.tree.customContextMenuRequested.emit(QPoint(place))
    assert window.selected_path == chosen
    menus = [m for m in window.model_panel.findChildren(QMenu) if m.isVisible()]
    assert any(window.model_panel.remove_action in menu.actions() for menu in menus)
    for menu in menus:
        menu.close()


def test_a_material_of_the_library(window: MainWindow, examples: Path, qtbot: QtBot) -> None:
    dialog = MaterialDialog(library_materials(examples.parent))
    qtbot.addWidget(dialog)
    dialog.line.setText("copper pure")
    assert dialog.chosen() == "metals/copper"
    assert "Thermal conductivity" in dialog.details.toPlainText()
    window.ask_library_material = dialog.chosen  # type: ignore[method-assign]
    _add(window, "Material", "From the library...")
    assert yaml.safe_load(window.document.text)["materials"] == {
        "copper": {"library": "metals/copper", "regions": "wall"}
    }


def test_the_library_is_listed_by_subject_and_searched(examples: Path, qtbot: QtBot) -> None:
    dialog = MaterialDialog(library_materials(examples.parent))
    qtbot.addWidget(dialog)
    ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    texts = [dialog.list.item(row).text() for row in range(dialog.list.count())]
    assert texts[0] == "Metals and alloys"
    assert not dialog.list.item(0).flags() & Qt.ItemFlag.ItemIsSelectable
    assert dialog.chosen().startswith("metals/") and ok.isEnabled()
    dialog.line.setText("glass")
    assert dialog.chosen().startswith("ceramics/")
    before = dialog.chosen()
    qtbot.keyClick(dialog.line, Qt.Key.Key_Down)  # the arrow moves in the list from the text
    assert dialog.chosen() != before and dialog.line.text() == "glass"
    dialog.line.setText("no such thing")
    assert not dialog.chosen() and not ok.isEnabled()
    assert "No material found" in dialog.count.text()


def test_the_arrows_skip_the_titles_of_the_subjects(examples: Path, qtbot: QtBot) -> None:
    dialog = MaterialDialog(library_materials(examples.parent))
    qtbot.addWidget(dialog)
    seen = [dialog.chosen()]
    for _ in range(dialog.list.count()):
        qtbot.keyClick(dialog.line, Qt.Key.Key_Down)
        seen.append(dialog.chosen())
    assert all(seen)
    assert set(seen) == {material.id for material in library_materials(examples.parent)}


def test_without_a_library_the_folders_are_named(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    package = tmp_path / "root" / "core" / "src" / "omphys"  # one without its library
    monkeypatch.setattr("omphys.infrastructure.material_db.folders._PACKAGE", package)
    assert not window.add_node("library")
    [message] = window.errors  # type: ignore[attr-defined]
    assert str((tmp_path / "materials").resolve()) in message


def test_a_text_that_cannot_be_read_is_left_alone(window: MainWindow) -> None:
    window.yaml_editor.setPlainText("name: [broken\n")
    assert not window.add_node("materials")
    assert window.document.text == "name: [broken\n"
    assert "YAML" in window.errors[0]  # type: ignore[attr-defined]


def test_before_the_modules_are_read(qtbot: QtBot) -> None:
    window = MainWindow(load_schema=False, live_validation=False, render_3d=False)
    qtbot.addWidget(window)
    window.confirm_discard = lambda: True  # type: ignore[method-assign]
    window.model_panel.add_menu.aboutToShow.emit()
    [material, waiting] = window.model_panel.add_menu.actions()
    assert material.isEnabled() and not waiting.isEnabled()


def test_a_coupling_a_probe_and_a_parameter_without_yaml(window: MainWindow) -> None:
    for kind in ("electric_currents", "heat_transfer"):
        _add(window, "Physics", kind)
    texts = [window.document.text]
    _add(window, "Coupling", "joule_heating")
    assert window.selected_path == ("couplings", "joule_heating")
    texts.append(window.document.text)
    _add(window, "Probe", "point")
    here = ("probes", "probe", "point")
    assert window.selected_path == here[:-1]
    texts.append(window.document.text)
    assert window.form is not None
    editor = window.form.editor(here)
    assert isinstance(editor, ListEditor)
    editor.line.setText("5 mm, 5 mm, 5 mm")
    editor.line.editingFinished.emit()
    assert window.document.value(here) == ["5 mm", "5 mm", "5 mm"]
    window.undo()
    window.ask_parameter = lambda: "k = 14.9 W/(m*K)"  # type: ignore[method-assign]
    assert window.add_node("parameters")
    assert window.selected_path == ("parameters", "k")
    assert window.form.editor(("parameters", "k")) is not None
    for text in reversed(texts):
        window.undo()
        assert window.document.text == text
    window.ask_parameter = lambda: None  # type: ignore[method-assign]
    assert not window.add_node("parameters") and window.document.text == texts[0]


@pytest.mark.parametrize(
    ("kind", "text", "field"),
    [
        ("Probe", "line", ("line", "from")),
        ("Probe", "point", ("point",)),
        ("State variable", "maximum", ("maximum",)),
        ("Constraint", "periodic", ("source",)),
    ],
)
def test_the_keyboard_goes_to_what_a_new_entry_misses(
    window: MainWindow, qtbot: QtBot, kind: str, text: str, field: KeyPath
) -> None:
    _add(window, "Physics", "heat_transfer")
    window.activateWindow()
    asked: list[QWidget] = []
    window.settings.keep_in_sight = asked.append  # type: ignore[method-assign]
    _add(window, kind, text)
    qtbot.waitUntil(lambda: bool(asked))
    assert window.form is not None and window.selected_path is not None
    assert asked[-1] is window.form.widget_of((*window.selected_path, *field))


def test_a_condition_moves_with_the_buttons_and_the_keys(window: MainWindow, qtbot: QtBot) -> None:
    _add(window, "Physics", "heat_transfer")
    for kind in ("temperature", "convection"):
        _add(window, "Boundary condition", kind)
    before = window.document.text
    block: KeyPath = ("physics", "heat_transfer", "boundary_conditions")
    panel = window.model_panel
    assert window.selected_path == (*block, 1)
    assert panel.up_button.isEnabled() and not panel.down_button.isEnabled()
    panel.up_button.click()
    assert window.selected_path == (*block, 0)
    assert [item["type"] for item in window.document.value(block)] == ["convection", "temperature"]
    assert not panel.up_button.isEnabled() and panel.down_button.isEnabled()
    window.undo()
    assert window.document.text == before
    window.select_path((*block, 0))
    window.activateWindow()
    window.tree.setFocus()
    qtbot.keyClick(window.tree, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
    assert window.selected_path == (*block, 1)
    window.select_path(("physics", "heat_transfer"))
    assert not panel.up_action.isEnabled() and not panel.down_action.isEnabled()
    assert not window.move_selected(1)


def test_renaming_a_parameter_is_one_undo(window: MainWindow, qtbot: QtBot) -> None:
    text = (Path(__file__).parents[3] / "examples/thermal/fin_sweep/model.yaml").read_text("utf-8")
    window.document.set_text(text)
    window._show_document()
    window.select_path(("parameters", "h"))
    assert window.model_panel.rename_button.isEnabled()
    window.ask_new_name = lambda _old: "film"  # type: ignore[method-assign]
    assert window.rename_selected()
    assert window.selected_path == ("parameters", "film")
    assert list(window.document.value(("sweep", "parameters"))) == ["film"]
    assert "heat_transfer_coefficient: $film" in window.document.text
    window.undo()
    assert window.document.text == text
    window.select_path(("parameters", "h"))
    window.ask_new_name = lambda _old: "t"  # type: ignore[method-assign]
    assert not window.rename_selected()
    assert window.document.text == text and "t, time" in window.errors[-1]  # type: ignore[attr-defined]


def _yaml(window: MainWindow, path: KeyPath, text: str) -> None:
    assert window.form is not None
    editor = window.form.editor(path)
    assert isinstance(editor, YamlEditor), path
    editor.text.setPlainText(text)
    editor.apply.click()


def _text(window: MainWindow, path: KeyPath, text: str) -> None:
    assert window.form is not None
    editor = window.form.editor(path)
    assert isinstance(editor, TextEditor), path
    editor.line.setText(text)
    editor.line.editingFinished.emit()


def test_the_output_and_the_verification_without_yaml(window: MainWindow, qtbot: QtBot) -> None:
    _add(window, "Physics", "heat_transfer")
    texts = [window.document.text]
    _add(window, "Output", "boundary_series")
    assert window.selected_path == ("output",)
    texts.append(window.document.text)
    window.activateWindow()
    asked: list[QWidget] = []
    window.settings.keep_in_sight = asked.append  # type: ignore[method-assign]
    _add(window, "Output", "region_integrals")
    here = ("output", "region_integrals", "integral")
    assert window.selected_path == here
    qtbot.waitUntil(lambda: bool(asked))
    assert window.form is not None
    assert asked[-1] is window.form.widget_of((*here, "expression"))
    texts.append(window.document.text)
    window.ask_new_name = lambda _old: "heat_held"  # type: ignore[method-assign]
    assert window.model_panel.rename_button.isEnabled()
    window.model_panel.rename_button.click()
    assert window.selected_path == (*here[:-1], "heat_held")
    texts.append(window.document.text)
    _add(window, "Compare with an expected value", "verification")
    assert window.selected_path == ("verification",)
    assert [a.isEnabled() for a in _menu(window, "Compare with an expected value").actions()] == [
        False
    ]
    texts.append(window.document.text)
    assert window.model_panel.remove_button.isEnabled()
    window.model_panel.remove_button.click()
    assert window.selected_path == () and "verification" not in window.document.data
    window.select_path(("output",))
    assert window.form.editor(("output", "region_integrals")) is None  # a node, not a field
    assert window.remove_selected()
    assert window.document.text.rstrip() == texts[0].rstrip()
    window.undo()
    for text in reversed(texts):
        window.undo()
        assert window.document.text == text
    assert window.errors == []  # type: ignore[attr-defined]


def test_a_co_simulation_without_yaml(window: MainWindow, qtbot: QtBot) -> None:
    pytest.importorskip("omphys_cosim")
    _add(window, "Physics", "heat_transfer")
    _add(window, "Study", "transient")
    before = window.document.text
    window.activateWindow()
    asked: list[QWidget] = []
    window.settings.keep_in_sight = asked.append  # type: ignore[method-assign]
    _add(window, "Co-simulation", "precice")
    block = ("co_simulation",)
    assert window.selected_path == block and window.form is not None
    qtbot.waitUntil(lambda: bool(asked))
    assert asked[-1] is window.form.widget_of((*block, "participant"))
    _text(window, (*block, "participant"), "Solid")
    _text(window, (*block, "configuration"), "precice-config.xml")
    window.select_path((*block, "interfaces", "interface"))
    here = (*block, "interfaces", "interface")
    assert window.selected_path == here
    _text(window, (*here, "mesh"), "Solid-Mesh")
    _names(window, (*here, "boundaries"), "hot")
    assert window.form is not None
    window.form.buttons[(*here, "write")].click()
    qtbot.waitUntil(lambda: window.form.editor((*here, "write", DATA, 0)) is not None)
    _text(window, (*here, "write", DATA, 0), "Temperature")
    problems = validate(window.document.text).errors
    assert not [f for f in problems if f.path[:1] == block], problems
    assert window.model_panel.remove_button.isEnabled()
    _add(window, "Co-simulation", "Interface")
    assert window.selected_path == (*here[:-1], "interface_2")
    window.select_path(block)
    assert window.remove_selected()
    assert window.document.text.rstrip() == before.rstrip()
    window.undo()
    assert window.document.value(here) is not None


def test_a_battery_cell_without_yaml(window: MainWindow) -> None:
    pytest.importorskip("omphys_battery")
    _add(window, "Physics", "heat_transfer")
    _add(window, "Study", "transient")
    _add(window, "Co-simulation", "battery_cell")
    here = ("co_simulation", "interfaces", "interface")
    assert window.selected_path == here and window.form is not None
    model = window.form.editor((*here, "model"))
    assert isinstance(model, ChoiceEditor)
    assert {"SPM", "SPMe", "DFN"} <= {model.combo.itemText(i) for i in range(model.combo.count())}
    _quantity(window, (*here, "current"), "5", "A")
    assert window.document.value((*here, "current")) == "5 A"
    current = window.form.editor((*here, "current"))
    assert isinstance(current, QuantityEditor)
    assert current.mode.findData(QuantityEditor.EXPRESSION) == -1  # a constant or a table
    before = window.document.text
    _add(window, "Co-simulation", "Initial state of charge of interface")
    assert window.selected_path == here
    _text(window, (*here, "initial_soc"), "0.9")
    assert window.document.value((*here, "initial_soc")) == 0.9  # a number, as the cell needs
    window.undo()
    window.undo()
    assert window.document.text == before
    _add(window, "Co-simulation", "at_limit")
    assert window.selected_path == ("co_simulation",)


def test_the_menus_and_the_tree_are_in_words(window: MainWindow) -> None:
    """No menu shows a name of the code; the help says what the file calls it."""
    _add(window, "Physics", "Heat transfer")
    assert window._document.value(("physics", "heat_transfer", "type")) == "heat_transfer"
    item = window.tree_model.itemFromIndex(window.tree.currentIndex())
    assert item is not None and item.text() == "Heat transfer"
    assert item.toolTip().endswith("In the file: heat_transfer")
    for kind in ("Physics", "Boundary condition", "Source", "Study", "Step", "Constraint"):
        actions = _menu(window, kind).actions() if kind != "Step" else []
        assert all("_" not in action.text() for action in actions), kind
    assert "In the file: heat_flux" in _menu(window, "Boundary condition").actions()[1].toolTip()
    geometry = window.geometry_menu
    shapes = [b.text() for a in geometry.actions() if (m := a.menu()) for b in m.actions()]  # type: ignore[attr-defined]
    assert "Rectangle (2D, 2D axisymmetric)" in shapes


def test_a_choice_is_in_words_and_writes_the_name(window: MainWindow) -> None:
    _add(window, "Study", "transient")
    path = ("studies", "study", "steps", 0)
    window.select_path(path)
    assert window.form is not None
    editor = window.form.editor((*path, "type"))
    assert isinstance(editor, ChoiceEditor)
    place = editor.items.index("eigenfrequency")
    assert editor.combo.itemText(place) == "Natural modes"
    assert editor.combo.itemData(place, Qt.ItemDataRole.ToolTipRole).endswith("eigenfrequency")
    editor.choose("eigenfrequency")
    assert window._document.value((*path, "type")) == "eigenfrequency"


def test_search_and_add_with_the_keyboard(window: MainWindow, qtbot: QtBot) -> None:
    _add(window, "Physics", "heat_transfer")
    _add(window, "Study", "stationary")  # the physics is no longer the selected node
    seen: list[str] = []

    def type_it() -> None:
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, SearchDialog)
        try:
            assert dialog.focusWidget() is dialog.line
            QTest.keyClicks(dialog.line, "contact")
            assert not dialog.add_button.isEnabled()
            seen.append(dialog.details.text())
            QTest.keyClick(dialog.line, Qt.Key.Key_Return)  # refused: the dialog stays
            assert dialog.isVisible()
            dialog.line.clear()
            QTest.keyClicks(dialog.line, "heat")
            QTest.keyClick(dialog.line, Qt.Key.Key_Down)
            second = dialog.chosen()
            assert second is not None and second.title == "Heat flux"
            QTest.keyClick(dialog.line, Qt.Key.Key_Return)
        finally:
            if dialog.isVisible():  # a failure above would leave it open
                dialog.reject()

    QTimer.singleShot(0, type_it)
    window.add_menus.search_action.trigger()
    assert "Not available: needs an interface" in seen[0]
    here = ("physics", "heat_transfer", "boundary_conditions", 0)
    assert window.selected_path == here
    assert window.document.value((*here, "type")) == "heat_flux"
    before = window.document.text
    window.ask_what_to_add = lambda _entries: None  # type: ignore[method-assign]
    assert not window.search_to_add()
    assert window.document.text == before


def test_the_search_is_in_the_menus_once_the_modules_are_read(window: MainWindow) -> None:
    window.model_panel.add_menu.aboutToShow.emit()
    first = window.model_panel.add_menu.actions()[0]
    assert first is window.add_menus.search_action and first.shortcut().toString() == "Ctrl+K"
    window._catalog = None
    assert not window.search_to_add()
