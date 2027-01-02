"""Where things are in the window: what opens by itself, and what gives its room to the picture."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QToolButton
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.forms import names_of
from omphys_gui.model.geometry import Pick
from omphys_gui.model.library import LibraryMaterial
from omphys_gui.model.results import open_results
from omphys_gui.model.run import EngineSettings
from omphys_gui.model.run_model_file import model_of
from omphys_gui.model.steps import Step
from omphys_gui.qt import main_window
from omphys_gui.qt.forms import FormWidget, NamesEditor, QuantityEditor
from omphys_gui.qt.icon import icon
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.panels import MISSING_ROLE, SEVERITY_MARKS, FieldLabel

from .test_run import fake_engine

DATA = Path(__file__).resolve().parents[1] / "data"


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
    folder = tmp_path / "model"
    shutil.copytree(examples / "thermal" / "heated_plate", folder)
    main = MainWindow(
        schema=complete_schema,
        engine_settings=EngineSettings(use_engine_file=False, mode="native"),
        render_3d=False,
    )
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.confirm_abort = lambda: True  # type: ignore[method-assign]
    main.errors = []  # type: ignore[attr-defined]
    main.report_error = main.errors.append  # type: ignore[attr-defined, method-assign]
    assert main.open_file(folder / "model.yaml")
    main.resize(1366, 720)
    main.show()
    qtbot.waitUntil(lambda: main.last_result is not None, timeout=30_000)
    return main


# ---------------------------------------------------------------------- the log
def _broken_engine(_command: list[str], **options: Any) -> Any:
    code = "print('no memory'); raise SystemExit(3)"
    return subprocess.Popen([sys.executable, "-c", code], **options)


def _run(window: MainWindow, qtbot: QtBot, engine: Any) -> None:
    window.run_popen = engine
    assert window.run_model()
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)


def test_the_log_opens_only_when_a_run_fails(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    _run(window, qtbot, fake_engine(tmp_path))
    assert window.log_dock.isHidden()
    assert "Finished" in window.log.toPlainText()
    _run(window, qtbot, _broken_engine)
    assert window.log_dock.isVisible()
    _run(window, qtbot, fake_engine(tmp_path))
    assert window.log_dock.isHidden()  # it opened by itself


def test_a_log_that_the_user_opened_stays(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    window.log_dock.toggleViewAction().trigger()
    _run(window, qtbot, fake_engine(tmp_path))
    assert window.log_dock.isVisible()


def test_a_failure_does_not_take_the_start_page_away(window: MainWindow, qtbot: QtBot) -> None:
    window.run_popen = _broken_engine
    assert window.run_model()
    window.show_start()
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    assert window.at_start and window.log_dock.isHidden()
    window.leave_start()
    assert window.log_dock.isVisible()


# ----------------------------------------------------- the settings in the results
def test_the_settings_fold_in_the_results_and_a_view_opens_them(window: MainWindow) -> None:
    text = window.document.text + "output:\n  formats: [xdmf]\n"
    window.yaml_editor.setPlainText(text)
    window.refresh()
    window.go_to_step(Step.PHYSICS)
    assert window.tabs.isVisible() and not window.side.tab.isVisible()
    before = window.results_view.width()
    window.go_to_step(Step.RESULTS)
    assert window.selected_path is None
    assert not window.tabs.isVisible() and window.side.tab.isVisible()
    assert window.side.tab.accessibleName() == "Show the settings"
    QApplication.processEvents()
    assert window.results_view.width() > before
    assert window.side.width() < 40
    window.select_path(("output",))  # as a click on the tree does
    assert window.tabs.isVisible() and window.side.tab.accessibleName() == "Fold the settings"
    window.side.tab.click()
    assert window.side.folded
    window.go_to_step(Step.PHYSICS)
    assert window.tabs.isVisible() and not window.side.tab.isVisible()


def test_the_settings_opened_by_hand_stay_until_the_step_is_left(window: MainWindow) -> None:
    window.go_to_step(Step.RESULTS)
    window.side.tab.setFocus()
    QTest.keyClick(window.side.tab, Qt.Key.Key_Space)
    assert window.tabs.isVisible()
    window.refresh()
    assert window.tabs.isVisible()
    window.go_to_step(Step.MESH)
    window.go_to_step(Step.RESULTS)
    assert window.side.folded


def test_the_text_of_the_model_stays_open_in_the_results(window: MainWindow) -> None:
    window.tabs.setCurrentWidget(window.yaml_editor)
    window.go_to_step(Step.RESULTS)
    assert window.yaml_editor.isVisible()


# ------------------------------------------------------------------ open recent
def test_the_last_models_are_in_the_file_menu(window: MainWindow, tmp_path: Path) -> None:
    first = window.document.path
    assert first is not None
    other = tmp_path / "other" / "fins & tube.yaml"
    other.parent.mkdir()
    other.write_text("schema_version: 2\nname: fins & tube\n", encoding="utf-8")
    assert window.open_file(other)
    file_menu = window.recent_menu.parentWidget()
    assert isinstance(file_menu, QMenu)
    file_menu.aboutToShow.emit()  # as when it opens
    newest, before = window.recent_menu.actions()
    assert newest.text().startswith("&1  fins && tube   (") and newest.toolTip() == str(other)
    assert before.text().startswith("&2  heated_plate")
    before.trigger()
    assert window.document.path == first
    first.unlink()
    file_menu.aboutToShow.emit()
    window.recent_menu.actions()[0].trigger()
    assert "Cannot open" in window.errors[0]  # type: ignore[attr-defined]


def test_without_a_model_opened_before_there_is_nothing_to_open_again(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = str(tmp_path / "empty.ini")
    monkeypatch.setattr(
        main_window, "QSettings", lambda: QSettings(file, QSettings.Format.IniFormat)
    )
    main = MainWindow(load_schema=False, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    assert not main.recent_menu.menuAction().isEnabled()


# ----------------------------------------------------------------- words and signs
def test_what_is_missing_has_a_dot_and_its_word(window: MainWindow, qtbot: QtBot) -> None:
    window.set_document(ModelDocument())
    qtbot.waitUntil(lambda: bool(window.findings), timeout=30_000)
    item = window.tree_model.item(0)
    assert item.data(MISSING_ROLE) and not item.text().startswith(tuple(SEVERITY_MARKS.values()))
    assert "missing" in item.accessibleText()
    assert window.footer.count_button.text() == "Problems: 3 missing"
    assert not window.footer.count_button.icon().isNull()
    label = FieldLabel("Width")
    qtbot.addWidget(label)
    narrow = label.sizeHint().width()
    label.show_severity("missing")
    assert label.text() == "Width" and label.accessibleName() == "Width, missing"
    assert label.sizeHint().width() > narrow
    label.show_severity("error")
    assert label.text() == "✖ Width" and label.sizeHint().width() > narrow


def test_add_has_a_plus_and_opens_the_search(window: MainWindow) -> None:
    asked = []
    window.ask_what_to_add = lambda entries: asked.append(entries)  # type: ignore[method-assign]
    (button,) = (b for b in window.findChildren(QToolButton) if b.toolTip() == "Search (Ctrl+K)")
    assert button.text() == "Add" or button.defaultAction().iconText() == "Add"
    assert button.icon().pixmap(16).toImage() == icon("add").pixmap(16).toImage()
    button.click()
    assert asked


# ------------------------------------------------------- the menu of an item of the tree
def _offered(window: MainWindow) -> list[str]:
    menu = QMenu()
    window.model_panel.fill_context(menu)
    return [a.text().replace("&", "") for a in menu.actions() if not a.isSeparator()]


def test_a_right_click_offers_only_what_fits_the_item(window: MainWindow) -> None:
    window.select_path(("physics", "heat"))
    adds = ["Add a boundary condition", "Add a source"]
    assert _offered(window) == [*adds, "Duplicate", "Rename...", "Remove"]
    window.select_path(("physics", "heat", "boundary_conditions", 0))
    assert _offered(window) == ["Duplicate", "Move down", "Remove"]
    window.select_path(("materials",))
    assert _offered(window) == ["Add a material"]
    window.select_path(("geometry",))
    assert _offered(window) == ["Add to the geometry"]
    window.select_path(("mesh",))
    assert _offered(window) == []
    window.select_path(())
    assert "Physics" in _offered(window)


def test_a_condition_is_duplicated_with_its_values_and_no_place(window: MainWindow) -> None:
    path = ("physics", "heat", "boundary_conditions")
    before = window.document.value(path)
    count, first = len(before), dict(before[0])
    text = window.document.text
    window.select_path((*path, 0))
    window.tree.setFocus()
    both = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    QTest.keyClick(window.tree, Qt.Key.Key_D, both)
    assert window.selected_path == (*path, 1)
    after = window.document.value(path)
    assert len(after) == count + 1 and dict(after[0]) == first
    assert dict(after[1]) == {**first, "boundaries": []}
    window.undo()
    assert window.document.text == text


# ---------------------------------------------------- the step decides what is in the middle
def test_the_step_alone_decides_what_is_in_the_middle(window: MainWindow) -> None:
    bar = window.results_pages.tabBar()
    window.go_to_step(Step.RESULTS)
    assert window.page is window.results_view and window.results_view.isVisible()
    assert not bar.isVisible()
    window.whole_tree_action.setChecked(True)
    window.select_path(("physics", "heat"))
    assert window.page is window.view and not window.results_view.isVisible()
    window.whole_tree_action.setChecked(False)
    assert window.open_results(DATA / "wall_sweep")
    assert window.step is Step.RESULTS and window.page is window.sweep_panel
    assert bar.isVisible()
    window.go_to_step(Step.MESH)
    window.go_to_step(Step.RESULTS)
    assert window.page is window.sweep_panel  # where it was
    window.new_model()
    assert window.step is Step.GEOMETRY and window.page is window.view
    window.go_to_step(Step.RESULTS)
    assert window.page is window.results_view and not bar.isVisible()


# ------------------------------------------------------------ results without their model
def _moved_run(examples: Path, folder: Path) -> Path:
    """Return the results of a run whose model is beside them, in another place than it was."""
    shutil.copytree(examples / "thermal" / "heated_plate", folder)
    results = folder / "results" / "heated_plate"
    shutil.copytree(DATA / "heated_plate", results, dirs_exist_ok=True)
    return results


def test_results_alone_say_nothing_is_missing_and_offer_their_model(
    window: MainWindow, qtbot: QtBot, examples: Path, tmp_path: Path
) -> None:
    results = _moved_run(examples, tmp_path / "moved")
    window.new_model()
    qtbot.waitUntil(lambda: len(window.findings) == 3, timeout=30_000)
    assert window.open_results(results / "manifest.json")
    assert window.step is Step.RESULTS and window.page is window.results_view
    assert window.findings == () and window.footer.count_button.text() == "Problems: 0"
    window.validate_now()
    qtbot.waitUntil(lambda: window._result_generation == window._generation, timeout=30_000)
    assert window.findings == ()
    assert window.statusBar().currentMessage() == "Results without their model"
    bar = window.model_bar
    assert bar.isVisible() and "results of heated_plate" in bar.message.text()
    bar.button.click()
    assert window.document.path == tmp_path / "moved" / "model.yaml"
    assert not bar.isVisible() and window.step is Step.RESULTS
    assert window.results_view.results is not None


def test_a_model_begun_beside_results_is_checked_again(window: MainWindow, qtbot: QtBot) -> None:
    window.new_model()
    assert window.open_results(DATA / "heated_plate")
    assert not window.model_bar.isVisible()  # its file is not there and it kept no copy
    window.yaml_editor.setPlainText(window.document.text.replace("untitled", "mine"))
    window.refresh()
    qtbot.waitUntil(lambda: len(window.findings) == 3, timeout=30_000)


def test_an_example_beside_results_is_a_model(window: MainWindow, qtbot: QtBot) -> None:
    assert window.open_example("heated_plate")
    assert window.open_results(DATA / "heated_plate")
    assert not window.model_bar.isVisible()
    assert "without" not in window.statusBar().currentMessage()


def test_the_copy_that_a_run_keeps_serves_where_the_file_is_gone(tmp_path: Path) -> None:
    folder = tmp_path / "results" / "plate"
    shutil.copytree(DATA / "heated_plate", folder)
    file = folder / "manifest.json"
    manifest = json.loads(file.read_text(encoding="utf-8"))
    assert model_of(open_results(folder)) is None
    kept = {"schema_version": 2, "name": "heated_plate", "mesh": {"max_size": "1 mm"}}
    manifest["model"]["content"] = kept
    file.write_text(json.dumps(manifest), encoding="utf-8")
    document = model_of(open_results(folder))
    assert document is not None and document.path is None and document.data == kept


def test_the_lines_of_the_mesh_are_of_its_step_alone(window: MainWindow) -> None:
    shown: list[bool] = []
    window.view.show_mesh_lines = shown.append  # type: ignore[method-assign,assignment]
    for step in Step:
        shown.clear()
        window.go_to_step(step)
        assert set(shown) == {step is Step.MESH} or (not shown and step is Step.GEOMETRY)


# ------------------------------------------------------------------ the material of the library
STEEL, COPPER = "metals/carbon_steel_aisi_1020", "metals/copper"
BEAM = f"""\
schema_version: 2
name: beam
geometry:
  space: 2d
  regions: [rectangle]
  boundaries: [wall, tip]
  source:
    shapes: {{rectangle: {{primitive: rectangle, size: [1 m, 5 cm]}}}}
    regions: {{rectangle: rectangle}}
    boundaries: {{wall: rectangle.xmin, tip: rectangle.xmax}}
mesh: {{level: normal}}
materials:
  beam: {{library: {STEEL}, regions: rectangle}}
physics:
  solid:
    type: solid_mechanics_plane_stress
    material_temperature: 700 degC
    boundary_conditions:
      - {{type: fixed, boundaries: wall}}
      - {{type: traction, boundaries: tip, traction_y: -1 MPa}}
studies: {{study: {{steps: [{{type: stationary}}]}}}}
"""


def _of_steel(window: MainWindow) -> FormWidget:
    """Return the form of a steel in a plane model that has no temperature."""
    window.new_model("2d")
    window.add_shape("rectangle")
    window.ask_library_material = lambda *_a, **_k: STEEL  # type: ignore[method-assign]
    offers = window._catalog.physics(window.document.data) if window._catalog else ()
    solid = next(o for o in offers if o.name == "solid_mechanics_plane_stress")
    assert window.add_node("physics", solid) and window.add_node("library")
    assert isinstance(window.form, FormWidget)
    return window.form


def test_a_material_of_the_library_shows_its_values(window: MainWindow, qtbot: QtBot) -> None:
    form = _of_steel(window)
    path = ("materials", "carbon_steel_aisi_1020")
    assert form.head is not None and form.head.name.text() == "Carbon steel AISI 1020"
    assert form.editor((*path, "library")) is None and form.editor((*path, "name")) is None
    density = form.editor((*path, "properties", "density"))
    assert isinstance(density, QuantityEditor)
    assert density.number.placeholderText() == "7850 kg/m^3" and not density.unit.isVisible()
    assert "In the library: 7850 kg/m^3" in density.number.accessibleDescription()
    density.number.setFocus()
    qtbot.waitUntil(density.unit.isVisible)
    qtbot.keyClicks(density.number, "7800")
    density.number.editingFinished.emit()
    assert window.document.value((*path, "properties", "density")) == "7800 kg/m^3"
    window.undo()
    form = window.form  # type: ignore[assignment]
    density = form.editor((*path, "properties", "density"))
    assert isinstance(density, QuantityEditor) and not density.number.text()


def test_a_value_that_does_not_serve_offers_what_can_be_done(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    file = tmp_path / "beam.yaml"
    file.write_text(BEAM, encoding="utf-8")
    assert window.open_file(file)
    window.select_path(("materials", "beam"))
    form = window.form
    assert isinstance(form, FormWidget) and form.head is not None
    head = form.head
    qtbot.waitUntil(head.notice.isVisible, timeout=30_000)
    assert "has a table from 20 degC to 600 degC" in head.message.text()
    qtbot.mouseClick(head.value_button, Qt.MouseButton.LeftButton)
    focus = QApplication.focusWidget()
    assert focus is not None and focus.accessibleName() in ("Young's modulus", "Poisson's ratio")
    asked: list[tuple[str, tuple[LibraryMaterial, ...]]] = []

    def ask(question: str = "", among: Sequence[LibraryMaterial] = ()) -> str:
        asked.append((question, tuple(among)))
        return ""

    window.ask_library_material = ask  # type: ignore[method-assign,assignment]
    needed = str(head._finding.path[-1]) if head._finding is not None else ""
    qtbot.mouseClick(head.other_button, Qt.MouseButton.LeftButton)
    ((question, among),) = asked
    assert "beam" in question and among
    assert all(needed not in m.varying and needed in dict(_values(m)) for m in among)


def _values(material: LibraryMaterial) -> list[tuple[str, str]]:
    return [(name, value) for name, value, _ in material.properties]


def test_changing_the_material_keeps_its_regions_and_its_name(window: MainWindow) -> None:
    _of_steel(window)
    path = ("materials", "carbon_steel_aisi_1020")
    assert isinstance(window.form, FormWidget)
    window.form.edited.emit((*path, "properties", "density"), "7800 kg/m^3")
    window.ask_library_material = lambda *_a, **_k: COPPER  # type: ignore[method-assign]
    form = window.form
    assert isinstance(form, FormWidget) and form.head is not None
    form.head.change_button.click()
    # A name that was made from the library follows it, and what was typed was of the steel.
    assert window.document.value(("materials",)) == {
        "copper": {"library": COPPER, "regions": "rectangle"}
    }
    assert window.selected_path == ("materials", "copper")
    window.undo()
    assert window.document.value((*path, "properties", "density")) == "7800 kg/m^3"
    window.document.rename(path, "plate")
    window.refresh()
    assert window.change_material(("materials", "plate"))
    assert window.document.value(("materials", "plate", "library")) == COPPER
    assert not window.change_material(("materials", "plate"))  # the same: nothing to undo


def test_a_material_that_the_library_lacks_can_be_changed(window: MainWindow) -> None:
    _of_steel(window)
    path = ("materials", "carbon_steel_aisi_1020")
    window.document.set_value((*path, "library"), "metals/unobtainium")
    window.refresh()
    window.select_path(path)
    form = window.form
    assert isinstance(form, FormWidget) and form.head is not None
    assert form.head.name.text() == "metals/unobtainium" and "not in" in form.head.hint.text()


JOINED = """\
schema_version: 1
name: joined
geometry:
  space: 2d
  regions: [left, right]
  boundaries: [hot]
  interfaces:
    joint: {between: [left, right]}
  source:
    shapes:
      a: {primitive: rectangle, size: [1 cm, 1 cm]}
      b: {primitive: rectangle, size: [1 cm, 1 cm], origin: [1 cm, 0 cm]}
    regions: {left: a, right: b}
    boundaries: {hot: a.xmin}
mesh: {level: normal}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 300 K}
      - {type: convection, boundaries: hot}
"""


def test_a_field_takes_an_interface_only_where_the_condition_does(window: MainWindow) -> None:
    window.set_document(ModelDocument(JOINED))
    joint = Pick(0, 9, 1, facet=True, interface="joint", between=("left", "right"))
    for place, taken in ((0, True), (1, False)):
        path = ("physics", "heat", "boundary_conditions", place)
        window.select_path(path)
        assert window.form is not None
        editor = window.form.editors[*path, "boundaries"]
        assert isinstance(editor, NamesEditor)
        assert ("joint" in editor.choices()) is taken and "hot" in editor.choices()
        window._picked(joint)
        assert ("joint" in names_of(window.document.value((*path, "boundaries")))) is taken
