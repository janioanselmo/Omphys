"""Streamlines and lines or surfaces of equal value, against fields known exactly."""

from __future__ import annotations

import gc
import weakref
from dataclasses import replace
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import pyvista as pv
from pytestqt.qtbot import QtBot

from omphys_gui.model import views
from omphys_gui.model.graphics import check_graphics
from omphys_gui.model.results import Frame, ResultField
from omphys_gui.model.video import VideoJob, export_video
from omphys_gui.view3d import results_widget
from omphys_gui.view3d.bar import bar_texts
from omphys_gui.view3d.lines import equal_levels, equal_values, streamlines
from omphys_gui.view3d.results import (
    ARROWS_ACTOR,
    DISPLACEMENT,
    EQUAL_ACTOR,
    FIELD_ACTOR,
    STREAMLINES_ACTOR,
    Display,
    ResultsScene,
    Section,
    find_marks,
)
from omphys_gui.view3d.results_views import captured, show
from omphys_gui.view3d.results_widget import ResultsView

DATA = Path(__file__).resolve().parents[1] / "data"


@cache
def draws() -> bool:
    return check_graphics().ok


needs_opengl = pytest.mark.skipif("not draws()", reason="VTK cannot draw here (no OpenGL)")


def _square(cells: int = 30) -> Any:
    """A square of side 2 around the origin, of triangles."""
    side = np.linspace(-1.0, 1.0, cells + 1)
    return pv.RectilinearGrid(side, side, [0.0]).cast_to_unstructured_grid().triangulate()


def _cube(cells: int = 12) -> Any:
    """A cube of side 2 around the origin, of tetrahedra."""
    side = np.linspace(-1.0, 1.0, cells + 1)
    return pv.RectilinearGrid(side, side, side).cast_to_unstructured_grid().triangulate()


def _field(name: str, components: int) -> ResultField:
    frame = Frame(0.0, Path("none.vtu"), "stationary")
    return ResultField("main_flow", "main", 1, "flow", name, "m/s", components, (frame,))


def _pieces(lines: Any) -> list[Any]:
    return [lines.get_cell(i).points for i in range(lines.n_cells)]


# ---------------------------------------------------------------------- streamlines
def test_a_rigid_rotation_gives_circles() -> None:
    mesh = _square()
    x, y = mesh.points[:, 0], mesh.points[:, 1]
    mesh.point_data["velocity"] = 1e-9 * np.column_stack((-y, x))  # its size does not matter
    lines = streamlines(mesh, "velocity")
    closed = 0
    for piece in _pieces(lines):
        radius = np.hypot(piece[:, 0], piece[:, 1])
        assert np.ptp(radius) < 2e-3 * radius.mean()
        turned = np.ptp(np.unwrap(np.arctan2(piece[:, 1], piece[:, 0])))
        closed += turned > 2.0 * np.pi
        if radius.mean() < 0.95:
            assert turned > 2.0 * np.pi  # and it closes
    assert closed > 5
    starts = np.array([piece[0] for piece in _pieces(lines)])[::2]  # each has two ways
    assert len(np.unique(np.round(np.hypot(*starts[:, :2].T), 3))) >= 6  # over the whole square


@pytest.mark.parametrize("flat", [True, False])
def test_a_uniform_flow_goes_straight_from_side_to_side(flat: bool) -> None:
    mesh = _square() if flat else _cube()
    direction = np.array([2.0, 1.0] if flat else [2.0, 1.0, 0.5])
    mesh.point_data["velocity"] = np.tile(direction, (mesh.n_points, 1))
    lines = streamlines(mesh, "velocity")
    assert lines.n_cells > 10
    unit = np.append(direction, 0.0)[:3] / np.linalg.norm(direction)
    for piece in _pieces(lines):
        along = piece - piece[0]
        assert np.abs(along - np.outer(along @ unit, unit)).max() < 1e-6
        assert np.abs(piece[-1]).max() > 0.95  # as far as the side


def test_a_source_a_jump_and_values_in_the_cells() -> None:
    """Points shared by no cells, as in a stress or a gradient, and one vector for each cell."""
    mesh = _square()
    mesh = mesh.explode(0.0)  # each triangle with its own points
    mesh.point_data["flux"] = mesh.points[:, :2].copy()
    for piece in _pieces(streamlines(mesh, "flux")):
        start = piece[len(piece) // 2, :2]
        away = np.abs(piece[:, 0] * start[1] - piece[:, 1] * start[0]) / np.linalg.norm(start)
        assert away.max() < 5e-3  # on the ray from the middle
    held = _square()
    held.cell_data["current"] = np.tile([0.0, 3.0], (held.n_cells, 1))
    lines = streamlines(held, "current")
    assert lines.n_cells > 10
    assert max(np.ptp(piece[:, 0]) for piece in _pieces(lines)) < 1e-9


def test_no_lines_where_nothing_flows() -> None:
    mesh = _square(4)
    mesh.point_data["zero"] = np.zeros((mesh.n_points, 2))
    mesh.point_data["across"] = np.tile([0.0, 0.0, 1.0], (mesh.n_points, 1))
    assert streamlines(mesh, "zero").n_cells == 0
    assert streamlines(mesh, "across").n_cells == 0


# ---------------------------------------------------------------------- equal values
def test_a_linear_field_gives_planes_at_their_places() -> None:
    mesh = _cube()
    mesh.point_data["temperature"] = 300.0 + 50.0 * (mesh.points[:, 2] + 1.0)  # 300 to 400
    levels = equal_levels(300.0, 400.0, 4)
    assert levels == pytest.approx([320.0, 340.0, 360.0, 380.0])
    found = equal_values(mesh, "temperature", levels)
    for value in levels:
        plane = found.threshold([value - 1.0, value + 1.0], scalars="temperature")
        assert plane.n_cells > 0
        assert plane.points[:, 2] == pytest.approx((value - 350.0) / 50.0, abs=1e-6)
        assert plane.area == pytest.approx(4.0, rel=1e-5)


def test_a_flat_field_gives_lines_and_a_solid_that_is_cut_too() -> None:
    field = _field("temperature", 1)
    mesh = _square()
    mesh.point_data["temperature"] = mesh.points[:, 0] - mesh.points[:, 1]
    lines = find_marks(mesh, field, Display(equal_values=3)).equal
    away = lines.points[:, 0] - lines.points[:, 1]
    assert sorted(set(np.round(away, 6))) == pytest.approx([-1.0, 0.0, 1.0], abs=1e-5)
    solid = _cube()
    solid.point_data["temperature"] = solid.points[:, 0].copy()
    slice_ = Display(equal_values=1, section=Section("slice", 2, 0.75))
    line = find_marks(solid, field, slice_).equal
    assert line.points[:, 2] == pytest.approx(0.5) and line.points[:, 0] == pytest.approx(0.0)
    assert line.length == pytest.approx(2.0)
    clip = Display(equal_values=1, section=Section("clip", 1, 0.25))
    plane = find_marks(solid, field, clip).equal
    assert plane.bounds[2:4] == pytest.approx((-1.0, -0.5))


def test_a_field_that_is_the_same_everywhere_has_none() -> None:
    assert equal_levels(300.0, 300.0 + 1e-10, 5) == ()
    assert equal_levels(0.0, 0.0, 5) == ()
    mesh = _square(4)
    mesh.point_data["temperature"] = np.full(mesh.n_points, 300.0)
    marks = find_marks(mesh, _field("temperature", 1), Display(equal_values=5, streamlines=True))
    assert marks.equal is None and marks.streamlines is None


def test_streamlines_of_a_cut_solid() -> None:
    mesh = _cube()
    mesh.point_data["velocity"] = np.tile([0.0, 0.0, 1.0], (mesh.n_points, 1))
    field = _field("velocity", 3)
    half = Display(streamlines=True, section=Section("clip", 0, 0.5))
    assert find_marks(mesh, field, half).streamlines.bounds[1] <= 1e-6
    plane = Display(streamlines=True, section=Section("slice", 0, 0.75))
    through = find_marks(mesh, field, plane).streamlines
    assert through.points[:, 0] == pytest.approx(0.5)  # those that cross it


# ---------------------------------------------------------------------- the picture
@needs_opengl
def test_a_solid_gives_way_to_what_is_inside_it() -> None:
    mesh = _cube(6)
    mesh.point_data["velocity"] = np.column_stack(
        (-mesh.points[:, 1], mesh.points[:, 0], np.full(mesh.n_points, 0.3))
    )
    mesh.point_data[DISPLACEMENT] = np.tile([0.0, 0.0, 1.0], (mesh.n_points, 1))
    field = _field("velocity", 3)
    plotter = pv.Plotter(off_screen=True, window_size=[300, 200])
    try:
        scene = ResultsScene(plotter)
        plain = Display()
        for display, actors in (
            (plain, {FIELD_ACTOR}),
            (replace(plain, streamlines=True), {STREAMLINES_ACTOR}),
            (replace(plain, equal_values=3), {EQUAL_ACTOR}),
            (
                replace(plain, streamlines=True, arrows=True, section=Section("slice")),
                {FIELD_ACTOR, STREAMLINES_ACTOR, ARROWS_ACTOR},
            ),
            (plain, {FIELD_ACTOR}),
        ):
            scene.show(mesh, field, display)
            shown = {FIELD_ACTOR, STREAMLINES_ACTOR, EQUAL_ACTOR, ARROWS_ACTOR} & set(
                plotter.actors
            )
            assert shown == actors
            assert bar_texts(plotter)[-1] == scene.title  # of the field, whatever is drawn
        scene.show(mesh, field, replace(plain, streamlines=True, warp=5.0))
        moved = plotter.actors[STREAMLINES_ACTOR].bounds
        assert moved[4] > 3.9 and moved[5] < 6.1  # deformed as the rest
    finally:
        plotter.close()


@pytest.fixture
def view(qtbot: QtBot) -> ResultsView:
    widget = ResultsView(render=False)
    qtbot.addWidget(widget)
    return widget


def _wait(qtbot: QtBot, view: ResultsView) -> None:
    qtbot.waitUntil(lambda: not view.busy and not view.finding, timeout=60_000)


def test_the_controls_offer_what_the_field_can_show(view: ResultsView, qtbot: QtBot) -> None:
    view.open(DATA / "heated_plate")
    _wait(qtbot, view)
    assert not view.streamlines_box.isEnabled() and view.equal_box.isEnabled()  # a scalar
    assert not view.count_box.isEnabled()
    view.equal_box.setChecked(True)
    assert view.count_box.isEnabled() and view.display.equal_values == 10
    assert "One equal value every 2.623 \N{DEGREE SIGN}C" in view.status.text()
    view.open(DATA / "ramped_wall")  # a line: they would be points
    _wait(qtbot, view)
    assert not view.equal_box.isEnabled() and view.display.equal_values == 0
    view.open(DATA / "cantilever")
    _wait(qtbot, view)
    assert view.streamlines_box.isEnabled()


@needs_opengl
def test_they_are_found_in_a_thread_and_kept_with_the_view(
    view: ResultsView, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    plotter = pv.Plotter(off_screen=True, window_size=[300, 200])
    monkeypatch.setattr(view.canvas, "open", lambda: plotter)
    view.open(DATA / "cantilever")
    _wait(qtbot, view)
    view.streamlines_box.setChecked(True)
    assert view.finding and STREAMLINES_ACTOR not in plotter.actors  # the window answers
    _wait(qtbot, view)
    assert STREAMLINES_ACTOR in plotter.actors
    view.arrows_box.setChecked(True)  # another way to draw the same
    assert not view.finding and ARROWS_ACTOR in plotter.actors
    view.equal_box.setChecked(True)
    view.count_box.setValue(4)  # before the ten are found
    _wait(qtbot, view)
    kept = captured(view)
    assert kept is not None and (kept["streamlines"], kept["equal_values"]) == (True, 4)
    assert "With 4 equal values" in views.described(kept)
    show(view, {"type": "picture", "field": "displacement"})
    _wait(qtbot, view)
    assert STREAMLINES_ACTOR not in plotter.actors and not view.equal_box.isChecked()
    show(view, kept)
    _wait(qtbot, view)
    assert {STREAMLINES_ACTOR, EQUAL_ACTOR} <= set(plotter.actors) and captured(view) == kept
    view.streamlines_box.setChecked(False)
    view.equal_box.setChecked(False)
    assert not view.finding and FIELD_ACTOR in plotter.actors
    view.close_view()


def test_the_marks_of_a_mesh_are_never_given_for_another(
    view: ResultsView, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Python gives the number of an object that is gone to a new one: here to all of them."""
    monkeypatch.setattr(results_widget, "id", lambda _mesh: 1, raising=False)
    field, display = _field("temperature", 1), Display(equal_values=1)
    first, second = _square(4), _square(4)
    first.point_data["temperature"] = first.points[:, 0].copy()
    second.point_data["temperature"] = second.points[:, 1].copy()

    def marks_of(mesh: Any) -> Any:
        view.mesh = mesh
        if view._marks(field, display) is None:
            qtbot.waitUntil(lambda: not view.finding, timeout=60_000)
        return view._marks(field, display)

    one = marks_of(first)
    assert one.equal.points[:, 0] == pytest.approx(0.0)
    assert marks_of(first) is one  # found once
    assert marks_of(second).equal.points[:, 1] == pytest.approx(0.0)
    # Nor while those of the first are still being found.
    view.mesh = first
    assert view._marks(field, display) is None
    view.mesh = second.copy()
    assert view._marks(field, display) is None
    qtbot.waitUntil(lambda: not view.finding, timeout=60_000)
    found = view._marks(field, display)
    assert found is not None and found.equal.points[:, 1] == pytest.approx(0.0)


@pytest.mark.parametrize("leave", ["clear", "show_gone", "open", "frame"])
def test_what_is_no_longer_shown_leaves_the_memory(
    view: ResultsView, qtbot: QtBot, leave: str
) -> None:
    view.open(DATA / "cantilever_modes")
    _wait(qtbot, view)
    assert view.field is not None and view.mesh is not None
    view._marks(view.field, Display(equal_values=3))
    qtbot.waitUntil(lambda: not view.finding, timeout=60_000)
    old = weakref.ref(view.mesh)
    if leave == "clear":
        view.clear()
    elif leave == "show_gone":
        view.show_gone("gone")
        view._cache.clear()  # the frames read, which it keeps on purpose
    elif leave == "open":
        view.open(DATA / "heated_plate")
        _wait(qtbot, view)
    else:
        view.frame_box.setCurrentIndex(1)
        _wait(qtbot, view)
        view._cache.clear()
    gc.collect()
    assert old() is None


@needs_opengl
def test_a_video_has_them(tmp_path: Path) -> None:
    job = VideoJob(
        str(DATA / "heated_plate"),
        "steady_heat",
        str(tmp_path / "plain"),
        "png",
        (0,),
        width=320,
        height=240,
    )
    pictures = []
    for number, one in enumerate((job, replace(job, equal_values=5))):
        outcome = export_video(replace(one, target=str(tmp_path / str(number))))
        assert not outcome.problem
        picture = pv.read(next((tmp_path / str(number)).glob("*.png")))
        pictures.append(np.asarray(picture.active_scalars))
    assert (pictures[0] != pictures[1]).any()
