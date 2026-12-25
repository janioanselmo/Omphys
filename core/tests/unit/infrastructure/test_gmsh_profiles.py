"""Shapes made from an outline: reading, names of the sides, errors (ADR 0066); no Gmsh needed."""

from __future__ import annotations

import math
from typing import Any

import pytest

from omphys.application.ports.documents import Location
from omphys.application.ports.simulation import SimulationError
from omphys.domain.geometry import Space
from omphys.infrastructure.gmsh.csg import (
    PRIMITIVES_KEY,
    ShapeSource,
    build_shape,
    placed,
    side_reference,
)
from omphys.infrastructure.gmsh.profiles import ProfileShape
from omphys.infrastructure.gmsh.sides import _Side
from omphys.interfaces.api import model_schema

WHERE: Location = ("geometry", "source", "shapes", "s")
SPACES = {
    "polygon": Space.PLANE,
    "profile": Space.PLANE,
    "extrude": Space.SOLID,
    "revolve": Space.SOLID,
}


def _m(*points: tuple[float, float]) -> list[list[str]]:
    return [[f"{x} m", f"{y} m"] for x, y in points]


L_SHAPE = _m((0, 0), (3, 0), (3, 1), (1, 1), (1, 2), (0, 2))
HALF_DISK = {
    "start": ["0 m", "-1 m"],
    "segments": [
        {"to": ["0 m", "1 m"], "through": ["1 m", "0 m"], "name": "skin"},
        {"to": ["0 m", "-1 m"]},
    ],
}


def _shape(kind: str, space: Space | None = None, **fields: Any) -> ProfileShape:
    spec = ShapeSource.model_validate({"primitive": kind, **fields})
    shape = build_shape(spec, space or SPACES[kind], WHERE)
    assert isinstance(shape, ProfileShape)
    return shape


def _error(kind: str, space: Space | None = None, **fields: Any) -> tuple[str, Location]:
    with pytest.raises(SimulationError) as caught:
        _shape(kind, space, **fields)
    location = caught.value.location
    assert location[: len(WHERE)] == WHERE
    return str(caught.value), location[len(WHERE) :]


# ----------------------------------------------------------------------------- sides


def test_the_names_of_the_sides() -> None:
    six = tuple(f"side{k}" for k in range(1, 7))
    assert _shape("polygon", points=L_SHAPE).sides == six
    assert _shape("extrude", points=L_SHAPE, height="1 m").sides == (*six, "start", "end")
    assert _shape("profile", **HALF_DISK).sides == ("skin", "side2")
    # The sixth side runs along the axis: once turned it is no face.
    assert _shape("revolve", points=L_SHAPE).sides == six[:5]
    part = _shape("revolve", points=L_SHAPE, angle="90 deg")
    assert part.sides == (*six[:5], "start", "end")
    assert _shape("revolve", points=L_SHAPE, angle="1 turn").full


ALL: dict[str, dict[str, Any]] = {
    "polygon": {"primitive": "polygon", "points": L_SHAPE},
    "profile": {"primitive": "profile", **HALF_DISK},
    "extrude": {"primitive": "extrude", "points": L_SHAPE, "height": "2 m"},
    "round beam": {"primitive": "extrude", "height": "2 m", **HALF_DISK},
    "ball": {"primitive": "revolve", **HALF_DISK},
    "vase": {"primitive": "revolve", "points": L_SHAPE},
    "wedge": {"primitive": "revolve", "points": L_SHAPE, "angle": "50 deg"},
    "most": {"primitive": "revolve", "points": L_SHAPE, "angle": "300 deg"},
}
MOVES: dict[str, dict[str, Any]] = {
    "in place": {},
    "moved": {
        "rotate": {"angle": "35 deg"},
        "mirror": {"normal": "x"},
        "repeat": {"count": 2, "angle": "100 deg"},
    },
}


@pytest.mark.parametrize("moves", MOVES)
@pytest.mark.parametrize("which", ALL)
def test_the_points_of_a_side_lie_on_it_and_in_its_box(which: str, moves: str) -> None:
    fields = {**ALL[which], **MOVES[moves]}
    kind = fields.pop("primitive")
    shape = _shape(kind, **fields)
    copies = placed({"s": shape})
    assert list(copies) == (["s"] if moves == "in place" else ["s[1]", "s[2]"])
    for copy in copies.values():
        for side in shape.sides:
            low, high = copy.side_box(side)
            for cluster in _Side(copy, side, shape.dimension - 1).clusters:
                inside = [p for p in cluster if copy.on_side(side, p, 1e-9)]
                assert inside, (side, cluster)  # the second of a cluster may be past the end
                for p in inside:
                    assert all(
                        a - 1e-9 <= x <= b + 1e-9 for a, x, b in zip(low, p, high, strict=True)
                    )
                others = [s for s in shape.sides if s != side and copy.on_side(s, p, 1e-9)]
                assert others == []


def test_a_point_off_a_side() -> None:
    beam = _shape("extrude", points=L_SHAPE, height="2 m")
    assert beam.on_side("side1", (1, 0, 1), 1e-9)
    assert not beam.on_side("side1", (1, 0, 2.1), 1e-9)
    assert not beam.on_side("side1", (3.1, 0, 1), 1e-9)
    assert beam.on_side("end", (0.5, 0.5, 2), 1e-9)
    assert not beam.on_side("end", (2, 1.5, 2), 1e-9)  # in the notch
    wedge = _shape("revolve", points=L_SHAPE, angle="90 deg")
    assert wedge.on_side("start", (0.5, 0, 1.5), 1e-9)
    assert wedge.on_side("end", (0, 0.5, 1.5), 1e-9)
    assert not wedge.on_side("end", (0, -0.5, 1.5), 1e-9)  # on the other side of the axis
    assert wedge.on_side("side2", (3 * math.cos(1), 3 * math.sin(1), 0.5), 1e-9)
    assert not wedge.on_side("side2", (3 * math.cos(-1), 3 * math.sin(-1), 0.5), 1e-9)


def test_which_sides_are_flat() -> None:
    beam = _shape("extrude", height="1 m", **HALF_DISK)
    assert [beam.is_flat(side) for side in beam.sides] == [False, True, True, True]
    points = _m((1, 0), (2, 0), (2, 1), (1, 1 + 1e-9))
    ring = _shape("revolve", points=points)
    assert [ring.is_flat(side) for side in ring.sides] == [True, False, None, False]


def test_a_reference_to_a_side() -> None:
    where: Location = ("geometry", "source", "boundaries", "b")
    shapes = {"vase": _shape("revolve", points=L_SHAPE), "eye": _shape("profile", **HALF_DISK)}
    assert side_reference("eye.skin", shapes, where) == ("eye", "skin")
    with pytest.raises(SimulationError, match=r"vase\.side6 is on the axis of the revolve"):
        side_reference("vase.side6", shapes, where)
    with pytest.raises(SimulationError, match="a revolve has no side 'end' here"):
        side_reference("vase.end", shapes, where)
    with pytest.raises(SimulationError, match="sides of eye: skin, side2"):
        side_reference("eye.side1", shapes, where)  # it has a name


# ----------------------------------------------------------------------------- errors


def _segments(*segments: dict[str, Any]) -> dict[str, Any]:
    return {"start": ["0 m", "0 m"], "segments": list(segments)}


def _to(x: float, y: float, **more: Any) -> dict[str, Any]:
    return {"to": [f"{x} m", f"{y} m"], **more}


@pytest.mark.parametrize(
    ("kind", "fields", "message", "place"),
    [
        ("polygon", {}, "takes points; missing points", ()),
        ("polygon", {"points": L_SHAPE, "height": "1 m"}, "height does not apply", ("height",)),
        (
            "polygon",
            {"points": [["0 m", "0 m"], ["1 m", "1 s"], ["2 m", "0 m"]]},
            "",
            ("points", 1, 1),
        ),
        (
            "polygon",
            {"points": _m((0, 0), (2, 2), (2, 0), (0, 2))},
            "side3): it crosses or touches another segment at (1, 1) m; the other is side1",
            ("points", 2),
        ),
        (
            "polygon",
            {"points": _m((0, 0), (2, 0), (2, 2), (0, 0))},
            "the last point repeats the first",
            ("points", 3),
        ),
        (
            "polygon",
            {"points": _m((0, 0), (2, 0), (2, 0), (0, 2))},
            "it has no length",
            ("points", 1),
        ),
        ("profile", {"start": ["0 m", "0 m"]}, "missing segments", ()),
        (
            "profile",
            _segments(_to(1, 0), _to(1, 1)),
            "does not close: it ends at (1, 1) m and starts at (0, 0) m",
            ("segments", 1, "to"),
        ),
        (
            "profile",
            _segments(_to(2, 0, through=["1 m", "0 m"]), _to(0, 0)),
            "on a line",
            ("segments", 0, "through"),
        ),
        ("profile", _segments(_to(2, 0), _to(0, 0)), "crosses or touches", ("segments", 1)),
        (
            "profile",
            _segments(_to(2, 0, name="a"), _to(2, 1, name="a"), _to(0, 0)),
            "segment 1 has this name already",
            ("segments", 1, "name"),
        ),
        (
            "profile",
            _segments(_to(2, 0, name="end"), _to(2, 1), _to(0, 0)),
            "flat sides of a solid",
            ("segments", 0, "name"),
        ),
        (
            "profile",
            _segments(_to(2, 0, name="side2"), _to(2, 1), _to(0, 0)),
            "by their place",
            ("segments", 0, "name"),
        ),
        (
            "profile",
            _segments(_to(2, 0, name="a.b"), _to(2, 1), _to(0, 0)),
            "no dots",
            ("segments", 0, "name"),
        ),
        ("extrude", {"height": "1 m"}, "takes an outline: points, or start and segments", ()),
        ("extrude", {"points": L_SHAPE}, "missing height", ()),
        (
            "extrude",
            {"points": L_SHAPE, "height": "0 m"},
            "must be a positive length",
            ("height",),
        ),
        (
            "extrude",
            {"points": L_SHAPE, "height": "1 m", "start": ["0 m", "0 m"]},
            "missing segments; points does not apply",
            (),
        ),
        (
            "revolve",
            {"points": _m((-1, 0), (1, 0), (1, 1))},
            "must not cross the axis",
            ("points", 0, 0),
        ),
        (
            "revolve",
            _segments(_to(1, 1), _to(0, 0, through=["-1 m", "1.1 m"])),
            "the arc crosses the axis",
            ("segments", 1),
        ),
        (
            "revolve",
            {"points": _m((0, 0), (1, -1), (1, 1))},
            "touches the axis of the revolve at one point",
            ("points", 0),
        ),
        (
            "revolve",
            {"points": L_SHAPE, "angle": "0 deg"},
            "above zero and at most a full turn",
            ("angle",),
        ),
        ("revolve", {"points": L_SHAPE, "angle": "361 deg"}, "at most a full turn", ("angle",)),
        ("revolve", {"points": L_SHAPE, "angle": "90"}, "", ("angle",)),
        ("revolve", {"points": L_SHAPE, "height": "1 m"}, "height does not apply", ("height",)),
    ],
)
def test_what_is_refused_and_where(
    kind: str, fields: dict[str, Any], message: str, place: Location
) -> None:
    text, location = _error(kind, **fields)
    assert message in text
    assert location == place


def test_a_section_stays_at_positive_radius() -> None:
    crossing = _m((-1, 0), (1, 0), (1, 1))
    text, place = _error("polygon", Space.AXISYMMETRIC, points=crossing)
    assert "must lie at r >= 0" in text and place == ("points", 0)
    inside = _m((0, 0), (1, 0), (1, 1))
    assert _shape("polygon", Space.AXISYMMETRIC, points=inside).sides[2] == "side3"
    text, place = _error("polygon", Space.AXISYMMETRIC, points=inside, move=["-1 m", "0 m"])
    assert "after move it reaches r = -1 m" in text and place == ("move",)
    # The arc bulges past its ends: the lowest radius is on it, wherever it is turned.
    ball = {**HALF_DISK, "rotate": {"angle": "90 deg", "center": ["0 m", "0 m"]}}
    text, place = _error("profile", Space.AXISYMMETRIC, **ball)
    assert "after rotate it reaches r = -1 m" in text and place == ("rotate",)
    turned = {**HALF_DISK, "rotate": {"angle": "180 deg"}, "move": ["1 m", "0 m"]}
    assert _shape("profile", Space.AXISYMMETRIC, **turned).motions


def test_an_outline_fits_its_space() -> None:
    text, place = _error("polygon", Space.SOLID, points=L_SHAPE)
    assert "a polygon is 2d and does not fit space 3d" in text and place == ("primitive",)
    text, place = _error("extrude", Space.PLANE, points=L_SHAPE, height="1 m")
    assert "an extrude is 3d and does not fit space 2d" in text and place == ("primitive",)


def test_the_schema_says_which_shapes_take_each_field() -> None:
    properties = model_schema(modules=True)["$defs"]["ShapeSource"]["properties"]
    assert properties["points"][PRIMITIVES_KEY] == {
        "polygon": "required",
        "extrude": "optional",
        "revolve": "optional",
    }
    assert properties["segments"][PRIMITIVES_KEY]["profile"] == "required"
    assert properties["height"][PRIMITIVES_KEY]["extrude"] == "required"
    assert properties["angle"][PRIMITIVES_KEY] == {"revolve": "optional"}
    assert properties["repeat"][PRIMITIVES_KEY]["revolve"] == "optional"
