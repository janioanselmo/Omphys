"""The runner drives the engine image through a real Docker (``docker`` mode).

Runs only where ``OMPHYS_TEST_DOCKER`` names the image, on Linux or macOS (the ``FreeCAD``
workflow, with the published image)::

    OMPHYS_TEST_DOCKER=ghcr.io/janioanselmo/omphys:latest \
        uv run pytest -m integration runner/tests/test_docker.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from omphys_runner.engine import RunnerConfig, container_name
from omphys_runner.progress import Done, TimeStep
from omphys_runner.session import EngineRun, RunOutcome, progress_arguments, run_engine

IMAGE = os.environ.get("OMPHYS_TEST_DOCKER", "")
"""The engine image to test with, already pulled."""

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        sys.platform == "win32" or not IMAGE,
        reason="needs Docker on Linux or macOS and OMPHYS_TEST_DOCKER, the engine image",
    ),
]

EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "thermal"
CONFIG = RunnerConfig(mode="docker", docker_image=IMAGE, timeout=600)

FOLDERS = {"space and accents": "caso de condução térmica", "colon": "caso 12:30"}
"""Working folders whose names a mount must carry through."""


def _work(tmp_path: Path, name: str, example: str) -> Path:
    """A working folder only its owner can enter, as ``tempfile.mkdtemp`` makes FreeCAD's."""
    folder = tmp_path / name
    folder.mkdir(mode=0o700)
    shutil.copy(EXAMPLES / example / "model.yaml", folder / "modelo ção.yaml")
    return folder


def _run(folder: Path, processes: int = 1) -> RunOutcome:
    lines: list[str] = []
    outcome = run_engine(
        CONFIG,
        progress_arguments("run", "modelo ção.yaml", "resultados ção"),
        str(folder),
        processes=processes,
        on_output=lambda line: lines.append(line.text),
    )
    assert outcome.ok, (outcome, lines)
    return outcome


def _assert_steel_wall(outcome: RunOutcome, folder: Path) -> None:
    """The closed form of the wall: 200 degC, k / L in series with h to air at 20 degC."""
    assert outcome.manifest == str(folder / "resultados ção" / "manifest.json")
    manifest: dict[str, Any] = json.loads(Path(outcome.manifest).read_text(encoding="utf-8"))
    flow = 180.0 / (0.1 / 14.9 + 1 / 50.0) * 0.2 * 0.2  # W, outward positive
    flows = {item["boundary"]: item["value"] for item in manifest["boundary_quantities"]}
    assert flows["cooled_face"] == pytest.approx(flow, rel=1e-6)
    assert flows["hot_face"] == pytest.approx(-flow, rel=1e-6)


def _assert_mine(folder: Path) -> None:
    """Every file belongs to the current user, who can change and delete all of them."""
    written = list((folder / "resultados ção").rglob("*"))
    assert written
    for path in [folder / "resultados ção", *written]:
        status = path.stat()
        assert (status.st_uid, status.st_gid) == (os.getuid(), os.getgid()), path  # type: ignore[attr-defined,unused-ignore]
        assert os.access(path, os.R_OK | os.W_OK), path
    shutil.rmtree(folder)
    assert not folder.exists()


@pytest.mark.parametrize("name", FOLDERS.values(), ids=list(FOLDERS))
def test_a_run_gives_the_closed_form_and_files_of_the_user(tmp_path: Path, name: str) -> None:
    folder = _work(tmp_path, name, "steel_wall")
    _assert_steel_wall(_run(folder), folder)
    _assert_mine(folder)


def test_a_run_with_two_mpi_processes(tmp_path: Path) -> None:
    folder = _work(tmp_path, "dois processos", "steel_wall")
    _assert_steel_wall(_run(folder, processes=2), folder)
    _assert_mine(folder)


def _containers(name: str) -> str:
    listed = subprocess.run(
        ["docker", "ps", "--all", "--quiet", "--filter", f"name={name}"],
        capture_output=True,
        text=True,
        check=True,
    )
    return listed.stdout.strip()


@pytest.mark.parametrize("processes", [1, 2])
def test_cancelling_stops_and_removes_the_container(tmp_path: Path, processes: int) -> None:
    folder = _work(tmp_path, "cancelado", "ramped_wall")
    model = folder / "modelo ção.yaml"
    text = model.read_text(encoding="utf-8")
    assert "step: 5 s" in text
    model.write_text(text.replace("step: 5 s", "step: 0.005 s"), encoding="utf-8")
    run = EngineRun(
        CONFIG, progress_arguments("run", model.name), str(folder), processes=processes
    )
    name = container_name(run.command)
    assert name is not None
    try:
        for item in run.start():
            if isinstance(item, TimeStep):
                break
            assert not isinstance(item, Done)
        else:
            pytest.fail(f"the run ended before its first time step: {run.wait()}")
        assert _containers(name)
        start = time.monotonic()
        run.cancel()
        outcome = run.wait(60)
        seconds = time.monotonic() - start
        print(f"cancelled in {seconds:.1f} s")
        assert outcome.process.cancelled
        assert not _containers(name)
        # Docker waits 10 s for a program that ignores its signal, then kills it.
        assert seconds < 8
    finally:
        run.cancel()
        run.wait(60)
