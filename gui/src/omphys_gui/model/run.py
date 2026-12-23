"""Run the model in the engine, as a separate process, and follow it (ADR 0036 §4 and §5).

The GUI never solves in its own process: :mod:`omphys_runner` starts ``omphys run`` (or
``sweep``) ``--progress jsonl`` natively, in the ``Omphys`` WSL distribution or in Docker,
as the engine file an installer wrote says or as the user set it. This module holds what
does not need Qt: the engine settings, the engine check and :class:`RunProgress`, which
turns the progress events into a phase, a fraction and the latest residual.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import Any

from omphys_runner import RunnerConfig, config_from_engine_file, run_command
from omphys_runner.engine import MODES, default_mode
from omphys_runner.engine_file import EngineFile
from omphys_runner.progress import (
    CouplingIteration,
    Done,
    MeshEnd,
    MeshStart,
    NewtonIteration,
    PointEnd,
    PointStart,
    ProgressEvent,
    RunError,
    RunWarning,
    StepEnd,
    StepStart,
    SweepStart,
    TimeStep,
    Validated,
)

_VERSION = re.compile(r"(\d+\.\d+(?:\.\d+)?(?:[.\-+]?[0-9A-Za-z.]+)?)")


@dataclass(frozen=True, slots=True)
class EngineSettings:
    """How the GUI reaches the engine (saved between sessions).

    Parameters
    ----------
    use_engine_file : bool, optional
        Use the engine file an installer wrote (ADR 0030 §3) when there is one.
    mode : str, optional
        ``native``, ``wsl`` or ``docker`` (when the engine file is not used).
    executable : str, optional
        The ``omphys`` command in the engine's environment.
    wsl_distribution : str, optional
        WSL distribution; empty for the default one.
    micromamba : str, optional
        micromamba inside WSL; empty to run ``executable`` directly (the ``Omphys``
        distribution).
    environment : str, optional
        The conda environment of the engine (with micromamba).
    docker_image : str, optional
        The engine's Docker image.
    processes : int, optional
        MPI processes of a run; 1 runs ``omphys`` alone.
    jobs : int, optional
        Points of a sweep solved at once (``--jobs``); 0 chooses by the machine
        (:func:`default_jobs`).
    """

    use_engine_file: bool = True
    mode: str = field(default_factory=default_mode)
    executable: str = "omphys"
    wsl_distribution: str = ""
    micromamba: str = "~/.local/bin/micromamba"
    environment: str = "omphys"
    docker_image: str = "omphys"
    processes: int = 1
    jobs: int = 0

    def __post_init__(self) -> None:
        """Check the mode and the processes."""
        if self.mode not in MODES:
            msg = f"engine mode {self.mode!r} is not one of {MODES}"
            raise ValueError(msg)
        if self.processes < 1:
            msg = f"processes must be 1 or more, got {self.processes}"
            raise ValueError(msg)
        if self.jobs < 0:
            msg = f"jobs must be 0 (automatic) or more, got {self.jobs}"
            raise ValueError(msg)

    def to_dict(self) -> dict[str, Any]:
        """Return the settings as plain values (for the settings store)."""
        return asdict(self)

    @classmethod
    def from_dict(cls, values: Mapping[str, Any]) -> EngineSettings:
        """Read settings saved by :meth:`to_dict`; unknown keys and bad values are dropped."""
        default = cls()
        kept: dict[str, Any] = {}
        for item in fields(cls):
            if item.name not in values:
                continue
            value = values[item.name]
            wanted = type(getattr(default, item.name))
            try:
                if wanted is bool:
                    kept[item.name] = value if isinstance(value, bool) else str(value) == "true"
                else:
                    kept[item.name] = wanted(value)
            except (TypeError, ValueError):
                continue
        try:
            return replace(default, **kept)
        except ValueError:
            return default


def most_jobs() -> int:
    """Return how many sweep points this machine may solve at once: its whole cores.

    Each point keeps one core busy. The system counts two threads per core on most machines, so
    half its count is taken; more points than cores make every one of them slower.
    """
    return max((os.cpu_count() or 1) // 2, 1)


def default_jobs() -> int:
    """Return how many sweep points to solve at once unless told: half the cores.

    The other half is left for the user's work, and memory grows with each point.
    """
    return max(most_jobs() // 2, 1)


def sweep_plan(settings: EngineSettings, points: int) -> tuple[int, int]:
    """Return the points solved at once and the MPI processes of a sweep.

    The engine does not take both. A number of points chosen by the user wins; with the
    automatic one, MPI processes asked for solve one point after another.

    Examples
    --------
    >>> sweep_plan(EngineSettings(processes=4), points=12)
    (1, 4)
    >>> sweep_plan(EngineSettings(jobs=1, processes=4), points=12)
    (1, 4)
    >>> sweep_plan(EngineSettings(), points=1)
    (1, 1)
    """
    if settings.jobs == 0 and settings.processes > 1:
        return 1, settings.processes
    jobs = min(settings.jobs or default_jobs(), most_jobs(), max(points, 1))
    return jobs, settings.processes if jobs == 1 else 1


def runner_config(settings: EngineSettings, engine: EngineFile | None) -> RunnerConfig:
    """Return the runner configuration: the engine file if asked and found, else the settings."""
    if settings.use_engine_file and engine is not None:
        return config_from_engine_file(engine)
    return RunnerConfig(
        mode=settings.mode,
        executable=settings.executable,
        wsl_distribution=settings.wsl_distribution,
        micromamba=settings.micromamba,
        environment=settings.environment,
        docker_image=settings.docker_image,
    )


@dataclass(frozen=True, slots=True)
class EngineCheck:
    """What ``omphys --version`` in the engine said.

    Parameters
    ----------
    ok : bool
        Whether the engine answered.
    version : str
        The engine's Omphys version, when it answered.
    message : str
        One line for the user (and a warning when the versions differ, ADR 0036 §4).
    command : tuple of str
        The command that was run.
    """

    ok: bool
    version: str
    message: str
    command: tuple[str, ...] = ()


def check_engine(
    config: RunnerConfig,
    working_dir: str | Path,
    gui_version: str,
    *,
    run: Callable[..., Any] = subprocess.run,
    timeout: float = 120.0,
) -> EngineCheck:
    """Ask the engine for its version, as the add-on's *Check engine* does.

    Parameters
    ----------
    config : RunnerConfig
        How to reach the engine.
    working_dir : str or Path
        A folder the engine can see (the model's).
    gui_version : str
        The Omphys version of the GUI's own process; a different engine version is
        reported (forms and validation follow the GUI's modules).
    run : callable, optional
        ``subprocess.run``; tests pass a fake.
    timeout : float, optional
        Seconds to wait (a first WSL or Docker start can take a while).

    Returns
    -------
    EngineCheck
        Never raises for an engine that cannot be started: ``ok`` is ``False``.
    """
    command, cwd = run_command(config, ["--version"], str(working_dir))
    try:
        result = run(command, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as error:
        return EngineCheck(False, "", f"cannot start the engine: {error}", tuple(command))
    output = f"{result.stdout or ''}\n{result.stderr or ''}".strip()
    if result.returncode != 0:
        last = output.splitlines()[-1] if output else f"exit code {result.returncode}"
        return EngineCheck(False, "", f"the engine failed: {last}", tuple(command))
    match = _VERSION.search(result.stdout or output)
    version = match.group(1) if match else ""
    message = f"engine Omphys {version or '(version not read)'}"
    if version and version != gui_version:
        message += f"; the GUI has {gui_version}: install the same version in both"
    return EngineCheck(True, version, message, tuple(command))


@dataclass(slots=True)
class RunProgress:
    """The state of a run, from its progress events (format version 1).

    ``fraction`` goes from 0 to 1: the steps of the studies share it equally, a transient
    step by its time, a sweep by its points done; meshing and validation are its start.
    """

    phase: str = "starting"
    fraction: float = 0.0
    steps: int = 1
    step: int = 0
    points: int = 0
    points_done: int = 0
    residual: float | None = None
    iteration: int | None = None
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    done: Done | None = None
    _step_fraction: float = 0.0

    def update(self, event: ProgressEvent) -> None:
        """Take one event into the state."""
        if isinstance(event, Validated):
            self.phase = f"validated {event.model}"
        elif isinstance(event, MeshStart):
            self.phase = "meshing"
        elif isinstance(event, MeshEnd):
            self.phase = f"mesh: {event.cells} cells, {event.vertices} vertices"
        elif isinstance(event, SweepStart):
            self.points = event.points
            self.phase = f"sweep of {event.points} points"
        elif isinstance(event, PointStart):
            self.points = event.points
            self.phase = _point(event)
        elif isinstance(event, PointEnd):
            self.points_done += 1
            self.phase = f"{_point(event)}: {event.status}"
        elif isinstance(event, StepStart):
            self.steps = max(event.steps, 1)
            self.step = event.step
            self._step_fraction = 0.0
            self.phase = f"{event.study}: step {event.step} of {event.steps} ({event.kind})"
        elif isinstance(event, TimeStep):
            if event.count:
                self._step_fraction = event.index / event.count
            elif event.t_end:
                self._step_fraction = event.t / event.t_end
            self.phase = f"{event.study}: t = {event.t:.6g} of {event.t_end:.6g}"
        elif isinstance(event, NewtonIteration | CouplingIteration):
            self.iteration = event.iteration
            self.residual = event.residual
        elif isinstance(event, StepEnd):
            self._step_fraction = 1.0
            self.files.extend(str(name) for name in event.files)
        elif isinstance(event, RunWarning):
            self.warnings.append(event.message)
        elif isinstance(event, RunError):
            self.errors.append(event.message)
        elif isinstance(event, Done) and event.point is None:  # a sweep point's run ends too
            self.done = event
            self.phase = "finished" if event.ok else "failed"
            self.fraction = 1.0 if event.ok else self.fraction
            return
        self.fraction = self._estimate()

    def _estimate(self) -> float:
        if self.points:
            return min(self.points_done / self.points, 1.0)
        if self.step == 0:
            return 0.0
        done = (self.step - 1 + min(max(self._step_fraction, 0.0), 1.0)) / self.steps
        return min(max(done, self.fraction), 1.0)

    @property
    def text(self) -> str:
        """One line for the status: the phase and the latest residual."""
        if self.residual is not None and self.iteration is not None:
            return f"{self.phase}; iteration {self.iteration}, residual {self.residual:.3g}"
        return self.phase


def _point(event: PointStart | PointEnd) -> str:
    """Name a sweep point by its number, from 0 as in its folder and the sweep's table."""
    number = "?" if event.point is None else str(event.point)
    return f"point {number} (0 to {event.points - 1})"
