"""The presentation look: how honest its colours are, how it frames a body, and its pictures."""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import pyvista as pv

from omphys_gui.model.graphics import check_graphics
from omphys_gui.model.results import open_results
from omphys_gui.model.video import SWING_PICTURES, VideoError, VideoJob, whole_swings
from omphys_gui.view3d.presentation import (
    DARKEST,
    FILLED,
    GROUND,
    SHIFT,
    Eye,
    Skin,
    best_eye,
    colours,
    distance,
    full_light,
    lookup,
    seen_colours,
    tells_displacement,
    upright,
)
from omphys_gui.view3d.video_job import Drawing

DATA = Path(__file__).parent / "data"
TABLES = {
    "temperature": colours("K", moved=False),
    "displacement": colours("m", moved=True),
    "any other": colours("Pa", moved=False),
}


@cache
def draws() -> bool:
    return check_graphics().ok


needs_opengl = pytest.mark.skipif("not draws()", reason="VTK cannot draw here (no OpenGL)")


def _lab(rgb: Any) -> Any:
    """Return colours (0 to 1) in CIELAB, where a distance is what an eye sees."""
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    to_xyz = np.array(
        [[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]]
    )
    xyz = linear @ to_xyz.T / np.array([0.9505, 1.0, 1.089])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack(
        [116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1
    )


def _read(seen: Any, bar: Any) -> Any:
    """Return where on the bar the nearest colour is, from 0 to 1."""
    away = np.linalg.norm(_lab(seen)[:, None] - _lab(bar)[None], axis=2)
    return away.argmin(axis=1) / (len(bar) - 1)


@pytest.mark.parametrize("name", TABLES)
def test_the_shade_hardly_moves_a_value_on_the_bar(name: str) -> None:
    bar = seen_colours(TABLES[name])
    true = np.linspace(0.0, 1.0, len(bar))
    worst = []
    for shade in np.linspace(DARKEST, 1.0, 12):
        moved = np.abs(_read(shade * bar, bar) - true)
        worst.append(moved.max())
        assert moved.mean() < 0.045
    assert max(worst) <= SHIFT
    assert worst[-1] < 0.02  # in full light the colour is the bar's; its metal end has one colour


@needs_opengl
def test_what_is_drawn_stays_between_the_two_edges_of_the_bar() -> None:
    """A ball of one value: every colour on it is the bar's, darkened by DARKEST at most."""
    from omphys_gui.view3d.presentation import Studio

    for place in (0.1, 0.5, 0.9):
        plotter = pv.Plotter(off_screen=True, window_size=[200, 200])
        ball = pv.Sphere(theta_resolution=60, phi_resolution=60).cast_to_unstructured_grid()
        ball["value"] = np.full(ball.n_points, place)
        studio = Studio(plotter)
        studio.skin = Skin(ball, "value", "none")
        studio.draw(TABLES["any other"], (0.0, 1.0), "value", "ball")
        plotter.view_isometric()
        studio.light()
        plotter.set_background("black")
        seen = np.asarray(plotter.screenshot(return_img=True))[60:140, 60:140, :3]
        seen = (
            seen.reshape(-1, 3) / 255.0
        )  # well inside the ball: its rim is mixed with the ground
        plotter.close()
        colour = TABLES["any other"][round(place * 255), :3]
        shade = seen @ colour / (colour @ colour)
        assert shade.min() > DARKEST - 0.02 and shade.max() < 1.02 and shade.max() > 0.97
        assert np.abs(seen - shade[:, None] * colour).max() < 0.02  # no other hue, no highlight


def test_the_lights_never_add_up_to_more_than_the_colour() -> None:
    assert 0.8 < full_light() < 1.6
    table = lookup(TABLES["temperature"], (1.0, 3.0))
    assert table.GetTableRange() == (1.0, 3.0)
    assert table.GetTableValue(255)[:3] == pytest.approx(TABLES["temperature"][255, :3], abs=0.01)


def test_metal_is_only_for_a_displacement_that_starts_at_zero() -> None:
    assert (TABLES["temperature"][:, 3] == 1.0).all() and (TABLES["any other"][:, 3] == 1.0).all()
    cover = TABLES["displacement"][:, 3]
    assert cover[0] == 0.0 and (cover[70:] == 1.0).all() and (np.diff(cover) >= 0.0).all()
    modes = open_results(DATA / "cantilever_modes").fields[0]
    assert tells_displacement(modes, None) and not tells_displacement(modes, 0)
    assert not tells_displacement(open_results(DATA / "heated_plate").fields[0], None)


def _on_the_picture(eye: Eye, points: Any, room: tuple[float, float]) -> tuple[Any, Any]:
    from omphys_gui.view3d.presentation import VIEW_ANGLE

    far, right, up = distance(eye, points, room)
    x, y, near = eye.seen(points)
    slope = np.tan(np.radians(VIEW_ANGLE) / 2)
    return (x - right) / (far - near) / slope, (y - up) / (far - near) / slope


@pytest.mark.parametrize("shape", [(1920, 1080), (1080, 1080), (1080, 1920)])
@pytest.mark.parametrize(
    "size", [(10.0, 1.0, 1.0), (1.0, 10.0, 1.0), (1.0, 1.0, 1.0), (1.0, 1.0, 9.0)]
)
def test_a_body_fills_a_picture_of_any_shape(
    shape: tuple[int, int], size: tuple[float, float, float]
) -> None:
    points = pv.Box((0, size[0], 0, size[1], 3, 3 + size[2])).points.astype(float)
    room = FILLED * shape[0] / shape[1], FILLED * 0.8
    eye = best_eye(points, room)
    x, y = _on_the_picture(eye, points, room)
    assert np.abs(x).max() <= room[0] * 1.001 and np.abs(y).max() <= room[1] * 1.001
    assert max(np.ptp(x) / room[0], np.ptp(y) / room[1]) > 1.9  # from edge to edge one way
    assert (eye.towards > 0.1).all()  # the three sides that the window shows at the start


def test_a_long_body_is_larger_than_from_the_usual_point_of_view() -> None:
    points = pv.Box((0, 10, 0, 1, 0, 1)).points.astype(float)
    room = 0.5, 0.8
    usual, best = Eye.at(45.0, 35.26), best_eye(points, room)
    assert distance(best, points, room)[0] < 0.95 * distance(usual, points, room)[0]


def test_the_skin_keeps_the_jumps_of_a_field() -> None:
    grid = pv.ImageData(dimensions=(3, 2, 2)).cast_to_unstructured_grid()
    grid.cell_data["value"] = [1.0, 5.0]
    grid.point_data["move"] = np.tile([0.0, 0.0, 1.0], (grid.n_points, 1))
    skin = Skin(grid, "value", "move")
    assert set(np.asarray(skin.surface["value"]).tolist()) == {1.0, 5.0}
    skin.move(2.0)
    assert skin.surface.bounds[4] == 2.0
    lengths = np.linalg.norm(skin.surface.point_data["Normals"], axis=1)
    assert lengths == pytest.approx(1.0)
    line = pv.Line().cast_to_unstructured_grid()
    line["value"] = [0.0, 1.0]
    assert Skin(line, "value", "move").surface is None


def _drawn(run: str, field: str, tmp_path: Path, **asked: Any) -> list[Any]:
    asked = {"format": "picture", "frames": (0,), "width": 320, "height": 240} | asked
    job = VideoJob(str(DATA / run), field, str(tmp_path / "a"), look="presentation", **asked)
    return [np.asarray(picture).astype(int) for picture in Drawing(job)]


@needs_opengl
def test_flat_results_keep_the_exact_colours_of_the_bar(tmp_path: Path) -> None:
    (picture,) = _drawn("heated_plate", "steady_heat", tmp_path)
    ground = np.array(pv.Color(GROUND.paper).int_rgb)
    assert np.abs(picture[2, 300] - ground).max() <= 1
    body = picture[85:110, 60:260].reshape(-1, 3)
    bar = np.round(255 * seen_colours(TABLES["temperature"]))
    away = np.abs(body[:, None] - bar[None]).max(axis=2).min(axis=1)
    assert float((away > 4).mean()) < 0.05


@needs_opengl
@pytest.mark.parametrize("size", [(320, 180), (180, 320)])
def test_a_solid_fills_the_picture_over_its_floor(tmp_path: Path, size: tuple[int, int]) -> None:
    (picture,) = _drawn("cantilever", "steady_solid", tmp_path, width=size[0], height=size[1])
    red = picture[: int(0.8 * size[1])].astype(float)
    body = red[..., 0] > 70  # the floor has next to no red
    across, up = np.flatnonzero(body.any(axis=0)), np.flatnonzero(body.any(axis=1))
    assert max(np.ptp(across) / size[0], np.ptp(up) / size[1]) > 0.6
    lit = picture[..., 1][picture[..., 0] < 20]
    assert lit.max() > 50  # the light on the floor


@needs_opengl
def test_a_mode_swings_with_its_shadow(tmp_path: Path) -> None:
    pictures = _drawn("cantilever_modes", "modes_solid", tmp_path, format="png")
    assert len(pictures) == SWING_PICTURES
    half = SWING_PICTURES // 2
    assert (np.abs(pictures[0] - pictures[half]).max(axis=2) > 40).sum() > 200
    assert (np.abs(pictures[1] - pictures[-1]).max(axis=2) > 40).sum() < 20
    corner = [p[:20, 200:] for p in pictures]
    assert all(np.abs(corner[0] - one).max() <= 2 for one in corner)  # the camera stays


VIEWS = [(a, h) for a in (15, 45, 75) for h in (20, 40, 60)] + [(-70, 48), (0, 80), (-90, 80)]


def test_the_floor_is_under_the_body_from_however_high_it_is_seen() -> None:
    for around in range(-180, 181, 5):
        for high in range(1, 88):
            assert upright(Eye.at(around, high)).tolist() == [0.0, 0.0, 1.0]
        over = Eye.at(around, 48)  # and with the picture upside down
        assert upright(Eye(over.towards, -over.up)).tolist() == [0.0, 0.0, -1.0]
    y_up = Eye.at(30.0, 20.0)
    y_up = Eye(np.roll(y_up.towards, -1), np.roll(y_up.up, -1))
    assert upright(y_up).tolist() == [0.0, 1.0, 0.0]  # a body that is seen standing on y


@needs_opengl
@pytest.mark.parametrize("view", VIEWS)
def test_the_floor_hides_nothing_of_the_body(view: tuple[int, int]) -> None:
    from omphys_gui.view3d.presentation import FLOOR_ACTOR, Studio

    ball = pv.Sphere().cast_to_unstructured_grid()
    ball["value"] = np.ones(ball.n_points)
    plotter = pv.Plotter(off_screen=True, window_size=[120, 120])
    studio = Studio(plotter)
    studio.skin = Skin(ball, "value", "none")
    studio.draw(TABLES["any other"], (0.0, 1.0), "value", "ball")
    eye = Eye.at(*view)
    plotter.camera_position = [tuple(4 * eye.towards), (0, 0, 0), tuple(eye.up)]
    studio.light()

    def body() -> int:
        plotter.renderer.ResetCameraClippingRange()
        seen = np.asarray(plotter.screenshot(return_img=True)).astype(int)
        return int((seen[..., 0] > seen[..., 2] + 60).sum())

    plotter.set_background("black")
    alone = body()
    studio.lay_floor(np.asarray(ball.points, dtype=float))
    floor = plotter.renderer.actors[FLOOR_ACTOR].bounds
    plotter.render()
    assert floor[4] == floor[5] and floor[4] < -0.5
    assert alone > 500 and body() == pytest.approx(alone, rel=0.05)
    plotter.close()


def test_whole_swings() -> None:
    assert whole_swings(10.0, 30) == 12
    assert whole_swings(0.0, 30) == 1
    with pytest.raises(VideoError, match="at least once"):
        VideoJob("r", "f", "t", "gif", (0,), swings=0)
