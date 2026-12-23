"""The results reader and scene: values against the run's manifest, and a reference image.

``python gui/tests/qt/test_results_scene.py`` writes the reference image again (look at it
before committing it).
"""

from __future__ import annotations

import math
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys_gui.model.graphics import check_graphics
from omphys_gui.model.results import Frame, ResultField, ResultsError, open_results
from omphys_gui.view3d.results import (
    DISPLACEMENT,
    Display,
    ResultsScene,
    Section,
    attach_displacement,
    automatic_scale,
    colour_limits,
    load_frame,
    plane_position,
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
    bars = list(plotter.scalar_bars.keys())
    plotter.close()
    assert bars == [scene.title]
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


if __name__ == "__main__":
    from PIL import Image

    picture, _ = _draw(_field("heated_plate", "temperature"), Display())
    Image.fromarray(picture).save(REFERENCE)
    print(REFERENCE)
