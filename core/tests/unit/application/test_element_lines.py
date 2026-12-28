"""Lines on the finite elements of each physics, for the terminal and the report."""

from __future__ import annotations

from typing import Any

import pytest

from omphys.application.use_cases.elements import element_lines


def _group(family: str, degree: int, *fields: str) -> dict[str, Any]:
    return {"family": family, "degree": degree, "fields": list(fields)}


NEDELEC = "Nédélec (first kind)"


@pytest.mark.parametrize(
    ("groups", "said"),
    [
        ([_group("Lagrange", 2, "temperature")], "p: Lagrange P2 elements"),
        (
            [_group("Lagrange", 2, "velocity"), _group("Lagrange", 1, "pressure")],
            "p: Lagrange P2 elements (velocity), Lagrange P1 elements (pressure)",
        ),
        ([_group(NEDELEC, 1, "real", "imag")], f"p: {NEDELEC} elements of degree 1"),
        (
            [_group(NEDELEC, 2, "electric_field"), _group("Lagrange", 2)],
            f"p: {NEDELEC} elements of degree 2 (electric_field), "
            "Lagrange P2 elements (auxiliary unknown)",
        ),
    ],
)
def test_the_line_of_a_physics(groups: list[dict[str, Any]], said: str) -> None:
    assert element_lines([{"physics": "p", "elements": groups}]) == [said]


def test_plain_p1_goes_without_saying() -> None:
    assert not element_lines([{"physics": "p", "elements": [_group("Lagrange", 1, "u")]}])
    assert not element_lines(())
