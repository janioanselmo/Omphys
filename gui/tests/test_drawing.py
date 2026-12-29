"""An outline drawn point by point: snapping, typing, what is refused and what is written."""

from __future__ import annotations

import math

import pytest

from omphys_gui.model import drawing
from omphys_gui.model.builder import REGIONS, SHAPES
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.drawing import (
    Drawing,
    DrawingError,
    Paper,
    Snap,
    ground_of,
    read_typed,
    snap,
    stepped,
)
from omphys_gui.model.geometry import Preview

CM = 0.01
PAPER = Paper(800, 600, (0.0, 0.0), 0.0005)  # 40 cm wide; a grid line at each cm
ELL = ("0, 0", "6, 0", "6, 1", "1, 1", "1, 4", "0, 4")


def _drawn(*texts: str, primitive: str = "polygon", turned: bool = False) -> Drawing:
    made = Drawing(primitive, "cm", turned=turned)
    for text in texts:
        made.put(text)
    return made


def _point_to(made: Drawing, x: float, y: float, *, on_corner: bool = False) -> None:
    made.pointer = Snap((x * CM, y * CM), on_corner=on_corner)


# ---------------------------------------------------------------------- the paper
def test_a_pixel_and_its_point_are_the_same_place_after_a_zoom_and_a_move() -> None:
    assert PAPER.at(400, 300) == (0.0, 0.0)
    assert PAPER.at(500, 200) == pytest.approx((0.05, 0.05))
    under = PAPER.at(650, 100)
    closer = PAPER.zoomed(2, 650, 100)
    assert closer.per_pixel == PAPER.per_pixel / 2
    assert closer.at(650, 100) == pytest.approx(under)
    assert closer.moved(30, -20).at(680, 80) == pytest.approx(under)
    assert closer.pixel(under) == pytest.approx((650, 100))


def test_the_grid_is_finer_when_the_paper_is_closer_and_never_too_dense() -> None:
    assert PAPER.step("cm") == 1
    assert PAPER.step("mm") == 10
    assert PAPER.zoomed(4, 0, 0).step("cm") == 0.2
    for zoom in (1e-9, 0.3, 1.7, 55, 1e9):
        paper = PAPER.zoomed(zoom, 0, 0)
        assert paper.step("cm") * CM / paper.per_pixel >= drawing.GRID_PX * (1 - 1e-9)
        assert paper.step("cm") * CM > drawing.SAME  # two lines are never one point


def test_the_paper_shows_what_is_there_with_room_about_it() -> None:
    paper = Paper.around([(1.0, 2.0), (3.0, 2.5)], 800, 600)
    assert paper.centre == (2.0, 2.25)
    assert paper.shows((1.0, 2.0), 100) and paper.shows((3.0, 2.5), 100)
    assert not paper.shows((5.0, 2.0))
    assert math.isfinite(Paper.around([(1.0, 1.0)], 800, 600).per_pixel)


# ---------------------------------------------------------------------- snapping
def test_the_pointer_goes_to_the_grid() -> None:
    x, y = PAPER.pixel((0.032, 0.0194))
    found = snap(PAPER, x, y, "cm")
    assert found == Snap((0.03, 0.02))


def test_a_corner_that_exists_takes_the_pointer_before_the_grid() -> None:
    corner = (0.0333, 0.0277)
    x, y = PAPER.pixel(corner)
    assert snap(PAPER, x + 6, y - 6, "cm", corners=[corner]) == Snap(corner, on_corner=True)
    assert snap(PAPER, x + 12, y - 8, "cm", corners=[corner]).point != corner


def test_the_first_point_takes_the_pointer_once_it_can_close() -> None:
    points = [(0.0033, 0.0), (0.05, 0.0), (0.05, 0.05)]
    x, y = PAPER.pixel(points[0])
    assert snap(PAPER, x + 7, y + 7, "cm", points) == Snap(points[0], on_corner=True)
    assert not snap(PAPER, x + 7, y + 7, "cm", points[:2]).on_corner


def test_in_line_with_the_last_point_the_line_is_exactly_horizontal_or_vertical() -> None:
    last = (0.0123, 0.0077)
    x, y = PAPER.pixel(last)
    across = snap(PAPER, x + 100, y + 5, "cm", [last])
    assert across.point[1] == last[1] and across.guides == (last,)
    up = snap(PAPER, x - 5, y - 100, "cm", [last])
    assert up.point[0] == last[0]
    both = snap(PAPER, x + 97, y - 3, "cm", [last], [(last[0] + 0.0491, 0.5)])
    assert both.point == (last[0] + 0.0491, last[1])


def test_nothing_goes_beyond_the_axis() -> None:
    x, y = PAPER.pixel((-0.04, 0.03))
    assert snap(PAPER, x, y, "cm", turned=True).point == (0.0, 0.03)
    assert snap(PAPER, x, y, "cm").point == (-0.04, 0.03)
    assert snap(PAPER, x, y, "cm", corners=[(-0.04, 0.03)], turned=True).point == (0.0, 0.03)


def test_the_arrows_go_from_line_to_line_of_the_grid() -> None:
    assert stepped((0.0123, 0.0077), (1, 0), PAPER, "cm") == (0.02, 0.0077)
    assert stepped((0.02, 0.01), (0, -5), PAPER, "cm") == (0.02, -0.04)
    assert stepped((0.0, 0.01), (-1, 0), PAPER, "cm", turned=True) == (0.0, 0.01)


# ---------------------------------------------------------------------- typing
@pytest.mark.parametrize(
    ("text", "length"),
    [
        ("6", 0.06),
        ("2.5", 0.025),
        ("2,5", 0.025),
        (" 25 mm ", 0.025),
        ("25mm", 0.025),
        ("2,5 mm", 0.0025),
        ("1e1", 0.1),
        ("1 in", 0.0254),
    ],
)
def test_one_value_is_a_length(text: str, length: float) -> None:
    assert read_typed(text, "cm").length == pytest.approx(length, rel=1e-12)


@pytest.mark.parametrize(
    ("text", "point"),
    [
        ("6, 1", (0.06, 0.01)),
        ("6 1", (0.06, 0.01)),
        ("6; 1", (0.06, 0.01)),
        ("-6, 1.5", (-0.06, 0.015)),
        ("2,5, 1,5", (0.025, 0.015)),
        ("2,5 1,5", (0.025, 0.015)),
        ("1.5,2.5", (0.015, 0.025)),
        ("6 mm, 1 cm", (0.006, 0.01)),
        ("6, 1 mm", (0.006, 0.001)),
        ("6 1 mm", (0.006, 0.001)),
        ("0, 0", (0.0, 0.0)),
    ],
)
def test_two_values_are_a_place(text: str, point: tuple[float, float]) -> None:
    assert read_typed(text, "cm").point == pytest.approx(point, rel=1e-12)


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("1,500", "two ways"),
        ("0,5,1,5", "two ways"),
        ("$L", "not a length"),
        ("3 s", "not a length"),
        ("1e999", "not a length"),
        ("abc, 2", "not a length"),
        ("1, 2, 3", "one length"),
        ("0", "more than zero"),
        ("-3", "more than zero"),
    ],
)
def test_what_is_neither_is_refused_with_the_reason(text: str, words: str) -> None:
    with pytest.raises(DrawingError, match=words):
        read_typed(text, "cm")


def test_a_length_goes_the_way_of_the_pointer_in_steps_of_15_degrees() -> None:
    made = _drawn("0, 0")
    _point_to(made, 5, 0.4)  # about 5 degrees
    made.put("6")
    assert made.points[-1] == (0.06, 0.0)
    _point_to(made, 6.1, 3)
    made.put("1")
    assert made.points[-1] == (0.06, 0.01)
    _point_to(made, 5, 2)
    made.put("2")
    side = 2 * CM * math.sqrt(0.5)
    assert made.points[-1] == pytest.approx((0.06 - side, 0.01 + side))
    _point_to(made, 0.5, 1.7, on_corner=True)  # a corner that exists: straight to it
    start = made.points[-1]
    target = made.target("1")
    assert target is not None
    way = math.atan2(1.7 * CM - start[1], 0.5 * CM - start[0])
    assert target.point == pytest.approx(
        (start[0] + CM * math.cos(way), start[1] + CM * math.sin(way))
    )


def test_a_length_needs_a_start_and_a_way() -> None:
    made = Drawing("polygon")
    with pytest.raises(DrawingError, match="0, 0"):
        made.put("6")
    made.put("0, 0")
    with pytest.raises(DrawingError, match="way"):
        made.put("6")
    with pytest.raises(DrawingError, match="place"):
        made.put()


# ---------------------------------------------------------------------- what is refused
def test_a_line_that_crosses_names_the_side_and_is_not_put() -> None:
    made = _drawn("0, 0", "4, 0", "4, 4", "2, 4")
    _point_to(made, 2, -1)
    target = made.target()
    assert target is not None and target.side == 0
    with pytest.raises(DrawingError, match="side 1"):
        made.put()
    with pytest.raises(DrawingError, match="side 1"):
        made.put("2, 0")  # it touches
    with pytest.raises(DrawingError, match="side 1"):
        made.put("0.00002, 0")  # not quite the first point
    assert len(made.points) == 4


def test_a_line_back_over_the_last_one_and_the_same_point_are_refused() -> None:
    made = _drawn("0, 0", "4, 0")
    for back in ("2, 0", "-1, 0", "0, 0"):
        with pytest.raises(DrawingError, match="back over side 1"):
            made.put(back)
    with pytest.raises(DrawingError, match="already"):
        made.put("4, 0")
    made.put("6, 0")  # straight on is another corner
    assert len(made.points) == 3


def test_the_line_that_closes_is_checked_too() -> None:
    made = _drawn("0, 0", "4, 0", "4, 4", "6, 4", "6, 1")
    with pytest.raises(DrawingError, match="cross or touch side 2"):
        made.close()
    assert not made.closed and len(made.points) == 5
    made.back()
    made.put("6, 5")
    made.put("0, 5")
    made.close()
    assert made.closed


@pytest.mark.parametrize(
    ("points", "words"),
    [
        ((), "three points"),
        (("0, 0", "1, 0"), "three points"),
        (("0, 0", "1, 0", "3, 0"), "no area"),
    ],
)
def test_an_outline_with_no_inside_is_not_closed(points: tuple[str, ...], words: str) -> None:
    with pytest.raises(DrawingError, match=words):
        _drawn(*points).close()


def test_a_closing_line_that_touches_a_side_is_refused() -> None:
    made = _drawn("0, 0", "4, 0", "4, 2", "6, 2", "6, 0")
    with pytest.raises(DrawingError, match="side 2"):  # it touches the end of side 1
        made.close()


def test_a_place_beyond_the_axis_is_refused_when_typed() -> None:
    made = Drawing("polygon", turned=True)
    with pytest.raises(DrawingError, match="axis"):
        made.put("-1, 0")
    made.put("0, 0")
    assert made.axes == ("r", "z")


def test_a_turned_outline_that_meets_the_axis_at_one_point_says_so() -> None:
    made = _drawn("0, 0", "3, 1", "3, 3", primitive="revolve", turned=True)
    with pytest.raises(DrawingError, match="axis"):
        made.close()


# ---------------------------------------------------------------------- the shape
def test_an_ell_drawn_has_its_corners_and_its_area() -> None:
    made = _drawn(*ELL)
    assert not made.closed
    assert made.put("0, 0")  # the first point again closes
    assert made.closed and len(made.points) == 6
    assert made.area == pytest.approx(9 * CM**2, rel=1e-12)
    assert made.shape()["points"][1] == ["6 cm", "0 cm"]


def test_the_last_length_typed_closes_it_too() -> None:
    made = _drawn("0, 0", "3, 0", "3, 0.3", "0, 0.3")
    _point_to(made, 0, 0)
    assert made.put("0.3")


def test_a_point_is_taken_back_until_none_is_left() -> None:
    made = _drawn("0, 0", "1, 0")
    assert made.back() and made.back() and not made.back()
    assert made.points == []


def test_the_shape_goes_to_the_model_as_the_others_do() -> None:
    document = ModelDocument("# mine\ngeometry:\n  space: 2d\n")
    made = _drawn(*ELL)
    made.close()
    path = drawing.write(document, made)
    assert path == (*SHAPES, "polygon")
    assert document.value(path) == made.shape()
    assert document.value(REGIONS) == {"polygon": "polygon"}
    assert "- [6 cm, 1 cm]" in document.text and "# mine" in document.text
    assert drawing.write(document, made) == (*SHAPES, "polygon_2")
    assert document.value(REGIONS) == {"polygon": "polygon"}


def test_a_solid_keeps_its_starting_height() -> None:
    document = ModelDocument("geometry: {space: 3d}\n")
    made = _drawn(*ELL, primitive="extrude")
    made.close()
    path = drawing.write(document, made)
    assert document.value((*path, "height")) and len(document.value((*path, "points"))) == 6


def test_no_rounding_is_left_in_what_is_written() -> None:
    made = Drawing("polygon", "mm")
    made.points = [(0.1 + 0.2, -1e-19), (0.0007, 1 / 3)]
    assert made.shape()["points"] == [["300 mm", "0 mm"], ["0.7 mm", "333.3333333 mm"]]


@pytest.mark.parametrize(
    ("space", "found"),
    [
        ("1d", ()),
        ("2d", ("polygon",)),
        ("2d_axisymmetric", ("polygon",)),
        ("3d", ("extrude", "revolve")),
        (None, ("polygon",)),
    ],
)
def test_what_can_be_drawn_in_each_space(space: str | None, found: tuple[str, ...]) -> None:
    assert drawing.kinds(space) == found


def test_the_unit_is_that_of_the_geometry() -> None:
    assert drawing.unit_of(ModelDocument()) == "cm"
    text = "geometry: {space: 2d, source: {primitive: rectangle, size: [20 mm, 1 cm]}}\n"
    assert drawing.unit_of(ModelDocument(text)) == "mm"


# ---------------------------------------------------------------------- what is there already
def _square() -> Preview:
    """A unit square in two triangles, with the four edges around it."""
    return Preview(
        dimension=2,
        points=((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)),
        cells=((0, 1, 2), (0, 2, 3), (0, 1), (1, 2), (2, 3), (3, 0)),
        cell_dimension=(2, 2, 1, 1, 1, 1),
        entity=(1, 1, 1, 2, 3, 4),
        region=(7, 7, 0, 0, 0, 0),
        boundary=(0,) * 6,
        interface=(0,) * 6,
        region_tags={"plate": 7},
    )


def test_the_ground_has_the_edges_and_corners_and_not_the_mesh() -> None:
    ground = ground_of(_square())
    assert len(ground.lines) == 4  # the diagonal is of the mesh
    assert ground.corners == ((0, 0), (0, 1), (1, 0), (1, 1))
    assert [place for place, _ in ground.areas] == [0, 0]
    assert ground_of(None) == ground_of(_square(), hidden=[0, 1])


def test_the_ground_of_a_circle_has_no_corners() -> None:
    count = 16
    rim = [
        (math.cos(2 * math.pi * k / count), math.sin(2 * math.pi * k / count), 0.0)
        for k in range(count)
    ]
    ground = ground_of(
        Preview(
            dimension=2,
            points=(*rim, (0.0, 0.0, 0.0)),
            cells=tuple((k, (k + 1) % count, count) for k in range(count)),
            cell_dimension=(2,) * count,
            entity=(1,) * count,
            region=(0,) * count,
            boundary=(0,) * count,
            interface=(0,) * count,
        )
    )
    assert len(ground.lines) == count and ground.corners == ()


def test_a_solid_is_seen_from_above() -> None:
    square = _square()
    top = tuple((x, y, 2.0) for x, y, _ in square.points)
    solid = Preview(
        dimension=3,
        points=(*square.points, *top),
        cells=((0, 1, 2), (0, 2, 3), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4)),
        cell_dimension=(2,) * 6,
        entity=(1, 1, 2, 2, 3, 3),
        region=(7,) * 6,
        boundary=(0,) * 6,
        interface=(0,) * 6,
        region_tags={"plate": 7},
    )
    ground = ground_of(solid)
    assert ground.lines == ground_of(square).lines and ground.areas == ()
    assert ground.corners == ground_of(square).corners
