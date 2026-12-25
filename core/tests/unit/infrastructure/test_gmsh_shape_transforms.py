"""Transformations of shapes: reading, motions and side names (ADR 0066); no Gmsh needed."""

from __future__ import annotations

import math
from typing import Any

import pytest

from omphys.application.ports.documents import Location
from omphys.application.ports.simulation import SimulationError
from omphys.domain.geometry import Space
from omphys.infrastructure.gmsh.csg import (
    PlacedShape,
    Shape,
    ShapeSource,
    build_shape,
    copy_names,
    placed,
    side_reference,
)
from omphys.infrastructure.gmsh.locations import malformed
from omphys.infrastructure.gmsh.sides import _Side
from omphys.infrastructure.gmsh.transforms import Motion, copy_suffixes
from omphys.interfaces.api import model_schema

WHERE: Location = ("geometry", "source", "shapes", "s")
X, Y, Z = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
ORIGIN = (0.0, 0.0, 0.0)


def _shape(space: Space, **fields: Any) -> Shape:
    return build_shape(ShapeSource.model_validate(fields), space, WHERE)


def _rectangle(**more: Any) -> dict[str, Any]:
    return {"primitive": "rectangle", "size": ["4 m", "2 m"], **more}


# ----------------------------------------------------------------------------- motions


def test_a_motion_maps_points_both_ways() -> None:
    motion = Motion().rotated(math.pi / 2, Z, (1.0, 0.0, 0.0)).moved((0.0, 0.0, 5.0))
    assert motion.apply((2, 0, 0)) == pytest.approx((1, 1, 5))
    assert motion.inverse((1, 1, 5)) == pytest.approx((2, 0, 0))
    assert motion.apply((2, 0)) == pytest.approx((1, 1, 5))  # a point of a 2D shape
    assert not motion.flips
    mirror = Motion().mirrored(X, (3.0, 0.0, 0.0))
    assert mirror.apply((1, 2, 3)) == pytest.approx((5, 2, 3))
    assert mirror.flips and not mirror.followed_by(mirror).flips
    assert mirror.followed_by(mirror).apply((1, 2, 3)) == pytest.approx((1, 2, 3))


@pytest.mark.parametrize(
    ("angle", "axis"),
    [
        (0.3, Z),
        (2.5, (0.6, 0.0, 0.8)),
        (math.pi, (0.0, 0.6, 0.8)),
        (math.pi, X),
        (math.pi - 1e-10, Y),
        (1e-5, Y),
        (3 * math.pi / 2, Z),
    ],
)
def test_the_turn_of_a_motion_gives_it_back(angle: float, axis: tuple[float, ...]) -> None:
    motion = Motion().rotated(angle, (axis[0], axis[1], axis[2]), ORIGIN)
    found_axis, found_angle = motion.turn()
    assert 0 <= found_angle <= math.pi
    again = Motion().rotated(found_angle, found_axis, ORIGIN)
    assert again.matrix == pytest.approx(motion.matrix, abs=1e-9)
    assert math.hypot(*found_axis) == pytest.approx(1)


def test_no_turn_in_a_translation() -> None:
    assert Motion().moved((1.0, 2.0, 3.0)).turn()[1] == 0.0


def test_copy_names() -> None:
    assert copy_suffixes(()) == [""]
    assert copy_suffixes((3,)) == ["[1]", "[2]", "[3]"]
    assert copy_suffixes((2, 2)) == ["[1,1]", "[1,2]", "[2,1]", "[2,2]"]


# ----------------------------------------------------------------------------- shapes


def test_a_shape_without_transformations_is_as_before() -> None:
    shape = _shape(Space.PLANE, **_rectangle())
    assert shape == Shape("rectangle", (0.0, 0.0), (4.0, 2.0))
    assert placed({"plate": shape}) == {"plate": shape}


def test_the_order_is_rotate_mirror_move_whatever_the_keys_order() -> None:
    fields = _rectangle(move=["10 m", "0 m"], mirror={"normal": "x"}, rotate={"angle": "90 deg"})
    [motion] = _shape(Space.PLANE, **fields).motions
    # (4, 0) turns to (0, 4), mirrors to itself and moves to (10, 4).
    assert motion.apply((4, 0)) == pytest.approx((10, 4, 0))
    # (0, 2) turns to (-2, 0), mirrors to (2, 0) and moves to (12, 0).
    assert motion.apply((0, 2)) == pytest.approx((12, 0, 0))


def test_the_sides_go_with_the_shape() -> None:
    shape = _shape(Space.PLANE, **_rectangle(rotate={"angle": "90 deg"}))
    [(name, plate)] = placed({"plate": shape}).items()
    assert name == "plate" and isinstance(plate, PlacedShape)
    assert plate.sides == ("xmin", "xmax", "ymin", "ymax")
    assert plate.on_side("xmax", (-1, 4, 0), 1e-9)  # the top, after the turn
    assert not plate.on_side("ymax", (-1, 4, 0), 1e-9)
    assert plate.on_side("ymax", (-2, 1, 0), 1e-9)
    assert plate.side_point("xmax", 0.5, 0.0) == pytest.approx((-1, 4, 0))
    low, high = plate.side_box("xmax")
    assert low == pytest.approx([-2, 4, 0]) and high == pytest.approx([0, 4, 0], abs=1e-12)


SHAPES = {
    "interval": (Space.LINE, {"primitive": "interval", "size": ["2 m"], "origin": ["1 m"]}),
    "rectangle": (Space.PLANE, _rectangle(origin=["1 m", "2 m"])),
    "annulus": (
        Space.PLANE,
        {"primitive": "annulus", "inner_radius": "1 m", "outer_radius": "3 m"},
    ),
    "box": (Space.SOLID, {"primitive": "box", "size": ["4 m", "5 m", "6 m"]}),
    "sphere": (Space.SOLID, {"primitive": "sphere", "radius": "3 m", "inner_radius": "1 m"}),
    "tube": (
        Space.SOLID,
        {
            "primitive": "cylinder",
            "radius": "3 m",
            "inner_radius": "1 m",
            "height": "5 m",
            "axis": "x",
        },
    ),
}
MOVES: dict[str, dict[str, Any]] = {
    "1d": {
        "mirror": {"normal": "x", "point": ["0.5 m"]},
        "move": ["3 m"],
        "repeat": {"count": 2, "step": ["7 m"]},
    },
    "2d": {
        "rotate": {"angle": "37 deg", "center": ["1 m", "-2 m"]},
        "mirror": {"normal": [1, 2], "point": ["0.5 m", "0 m"]},
        "move": ["3 m", "4 m"],
        "repeat": [
            {"count": 2, "angle": "50 deg", "center": ["9 m", "9 m"]},
            {"count": 2, "step": ["7 m", "1 m"]},
        ],
    },
    "3d": {
        "rotate": {"angle": "37 deg", "axis": [1, 2, 3], "center": ["1 m", "-2 m", "0 m"]},
        "mirror": {"normal": [1, 2, -1], "point": ["0.5 m", "0 m", "0 m"]},
        "move": ["3 m", "4 m", "5 m"],
        "repeat": {"count": 3, "angle": "50 deg", "axis": "y", "center": ["9 m", "0 m", "9 m"]},
    },
}


@pytest.mark.parametrize("name", list(SHAPES))
def test_points_of_a_side_of_a_copy_lie_on_it_and_in_its_box(name: str) -> None:
    space, fields = SHAPES[name]
    shape = _shape(space, **fields, **MOVES[space.value])
    copies = placed({"s": shape})
    assert len(copies) == len(shape.motions) == math.prod(shape.repeats)
    fractions = (0.0, 0.2, 0.5, 0.7, 1.0)
    for key, copy in copies.items():
        for side in shape.sides:
            low, high = copy.side_box(side)
            for u in fractions:
                for v in fractions:
                    point = copy.side_point(side, u, v)
                    assert copy.on_side(side, point, 1e-9), (key, side)
                    assert all(
                        a - 1e-9 <= x <= b + 1e-9 for a, x, b in zip(low, point, high, strict=True)
                    ), (key, side)
            _Side(copy, side, shape.dimension - 1)  # what the search of faces builds
    # The copies are apart: a point of one is not on the same side of the next.
    first, second, *_ = copies.values()
    side = shape.sides[0]
    assert not second.on_side(side, first.side_point(side, 0.3, 0.3), 1e-6)


def test_the_copies_of_a_repeat() -> None:
    fields = _rectangle(repeat={"count": 3, "step": ["5 m", "0 m"]})
    shape = _shape(Space.PLANE, **fields)
    assert shape.repeats == (3,)
    assert [motion.offset for motion in shape.motions] == [(0, 0, 0), (5, 0, 0), (10, 0, 0)]
    assert list(placed({"tile": shape})) == ["tile[1]", "tile[2]", "tile[3]"]
    assert copy_names({"tile": shape}, "tile") == ["tile[1]", "tile[2]", "tile[3]"]
    assert copy_names({"tile": shape}, "tile[2]") == ["tile[2]"]
    around = _rectangle(repeat={"count": 4, "angle": "90 deg", "center": ["0 m", "-1 m"]})
    last = _shape(Space.PLANE, **around).motions[-1]
    assert last.apply((0, 0)) == pytest.approx((1, -1, 0))  # three quarter turns
    one = _shape(Space.PLANE, **_rectangle(repeat={"count": 1, "step": ["0 m", "0 m"]}))
    assert list(placed({"tile": one})) == ["tile[1]"]


def test_a_boundary_names_one_copy() -> None:
    tile = _shape(Space.PLANE, **_rectangle(repeat={"count": 3, "step": ["5 m", "0 m"]}))
    grid = _shape(
        Space.PLANE,
        **_rectangle(
            repeat=[{"count": 2, "step": ["5 m", "0 m"]}, {"count": 3, "step": ["0 m", "5 m"]}]
        ),
    )
    plain = _shape(Space.PLANE, **_rectangle(move=["1 m", "0 m"]))
    shapes = {"tile": tile, "grid": grid, "plain": plain}
    where: Location = ("geometry", "source", "boundaries", "hot", 0)
    assert side_reference("tile.xmax", shapes, where) == ("tile", "xmax")
    assert side_reference("tile[2].xmax", shapes, where) == ("tile[2]", "xmax")
    assert side_reference("grid[2, 3].ymin", shapes, where) == ("grid[2,3]", "ymin")
    assert side_reference("plain.ymin", shapes, where) == ("plain", "ymin")
    for text, message in [
        ("tile[4].xmax", r"number in each repeat, here \[1 to 3\]"),
        ("tile[0].xmax", "number in each repeat"),
        ("tile[1,1].xmax", "number in each repeat"),
        ("tile[a].xmax", "number in each repeat"),
        ("tile[2.xmax", "number in each repeat"),
        ("grid[2].xmax", r"here \[1 to 2, 1 to 3\]"),
        ("plain[1].xmax", "is not repeated"),
        ("other[1].xmax", "unknown shape 'other'"),
        ("tile[2].outer", "has no side 'outer'"),
    ]:
        with pytest.raises(SimulationError, match=message) as caught:
            side_reference(text, shapes, where)
        assert caught.value.location == where, text


# ----------------------------------------------------------------------------- refusals

DISK = {"primitive": "disk", "radius": "1 m"}
BOX = {"primitive": "box", "size": ["1 m", "1 m", "1 m"]}
INTERVAL = {"primitive": "interval", "size": ["1 m"]}


@pytest.mark.parametrize(
    ("space", "fields", "message", "place"),
    [
        (Space.PLANE, _rectangle(rotate={"angle": "30"}), "dimension of 'rad'", "rotate.angle"),
        (Space.PLANE, _rectangle(rotate={"angle": "30 m"}), "'rad'", "rotate.angle"),
        (
            Space.PLANE,
            _rectangle(rotate={"angle": "30 deg", "axis": "z"}),
            "axis does not apply in 2d",
            "rotate.axis",
        ),
        (
            Space.PLANE,
            _rectangle(rotate={"angle": "30 deg", "center": ["1 m"]}),
            "center needs 2 value",
            "rotate.center",
        ),
        (
            Space.PLANE,
            _rectangle(rotate={"angle": "30 deg", "center": ["1 m", 2]}),
            "dimension of 'm'",
            "rotate.center.1",
        ),
        (Space.PLANE, _rectangle(move=["1 m"]), "move needs 2 value", "move"),
        (Space.PLANE, _rectangle(move=["1 m", "2 s"]), "dimension of 'm'", "move.1"),
        (Space.PLANE, _rectangle(mirror={"normal": "z"}), "no z axis in 2d", "mirror.normal"),
        (
            Space.PLANE,
            _rectangle(mirror={"normal": [0, 0]}),
            "must not be the zero vector",
            "mirror.normal",
        ),
        (
            Space.PLANE,
            _rectangle(mirror={"normal": [1, 0, 0]}),
            "needs 2 number",
            "mirror.normal",
        ),
        (
            Space.SOLID,
            {**BOX, "rotate": {"angle": "30 deg", "axis": [0, 0, 0]}},
            "must not be the zero vector",
            "rotate.axis",
        ),
        (
            Space.SOLID,
            {**BOX, "mirror": {"normal": "x", "point": ["1 m", "1 m"]}},
            "point needs 3 value",
            "mirror.point",
        ),
        (Space.LINE, {**INTERVAL, "rotate": {"angle": "30 deg"}}, "cannot be turned", "rotate"),
        (
            Space.LINE,
            {**INTERVAL, "repeat": {"count": 2, "angle": "30 deg"}},
            "cannot be turned in 1d; repeat it along a line",
            "repeat",
        ),
        (Space.LINE, {**INTERVAL, "mirror": {"normal": "y"}}, "no y axis in 1d", "mirror.normal"),
        (Space.PLANE, _rectangle(repeat={"count": 2}), "either step .* or angle", "repeat"),
        (
            Space.PLANE,
            _rectangle(repeat={"count": 2, "step": ["1 m", "0 m"], "angle": "5 deg"}),
            "either step .* or angle",
            "repeat",
        ),
        (
            Space.PLANE,
            _rectangle(repeat={"count": 2, "step": ["0 m", "0 m"]}),
            "step must not be zero",
            "repeat.step",
        ),
        (
            Space.PLANE,
            _rectangle(repeat={"count": 2, "angle": "0 deg"}),
            "angle must not be zero",
            "repeat.angle",
        ),
        (
            Space.PLANE,
            _rectangle(repeat={"count": 5, "angle": "90 deg"}),
            "5 copies 90 deg apart go round a full turn",
            "repeat",
        ),
        (
            Space.PLANE,
            _rectangle(repeat={"count": 2, "step": ["1 m", "0 m"], "center": ["0 m", "0 m"]}),
            "center does not apply to copies along a line",
            "repeat.center",
        ),
        (
            Space.PLANE,
            _rectangle(
                repeat=[{"count": 2, "step": ["1 m", "0 m"]}, {"count": 2, "step": ["1 m"]}]
            ),
            r"repeat\[1\].step needs 2 value",
            "repeat.1.step",
        ),
        # 2d_axisymmetric: the section must stay at r >= 0, and a half disk on the axis.
        (
            Space.AXISYMMETRIC,
            _rectangle(rotate={"angle": "90 deg"}),
            "must lie at r >= 0 .* after rotate it reaches r = -2 m",
            "rotate",
        ),
        (
            Space.AXISYMMETRIC,
            _rectangle(rotate={"angle": "90 deg"}, move=["1 m", "0 m"]),
            "after move it reaches r = -1 m",
            "move",
        ),
        (
            Space.AXISYMMETRIC,
            _rectangle(mirror={"normal": "x"}),
            "after mirror it reaches r = -4 m",
            "mirror",
        ),
        (
            Space.AXISYMMETRIC,
            _rectangle(move=["1 m", "0 m"], repeat={"count": 3, "step": ["-1 m", "0 m"]}),
            "copy 3 of geometry.source.shapes.s: .* after repeat it reaches r = -1 m",
            "repeat",
        ),
        (
            Space.AXISYMMETRIC,
            {**DISK, "center": ["3 m", "0 m"], "repeat": {"count": 2, "angle": "90 deg"}},
            "copy 2 .* reaches r = -1 m",
            "repeat",
        ),
        (
            Space.AXISYMMETRIC,
            {**DISK, "move": ["1 m", "0 m"]},
            "centred on the axis is its half at r >= 0",
            "move",
        ),
        (
            Space.AXISYMMETRIC,
            {**DISK, "rotate": {"angle": "180 deg"}},
            "centred on the axis",
            "rotate",
        ),
        (
            Space.AXISYMMETRIC,
            {**DISK, "repeat": {"count": 2, "step": ["2 m", "0 m"]}},
            "copy 2 .* centred on the axis",
            "repeat",
        ),
    ],
)
def test_a_wrong_transformation_is_refused_where_it_is(
    space: Space, fields: dict[str, Any], message: str, place: str
) -> None:
    with pytest.raises(SimulationError, match=message) as caught:
        _shape(space, **fields)
    keys = tuple(int(key) if key.isdigit() else key for key in place.split("."))
    assert caught.value.location == (*WHERE, *keys)


def test_the_axis_allows_what_keeps_the_section_valid() -> None:
    ball = _shape(
        Space.AXISYMMETRIC,
        **DISK,
        mirror={"normal": "y"},
        move=["0 m", "3 m"],
        repeat={"count": 2, "step": ["0 m", "2 m"]},
    )
    assert ball.half and len(ball.motions) == 2
    # A quarter turn about its far corner brings the plate back to r >= 0.
    plate = _rectangle(rotate={"angle": "90 deg", "center": ["0 m", "2 m"]})
    assert len(_shape(Space.AXISYMMETRIC, **plate).motions) == 1
    # Turned away and moved back: only the result counts.
    back = _rectangle(rotate={"angle": "180 deg"}, move=["4 m", "0 m"])
    assert len(_shape(Space.AXISYMMETRIC, **back).motions) == 1


@pytest.mark.parametrize(
    ("fields", "place"),
    [
        (_rectangle(repeat={"count": 0, "step": ["1 m", "0 m"]}), ("repeat", "count")),
        (_rectangle(repeat={"count": 2, "pitch": ["1 m", "0 m"]}), ("repeat", "pitch")),
        (_rectangle(rotate={"center": ["1 m", "0 m"]}), ("rotate", "angle")),
        (_rectangle(mirror={}), ("mirror", "normal")),
        (_rectangle(mirror={"normal": "w"}), ("mirror", "normal")),
        (_rectangle(move="1 m"), ("move",)),
    ],
)
def test_a_malformed_transformation_is_located(
    fields: dict[str, Any], place: tuple[str, ...]
) -> None:
    from pydantic import ValidationError

    from omphys.infrastructure.gmsh.csg import CsgSource

    source = {"shapes": {"s": fields}, "regions": {"body": "s"}}
    with pytest.raises(ValidationError) as caught:
        CsgSource.model_validate(source)
    assert malformed(caught.value, source).location == (*WHERE, *place)


# ----------------------------------------------------------------------------- schema


def test_the_schema_describes_the_transformations() -> None:
    schema = model_schema(modules=True)
    definitions = schema["$defs"]
    assert {"RotateSource", "MirrorSource", "RepeatSource"} <= set(definitions)
    shape = definitions["ShapeSource"]["properties"]
    for key in ("rotate", "mirror", "move", "repeat"):
        assert shape[key]["description"]
        assert set(shape[key]["x-omphys-primitives"].values()) == {"optional"}
        assert len(shape[key]["x-omphys-primitives"]) == 11
    assert definitions["RotateSource"]["required"] == ["angle"]
    assert definitions["MirrorSource"]["required"] == ["normal"]
    assert definitions["RepeatSource"]["required"] == ["count"]
    assert definitions["RepeatSource"]["properties"]["count"]["minimum"] == 1
    for name in ("RotateSource", "MirrorSource", "RepeatSource"):
        assert definitions[name]["additionalProperties"] is False
        assert definitions[name]["description"]
