"""Outlines of lines and arcs (ADR 0066, stage 3)."""

from __future__ import annotations

import math

import pytest

from omphys.domain.geometry import Contour, ContourError, Segment

L_SHAPE = [(0.0, 0.0), (3.0, 0.0), (3.0, 1.0), (1.0, 1.0), (1.0, 2.0), (0.0, 2.0)]


def _slot() -> Contour:
    """Two lines and two half circles of radius 1: 4 m between the centres."""
    return Contour(
        (
            Segment((0.0, -1.0), (4.0, -1.0)),
            Segment.arc((4.0, -1.0), (5.0, 0.0), (4.0, 1.0)),
            Segment((4.0, 1.0), (0.0, 1.0)),
            Segment.arc((0.0, 1.0), (-1.0, 0.0), (0.0, -1.0)),
        )
    )


@pytest.mark.parametrize(
    ("through", "sweep"),
    [((1.0, 1.0), -math.pi), ((1.0, -1.0), math.pi)],
)
def test_an_arc_goes_through_its_point(through: tuple[float, float], sweep: float) -> None:
    arc = Segment.arc((0.0, 0.0), through, (2.0, 0.0))
    assert arc.center == pytest.approx((1, 0), abs=1e-12)
    assert arc.radius == pytest.approx(1) and arc.sweep == pytest.approx(sweep)
    assert arc.point(0.5) == pytest.approx(through)
    assert arc.point(1.0) == pytest.approx((2, 0), abs=1e-12)
    assert arc.length == pytest.approx(math.pi)


def test_an_arc_of_more_than_half_a_turn() -> None:
    """Three quarters of the unit circle, from (1, 0) through (-1, 0) to (0, -1)."""
    arc = Segment.arc((1.0, 0.0), (-1.0, 0.0), (0.0, -1.0))
    assert arc.sweep == pytest.approx(1.5 * math.pi)
    assert arc.box() == (pytest.approx((-1, -1)), pytest.approx((1, 1)))
    assert arc.distance((0.0, 3.0)) == pytest.approx(2)
    assert arc.distance((1.0, -1.0)) == pytest.approx(1)  # the ends: the arc is not there
    assert arc.distance((0.0, 0.0)) == pytest.approx(1)


def test_an_arc_needs_three_points_off_a_line() -> None:
    with pytest.raises(ContourError, match="on a line"):
        Segment.arc((0.0, 0.0), (1.0, 0.0), (2.0, 0.0))
    with pytest.raises(ContourError, match="different points"):
        Segment.arc((0.0, 0.0), (1.0, 1.0), (0.0, 0.0))


def test_area_and_box() -> None:
    shape = Contour.polygon(L_SHAPE)
    assert shape.signed_area == pytest.approx(4)
    assert Contour.polygon(L_SHAPE[::-1]).signed_area == pytest.approx(-4)
    assert shape.box() == ((0, 0), (3, 2))
    slot = _slot()
    assert slot.signed_area == pytest.approx(8 + math.pi)
    assert slot.box() == (pytest.approx((-1, -1)), pytest.approx((5, 1)))
    assert slot.mirrored(0).signed_area == pytest.approx(-(8 + math.pi))
    assert slot.mirrored(1).box() == (pytest.approx((-1, -1)), pytest.approx((5, 1)))


def test_what_is_inside() -> None:
    slot = _slot()
    for x, y, inside in [
        (2, 0, True),
        (4, 0, True),  # on the chord of an arc
        (0, 0.5, True),
        (4.9, 0, True),
        (-0.9, 0.1, True),
        (4.9, 0.9, False),
        (5.1, 0, False),
        (2, 1.1, False),
    ]:
        assert slot.contains((x, y)) is inside, (x, y)
    # A bite: the arc takes away what is between it and its chord.
    bitten = Contour(
        (
            Segment((0.0, 0.0), (4.0, 0.0)),
            Segment((4.0, 0.0), (4.0, 2.0)),
            Segment((4.0, 2.0), (3.0, 2.0)),
            Segment.arc((3.0, 2.0), (2.0, 1.0), (1.0, 2.0)),
            Segment((1.0, 2.0), (0.0, 2.0)),
            Segment((0.0, 2.0), (0.0, 0.0)),
        )
    )
    assert bitten.signed_area == pytest.approx(8 - math.pi / 2)
    assert not bitten.contains((2.0, 1.5)) and bitten.contains((2.0, 0.9))
    assert not bitten.contains((2.0, 1.02)) and bitten.contains((2.0, 1.02), tol=0.05)


def test_inner_points_are_inside_with_notches_and_all() -> None:
    """A U: at half its height, the middle of the box is outside."""
    u = Contour.polygon([(0, 0), (3, 0), (3, 2), (2, 2), (2, 1), (1, 1), (1, 2), (0, 2)])
    for i in range(11):
        for j in range(11):
            assert u.contains(u.inner_point(i / 10, j / 10), tol=1e-9)
    assert u.inner_point(0.25, 0.75) == pytest.approx((0.5, 1.5))
    assert u.inner_point(0.75, 0.75) == pytest.approx((2.5, 1.5))


@pytest.mark.parametrize(
    ("points", "segment", "other"),
    [
        ([(0, 0), (2, 2), (2, 0), (0, 2)], 2, 0),  # a bow tie
        ([(0, 0), (4, 0), (2, 0), (2, 2)], 1, 0),  # runs back over itself
        ([(0, 0), (4, 0), (4, 2), (2, 0), (0, 2)], 2, 0),  # a corner on another side
        ([(0, 0), (1, 1), (2, 0), (2, 2), (1, 1), (0, 2)], 3, 0),  # a corner twice
        ([(0, 0), (1, 0), (2, 0)], 2, 0),  # all on a line
    ],
)
def test_an_outline_that_meets_itself(
    points: list[tuple[float, float]], segment: int, other: int
) -> None:
    with pytest.raises(ContourError, match="crosses or touches") as caught:
        Contour.polygon(points)
    assert (caught.value.segment, caught.value.other) == (segment, other)


def test_arcs_that_meet_other_segments() -> None:
    line = Segment((0.0, 0.0), (4.0, 0.0))
    side = Segment((4.0, 0.0), (4.0, 2.0))
    with pytest.raises(ContourError, match=r"at \(2, 0\) m"):  # it touches the bottom
        Contour((line, side, Segment.arc((4.0, 2.0), (2.0, 0.0), (0.0, 2.0)),
                 Segment((0.0, 2.0), (0.0, 0.0))))  # fmt: skip
    there = Segment.arc((0.0, 0.0), (1.0, 1.0), (2.0, 0.0))
    back = Segment.arc((2.0, 0.0), (1.0, 1.0), (0.0, 0.0))
    with pytest.raises(ContourError, match="crosses or touches"):  # the same arc twice
        Contour((there, back))
    first = Segment.arc((0.0, 0.0), (2.0, 2.0), (4.0, 0.0))
    second = Segment.arc((4.0, 0.0), (5.0, 1.0), (3.0, 2.5))
    with pytest.raises(ContourError) as caught:  # two circles that cross
        Contour((first, second, Segment((3.0, 2.5), (0.0, 0.0))))
    assert (caught.value.segment, caught.value.other) in {(2, 0), (1, 0)}


def test_tangent_and_aligned_neighbours_are_fine() -> None:
    """A line that runs into an arc, a point in the middle of a side, a circle of two arcs."""
    assert _slot().signed_area > 0
    assert Contour.polygon([(0, 0), (1, 0), (3, 0), (3, 1)]).signed_area == pytest.approx(1.5)
    circle = Contour(
        (
            Segment.arc((1.0, 0.0), (0.0, 1.0), (-1.0, 0.0)),
            Segment.arc((-1.0, 0.0), (0.0, -1.0), (1.0, 0.0)),
        )
    )
    assert circle.signed_area == pytest.approx(math.pi)


@pytest.mark.parametrize("scale", [1e-3, 1.0, 1e3])
@pytest.mark.parametrize("turn", [0.0, 0.3, 1.0, 2.0])
def test_a_rounded_corner_at_any_size_and_angle(scale: float, turn: float) -> None:
    """The arc is tangent to both lines, up to rounding: it does not cross them."""
    c, s = math.cos(turn), math.sin(turn)

    def at(x: float, y: float) -> tuple[float, float]:
        return (scale * (c * x - s * y), scale * (s * x + c * y))

    h = 1 - math.sqrt(0.5)
    rounded = Contour(
        (
            Segment(at(0, 0), at(4, 0)),
            Segment.arc(at(4, 0), at(5 - h, h), at(5, 1)),
            Segment(at(5, 1), at(5, 3)),
            Segment(at(5, 3), at(0, 3)),
            Segment(at(0, 3), at(0, 0)),
        )
    )
    assert rounded.signed_area == pytest.approx(scale**2 * (15 - (1 - math.pi / 4)))


def test_an_open_chain_and_a_segment_without_length() -> None:
    a, b, c = (0.0, 0.0), (1.0, 0.0), (1.0, 1.0)
    with pytest.raises(ContourError, match="does not start where"):
        Contour((Segment(a, b), Segment(b, c)))
    with pytest.raises(ContourError, match="no length") as caught:
        Contour.polygon([a, b, b, c])
    assert caught.value.segment == 1
    with pytest.raises(ContourError, match="at least two"):
        Contour((Segment(a, b),))
