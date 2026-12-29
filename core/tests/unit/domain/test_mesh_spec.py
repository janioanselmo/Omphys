from itertools import pairwise
from typing import Any

import pytest

from omphys.domain.geometry import (
    AdaptiveRefinement,
    Boundary,
    CellShape,
    Geometry,
    MeshBox,
    MeshLevel,
    MeshRefinement,
    MeshSize,
    MeshSpec,
    Region,
    Space,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, UnitError


def test_mesh_size_in_meters() -> None:
    assert MeshSize.parse("2 mm").meters == pytest.approx(0.002)
    assert MeshSize(Quantity.of(1, "cm")).meters == pytest.approx(0.01)


def test_mesh_size_must_be_a_length() -> None:
    with pytest.raises(UnitError, match="mesh size must have the dimension"):
        MeshSize.parse("2 s")


@pytest.mark.parametrize("text", ["0 m", "-1 mm"])
def test_mesh_size_must_be_positive(text: str) -> None:
    with pytest.raises(InvariantViolationError, match="positive"):
        MeshSize.parse(text)


def test_default_spec() -> None:
    spec = MeshSpec()
    assert spec.max_size is None
    assert spec.min_size is None
    assert spec.geometric_order == 1
    assert spec.cell_shape is CellShape.SIMPLEX


def test_full_spec() -> None:
    spec = MeshSpec(
        max_size=MeshSize.parse("5 mm"),
        min_size=MeshSize.parse("0.5 mm"),
        geometric_order=2,
        cell_shape=CellShape.HYPERCUBE,
    )
    assert spec.max_size is not None
    assert spec.max_size.meters == pytest.approx(0.005)


def test_equal_min_and_max_sizes_are_allowed() -> None:
    assert MeshSpec(max_size=MeshSize.parse("1 mm"), min_size=MeshSize.parse("0.1 cm"))


def test_min_size_must_not_exceed_max_size() -> None:
    with pytest.raises(InvariantViolationError, match="must not exceed"):
        MeshSpec(max_size=MeshSize.parse("1 mm"), min_size=MeshSize.parse("2 mm"))


@pytest.mark.parametrize("order", [0, 3, True, 1.0])
def test_rejects_unsupported_geometric_order(order: object) -> None:
    with pytest.raises(InvariantViolationError, match="geometric_order"):
        MeshSpec(geometric_order=order)  # type: ignore[arg-type]


def test_cell_shape_from_model_file_value() -> None:
    assert CellShape("hypercube") is CellShape.HYPERCUBE


def _length(value: float) -> Quantity:
    return Quantity.of(value, "m")


def _zone(**options: Any) -> MeshRefinement:
    return MeshRefinement(Identifier("zone"), MeshSize.parse("1 mm"), **options)


def test_mesh_box_orders_its_corners() -> None:
    box = MeshBox((_length(1), _length(-2)), (_length(0), _length(3)))
    assert box.low == (0, -2)
    assert box.high == (1, 3)


@pytest.mark.parametrize(
    ("first", "second", "message"),
    [
        ((1, 2), (3,), "same number of coordinates"),
        ((), (), "same number of coordinates"),
        ((1, 2), (3, 2), "differ in every coordinate"),
    ],
)
def test_mesh_box_invariants(
    first: tuple[float, ...], second: tuple[float, ...], message: str
) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        MeshBox(tuple(map(_length, first)), tuple(map(_length, second)))


def test_mesh_box_takes_lengths() -> None:
    with pytest.raises(UnitError, match="box coordinate"):
        MeshBox((Quantity.of(1, "s"),), (_length(2),))


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({}, "exactly one of"),
        (
            {"regions": (Identifier("a"),), "boundaries": (Identifier("b"),)},
            "exactly one of",
        ),
        ({"regions": (Identifier("a"),), "distance": _length(1)}, "only with boundaries"),
        ({"boundaries": (Identifier("b"),), "distance": _length(-1)}, "not be negative"),
        ({"boundaries": (Identifier("b"),), "transition": _length(0)}, "must be positive"),
    ],
)
def test_mesh_refinement_invariants(options: dict[str, Any], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        _zone(**options)


def test_refinement_names_are_unique() -> None:
    zone = _zone(regions=(Identifier("a"),))
    with pytest.raises(InvariantViolationError, match="repeated mesh refinement names"):
        MeshSpec(refinements=(zone, zone))


def test_reference_problems_name_the_key() -> None:
    geometry = Geometry(Space.PLANE, (Region(Identifier("body")),), (Boundary(Identifier("hot")),))
    box = MeshBox((_length(0),), (_length(1),))
    spec = MeshSpec(
        refinements=(
            MeshRefinement(Identifier("r"), MeshSize.parse("1 mm"), regions=(Identifier("bodi"),)),
            MeshRefinement(
                Identifier("b"),
                MeshSize.parse("1 mm"),
                boundaries=(Identifier("hot"), Identifier("cold")),
            ),
            MeshRefinement(Identifier("x"), MeshSize.parse("1 mm"), box=box),
        )
    )
    problems = spec.reference_problems(geometry)
    assert [path for _, path in problems] == [
        ("refinements", "r", "regions"),
        ("refinements", "b", "boundaries"),
        ("refinements", "x", "box"),
    ]
    assert "unknown region 'bodi'; regions: body" in problems[0][0]
    assert "unknown boundary 'cold'; boundaries: hot" in problems[1][0]
    assert "2 coordinate(s) (x, y), got 1" in problems[2][0]


def test_scaling_halves_the_sizes_and_keeps_the_zones() -> None:
    zone = _zone(boundaries=(Identifier("hot"),), distance=_length(0.01), transition=_length(0.05))
    spec = MeshSpec(MeshSize.parse("1 cm"), MeshSize.parse("0.1 mm"), refinements=(zone,))
    half = spec.scaled(0.5)
    assert half.max_size is not None and half.min_size is not None
    assert (half.max_size.meters, half.min_size.meters) == pytest.approx((5e-3, 5e-5))
    [scaled] = half.refinements
    assert scaled.size.meters == pytest.approx(zone.size.meters / 2)
    assert (scaled.distance, scaled.transition) == (zone.distance, zone.transition)
    assert scaled.boundaries == zone.boundaries


def test_scaling_keeps_the_default_transition_of_the_first_mesh() -> None:
    zone = _zone(regions=(Identifier("plate"),))
    spec = MeshSpec(MeshSize.parse("1 cm"), refinements=(zone,))
    first = zone.transition_to(0.01)
    assert first == pytest.approx(2 * (0.01 - zone.size.meters))
    for factor in (1.0, 0.5, 0.25):
        [scaled] = spec.scaled(factor).refinements
        assert scaled.transition is not None
        assert scaled.transition.si_value == pytest.approx(first)
    with pytest.raises(InvariantViolationError, match="scaling it needs"):
        MeshSpec(refinements=(zone,)).scaled(0.5)


def test_scaling_without_sizes_changes_nothing() -> None:
    assert MeshSpec().scaled(0.5) == MeshSpec()


# ------------------------------------------------------------- adaptive (ADR 0062)


def test_adaptive_defaults() -> None:
    adaptive = AdaptiveRefinement(0.05)
    assert (adaptive.max_cells, adaptive.max_rounds, adaptive.marking) == (200_000, 20, 0.5)
    assert MeshSpec().adaptive is None


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"target_energy_error": 0.0}, "target_energy_error must be between 0 and 1"),
        ({"target_energy_error": 1.0}, "target_energy_error must be between 0 and 1"),
        ({"marking": 0.0}, "marking must be above 0 and at most 1"),
        ({"marking": 1.5}, "marking must be above 0 and at most 1"),
        ({"max_cells": 0}, "max_cells must be at least 1"),
        ({"max_rounds": 0}, "max_rounds must be at least 1"),
    ],
)
def test_adaptive_ranges(values: dict[str, Any], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        AdaptiveRefinement(**{"target_energy_error": 0.05, **values})


def test_adaptive_refines_simplices_only() -> None:
    with pytest.raises(InvariantViolationError, match="simplex"):
        MeshSpec(adaptive=AdaptiveRefinement(0.05), cell_shape=CellShape.HYPERCUBE)
    assert MeshSpec(adaptive=AdaptiveRefinement(0.05), geometric_order=2).geometric_order == 2


def test_a_level_takes_the_place_of_the_sizes() -> None:
    spec = MeshSpec(level=MeshLevel.FINE)
    assert spec.level is MeshLevel.FINE
    assert MeshSpec().level is None
    for by_hand in ({"max_size": MeshSize.parse("1 mm")}, {"min_size": MeshSize.parse("1 mm")}):
        [name] = by_hand
        with pytest.raises(InvariantViolationError, match=rf"level \(fine\).*{name}.*keep one"):
            MeshSpec(level=MeshLevel.FINE, **by_hand)


def test_a_level_has_no_size_to_scale() -> None:
    with pytest.raises(InvariantViolationError, match="give max_size instead"):
        MeshSpec(level=MeshLevel.FINE).scaled(0.5)


@pytest.mark.parametrize("dimension", [1, 2, 3])
def test_each_level_asks_for_more_than_the_one_before(dimension: int) -> None:
    rules = [level.rule(dimension) for level in MeshLevel]
    for coarser, finer in pairwise(rules):
        assert finer.along > coarser.along
        assert finer.across > coarser.across
        assert finer.around >= coarser.around
        assert finer.growth <= coarser.growth
        assert finer.max_cells >= coarser.max_cells
