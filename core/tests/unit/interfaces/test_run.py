"""``omphys run`` and ``api.run`` with fake mesher and solver (no FEM engine needed)."""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from omphys.application.ports.simulation import (
    BoundaryQuantity,
    BoundarySeries,
    FieldSummary,
    MeshedGeometry,
    ProbeSummary,
    PropertyWarning,
    RangeWarning,
    RegionQuantity,
    SimulationError,
    SolveResult,
)
from omphys.domain.model import SimulationModel
from omphys.interfaces import api
from omphys.interfaces.cli.main import app

runner = CliRunner()

MODEL = """\
schema_version: 2
name: slab
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}
materials:
  steel: {regions: bar, properties: {thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left], temperature: 100 degC}
      - {type: temperature, boundaries: [right], temperature: 0 degC}
studies:
  main: {steps: [{type: stationary}]}
"""


class FakeMesher:
    def __init__(self, progress: object = None) -> None:
        self.progress = progress

    def mesh(
        self, model: SimulationModel, source: Mapping[str, Any] | None, base_dir: Path
    ) -> MeshedGeometry:
        assert source is not None
        return MeshedGeometry(None, {"bar": 1}, {"left": 1, "right": 2}, cells=10, vertices=11)


class FakeSolver:
    def __init__(self, progress: object = None) -> None:
        self.progress = progress

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        output_dir.mkdir(parents=True, exist_ok=True)
        xdmf = output_dir / "heat.xdmf"
        xdmf.write_text("", encoding="utf-8")
        steady = FieldSummary("heat", "temperature", "K", 273.15, 373.15)
        transient = FieldSummary("heat", "temperature", "K", 280.0, 300.0, 600.0)
        flows = (
            BoundaryQuantity("main", 1, "heat", "heat_flow", "left", "W/m^2", -1600.0),
            BoundaryQuantity("main", 1, "heat", "heat_flow", "right", "W/m^2", 1600.0),
            BoundaryQuantity("main", 2, "heat", "heat_flow", "right", "W/m^2", 12.5, 600.0),
        )
        return SolveResult((xdmf,), (steady, transient), {"engine": "fake"}, flows)


class FailingSolver:
    def __init__(self, progress: object = None) -> None:
        self.progress = progress

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        msg = "linear solver did not converge"
        raise SimulationError(msg)


@pytest.fixture
def model_file(tmp_path: Path) -> Path:
    path = tmp_path / "slab_case.yaml"
    path.write_text(MODEL, encoding="utf-8")
    return path


@pytest.fixture
def fake_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "GmshMesher", FakeMesher)
    monkeypatch.setattr(api, "FenicsxSolverBackend", FakeSolver)


@pytest.mark.usefixtures("fake_engine")
def test_api_run_writes_to_results_named_after_the_model(model_file: Path) -> None:
    report = api.run(model_file)
    assert report.ok, report.problems
    expected = model_file.parent / "results" / "slab"
    assert report.output_dir == expected
    manifest = json.loads((expected / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["model"]["name"] == "slab"
    assert manifest["mesh"] == {"cells": 10, "vertices": 11}
    assert manifest["engine"] == {"engine": "fake"}
    assert manifest["boundary_quantities"][0] == {
        "study": "main",
        "step": 1,
        "physics": "heat",
        "name": "heat_flow",
        "boundary": "left",
        "unit": "W/m^2",
        "value": -1600.0,
    }
    assert manifest["boundary_quantities"][2]["time"] == 600.0


@pytest.mark.usefixtures("fake_engine")
def test_cli_run_reports_fields_and_output(model_file: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    result = runner.invoke(app, ["run", str(model_file), "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert "ok" in result.stdout
    assert "10 cells, 11 vertices" in result.stdout
    assert "heat.temperature: 273.15 to 373.15 K\n" in result.stdout
    assert "heat.temperature: 280 to 300 K at t = 600 s" in result.stdout
    assert "heat.heat_flow through left: -1600 W/m^2 (main, step 1)\n" in result.stdout
    assert "heat.heat_flow through right: 12.5 W/m^2 at t = 600 s (main, step 2)" in result.stdout
    assert (out / "manifest.json").is_file()


class NotingSolver(FakeSolver):
    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        result = super().solve(model, mesh, output_dir)
        info = {**result.info, "notes": ["no lossless .bp file"]}
        return SolveResult(result.files, result.fields, info, result.boundary_quantities)


def test_cli_run_prints_the_notes_of_the_solver(
    model_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api, "GmshMesher", FakeMesher)
    monkeypatch.setattr(api, "FenicsxSolverBackend", NotingSolver)
    result = runner.invoke(app, ["run", str(model_file), "-o", str(tmp_path / "out")])
    assert result.exit_code == 0, result.output
    assert "    note: no lossless .bp file\n" in result.stdout


class WarningSolver(FakeSolver):
    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        result = super().solve(model, mesh, output_dir)
        warning = RangeWarning(
            "main", 1, "heat", "steel", "thermal_conductivity", ("bar",), "temperature", "K",
            "extrapolated", (300.0, 350.0), 273.15, 373.15,
        )  # fmt: skip
        return SolveResult(
            result.files, result.fields, result.info, result.boundary_quantities, (), (warning,)
        )


def test_cli_run_prints_the_tables_left_and_succeeds(
    model_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api, "GmshMesher", FakeMesher)
    monkeypatch.setattr(api, "FenicsxSolverBackend", WarningSolver)
    out = tmp_path / "out"
    result = runner.invoke(app, ["run", str(model_file), "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert (
        "    warning: heat.temperature 273.15 to 373.15 K in material steel (regions bar) "
        "left the table of thermal_conductivity (300 to 350 K); end values held\n"
    ) in result.stdout
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    [entry] = manifest["warnings"]
    assert entry["kind"] == "extrapolated"


def test_range_lines_say_where_and_when_a_property_is_below_its_least_value() -> None:
    from omphys.interfaces.cli.main import _range_lines

    what = ("thermal_conductivity", ("a", "b"), "W/(m*K)", 0.0, -1.18322, (("x", 0.0),))
    advice = (
        "; there the equations may have several solutions or none, and the result may not be the "
        "one sought; check the expression over the values that its fields take, and the initial "
        "values"
    )
    below = "falls to -1.18322 W/(m*K) in"
    least = "below its least value, 0 W/(m*K)"
    for warning, said in (
        (
            PropertyWarning("s", 1, "heat", "m", *what),
            f"heat.thermal_conductivity {below} material m (regions a, b) at x = 0 m, {least}",
        ),
        (
            PropertyWarning("s", 1, "heat", "", *what, 5.0, 2.0, "diffusion"),
            f"heat.thermal_conductivity {below} source diffusion (regions a, b) at x = 0 m and "
            f"t = 5 s, {least}; it is below since t = 2 s",
        ),
        (
            PropertyWarning("s", 1, "heat", "m", *what, 5.0, 5.0),
            f"heat.thermal_conductivity {below} material m (regions a, b) at x = 0 m and "
            f"t = 5 s, {least}",
        ),
        (
            PropertyWarning("s", 1, "heat", "", *what, condition="convection"),
            f"heat.thermal_conductivity {below} boundary condition convection (boundaries a, b) "
            f"at x = 0 m, {least}",
        ),
        (
            PropertyWarning(
                "s", 1, "p", "m", "nu", ("a",), "", 0.5, 0.6, (("x", 0.0),), 5.0, 2.0, above=True
            ),
            "p.nu rises to 0.6 in material m (regions a) at x = 0 m and t = 5 s, above its "
            "greatest value, 0.5; it is above since t = 2 s",
        ),
    ):
        assert _range_lines([warning]) == [said + advice]


def test_range_lines_name_valid_for_and_the_step_when_there_are_several() -> None:
    from omphys.interfaces.cli.main import _range_lines

    where = ("thermal_conductivity", ("a", "b"), "temperature", "K")
    lines = _range_lines(
        [
            RangeWarning("s", 1, "heat", "m", *where, "outside_valid_for", (0, 1), 2, 3),
            RangeWarning("s", 1, "heat", "m", *where, "outside_valid_for", (1, 1), 2, 3),
            RangeWarning("s", 2, "heat", "m", *where, "extrapolated", (0, 1), -1, 0.5),
            RangeWarning("s", 2, "heat", "", *where, "extrapolated", (0, 1), -1, 0.5, "c"),
        ]
    )
    assert lines == [
        "heat.temperature 2 to 3 K in material m (regions a, b) left the range "
        "thermal_conductivity is given for (0 to 1 K); its value is used all the same "
        "(s, step 1)",
        "heat.temperature 2 to 3 K in material m (regions a, b) left the range "
        "thermal_conductivity is given for (1 K only); its value is used all the same "
        "(s, step 1)",
        "heat.temperature -1 to 0.5 K in material m (regions a, b) left the table of "
        "thermal_conductivity (0 to 1 K); end values held (s, step 2)",
        "heat.temperature -1 to 0.5 K in coupling c (regions a, b) left the table of "
        "thermal_conductivity (0 to 1 K); end values held (s, step 2)",
    ]


def test_cli_run_reports_validation_problems(model_file: Path) -> None:
    text = model_file.read_text(encoding="utf-8").replace(
        "boundaries: [left]", "boundaries: [lft]"
    )
    model_file.write_text(text, encoding="utf-8")
    result = runner.invoke(app, ["run", str(model_file)])
    assert result.exit_code == 1
    assert "unknown boundary lft" in result.stderr
    assert not (model_file.parent / "results").exists()


def test_cli_run_reports_solver_errors(model_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api, "GmshMesher", FakeMesher)
    monkeypatch.setattr(api, "FenicsxSolverBackend", FailingSolver)
    result = runner.invoke(app, ["run", str(model_file)])
    assert result.exit_code == 1
    assert "solving: linear solver did not converge" in result.stderr


@pytest.mark.skipif(
    importlib.util.find_spec("dolfinx") is not None, reason="the FEM engine is installed"
)
def test_cli_run_without_engine_says_how_to_get_it(model_file: Path) -> None:
    result = runner.invoke(app, ["run", str(model_file)])
    assert result.exit_code == 1
    assert "the FEM engine is not available" in result.stderr


@pytest.mark.usefixtures("fake_engine")
def test_cli_run_prints_only_on_the_first_mpi_process(
    model_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from omphys.interfaces.cli import main

    monkeypatch.setattr(main, "_mpi_rank", lambda: 1)
    result = runner.invoke(app, ["run", str(model_file), "-o", str(tmp_path / "out")])
    assert result.exit_code == 0
    assert result.output == ""


def test_boundary_lines_name_the_step_only_when_there_are_several() -> None:
    from omphys.interfaces.cli.main import _boundary_lines

    flow = BoundaryQuantity("main", 1, "heat", "heat_flow", "hot", "W", -2.5)
    assert _boundary_lines([flow]) == ["heat.heat_flow through hot: -2.5 W"]
    assert _boundary_lines([]) == []
    level = BoundaryQuantity("main", 1, "heat", "level", "hot", "K", 300.0)
    every = BoundaryQuantity("main", 1, "heat", "level", None, "K", 310.0)
    assert _boundary_lines([level, every], {"level"}) == [
        "heat.level on hot: 300 K",
        "heat.level in total: 310 K",
    ]


class SeriesSolver(FakeSolver):
    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        result = super().solve(model, mesh, output_dir)
        file = output_dir / "main_heat_boundaries.csv"
        place = ("main", 1, "heat")
        series = (
            BoundarySeries(*place, "heat_flow", "joint", "W", ("a", "b"), file, (0.5,), (1.0,),
                           (1.0,), (3.0,)),
            BoundarySeries(*place, "net_radiation", "left", "W", None, file, (1.0,), (1.0,),
                           (None,), (4.0,)),
        )  # fmt: skip
        return replace(result, boundary_series=series)


def test_boundary_series_go_to_the_manifest(
    model_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api, "GmshMesher", FakeMesher)
    monkeypatch.setattr(api, "FenicsxSolverBackend", SeriesSolver)
    out = tmp_path / "out"
    result = runner.invoke(app, ["run", str(model_file), "-o", str(out)])
    assert result.exit_code == 0, result.output
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    common = {
        "study": "main",
        "step": 1,
        "physics": "heat",
        "unit": "W",
        "file": "main_heat_boundaries.csv",
        "outputs_s": [1.0],
    }
    flow, radiation = manifest["boundary_series"]
    assert flow == {
        **common,
        "name": "heat_flow",
        "boundary": "joint",
        "from": "a",
        "to": "b",
        "times_s": [0.5],
        "intervals_s": [1.0],
        "values": [3.0],
    }
    assert radiation == {
        **common,
        "name": "net_radiation",
        "boundary": "left",
        "times_s": [1.0],
        "values": [4.0],
    }


class LesionSolver(FakeSolver):
    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        result = super().solve(model, mesh, output_dir)
        volumes = (
            RegionQuantity("main", 1, "heat", "lesion_volume", "bar", "m", 0.25, 600.0),
            RegionQuantity("main", 1, "heat", "lesion_volume", None, "m", 0.25, 600.0),
        )
        return replace(result, region_quantities=volumes)


def test_region_quantities_go_to_the_manifest_and_the_report(
    model_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api, "GmshMesher", FakeMesher)
    monkeypatch.setattr(api, "FenicsxSolverBackend", LesionSolver)
    out = tmp_path / "out"
    result = runner.invoke(app, ["run", str(model_file), "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert "heat.lesion_volume in bar: 0.25 m at t = 600 s\n" in result.stdout
    assert "heat.lesion_volume in total: 0.25 m at t = 600 s\n" in result.stdout
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["region_quantities"] == [
        {
            "study": "main",
            "step": 1,
            "physics": "heat",
            "name": "lesion_volume",
            "region": region,
            "unit": "m",
            "value": 0.25,
            "time": 600.0,
        }
        for region in ("bar", None)
    ]


def test_region_lines_name_the_step_only_when_there_are_several() -> None:
    from omphys.interfaces.cli.main import _region_lines

    first = RegionQuantity("main", 1, "bio", "lesion_volume", "liver", "m^3", 2e-6)
    second = RegionQuantity("main", 2, "bio", "lesion_volume", None, "m^3", 3e-6, 60.0)
    assert _region_lines([first]) == ["bio.lesion_volume in liver: 2e-06 m^3"]
    assert _region_lines([first, second]) == [
        "bio.lesion_volume in liver: 2e-06 m^3 (main, step 1)",
        "bio.lesion_volume in total: 3e-06 m^3 at t = 60 s (main, step 2)",
    ]
    assert _region_lines([]) == []


def test_probe_lines_give_points_lines_and_steps() -> None:
    from omphys.interfaces.cli.main import _probe_lines

    point = ProbeSummary("main", 1, "heat", "temperature", "c", "point", "K", 300.5, 300.5, 1)
    line = ProbeSummary("main", 2, "heat", "temperature", "l", "line", "K", 290, 310, 5, 60.0)
    assert _probe_lines([point]) == ["heat.temperature at probe c: 300.5 K"]
    assert _probe_lines([point, line]) == [
        "heat.temperature at probe c: 300.5 K (main, step 1)",
        "heat.temperature at probe l: 290 to 310 K (5 points) at t = 60 s (main, step 2)",
    ]
    assert _probe_lines([]) == []


def test_probe_lines_show_every_component_of_a_vector_field() -> None:
    from omphys.interfaces.cli.main import _probe_lines

    where = ("main", 1, "solid", "displacement")
    point = ProbeSummary(
        *where,
        "tip",
        "point",
        "m",
        -2e-3,
        1e-4,
        1,
        components=(("x", 1e-4, 1e-4), ("y", -2e-3, -2e-3)),
    )
    line = ProbeSummary(
        *where,
        "top",
        "line",
        "m",
        -2e-3,
        1e-4,
        11,
        components=(("x", -1e-4, 1e-4), ("y", -2e-3, 0.0)),
    )
    assert _probe_lines([point, line]) == [
        "solid.displacement at probe tip: x 0.0001, y -0.002 m",
        "solid.displacement at probe top: x -0.0001 to 0.0001, y -0.002 to 0 m (11 points)",
    ]
