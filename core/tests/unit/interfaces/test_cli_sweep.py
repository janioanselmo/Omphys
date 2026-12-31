"""``omphys validate|run --set``, ``omphys sweep`` and the process runner (ADR 0031)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from omphys.application.ports.sweep import PointTask
from omphys.domain.shared import Quantity, UnitError
from omphys.domain.sweep import SweepPoint
from omphys.infrastructure.io.processes import LOG_NAME, ProcessPointRunner
from omphys.interfaces.api import parameter_overrides, sweep
from omphys.interfaces.cli.main import app

runner = CliRunner()

MODEL = """\
schema_version: 1
name: bar
parameters:
  k: 16 W/(m*K)
  L: 1 m
sweep:
  parameters:
    k: [10 W/(m*K), 20 W/(m*K)]
    L: {start: 1 m, stop: 2 m, step: 0.5 m}
geometry:
  space: 1d
  regions: [rod]
  boundaries: [left, right]
  source: {primitive: interval, size: [$L], sides: {left: xmin, right: xmax}}
materials:
  steel: {regions: rod, properties: {thermal_conductivity: $k}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left], temperature: 100 degC}
studies:
  main: {steps: [{type: stationary}]}
"""


@pytest.fixture
def model(tmp_path: Path) -> Path:
    path = tmp_path / "bar.yaml"
    path.write_text(MODEL, encoding="utf-8")
    return path


def test_validate_shows_parameters_and_the_sweep_size(model: Path) -> None:
    result = runner.invoke(app, ["validate", str(model)])
    assert result.exit_code == 0, result.output
    assert "parameters: k = 16 W/(m*K), L = 1 m" in result.stdout
    assert "sweep: 6 point(s): k (2 values) x L (3 values), product" in result.stdout


def test_validate_with_set(model: Path) -> None:
    result = runner.invoke(
        app, ["validate", str(model), "--set", "L = 25 cm", "-s", "k=1 W/(m*K)"]
    )
    assert result.exit_code == 0, result.output
    assert "parameters: k = 1 W/(m*K), L = 0.25 m" in result.stdout


@pytest.mark.parametrize(
    ("option", "expected"),
    [
        ("L", "write name=value"),
        ("L=", "write name=value"),
        ("L=3 bogons", "unknown unit"),
        ("M=3 m", "no parameter 'M' to set"),
        ("L=3 s", "declared in m"),
    ],
)
def test_bad_set_values(model: Path, option: str, expected: str) -> None:
    result = runner.invoke(app, ["validate", str(model), "--set", option])
    assert result.exit_code == 1
    assert expected in result.output


def test_run_with_a_bad_set_value_stops_before_solving(model: Path) -> None:
    result = runner.invoke(app, ["run", str(model), "--set", "L=3 s"])
    assert result.exit_code == 1
    assert "declared in m" in result.output


def test_sweep_without_a_sweep_block(tmp_path: Path) -> None:
    path = tmp_path / "plain.yaml"
    path.write_text(
        MODEL.split("sweep:")[0] + "geometry:" + MODEL.split("geometry:")[1], encoding="utf-8"
    )
    result = runner.invoke(app, ["sweep", str(path)])
    assert result.exit_code == 1
    assert "no sweep block" in result.output


def test_sweep_of_an_invalid_model(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text(MODEL.replace("$k", "$K"), encoding="utf-8")
    result = runner.invoke(app, ["sweep", str(path), "--jobs", "2"])
    assert result.exit_code == 1
    assert "unknown parameter 'K'" in result.output


def test_api_sweep_reports_problems_without_solving(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text(MODEL.replace("step: 0.5 m", "step: -0.5 m"), encoding="utf-8")
    report = sweep(path)
    assert not report.ok
    assert "point from start to stop" in report.problems[0].message


def test_parameter_overrides() -> None:
    assert parameter_overrides({"L": "5 cm", "n": 3, "k": Quantity.parse("1 W/(m*K)")}) == {
        "L": Quantity.parse("5 cm"),
        "n": Quantity.dimensionless(3),
        "k": Quantity.parse("1 W/(m*K)"),
    }
    with pytest.raises(UnitError):
        parameter_overrides({"L": "5 bogons"})


# --------------------------------------------------------------------------- process runner


class ScriptRunner(ProcessPointRunner):
    """Runs a small Python script instead of omphys: writes a manifest, or fails."""

    def command(self, task: PointTask) -> list[str]:
        assert "--set" in super().command(task)
        value = task.point.overrides["L"].si_value
        script = (
            "import json, pathlib, sys\n"
            f"folder = pathlib.Path({str(task.folder)!r})\n"
            f"if {value} > 1.5:\n"
            "    print('too long'); sys.exit(3)\n"
            "folder.joinpath('manifest.json').write_text(json.dumps("
            f"{{'parameters': {{'L': {{'value': {value}, 'unit': 'm'}}}}}}))\n"
        )
        return [sys.executable, "-c", script]


def _tasks(tmp_path: Path, lengths: list[float]) -> list[PointTask]:
    return [
        PointTask(SweepPoint(i, (("L", Quantity.of(v, "m")),)), tmp_path / f"point_{i}")
        for i, v in enumerate(lengths)
    ]


def test_process_runner_builds_omphys_run(tmp_path: Path) -> None:
    (task,) = _tasks(tmp_path, [0.25])
    command = ProcessPointRunner(Path("m.yaml"), 2, [Path("mats")]).command(task)
    assert command[1:] == [
        "-P",
        "-m",
        "omphys",
        "run",
        "m.yaml",
        "-o",
        str(task.folder),
        "--set",
        "L=0.25 m",
        "--materials",
        "mats",
    ]


def test_process_runner_runs_points_at_once(tmp_path: Path) -> None:
    tasks = _tasks(tmp_path, [1.0, 2.0, 0.5])
    outcomes = list(ScriptRunner(Path("m.yaml"), 2).run(tasks))
    by_index = {o.task.point.index: o for o in outcomes}
    assert sorted(by_index) == [0, 1, 2]
    assert by_index[0].ok
    assert by_index[0].manifest == {"parameters": {"L": {"value": 1.0, "unit": "m"}}}
    assert by_index[2].ok
    failed = by_index[1]
    assert not failed.ok
    assert "exited with code 3" in failed.problems[0]
    assert "too long" in failed.problems
    assert (tmp_path / "point_1" / LOG_NAME).is_file()
    assert json.loads((tmp_path / "point_2" / "manifest.json").read_text())["parameters"]


def test_process_runner_needs_a_job() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        ProcessPointRunner(Path("m.yaml"), 0)
