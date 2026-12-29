"""The window by steps: the bar, the tree of one step, its buttons and the whole tree."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QModelIndex, QSettings, Qt, QUrl
from PySide6.QtGui import QAction, QFont, QKeySequence
from PySide6.QtWidgets import QApplication, QMenu
from pytestqt.qtbot import QtBot

from omphys_gui.model import guide
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.search import everything
from omphys_gui.model.steps import Progress, Step, StepState
from omphys_gui.model.validation import Finding, Severity
from omphys_gui.qt import main_window
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.nodes import MORE, STEP_BUTTONS, STEP_MORE
from omphys_gui.qt.panels import icon_colours
from omphys_gui.qt.steps import StepBar


@pytest.fixture
def window(
    qtbot: QtBot,
    complete_schema: dict[str, Any],
    examples: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> MainWindow:
    file = str(tmp_path / "settings.ini")
    monkeypatch.setattr(
        main_window, "QSettings", lambda: QSettings(file, QSettings.Format.IniFormat)
    )
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    qtbot.addWidget(main)
    main.open_file(examples / "multiphysics" / "thermal_stress_bar" / "model.yaml")
    main.show()
    return main


def _shown(window: MainWindow) -> list[str]:
    """Return the sections that the tree shows."""
    rows = range(window.tree_model.rowCount())
    return [
        window.nodes[row].path[0] if window.nodes[row].path else ""
        for row in rows
        if not window.tree.isRowHidden(row, QModelIndex())
    ]


def test_the_tree_shows_the_sections_of_the_step(window: MainWindow, qtbot: QtBot) -> None:
    assert window.step is Step.GEOMETRY
    assert set(_shown(window)) <= {"", "geometry", "parameters"}
    qtbot.keyClick(window, Qt.Key.Key_3, Qt.KeyboardModifier.ControlModifier)
    assert window.step is Step.PHYSICS
    assert _shown(window)[0] == "physics"
    assert set(_shown(window)) <= {"physics", "couplings"}
    path = window.selected_path
    assert path is not None and path[0] == "physics" and len(path) == 2
    window.refresh()  # as an edit does
    assert _shown(window)[0] == "physics"
    assert window.step_bar.step_actions[Step.PHYSICS].isChecked()


def test_every_selection_leads_to_its_step_and_the_step_remembers_it(window: MainWindow) -> None:
    window.select_path(("physics", "solid", "boundary_conditions", 0))
    assert window.step is Step.PHYSICS
    window.go_to_step(Step.MESH)
    assert window.selected_path == ("mesh",)
    window.go_to_step(Step.PHYSICS)
    assert window.selected_path == ("physics", "solid", "boundary_conditions", 0)
    index = window.tree.currentIndex()
    assert window.tree.visualRect(index).isValid()


def test_what_is_added_by_the_search_is_seen_where_it_goes(window: MainWindow) -> None:
    window.go_to_step(Step.STUDY)
    entries = everything(window.add_menus._catalog(), window.document.data)  # type: ignore[arg-type]
    event = next(e for e in entries if e.block == "events" and e.available)
    window.ask_what_to_add = lambda _entries: event  # type: ignore[method-assign]
    assert window.search_to_add()
    assert window.step is Step.PHYSICS
    assert (window.selected_path or ())[0] == "events"


def test_the_results_step_shows_the_results(window: MainWindow) -> None:
    window.go_to_step(Step.RESULTS)
    assert window.view_tabs.currentWidget() is window.results_view
    window.go_to_step(Step.GEOMETRY)
    assert window.view_tabs.currentWidget() is window.view


def test_a_step_without_nodes_has_nothing_selected(window: MainWindow) -> None:
    window.set_document(ModelDocument())
    window.go_to_step(Step.RESULTS)
    assert window.selected_path is None
    assert window.step is Step.RESULTS
    window.refresh()
    assert window.step is Step.RESULTS


def test_removing_the_last_of_a_section_stays_in_the_step(window: MainWindow) -> None:
    window.set_document(ModelDocument("schema_version: 1\nphysics: {}\nevents: {stop: {}}\n"))
    window.select_path(("events", "stop"))
    window.yaml_editor.setPlainText("schema_version: 1\nphysics: {}\n")
    window.refresh()
    assert window.step is Step.PHYSICS
    assert window.selected_path == ("physics",)


def test_the_whole_tree_is_a_choice_that_is_kept(
    window: MainWindow, qtbot: QtBot, complete_schema: dict[str, Any]
) -> None:
    window.select_path(("physics",))
    window.whole_tree_action.trigger()
    assert len(_shown(window)) == window.tree_model.rowCount()
    assert window.model_panel.add_button.isVisibleTo(window)
    assert window.selected_path == ("physics",)
    window.tree.setCurrentIndex(window._index_of(("mesh",)))  # type: ignore[arg-type]
    assert window.step is Step.MESH
    assert window.step_bar.step_actions[Step.MESH].isChecked()
    other = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(other)
    assert other.whole_tree_action.isChecked()
    window.whole_tree_action.trigger()
    assert _shown(window) == ["mesh"]
    assert not window.model_panel.add_button.isVisibleTo(window)


def test_the_buttons_of_the_steps_add_all_that_the_whole_menu_does(window: MainWindow) -> None:
    placed = {b for rows in STEP_BUTTONS.values() for row in rows for b in row} - {MORE}
    placed |= {block for blocks in STEP_MORE.values() for block in blocks}
    menu = QMenu()
    window.model_panel.fill_menu(menu)
    catalog = window.add_menus._catalog()
    assert catalog is not None
    kinds = {entry.block for entry in everything(catalog, window.document.data)}
    assert kinds - {"library"} <= placed


def test_a_button_of_a_step_lists_what_it_adds_at_once(window: MainWindow) -> None:
    window.select_path(("physics", "heat"))
    buttons = window.model_panel.step_buttons
    menu = buttons["boundary_conditions"].menu()
    menu.aboutToShow.emit()
    assert "Convection" in [action.text() for action in menu.actions()]
    chosen: list[tuple[str, Any]] = []
    window.add_menus.add_requested.disconnect()
    window.add_menus.add_requested.connect(lambda block, offer: chosen.append((block, offer)))
    menu.actions()[0].trigger()
    assert chosen[0][0] == "boundary_conditions"
    window.select_path(("couplings",))  # of two physics, none is selected
    assert not buttons["boundary_conditions"].isEnabled()
    assert "physics" in buttons["boundary_conditions"].toolTip()


def test_a_step_says_what_it_lacks_in_text_and_in_words(window: MainWindow) -> None:
    window._show_findings((Finding(Severity.MISSING, "no value", ("physics", "heat", "type")),))
    action = window.step_bar.step_actions[Step.PHYSICS]
    assert action.text() == "Physics  1"
    button = window.step_bar.widgetForAction(action)
    assert button.accessibleName() == "Physics, to fill in or correct: 1"
    assert (
        "ready"
        not in window.step_bar.widgetForAction(
            window.step_bar.step_actions[Step.MATERIALS]
        ).accessibleName()
    )


@pytest.mark.parametrize("letters", [9.0, 13.5])
def test_the_six_steps_fit_a_window_of_1280_also_with_longer_words(
    qtbot: QtBot, letters: float
) -> None:
    """In letters, as those of the offscreen platform are wider: 1280 is 140 of 13.5 points."""
    bar = StepBar()
    qtbot.addWidget(bar)
    font = QFont(QApplication.font())
    font.setPointSizeF(letters)
    bar.setFont(font)
    bar._names |= {Step.GEOMETRY: "Geometria", Step.RESULTS: "Resultados"}
    bar.show_states({step: StepState(Progress.TO_DO, 88) for step in Step})
    assert bar.sizeHint().width() <= 130 * bar.fontMetrics().averageCharWidth()


def test_the_step_where_the_window_is_is_underlined_and_its_icon_seen(qtbot: QtBot) -> None:
    bar = StepBar()
    qtbot.addWidget(bar)
    bar.show()
    bar.show_step(Step.MESH)
    pictures = {}
    for step in (Step.MESH, Step.STUDY):
        button = bar.widgetForAction(bar.step_actions[step])
        image = button.grab().toImage()
        middle, low = image.width() // 2, image.height() - 1
        pictures[step] = image.pixelColor(middle, low).name(), image.pixelColor(4, 4).name()
    accent = icon_colours(bar.palette())[1]
    assert pictures[Step.MESH][0] == accent
    assert pictures[Step.STUDY][0] != accent
    assert pictures[Step.MESH][1] == pictures[Step.STUDY][1]  # not filled


def test_no_button_of_a_step_is_cut_where_there_is_room(window: MainWindow) -> None:
    panel = window.model_panel
    window.resize(1900, 900)
    window.resizeDocks([window.tree_dock], [panel.wanted_width()], Qt.Orientation.Horizontal)
    for step in Step:
        window.go_to_step(step)
        QApplication.processEvents()
        for button in (*panel.step_buttons.values(), panel.rename_button, panel.remove_button):
            assert button.width() >= button.sizeHint().width(), button.text()


def test_a_step_without_items_says_what_to_do(window: MainWindow) -> None:
    window._document.remove(("probes",))
    window._document_changed()
    window.go_to_step(Step.RESULTS)
    settings = window.settings
    assert window.selected_path is None and settings.fragment.isHidden()
    assert "add one" in settings.detail.text()
    assert settings.title.y() < 40, "at the top, not in the middle"


# ------------------------------------------------------------------ the guide
@pytest.fixture
def visited(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The addresses given to the browser, which does not open."""
    addresses: list[str] = []

    def visit(address: QUrl) -> bool:
        addresses.append(address.toString())
        return True

    monkeypatch.setattr(main_window.QDesktopServices, "openUrl", visit)
    return addresses


def test_f1_opens_the_guide_at_the_step(
    qtbot: QtBot, window: MainWindow, visited: list[str]
) -> None:
    window.activateWindow()
    for step in Step:
        window.go_to_step(step)
        assert not visited, "nothing by itself"
        qtbot.keyClick(window, Qt.Key.Key_F1)
        assert visited.pop() == guide.address(step)
    window.show_start()
    qtbot.keyClick(window, Qt.Key.Key_F1)
    assert visited == [guide.address(None)]
    assert window.at_start, "the guide leaves the page as it is"


def test_the_key_of_the_guide_is_of_nothing_else(window: MainWindow) -> None:
    keys = [a.shortcut() for a in window.findChildren(QAction) if not a.shortcut().isEmpty()]
    assert keys.count(QKeySequence(Qt.Key.Key_F1)) == 1


def test_without_a_browser_the_address_is_told(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    monkeypatch.setattr(main_window.QDesktopServices, "openUrl", lambda _address: False)
    monkeypatch.setattr(window, "report_error", said.append)
    window.go_to_step(Step.MESH)
    window.guide_action.trigger()
    assert guide.address(Step.MESH) in said[0]
