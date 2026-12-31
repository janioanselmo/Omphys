"""Values read at a place: against fields known everywhere, and against the solver."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pv = pytest.importorskip("pyvista")

from omphys_gui.model.plots import probe_series, read_probes  # noqa: E402
from omphys_gui.model.results import Frame, ResultField, open_results  # noqa: E402
from omphys_gui.model.shown_units import SI, Scale  # noqa: E402
from omphys_gui.view3d.reading import (  # noqa: E402
    Spot,
    corner,
    extremes,
    extremes_text,
    grows,
    jumps,
    read_at,
    reading_text,
)
from omphys_gui.view3d.results import Section, cut_of, load_frame  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"
FRAME = Frame(0.0, Path("x.vtu"), "steady")


def _field(name: str = "u", unit: str = "K", components: int = 1, stem: str = "s_heat") -> Any:
    return ResultField(stem, "s", 1, "heat", name, unit, components, (FRAME,))


def _square(cells: int = 4, *, quads: bool = False) -> Any:
    grid = pv.ImageData(dimensions=(cells + 1, cells + 1, 1), spacing=(1 / cells, 1 / cells, 1))
    grid = grid.cast_to_unstructured_grid()
    return grid if quads else grid.triangulate()


def _block(cells: int = 3) -> Any:
    grid = pv.ImageData(dimensions=(cells + 1,) * 3, spacing=(1 / cells,) * 3)
    return grid.cast_to_unstructured_grid().triangulate()


def _broken(mesh: Any) -> Any:
    """Give each cell points of its own."""
    return mesh.separate_cells()


@pytest.mark.parametrize("make", [_square, lambda: _square(quads=True), _block])
def test_a_linear_field_is_read_exactly_between_the_nodes(make: Any) -> None:
    mesh = make()
    x, y, z = np.asarray(mesh.points).T
    mesh.point_data["u"] = 3.0 + 2.0 * x - 5.0 * y + 7.0 * z
    flat = mesh.bounds[5] == 0.0
    for point in np.random.default_rng(3).uniform(0.0, 1.0, (40, 3)).tolist():
        if flat:
            point[2] = 0.0
        found = read_at(mesh, _field(), Spot(tuple(point)))
        assert found is not None and not found.node and not found.own
        wanted = 3.0 + 2.0 * point[0] - 5.0 * point[1] + 7.0 * point[2]
        assert found.scalar(None) == pytest.approx(wanted, abs=1e-12)
    assert read_at(mesh, _field(), Spot((1.2, 0.5, 0.0))) is None
    corner_value = read_at(mesh, _field(), Spot((1.0, 0.0, 0.0)))
    assert corner_value is not None and corner_value.node
    assert corner_value.scalar(None) == pytest.approx(5.0)


def _compared(run: str, name: str) -> list[tuple[bool, float, float]]:
    """Return, for each point of the probes at each instant: at a node, value read, solver's."""
    results = open_results(DATA / run)
    field = next(f for f in results.fields if f.name == name)
    pairs = []
    for series in probe_series(results):
        if name.replace("_", " ") not in series.quantity or series.component:
            continue
        data = read_probes(series)
        for entry in series.entries:
            points, values = data.points[entry["probe"]], data.values[entry["probe"]]
            for time, at_points in zip(data.times, values, strict=True):
                frame = next(f for f in field.frames if abs(f.value - time) < 1e-9)
                mesh = load_frame(field, frame)
                for point, solved in zip(points, at_points, strict=True):
                    x, y, z = (*point, 0.0, 0.0)[:3]
                    found = read_at(mesh, field, Spot((x, y, z)))
                    assert found is not None
                    pairs.append((found.node, found.parts[0], solved[0]))
    return pairs


def test_the_value_is_that_of_the_probes_of_the_solver() -> None:
    """The ramped wall was solved with degree 1: the file holds the solution itself."""
    pairs = _compared("ramped_wall", "temperature")
    assert sum(not node for node, _, _ in pairs) >= 20
    for _, read, solved in pairs:
        assert read == pytest.approx(solved, rel=1e-12)


def test_each_side_of_a_jump_is_told() -> None:
    mesh = _broken(_square(2, quads=True))
    cells = mesh.cell_centers().points
    left = np.repeat(cells[:, 0] < 0.5, 4)
    mesh.point_data["u"] = np.where(left, 1.0, 5.0)
    field = _field("flux", "W/m^2", stem="s_heat_flux")
    mesh.rename_array("u", "flux")
    assert jumps(mesh, field)
    place = (0.5, 0.2, 0.0)
    for towards, value, other, side in (
        ((0.25, 0.25, 0.0), 1.0, "5 W/m^2", "-x"),
        ((0.75, 0.25, 0.0), 5.0, "1 W/m^2", "+x"),
    ):
        found = read_at(mesh, field, Spot(place, towards))
        assert found is not None and found.scalar(None) == value
        text = reading_text(found, field, None, SI, mesh.bounds)
        assert f"this is the {side} side, the other has {other}." in text
    inside = read_at(mesh, field, Spot((0.3, 0.2, 0.0)))
    assert inside is not None and not inside.others
    assert "the one outlined" in reading_text(inside, field, None, SI, mesh.bounds)


def test_one_value_for_each_element() -> None:
    mesh = _square(2, quads=True)
    mesh.cell_data["u"] = [1.0, 2.0, 3.0, 4.0]
    found = read_at(mesh, _field(), Spot((0.9, 0.1, 0.0)))
    assert found is not None and found.whole and found.scalar(None) == 2.0
    text = reading_text(found, _field(), None, SI, mesh.bounds)
    assert "The element has one value." in text


def test_a_vector_has_its_size_and_its_parts() -> None:
    mesh = _square()
    x = np.asarray(mesh.points)[:, 0]
    mesh.point_data["u"] = np.column_stack((3e-3 * x, -4e-3 * x, 0.0 * x))
    field = _field("u", "m", 3)
    found = read_at(mesh, field, Spot((0.5, 0.3, 0.0)))
    assert found is not None
    assert found.scalar(None) == pytest.approx(2.5e-3) and found.scalar(1) == pytest.approx(-2e-3)
    text = reading_text(found, field, None, Scale("mm", 1e3), mesh.bounds)
    assert "x = 0.5 m, y = 0.3 m: u 2.5 mm (x 1.5, y -2)." in text


def test_the_unit_and_the_degree_are_told() -> None:
    mesh = _square()
    mesh.point_data["u"] = np.full(mesh.n_points, 293.15)
    found = read_at(mesh, _field(), Spot((0.3, 0.3, 0.0)))
    assert found is not None
    celsius = Scale("degC", zero=273.15)
    text = reading_text(found, _field(), None, celsius, mesh.bounds, 2)
    assert "20 °C." in text and "solved with degree 2" in text
    assert "solved with" not in reading_text(found, _field(), None, celsius, mesh.bounds, 1)


def test_the_largest_and_the_smallest_are_those_of_what_is_shown() -> None:
    mesh = _block(4)
    x, y, z = np.asarray(mesh.points).T
    mesh.point_data["u"] = x + 10.0 * y + 100.0 * z
    found = extremes(mesh, cut_of(mesh, Section()), _field(), None)
    assert found is not None
    assert (found[0].value, found[1].value) == pytest.approx((111.0, 0.0))
    assert found[0].spot.point == pytest.approx((1, 1, 1)) and not found[0].elsewhere
    for kind in ("clip", "slice"):
        found = extremes(mesh, cut_of(mesh, Section(kind, 2, 0.3)), _field(), None)
        assert found is not None
        assert found[0].value == pytest.approx(41.0, rel=1e-6)
        assert found[0].spot.point == pytest.approx((1, 1, 0.3), abs=1e-6)
        read = read_at(mesh, _field(), found[0].spot)
        assert read is not None and read.scalar(None) == pytest.approx(41.0, rel=1e-6)
    mesh.point_data["u"] = np.full(mesh.n_points, 300.0)
    assert extremes(mesh, cut_of(mesh, Section()), _field(), None) is None


def test_more_than_one_place_may_have_the_largest() -> None:
    mesh = _square()
    mesh.point_data["u"] = np.asarray(mesh.points)[:, 0]
    found = extremes(mesh, cut_of(mesh, Section()), _field(), None)
    assert found is not None and found[0].elsewhere and found[1].elsewhere
    assert " and elsewhere." in extremes_text(found, _field(), SI, mesh.bounds, cut=False)


def test_corners() -> None:
    whole = _square(4)
    centres = whole.cell_centers().points
    bent = whole.extract_cells(~((centres[:, 0] > 0.5) & (centres[:, 1] > 0.5)))
    assert corner(bent, (0.5, 0.5, 0.0)) == "inner"
    assert corner(bent, (0.0, 0.0, 0.0)) == "outer"
    assert corner(bent, (0.25, 0.0, 0.0)) == corner(bent, (0.25, 0.25, 0.0)) == ""
    solid = _block(4)
    centres = solid.cell_centers().points
    bent = solid.extract_cells(~((centres[:, 0] > 0.5) & (centres[:, 1] > 0.5)))
    assert corner(bent, (0.5, 0.5, 0.25)) == "inner"
    assert corner(bent, (0.0, 0.0, 0.25)) == corner(bent, (0.0, 0.0, 0.0)) == "outer"
    assert corner(bent, (0.25, 0.0, 0.25)) == corner(bent, (0.25, 0.25, 0.25)) == ""


def test_only_what_comes_from_slopes_grows_at_a_corner() -> None:
    results = open_results(DATA / "cantilever")
    displacement, stress = results.fields
    assert grows(stress) and not grows(displacement)
    mesh = load_frame(stress, stress.frames[-1])
    found = extremes(mesh, cut_of(mesh, Section()), stress, None)
    assert found is not None and found[0].corner == "outer"
    assert found[0].spot.point == pytest.approx((0.05, 0.1, 0.0))  # beside where it is held
    text = extremes_text(found, stress, SI, mesh.bounds, cut=False)
    assert "a finer mesh may raise it" in text and math.isfinite(found[1].value)


def test_a_field_that_jumps_is_that_of_the_solver_too() -> None:
    """The solver takes the root of the stress at the place, the file has it at the nodes.

    The components are linear in each element and the root is convex, so between the nodes what is
    read is never less than the solver's, and never more than the largest of the element.
    """
    pairs = _compared("cantilever_jumps", "von_mises_stress")
    assert len(pairs) == 14 and not any(node for node, _, _ in pairs)
    most = max(solved for _, _, solved in pairs)
    for _, read, solved in pairs:
        assert solved * (1 - 1e-9) <= read <= solved + 0.07 * most
    results = open_results(DATA / "cantilever_jumps")
    stress = next(f for f in results.fields if f.name == "von_mises_stress")
    mesh = load_frame(stress, stress.frames[-1])
    found = read_at(mesh, stress, Spot((0.61, 0.033, 0.0)))
    assert found is not None
    text = reading_text(found, stress, None, SI, mesh.bounds, 2)
    assert "Between nodes, a probe of the model is more exact." in text
    apart = [
        abs(read - solved) / abs(solved)
        for _, read, solved in _compared("cantilever_jumps", "displacement")
    ]
    assert max(apart) > 1e-6  # why the text says that a probe is more exact
