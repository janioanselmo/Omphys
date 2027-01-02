"""The numbers behind the plots and tables, against the runs' manifests (no Qt, no VTK)."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import pytest

from omphys_gui.model.plots import (
    MASSES_TITLE,
    NOT_AVAILABLE,
    Curve,
    Plot,
    parse_point,
    probe_plot,
    probe_series,
    quantity_tables,
    read_probes,
    write_table,
)
from omphys_gui.model.results import ResultsError, RunResults, open_results

DATA = Path(__file__).parent / "data"


def test_point_probes_over_time_end_at_the_manifests_values() -> None:
    results = open_results(DATA / "ramped_wall")
    points, line = probe_series(results)
    assert points.label == "heat: temperature at the point probes"
    plot = probe_plot(points, read_probes(points))
    assert (plot.x_label, plot.y_label) == ("time (s)", "temperature (K)")
    assert plot.x == pytest.approx([60.0 * k for k in range(11)])
    assert [c.label for c in plot.curves] == ["front", "middle"]
    entries = {e["probe"]: e for e in results.manifest["probes"]}
    for curve in plot.curves:
        assert curve.y[-1] == entries[curve.label]["value"]
    # The front face follows its ramp, 20 degC + 5 K/min.
    assert plot.curves[0].y == pytest.approx([293.15 + 5.0 * t / 60.0 for t in plot.x])
    assert plot.table().header == (
        "time [s]",
        "temperature, front [K]",
        "temperature, middle [K]",
    )
    assert line.line


def test_the_probes_of_a_physics_without_a_name_say_its_title() -> None:
    results = open_results(DATA / "ramped_wall")
    results.manifest["physics"] = {"heat_transfer": results.manifest["physics"]["heat"]}
    for entry in results.manifest["probes"]:
        entry["physics"] = "heat_transfer"
    assert probe_series(results)[0].label == "Heat transfer: temperature at the point probes"
    named = probe_series(results, lambda _data, _path: "Heat, in solids")
    assert named[0].label == "Heat, in solids: temperature at the point probes"


def test_a_line_probe_at_each_instant() -> None:
    results = open_results(DATA / "ramped_wall")
    line = probe_series(results)[1]
    data = read_probes(line)
    entry = next(e for e in results.manifest["probes"] if e["probe"] == "through")
    last = probe_plot(line, data)
    assert last.title.endswith("along through, t = 600 s")
    assert last.x == pytest.approx([0.0025 * k for k in range(9)])
    (curve,) = last.curves
    assert (min(curve.y), max(curve.y)) == (entry["min"], entry["max"])
    first = probe_plot(line, data, 0)
    assert first.curves[0].y == pytest.approx([293.15] * 9)
    assert first.title.endswith("t = 0 s")


def test_each_component_of_a_vector_probe() -> None:
    results = open_results(DATA / "cantilever")
    series = probe_series(results)
    assert [s.label for s in series] == [
        "solid: displacement x along axis",
        "solid: displacement y along axis",
        "solid: von mises stress along axis",
    ]
    entry = results.manifest["probes"][0]
    for one in series[:2]:
        plot = probe_plot(one, read_probes(one))
        (curve,) = plot.curves
        assert min(curve.y) == entry["min"][one.component]
        assert max(curve.y) == entry["max"][one.component]
        assert plot.table().header[:3] == ("distance along the line [m]", "x [m]", "y [m]")
        assert "t =" not in plot.title


def test_the_tables_hold_the_manifests_values() -> None:
    results = open_results(DATA / "cantilever")
    boundary, probes = quantity_tables(results.manifest)
    assert boundary.title == "Boundary quantities"
    assert boundary.header == (
        "study",
        "step",
        "physics",
        "quantity",
        "boundary",
        "value",
        "unit",
    )
    assert [row[5] for row in boundary.rows] == [
        e["value"] for e in results.manifest["boundary_quantities"]
    ]
    assert probes.title == "Probes, last instant"
    assert [row[3] for row in probes.rows] == [
        "displacement x",
        "displacement y",
        "von_mises_stress",
    ]
    (transient, _) = quantity_tables(open_results(DATA / "ramped_wall").manifest)
    assert transient.header[-1] == "time [s]"
    modes = open_results(DATA / "cantilever_modes").manifest
    (table,) = quantity_tables(modes)
    frequency = table.header.index("frequency [Hz]")
    assert [row[frequency] for row in table.rows] == [m["frequency"] for m in modes["modes"]]
    assert "flag" not in table.header  # no mode has one


def test_effective_masses_of_the_modes() -> None:
    place = {"study": "s", "step": 1, "physics": "solid"}
    masses = {"total_mass": 25.0, "mass_unit": "kg"}
    modes = [
        {**place, **masses, "mode": 1, "frequency": 40.0, "effective_mass_y": 15.0},
        {**place, **masses, "mode": 2, "frequency": 50.0, "effective_mass_y": 0.0},
        {**place, **masses, "mode": 3, "frequency": 60.0, "effective_mass_y": 5.0},
        {**place, "step": 2, "mode": 1, "load_factor": 3.0},
    ]
    (shapes, table) = quantity_tables({"modes": modes})
    assert len(shapes.rows) == 4 and "total_mass" not in shapes.header
    assert table.title == MASSES_TITLE
    assert table.header[3:] == (
        "mode",
        "frequency [Hz]",
        "effective mass y",
        "cumulative y [%]",
        "total mass",
        "mass unit",
    )
    assert [row[5:7] for row in table.rows] == [(15.0, 60.0), (0.0, 60.0), (5.0, 80.0)]


def test_masses_not_available_are_never_zero_nor_empty() -> None:
    turned = {"study": "s", "step": 1, "physics": "sector", "mode": 1, "modal_mass_note": "turned"}
    (_, table) = quantity_tables({"modes": [turned]})
    assert table.header[4:] == ("effective mass", "note")
    assert table.rows[0][4:] == (NOT_AVAILABLE, "turned")
    other = {**turned, "physics": "bar", "modal_mass_note": ""}
    other.update(effective_mass_x=1.0, total_mass=2.0, mass_unit="kg")
    (_, table) = quantity_tables({"modes": [turned, other]})
    row = dict(zip(table.header, table.rows[0], strict=True))
    assert (row["effective mass x"], row["cumulative x [%]"]) == (NOT_AVAILABLE, None)
    assert table.rows[1][4:6] == (1.0, 50.0)


def test_what_a_physics_reports_of_each_mode(tmp_path: Path) -> None:
    place = {"study": "s", "step": 1}
    cavity = {**place, "physics": "cavity"}
    modes = [
        {**cavity, "mode": 1, "frequency": 0.0, "flag": "static"},
        {**cavity, "mode": 2, "quantities": ["q_factor", "power"], "q_factor": 9e3, "power": 2.0},
        {**place, "physics": "solid", "mode": 1, "frequency": 0.0, "flag": "rigid"},
    ]
    modes[1]["power_unit"] = "W"
    (table,) = quantity_tables({"modes": modes})
    assert table.header[-3:] == ("q_factor", "power", "power_unit")
    assert table.labels[-3:] == ("q factor", "power", "power, unit")
    assert [row[-3:] for row in table.rows] == [
        (NOT_AVAILABLE, NOT_AVAILABLE, ""),
        (9e3, 2.0, "W"),
        (NOT_AVAILABLE, NOT_AVAILABLE, ""),
    ]
    flag = table.header.index("flag")
    assert [row[flag] for row in table.rows] == ["static", None, "rigid"]
    write_table(table, tmp_path / "modes.csv")
    lines = (tmp_path / "modes.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0].endswith("q_factor,power,power_unit")
    assert lines[1].endswith("not available,not available,")


def test_damped_modes() -> None:
    mode = {"study": "s", "step": 1, "physics": "string", "frequency": 5.0}
    modes = [
        {**mode, "mode": 1, "damped_frequency": 4.0, "damping_ratio": 0.6},
        {**mode, "mode": 2, "damped_frequency": 0.0, "damping_ratio": 1.0, "flag": "overdamped"},
        {**mode, "mode": 3},
    ]
    (table,) = quantity_tables({"modes": modes})
    assert table.header[4:7] == ("frequency [Hz]", "damped frequency [Hz]", "damping ratio")
    assert [row[4:7] for row in table.rows] == [
        (5.0, 4.0, 0.6),
        (5.0, 0.0, 1.0),
        (5.0, None, None),
    ]


def test_interfaces_regions_and_nothing() -> None:
    place = {"study": "s", "step": 1, "physics": "heat"}
    tables = quantity_tables(
        {
            "boundary_quantities": [
                {**place, "name": "heat_flow", "boundary": "a", "unit": "W/m**2", "value": 1.0},
                {
                    **place,
                    "name": "heat_flow",
                    "boundary": "b",
                    "unit": "W/m**2",
                    "value": 2.0,
                    "from": "left",
                    "to": "right",
                },
                {**place, "name": "level", "boundary": None, "unit": "K", "value": 4.0},
            ],
            "region_quantities": [
                {**place, "name": "volume", "region": None, "unit": "m**3", "value": 3.0}
            ],
        }
    )
    assert tables[0].rows[0][5:] == (None, None, 1.0, "W/m^2")
    assert tables[0].rows[1][5:] == ("left", "right", 2.0, "W/m^2")
    assert tables[0].rows[2][4:] == ("(all)", None, None, 4.0, "K")
    assert tables[1].rows[0][4:] == ("(all)", 3.0, "m^3")
    assert quantity_tables({}) == ()


def test_the_export_has_every_digit_and_empty_cells_for_no_value(tmp_path: Path) -> None:
    curves = (Curve("a", (0.1 + 0.2, math.nan)),)
    plot = Plot("t", "time", "s", "heat", "W/m**2", (0.0, 1.0), curves)
    path = tmp_path / "plot.csv"
    write_table(plot.table(), path)
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    assert rows == [["time [s]", "heat [W/m^2]"], ["0.0", "0.30000000000000004"], ["1.0", ""]]


def _results(folder: Path, text: str) -> RunResults:
    (folder / "s_heat_probes.csv").write_text(text, encoding="utf-8")
    entry = {
        "study": "s",
        "step": 1,
        "physics": "heat",
        "field": "temperature",
        "probe": "p",
        "kind": "point",
        "unit": "K",
        "file": "C:\\elsewhere\\s_heat_probes.csv",
    }
    (folder / "manifest.json").write_text(json.dumps({"files": [], "probes": [entry]}))
    return open_results(folder)


HEADER = "time [s],probe,index,x [m],temperature [K]\n"


def test_a_probe_outside_a_physics_has_no_value(tmp_path: Path) -> None:
    (series,) = probe_series(_results(tmp_path, HEADER + "0.0,p,0,0.5,\n1.0,p,0,0.5,3.0\n"))
    first, second = probe_plot(series, read_probes(series)).curves[0].y
    assert math.isnan(first) and second == 3.0


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "not a table of probe values"),
        ("a,b\n1,2\n", "not a table of probe values"),
        (HEADER, "not a table of probe values"),
        (HEADER + "0.0,p,0,0.5,x\n", "not a table of probe values"),
        (HEADER + "0.0,p,0,0.5,1\n0.0,q,0,0.5,1\n1.0,p,0,0.5,1\n", "not complete"),
    ],
)
def test_a_probe_file_that_cannot_be_read(tmp_path: Path, text: str, message: str) -> None:
    (series,) = probe_series(_results(tmp_path, text))
    with pytest.raises(ResultsError, match=message):
        read_probes(series)


def test_probe_problems_say_why(tmp_path: Path) -> None:
    (series,) = probe_series(_results(tmp_path, HEADER + "0.0,q,0,0.5,1.0\n"))
    with pytest.raises(ResultsError, match="no probe p"):
        probe_plot(series, read_probes(series))
    assert series.file is not None
    series.file.unlink()
    with pytest.raises(ResultsError, match="is missing"):
        read_probes(series)


def test_points_typed_with_units() -> None:
    assert parse_point("0, 50 mm, 1e-3") == pytest.approx((0.0, 0.05, 0.001))
    assert parse_point("[2 cm]") == pytest.approx((0.02, 0.0, 0.0))
    for text in ("", "0, a", "1 s", "1, 2, 3, 4"):
        with pytest.raises(ResultsError):
            parse_point(text)
