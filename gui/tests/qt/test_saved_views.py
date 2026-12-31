"""Views of the results kept in the model: saved, drawn again after a run, changed (ADR 0076)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from pydantic import TypeAdapter
from pytestqt.qtbot import QtBot

from omphys.application.dto.schema import ViewDoc
from omphys_gui.model import views
from omphys_gui.model.graphics import check_graphics
from omphys_gui.model.results import open_results
from omphys_gui.model.run import EngineSettings
from omphys_gui.model.steps import Step
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.saved_views import ViewPanel
from omphys_gui.view3d import results_views
from omphys_gui.view3d.results import Display, ResultsScene, load_frame
from omphys_gui.view3d.results_views import show
from omphys_gui.view3d.results_widget import ResultsView

from .test_results_view import _engine_that_solved, wait

DATA = Path(__file__).resolve().parents[1] / "data"
MODEL_VIEW: TypeAdapter[Any] = TypeAdapter(ViewDoc)


def captured(view: ResultsView) -> dict[str, Any] | None:
    """Return what the window would save: whatever it is, the model file must take it."""
    kept = results_views.captured(view)
    if kept is not None:
        MODEL_VIEW.validate_python(kept)
    return kept


VIEWS = """
views:
  Hot corner: {type: picture, field: temperature, physics: heat, cut: {type: clip, normal: y}}
  Gone: {type: picture, field: pressure, physics: flow}
"""


@pytest.fixture
def view(qtbot: QtBot) -> ResultsView:
    widget = ResultsView(render=False)
    qtbot.addWidget(widget)
    return widget


@pytest.fixture
def window(
    qtbot: QtBot,
    complete_schema: dict[str, Any],
    examples: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> MainWindow:
    model = tmp_path / "model.yaml"
    text = (examples / "thermal" / "heated_plate" / "model.yaml").read_text(encoding="utf-8")
    model.write_text(text + VIEWS, encoding="utf-8")
    main = MainWindow(
        schema=complete_schema,
        engine_settings=EngineSettings(use_engine_file=False, mode="native"),
        render_3d=False,
    )
    qtbot.addWidget(main)
    monkeypatch.setattr(main, "confirm_discard", lambda: True)
    monkeypatch.setattr(main, "confirm_abort", lambda: True)
    main.errors = []  # type: ignore[attr-defined]
    monkeypatch.setattr(main, "report_error", main.errors.append)  # type: ignore[attr-defined]
    main.vtk_action.blockSignals(True)  # do not touch the user's settings
    assert main.open_file(model)
    qtbot.waitUntil(lambda: main.last_result is not None, timeout=30_000)
    assert main.last_result is not None and main.last_result.ok
    return main


def _panel(window: MainWindow) -> ViewPanel:
    panel = window.settings.form
    assert isinstance(panel, ViewPanel)
    return panel


def _settled(window: MainWindow, qtbot: QtBot) -> None:
    wait(qtbot, window.results_view)
    qtbot.waitUntil(lambda: not window.saved_views._timer.isActive())


# ---------------------------------------------------------------------- the results view alone
def test_a_picture_comes_back_as_it_was(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "cantilever")
    wait(qtbot, view)
    view.field_box.setCurrentIndex(1)
    wait(qtbot, view)
    view.section_box.setCurrentIndex(2)
    view.axis_box.setCurrentIndex(1)
    view.position_slider.setValue(30)
    view.warp_box.setChecked(True)
    wait(qtbot, view)
    view.scale_box.setValue(300.0)
    kept, drawn = captured(view), view.display
    assert kept == {
        "type": "picture",
        "field": "von_mises_stress",
        "physics": "solid",
        "cut": {"type": "slice", "normal": "y", "position": 0.3},
        "deformed": 300.0,
    }
    view.clear()
    view.open(DATA / "cantilever")
    wait(qtbot, view)
    view.field_box.setCurrentIndex(0)
    view.section_box.setCurrentIndex(0)
    view.warp_box.setChecked(False)
    wait(qtbot, view)
    show(view, kept)
    wait(qtbot, view)
    assert view.display == drawn and captured(view) == kept


def test_instants_components_and_colours(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "ramped_wall")
    show(view, {"type": "picture", "field": "temperature", "time": "2 min", "same_colours": True})
    wait(qtbot, view)
    assert view.frame is not None and view.frame.value == 120.0
    qtbot.waitUntil(lambda: view.span is not None, timeout=60_000)
    assert view.notice.isHidden()
    show(view, {"type": "picture", "field": "temperature", "time": "130 s"})
    wait(qtbot, view)
    assert "closest, 120 s" in view.notice.text() and not view.notice.isHidden()
    assert view.span is None
    view.frame_box.setCurrentIndex(0)  # chosen by hand: nothing more to say
    assert view.notice.isHidden()
    view.open(DATA / "cantilever_modes")
    show(view, {"type": "picture", "field": "displacement", "mode": 2, "component": "y"})
    wait(qtbot, view)
    assert view.frame is not None and view.frame.value == 2
    assert view.component_box.currentText() == "y"
    now = captured(view)
    assert now is not None and (now["mode"], now["component"]) == (2, "y")


def test_the_animation_comes_back(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "ramped_wall")
    wait(qtbot, view)
    old = captured(view)
    assert old is not None and "pictures_per_second" not in old  # as before, where it is 10
    view.speed_box.setValue(25)
    view.fixed_box.setChecked(True)
    kept = captured(view)
    assert kept == {**old, "same_colours": True, "pictures_per_second": 25}
    assert "Animation: 25 per second" in views.described(kept)
    show(view, old)
    wait(qtbot, view)
    assert view.speed_box.value() == 10 and not view.fixed_box.isChecked()
    assert captured(view) == old
    show(view, kept)
    wait(qtbot, view)
    assert not view.playing  # it opens still, at its instant
    assert captured(view) == kept
    view.open(DATA / "heated_plate")  # a single instant: there is nothing to play
    wait(qtbot, view)
    view.speed_box.setValue(7)
    show(view, {"type": "picture", "field": "temperature"})
    wait(qtbot, view)
    now = captured(view)
    assert view.speed_box.value() == 7
    assert now is not None and "pictures_per_second" not in now


def test_a_view_saved_while_it_plays_keeps_the_same_colours(
    view: ResultsView, qtbot: QtBot
) -> None:
    view.open(DATA / "ramped_wall")
    wait(qtbot, view)
    view.play_button.setChecked(True)
    qtbot.waitUntil(lambda: captured(view) is not None, timeout=60_000)
    now = captured(view)
    view.play_button.setChecked(False)
    assert now is not None and now["same_colours"]


def test_a_cut_written_by_hand_is_drawn_exactly_there(view: ResultsView, qtbot: QtBot) -> None:
    kept = {
        "type": "picture",
        "field": "temperature",
        "physics": "heat",
        "cut": {"type": "slice", "normal": "y", "position": 0.3333},
    }
    view.open(DATA / "heated_plate")
    show(view, kept)
    wait(qtbot, view)
    assert view.display.section.fraction == 0.3333 and view.position_slider.value() == 33
    assert captured(view) == kept
    view.position_slider.setValue(40)
    assert view.display.section.fraction == 0.4


def test_a_line_and_its_table_come_back(view: ResultsView, qtbot: QtBot) -> None:
    line = view.line_page
    view.open(DATA / "heated_plate")
    show(view, {"type": "line", "field": "temperature", "along": "y", "points": 11})
    qtbot.waitUntil(lambda: line.panel.plot is not None, timeout=60_000)
    assert view.pages.currentWidget() is line
    assert line.line_box.currentText() == "Along y, through the middle"
    assert captured(view) == {
        "type": "line",
        "field": "temperature",
        "physics": "heat",
        "along": "y",
        "points": 11,
    }
    ends = {"from": ["0 mm", "5 mm"], "to": ["50 mm", "5 mm"]}
    show(view, {"type": "line", "field": "temperature", **ends, "as_table": True})
    wait(qtbot, view)
    now = captured(view)
    assert now is not None and now["as_table"]
    assert now["from"] == ["0 m", "0.005 m", "0 m"] and now["to"] == ["0.05 m", "0.005 m", "0 m"]
    qtbot.waitUntil(lambda: line.panel.plot is not None and len(line.panel.plot.x) == 201)
    assert line.panel.plot is not None and line.panel.plot.x[-1] == pytest.approx(50.0)  # mm
    assert not line.panel.drawn  # the table


def test_a_line_keeps_one_range_for_all_instants(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "ramped_wall")
    wait(qtbot, view)
    view.fixed_box.setChecked(True)
    view.pages.setCurrentWidget(view.line_page)
    wait(qtbot, view)
    kept = captured(view)
    assert kept is not None and (kept["type"], kept["same_colours"]) == ("line", True)
    view.fixed_box.setChecked(False)
    wait(qtbot, view)
    now = captured(view)
    assert now is not None and "same_colours" not in now
    show(view, kept)
    wait(qtbot, view)
    assert view.fixed_box.isChecked() and captured(view) == kept


def test_probes_and_tables_come_back(view: ResultsView, qtbot: QtBot) -> None:
    probes = view.probe_page
    view.open(DATA / "ramped_wall")
    kept = {
        "type": "probes",
        "field": "temperature",
        "physics": "heat",
        "probe": "through",
        "time": "60 s",
    }
    show(view, kept)
    qtbot.waitUntil(lambda: probes.panel.plot is not None, timeout=60_000)
    assert probes.time_box.currentText() == "t = 60 s"
    assert captured(view) == kept
    points = {"type": "probes", "field": "temperature", "physics": "heat"}
    show(view, points)
    assert captured(view) == points
    table = {"type": "table", "table": "probes"}
    show(view, table)
    assert view.pages.currentWidget() is view.quantity_page and captured(view) == table


@pytest.mark.parametrize(
    ("kept", "said"),
    [
        ({"type": "picture", "field": "pressure", "physics": "flow"}, "do not have pressure"),
        ({"type": "line", "field": "pressure", "along": "x"}, "do not have pressure"),
        ({"type": "probes", "field": "temperature", "probe": "axis"}, "along the probe axis"),
        ({"type": "table", "table": "modes"}, "do not have this table"),
        ({"type": "picture", "field": "temperature", "cut": "x"}, "cannot be read"),
        ({"type": "other"}, "cannot be read"),
        (None, "cannot be read"),
    ],
)
def test_what_is_gone_is_said_and_nothing_breaks(
    view: ResultsView, qtbot: QtBot, kept: Any, said: str
) -> None:
    view.open(DATA / "ramped_wall")
    wait(qtbot, view)
    show(view, kept)
    assert said in view.notice.text() and not view.notice.isHidden()
    assert captured(view) is None and view.mesh is None
    view.field_box.setCurrentIndex(0)  # and another field is a click away
    wait(qtbot, view)
    assert view.notice.isHidden() and captured(view) is not None


# ---------------------------------------------------------------------- in the window
def test_views_are_drawn_again_after_a_run(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    folder = tmp_path / "results"
    shutil.copytree(DATA / "heated_plate", folder)
    for _run in range(2):
        window.run_popen = _engine_that_solved(str(folder / "manifest.json"))
        window.vtk_action.setChecked(False)
        assert window.run_model()
        qtbot.waitUntil(lambda: not window.running, timeout=30_000)
        _settled(window, qtbot)
        assert window.step is Step.RESULTS
        assert window.selected_path == ("views", "Hot corner")  # the first one
        assert window.results_view.display.section.kind == "clip"
        assert window.results_view.axis_box.currentText() == "y"
        qtbot.waitUntil(lambda: "as it was saved" in _panel(window).state.text())
        window.results_view.section_box.setCurrentIndex(0)
        qtbot.waitUntil(_panel(window).keep_button.isEnabled)
    window.select_path(("views", "Gone"))
    assert "do not have pressure (flow)" in window.results_view.notice.text()
    assert "cannot be drawn" in _panel(window).state.text()
    assert window.errors == []  # type: ignore[attr-defined]


def test_save_change_and_undo(window: MainWindow, qtbot: QtBot) -> None:
    shown = window.results_view
    asked: list[str] = []

    def name(proposed: str) -> str:
        asked.append(proposed)
        return proposed

    window.saved_views.ask_name = name  # type: ignore[method-assign]
    assert window.open_results(DATA / "heated_plate")
    _settled(window, qtbot)
    shown.section_box.setCurrentIndex(0)  # the first saved view, drawn on arriving, has a cut
    qtbot.waitUntil(shown.save_view_button.isEnabled)
    shown.save_view_button.click()
    assert asked == ["Temperature"]
    path = ("views", "Temperature")
    assert window.selected_path == path and window.step is Step.RESULTS
    before = window.document.value(path)
    assert before == {"type": "picture", "field": "temperature", "physics": "heat"}

    shown.section_box.setCurrentIndex(2)
    qtbot.waitUntil(_panel(window).keep_button.isEnabled)
    _panel(window).keep_button.click()
    assert window.document.value((*path, "cut", "type")) == "slice"
    qtbot.waitUntil(lambda: not _panel(window).keep_button.isEnabled())
    window.undo()  # the view, and the picture with it
    _settled(window, qtbot)
    assert window.document.value(path) == before
    assert shown.display.section.kind == "none"

    shown.section_box.setCurrentIndex(1)
    qtbot.waitUntil(_panel(window).back_button.isEnabled)
    _panel(window).back_button.click()
    assert shown.display.section.kind == "none"
    _panel(window).copy_button.click()
    assert window.selected_path == ("views", "Temperature (2)")
    assert window.move_selected(-1) and window.remove_selected()
    assert views.names(window.document.data) == ("Hot corner", "Gone", "Temperature")


def test_a_view_waits_for_results(window: MainWindow) -> None:
    window.go_to_step(Step.RESULTS)
    assert window.selected_path == ("views", "Hot corner")
    panel = _panel(window)
    assert "run the model" in panel.state.text()
    assert not panel.keep_button.isEnabled() and panel.copy_button.isEnabled()
    assert panel.about.text() == "Picture: temperature\nClip in y, 50 %"


# ---------------------------------------------------------------------- the point of view
def test_the_point_of_view_comes_back_also_on_a_larger_geometry() -> None:
    if not check_graphics().ok:
        pytest.skip("VTK does not draw here")
    import pyvista as pv

    field = open_results(DATA / "cantilever").fields[0]
    mesh = load_frame(field, field.frames[-1])
    plotter = pv.Plotter(off_screen=True, window_size=[300, 200])
    try:
        scene = ResultsScene(plotter)
        scene.show(mesh, field, Display())
        assert scene.camera_moved() is None
        plotter.camera.azimuth = 30
        plotter.camera.zoom(1.5)  # the zoom of the window's size is not a point of view
        kept = scene.camera_moved()
        assert kept is not None
        scene.show(mesh, field, Display())
        assert scene.camera_moved() is None
        scene.show(mesh, field, Display(), camera=kept)
        assert scene.camera_moved() == kept
        larger = mesh.copy()
        larger.points = 10.0 * mesh.points + 3.0
        scene.show(larger, field, Display(), camera=kept)
        again = scene.camera_moved()
        assert again is not None and views.same({"camera": kept}, {"camera": again})
    finally:
        plotter.close()
