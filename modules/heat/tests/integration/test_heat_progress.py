"""``--progress jsonl`` on real runs (ADR 0036 §5, M0 PR 4): every line parses, one stream.

A stationary wall with radiation (Newton's method) and a transient wall with a fixed
step (Crank-Nicolson, radiation too) are solved in this process with
``api.progress_stream``: under ``mpirun -n 2`` only rank 0 writes. Serially, the same
models are also run as ``python -m omphys run --progress jsonl`` and, when ``mpirun`` is
on the PATH, as ``mpirun -n 2 python -m omphys run --progress jsonl``: standard error has
exactly one stream (one ``start``, one ``done``).
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.progress import EVENT_NAMES, PROGRESS_VERSION
from omphys.interfaces.api import progress_stream, run

pytestmark = pytest.mark.integration

WALL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [wall]
  boundaries: [left, right]
  source: {{primitive: interval, size: [10 cm], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 1 cm}}
materials:
  brick:
    regions: wall
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 800 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: left, temperature: 800 K}}
      - {{type: radiation, boundaries: right, emissivity: 0.9, ambient_temperature: 280 K}}
    initial: {{temperature: 300 K}}
studies:
  main: {{steps: [{step}]}}
"""

STATIONARY = WALL.format(name="progress_steady", step="{type: stationary}")
TRANSIENT = WALL.format(
    name="progress_transient",
    step="{type: transient, span: {end: 40 s, step: 10 s}, scheme: crank_nicolson}",
)
TIME_STEPS = 4


def parse(text: str) -> list[dict[str, Any]]:
    """Every line of a progress stream as an event; fails on a line that is not one."""
    events = [json.loads(line) for line in text.splitlines() if line.strip()]
    for event in events:
        assert event["progress"] == PROGRESS_VERSION
        assert event["event"] in EVENT_NAMES
        assert isinstance(event["elapsed_s"], float | int)
    return events


def events_only(text: str) -> list[dict[str, Any]]:
    """The events of a standard error that may also carry other lines (MPI, PETSc)."""
    return parse("\n".join(line for line in text.splitlines() if line.startswith('{"progress"')))


def check_stationary(events: list[dict[str, Any]]) -> None:
    names = [e["event"] for e in events]
    assert names[:4] == ["start", "validated", "mesh_start", "mesh_end"]
    assert names[-2:] == ["step_end", "done"]
    assert names.count("step_start") == 1
    [start] = [e for e in events if e["event"] == "step_start"]
    assert start["kind"] == "stationary"
    assert (start["study"], start["step"], start["physics"]) == ("main", 1, ["heat"])
    newton = [e for e in events if e["event"] == "newton_iteration"]
    assert 2 <= len(newton) <= 12
    assert newton[0]["iteration"] == 0
    assert newton[-1]["residual"] < newton[0]["residual"]
    assert all(e["study"] == "main" and e["physics"] == ["heat"] for e in newton)
    assert "time_step" not in names
    done = events[-1]
    assert done["ok"] is True
    assert Path(done["manifest"]).name == "manifest.json"


def check_transient(events: list[dict[str, Any]]) -> None:
    names = [e["event"] for e in events]
    assert names[-2:] == ["step_end", "done"]
    [start] = [e for e in events if e["event"] == "step_start"]
    assert start["kind"] == "transient"
    assert (start["t_start"], start["t_end"], start["time_steps"]) == (0.0, 40.0, TIME_STEPS)
    steps = [e for e in events if e["event"] == "time_step"]
    assert [(e["index"], e["count"]) for e in steps] == [
        (i, TIME_STEPS) for i in range(1, TIME_STEPS + 1)
    ]
    assert [e["t"] for e in steps] == pytest.approx([10.0, 20.0, 30.0, 40.0])
    assert all(e["dt"] == pytest.approx(10.0) for e in steps)
    # Newton's method runs at every time step, before the step is reported.
    first = names.index("time_step")
    assert "newton_iteration" in names[names.index("step_start") : first]
    [end] = [e for e in events if e["event"] == "step_end"]
    assert any(name.endswith(".xdmf") for name in end["files"])
    assert events[-1]["ok"] is True


@pytest.mark.parametrize(
    ("name", "text", "check"),
    [("steady", STATIONARY, check_stationary), ("transient", TRANSIENT, check_transient)],
)
def test_progress_stream_in_process(
    name: str,
    text: str,
    check: Callable[[list[dict[str, Any]]], None],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    from mpi4py import MPI

    buffer = io.StringIO()
    report = run(write_model(name, text), shared_dir / name, progress=progress_stream(buffer))
    assert report.ok, [str(p) for p in report.problems]
    if MPI.COMM_WORLD.rank != 0:
        assert buffer.getvalue() == ""  # only rank 0 writes
        return
    check(parse(buffer.getvalue()))


def _command(model: Path, output: Path) -> list[str]:
    run_args = ["run", str(model), "-o", str(output), "--progress", "jsonl"]
    return [sys.executable, "-m", "omphys", *run_args]


def _serial_only() -> None:
    from mpi4py import MPI

    if MPI.COMM_WORLD.size > 1:
        pytest.skip("starts its own processes: run serially")


@pytest.mark.parametrize(
    ("name", "text", "check"),
    [("steady", STATIONARY, check_stationary), ("transient", TRANSIENT, check_transient)],
)
def test_cli_progress_jsonl(
    name: str,
    text: str,
    check: Callable[[list[dict[str, Any]]], None],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    _serial_only()
    model = write_model(name, text)
    done = subprocess.run(
        _command(model, shared_dir / "serial"),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env={**os.environ, "OMP_NUM_THREADS": "1"},
    )
    assert done.returncode == 0, done.stderr
    check(parse(done.stderr))  # nothing but events on standard error
    assert "results in" in done.stdout  # the human report is unchanged


@pytest.mark.parametrize(
    ("name", "text", "check"),
    [("steady", STATIONARY, check_stationary), ("transient", TRANSIENT, check_transient)],
)
def test_cli_progress_jsonl_under_mpirun_is_one_stream(
    name: str,
    text: str,
    check: Callable[[list[dict[str, Any]]], None],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    _serial_only()
    mpirun = shutil.which("mpirun")
    if mpirun is None:
        pytest.skip("mpirun is not on the PATH")
    model = write_model(name, text)
    done = subprocess.run(
        [mpirun, "-n", "2", *_command(model, shared_dir / "parallel")],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env={**os.environ, "OMP_NUM_THREADS": "1"},
    )
    assert done.returncode == 0, done.stderr
    events = events_only(done.stderr)
    names = [e["event"] for e in events]
    assert names.count("start") == 1
    assert names.count("done") == 1
    check(events)
    manifest = json.loads(Path(events[-1]["manifest"]).read_text(encoding="utf-8"))
    assert manifest["engine"]["processes"] == 2
