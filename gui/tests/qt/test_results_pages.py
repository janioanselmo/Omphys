"""The plots, the tables and the animation of the results view, against the manifests."""

from __future__ import annotations

import csv
import shutil
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from omphys_gui.model.graphics import GraphicsCheck, check_graphics
from omphys_gui.model.plots import Curve, Plot
from omphys_gui.qt.plot import PlotPanel
from omphys_gui.view3d.results_widget import ResultsView

DATA = Path(__file__).resolve().parents[1] / "data"


def wait(qtbot: QtBot, view: ResultsView) -> None:
    """Wait for the frame asked for."""
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)


@pytest.fixture
def view(qtbot: QtBot) -> ResultsView:
    """A view on a machine without OpenGL: everything here works but the picture."""
    widget = ResultsView(graphics=GraphicsCheck(ok=False, reason="no OpenGL here"))
    qtbot.addWidget(widget)
    widget.resize(900, 600)
    widget.show()
    return widget


def test_the_line_plot_follows_the_controls(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "cantilever")
    page = view.line_page
    view.pages.setCurrentWidget(page)
    wait(qtbot, view)
    qtbot.waitUntil(lambda: page.panel.plot is not None, timeout=60_000)
    assert page.line_box.currentText() == "Along x, through the middle"  # the longest first
    assert [page.line_box.itemText(i) for i in range(page.line_box.count())][1:] == [
        "Along y, through the middle",
        "Probe axis",
        "Between two points",
    ]
    assert page.panel.drawn
    assert page.panel.axes.get_xlabel() == "distance along the line (m)"
    assert page.panel.axes.get_ylabel() == "displacement magnitude (mm)"
    page.line_box.setCurrentIndex(2)
    view.component_box.setCurrentIndex(2)
    qtbot.waitUntil(
        lambda: page.panel.plot is not None and page.panel.plot.y_name == "displacement y",
        timeout=60_000,
    )
    plot = page.panel.plot
    assert plot is not None and view.results is not None
    entry = view.results.manifest["probes"][0]
    assert len(plot.x) == entry["points"] == page.points_box.value()
    assert plot.y_unit == "mm"
    assert min(plot.curves[0].y) == pytest.approx(1e3 * entry["min"][1], rel=1e-9)
    assert "Interpolated between" in page.panel.note.text()


def test_a_line_typed_and_one_that_is_wrong(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "heated_plate")
    page = view.line_page
    view.pages.setCurrentWidget(page)
    qtbot.waitUntil(lambda: page.panel.plot is not None, timeout=60_000)
    page.start_edit.setText("0, 10 mm")
    page.end_edit.setText("somewhere")
    page.end_edit.editingFinished.emit()
    assert page.line_box.currentText() == "Between two points"
    assert "'somewhere' is not a coordinate" in page.panel.note.text()
    assert page.panel.plot is None and not page.panel.export_button.isEnabled()
    page.end_edit.setText("100 mm, 10 mm")
    page.end_edit.editingFinished.emit()
    qtbot.waitUntil(lambda: page.panel.plot is not None, timeout=60_000)
    assert page.panel.plot is not None
    assert page.panel.plot.x_unit == "mm"
    assert page.panel.plot.x[-1] == pytest.approx(100.0)


def test_the_probes_over_time_and_their_export(
    view: ResultsView, qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = view.open(DATA / "ramped_wall")
    page = view.probe_page
    view.pages.setCurrentWidget(page)
    qtbot.waitUntil(lambda: page.panel.plot is not None, timeout=60_000)
    assert page.panel.axes.get_xlabel() == "time (s)"
    assert page.panel.axes.get_ylabel() == "temperature (\N{DEGREE SIGN}C)"
    assert len(page.panel.axes.lines) == 2
    assert not page.time_box.isEnabled()
    page.panel.point_at(10)
    assert "time 600 s: front 70 \N{DEGREE SIGN}C, middle" in page.panel.note.text()
    target = tmp_path / "probes.csv"
    monkeypatch.setattr(page.panel, "ask_export_path", lambda: target)
    page.panel.export_button.click()
    with target.open(encoding="utf-8", newline="") as stream:
        last = list(csv.reader(stream))[-1]
    entries = {e["probe"]: e for e in results.manifest["probes"]}
    assert [float(v) for v in last] == [
        600.0,
        pytest.approx(entries["front"]["value"] - 273.15, abs=1e-9),
        pytest.approx(entries["middle"]["value"] - 273.15, abs=1e-9),
    ]
    page.series_box.setCurrentIndex(1)
    assert page.time_box.isEnabled() and page.time_box.currentText() == "t = 600 s"
    page.time_box.setCurrentIndex(0)
    assert page.panel.plot is not None and page.panel.plot.title.endswith("t = 0 s")
    assert not page.panel.export(tmp_path / "no" / "folder.csv")
    assert "Not written" in page.panel.note.text()


def test_a_run_without_probes_or_with_their_file_lost(
    view: ResultsView, qtbot: QtBot, tmp_path: Path
) -> None:
    view.open(DATA / "heated_plate")
    view.pages.setCurrentWidget(view.probe_page)
    assert "has no probes" in view.probe_page.panel.note.text()
    folder = tmp_path / "run"
    shutil.copytree(DATA / "ramped_wall", folder)
    (folder / "heating_heat_probes.csv").unlink()
    view.open(folder)
    qtbot.waitUntil(lambda: "is missing" in view.probe_page.panel.note.text(), timeout=60_000)


def test_the_quantities_are_the_manifests(view: ResultsView, qtbot: QtBot) -> None:
    results = view.open(DATA / "heated_plate")
    page = view.quantity_page
    view.pages.setCurrentWidget(page)
    model = page.panel.table_view.model()
    assert page.panel.table is not None
    value, unit = (page.panel.table.header.index(name) for name in ("value", "unit"))
    entries = results.manifest["boundary_quantities"]
    assert {entry["unit"] for entry in entries} == {"W/m"}
    for row, entry in enumerate(entries):
        cell = model.index(row, value)
        assert model.index(row, unit).data() == "kW/m"  # it suits the largest, 2000 W/m
        assert cell.data() == f"{entry['value'] / 1000:.6g}"
        shown = float(cell.data(Qt.ItemDataRole.ToolTipRole))
        assert shown == pytest.approx(entry["value"] / 1000, rel=1e-14, abs=0)


def test_a_mode_is_chosen_from_its_table(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "cantilever_modes")
    wait(qtbot, view)
    view.pages.setCurrentWidget(view.quantity_page)
    table = view.quantity_page.panel.table_view
    table.activated.emit(table.model().index(2, 0))
    wait(qtbot, view)
    assert view.frame_box.currentText() == "mode 3: 253.4 Hz"
    assert view.pages.currentWidget() is view.canvas
    view.play_button.click()  # nothing can be drawn: it stops by itself
    qtbot.waitUntil(lambda: not view.playing, timeout=60_000)


def test_the_steps_play_with_one_range(view: ResultsView, qtbot: QtBot) -> None:
    """Also over the line, whose vertical axis stays the same."""
    view.open(DATA / "ramped_wall")
    wait(qtbot, view)
    page = view.line_page
    view.pages.setCurrentWidget(page)
    qtbot.waitUntil(lambda: page.panel.plot is not None, timeout=60_000)
    assert view.time_slider.maximum() == 10 and view.time_slider.value() == 10
    steps: list[int] = []
    ends = set()

    def note() -> None:
        if view.span is not None:
            steps.append(view.frame_box.currentIndex())
            ends.add(page.panel.axes.get_ylim())

    page.done.connect(note)
    view.speed_box.setValue(30)
    view.play_button.click()
    assert view.play_button.text() == "Pause" and not view.fixed_box.isEnabled()
    qtbot.waitUntil(lambda: len(steps) > 13, timeout=60_000)
    view.play_button.click()
    assert view.play_button.text() == "Play" and view.fixed_box.isChecked()
    new = list(dict.fromkeys(steps[:11]))
    assert new == [10, *range(len(new) - 1)]  # after the last one, the first
    assert len(ends) == 1
    assert "Over all steps: 20 to 70 \N{DEGREE SIGN}C" in view.status.text()
    view.time_slider.setValue(4)
    wait(qtbot, view)
    assert view.frame_box.currentText() == "t = 240 s"
    qtbot.wait(100)
    assert view.frame_box.currentIndex() == 4  # it does not go on
    view.fixed_box.setChecked(False)
    assert "Over all steps" not in view.status.text()


def test_a_step_that_is_lost_does_not_stop_the_animation(
    view: ResultsView, qtbot: QtBot, tmp_path: Path
) -> None:
    folder = tmp_path / "run"
    shutil.copytree(DATA / "ramped_wall", folder)
    (folder / "heating_heat000001.pvtu").unlink()
    view.open(folder)
    wait(qtbot, view)
    view.speed_box.setValue(30)
    seen: set[int] = set()
    view.frame_box.currentIndexChanged.connect(seen.add)
    view.play_button.click()
    qtbot.waitUntil(lambda: len(seen) == 11, timeout=60_000)
    view.clear()  # while it plays
    assert not view.playing and view.results is None


def test_steady_results_do_not_play(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "heated_plate")
    wait(qtbot, view)
    assert not view.play_button.isEnabled()
    assert not view.time_slider.isEnabled() and not view.fixed_box.isEnabled()


def test_a_plot_of_one_point_is_a_table(qtbot: QtBot) -> None:
    panel = PlotPanel(None, "values")  # type: ignore[arg-type]
    qtbot.addWidget(panel)
    panel.show_plot(Plot("t", "time", "s", "heat", "W", (0.0,), (Curve("a", (1.0,)),)))
    assert not panel.drawn and not panel.table_button.isEnabled()
    many = tuple(Curve(f"p{i}", (1.0, 2.0)) for i in range(9))
    panel.show_plot(Plot("t", "time", "s", "heat", "W", (0.0, 1.0), many))
    assert panel.drawn and len(panel.axes.lines) == 8
    assert "The first 8 of 9 curves" in panel.note.text()
    panel.table_button.click()
    assert not panel.drawn
    assert panel.table_view.model().columnCount() == 10


def test_a_mode_swings_in_the_window(qtbot: QtBot) -> None:
    graphics = check_graphics()
    if not graphics.ok:
        pytest.skip(graphics.reason)
    view = ResultsView(graphics=graphics)
    qtbot.addWidget(view)
    view.resize(900, 600)
    view.show()
    view.open(DATA / "cantilever_modes")
    wait(qtbot, view)
    if view.scene is None:
        pytest.skip(view.canvas.placeholder.text())
    scene = view.scene
    still = np.array(view.mesh.points)
    view.speed_box.setValue(30)
    view.play_button.click()
    heights: list[float] = []

    def far() -> bool:
        heights.append(float(np.abs(np.asarray(scene.drawn.points) - still).max()))
        return len(heights) > 5 and max(heights) > 4 * min(heights[2:])

    qtbot.waitUntil(far, timeout=60_000)
    assert view.warp_box.isChecked()
    view.play_button.click()
    # Paused: the whole shape again.
    drawn = np.abs(np.asarray(scene.drawn.points) - still).max()
    assert drawn == pytest.approx(max(heights), rel=0.05)
    view.close_view()
