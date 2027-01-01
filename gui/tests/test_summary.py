"""What a result says in words: on fields whose highest and lowest values are known."""

from __future__ import annotations

import json
import math
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pv = pytest.importorskip("pyvista")

from omphys_gui.model import language  # noqa: E402
from omphys_gui.model.results import (  # noqa: E402
    Frame,
    ResultField,
    bytes_of,
    open_results,
)
from omphys_gui.model.shown_units import SI, Scale  # noqa: E402
from omphys_gui.view3d.bar import end_texts  # noqa: E402
from omphys_gui.view3d.ends import Ends, Place, find_ends  # noqa: E402
from omphys_gui.view3d.results import FieldRange, Section, cut_of, scan_range  # noqa: E402
from omphys_gui.view3d.summary import bar_text, steps_text, summary_text  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"
STEADY = Frame(0.0, Path("x.vtu"), "steady")
SIDES = {"left": ("xmin",), "right": ("xmax",), "walls": ("ymin", "ymax")}
CELSIUS = Scale("degC", zero=273.15)


def _field(name: str = "temperature", unit: str = "K", components: int = 1, **more: Any) -> Any:
    return ResultField("s_heat", "s", 1, "heat", name, unit, components, (STEADY,), **more)


def _square(values: Any) -> Any:
    """A square of 1 m with a field of its places."""
    grid = pv.ImageData(dimensions=(5, 5, 1), spacing=(0.25, 0.25, 1)).cast_to_unstructured_grid()
    x, y, _ = np.asarray(grid.points).T
    grid.point_data["temperature"] = values(x, y)
    return grid


def _said(mesh: Any, field: Any = None, component: int | None = None, shown: Any = SI) -> str:
    field = field or _field()
    ends = find_ends(mesh, field.name, component, sides=SIDES, size_only=field.modes)
    return summary_text(field, component, field.frames[0], ends, shown, mesh.bounds)


def test_a_value_at_one_place_has_its_coordinates_and_its_boundary() -> None:
    mesh = _square(lambda x, y: 300.0 - 40.0 * np.hypot(x - 0.5, y - 0.5) + x + 2.0 * y)
    assert _said(mesh).startswith("Temperature: highest 301.5 K at x = 0.5 m, y = 0.5 m; lowest ")
    assert _said(mesh).endswith("K at x = 0 m, y = 0 m (on left, walls).")


def test_a_whole_boundary_is_told_and_not_one_of_its_places() -> None:
    mesh = _square(lambda x, _y: 293.15 + 10.0 * x)
    said = _said(mesh, shown=CELSIUS)
    degrees = "\N{DEGREE SIGN}C"
    assert said == (
        f"Temperature: highest 30 {degrees} everywhere on right; "
        f"lowest 20 {degrees} everywhere on left."
    )
    # a boundary of two sides, and round-off of a solver that stops before the end
    mesh = _square(lambda x, y: y * (1.0 - y) + 1e-9 * x)
    assert "lowest 0 K everywhere on walls" in _said(mesh)
    assert "highest 0.25 K in several places, one at x = " in _said(mesh)


def test_a_part_of_a_boundary_is_not_all_of_it() -> None:
    mesh = _square(lambda x, y: np.where((x == 1.0) & (y > 0.4), 5.0, x))
    assert "highest 5 K in several places on right" in _said(mesh)
    ends = find_ends(mesh, "temperature", None)
    assert ends is not None and ends.highest.several and not ends.highest.on


def test_a_uniform_field_has_no_place() -> None:
    mesh = _square(lambda x, _y: 293.15 + 1e-11 * x)
    assert _said(mesh, shown=CELSIUS) == "Temperature: 20 \N{DEGREE SIGN}C, the same everywhere."
    assert _said(_square(lambda x, _y: 0.0 * x)) == "Temperature: 0 K, the same everywhere."


def test_places_without_a_value_are_left_out_and_told() -> None:
    mesh = _square(lambda x, y: np.where(x > 0.9, math.nan, x + y))
    assert "highest 1.75 K at x = 0.75 m, y = 1 m (on walls)" in _said(mesh)
    assert _said(mesh).endswith("Some places have no value.")
    assert _said(_square(lambda x, _y: math.nan * x)) == "Temperature: no value."


def test_an_element_has_one_value_and_no_boundary() -> None:
    mesh = _square(lambda x, _y: x)
    mesh.clear_data()
    mesh.cell_data["temperature"] = np.arange(16.0)
    assert "highest 15 K in the element at x = 0.875 m, y = 0.875 m;" in _said(mesh)


def test_a_vector_has_its_magnitude_or_a_component() -> None:
    mesh = _square(lambda x, y: np.column_stack((3e-3 * x, -4e-3 * x, 0.0 * y)))
    mesh.rename_array("temperature", "displacement")
    field, shown = _field("displacement", "m", 3), Scale("mm", 1e3)
    assert _said(mesh, field, None, shown) == (
        "Displacement (magnitude): highest 5 mm everywhere on right; "
        "lowest 0 mm everywhere on left."
    )
    assert _said(mesh, field, 1, shown) == (
        "Displacement y: highest 0 mm everywhere on left; lowest -4 mm everywhere on right."
    )


def test_a_mode_shape_gives_no_value_nor_a_sign() -> None:
    mode = Frame(1.0, Path("x.vtu"), "mode 1: 40.8 Hz")
    for sign in (1.0, -1.0):
        mesh = _square(lambda x, y, s=sign: s * np.column_stack((x, -7.0 * x * x, 0.0 * y)))
        mesh.rename_array("temperature", "displacement")
        field = replace(_field("displacement", "", 3, modes=True), frames=(mode,))
        assert _said(mesh, field) == (
            "Displacement (magnitude), mode 1: 40.8 Hz. Largest everywhere on right; "
            "smallest everywhere on left. A mode shape has any scale."
        )
        assert _said(mesh, field, 1) == (
            "Displacement y, mode 1: 40.8 Hz. Largest everywhere on right. "
            "A mode shape has any scale."
        )


def test_half_a_section_has_a_radius() -> None:
    mesh = _square(lambda x, y: x + 2.0 * y)
    said = _said(mesh, _field(axes=("r", "z", "\N{GREEK SMALL LETTER THETA}")))
    assert "highest 3 K at r = 1 m, z = 1 m" in said


def test_a_cut_tells_nothing_of_a_whole_boundary() -> None:
    mesh = _square(lambda x, _y: x)
    cut = cut_of(mesh, Section("clip", 1, 0.5))
    ends = find_ends(cut, "temperature", None, sides=SIDES, bounds=mesh.bounds)
    assert ends is not None
    said = summary_text(_field(), None, STEADY, ends, SI, mesh.bounds, part="in the part shown")
    assert said == (
        "Temperature, in the part shown: highest 1 K in several places on right; "
        "lowest 0 K in several places on left."
    )


def test_the_bar_is_told_only_where_its_numbers_are_others() -> None:
    mesh = _square(lambda x, _y: x)
    ends = find_ends(mesh, "temperature", None)
    assert ends is not None
    assert bar_text(_field(), ends, (0.0, 1.0), SI, steps=True) == ""
    assert bar_text(_field(), ends, (0.0, math.nan), SI, steps=False) == ""
    assert bar_text(_field(modes=True), ends, (0.0, 2.0), SI, steps=False) == ""
    said = bar_text(_field(), ends, (0.0, 2.0), SI, steps=False)
    assert said == "The colour bar is for the whole geometry."


def test_the_numbers_are_those_beside_the_colour_bar() -> None:
    mesh = _square(lambda x, y: 0.123456 + 7.654321 * x + 0.001 * y)
    low, high = end_texts(0.123456, 0.123456 + 7.654321 + 0.001)
    assert f"highest {high} K" in _said(mesh) and f"lowest {low} K" in _said(mesh)


# ---------------------------------------------------------------------- all the steps
def _steps(*found: tuple[float, float]) -> tuple[Any, FieldRange]:
    """A field of a line whose ends have these values, lowest at the start."""
    frames = tuple(Frame(float(t), Path("x"), f"t = {t} s") for t in range(len(found)))
    start, end = Place((0.0, 0.0, 0.0)), Place((1.0, 0.0, 0.0))
    even = replace(start, several=True, everywhere=True)
    ends = tuple(
        Ends(low, high, *((even, even) if low == high else (start, end))) for low, high in found
    )
    known = tuple(zip(frames, ends, strict=True))
    return replace(_field(), frames=frames), FieldRange({}, 0.0, (), {None: known})


BOUNDS = (0.0, 1.0, 0.0, 0.0, 0.0, 0.0)


def test_when_each_end_was_reached() -> None:
    field, known = _steps((1.0, 1.0), (1.0, 9.0), (2.0, 7.0))
    assert steps_text(field, None, known, SI, BOUNDS) == (
        "Over the 3 steps saved: highest 9 K at x = 1 m, at t = 1 s; "
        "lowest 1 K everywhere, at t = 0 s (also at later steps, not always there)."
    )
    field, known = _steps((0.0, 5.0), (0.0, 6.0))
    assert "lowest 0 K at x = 0 m, at every step." in steps_text(field, None, known, SI, BOUNDS)
    # a wall held at 9 K after the start, which solvers do not repeat to the last digit
    field, known = _steps((0.0, 5.0), (1.0, 9.0), (2.0, 9.0 - 1e-9), (3.0, 9.0))
    assert "highest 9 K at x = 1 m, at several steps, first at t = 1 s;" in steps_text(
        field, None, known, SI, BOUNDS
    )
    field, known = _steps((4.0, 4.0), (4.0, 4.0))
    said = steps_text(field, None, known, SI, BOUNDS)
    assert said == "Over the 2 steps saved: 4 K, the same everywhere."


def test_steps_that_were_not_read_are_told() -> None:
    field, known = _steps((1.0, 2.0), (1.0, 9.0), (2.0, 7.0))
    assert steps_text(field, None, None, SI, BOUNDS).startswith("Only this step was read")
    some = replace(known, ends={None: known.ends[None][1:]})
    assert steps_text(field, None, some, SI, BOUNDS).startswith("Over 2 of the 3 steps saved: ")


def test_the_steps_of_a_run_against_its_manifest() -> None:
    results = open_results(DATA / "ramped_wall")
    field = results.fields[0]
    known = scan_range(field, {}, lambda *_: True, results.plain_sides(field))
    assert known is not None and len(known.ends[None]) == 11
    assert known.ends[None][-1][1].high == pytest.approx(field.maximum)
    said = steps_text(field, None, known, CELSIUS, (0.0, 0.02, 0.0, 0.0, 0.0, 0.0))
    degrees = "\N{DEGREE SIGN}C"
    assert said == (
        f"Over the 11 steps saved: highest 70 {degrees} at x = 0 mm, at t = 600 s; "
        f"lowest 20 {degrees} everywhere, at t = 0 s."
    )
    pieces = (DATA / "ramped_wall").glob("*.vtu")
    size = sum(p.stat().st_size for p in pieces)
    assert bytes_of(field) == pytest.approx(size, rel=0.1)


# ---------------------------------------------------------------------- the boundaries
def _with_source(source: Any, **physics: Any) -> dict[str, tuple[str, ...]]:
    folder = DATA / "cantilever"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    content = manifest["model"]["content"]
    content["geometry"]["source"] = source
    content["physics"]["solid"].update(physics)
    results = open_results(folder)
    return replace(results, manifest=manifest).plain_sides(results.fields[0])


def test_the_boundaries_are_named_only_where_the_model_says_it() -> None:
    results = open_results(DATA / "cantilever")
    assert results.plain_sides(results.fields[0]) == {"clamped": ("xmin",), "tip": ("xmax",)}
    older = open_results(DATA / "heated_plate")  # its manifest does not keep the model
    assert older.plain_sides(older.fields[0]) == {}
    box = {"primitive": "box", "sides": {"a": ["xmin", "zmax"], "b": "outer", "c": None}}
    assert _with_source(box) == {"a": ("xmin", "zmax")}
    assert _with_source(box, regions="beam") == {}
    assert _with_source({"primitive": "disk", "sides": {"a": "outer"}}) == {}
    assert _with_source({"shapes": {}}) == {}
    assert _with_source(None) == {}


# ---------------------------------------------------------------------- in Portuguese
@pytest.fixture
def portuguese() -> Iterator[None]:
    language.use("pt_BR")
    yield
    language.use("en")


@pytest.mark.usefixtures("portuguese")
def test_the_words_in_portuguese() -> None:
    mesh = _square(lambda x, _y: 293.15 + 10.0 * x)
    degrees = "\N{DEGREE SIGN}C"
    assert _said(mesh, shown=CELSIUS) == (
        f"Temperatura: maior valor 30 {degrees} em toda a extensão de right; "
        f"menor valor 20 {degrees} em toda a extensão de left."
    )
