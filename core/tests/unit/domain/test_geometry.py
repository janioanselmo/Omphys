import pytest

from omphys.domain.geometry import (
    Boundary,
    BoundaryTag,
    Geometry,
    Region,
    RegionTag,
    Space,
    UnknownEntityError,
)
from omphys.domain.shared import Identifier, InvariantViolationError


def region(name: str, tag: int | None = None) -> Region:
    return Region(Identifier(name), RegionTag(tag) if tag is not None else None)


def boundary(name: str, tag: int | None = None) -> Boundary:
    return Boundary(Identifier(name), BoundaryTag(tag) if tag is not None else None)


def make(**overrides: object) -> Geometry:
    fields: dict[str, object] = {
        "space": Space.SOLID,
        "regions": (region("tissue", 1), region("electrode", 2)),
        "boundaries": (boundary("active_tip", 1), boundary("ground_plate", 2)),
    }
    fields.update(overrides)
    return Geometry(**fields)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("space", "dimension"),
    [(Space.LINE, 1), (Space.PLANE, 2), (Space.AXISYMMETRIC, 2), (Space.SOLID, 3)],
)
def test_space_dimension(space: Space, dimension: int) -> None:
    assert space.dimension == dimension


def test_space_from_model_file_value() -> None:
    assert Space("2d_axisymmetric") is Space.AXISYMMETRIC


@pytest.mark.parametrize("tag_type", [RegionTag, BoundaryTag])
@pytest.mark.parametrize("value", [0, -1])
def test_tags_must_be_positive(tag_type: type, value: int) -> None:
    with pytest.raises(InvariantViolationError, match="positive"):
        tag_type(value)


@pytest.mark.parametrize("tag_type", [RegionTag, BoundaryTag])
@pytest.mark.parametrize("value", [True, 1.0, "1"])
def test_tags_must_be_integers(tag_type: type, value: object) -> None:
    with pytest.raises(InvariantViolationError, match="integer"):
        tag_type(value)


def test_tags_of_different_kinds_are_different_types() -> None:
    assert RegionTag(1) != BoundaryTag(1)
    assert sorted([RegionTag(2), RegionTag(1)]) == [RegionTag(1), RegionTag(2)]


def test_valid_geometry() -> None:
    geometry = make()
    assert geometry.region_names == (Identifier("tissue"), Identifier("electrode"))
    assert geometry.boundary_names == (Identifier("active_tip"), Identifier("ground_plate"))
    assert geometry.is_tagged


def test_lookup_by_string_or_identifier() -> None:
    geometry = make()
    assert geometry.region("tissue").tag == RegionTag(1)
    assert geometry.region(Identifier("electrode")).tag == RegionTag(2)
    assert geometry.boundary("ground_plate").tag == BoundaryTag(2)
    assert geometry.has_region("tissue")
    assert not geometry.has_region("active_tip")
    assert geometry.has_boundary("active_tip")
    assert not geometry.has_boundary("tissue")


def test_unknown_region_lists_valid_names() -> None:
    with pytest.raises(UnknownEntityError, match="unknown region 'liver'; regions: tissue, el"):
        make().region("liver")


def test_unknown_boundary_lists_valid_names() -> None:
    with pytest.raises(UnknownEntityError, match="boundaries: \\(none\\)"):
        make(boundaries=()).boundary("inlet")


def test_lookup_rejects_malformed_names() -> None:
    with pytest.raises(InvariantViolationError):
        make().has_region("not a name")


def test_needs_a_region() -> None:
    with pytest.raises(InvariantViolationError, match="at least one region"):
        make(regions=())


def test_untagged_geometry() -> None:
    geometry = make(regions=(region("tissue"),), boundaries=(boundary("wall", 1),))
    assert not geometry.is_tagged
    assert not make(boundaries=(boundary("wall"),)).is_tagged


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"regions": (region("a", 1), region("a", 2))}, "repeated region names in geometry: a"),
        ({"boundaries": (boundary("b"), boundary("b"))}, "repeated boundary names"),
        ({"regions": (region("a", 1), region("b", 1))}, "repeated region tags in geometry: 1"),
        ({"boundaries": (boundary("b", 3), boundary("c", 3))}, "repeated boundary tags"),
        (
            {"regions": (region("x", 1),), "boundaries": (boundary("x", 1),)},
            "both as region and boundary: x",
        ),
    ],
)
def test_rejects_repeated_names_and_tags(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        make(**overrides)


def test_region_and_boundary_may_share_a_tag() -> None:
    # Gmsh numbers physical groups per dimension, so tag 1 can be both.
    assert make(regions=(region("a", 1),), boundaries=(boundary("b", 1),)).is_tagged


def test_accepts_lists_and_stores_tuples() -> None:
    geometry = make(regions=[region("a")], boundaries=[boundary("b")])
    assert isinstance(geometry.regions, tuple)
    assert isinstance(geometry.boundaries, tuple)


def test_geometry_is_immutable_and_comparable() -> None:
    geometry = make()
    assert geometry == make()
    with pytest.raises(AttributeError):
        geometry.space = Space.PLANE  # type: ignore[misc]
