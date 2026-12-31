"""The results view in the main window: opened after a run or from the menu, and its controls."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QLineEdit
from pytestqt.qtbot import QtBot
from shiboken6 import isValid

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.graphics import GraphicsCheck, check_graphics
from omphys_gui.model.results import ResultsError
from omphys_gui.model.run import EngineSettings
from omphys_gui.model.steps import Step
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.view3d.bar import bar_texts
from omphys_gui.view3d.results_widget import ResultsView

DATA = Path(__file__).resolve().parents[1] / "data"


def wait(qtbot: QtBot, view: ResultsView) -> None:
    """Wait for the frame asked for."""
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)


@pytest.fixture
def view(qtbot: QtBot) -> ResultsView:
    widget = ResultsView(render=False)
    qtbot.addWidget(widget)
    return widget


def test_the_last_instant_first_then_each_one(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "ramped_wall" / "manifest.json")
    wait(qtbot, view)
    assert view.field_box.currentText() == "heat: Temperature"
    assert view.field_box.toolTip() == "In the file: heat, temperature"
    assert view.probe_page.series_box.itemData(0, Qt.ItemDataRole.ToolTipRole) == (
        "In the file: heat, temperature"
    )
    view.set_titles(lambda _data, _path: "Heat transfer")
    assert view.probe_page.series_box.itemText(0) == "heat: temperature at the point probes"
    assert view.field_box.currentText() == "heat: Temperature"  # the name the user gave
    assert view.frame_box.currentText() == "t = 600 s"
    assert "65.5556 to 70 \N{DEGREE SIGN}C" in view.status.toolTip()
    assert (
        "Run manifest, last instant, the field: 65.5556 to 70 \N{DEGREE SIGN}C"
        in view.status.toolTip()
    )
    view.frame_box.setCurrentIndex(0)
    wait(qtbot, view)
    assert "t = 0 s" in view.status.toolTip()
    assert "20 to 20 \N{DEGREE SIGN}C" in view.status.toolTip()
    assert view.component_box.isHidden()
    assert not view.warp_box.isEnabled() and not view.arrows_box.isEnabled()
    assert view.axis_box.count() == 1  # a 1D model: only x can be cut
    assert view.scene is None


def test_vectors_sections_and_warp(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "cantilever")
    wait(qtbot, view)
    assert not view.component_box.isHidden()
    assert "displacement (mm)" in view.status.toolTip()
    view.component_box.setCurrentIndex(2)
    assert "displacement y (mm)" in view.status.toolTip()
    assert "-0.160102 to" in view.status.toolTip()
    assert view.display.warp is None and not view.scale_box.isEnabled()
    view.warp_box.setChecked(True)
    wait(qtbot, view)
    assert view.display.warp == 1000.0  # chosen to be visible
    view.scale_box.setValue(1.0)
    assert view.display.warp == 1.0
    view.auto_button.click()
    wait(qtbot, view)
    assert view.display.warp == 1000.0
    view.field_box.setCurrentIndex(1)  # the stress, deformed by the same displacement
    wait(qtbot, view)
    assert "von mises stress (MPa)" in view.status.toolTip()
    assert view.display.warp == 1000.0
    assert not view.position_slider.isEnabled()
    view.section_box.setCurrentIndex(1)
    assert view.position_slider.isEnabled()
    view.position_slider.setValue(25)
    assert view.position_label.text() == "x = 0.5 m"
    assert view.display.section.kind == "clip"
    assert view.axis_box.count() == 2


def test_modes_start_at_the_first(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "cantilever_modes")
    wait(qtbot, view)
    assert view.frame_box.currentText() == "mode 1: 40.86 Hz"
    assert "Run manifest" not in view.status.toolTip()  # it gives no range for a mode shape


def test_a_run_again_keeps_the_field_and_a_bad_file_what_is_shown(
    view: ResultsView, qtbot: QtBot, tmp_path: Path
) -> None:
    view.open(DATA / "cantilever")
    wait(qtbot, view)
    view.field_box.setCurrentIndex(1)
    wait(qtbot, view)
    view.open(DATA / "cantilever")
    wait(qtbot, view)
    assert view.field_box.currentIndex() == 1
    with pytest.raises(ResultsError):
        view.open(tmp_path)
    assert view.field is not None and view.field.name == "von_mises_stress"
    folder = tmp_path / "broken"
    shutil.copytree(DATA / "ramped_wall", folder)
    (folder / "heating_heat000003.pvtu").unlink()
    view.open(folder)
    wait(qtbot, view)
    view.frame_box.setCurrentIndex(3)
    wait(qtbot, view)
    assert "heating_heat000003.pvtu is missing" in view.status.text()
    assert not view.section_box.isEnabled()
    view.frame_box.setCurrentIndex(4)  # the others still show
    wait(qtbot, view)
    assert "t = 240 s" in view.status.toolTip()
    assert view.section_box.isEnabled()


def test_too_old_an_opengl_leaves_the_values(qtbot: QtBot) -> None:
    old = GraphicsCheck(ok=False, reason="the driver offers OpenGL 1.1")
    view = ResultsView(render=True, graphics=old)
    qtbot.addWidget(view)
    view.open(DATA / "heated_plate")
    wait(qtbot, view)
    assert view.scene is None
    assert "OpenGL 1.1" in view.canvas.placeholder.text()
    assert "values below" in view.canvas.placeholder.text()
    assert "20 to 48.853 \N{DEGREE SIGN}C" in view.status.toolTip()


@pytest.fixture
def window(
    qtbot: QtBot,
    complete_schema: dict[str, Any],
    examples: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> MainWindow:
    folder = tmp_path / "model"
    shutil.copytree(examples / "thermal" / "heated_plate", folder)
    main = MainWindow(
        schema=complete_schema,
        engine_settings=EngineSettings(use_engine_file=False, mode="native"),
        render_3d=False,
    )
    qtbot.addWidget(main)
    monkeypatch.setattr(main, "confirm_discard", lambda: True)
    monkeypatch.setattr(main, "confirm_abort", lambda: True)  # a test that failed in a run
    errors: list[str] = []
    monkeypatch.setattr(main, "report_error", errors.append)
    main.errors = errors  # type: ignore[attr-defined]
    main.vtk_action.blockSignals(True)  # do not touch the user's settings
    main.vtk_action.setChecked(True)
    assert main.open_file(folder / "model.yaml")
    qtbot.waitUntil(lambda: main.last_result is not None, timeout=30_000)
    return main


def _engine_that_solved(manifest: str, *, when_told: bool = False) -> Any:
    """A process factory: an engine that says it wrote ``manifest``.

    At once, or when the test calls ``finish(qtbot)`` of the factory.
    """
    done = {
        "progress": 1,
        "event": "done",
        "elapsed_s": 0.1,
        "ok": True,
        "output_dir": str(Path(manifest).parent),
        "manifest": manifest,
    }
    wait_for_it = "sys.stdin.readline(); " if when_told else ""
    code = f"import sys; {wait_for_it}sys.stderr.write({json.dumps(done)!r} + chr(10))"
    engines = []

    def popen(_command: list[str], **options: Any) -> Any:
        if when_told:
            options["stdin"] = subprocess.PIPE
        engines.append(subprocess.Popen([sys.executable, "-c", code], **options))
        return engines[-1]

    def finish(qtbot: QtBot) -> None:
        qtbot.waitUntil(lambda: bool(engines), timeout=30_000)  # a thread starts it
        engines[-1].stdin.close()

    popen.finish = finish  # type: ignore[attr-defined]
    return popen


def test_a_run_ends_with_its_results(window: MainWindow, qtbot: QtBot) -> None:
    folder = window.document.base_folder
    shutil.copytree(DATA / "heated_plate", folder / "results" / "heated_plate")
    window.run_popen = _engine_that_solved("results/heated_plate/manifest.json")
    assert window.view_tabs.currentWidget() is window.view
    assert window.run_model()
    # The files the view reads were asked for, in the model and where the user sees it.
    assert list(window.document.value(("output", "formats"))) == ["xdmf", "vtk"]
    assert "formats: [xdmf, vtk]" in (folder / "model.yaml").read_text(encoding="utf-8")
    assert "Added vtk" in window.log.toPlainText()
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    assert window.view_tabs.currentWidget() is window.results_view
    wait(qtbot, window.results_view)
    assert "20 to 48.853 \N{DEGREE SIGN}C" in window.results_view.status.toolTip()
    degrees = "\N{DEGREE SIGN}C"
    said = f"Lowest 20 {degrees} \N{MIDDLE DOT} Highest 48.85 {degrees}"
    assert window.results_view.status.text() == said
    assert "Results of heated_plate" in window.log.toPlainText()
    window.new_model()  # another model: these are not its results
    assert window.results_view.results is None
    assert window.view_tabs.currentWidget() is window.view


def _run_to_its_end(window: MainWindow, qtbot: QtBot) -> None:
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    wait(qtbot, window.results_view)


def test_a_run_that_ends_well_passes_to_its_results(window: MainWindow, qtbot: QtBot) -> None:
    folder = window.document.base_folder
    shutil.copytree(DATA / "heated_plate", folder / "results" / "heated_plate")
    condition = ("physics", "heat", "boundary_conditions", 0)
    window.select_path(condition)
    assert window.step is Step.PHYSICS
    window.run_popen = _engine_that_solved("results/heated_plate/manifest.json")
    assert window.run_model()
    _run_to_its_end(window, qtbot)
    assert window.step is Step.RESULTS
    assert window.view_tabs.currentWidget() is window.results_view
    window.go_to_step(Step.PHYSICS)
    assert window.selected_path == condition  # where the user was


def test_an_edit_while_the_model_runs_keeps_the_step(window: MainWindow, qtbot: QtBot) -> None:
    folder = window.document.base_folder
    shutil.copytree(DATA / "heated_plate", folder / "results" / "heated_plate")
    window.go_to_step(Step.MATERIALS)
    window.run_popen = _engine_that_solved("results/heated_plate/manifest.json")
    assert window.run_model()
    window.document.set_value(("description",), "changed")
    _run_to_its_end(window, qtbot)
    assert window.step is Step.MATERIALS
    assert window.results_view.results is not None


@pytest.mark.parametrize("keys", ["", "12"], ids=["about to type", "half typed"])
def test_a_field_in_use_keeps_the_step(window: MainWindow, qtbot: QtBot, keys: str) -> None:
    line = _run_with_a_field(window, qtbot)
    line.setFocus()
    qtbot.waitUntil(line.hasFocus, timeout=5_000)
    qtbot.keyClicks(line, keys)  # and no Enter: the model does not have it yet
    typed = line.text()
    window.run_popen.finish(qtbot)  # type: ignore[attr-defined]
    _run_to_its_end(window, qtbot)
    assert window.results_view.results is not None
    assert window.step is Step.PHYSICS
    assert line.hasFocus()
    assert line.text() == typed


@pytest.mark.parametrize("keys", ["", "k"], ids=["about to type", "half typed"])
def test_a_unit_box_in_use_keeps_the_step(window: MainWindow, qtbot: QtBot, keys: str) -> None:
    _run_with_a_field(window, qtbot)
    assert window.form is not None
    boxes = window.form.findChildren(QComboBox)
    unit = next(b for b in boxes if b.isVisible() and b.isEditable())
    unit.setFocus()
    qtbot.waitUntil(unit.hasFocus, timeout=5_000)
    qtbot.keyClicks(unit, keys)
    typed = unit.currentText()
    window.run_popen.finish(qtbot)  # type: ignore[attr-defined]
    _run_to_its_end(window, qtbot)
    assert window.step is Step.PHYSICS
    assert unit.currentText() == typed


def test_the_field_the_run_began_in_does_not_keep_the_step(
    window: MainWindow, qtbot: QtBot
) -> None:
    window.vtk_action.setChecked(False)  # else the form is built again before the run
    line = _run_with_a_field(window, qtbot, focus_first=True)
    assert line.hasFocus()
    window.run_popen.finish(qtbot)  # type: ignore[attr-defined]
    _run_to_its_end(window, qtbot)
    assert window.step is Step.RESULTS


def test_the_field_the_run_began_in_may_be_gone(window: MainWindow, qtbot: QtBot) -> None:
    window.vtk_action.setChecked(False)
    line = _run_with_a_field(window, qtbot, focus_first=True)
    window.select_path(("physics", "heat", "boundary_conditions", 1))
    qtbot.waitUntil(lambda: not isValid(line), timeout=5_000)  # its form was deleted
    other = _visible_line(window)
    other.setFocus()
    qtbot.waitUntil(other.hasFocus, timeout=5_000)
    window.run_popen.finish(qtbot)  # type: ignore[attr-defined]
    _run_to_its_end(window, qtbot)
    assert window.step is Step.PHYSICS
    assert other.hasFocus()


def _visible_line(window: MainWindow) -> QLineEdit:
    assert window.form is not None
    return next(e for e in window.form.findChildren(QLineEdit) if e.isVisible())


def _run_with_a_field(window: MainWindow, qtbot: QtBot, *, focus_first: bool = False) -> QLineEdit:
    """Start a run that ends when told, and return a field of the form shown meanwhile."""
    folder = window.document.base_folder
    shutil.copytree(DATA / "heated_plate", folder / "results" / "heated_plate")
    window.select_path(("physics", "heat", "boundary_conditions", 0))
    window.show()
    window.activateWindow()
    if focus_first:
        line = _visible_line(window)
        line.setFocus()
        qtbot.waitUntil(line.hasFocus, timeout=5_000)
    window.run_popen = _engine_that_solved("results/heated_plate/manifest.json", when_told=True)
    assert window.run_model()
    return _visible_line(window)


def test_a_run_that_fails_keeps_the_step(window: MainWindow, qtbot: QtBot) -> None:
    window.go_to_step(Step.MATERIALS)

    def popen(_command: list[str], **options: Any) -> Any:
        return subprocess.Popen([sys.executable, "-c", "raise SystemExit(3)"], **options)

    window.run_popen = popen
    assert window.run_model()
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    assert window.last_outcome is not None
    assert not window.last_outcome.ok
    assert window.step is Step.MATERIALS
    assert window.view_tabs.currentWidget() is window.view


def test_results_that_cannot_be_shown_keep_the_step(window: MainWindow, qtbot: QtBot) -> None:
    window.go_to_step(Step.MATERIALS)
    window.run_popen = _engine_that_solved("results/nowhere/manifest.json")
    assert window.run_model()
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    assert window.step is Step.MATERIALS


def test_the_model_is_left_alone_when_vtk_is_turned_off(window: MainWindow, qtbot: QtBot) -> None:
    before = window.document.text
    window.vtk_action.setChecked(False)
    window.run_popen = _engine_that_solved("results/nowhere/manifest.json")
    assert window.run_model()
    assert window.document.text == before
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    # There is no such manifest: the log says so, without a dialog.
    assert "Results: no run manifest" in window.log.toPlainText()
    assert window.errors == []  # type: ignore[attr-defined]


def test_open_results_from_the_menu(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(window, "ask_results_path", lambda: DATA / "cantilever" / "manifest.json")
    window.results_action.trigger()
    assert window.results_view.field_box.count() == 2
    assert window.view_tabs.currentWidget() is window.results_view
    assert not window.open_results(tmp_path / "manifest.json")
    assert "no run manifest" in window.errors[-1]  # type: ignore[attr-defined]


def test_the_view_draws_in_the_window(qtbot: QtBot) -> None:
    graphics = check_graphics()
    if not graphics.ok:
        pytest.skip(graphics.reason)
    view = ResultsView(graphics=graphics)
    qtbot.addWidget(view)
    view.resize(900, 600)
    view.show()
    view.open(DATA / "cantilever")
    wait(qtbot, view)
    if view.scene is None:
        pytest.skip(view.canvas.placeholder.text())
    assert view.scene.title == "displacement (mm)"
    view.warp_box.setChecked(True)
    wait(qtbot, view)
    view.arrows_box.setChecked(True)
    view.section_box.setCurrentIndex(2)
    assert view.scene.drawn.n_points > 0
    # A cut across the beam: 0.1 m high, and tilted by the bending, not flat, once deformed.
    drawn = view.scene.drawn.points
    assert np.ptp(drawn[:, 1]) == pytest.approx(0.1, rel=0.01)
    assert 0.0 < np.ptp(drawn[:, 0]) < 0.02
    view.field_box.setCurrentIndex(1)
    wait(qtbot, view)
    assert view.scene.title == "von mises stress (MPa)"
    view.clear()
    assert bar_texts(view.canvas.plotter) == ()
    view.close_view()


# ------------------------------------------------------------------ before the first run
def test_without_results_the_view_offers_to_run_the_model(
    window: MainWindow, qtbot: QtBot
) -> None:
    folder = window.document.base_folder
    shutil.copytree(DATA / "heated_plate", folder / "results" / "heated_plate")
    window.show()
    window.activateWindow()
    window.go_to_step(Step.RESULTS)
    view, nothing = window.results_view, window.results_view.nothing
    assert nothing.isVisible() and not view.field_box.isVisible()
    assert nothing.title.text() == "No results yet"
    assert nothing.run_button.isEnabled() and not nothing.reason.isVisible()
    window.run_popen = _engine_that_solved("results/heated_plate/manifest.json", when_told=True)
    nothing.run_button.setFocus()
    qtbot.waitUntil(nothing.run_button.hasFocus, timeout=5_000)
    qtbot.keyClick(nothing.run_button, Qt.Key.Key_Space)
    assert window.running
    assert nothing.title.text() == "The model is running"
    assert not nothing.run_button.isVisible() and nothing.open_button.isVisible()
    assert nothing.title.hasFocus(), "not on a field of the form"
    window.run_popen.finish(qtbot)
    _run_to_its_end(window, qtbot)
    assert not nothing.isVisible() and view.field_box.isVisible()
    window.new_model()
    window.go_to_step(Step.RESULTS)
    assert nothing.isVisible() and nothing.title.text() == "No results yet"


def test_a_model_that_cannot_run_says_why_in_the_results(window: MainWindow, qtbot: QtBot) -> None:
    window.show()
    window.go_to_step(Step.RESULTS)
    nothing = window.results_view.nothing
    text = window.document.text
    window.yaml_editor.setPlainText(text.replace("max_size: 2 mm", "max_size: 2 K"))
    qtbot.waitUntil(lambda: not nothing.run_button.isEnabled(), timeout=30_000)
    assert nothing.reason.isVisible() and "errors" in nothing.reason.text()
    assert nothing.run_button.toolTip() == nothing.reason.text()
    window.yaml_editor.setPlainText(text)
    qtbot.waitUntil(nothing.run_button.isEnabled, timeout=30_000)
    assert not nothing.reason.isVisible()
    window.set_document(ModelDocument())
    qtbot.waitUntil(lambda: not nothing.run_button.isEnabled(), timeout=30_000)
    assert "not complete" in nothing.reason.text()


def test_a_run_that_fails_is_told_in_the_results(window: MainWindow, qtbot: QtBot) -> None:
    def popen(_command: list[str], **options: Any) -> Any:
        return subprocess.Popen([sys.executable, "-c", "raise SystemExit(3)"], **options)

    window.run_popen = popen
    nothing = window.results_view.nothing
    assert window.run_model()
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=30_000)
    assert nothing.title.text() == "The last run failed" and nothing.run_button.isEnabled()
    window.new_model()
    assert nothing.title.text() == "No results yet"


def test_opening_results_shows_the_controls_and_keeps_the_keyboard(
    window: MainWindow, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(window, "ask_results_path", lambda: DATA / "heated_plate")
    window.show()
    window.activateWindow()
    window.go_to_step(Step.RESULTS)
    view = window.results_view
    view.nothing.open_button.setFocus()
    qtbot.waitUntil(view.nothing.open_button.hasFocus, timeout=5_000)
    qtbot.keyClick(view.nothing.open_button, Qt.Key.Key_Space)
    wait(qtbot, view)
    assert view.work.isVisible() and view.field_box.hasFocus()
