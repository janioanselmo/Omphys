"""The outline of a shape as it is edited: what can be drawn, and what is wrong (ADR 0066)."""

from __future__ import annotations

import math
from typing import Any

import pytest

from omphys.interfaces.outlines import ARC_STEPS, outline

SQUARE = [["0 cm", "0 cm"], ["$w", "0 cm"], ["$w", "$(w/2)"], ["0 cm", "$(w/2)"]]


def test_points_with_parameters() -> None:
    found = outline({"primitive": "polygon", "points": SQUARE}, {"w": "4 cm"})
    assert found.problem == "" and found.closed and found.at is None
    assert found.area == pytest.approx(8e-4, rel=1e-12)
    assert [segment.name for segment in found.segments] == ["side1", "side2", "side3", "side4"]
    assert found.segments[1].points == (pytest.approx((0.04, 0)), pytest.approx((0.04, 0.02)))
    assert found.segments[3].points[1] == pytest.approx((0, 0))


def test_arcs_and_names() -> None:
    half_disk = {
        "primitive": "extrude",
        "start": ["-1 cm", "0 cm"],
        "segments": [
            {"to": ["1 cm", "0 cm"], "name": "flat"},
            {"to": ["-1 cm", "0 cm"], "through": ["0 cm", "1 cm"]},
        ],
    }
    found = outline(half_disk)
    assert found.problem == ""
    assert found.area == pytest.approx(math.pi / 2 * 1e-4, rel=1e-12)
    flat, arc = found.segments
    assert (flat.name, arc.name) == ("flat", "side2")
    assert len(arc.points) == ARC_STEPS + 1
    assert all(math.hypot(*point) == pytest.approx(0.01, rel=1e-9) for point in arc.points)


@pytest.mark.parametrize(
    ("shape", "at", "words", "drawn"),
    [
        (
            {"points": [["0 m", "0 m"], ["1 m", "1 m"], ["1 m", "0 m"], ["0 m", "1 m"]]},
            2,
            "cross",
            4,
        ),
        ({"points": [["0 m", "0 m"], ["1 m", "0 m"], ["0 kg", "1 m"]]}, 2, "", 1),
        ({"points": [["0 m", "0 m"], ["$gone", "0 m"], ["0 m", "1 m"]]}, 1, "gone", 1),
        ({"points": [["0 m", "0 m"], ["1 m", "0 m"]]}, None, "three points", 2),
        ({"start": ["0 m", "0 m"], "segments": [{"to": ["1 m", "0 m"]}]}, 0, "does not close", 1),
        ({"start": ["0 m", "0 m"]}, None, "no points yet", 0),
        ({}, None, "no points yet", 0),
        ({"points": [["0 m"], "x", 3]}, None, "", 0),
    ],
)
def test_what_is_wrong_and_what_can_still_be_drawn(
    shape: dict[str, Any], at: int | None, words: str, drawn: int
) -> None:
    found = outline({"primitive": "polygon", **shape})
    assert found.problem and words in found.problem
    assert found.at == at
    assert found.area is None
    assert sum(bool(segment.points) for segment in found.segments) == drawn


def test_a_revolve_may_not_cross_its_axis() -> None:
    points = [["-1 cm", "0 cm"], ["1 cm", "0 cm"], ["1 cm", "1 cm"]]
    assert outline({"primitive": "polygon", "points": points}).problem == ""
    turned = outline({"primitive": "revolve", "points": points})
    assert "axis" in turned.problem and turned.at == 0


def test_an_outline_that_ends_elsewhere_is_open() -> None:
    shape = {"primitive": "profile", "start": ["0 m", "0 m"]}
    ends = [["1 m", "0 m"], ["1 m", "1 m"]]
    segments = [{"to": end} for end in ends]
    assert not outline({**shape, "segments": segments}).closed
    assert outline({**shape, "segments": [*segments, {"to": ["0 cm", "0 mm"]}]}).closed
