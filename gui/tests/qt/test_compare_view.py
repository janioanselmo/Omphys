"""The run before beside the one of now: one camera, one scale of colours, one bar."""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import pyvista as pv
from PySide6.QtCore import QSize, Qt
from pytestqt.qtbot import QtBot

from omphys_gui.model.graphics import check_graphics
from omphys_gui.model.results import RunResults, open_results
from omphys_gui.view3d.bar import bar_texts
from omphys_gui.view3d.canvas import Canvas
from omphys_gui.view3d.results import ARROWS_ACTOR, EQUAL_ACTOR, STREAMLINES_ACTOR
from omphys_gui.view3d.results_widget import ResultsView

DATA = Path(__file__).resolve().parents[1] / "data"


def write(
    folder: Path, size: tuple[float, float, float], rise: float, times: Any = (0.0,)
) -> Path:
    """Write the results of a box, warmer along x, as Omphys does."""
    folder.mkdir(parents=True)
    sets = []
    for number, time in enumerate(times):
        spacing = tuple(side / 4 for side in size)
        mesh = pv.ImageData(dimensions=(5, 5, 5), spacing=spacing).cast_to_unstructured_grid()
        places = np.asarray(mesh.points)
        mesh.point_data["temperature"] = 300.0 + rise * places[:, 0] / size[0] + time
        mesh.save(folder / f"steady_heat{number:06d}.vtu")
        sets.append(f'<DataSet timestep="{time}" file="steady_heat{number:06d}.vtu"/>')
    (folder / "steady_heat.pvd").write_text(
        f'<VTKFile type="Collection"><Collection>{"".join(sets)}</Collection></VTKFile>',
        encoding="utf-8",
    )
    manifest = json.loads((DATA / "heated_plate" / "manifest.json").read_text(encoding="utf-8"))
    manifest["files"] = [f"results/{folder.name}/steady_heat.pvd"]
    manifest["model"] = {"name": "block", "space": "3d"}
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return folder


@pytest.fixture
def runs(tmp_path: Path) -> tuple[Path, RunResults]:
    now = write(tmp_path / "now", (1.0, 1.0, 1.6), 20.0)
    return now, open_results(write(tmp_path / "before", (1.0, 1.0, 1.0), 40.0))


@pytest.fixture
def drawn(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> Iterator[ResultsView]:
    if not check_graphics().ok:
        pytest.skip("VTK cannot draw here")

    def opened(canvas: Canvas) -> Any:
        if canvas.plotter is None:
            canvas.plotter = pv.Plotter(off_screen=True, window_size=(500, 400))
            canvas.plotter.show(auto_close=False)  # from now on it draws when it is asked to
        return canvas.plotter

    monkeypatch.setattr(Canvas, "open", opened)
    view = ResultsView()
    qtbot.addWidget(view)
    view.resize(1000, 700)
    view.show()
    yield view
    view.close_view()


def wait(qtbot: QtBot, view: ResultsView) -> None:
    def ready() -> bool:
        waits = view.comparison.on and (
            view.mesh is None or view.comparison.ready(view.display) is None
        )
        return not (view.busy or view.finding or waits)

    qtbot.waitUntil(ready, timeout=60_000)
    qtbot.wait(20)  # what one figure asks of the other


def cameras(view: ResultsView) -> list[tuple[Any, ...]]:
    assert view.scene is not None and view.comparison.scene is not None
    return [
        (*c.position, *c.focal_point, *c.up, c.view_angle, *c.GetWindowCenter())
        for c in (view.comparison.scene.plotter.camera, view.scene.plotter.camera)
    ]


def alone(view: ResultsView) -> list[bool]:
    buttons = (view.save_view_button, view.report_button, view.check_button, view.video_button)
    return [not button.isHidden() for button in buttons]


def test_both_have_the_colours_the_camera_and_the_unit(
    drawn: ResultsView, qtbot: QtBot, runs: tuple[Path, RunResults]
) -> None:
    drawn.open(runs[0])
    wait(qtbot, drawn)
    drawn.comparison.enter(runs[1], ("height 1 m", "height 1.6 m"))
    wait(qtbot, drawn)
    first, now = drawn.comparison.scene, drawn.scene
    assert first is not None and now is not None
    assert first.limits == now.limits == pytest.approx((26.85, 66.85))
    one, other = cameras(drawn)
    assert one == pytest.approx(other)
    assert first.drawn.bounds[5] == pytest.approx(1.0)
    assert now.drawn.bounds[5] == pytest.approx(1.6)
    assert not bar_texts(first.plotter) and not bar_texts(now.plotter)  # one bar, under both
    assert drawn.comparison.strip.limits == now.limits
    assert "height 1.6 m" in drawn.comparison.now_head.text()
    assert "height 1 m" in drawn.comparison.before_head.text()
    assert (
        drawn.status.text().count("\n") == 1 and "20 \N{DEGREE SIGN}C less" in drawn.status.text()
    )
    drawn.unit_box.chosen.emit("K")
    wait(qtbot, drawn)
    assert first.limits == now.limits == pytest.approx((300.0, 340.0))


def test_turning_one_turns_the_other_and_both_fit(
    drawn: ResultsView, qtbot: QtBot, runs: tuple[Path, RunResults]
) -> None:
    drawn.open(runs[0])
    wait(qtbot, drawn)
    drawn.comparison.enter(runs[1])
    wait(qtbot, drawn)
    first, now = drawn.comparison.scene, drawn.scene
    assert first is not None and now is not None
    seen: list[int] = []
    first.plotter.renderer.AddObserver("EndEvent", lambda *_: seen.append(0))
    now.plotter.renderer.AddObserver("EndEvent", lambda *_: seen.append(1))
    for one, other in ((first, 1), (now, 0)):
        seen.clear()
        one.plotter.camera.Azimuth(30.0)
        one.plotter.render()
        qtbot.waitUntil(lambda other=other: other in seen, timeout=5000)
        qtbot.wait(50)
        assert len(seen) <= 4  # and it ends there
        assert cameras(drawn)[0] == pytest.approx(cameras(drawn)[1])
    drawn.framing.look(0)
    qtbot.wait(20)
    assert cameras(drawn)[0] == pytest.approx(cameras(drawn)[1])
    now.plotter.renderer.ResetCameraClippingRange()
    for scene in (first, now):  # all of each is inside its figure
        renderer = scene.plotter.renderer
        for point in pv.Box(scene.drawn.bounds).points:
            renderer.SetWorldPoint(*point, 1.0)
            renderer.WorldToView()
            assert max(map(abs, renderer.GetViewPoint()[:2])) <= 1.0


def test_what_is_only_of_one_goes_and_comes_back(
    drawn: ResultsView, qtbot: QtBot, runs: tuple[Path, RunResults]
) -> None:
    drawn.open(runs[0])
    wait(qtbot, drawn)
    assert drawn.scene is not None
    limits, before = drawn.scene.limits, drawn.scene.plotter.camera.position
    drawn.readings.extremes_box.setChecked(True)
    assert not drawn.readings.text.isHidden()
    assert alone(drawn) == [True] * 4
    drawn.comparison.enter(runs[1])
    wait(qtbot, drawn)
    assert alone(drawn) == [False] * 4
    assert drawn.tools.buttons["read"].isHidden() and drawn.readings.text.isHidden()
    assert not drawn.tools.buttons["cut"].isHidden()
    qtbot.keyClick(drawn, Qt.Key.Key_Escape)
    wait(qtbot, drawn)
    assert not drawn.comparison.on
    assert alone(drawn) == [True] * 4 and not drawn.readings.text.isHidden()
    assert drawn.scene.limits == limits and bar_texts(drawn.scene.plotter)
    assert drawn.scene.plotter.camera.position == pytest.approx(before)
    assert drawn.comparison.canvas.isHidden() and drawn.comparison.strip.isHidden()


def test_the_field_the_cut_and_the_step_hold_for_both(
    drawn: ResultsView, qtbot: QtBot, tmp_path: Path
) -> None:
    now = write(tmp_path / "now", (2.0, 1.0, 1.0), 20.0, (0.0, 10.0, 20.0, 30.0))
    before = write(tmp_path / "before", (1.0, 1.0, 1.0), 20.0, (0.0, 5.0, 10.0, 15.0, 20.0))
    drawn.open(now)
    wait(qtbot, drawn)
    drawn.comparison.enter(open_results(before))
    wait(qtbot, drawn)
    assert drawn.status.text().startswith("The previous run ended at ")
    assert "20" in drawn.comparison.before_head.text()
    drawn.frame_box.setCurrentIndex(1)
    wait(qtbot, drawn)
    pair = drawn.comparison.pair
    assert pair is not None and pair.before is not None and pair.before.frame.value == 10.0
    drawn.section_box.setCurrentIndex(drawn.section_box.findData("slice"))
    drawn.position_slider.setValue(25)
    wait(qtbot, drawn)
    assert drawn.scene is not None and drawn.comparison.scene is not None
    for scene in (drawn.scene, drawn.comparison.scene):
        assert scene.drawn.bounds[0] == scene.drawn.bounds[1] == pytest.approx(0.5)
    drawn.position_slider.setValue(75)
    wait(qtbot, drawn)
    assert "does not pass" in drawn.comparison.before_head.text()


def test_a_long_part_is_put_over_the_other(
    drawn: ResultsView, qtbot: QtBot, tmp_path: Path
) -> None:
    now = write(tmp_path / "now", (10.0, 1.0, 1.0), 20.0)
    before = open_results(write(tmp_path / "before", (10.0, 1.0, 1.0), 40.0))
    drawn.open(now)
    wait(qtbot, drawn)
    drawn.framing.look(1)
    drawn.comparison.enter(before)
    wait(qtbot, drawn)
    grid, parts = drawn.canvas.grid, drawn.comparison
    drawn.framing.frame()
    parts.arrange()
    qtbot.wait(20)
    places = [
        grid.getItemPosition(grid.indexOf(p)) for p in (parts.canvas, drawn.canvas.placeholder)
    ]
    assert places[0][1] == places[1][1] and places[0][0] < places[1][0]
    heights = parts.canvas.height(), drawn.canvas.placeholder.height()
    assert abs(heights[0] - heights[1]) <= 1
    parts.leave()
    assert grid.getItemPosition(grid.indexOf(drawn.canvas.placeholder))[:2] == (0, 0)


@pytest.mark.parametrize("size", [QSize(1000, 640), QSize(560, 460)])
def test_the_figures_have_the_same_size(
    drawn: ResultsView, qtbot: QtBot, runs: tuple[Path, RunResults], size: QSize
) -> None:
    drawn.resize(size)
    drawn.open(runs[0])
    wait(qtbot, drawn)
    size = drawn.size()  # with the controls of one run, which may need more
    drawn.comparison.enter(runs[1], ("height 1 m", "height 1.6 m"))
    wait(qtbot, drawn)
    first, now = drawn.comparison.canvas.size(), drawn.canvas.placeholder.size()
    assert abs(first.width() - now.width()) <= 1 and abs(first.height() - now.height()) <= 1
    assert drawn.size() == size


def test_a_field_that_the_run_before_has_not(
    drawn: ResultsView, qtbot: QtBot, tmp_path: Path, runs: tuple[Path, RunResults]
) -> None:
    drawn.open(DATA / "cantilever")
    wait(qtbot, drawn)
    drawn.comparison.enter(runs[1])
    wait(qtbot, drawn)
    parts = drawn.comparison
    assert parts.scene is None and parts.canvas.isHidden()
    assert not parts.message.isHidden()
    assert parts.message.text() == "The previous run does not have this field."
    assert drawn.scene is not None and parts.corner is drawn.scene.plotter


def test_the_deformed_shape_the_arrows_and_the_lines_are_in_both(
    drawn: ResultsView, qtbot: QtBot, tmp_path: Path
) -> None:
    drawn.open(DATA / "cantilever")
    wait(qtbot, drawn)
    drawn.comparison.enter(open_results(shutil.copytree(DATA / "cantilever", tmp_path / "before")))
    wait(qtbot, drawn)
    assert "The values are the same in both runs." in drawn.status.text()
    for box in (drawn.warp_box, drawn.arrows_box, drawn.streamlines_box, drawn.equal_box):
        box.setChecked(True)
        wait(qtbot, drawn)
    first, now = drawn.comparison.scene, drawn.scene
    assert first is not None and now is not None
    assert first.drawn.bounds == pytest.approx(now.drawn.bounds)
    for name in (ARROWS_ACTOR, STREAMLINES_ACTOR, EQUAL_ACTOR):
        boxes = [scene.plotter.actors[name].GetBounds() for scene in (first, now)]
        assert boxes[0] == pytest.approx(boxes[1])


def test_modes_are_not_put_beside_each_other(drawn: ResultsView, qtbot: QtBot) -> None:
    drawn.open(DATA / "cantilever_modes")
    wait(qtbot, drawn)
    drawn.comparison.enter(open_results(DATA / "cantilever_modes"))
    wait(qtbot, drawn)
    assert drawn.comparison.message.text().startswith("Mode shapes are not compared")
    assert drawn.tools.buttons["animation"].isHidden()
    drawn.comparison.leave()
    wait(qtbot, drawn)
    assert not drawn.tools.buttons["animation"].isHidden()


def test_without_a_picture_the_numbers_are_told_all_the_same(
    qtbot: QtBot, runs: tuple[Path, RunResults]
) -> None:
    view = ResultsView(render=False)
    qtbot.addWidget(view)
    view.open(runs[0])
    wait(qtbot, view)
    view.comparison.enter(runs[1])
    wait(qtbot, view)
    assert "highest 66.85" in view.status.text()
    assert "Previous run. Temperature" in view.status.toolTip()
    view.pages.setCurrentWidget(view.line_page)
    assert "66.85" not in view.status.text()
    view.open(runs[0])  # other results: only them
    assert not view.comparison.on and alone(view) == [True] * 4
    view.close_view()
