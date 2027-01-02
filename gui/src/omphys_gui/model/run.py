"""Run the model in the engine, as a separate process, and follow it (ADR 0036 §4 and §5).

The GUI never solves in its own process: :mod:`omphys_runner` starts ``omphys run`` (or
``sweep``) ``--progress jsonl`` natively, in the Omphys WSL distribution or in Docker,
as the engine file an installer wrote says or as the user set it. This module holds what
does not need Qt: the engine settings and the engine check. What a run is doing, from its
progress events, is the runner's :class:`omphys_runner.RunProgress`.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import Any

from omphys_gui.model.language import later, tr
from omphys_runner import RunnerConfig, RunProgress, config_from_engine_file, run_command
from omphys_runner.engine import MODES, default_mode
from omphys_runner.engine_file import EngineFile

_VERSION = re.compile(r"(\d+\.\d+(?:\.\d+)?(?:[.\-+]?[0-9A-Za-z.]+)?)")

_PHASES = tuple(
    (re.compile(pattern), text)
    for pattern, text in (
        (r"starting", later("starting")),
        (r"validated (.+)", later("model checked: {0}")),
        (r"meshing", later("making the mesh")),
        (r"mesh: (\d+) cells, (\d+) vertices", later("mesh: {0} cells, {1} vertices")),
        (r"sweep of (\d+) points", later("sweep of {0} points")),
        (r"point (\S+) \(0 to (\d+)\)", later("point {0} (0 to {1})")),
        (r"point (\S+) \(0 to (\d+)\): (\w+)", later("point {0} (0 to {1}): {2}")),
        (r"(.+): step (\d+) of (\d+) \((\w+)\)", later("{0}: step {1} of {2} ({3})")),
        (r"(.+): t = (\S+) of (\S+) s", later("{0}: t = {1} of {2} s")),
        (r"finished", later("finished")),
        (r"failed", later("failed")),
    )
)
"""What the runner says that a run is doing, and its sentence to show."""

_WORDS = {
    "stationary": later("stationary"),
    "transient": later("transient"),
    "eigenfrequency": later("eigenfrequencies"),
    "eigenvalue": later("eigenvalues"),
    "buckling": later("buckling"),
    "done": later("done"),
    "skipped": later("skipped"),
    "failed": later("failed"),
}
"""The last word of some: the type of a step, or how a point ended."""


def progress_text(progress: RunProgress) -> str:
    """Return the line of a run going on in the language in use.

    The runner's own, :attr:`omphys_runner.RunProgress.text`, stays in English.
    """
    said = progress.phase
    for pattern, text in _PHASES:
        if match := pattern.fullmatch(progress.phase):
            *names, last = match.groups() or ("",)
            said = tr(text).format(*names, tr(_WORDS.get(last, last)))
            break
    if progress.residual is None or progress.iteration is None:
        return said
    return tr("{0}; iteration {1}, residual {2:.3g}").format(
        said, progress.iteration, progress.residual
    )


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
        micromamba inside WSL; empty to run ``executable`` directly (the Omphys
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
            msg = tr("processes must be 1 or more, got {0}").format(self.processes)
            raise ValueError(msg)
        if self.jobs < 0:
            msg = tr("jobs must be 0 (automatic) or more, got {0}").format(self.jobs)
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


def computer_memory() -> float | None:
    """Return the memory of this computer, in GB; ``None`` where the system does not tell."""
    try:
        if os.name == "nt":
            import ctypes

            kernel: Any = getattr(ctypes, "windll").kernel32  # noqa: B009 (only on Windows)
            kib = ctypes.c_ulonglong(0)
            if not kernel.GetPhysicallyInstalledSystemMemory(ctypes.byref(kib)):
                return None
            return float(kib.value) / 1024**2
        ask: Any = getattr(os, "sysconf")  # noqa: B009 (not on Windows)
        return float(ask("SC_PAGE_SIZE") * ask("SC_PHYS_PAGES")) / 1024**3
    except (AttributeError, OSError, ValueError):
        return None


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
        return EngineCheck(
            False, "", tr("cannot start the engine: {0}").format(error), tuple(command)
        )
    output = f"{result.stdout or ''}\n{result.stderr or ''}".strip()
    if result.returncode != 0:
        last = output.splitlines()[-1] if output else tr("exit code {0}").format(result.returncode)
        return EngineCheck(False, "", tr("the engine failed: {0}").format(last), tuple(command))
    match = _VERSION.search(result.stdout or output)
    version = match.group(1) if match else ""
    message = (
        tr("engine Omphys {0}").format(version)
        if version
        else tr("engine Omphys (version not read)")
    )
    if version and version != gui_version:
        message += "; " + tr("the GUI has {0}: install the same version in both").format(
            gui_version
        )
    return EngineCheck(True, version, message, tuple(command))
