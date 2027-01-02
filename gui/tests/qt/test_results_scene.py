"""The results reader and scene: values against the run's manifest, and a reference image.

``python gui/tests/qt/test_results_scene.py`` writes the reference image again (look at it
before committing it).
"""

from __future__ import annotations

import math
from dataclasses import replace
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys_gui.model.graphics import check_graphics
from omphys_gui.model.plots import probe_plot, probe_series, read_probes
from omphys_gui.model.results import Frame, ResultField, ResultsError, open_results
from omphys_gui.view3d.bar import bar_texts
from omphys_gui.view3d.paint import DARK, LIGHT, Paint
from omphys_gui.view3d.results import (
    COLOUR_MAP,
    DISPLACEMENT,
    EDGES_ACTOR,
    Display,
    ResultsScene,
    Section,
    attach_displacement,
    automatic_scale,
    colour_limits,
    load_frame,
    outline,
    plane_position,
    sample_line,
    scan_range,
    section,
    values,
    warp,
)

DATA = Path(__file__).resolve().parents[1] / "data"
REFERENCE = DATA / "heated_plate.png"
SIZE = (480, 320)
BLOCK = 8
"""Pixels averaged together before images are compared: edges and letters differ by driver."""


@cache
def draws() -> bool:
    """Whether VTK draws here (asked in a process of its own)."""
    return check_graphics().ok


def _field(run: str, name: str) -> ResultField:
    return next(f for f in open_results(DATA / run).fields if f.name == name)


def _last(run: str, name: str) -> tuple[Any, ResultField]:
    field = _field(run, name)
    return load_frame(field, field.frames[-1]), field


def test_a_field_that_jumps_shows_the_edges_of_the_solid_and_not_of_its_cells() -> None:
    """Each cell has points of its own then, equal but for their last digit."""
    import pyvista as pv

    block = pv.ImageData(dimensions=(4, 4, 4), spacing=(0.1, 0.1, 0.1)).to_tetrahedra()
    apart = block.separate_cells()
    apart.points = apart.points * (1 + 1e-15 * (np.arange(apart.n_points) % 3)[:, None])
    assert apart.n_points > block.n_points
    joined, split = outline(block), outline(apart)
    assert joined.n_cells == split.n_cells == 12 * 3
    assert split.length == pytest.approx(joined.length)
    places = apart.points[split["omphys_point"]]
    assert places == pytest.approx(split.points, abs=1e-9)


def test_heat_values_are_the_manifests() -> None:
    mesh, field = _last("heated_plate", "temperature")
    manifest = open_results(DATA / "heated_plate").manifest
    assert (mesh.n_points, mesh.n_cells) == (
        manifest["mesh"]["vertices"],
        manifest["mesh"]["cells"],
    )
    shown = values(mesh, field)
    assert shown.min() == pytest.approx(field.minimum, rel=1e-12)
    assert shown.max() == pytest.approx(field.maximum, rel=1e-12)
    hottest = mesh.points[int(np.argmax(shown))]
    assert hottest == pytest.approx([0.0, 0.0, 0.0], abs=1e-9)  # the example's README
    assert mesh.array_names == ["temperature"]


def test_each_instant_has_its_own_values() -> None:
    """The front face of the ramped wall follows its ramp, 20 degC + 5 K/min."""
    field = _field("ramped_wall", "temperature")
    for frame in field.frames:
        mesh = load_frame(field, frame)
        front = values(mesh, field)[int(np.argmin(mesh.points[:, 0]))]
        assert front == pytest.approx(293.15 + 5.0 * frame.value / 60.0, abs=1e-9)
    last = values(mesh, field)
    assert (last.min(), last.max()) == pytest.approx((field.minimum, field.maximum), rel=1e-12)


def test_vector_values_are_the_manifests() -> None:
    mesh, field = _last("cantilever", "displacement")
    components = [values(mesh, field, c) for c in range(3)]
    assert min(c.min() for c in components) == pytest.approx(field.minimum, rel=1e-9)
    assert max(c.max() for c in components) == pytest.approx(field.maximum, rel=1e-9)
    assert not components[2].any()  # VTK pads the plane vector
    size = values(mesh, field)
    assert size == pytest.approx(np.sqrt(sum(c**2 for c in components)))


def test_a_stress_moves_with_the_displacement_of_its_nodes() -> None:
    """Also a field that jumps, with points of its own in each cell (here made from this one)."""
    stress, stress_field = _last("cantilever", "von_mises_stress")
    moving, field = _last("cantilever", "displacement")
    stress = stress.separate_cells()
    assert stress.n_points == 3 * stress.n_cells > moving.n_points
    attach_displacement(stress, field, moving)
    for point, moved in zip(stress.points, stress.point_data[DISPLACEMENT], strict=True):
        node = int(np.argmin(np.linalg.norm(moving.points - point, axis=1)))
        assert moved == pytest.approx(moving[field.name][node], abs=1e-10)
    scale = automatic_scale(stress, field)
    assert scale == 1000.0  # 0.16 mm on a 2 m beam
    tip = int(np.argmax(stress.points[:, 0]))
    down = warp(stress, scale).points[tip, 1] - stress.points[tip, 1]
    assert down == pytest.approx(-0.16, rel=0.01)
    assert values(warp(stress, scale), stress_field) == pytest.approx(values(stress, stress_field))


def test_the_automatic_scale_shrinks_only_mode_shapes() -> None:
    mesh, field = _last("cantilever_modes", "displacement")
    attach_displacement(mesh, field)
    largest = float(np.linalg.norm(mesh.point_data[DISPLACEMENT], axis=1).max())
    assert largest == pytest.approx(1.0, rel=0.1)  # normalised to 1 on a 1 m beam
    assert 0.04 <= automatic_scale(mesh, field) * largest / mesh.length <= 0.1
    solved = _field("cantilever", "displacement")
    assert automatic_scale(mesh, solved) == 1.0  # a real displacement this large: as it is
    mesh.point_data[DISPLACEMENT] = np.zeros((mesh.n_points, 3))
    assert automatic_scale(mesh, field) == 1.0


def test_clip_and_slice() -> None:
    """On a 3D beam of 1 m x 50 mm x 50 mm, along x."""
    mesh, field = _last("cantilever_modes", "displacement")
    volume = 1.0 * 0.05 * 0.05
    assert mesh.compute_cell_sizes()["Volume"].sum() == pytest.approx(volume, rel=1e-9)
    cut = Section("clip", 0, 0.25)
    assert plane_position(mesh, cut) == pytest.approx(0.25)
    part = section(mesh, cut)
    assert part.bounds[1] == pytest.approx(0.25)
    assert part.compute_cell_sizes()["Volume"].sum() == pytest.approx(volume / 4, rel=1e-6)
    plane = section(mesh, Section("slice", 1, 0.5))
    assert plane.bounds[2:4] == pytest.approx((0.025, 0.025))
    assert plane.compute_cell_sizes()["Area"].sum() == pytest.approx(1.0 * 0.05, rel=1e-6)
    assert values(plane, field).size == plane.n_points > 0
    assert section(mesh, Section()) is mesh


def test_a_constant_field_is_one_colour() -> None:
    assert colour_limits(1.0, 2.0) == (1.0, 2.0)
    low, high = colour_limits(393.14999999999844, 393.15000000000686)
    assert low < 393.0 < 393.3 < high
    assert colour_limits(0.0, 0.0) == (-1.0, 1.0)


@pytest.mark.parametrize(
    ("ends", "shown"),
    [
        ((7.8499e-22, 1.6e-4), (0.0, 1.6e-4)),  # the fixed end of a beam
        ((-1.6e-4, -7.8499e-22), (-1.6e-4, 0.0)),
        ((-3e-20, 5.0), (0.0, 5.0)),
        ((1e-9, 1.0), (1e-9, 1.0)),  # small, and real
        ((2e-12, 1.0), (2e-12, 1.0)),
        ((1e-22, 3e-22), (1e-22, 3e-22)),  # what counts is the size of the range
        ((-1e-22, 1e-22), (-1e-22, 1e-22)),
    ],
)
def test_an_end_of_the_colour_bar_that_is_round_off_is_zero(
    ends: tuple[float, float], shown: tuple[float, float]
) -> None:
    assert colour_limits(*ends) == shown


def test_the_colour_bar_starts_at_zero_where_the_displacement_is_only_round_off() -> None:
    pv = pytest.importorskip("pyvista")
    field = _field("cantilever", "displacement")
    mesh = load_frame(field, field.frames[-1])
    held = mesh.points[:, 0] == 0.0
    mesh[field.name][held] = [7.8499e-22, 0.0, 0.0]
    plotter = pv.Plotter(off_screen=True, window_size=SIZE)
    try:
        scene = ResultsScene(plotter)
        scene.show(mesh, field, Display())
        assert scene.limits is not None
        assert scene.limits[0] == 0.0
        assert scene.limits[1] == values(mesh, field).max()
        assert plotter.mapper.scalar_range[0] == 0.0
    finally:
        plotter.close()


def test_a_line_equals_the_probe_the_solver_sampled() -> None:
    """Elements of degree 1 are linear between vertices: the same values, at every instant."""
    field = _field("ramped_wall", "temperature")
    series = probe_series(open_results(DATA / "ramped_wall"))[1]
    data = read_probes(series)
    entry = series.entries[0]
    start, end = (entry["from"][0], 0.0, 0.0), (entry["to"][0], 0.0, 0.0)
    for instant, frame in enumerate(field.frames):
        mesh = load_frame(field, frame)
        plot = sample_line(mesh, field, None, start, end, entry["points"], frame.label)
        solver = probe_plot(series, data, instant)
        assert plot.x == pytest.approx(solver.x)
        assert plot.curves[0].y == pytest.approx(solver.curves[0].y, abs=1e-9)
        assert plot.y_label == solver.y_label
    values_at_end = plot.curves[0].y
    assert (min(values_at_end), max(values_at_end)) == pytest.approx((entry["min"], entry["max"]))


def test_a_line_through_a_vector_field_and_out_of_it() -> None:
    mesh, field = _last("cantilever", "displacement")
    plot = sample_line(mesh, field, 1, (1.0, 0.05, 0.0), (3.0, 0.05, 0.0), 21)
    (curve,) = plot.curves
    assert [math.isnan(v) for v in curve.y] == [False] * 11 + [True] * 10
    assert "10 of 21 points lie outside" in plot.note
    assert plot.y_label == "displacement y (m)"
    assert plot.places[0][1][10] == pytest.approx(2.0)
    with pytest.raises(ResultsError, match="does not meet"):
        sample_line(mesh, field, 1, (3.0, 0.0, 0.0), (4.0, 0.0, 0.0), 5)
    with pytest.raises(ResultsError, match="two different ends"):
        sample_line(mesh, field, 1, (1.0, 0.0, 0.0), (1.0, 0.0, 0.0), 5)


def test_the_range_over_all_the_instants(tmp_path: Path) -> None:
    field = _field("ramped_wall", "temperature")
    counts = []

    def seen(count: int, _frame: Frame, _mesh: Any) -> bool:
        counts.append(count)
        return True

    span = scan_range(field, {}, seen)
    assert span is not None
    assert span.limits[None] == pytest.approx((293.15, field.maximum))  # the manifest: from 338.7
    assert counts == list(range(1, 12))
    assert scan_range(field, {}, lambda *_: False) is None
    lost = Frame(0.0, tmp_path / "none.pvtu", "t = 0 s")
    partial = scan_range(replace(field, frames=(lost, field.frames[-1])), {}, seen)
    assert partial is not None and "is missing" in partial.problems[0]
    assert partial.limits[None] == pytest.approx((field.minimum, field.maximum))
    with pytest.raises(ResultsError, match="is missing"):
        scan_range(replace(field, frames=(lost,)), {}, seen)
    vector = _field("cantilever", "displacement")
    span = scan_range(vector, {}, seen)
    assert span is not None and set(span.limits) == {None, 0, 1, 2}
    assert span.limits[1][0] == pytest.approx(vector.minimum)
    assert span.largest == span.limits[None][1]


def test_files_that_cannot_be_read(tmp_path: Path) -> None:
    field = _field("heated_plate", "temperature")
    with pytest.raises(ResultsError, match="is missing"):
        load_frame(field, Frame(0.0, tmp_path / "none.pvtu", "steady"))
    alone = tmp_path / field.frames[0].file.name  # without its .vtu piece
    alone.write_bytes(field.frames[0].file.read_bytes())
    with pytest.raises(ResultsError, match=r"steady_heat_p0_000000\.vtu is missing"):
        load_frame(field, Frame(0.0, alone, "steady"))


def _draw(field: ResultField, display: Display) -> tuple[Any, ResultsScene]:
    import pyvista as pv

    plotter = pv.Plotter(off_screen=True, window_size=SIZE)
    scene = ResultsScene(plotter)
    mesh = load_frame(field, field.frames[-1])
    if display.warp is not None:
        attach_displacement(mesh, field)
    scene.show(mesh, field, display)
    image = np.asarray(plotter.screenshot(return_img=True))[..., :3].copy()
    texts = bar_texts(plotter)
    plotter.close()
    assert texts[-1] == scene.title
    return image, scene


def difference(one: Any, other: Any) -> float:
    """Return the largest difference (0 to 255) between two images averaged over blocks."""

    def blocks(image: Any) -> Any:
        height, width = image.shape[0] // BLOCK, image.shape[1] // BLOCK
        cut = image[: height * BLOCK, : width * BLOCK].astype(float)
        return cut.reshape(height, BLOCK, width, BLOCK, 3).mean(axis=(1, 3))

    return float(np.abs(blocks(one) - blocks(other)).max())


needs_opengl = pytest.mark.skipif("not draws()", reason="VTK cannot draw here (no OpenGL)")

TOLERANCE = 15.0
"""Of 255, on the worst block; an Intel driver and Mesa's software renderer differ by 0.2."""


@needs_opengl
def test_the_heated_plate_looks_like_its_reference() -> None:
    """ADR 0036, PR 11: an image comparison on a heat example."""
    import pyvista as pv

    field = _field("heated_plate", "temperature")
    image, scene = _draw(field, Display())
    assert scene.title == "temperature (K)"
    assert scene.limits == pytest.approx((field.minimum, field.maximum))
    reference = np.asarray(pv.read(REFERENCE).active_scalars).reshape(SIZE[1], SIZE[0], -1)
    reference = reference[::-1, :, :3]
    assert difference(image, reference) < TOLERANCE
    # The comparison can fail: a plate cut in half, or the same plate mirrored, is not it.
    half, _ = _draw(field, Display(section=Section("clip", 0, 0.5)))
    assert difference(half, reference) > 2 * TOLERANCE
    assert difference(image[:, ::-1], reference) > 2 * TOLERANCE


@needs_opengl
def test_draw_deformed_with_arrows_and_cut() -> None:
    field = _field("cantilever_modes", "displacement")
    plain, _ = _draw(field, Display())
    display = Display(component=2, section=Section("clip", 0, 0.7), warp=0.1, arrows=True)
    image, scene = _draw(field, display)
    assert difference(plain, image) > TOLERANCE
    assert scene.drawn.bounds[1] < 0.8
    low, high = scene.limits or (math.nan, math.nan)
    component = values(load_frame(field, field.frames[-1]), field, 2)
    assert (low, high) == pytest.approx((component.min(), component.max()))


@needs_opengl
def test_a_mode_swings_about_the_original_geometry() -> None:
    import pyvista as pv

    field = _field("cantilever_modes", "displacement")
    mesh = load_frame(field, field.frames[0])
    attach_displacement(mesh, field)
    plotter = pv.Plotter(off_screen=True, window_size=SIZE)
    scene = ResultsScene(plotter)
    scene.show(mesh, field, Display(warp=0.1))
    up = np.array(scene.drawn.points)
    colours = np.array(scene.drawn["omphys_colour"])
    scene.swing(0.0)
    assert np.asarray(scene.drawn.points) == pytest.approx(np.asarray(mesh.points))
    flat = np.asarray(plotter.screenshot(return_img=True))[..., :3].copy()
    scene.swing(-1.0)
    assert np.asarray(scene.drawn.points) - mesh.points == pytest.approx(mesh.points - up)
    down = np.asarray(plotter.screenshot(return_img=True))[..., :3].copy()
    assert difference(flat, down) > TOLERANCE  # the picture moves, not only the numbers
    assert np.asarray(scene.drawn["omphys_colour"]) == pytest.approx(colours)
    scene.show(mesh, field, Display())
    scene.swing(1.0)  # not deformed: nothing to move
    assert np.asarray(scene.drawn.points) == pytest.approx(np.asarray(mesh.points))
    plotter.close()


@needs_opengl
def test_the_colours_keep_the_range_over_all_the_instants() -> None:
    import pyvista as pv

    field = _field("ramped_wall", "temperature")
    span = scan_range(field, {}, lambda *_: True)
    plotter = pv.Plotter(off_screen=True, window_size=SIZE)
    scene = ResultsScene(plotter)
    limits = set()
    for frame in field.frames:
        scene.show(load_frame(field, frame), field, Display(span=span))
        limits.add(scene.limits)
    assert limits == {(span.limits[None] if span else None)}
    plotter.close()


@needs_opengl
@pytest.mark.parametrize(("size", "dpi"), [((600, 320), 72), ((640, 260), 72), ((930, 480), 108)])
def test_the_colour_bar_has_its_own_room(size: tuple[int, int], dpi: int) -> None:
    """Geometry, title, numbers and bar are apart, also after the window changes its size."""
    import pyvista as pv

    field = _field("cantilever", "displacement")
    plotter = pv.Plotter(off_screen=True, window_size=(900, 700))
    plotter.render_window.SetDPI(dpi)
    scene = ResultsScene(plotter)
    scene.show(load_frame(field, field.frames[-1]), field, Display())
    plotter.window_size = size
    plotter.render()
    plotter.render()
    image = np.asarray(plotter.screenshot(return_img=True))[..., :3]
    plotter.close()
    height = image.shape[0]
    drawn = (image < 250).any(axis=(1, 2))
    starts = np.flatnonzero(np.diff(np.concatenate(([0], drawn.astype(int)))) == 1)
    # The geometry, the title, the numbers and the bar, with its marks apart from it or not.
    assert len(starts) in (4, 5)
    assert starts[1] > height - 90 * dpi / 72


@needs_opengl
def test_a_body_deformed_afterwards_stays_over_the_colour_bar() -> None:
    import pyvista as pv

    field = _field("cantilever", "displacement")
    mesh = load_frame(field, field.frames[-1])
    attach_displacement(mesh, field)
    plotter = pv.Plotter(off_screen=True, window_size=SIZE)
    scene = ResultsScene(plotter)
    scene.show(mesh, field, Display())
    largest = float(np.abs(mesh[DISPLACEMENT]).max())
    scene.show(mesh, field, Display(warp=mesh.length / largest), keep_camera=True)
    half = scene._seen_size(*(one for one in scene.shapes if one.n_points))
    assert half[1] <= 1.0 - scene._bar_share() + 1e-6
    plotter.camera.position = tuple(2.0 * np.asarray(plotter.camera.position))
    mine = plotter.camera.position
    scene.show(mesh, field, Display(), keep_camera=True)
    assert plotter.camera.position == pytest.approx(mine), "a point of view that was chosen stays"
    plotter.close()


if __name__ == "__main__":
    from PIL import Image

    picture, _ = _draw(_field("heated_plate", "temperature"), Display())
    Image.fromarray(picture).save(REFERENCE)
    print(REFERENCE)


@needs_opengl
@pytest.mark.parametrize("paint", [LIGHT, DARK], ids=["light", "dark"])
@pytest.mark.parametrize("view", [(-1, 0, 0), (-1, -0.8, 0.6)], ids=["in front", "from the side"])
def test_a_face_has_the_colour_of_its_value(view: tuple[float, ...], paint: Paint) -> None:
    """The colour is the value: with a light the coldest face of a wall was almost black."""
    import pyvista as pv

    mesh = pv.ImageData(dimensions=(9, 9, 9), spacing=(0.1, 0.1, 0.1)).cast_to_unstructured_grid()
    mesh.point_data["t"] = np.asarray(mesh.points)[:, 0]  # the least all over the face x = 0
    field = _field("heated_plate", "temperature")
    field = replace(field, name="t")
    plotter = pv.Plotter(off_screen=True, window_size=SIZE)
    ResultsScene(plotter, paint=paint).show(mesh, field, Display())
    plotter.view_vector(view)
    assert EDGES_ACTOR in plotter.actors
    *_, low, high, _title = bar_texts(plotter)
    assert (low, high) == ("0", "0.8")  # not the edges'
    image = np.asarray(plotter.screenshot(return_img=True))[..., :3].astype(int)
    plotter.close()
    least = np.array(pv.LookupTable(COLOUR_MAP).map_value(0.0, opacity=False))
    least = (255 * least[:3]).round() if least.max() <= 1 else least[:3]
    assert (np.abs(image - least).max(axis=-1) <= 3).mean() > 0.05  # the whole face


@needs_opengl
def test_the_edges_follow_a_deformed_body() -> None:
    import pyvista as pv

    field = _field("cantilever_modes", "displacement")
    mesh = load_frame(field, field.frames[0])
    attach_displacement(mesh, field)
    plotter = pv.Plotter(off_screen=True, window_size=SIZE)
    scene = ResultsScene(plotter)
    scene.show(mesh, field, Display(warp=0.1))
    edges = plotter.actors[EDGES_ACTOR].mapper.dataset

    def far_from_the_body() -> float:
        body = np.asarray(scene.drawn.points)
        return max(np.linalg.norm(body - p, axis=1).min() for p in np.asarray(edges.points))

    assert edges.n_points
    for factor in (1.0, 0.0, -0.7):
        scene.swing(factor)
        assert far_from_the_body() < 1e-6  # m; the points are in single precision
    plotter.close()
