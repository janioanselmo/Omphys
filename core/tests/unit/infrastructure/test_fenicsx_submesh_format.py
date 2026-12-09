"""Areas of a physics on part of the regions, as ``omphys run`` writes them (ADR 0025)."""

import pytest

from omphys.infrastructure.fenicsx.submesh import FACE_COUNT_UNIT, format_area


@pytest.mark.parametrize(
    ("value", "unit", "text"),
    [
        (0.25, "m^2", "0.25 m^2"),
        (1.5, "m", "1.5 m"),
        (0.0, "m^2", "0 m^2"),
        (0.0, FACE_COUNT_UNIT, "0 faces"),
        (1.0, FACE_COUNT_UNIT, "1 face"),
        (2.0000000001, FACE_COUNT_UNIT, "2 faces"),  # a sum of ones, rounded
    ],
)
def test_format_area(value: float, unit: str, text: str) -> None:
    assert format_area(value, unit) == text


def test_face_count_unit_is_faces() -> None:
    """In 1D the cut "area" counts point faces: the unit says so (not ``1``)."""
    assert FACE_COUNT_UNIT == "faces"
