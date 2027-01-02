"""The symbols of the conditions: which each has, where it goes and the way it points."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from omphys_gui.model.conditions import Shown, shown
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry import Preview
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.symbols import GENERAL, OTHER, SYMBOLS, family, symbol_of
from omphys_gui.view3d.paint import DARK, LIGHT, Paint
from omphys_gui.view3d.symbols import MOST_FACES, MOST_MARKS, Mark, Places, marks, start_of

DOWN, UP = (0.0, -1.0, 0.0), (0.0, 1.0, 0.0)


def _conditions(index: SchemaIndex, written: str, **more: str) -> tuple[Shown, ...]:
    space = more.get("space", "2d")
    kind = more.get("physics", "solid_mechanics")
    text = f"""
schema_version: 2
name: test
geometry: {{space: {space}, regions: [body], boundaries: [top, side]}}
parameters: {{load: "-3 kPa", same: $load, wave: "$(2*load)"}}
physics:
  one:
    type: {kind}
    boundary_conditions: [{written}]
"""
    return shown(ModelDocument(text).data, index)


@pytest.fixture(scope="module")
def index(complete_schema: dict[str, Any]) -> SchemaIndex:
    return SchemaIndex(complete_schema)


def test_the_symbols_the_modules_ask_for_are_drawn(complete_schema: dict[str, Any]) -> None:
    asked = {
        rule["x-omphys-symbol"]
        for rule in complete_schema["$defs"].values()
        if "x-omphys-symbol" in rule
    }
    assert {"fixed", "force", "temperature", "voltage"} <= asked
    assert asked <= set(SYMBOLS)
    for name, shapes in SYMBOLS.items():
        assert shapes and all(max(abs(x), abs(y)) <= 1 for s in shapes for x, y in s), name


def test_a_condition_that_says_no_symbol_gets_that_of_its_kind() -> None:
    kinds = ("dirichlet", "neumann", "robin", "contact", "new")
    assert [symbol_of({"x-omphys-kind": kind}) for kind in kinds] == [
        *("value", "flux", "exchange", "contact", GENERAL)
    ]
    assert family(GENERAL) == OTHER


@pytest.mark.parametrize(
    ("written", "along", "inwards"),
    [
        ("{type: traction, boundaries: top, traction_y: -10 kPa}", DOWN, 0),
        ("{type: traction, boundaries: top, traction_y: 10 kPa}", UP, 0),
        ('{type: traction, boundaries: top, traction_y: "-1,5 MPa"}', DOWN, 0),
        ("{type: traction, boundaries: top, traction_y: $load}", DOWN, 0),
        ("{type: traction, boundaries: top, traction_y: $same}", DOWN, 0),
        ("{type: traction, boundaries: top, traction_x: 3 Pa, traction_y: -4 Pa}", (0.6, -0.8), 0),
        ("{type: pressure, boundaries: top, pressure: 2 bar}", None, 1),
        ("{type: pressure, boundaries: top, pressure: -2 bar}", None, -1),
        ("{type: traction, boundaries: top, traction_y: $wave}", DOWN, 0),
        ("{type: traction, boundaries: top, traction_y: $(-load/2)}", UP, 0),
        # The way is not known: no arrow, rather than a wrong one.
        ("{type: traction, boundaries: top, traction_x: 1 Pa, traction_y: $(x)}", None, 0),
        ("{type: traction, boundaries: top, traction_y: $missing}", None, 0),
        ("{type: traction, boundaries: top, traction_y: 0 Pa}", None, 0),
        ("{type: traction, boundaries: top, traction_y: 5 kg}", None, 0),
        ("{type: traction, boundaries: top}", None, 0),
    ],
)
def test_the_way_a_load_points(
    index: SchemaIndex, written: str, along: tuple[float, ...] | None, inwards: int
) -> None:
    (condition,) = _conditions(index, written)
    known = along is not None or inwards != 0
    assert condition.names == ("top",)
    assert condition.symbol in (("force", "pressure") if known else ("force_no_way",))
    assert condition.inwards == inwards
    if along is None:
        assert condition.along is None
    else:
        assert condition.along == pytest.approx((*along, 0.0)[:3])


def test_the_axes_of_a_section_and_the_velocity_of_a_flow(index: SchemaIndex) -> None:
    written = "{type: traction, boundaries: top, traction_z: -1 Pa}"
    (load,) = _conditions(index, written, space="2d_axisymmetric")
    assert load.along == DOWN, "z is drawn upwards"
    written = "{type: inlet_velocity, boundaries: side, normal_velocity: 1 m/s}"
    (inlet,) = _conditions(index, written, physics="laminar_flow")
    assert (inlet.symbol, inlet.along, inlet.inwards) == ("velocity", None, 1)
    (fixed, nowhere_left_out) = _conditions(
        index, "{type: fixed, boundaries: [top, side]}, {type: fixed}, {type: ne, boundaries: top}"
    )
    assert (fixed.symbol, fixed.names) == ("fixed", ("top", "side"))
    assert nowhere_left_out.symbol == GENERAL, "of a type that no module has"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "physics: 3",
        "physics: {one: }",
        "physics: {one: {type: solid_mechanics, boundary_conditions: fixed}}",
        "physics: {one: {type: solid_mechanics, boundary_conditions: [fixed, 3, ]}}",
        "physics: {one: {boundary_conditions: [{type: [1], boundaries: {a: b}}]}}",
    ],
)
def test_a_model_half_written_shows_nothing(index: SchemaIndex, text: str) -> None:
    assert shown(ModelDocument(text).data, index) == ()


def test_a_load_before_the_geometry_is_written(index: SchemaIndex) -> None:
    text = """
parameters: [a, b]
physics:
  one:
    type: solid_mechanics
    boundary_conditions: [{type: pressure, boundaries: top, pressure: 1 Pa}, {boundaries: top}]
"""
    pressure, untyped = shown(ModelDocument(text).data, index)
    assert (pressure.inwards, untyped.symbol) == (1, GENERAL)


def _preview(
    points: list[list[float]], cells: list[list[int]], entity: list[int], dimension: int
) -> Preview:
    facet = [len(cell) == dimension for cell in cells]
    names = sorted({e for e, is_facet in zip(entity, facet, strict=True) if is_facet})
    return Preview.from_json(
        {
            "dimension": dimension,
            "points": points,
            "cells": cells,
            "cell_dimension": [len(cell) - 1 for cell in cells],
            "entity": entity,
            "region": [1] * len(cells),
            "boundary": [e if f else 0 for e, f in zip(entity, facet, strict=True)],
            "interface": [0] * len(cells),
            "region_tags": {"body": 1},
            "boundary_tags": {f"f{e}": e for e in names},
            "space": f"{dimension}d",
            "source_kind": "primitive",
            "primitive": "box",
        }
    )


def _blocks(*lows: tuple[float, float, float]) -> Preview:
    """Return cubes of side 1 apart from each other; the face ``f<6*i+j>`` of each."""
    points: list[list[float]] = []
    cells, entity = [], []
    quads = [(0, 2, 6, 4), (1, 3, 7, 5), (0, 1, 5, 4), (2, 3, 7, 6), (0, 1, 3, 2), (4, 5, 7, 6)]
    for block, low in enumerate(lows):
        first = len(points)
        points += [[low[d] + (i >> d & 1) for d in range(3)] for i in range(8)]
        for face, (a, b, c, d) in enumerate(quads, 1):  # the order of the corners says nothing
            cells += [[first + a, first + b, first + c], [first + a, first + c, first + d]]
            entity += [6 * block + face] * 2
    return _preview(points, cells, entity, 3)


def test_outwards_is_out_of_the_body() -> None:
    places = Places(_blocks((0, 0, 0), (3, 0, 0)))
    ways = [(-1, 0, 0), (1, 0, 0), (0, -1, 0), (0, 1, 0), (0, 0, -1), (0, 0, 1)]
    for block in (0, 1):
        for face, way in enumerate(ways, 1):
            ((cells),) = places.faces((f"f{6 * block + face}",))
            assert places.outwards(cells[0]) == pytest.approx(way)


def test_outwards_in_the_corner_of_an_l() -> None:
    """In the inner corner, away from the middle of the body would be the wrong way."""
    points = [[0, 0], [3, 0], [3, 1], [1, 1], [1, 3], [0, 3]]
    sides = [[0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 0]]
    cells = [[0, 1, 2], [0, 2, 3], [0, 3, 4], [0, 4, 5], *sides]
    entity = [1, 1, 1, 1, 1, 2, 3, 4, 5, 6]
    places = Places(_preview([[*p, 0] for p in points], cells, entity, 2))
    ways = [(0, -1, 0), (1, 0, 0), (0, 1, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0)]
    assert [places.outwards(cell) for cell in range(4, 10)] == [pytest.approx(w) for w in ways]


def _shown(symbol: str, *names: str, along: Any = None, inwards: int = 0) -> Shown:
    return Shown(("physics",), symbol, symbol, names, along, inwards)


def test_a_push_ends_at_the_face_and_a_pull_starts_there() -> None:
    places = Places(_blocks((0, 0, 0)))
    (push, *_) = marks(places, [_shown("pressure", "f6", inwards=1)])
    (pull, *_) = marks(places, [_shown("pressure", "f6", inwards=-1)])
    assert push.way == pytest.approx((0, 0, -1)) and start_of(push) == pytest.approx((0, 0, 1))
    assert pull.way == pytest.approx((0, 0, 1)) and start_of(pull) == (0, 0, 0)
    (shear, *_) = marks(places, [_shown("force", "f2", along=(0.0, 0.0, -1.0))])
    assert start_of(shear) == pytest.approx((0.25, 0, 0.5)), "beside the face, outside the body"


def test_discs_that_share_a_face_do_not_cover_each_other() -> None:
    places = Places(_blocks((0, 0, 0)))
    found = marks(
        places,
        [_shown("fixed", "f1"), _shown("temperature", "f1"), _shown("pressure", "f1", inwards=1)],
    )
    discs = [mark for mark in found if mark.way is None]
    assert [mark.aside for mark in discs] == [-0.5, 0.5]
    assert all(mark.beyond for mark in discs), "past the arrows of the pressure"
    (unknown,) = marks(places, [_shown("force_no_way", "f1")])
    assert unknown.way is None, "no arrow where the way is not known"


def test_many_faces_stay_readable() -> None:
    preview = _blocks(*((2.0 * i, 0, 0) for i in range(30)))
    places = Places(preview)
    every = tuple(f"f{i}" for i in range(1, 181))
    assert len(marks(places, [_shown("exchange", *every)])) == MOST_FACES
    each = [_shown("fixed", name) for name in every]
    assert len(marks(places, each)) == MOST_MARKS
    places.hidden = frozenset(preview.cells_named("boundaries", "f1"))
    assert not marks(places, [_shown("fixed", "f1")]), "a face that is not drawn"


@pytest.mark.parametrize("paint", [LIGHT, DARK], ids=["light", "dark"])
def test_the_symbols_are_seen_on_the_background(paint: Paint) -> None:
    pyvista = pytest.importorskip("pyvista")

    def light(colour: str) -> float:
        parts = np.array(pyvista.Color(colour).float_rgb)
        linear = np.where(parts <= 0.04045, parts / 12.92, ((parts + 0.055) / 1.055) ** 2.4)
        return float(np.dot([0.2126, 0.7152, 0.0722], linear)) + 0.05

    assert {family(symbol) for symbol in SYMBOLS} == set(paint.marks)
    for colour in paint.marks.values():
        low, high = sorted((light(colour), light(paint.paper)))
        assert high / low >= 4.5, colour


def test_a_mark_keeps_to_plain_numbers() -> None:
    (mark,) = marks(Places(_blocks((0, 0, 0))), [_shown("fixed", "f3")])
    assert mark == Mark("fixed", mark.place, mark.normal)
    assert all(type(v) is float for v in (*mark.place, *mark.normal))
