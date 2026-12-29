"""The units that the results are shown in: known values, and what must never be shifted."""

from __future__ import annotations

import math
from collections.abc import Iterator

import numpy as np
import pytest

from omphys_gui.model import language
from omphys_gui.model.plots import Curve, Plot, in_units, quantity_tables
from omphys_gui.model.shown_units import SI, Measured, Scale, ShownUnits, by_size, shown_in
from omphys_gui.model.unit_table import FAMILIES, System
from omphys_gui.model.units import convert, unit_sign, use_system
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


@pytest.fixture(autouse=True)
def _everyday_units() -> Iterator[None]:
    yield
    use_system(System.EVERYDAY)


@pytest.mark.parametrize("si_unit", FAMILIES)
def test_each_unit_is_that_of_the_forms(si_unit: str) -> None:
    for unit in FAMILIES[si_unit].units:
        scale = shown_in(si_unit, unit)
        assert scale.unit == unit
        for value in (0.0, 273.15, 293.15, -4.25, 1.6e-4, 2.5e8):
            expected = float(convert(str(value), si_unit, unit) or "nan")
            assert scale.value(value) == pytest.approx(expected, rel=1e-10, abs=1e-9)
            assert scale.values(np.array([value]))[0] == scale.value(value)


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
    assert units.of("heat", "heat_flux", "W/m^2").unit == "W/m^2"
    units.choose(Measured("flow", "pressure", "Pa"), "kPa")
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
        what = Measured(physics, name, "K")
        assert units.offer(what).units == ()
        units.choose(what, "degC")
        assert units.of(physics, name, "K") == SI
    assert units.chosen == ()
    assert ShownUnits().of("heat", "temperature", "K") == SI


def test_a_choice_holds_till_it_is_left_to_the_size_again() -> None:
    units = ShownUnits(MANIFEST)
    heat = Measured("heat", "temperature", "K")
    units.choose(heat, "K")
    units.follow({**MANIFEST, "model": {"name": "leg"}, "physics": {"skin": {"type": "bioheat"}}})
    assert units.of("skin", "temperature", "K").unit == "K"  # all the temperatures together
    units.follow(MANIFEST)
    units.choose(heat, "not_one")
    assert units.of("heat", "temperature", "K").unit == "K"
    units.choose(heat, "")
    assert units.of("heat", "temperature", "K").unit == "degC" and units.chosen == ()


def test_the_system_shows_what_nobody_chose() -> None:
    units = ShownUnits(MANIFEST)
    units.choose(Measured("flow", "pressure", "Pa"), "mbar")
    use_system(System.IMPERIAL)
    assert units.of("heat", "temperature", "K").value(293.15) == 68.0
    assert units.of("solid", "displacement", "m").unit == "in"
    assert units.of("solid", "displacement", "m").value(0.0254) == pytest.approx(1.0)
    assert units.of("solid", "von_mises_stress", "Pa").unit == "ksi"
    assert units.of("flow", "pressure", "Pa").unit == "mbar"
    assert units.of("own", "temperature", "K") == SI
    use_system(System.PURE)
    shown = [units.of(*w).unit for w in (("heat", "temperature", "K"), ("solid", "x", "m"))]
    assert shown == ["K", "m"]
    assert units.of("flow", "pressure", "Pa").unit == "mbar"


def test_a_difference_is_never_moved() -> None:
    units = ShownUnits(MANIFEST)
    effect = Measured("heat", "temperature", "K", 21.0, difference=True)
    assert units.scale(effect).unit == "K" and units.scale(effect).value(5.0) == 5.0
    for unit, five in (("degC", 5.0), ("degF", 9.0), ("degR", 9.0)):
        units.choose(effect, unit)
        assert units.scale(effect).value(5.0) == pytest.approx(five)
    assert units.of("heat", "temperature", "K").unit == "degC"  # that of the field itself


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


def test_the_table_of_the_probes() -> None:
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
    assert [name for name, _ in probes.quantities] == ["temperature", "displacement"]
    at = probes.header.index("minimum")
    assert [row[at:] for row in probes.rows] == [
        (100.0, 100.0, "degC"),
        (5.0, 5.0, "K"),
        (0.0, 0.0, "mm"),
        (pytest.approx(-0.16), pytest.approx(-0.16), "mm"),
    ]
    assert probes.words["degC"] == unit_sign("degC") == "\N{DEGREE SIGN}C"
    assert quantity_tables(manifest)[1].rows[0][at:] == (373.15, 373.15, "K")


def test_the_tables_of_quantities_and_modes_are_in_the_units_chosen() -> None:
    place = {"study": "s", "step": 1, "physics": "heat"}
    flow = {**place, "name": "heat_flow", "boundary": "b", "unit": "W"}
    mode = {**place, "physics": "solid", "unit": "Hz", "mass_unit": "kg", "total_mass": 2.0}
    manifest = {
        **MANIFEST,
        "boundary_quantities": [{**flow, "value": 1500.0}, {**flow, "value": -2.0}],
        "region_quantities": [{**flow, "name": "power", "region": None, "value": 746.0}],
        "modes": [
            {**mode, "mode": 1, "frequency": 120.0, "effective_mass_x": 1.0}
            | {"eigenvalue": 5.0, "eigenvalue_unit": "1/s^2"},
            {**mode, "mode": 2, "frequency": 2400.0, "effective_mass_x": 0.5}
            | {"eigenvalue": 6.0, "eigenvalue_unit": "1/s^2"},
        ],
    }
    units = ShownUnits(manifest)
    flows, regions, modes, masses = quantity_tables(manifest, units)
    assert [row[-2:] for row in flows.rows] == [(1.5, "kW"), (-0.002, "kW")]  # one unit
    assert "frequency [Hz]" in modes.header
    for (name, what), unit in (
        (flows.quantities[0], "BTU/h"),
        (regions.quantities[0], "hp"),
        (modes.quantities[0], "kHz"),
        (masses.quantities[1], "lb"),
    ):
        assert name
        units.choose(what, unit)
    flows, regions, modes, masses = quantity_tables(manifest, units)
    assert flows.rows[0][-2:] == (pytest.approx(5118.2125), "BTU/h")
    assert regions.rows[0][-2:] == (pytest.approx(1.00040248), "hp")
    for table in (modes, masses):
        column = table.header.index("frequency [kHz]")
        assert table.labels[column] == "frequency [kHz]"
        assert [row[column] for row in table.rows] == [0.12, 2.4]
    first = dict(zip(masses.header, masses.rows[0], strict=True))
    assert (first["effective mass x"], first["total mass"]) == pytest.approx(
        (2.2046226, 4.4092452)
    )
    assert first["mass unit"] == "lb" and first["cumulative x [%]"] == 50.0
    plain = quantity_tables(manifest)
    assert plain[0].rows[0][-2:] == (1500.0, "W") and plain[0].quantities == ()


def test_the_quantities_of_modes_have_a_name_in_the_language_of_the_window() -> None:
    mode = {"study": "s", "step": 1, "physics": "solid", "mode": 1, "frequency": 40.0}
    language.use("pt_BR")
    try:
        (modes,) = quantity_tables({"modes": [{**mode, "decay_rate": 2.0}]}, ShownUnits())
    finally:
        language.use("en")
    assert [name for name, _ in modes.quantities] == ["frequência", "taxa de decaimento"]
