"""``PointRunner`` adapter: several points of a sweep at once, each in its own process (ADR 0031).

Each point runs as ``python -m omphys run <model> -o <folder> --set name=value ...``,
a separate serial process, so the engine (dolfinx, PETSc, MPI) starts clean in
each and a crash stays in its point. At most ``jobs`` run at once; the output
of each goes to ``run.log`` in its folder. Every process should get its own
core: on a shared machine keep ``jobs`` below the free cores.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import IO

from omphys.application.ports.sweep import PointOutcome, PointTask
from omphys.domain.shared import Quantity
from omphys.domain.sweep import quantity_text
from omphys.infrastructure.freecad.recompute import CACHE_VARIABLE
from omphys.infrastructure.io.manifest import JsonManifestReader

LOG_NAME = "run.log"
MANIFEST_NAME = "manifest.json"
_POLL_S = 0.2
_TAIL_LINES = 20

SERIAL_ENVIRONMENT = {
    "OMP_NUM_THREADS": "1",
    "OPENBLAS_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
}
"""Threads per process, unless the user set them: ``jobs`` processes share the cores."""


def set_option(name: str, value: Quantity) -> str:
    """``name=value`` for ``--set``, with the value in SI at full precision."""
    return f"{name}={quantity_text(value)}"


class ProcessPointRunner:
    """Solve up to ``jobs`` points at once, each in a serial ``omphys run`` process.

    Parameters
    ----------
    model : Path
        The model file.
    jobs : int
        Most processes at once (at least 1).
    material_folders : iterable of Path, optional
        Passed on as ``--materials``.
    """

    def __init__(self, model: Path, jobs: int, material_folders: Iterable[Path] = ()) -> None:
        if jobs < 1:
            msg = f"jobs must be at least 1, got {jobs}"
            raise ValueError(msg)
        self._model = model
        self._jobs = jobs
        self._materials = tuple(material_folders)

    def command(self, task: PointTask) -> list[str]:
        """Return the command line of one point."""
        python = [sys.executable, "-P", "-m", "omphys"]  # -P: no module of the current folder
        command = [*python, "run", str(self._model), "-o", str(task.folder)]
        for name, value in task.point.values:
            command += ["--set", set_option(name, value)]
        for folder in self._materials:
            command += ["--materials", str(folder)]
        return command

    def run(self, tasks: Sequence[PointTask]) -> Iterator[PointOutcome]:
        """Start the points, at most ``jobs`` at once; yield each outcome as it ends."""
        with tempfile.TemporaryDirectory(
            prefix="omphys-sweep-", ignore_cleanup_errors=True
        ) as shared:  # points with the same geometry recompute it once (ADR 0067)
            environment = {**SERIAL_ENVIRONMENT, CACHE_VARIABLE: shared, **os.environ}
            yield from self._run(tasks, environment)

    def _run(
        self, tasks: Sequence[PointTask], environment: Mapping[str, str]
    ) -> Iterator[PointOutcome]:
        waiting = list(tasks)
        running: list[tuple[PointTask, subprocess.Popen[bytes], IO[bytes]]] = []
        try:
            while waiting or running:
                while waiting and len(running) < self._jobs:
                    task = waiting.pop(0)
                    task.folder.mkdir(parents=True, exist_ok=True)
                    log: IO[bytes] = (task.folder / LOG_NAME).open("wb")
                    process = subprocess.Popen(
                        self.command(task), stdout=log, stderr=subprocess.STDOUT, env=environment
                    )
                    running.append((task, process, log))
                ended = [entry for entry in running if entry[1].poll() is not None]
                if not ended:
                    time.sleep(_POLL_S)
                    continue
                for entry in ended:
                    running.remove(entry)
                    finished, child, stream = entry
                    stream.close()
                    yield _outcome(finished, child.returncode)
        finally:
            for _, child, stream in running:  # interrupted: stop what is still running
                child.terminate()
                child.wait()
                stream.close()


def _outcome(task: PointTask, code: int) -> PointOutcome:
    """Return the outcome of a finished process: its manifest, or the end of its log."""
    manifest = JsonManifestReader().read(task.folder / MANIFEST_NAME) if code == 0 else None
    if manifest is not None:
        return PointOutcome(task, manifest)
    log = task.folder / LOG_NAME
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    tail = [line for line in lines[-_TAIL_LINES:] if line.strip()]
    reason = f"omphys run exited with code {code}; see {log}"
    return PointOutcome(task, None, (reason, *tail))
