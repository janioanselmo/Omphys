"""The body that half a section of an axisymmetric model stands for."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest
import pyvista as pv

from omphys_gui.model.results import RunResults
from omphys_gui.view3d.turned import FACES, STEP, body, copies, in_section, turn


def _section(
    low: float = 0.0, high: float = 2.0, tall: float = 3.0, *, apart: bool = False
) -> Any:
    """Return a rectangle in triangles, from one radius to another."""
    high, tall = 2.0, 3.0
    grid = pv.Plane(
        center=((low + high) / 2, tall / 2, 0),
        i_size=high - low,
        j_size=tall,
        i_resolution=5,
        j_resolution=6,
    )
    mesh = grid.triangulate().cast_to_unstructured_grid()
    mesh.clear_data()
    if apart:  # as a field that jumps: each cell has points of its own
        mesh = mesh.separate_cells()
    mesh.point_data["radius"] = np.asarray(mesh.points)[:, 0].astype(float)
    flat = np.column_stack((np.ones(mesh.n_points), np.full(mesh.n_points, 2.0)))
    mesh.point_data["way"] = flat
    mesh.cell_data["number"] = np.arange(mesh.n_cells)
    mesh.cell_data["swirl"] = np.tile([0.0, 0.0, 1.0], (mesh.n_cells, 1))
    return mesh


@pytest.mark.parametrize("apart", [False, True])
@pytest.mark.parametrize("low", [0.0, 0.5])
def test_the_body_is_closed_and_has_the_volume_of_three_quarters(low: float, apart: bool) -> None:
    mesh = _section(low, apart=apart)
    before = np.array(mesh.points)
    made = body(mesh)
    assert np.array_equal(mesh.points, before)
    bare = pv.PolyData(made.points, faces=made.faces).clean()
    assert bare.n_open_edges == 0 and bare.is_manifold
    # A circle drawn with straight sides is a little smaller.
    share = math.sin(math.radians(STEP)) / math.radians(STEP)
    assert bare.volume == pytest.approx(0.75 * math.pi * (4 - low**2) * 3 * share, rel=1e-5)
    points = np.asarray(made.points)
    assert not ((points[:, 0] > 1e-6) & (points[:, 2] > 1e-6)).any()  # the quarter left out


def test_the_triangles_of_the_body_look_outwards() -> None:
    made = body(_section())
    faces = made.compute_normals(point_normals=False, consistent_normals=False)
    out = np.asarray(faces.cell_data["Normals"])
    middle = np.asarray(faces.cell_centers().points) - np.array([-0.4, 1.5, -0.4])
    assert (np.einsum("ij,ij->i", out, middle) > 0.0).all()


@pytest.mark.parametrize("apart", [False, True])
def test_every_value_is_that_of_the_section(apart: bool) -> None:
    mesh = _section(apart=apart)
    made = body(mesh)
    points = np.asarray(made.points)
    around = np.hypot(points[:, 0], points[:, 2])
    assert np.asarray(made.point_data["radius"]) == pytest.approx(around, abs=1e-6)
    way = np.asarray(made.point_data["way"])
    off = around > 1e-9
    outwards = (way[:, 0] * points[:, 0] + way[:, 2] * points[:, 2])[off] / around[off]
    assert outwards == pytest.approx(np.ones(off.sum()), abs=1e-6)
    assert (way[:, 1] == 2.0).all()
    # A component round the axis stays so, and each cell keeps its number.
    swirl, middle = np.asarray(made.cell_data["swirl"]), np.asarray(made.cell_centers().points)
    assert np.linalg.norm(swirl, axis=1) == pytest.approx(np.ones(made.n_cells))
    assert np.abs(swirl[:, 0] * middle[:, 0] + swirl[:, 2] * middle[:, 2]).max() < 0.05
    built = in_section(made).cell_centers().points
    cells = mesh.find_containing_cell(built * [1 - 1e-6, 1, 1] + [1e-7, 0, 0])
    same = cells == np.asarray(made.cell_data["number"])
    assert same[: 2 * mesh.n_cells].all()


def test_the_mirror_image_and_the_two_faces() -> None:
    mesh = _section()
    before = np.array(mesh.points)
    for whole, last in (("mirror", (-1.0, 2.0, 0.0)), ("turn", (0.0, 2.0, 1.0))):
        both = copies(mesh, whole)  # type: ignore[arg-type]
        assert both.n_cells == 2 * mesh.n_cells
        assert np.array_equal(mesh.points, before)
        way = np.asarray(both.point_data["way"])
        assert way[0] == pytest.approx((1.0, 2.0, 0.0)) and way[-1] == pytest.approx(last)
        assert np.asarray(in_section(both).points[mesh.n_points :]) == pytest.approx(before)
    assert copies(mesh, "mirror").bounds[4:] == (0.0, 0.0)  # still flat
    lines = copies(pv.Line((0.5, 0, 0), (1, 1, 0)), "mirror")
    assert isinstance(lines, pv.PolyData) and lines.bounds[:2] == (-1.0, 1.0)


def test_a_turn_keeps_lengths() -> None:
    vectors = np.array([[3.0, 1.0, 4.0]])
    for angle in (0.0, 33.0, 180.0, 270.0):
        assert np.linalg.norm(turn(vectors, angle)) == pytest.approx(math.sqrt(26.0))
    assert FACES["turn"][1] % STEP == 0.0


@pytest.mark.parametrize(
    ("manifest", "is_so"),
    [
        ({"model": {"content": {"geometry": {"space": "2d_axisymmetric"}}}}, True),
        ({"model": {"content": {"geometry": {"space": "2d"}}}}, False),
        ({"geometry": {"regions": {"egg": {"revolved_volume_m3": 1.0}}}}, True),
        ({"geometry": {"regions": {"egg": {"volume_m3": 1.0}}}}, False),
        ({}, False),
    ],
)
def test_a_run_knows_whether_it_is_axisymmetric(manifest: dict[str, Any], is_so: bool) -> None:
    from pathlib import Path

    assert RunResults(Path("none"), manifest, ()).axisymmetric is is_so
