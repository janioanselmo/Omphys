from __future__ import annotations

import csv
import json
import math
import shutil
from pathlib import Path

import pytest

from omphys_gui.model import language
from omphys_gui.model.plots import write_table
from omphys_gui.model.results import ResultsError, open_results
from omphys_gui.model.shown_units import ShownUnits
from omphys_gui.model.sweep import (
    MESSAGE,
    SweepPoint,
    SweepRun,
    in_shown_units,
    open_sweep,
    quantities_of,
    sweep_manifest,
    sweep_plot,
)
from omphys_runner.progress import parse_line

DATA = Path(__file__).parent / "data"
PROBE = "probe.cooled.heat.temperature"


def test_the_table_is_the_sweeps_own_csv(tmp_path: Path) -> None:
    """Two parameters, 12 points: every value equal to sweep.csv and to the points' manifests."""
    sweep = open_sweep(DATA / "wall_sweep")
    write_table(sweep.table(), tmp_path / "out.csv")
    with (DATA / "wall_sweep" / "sweep.csv").open(encoding="utf-8", newline="") as stream:
        own = list(csv.reader(stream))
    with (tmp_path / "out.csv").open(encoding="utf-8", newline="") as stream:
        assert list(csv.reader(stream)) == own
    assert len(own) == 13
    for point in sweep.points:
        manifest = json.loads(
            (sweep.folder_of(point) / "manifest.json").read_text(encoding="utf-8")
        )
        for name, value in point.parameters.items():
            assert manifest["parameters"][name]["value"] == value


def test_one_result_against_one_parameter_with_curves_of_another() -> None:
    sweep = open_sweep(DATA / "wall_sweep" / "sweep.json")
    drawn = sweep_plot(sweep, PROBE, "L", "k")
    assert drawn.plot.x == pytest.approx((0.05, 0.1, 0.15, 0.2))
    assert [c.label for c in drawn.plot.curves] == [
        "k = 14.9 W/(m*K)",
        "k = 50 W/(m*K)",
        "k = 237 W/(m*K)",
    ]
    assert (drawn.plot.x_unit, drawn.plot.y_unit) == ("m", "K")
    for curve, points in zip(drawn.plot.curves, drawn.points, strict=True):
        for value, point in zip(curve.y, points, strict=True):
            assert point is not None and value == point.results[PROBE]
    # T(L) = T_air + q/h, q = (T_hot - T_air)/(L/k + 1/h)
    assert drawn.plot.curves[0].y[0] == pytest.approx(293.15 + 180 / (0.05 / 14.9 + 0.02) / 50)
    alone = sweep_plot(sweep, PROBE, "k", None, {"L": sweep.values("L")[1]})
    assert len(alone.plot.x) == 3 and "L = 0.1 m" in alone.plot.note


def test_failed_points_stay_and_leave_a_gap() -> None:
    sweep = open_sweep(DATA / "wall_sweep_failed")
    table = sweep.table()
    assert [row[2] for row in table.rows] == ["failed", "done", "failed", "done"]
    assert table.header[-1] == MESSAGE and "outside the mesh" in table.rows[0][-1]
    assert table.rows[1][-1] == "" and "2 of 4 points failed" in sweep.notes[0]
    drawn = sweep_plot(sweep, PROBE, "L", "k").plot
    assert math.isnan(drawn.curves[0].y[0]) and math.isfinite(drawn.curves[0].y[1])
    assert "Failed points: 2" in drawn.note


def test_paired_values_draw_every_point(tmp_path: Path) -> None:
    data = json.loads((DATA / "wall_sweep" / "sweep.json").read_text(encoding="utf-8"))
    data["sweep"]["combine"] = "zip"
    data["points"] = data["points"][:5]  # the fifth repeats the thickness of the first
    (tmp_path / "sweep.json").write_text(json.dumps(data), encoding="utf-8")
    sweep = open_sweep(tmp_path)
    assert sweep.paired
    assert len(sweep_plot(sweep, PROBE, "L").plot.x) == 5


def test_the_points_of_a_sweep_going_on() -> None:
    run = SweepRun()
    text = (DATA / "wall_sweep_failed" / "progress.jsonl").read_text(encoding="utf-8")
    seen = []
    for line in text.splitlines():
        event = parse_line(line)
        assert event is not None
        if run.update(event):
            seen.append(tuple(p.status for p in run.points))
    assert seen[0] == ("waiting",) * 4
    assert ("failed", "running", "waiting", "waiting") in seen
    assert seen[-1] == ("failed", "done", "failed", "done")
    done = open_sweep(DATA / "wall_sweep_failed")
    assert [dict(p.parameters) for p in run.points] == [dict(p.parameters) for p in done.points]
    assert "outside the mesh" in run.table().rows[0][-1]


def test_a_run_that_stops_leaves_its_point_stopped() -> None:
    run = SweepRun()
    lines = (DATA / "wall_sweep" / "progress.jsonl").read_text(encoding="utf-8").splitlines()
    for line in lines[:3]:
        event = parse_line(line)
        assert event is not None
        run.update(event)
    run.stop()
    assert [p.status for p in run.points][:2] == ["stopped", "waiting"]


def test_what_is_not_a_sweep_says_so(tmp_path: Path) -> None:
    with pytest.raises(ResultsError, match="no sweep summary"):
        open_sweep(tmp_path)
    (tmp_path / "sweep.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ResultsError, match="does not hold a sweep summary"):
        open_sweep(tmp_path)


def test_the_engines_notes_and_problems_are_told_in_the_language(tmp_path: Path) -> None:
    data = json.loads((DATA / "wall_sweep" / "sweep.json").read_text(encoding="utf-8"))
    data["notes"] = ["plots not drawn (--no-plots)"]
    (tmp_path / "sweep.json").write_text(json.dumps(data), encoding="utf-8")
    failed = SweepPoint(1, "p1", "failed", {}, problems=("region wall has no material", "odd"))
    assert failed.why == "region wall has no material; odd"
    language.use("pt_BR")
    try:
        assert open_sweep(tmp_path).notes[-1] == "Gráficos não desenhados (--no-plots)."
        assert failed.why == "a região wall não tem material; odd"
    finally:
        language.use(language.ENGLISH)


def test_the_engines_notes_are_shown(tmp_path: Path) -> None:
    data = json.loads((DATA / "wall_sweep" / "sweep.json").read_text(encoding="utf-8"))
    data["notes"] = ["effective masses of solid not available at point(s) 1: turned"]
    (tmp_path / "sweep.json").write_text(json.dumps(data), encoding="utf-8")
    assert open_sweep(tmp_path).notes[-1] == (
        "Effective masses of solid not available at point(s) 1: turned."
    )


def test_a_point_without_fields_says_how_to_get_them(tmp_path: Path) -> None:
    folder = tmp_path / "point_003"
    shutil.copytree(DATA / "wall_sweep" / "point_003", folder)
    results = open_results(folder)
    assert not results.fields
    assert "formats: [xdmf, vtk]" in results.notes[0] and "does not add vtk" in results.notes[0]
    assert open_results(DATA / "wall_sweep_failed" / "point_001").fields


def test_a_result_without_a_number_does_not_hide_the_sweep(tmp_path: Path) -> None:
    data = json.loads((DATA / "wall_sweep" / "sweep.json").read_text(encoding="utf-8"))
    data["points"][0]["results"][PROBE]["value"] = None
    (tmp_path / "sweep.json").write_text(json.dumps(data), encoding="utf-8")
    first, second = open_sweep(tmp_path).points[:2]
    assert PROBE not in first.results and PROBE in second.results


def test_a_sweep_in_the_units_that_it_is_shown_in() -> None:
    si = open_sweep(DATA / "wall_sweep")
    units = ShownUnits(sweep_manifest(si))
    flow = "boundary.heat.heat_flow.hot_face"
    units.choose(quantities_of(si)[flow], "kW/m^2")
    shown = in_shown_units(si, units)
    assert dict(shown.columns)[PROBE] == "degC" and dict(shown.parameters)["L"] == "mm"
    for before, after in zip(si.points, shown.points, strict=True):
        assert after.results[PROBE] == pytest.approx(before.results[PROBE] - 273.15)
        assert after.results[flow] == pytest.approx(before.results[flow] / 1000)
        assert after.parameters["L"] == pytest.approx(before.parameters["L"] * 1000)
        assert after.parameters["k"] == before.parameters["k"]
        assert after.folder == before.folder
    table = shown.table()
    assert f"{PROBE} [degC]" in table.header and f"{PROBE} [\N{DEGREE SIGN}C]" in table.labels
    plot = sweep_plot(shown, PROBE, "L", "k").plot
    assert (plot.x_unit, plot.y_unit, plot.shift) == ("mm", "degC", 273.15)
    assert sorted(plot.x) == pytest.approx([50, 100, 150, 200])


def test_a_result_in_kelvin_stays_so_where_nothing_says_that_it_is_a_temperature() -> None:
    si = open_sweep(DATA / "wall_morris")  # its points are not there
    assert sweep_manifest(si) == {}
    shown = in_shown_units(si, ShownUnits())
    assert dict(shown.columns)[PROBE] == "K"
    assert shown.points[0].results[PROBE] == si.points[0].results[PROBE]
