"""The units that the results are shown in: known values, and what must never be shifted."""

from __future__ import annotations

import math

import numpy as np
import pytest

from omphys_gui.model.plots import Curve, Plot, in_units, quantity_tables
from omphys_gui.model.shown_units import SI, Scale, ShownUnits, by_size, shown_in
from omphys_gui.model.units import convert, unit_sign
from omphys_gui.view3d.lines import equal_levels
from omphys_gui.view3d.results import colour_limits

MANIFEST = {
    "model": {"name": "arm"},
    "physics": {
        "heat": {"type": "heat_transfer"},
        "solid": {"type": "solid_mechanics"},
        "flow": {"type": "laminar_flow"},
        "own": {"type": "pde", "equation": {"field": "temperature", "unit": "K"}},
    },
    "fields": [
        {"physics": "heat", "name": "temperature", "unit": "K", "min": 293.15, "max": 373.15},
        {"physics": "own", "name": "temperature", "unit": "K", "min": 0.0, "max": 5.0},
        {"physics": "solid", "name": "displacement", "unit": "m", "min": -1.6e-4, "max": 0.0},
        {"physics": "solid", "name": "von_mises_stress", "unit": "Pa", "min": 0.0, "max": 2.5e8},
        {"physics": "flow", "name": "pressure", "unit": "Pa", "min": -3.0, "max": 12.0},
    ],
}


@pytest.mark.parametrize("si_unit", ["K", "m", "Pa"])
def test_each_unit_is_that_of_pint(si_unit: str) -> None:
    units = ShownUnits(MANIFEST)
    name = "temperature" if si_unit == "K" else "any"
    choices = units.choices("heat", name, si_unit)
    assert len(choices) in (2, 3)
    for unit in choices:
        for value in (0.0, 273.15, 293.15, -4.25, 1.6e-4, 2.5e8):
            expected = float(convert(str(value), si_unit, unit) or "nan")
            assert shown_in(si_unit, unit).value(value) == pytest.approx(expected, abs=1e-9)


def test_known_values() -> None:
    celsius = shown_in("K", "degC")
    assert [celsius.value(t) for t in (273.15, 293.15, 373.15)] == [0.0, 20.0, 100.0]
    assert celsius.values(np.array([273.15, 293.15])).tolist() == [0.0, 20.0]
    assert math.isnan(celsius.value(math.nan))
    assert shown_in("m", "mm").value(0.00016) == pytest.approx(0.16)
    assert shown_in("Pa", "MPa").value(2.5e8) == pytest.approx(250.0)
    assert SI.value(293.15) == 293.15 and SI.label("K") == "K"
    assert shown_in("W", "degC") == SI and shown_in("m", "degC") == SI


def test_a_model_with_several_physics() -> None:
    units = ShownUnits(MANIFEST)
    assert units.of("heat", "temperature", "K").unit == "degC"
    assert units.of("solid", "displacement", "m").unit == "mm"
    assert units.of("solid", "von_mises_stress", "Pa").unit == "MPa"
    assert units.of("flow", "pressure", "Pa").unit == "Pa"  # not that of the stress
    assert units.of("heat", "heat_flux", "W/m^2") == SI
    units.choose("flow", "pressure", "Pa", "kPa")
    assert units.of("flow", "pressure", "Pa").unit == "kPa"
    assert units.of("solid", "von_mises_stress", "Pa").unit == "MPa"
    assert ShownUnits(MANIFEST, units.chosen).of("flow", "pressure", "Pa").unit == "kPa"


def test_what_may_be_a_difference_stays_in_kelvin() -> None:
    units = ShownUnits(MANIFEST)
    for physics, name in (
        ("own", "temperature"),  # the user's equation: it may be a rise over the ambient
        ("heat", "temperature_rise"),
        ("heat", "hottest"),
        ("gone", "temperature"),  # the manifest does not say what it is
    ):
        assert units.choices(physics, name, "K") == ()
        units.choose(physics, name, "K", "degC")
        assert units.of(physics, name, "K") == SI
    assert units.chosen == ()
    assert ShownUnits().of("heat", "temperature", "K") == SI


def test_a_choice_goes_with_the_model() -> None:
    units = ShownUnits(MANIFEST)
    units.choose("heat", "temperature", "K", "K")
    units.follow({**MANIFEST, "physics": {**MANIFEST["physics"], "skin": {"type": "bioheat"}}})  # type: ignore[dict-item]
    assert units.of("skin", "temperature", "K").unit == "K"  # all the temperatures together
    units.follow({**MANIFEST, "model": {"name": "leg"}})
    assert units.of("heat", "temperature", "K").unit == "degC"


def test_a_size_that_is_not_known_or_is_zero() -> None:
    for size in (None, 0.0, math.nan, math.inf):
        assert by_size("Pa", size).unit == "Pa" and by_size("m", size).value(2.0) == 2.0


def test_round_off_is_that_of_the_whole_temperature() -> None:
    celsius = shown_in("K", "degC")
    low, high = (celsius.value(273.15 + e) for e in (-1e-8, 1e-8))
    ends = colour_limits(low, high, celsius.shift)
    assert ends == pytest.approx((-0.27315, 0.27315), rel=1e-3)  # one colour, not a noise
    assert equal_levels(low, high, 5, celsius.shift) == ()
    assert colour_limits(celsius.value(273.15 + 1e-11), 100.0, celsius.shift) == (0.0, 100.0)
    assert colour_limits(20.0, 100.0, celsius.shift) == (20.0, 100.0)


def test_a_plot_says_its_units_everywhere() -> None:
    plot = Plot(
        "temperature",
        "distance along the line",
        "m",
        "temperature",
        "K",
        (0.0, 0.05),
        (Curve("temperature", (293.15, math.nan)),),
        places=(("x [m]", (0.0, 0.05)), ("lot", (1.0, 2.0))),
    )
    shown = in_units(plot, shown_in("K", "degC"))
    assert (shown.x_label, shown.y_label) == (
        "distance along the line (mm)",
        "temperature (\N{DEGREE SIGN}C)",
    )
    table = shown.table()
    assert table.header == ("distance along the line [mm]", "x [mm]", "lot", "temperature [degC]")
    assert table.labels[-1] == "temperature [\N{DEGREE SIGN}C]"
    assert table.rows[0] == (0.0, 0.0, 1.0, 20.0)
    assert table.rows[1][:3] == (50.0, 50.0, 2.0) and math.isnan(table.rows[1][3])
    same = in_units(plot, Scale())
    assert same.y_unit == "K" and same.curves[0].y[0] == 293.15


def test_the_table_of_the_probes_and_no_other() -> None:
    place = {"study": "s", "step": 1}
    probe = {**place, "probe": "p", "kind": "point"}
    manifest = {
        **MANIFEST,
        "boundary_quantities": [
            {**place, "physics": "solid", "name": "reaction", "boundary": "b", "unit": "N/m"}
            | {"value": 1000.0}
        ],
        "probes": [
            {**probe, "physics": "heat", "field": "temperature", "unit": "K", "value": 373.15},
            {**probe, "physics": "own", "field": "temperature", "unit": "K", "value": 5.0},
            {**probe, "physics": "solid", "field": "displacement", "unit": "m"}
            | {"components": ["x", "y"], "value": [0.0, -1.6e-4]},
        ],
    }
    flows, probes = quantity_tables(manifest, ShownUnits(manifest))
    assert flows.rows[0][-2:] == (1000.0, "N/m")
    at = probes.header.index("minimum")
    assert [row[at:] for row in probes.rows] == [
        (100.0, 100.0, "degC"),
        (5.0, 5.0, "K"),
        (0.0, 0.0, "mm"),
        (pytest.approx(-0.16), pytest.approx(-0.16), "mm"),
    ]
    assert probes.words["degC"] == unit_sign("degC") == "\N{DEGREE SIGN}C"
    assert quantity_tables(manifest)[1].rows[0][at:] == (373.15, 373.15, "K")
