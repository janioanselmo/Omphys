"""The whole body of an axisymmetric result, in the window and in what is saved."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import pyvista as pv
from pytestqt.qtbot import QtBot

from omphys_gui.model.graphics import check_graphics
from omphys_gui.model.results import open_results
from omphys_gui.qt.video import VideoDialog
from omphys_gui.view3d import results_views
from omphys_gui.view3d.canvas import Canvas
from omphys_gui.view3d.results_widget import ResultsView

DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.fixture
def half(tmp_path: Path) -> Path:
    """The results of the plate, as if it were half a section."""
    folder = tmp_path / "half"
    shutil.copytree(DATA / "heated_plate", folder)
    file = folder / "manifest.json"
    manifest = json.loads(file.read_text(encoding="utf-8"))
    content = manifest.setdefault("model", {}).setdefault("content", {})
    content.setdefault("geometry", {})["space"] = "2d_axisymmetric"
    file.write_text(json.dumps(manifest), encoding="utf-8")
    return folder


@pytest.fixture
def drawn(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> Any:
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


def _kinds(view: ResultsView) -> list[str]:
    return [view.section_box.itemData(i) for i in range(view.section_box.count())]


def _choose(view: ResultsView, kind: str) -> None:
    view.section_box.setCurrentIndex(view.section_box.findData(kind))


def _wait(qtbot: QtBot, view: ResultsView) -> None:
    qtbot.waitUntil(lambda: not view.busy and not view.finding, timeout=60_000)


def test_only_half_a_section_offers_its_body(qtbot: QtBot, half: Path) -> None:
    view = ResultsView(render=False)
    qtbot.addWidget(view)
    view.open(half)
    _wait(qtbot, view)
    assert _kinds(view) == ["none", "mirror", "turn", "clip", "slice"]
    assert view.section_box.itemText(0) == "Section"
    _choose(view, "turn")
    assert not view.axis_box.isEnabled() and not view.position_slider.isEnabled()
    assert not view.position_label.text()
    view.open(half)  # run again: it stays
    _wait(qtbot, view)
    assert view.display.section.kind == "turn"
    view.open(DATA / "heated_plate")
    _wait(qtbot, view)
    assert _kinds(view) == ["none", "clip", "slice"] and view.display.section.kind == "none"
    assert view.section_box.itemText(0) == "Whole"


@pytest.mark.parametrize("kind", ["mirror", "turn"])
def test_a_click_on_the_body_reads_the_section(
    drawn: ResultsView, qtbot: QtBot, half: Path, kind: str
) -> None:
    drawn.open(half)
    _wait(qtbot, drawn)
    flat = drawn.scene.camera_moved(), drawn.scene.plotter.camera.position
    _choose(drawn, kind)
    _wait(qtbot, drawn)
    scene, mesh = drawn.scene, drawn.mesh
    assert scene is not None and mesh is not None
    assert scene.drawn.bounds[0] == pytest.approx(-mesh.bounds[1])
    assert flat[0] is None and drawn.camera is None  # a point of view of its own, not a moved one
    if kind == "turn":
        assert scene.plotter.camera.position != flat[1]
        assert tuple(scene.plotter.camera.up)[1] > 0.5
    renderer = scene.plotter.renderer
    low, high = mesh.bounds[2:4]
    seen = ((0.6, 0.0), (0.0, 0.6)) if kind == "turn" else ((0.6, 0.0), (-0.6, 0.0))
    for x, z in seen:  # on each face of the body, or each half
        radius = mesh.bounds[1]
        renderer.SetWorldPoint(x * radius, (low + high) / 2, z * radius, 1.0)
        renderer.WorldToDisplay()
        across, up, _ = renderer.GetDisplayPoint()
        drawn.read_at(across, up)
        spot = drawn.readings.spot
        assert spot is not None
        assert spot.point == pytest.approx(
            (0.6 * radius, (low + high) / 2, 0.0), abs=3e-3 * radius
        )
        assert drawn.readings.reading is not None


def test_a_click_on_the_round_side_finds_the_edge_of_the_section(
    drawn: ResultsView, qtbot: QtBot, half: Path
) -> None:
    drawn.open(half)
    _wait(qtbot, drawn)
    _choose(drawn, "turn")
    scene, mesh = drawn.scene, drawn.mesh
    assert scene is not None and mesh is not None
    turned, radius = np.radians(20.0), mesh.bounds[1]  # to the right of the opening
    renderer = scene.plotter.renderer
    low, high = mesh.bounds[2:4]
    renderer.SetWorldPoint(radius * np.cos(turned), (low + high) / 2, -radius * np.sin(turned), 1)
    renderer.WorldToDisplay()
    across, up, _ = renderer.GetDisplayPoint()
    drawn.read_at(across, up)
    assert drawn.readings.spot is not None and drawn.readings.reading is not None
    assert drawn.readings.spot.point[0] == pytest.approx(radius, rel=1e-3)


def test_the_presentation_turns_a_section_that_is_shown_whole(qtbot: QtBot, half: Path) -> None:
    field = open_results(half).fields[0]
    for turns in (True, False):
        dialog = VideoDialog(None, half, field, 0, 10, plays=False, turns=turns)
        qtbot.addWidget(dialog)
        assert not dialog.turned and "turned" not in dialog.note.text()
        dialog.look_box.setCurrentIndex(1)
        assert dialog.turned is turns and ("turned" in dialog.note.text()) is turns


def test_a_view_of_the_body_is_kept_as_its_section(qtbot: QtBot, half: Path) -> None:
    view = ResultsView(render=False)
    qtbot.addWidget(view)
    view.open(half)
    _wait(qtbot, view)
    before = results_views.captured(view)
    _choose(view, "turn")
    assert results_views.captured(view) == before
