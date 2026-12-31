"""Values read by a click on the picture of the results, or at a place that is typed."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
import pyvista as pv
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from omphys_gui.model.graphics import check_graphics
from omphys_gui.view3d.canvas import Canvas
from omphys_gui.view3d.reading import Spot
from omphys_gui.view3d.results import FIELD_ACTOR, PIN, ResultsScene, Section
from omphys_gui.view3d.results_widget import ResultsView

DATA = Path(__file__).resolve().parents[1] / "data"
DEGREE = "\N{DEGREE SIGN}C"


def wait(qtbot: QtBot, view: ResultsView) -> None:
    qtbot.waitUntil(lambda: not view.busy and not view.finding, timeout=60_000)


@pytest.fixture
def view(qtbot: QtBot) -> ResultsView:
    widget = ResultsView(render=False)
    qtbot.addWidget(widget)
    return widget


@pytest.fixture
def drawn(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> Any:
    """A view that draws in a picture of no window."""
    if not check_graphics().ok:
        pytest.skip("VTK cannot draw here")

    def opened(canvas: Canvas) -> Any:
        if canvas.plotter is None:
            canvas.plotter = pv.Plotter(off_screen=True, window_size=(600, 400))
        return canvas.plotter

    monkeypatch.setattr(Canvas, "open", opened)
    widget = ResultsView(render=False)
    qtbot.addWidget(widget)
    yield widget
    widget.close_view()


def _type(view: ResultsView, qtbot: QtBot, text: str) -> None:
    edit = view.readings.point_edit
    edit.setText(text)
    qtbot.keyClick(edit, Qt.Key.Key_Return)


def _on_screen(scene: ResultsScene, point: Any) -> tuple[float, float]:
    renderer = scene.plotter.renderer
    renderer.SetWorldPoint(*point, 1.0)
    renderer.WorldToDisplay()
    x, y, _ = renderer.GetDisplayPoint()
    return x, y


def test_a_place_typed_stays_while_the_instant_and_the_unit_change(
    view: ResultsView, qtbot: QtBot
) -> None:
    view.open(DATA / "ramped_wall")
    wait(qtbot, view)
    read = view.readings
    assert read.text.isHidden()
    _type(view, qtbot, "10 mm")
    last = read.reading
    assert last is not None and read.text.text().startswith("x = 10 mm: temperature ")
    assert DEGREE in read.text.text() and "At a mesh node." in read.text.text()
    view.frame_box.setCurrentIndex(0)
    wait(qtbot, view)
    assert f"x = 10 mm: temperature 20 {DEGREE}." in read.text.text()
    view.unit_box.chosen.emit("degF")
    assert "temperature 68 \N{DEGREE SIGN}F." in read.text.text()
    _type(view, qtbot, "30 mm")
    assert read.text.text() == "x = 30 mm: this field has no value there."
    _type(view, qtbot, "ten")
    assert "is not a coordinate" in read.text.text() and read.spot is None
    read.point_edit.clear()
    assert read.text.isHidden() and read.spot is None


def test_the_same_model_run_again_keeps_the_place(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "cantilever")
    wait(qtbot, view)
    _type(view, qtbot, "1 m, 30 mm")
    view.open(DATA / "cantilever")
    wait(qtbot, view)
    assert view.readings.reading is not None
    assert "solved with degree 2" in view.readings.text.text()
    view.open(DATA / "heated_plate")
    wait(qtbot, view)
    assert view.readings.spot is None and not view.readings.point_edit.text()


def test_the_largest_and_the_smallest_follow_the_cut(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "heated_plate")
    wait(qtbot, view)
    view.readings.extremes_box.setChecked(True)
    text = view.readings.text.text()
    assert f"Largest: 48.853 {DEGREE} at x = 0 mm, y = 0 mm." in text
    assert f"Smallest: 20 {DEGREE} at " in text and "and elsewhere" in text
    view.section_box.setCurrentIndex(2)  # a slice in the middle
    cut = view.readings.found
    assert cut is not None and cut[0].value < 322.0
    assert view.readings.text.text().startswith("In the part shown.")
    view.readings.extremes_box.setChecked(False)
    assert view.readings.text.isHidden()


@pytest.mark.parametrize("warp", [None, 1000.0])
def test_a_click_reads_the_place_of_the_geometry_as_built(
    drawn: ResultsView, qtbot: QtBot, warp: float | None
) -> None:
    drawn.open(DATA / "cantilever_jumps")
    wait(qtbot, drawn)
    drawn.field_box.setCurrentIndex(1)
    wait(qtbot, drawn)
    if warp:
        drawn.warp_box.setChecked(True)
        wait(qtbot, drawn)
        drawn.scale_box.setValue(warp)
    scene = drawn.scene
    assert scene is not None and drawn.mesh is not None
    for cell in range(0, drawn.mesh.n_cells, 23):
        held = drawn.mesh.get_cell(cell)
        weights = np.asarray((0.2, 0.3, 0.5))  # inside, and no node
        built = weights @ held.points
        seen = weights @ scene.drawn.get_cell(cell).points
        if warp:
            assert np.linalg.norm(seen - built) > 0.0
        drawn.read_at(*_on_screen(scene, seen))
        found = drawn.readings.reading
        assert found is not None and found.cell == cell
        assert found.spot.point == pytest.approx(built, abs=1e-12)
        near = weights @ np.asarray(drawn.mesh["von_mises_stress"])[held.point_ids]
        assert found.scalar(None) == pytest.approx(near, rel=1e-9)
    assert f"{PIN}-0-cell" in scene.plotter.actors
    kept = drawn.readings.spot
    drawn.read_at(2.0, 2.0)  # beside the body: what was read stays
    assert drawn.readings.spot == kept


def test_a_click_on_a_slice_of_a_solid(drawn: ResultsView, qtbot: QtBot) -> None:
    drawn.open(DATA / "cantilever_modes")
    wait(qtbot, drawn)
    drawn.section_box.setCurrentIndex(drawn.section_box.findData("slice"))
    scene = drawn.scene
    assert scene is not None and drawn.display.section == Section("slice", 0, 0.5)
    middle = np.asarray(drawn.mesh.center) + np.asarray((0.0, 0.003, 0.002))
    drawn.read_at(*_on_screen(scene, middle))
    found = drawn.readings.reading
    assert found is not None
    assert found.spot.point == pytest.approx(middle, abs=1e-6)
    assert "A mode shape has any scale." in drawn.readings.text.text()
    assert " mm (" not in drawn.readings.text.text()
    drawn.play_button.setChecked(True)  # it moves: no mark, and a click reads nothing
    qtbot.waitUntil(lambda: scene._scale != 0.0, timeout=60_000)
    assert not any(name.startswith(PIN) for name in scene.plotter.actors)
    kept = drawn.readings.spot
    drawn.read_at(*_on_screen(scene, middle))
    assert drawn.readings.spot == kept
    drawn.play_button.setChecked(False)
    assert any(name.startswith(PIN) for name in scene.plotter.actors)


def test_a_click_where_only_surfaces_are_drawn(drawn: ResultsView, qtbot: QtBot) -> None:
    drawn.open(DATA / "cantilever_modes")
    wait(qtbot, drawn)
    drawn.equal_box.setChecked(True)
    wait(qtbot, drawn)
    scene = drawn.scene
    assert scene is not None and FIELD_ACTOR not in scene.plotter.actors
    surface = scene._seen[0][0]
    spot = scene.spot_at(*_on_screen(scene, surface.cell_centers().points[0]))
    assert spot is not None
    drawn.readings.take(Spot(spot.point))
    found = drawn.readings.reading
    levels = np.unique(np.asarray(surface["omphys_colour"]).round(9))
    assert found is not None and np.abs(levels - found.scalar(None)).min() < 2e-2


def test_a_drag_reads_nothing(drawn: ResultsView, qtbot: QtBot) -> None:
    drawn.open(DATA / "heated_plate")
    wait(qtbot, drawn)

    class Mouse:
        at = (0, 0)

        def get_event_position(self) -> tuple[int, int]:
            return self.at

    assert drawn.scene is not None
    x, y = _on_screen(drawn.scene, drawn.mesh.center)
    mouse = Mouse()
    mouse.at = round(x), round(y)
    drawn.canvas.plotter = type("P", (), {"iren": mouse, "close": lambda _self: None})()
    drawn._pressed()
    mouse.at = round(x) + 30, round(y)
    drawn._released()
    assert drawn.readings.spot is None
    drawn._pressed()
    drawn._released()
    assert drawn.readings.spot is not None


def test_a_line_is_met_a_few_pixels_beside_it(drawn: ResultsView, qtbot: QtBot) -> None:
    drawn.open(DATA / "ramped_wall")
    wait(qtbot, drawn)
    assert drawn.scene is not None
    x, y = _on_screen(drawn.scene, (0.0123, 0.0, 0.0))
    drawn.read_at(x, y + 20)
    assert drawn.readings.spot is None
    drawn.read_at(x, y + 3)
    found = drawn.readings.reading
    assert found is not None and found.spot.point == pytest.approx((0.0123, 0, 0), abs=1e-5)


def test_the_texts_do_not_hide_each_other(drawn: ResultsView, qtbot: QtBot) -> None:
    drawn.open(DATA / "cantilever_jumps")
    wait(qtbot, drawn)
    drawn.field_box.setCurrentIndex(1)
    wait(qtbot, drawn)
    drawn.readings.extremes_box.setChecked(True)
    _type(drawn, qtbot, "10 mm, 90 mm")  # near the largest and the smallest
    scene = drawn.scene
    assert scene is not None and len(scene._labels) == 3
    scene.plotter.show(auto_close=False)
    boxes = []
    for _, text in scene._labels:
        size = [0.0, 0.0]
        text.GetSize(scene.plotter.renderer, size)
        x, y = text.GetPosition()
        assert 0 <= x <= 600 - size[0] and 0 <= y <= 400 - size[1]
        boxes.append((x, y, x + size[0], y + size[1]))
        for point, _ in scene._labels:  # nor the dot of another
            across, up = _on_screen(scene, point)
            assert not (x < across < x + size[0] and y < up < y + size[1])
    for place, one in enumerate(boxes):
        for other in boxes[place + 1 :]:
            assert (
                one[2] <= other[0]
                or other[2] <= one[0]
                or one[3] <= other[1]
                or (other[3] <= one[1])
            )
    drawn.clear()
    assert not any(name.startswith(PIN) for name in scene.plotter.actors)
