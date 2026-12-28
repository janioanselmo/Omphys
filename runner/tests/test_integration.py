"""The runner drives the real engine: a run, a run under ``mpirun -n 2``, and a cancelled run.

Needs ``omphys`` with the FEM stack on the ``PATH`` (the CI integration job, or the
conda environment). Not under ``mpirun`` itself: the test starts its own processes. The
last test drives the engine in WSL from Windows; it runs only where ``OMPHYS_TEST_WSL`` names
the distribution.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from dataclasses import replace
from pathlib import Path

import pytest

from omphys_runner.engine import RunnerConfig
from omphys_runner.progress import Done, MeshEnd, ProgressEvent, StepEnd, TimeStep, Validated
from omphys_runner.session import EngineRun, progress_arguments, run_engine

pytestmark = pytest.mark.integration

EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "thermal"
_MPI_VARIABLES = ("PMI_RANK", "PMI_SIZE", "OMPI_COMM_WORLD_SIZE", "MPI_LOCALNRANKS")
UNDER_MPI = any(name in os.environ for name in _MPI_VARIABLES)


def _engine_without_fem_stack(omphys: str) -> bool:
    """True when ``omphys`` lives in this interpreter's environment and it lacks dolfinx.

    ``uv run`` puts the workspace's ``omphys`` on the ``PATH`` even on a machine without the
    FEM stack (Windows, say): the CLI starts but every run ends with code 1. An ``omphys`` from
    another environment (conda, the CI image) is trusted to carry its own stack.
    """
    here = Path(sys.executable).resolve().parent
    if Path(omphys).resolve().parent != here:
        return False
    return importlib.util.find_spec("dolfinx") is None


def _engine() -> RunnerConfig:
    omphys = shutil.which("omphys")
    if omphys is None:
        pytest.skip("no Omphys engine on the PATH")
    if _engine_without_fem_stack(omphys):
        pytest.skip("the omphys on the PATH has no FEM stack (dolfinx)")
    if UNDER_MPI:
        pytest.skip("the runner starts its own processes; not under mpirun")
    return RunnerConfig(mode="native", executable=omphys, timeout=600)


def _model(tmp_path: Path, example: str, name: str = "modelo ção.yaml") -> str:
    shutil.copy(EXAMPLES / example / "model.yaml", tmp_path / name)
    return name


def test_a_serial_run_reports_progress_and_its_manifest(tmp_path: Path) -> None:
    config = _engine()
    model = _model(tmp_path, "ramped_wall")
    events: list[ProgressEvent] = []
    outcome = run_engine(
        config,
        progress_arguments("run", model, "resultados"),
        str(tmp_path),
        on_event=events.append,
    )
    assert outcome.ok, outcome
    assert not outcome.invalid
    names = [type(e).__name__ for e in events]
    assert names[:4] == ["Start", "Validated", "MeshStart", "MeshEnd"]
    assert sum(isinstance(e, TimeStep) for e in events) == 120
    assert isinstance(events[-1], Done)
    assert outcome.manifest == str(tmp_path / "resultados" / "manifest.json")
    manifest = json.loads(Path(outcome.manifest).read_text(encoding="utf-8"))
    assert manifest["model"]["name"] == "ramped_wall"
    files = [f for e in events if isinstance(e, StepEnd) for f in e.files]
    assert files and all((tmp_path / f).is_file() for f in files)


def test_a_run_under_mpirun_gives_one_stream(tmp_path: Path) -> None:
    config = _engine()
    if shutil.which("mpirun") is None:
        pytest.skip("no mpirun")
    model = _model(tmp_path, "steel_wall")
    events: list[ProgressEvent] = []
    outcome = run_engine(
        config,
        progress_arguments("run", model, "r"),
        str(tmp_path),
        processes=2,
        on_event=events.append,
    )
    assert outcome.ok, outcome
    assert outcome.command[1:3] == ("-n", "2")
    # Only rank 0 writes: one start, one done.
    assert sum(type(e).__name__ == "Start" for e in events) == 1
    assert sum(isinstance(e, Done) for e in events) == 1
    assert Path(outcome.manifest or "").is_file()


def test_a_sweep_gives_its_summary(tmp_path: Path) -> None:
    config = _engine()
    model = _model(tmp_path, "wall_sweep")
    outcome = run_engine(config, progress_arguments("sweep", model, "varredura"), str(tmp_path))
    assert outcome.ok, outcome
    assert outcome.manifest == str(tmp_path / "varredura" / "sweep.json")
    assert Path(outcome.manifest).is_file()


def _alive(marker: str) -> list[str]:
    """Processes whose command line holds ``marker`` (only this test's: the name is unique)."""
    found = subprocess.run(["pgrep", "-f", marker], capture_output=True, text=True, check=False)
    return found.stdout.split()


@pytest.mark.skipif(shutil.which("pgrep") is None, reason="needs pgrep")
def test_cancelling_an_mpi_run_stops_every_process(tmp_path: Path) -> None:
    config = _engine()
    if shutil.which("mpirun") is None:
        pytest.skip("no mpirun")
    marker = f"cancel_{uuid.uuid4().hex}"
    model = _model(tmp_path, "ramped_wall", f"{marker}.yaml")
    run = EngineRun(config, progress_arguments("run", model), str(tmp_path), processes=2)
    seen: list[ProgressEvent] = []
    cancelled = False
    for item in run.start():
        if isinstance(item, ProgressEvent):
            seen.append(item)
            # Events already written still arrive after the cancel: look at the processes once.
            if not cancelled and isinstance(item, Validated | MeshEnd):
                assert len(_alive(marker)) >= 2  # mpirun and its ranks
                run.cancel()
                cancelled = True
    outcome = run.wait(120)
    assert outcome.process.cancelled
    assert not outcome.crashed and not outcome.ok
    assert not any(isinstance(e, Done) for e in seen)
    assert _alive(marker) == []


# --------------------------------------------------------------------- through wsl.exe (Windows)
WSL_DISTRIBUTION = os.environ.get("OMPHYS_TEST_WSL", "")
"""A WSL distribution with the developer environment (``scripts/setup-wsl.sh``) to test with."""

WSL_ENGINES = {
    "micromamba": RunnerConfig(mode="wsl", wsl_distribution=WSL_DISTRIBUTION),
    # As the installer's engine file: the programs run directly, without a shell.
    "direct": RunnerConfig(mode="wsl", wsl_distribution=WSL_DISTRIBUTION, micromamba=""),
}


def _wsl_processes() -> dict[int, tuple[int, str]]:
    """Return the processes in the distribution: parent and command line by process id."""
    listed = subprocess.run(
        ["wsl.exe", "-d", WSL_DISTRIBUTION, "--", "ps", "-eo", "pid=,ppid=,args=", "-ww"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    rows = (line.split(None, 2) for line in listed.stdout.splitlines())
    return {int(row[0]): (int(row[1]), row[2]) for row in rows if len(row) == 3}


def _tree(marker: str) -> dict[int, str]:
    """Return the processes whose command line holds ``marker``, and all they started."""
    table = _wsl_processes()
    found = {pid for pid, (_, args) in table.items() if marker in args}
    while more := {pid for pid, (parent, _) in table.items() if parent in found} - found:
        found |= more
    return {pid: table[pid][1] for pid in found}


def _long_model(folder: Path, name: str) -> str:
    text = (EXAMPLES / "ramped_wall" / "model.yaml").read_text(encoding="utf-8")
    assert "step: 5 s" in text
    (folder / name).write_text(text.replace("step: 5 s", "step: 0.005 s"), encoding="utf-8")
    return name


def _until_time_steps(run: EngineRun) -> None:
    for item in run.start():
        if isinstance(item, TimeStep):
            return
    pytest.fail(f"the run ended before its first time step: {run.wait()}")


@pytest.mark.skipif(
    sys.platform != "win32" or not WSL_DISTRIBUTION,
    reason="needs Windows and OMPHYS_TEST_WSL, a WSL distribution with the engine",
)
@pytest.mark.parametrize("engine", list(WSL_ENGINES))
def test_cancelling_an_mpi_run_through_wsl_leaves_nothing_in_linux(
    tmp_path: Path, engine: str
) -> None:
    config = WSL_ENGINES[engine]
    if engine == "direct":
        home = "~/micromamba/envs/omphys/bin/omphys"
        found = subprocess.run(
            ["wsl.exe", "-d", WSL_DISTRIBUTION, "--", "bash", "-lc", f"echo {home}"],
            capture_output=True,
            encoding="utf-8",
            check=True,
        )
        config = replace(config, executable=found.stdout.strip())
    other_name, marker = (f"{kind}_{uuid.uuid4().hex}" for kind in ("other", "cancel"))
    other = EngineRun(
        config,
        progress_arguments("run", _long_model(tmp_path, f"{other_name}.yaml"), "other"),
        str(tmp_path),
    )
    run = EngineRun(
        config,
        progress_arguments("run", _long_model(tmp_path, f"{marker}.yaml"), "cancelled"),
        str(tmp_path),
        processes=2,
    )
    try:
        _until_time_steps(other)
        _until_time_steps(run)
        mine, others = _tree(marker), _tree(other_name)
        assert sum("omphys run" in args for args in mine.values()) >= 3  # mpirun and two ranks
        assert any("hydra_pmi_proxy" in args for args in mine.values())  # MPICH's own process
        run.cancel()
        assert run.wait(60).process.cancelled
        deadline = time.monotonic() + 10
        while left := {p: a for p, (_, a) in _wsl_processes().items() if mine.get(p) == a}:
            assert time.monotonic() < deadline, left
        assert not _tree(marker)
        assert other.running  # another run, started the same way, goes on
        assert _tree(other_name).keys() == others.keys()
    finally:
        run.cancel()
        other.cancel()
        other.wait(60)
