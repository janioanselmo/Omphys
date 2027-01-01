"""How the numbers of a field changed from one run to another, in words."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

pv = pytest.importorskip("pyvista")

from omphys_gui.model.results import Frame, ResultField  # noqa: E402
from omphys_gui.model.shown_units import SI, Scale  # noqa: E402
from omphys_gui.view3d.ends import find_ends  # noqa: E402
from omphys_gui.view3d.summary import Seen, difference_text  # noqa: E402

ARROW = "\N{RIGHTWARDS ARROW}"
DEGREES = "\N{DEGREE SIGN}C"
CELSIUS = Scale("degC", zero=273.15)


def box(length: float, name: str, values: Any, cells: int = 4) -> Any:
    grid = pv.ImageData(
        dimensions=(cells + 1, 3, 3), spacing=(length / cells, 0.5, 0.5)
    ).cast_to_unstructured_grid()
    grid.point_data[name] = values(np.asarray(grid.points))
    return grid


def along(rise: float, base: float = 300.0) -> Any:
    return lambda points: base + rise * points[:, 0]


def told(before: Any, now: Any, unit: str = "K", shown: Scale = SI, name: str = "f") -> str:
    field = ResultField("s_heat", "s", 1, "heat", name, unit, 1, (Frame(0.0, Path("x"), "s"),))
    meshes = [box(1.0, name, values) for values in (before, now)]
    seen = [Seen(field, field.frames[0], find_ends(m, name, None), m.bounds) for m in meshes]
    return difference_text(seen[0], seen[1], None, shown)


def test_a_temperature_has_a_difference_and_no_percentage() -> None:
    said = told(along(2.15, 329.67), along(3.17, 318.41), shown=CELSIUS, name="temperature")
    assert said == (
        f"Temperature: highest 58.67 {DEGREES} {ARROW} 48.43 {DEGREES} (10.24 {DEGREES} less); "
        f"lowest 56.52 {DEGREES} {ARROW} 45.26 {DEGREES} (11.26 {DEGREES} less)."
    )


def test_another_quantity_has_a_percentage_unless_it_was_next_to_zero() -> None:
    assert f"2 Pa {ARROW} 3 Pa (1 Pa more, 50 %)" in told(along(1.0, 1.0), along(2.0, 1.0), "Pa")
    said = told(along(1.0, 0.0), along(1.0, 0.5), "Pa")
    assert f"lowest 0 Pa {ARROW} 0.5 Pa (0.5 Pa more)." in said
    said = told(along(1.0, -1.0), along(3.0, -1.0), "Pa")  # from zero to 2
    assert "lowest -1 Pa (equal)" in said and "%" not in said


def test_what_is_equal_in_the_digits_shown_is_equal() -> None:
    assert "(equal); lowest 300 K (equal)" in told(along(10.0), along(10.0001))
    even = told(along(0.0), along(0.0))
    assert even == "F: 300 K, the same in both runs."
    assert told(along(0.0), along(0.0, 305.0)).endswith("(5 K more), the same everywhere.")


def test_the_place_is_told_only_when_the_value_went_to_another() -> None:
    def peak(x: float) -> Any:
        return lambda p: 300.0 - np.linalg.norm(p - np.array((x, 0.5, 0.5)), axis=1)

    said = told(peak(0.0), peak(1.0))
    assert "The highest value was at x = 0 m" in said and "and is at x = 1 m" in said
    assert "highest value was" not in told(peak(0.0), peak(0.0))
