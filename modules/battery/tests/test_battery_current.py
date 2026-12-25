"""The current of a cell in time (ADR 0065): values, pieces between the points of a table."""

from __future__ import annotations

from omphys.domain.expressions import Interpolation, Table
from omphys.domain.shared import Quantity
from omphys_battery.domain import Current, Piece


def _table(interpolation: Interpolation = Interpolation.LINEAR) -> Current:
    points = ((10.0, 0.0), (20.0, 4.0), (50.0, -2.0))
    times, values = zip(*points, strict=True)
    return Current(
        Table(
            "time",
            tuple(Quantity.of(t, "s") for t in times),
            tuple(Quantity.of(i, "A") for i in values),
            interpolation,
        )
    )


def test_a_constant_is_one_piece() -> None:
    current = Current.constant(5.0)
    assert current.at(1e9) == 5.0
    assert current.pieces(3.0, 7.0) == (Piece(3.0, 7.0, 5.0, 5.0),)
    assert current.covers(0.0, 1e9)


def test_a_line_bends_at_every_point_and_holds_its_ends() -> None:
    current = _table()
    assert [current.at(t) for t in (0.0, 10.0, 15.0, 20.0, 35.0, 50.0, 60.0)] == [
        0.0, 0.0, 2.0, 4.0, 1.0, -2.0, -2.0,
    ]  # fmt: skip
    assert current.pieces(0.0, 60.0) == (
        Piece(0.0, 10.0, 0.0, 0.0),
        Piece(10.0, 20.0, 0.0, 4.0),
        Piece(20.0, 50.0, 4.0, -2.0),
        Piece(50.0, 60.0, -2.0, -2.0),
    )
    assert current.pieces(22.5, 27.5) == (Piece(22.5, 27.5, 3.5, 2.5),)


def test_a_stepwise_current_is_seen_from_inside_the_piece() -> None:
    current = _table(Interpolation.PREVIOUS)
    assert current.at(20.0) == 4.0
    pieces = current.pieces(10.0, 50.0)
    assert pieces == (Piece(10.0, 20.0, 0.0, 0.0), Piece(20.0, 50.0, 4.0, 4.0))


def test_a_point_at_an_end_of_the_interval_to_round_off_makes_no_piece() -> None:
    assert len(_table().pieces(10.0 - 1e-12, 20.0 + 1e-12)) == 1


def test_whether_the_table_covers_an_interval() -> None:
    current = _table()
    assert current.covers(10.0, 50.0)
    assert not current.covers(0.0, 50.0)
    assert not current.covers(10.0, 51.0)
