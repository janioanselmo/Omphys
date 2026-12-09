"""Build the command that runs Omphys outside FreeCAD (ADR 0021).

Omphys runs as a separate program, in one of three ways:

``native``
    ``omphys`` on the ``PATH`` (Linux, macOS: the conda environment's).
``wsl``
    On Windows, the default (ADR 0021, answer 5): the environment that
    ``scripts/setup-wsl.sh`` creates, through
    ``wsl.exe -d <distro> --cd <folder> -- bash -lc '<micromamba> run -r <root>
    -n omphys omphys ...'``.
``docker``
    The official image (``docker/Dockerfile``), with the working folder
    mounted at ``/work``.

The functions here only build argument lists; :mod:`omphys_freecad.tasks`
starts them. Nothing here needs FreeCAD.
"""

from __future__ import annotations

import shlex
import subprocess
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, fields
from itertools import pairwise
from pathlib import PureWindowsPath
from typing import Any

MODES = ("native", "wsl", "docker")
"""Ways to run Omphys."""

PARAMETER_GROUP = "User parameter:BaseApp/Preferences/Mod/Omphys"
"""Where FreeCAD keeps the add-on's preferences."""


def default_mode(platform: str = sys.platform) -> str:
    """``wsl`` on Windows, ``native`` elsewhere."""
    return "wsl" if platform.startswith("win") else "native"


@dataclass(frozen=True, slots=True)
class RunnerConfig:
    """How to reach Omphys.

    Parameters
    ----------
    mode : str, optional
        One of :data:`MODES`; by default :func:`default_mode`.
    executable : str, optional
        The Omphys command inside the environment.
    wsl_distribution : str, optional
        WSL distribution (``wsl -l -v``); empty for the default one.
    micromamba : str, optional
        micromamba inside WSL; ``~/`` means the Linux home folder.
    micromamba_root : str, optional
        micromamba's root prefix inside WSL.
    environment : str, optional
        The conda environment with Omphys.
    docker_image : str, optional
        The Docker image with Omphys.
    gmsh : str, optional
        The Gmsh command inside the same environment; the add-on meshes with
        the engine's Gmsh, so FreeCAD needs no Gmsh of its own.
    timeout : float, optional
        Seconds after which a run is stopped; 0 waits for ever.
    """

    mode: str = default_mode()
    executable: str = "omphys"
    wsl_distribution: str = ""
    micromamba: str = "~/.local/bin/micromamba"
    micromamba_root: str = "~/micromamba"
    environment: str = "omphys"
    docker_image: str = "omphys"
    gmsh: str = "gmsh"
    timeout: float = 0.0

    def __post_init__(self) -> None:
        """Check the mode and the timeout."""
        if self.mode not in MODES:
            msg = f"runner mode {self.mode!r} is not one of {MODES}"
            raise ValueError(msg)
        if self.timeout < 0:
            msg = f"runner timeout must be 0 (none) or positive, got {self.timeout}"
            raise ValueError(msg)


def config_from_parameters(parameters: Any) -> RunnerConfig:
    """Read a :class:`RunnerConfig` from FreeCAD preferences.

    Parameters
    ----------
    parameters : Any
        A FreeCAD parameter group (``FreeCAD.ParamGet(PARAMETER_GROUP)``), or
        anything with ``GetString(name, default)``. Keys are the field names
        of :class:`RunnerConfig` in CamelCase (``Mode``, ``WslDistribution``...);
        all are strings, ``Timeout`` too (in seconds).

    Returns
    -------
    RunnerConfig
        Empty or missing preferences keep the defaults.

    Raises
    ------
    ValueError
        If ``Timeout`` is not a number, or a value is not allowed.
    """
    defaults = RunnerConfig()
    values: dict[str, Any] = {}
    for item in fields(RunnerConfig):
        key = "".join(part.capitalize() for part in item.name.split("_"))
        default = getattr(defaults, item.name)
        text = str(parameters.GetString(key, str(default))).strip() or str(default)
        values[item.name] = float(text) if isinstance(default, float) else text
    return RunnerConfig(**values)


def windows_to_wsl(path: str) -> str:
    r"""Translate a Windows path into the path WSL sees.

    Examples
    --------
    >>> windows_to_wsl(r"F:\Projects\Omphys\run")
    '/mnt/f/Projects/Omphys/run'
    >>> windows_to_wsl(r"\\wsl.localhost\Ubuntu\home\me\run")
    '/home/me/run'
    >>> windows_to_wsl("/home/me/run")
    '/home/me/run'
    """
    if path.startswith("/"):
        return path
    windows = PureWindowsPath(path)
    parts = windows.parts
    if windows.drive.startswith("\\\\"):
        # \\wsl$\<distro>\... or \\wsl.localhost\<distro>\...: a path inside WSL.
        host = windows.drive.lstrip("\\").split("\\")[0].lower()
        if host in {"wsl$", "wsl.localhost"}:
            return "/" + "/".join(parts[1:])
        msg = f"cannot reach the network path {path!r} from WSL"
        raise ValueError(msg)
    if not windows.drive:
        msg = f"expected an absolute Windows path, got {path!r}"
        raise ValueError(msg)
    drive = windows.drive.rstrip(":").lower()
    return "/".join([f"/mnt/{drive}", *parts[1:]])


def _shell_word(word: str) -> str:
    """Quote a word for bash, keeping a leading ``~/`` as the home folder."""
    if word.startswith("~/"):
        return '"$HOME"/' + shlex.quote(word[2:])
    return shlex.quote(word)


def omphys_command(
    config: RunnerConfig, arguments: Sequence[str], working_dir: str
) -> tuple[list[str], str | None]:
    """Build the command that runs ``omphys <arguments>`` in ``working_dir``.

    See :func:`engine_command`, with the program ``config.executable``.
    """
    return engine_command(config, config.executable, arguments, working_dir)


def gmsh_command(
    config: RunnerConfig, arguments: Sequence[str], working_dir: str
) -> tuple[list[str], str | None]:
    """Build the command that runs the engine's Gmsh (``config.gmsh``) in ``working_dir``."""
    return engine_command(config, config.gmsh, arguments, working_dir)


def engine_command(
    config: RunnerConfig, program: str, arguments: Sequence[str], working_dir: str
) -> tuple[list[str], str | None]:
    """Build the command that runs ``program <arguments>`` in Omphys's environment.

    Parameters
    ----------
    config : RunnerConfig
        How to reach Omphys.
    program : str
        A program of the environment (``omphys``, ``gmsh``).
    arguments : sequence of str
        Its arguments, with paths relative to ``working_dir``
        (e.g. ``["run", "model.yaml", "-o", "results"]``).
    working_dir : str
        The solver's working folder, as FreeCAD sees it.

    Returns
    -------
    command : list of str
        The program and its arguments.
    cwd : str or None
        The folder to start it in; ``None`` when the command sets it itself.

    Notes
    -----
    Python output is unbuffered (``PYTHONUNBUFFERED=1``) so that it streams to
    the task panel line by line. A Docker container gets a unique ``--name``
    (:func:`container_name` reads it back), so that *Abort* can stop the
    container and not only the ``docker`` client (:func:`stop_container`).
    """
    if config.mode == "native":
        return [program, *arguments], working_dir
    if config.mode == "docker":
        return [
            "docker",
            "run",
            "--rm",
            "--name",
            f"omphys-{uuid.uuid4().hex[:12]}",
            "-e",
            "PYTHONUNBUFFERED=1",
            "-v",
            f"{working_dir}:/work",
            "-w",
            "/work",
            config.docker_image,
            program,
            *arguments,
        ], working_dir
    script = " ".join(
        [
            "PYTHONUNBUFFERED=1",
            _shell_word(config.micromamba),
            "run",
            "-r",
            _shell_word(config.micromamba_root),
            "-n",
            shlex.quote(config.environment),
            shlex.quote(program),
            *(shlex.quote(argument) for argument in arguments),
        ]
    )
    command = ["wsl.exe"]
    if config.wsl_distribution:
        command += ["-d", config.wsl_distribution]
    command += ["--cd", windows_to_wsl(working_dir), "--", "bash", "-lc", script]
    return command, None


def container_name(command: Sequence[str]) -> str | None:
    """Return the ``--name`` of a ``docker run`` command, or ``None`` for other commands."""
    if len(command) < 2 or command[0] != "docker" or command[1] != "run":
        return None
    for flag, value in pairwise(command):
        if flag == "--name":
            return value
    return None


def stop_container(
    name: str,
    run: Callable[..., Any] = subprocess.run,
    timeout: float = 30.0,
) -> list[list[str]]:
    """Stop a container: ``docker stop``, then ``docker rm -f`` if it still exists.

    Parameters
    ----------
    name : str
        The container's name (:func:`container_name`).
    run : callable, optional
        ``subprocess.run``; tests pass a fake.
    timeout : float, optional
        Seconds allowed to each ``docker`` command.

    Returns
    -------
    list of list of str
        The commands run, in order.
    """
    done: list[list[str]] = []

    def call(command: list[str]) -> int:
        done.append(command)
        try:
            result = run(command, capture_output=True, text=True, timeout=timeout, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return 1
        return int(result.returncode)

    call(["docker", "stop", "--time", "10", name])
    # Started with --rm, a stopped container is gone; if inspect still finds it, force it.
    if call(["docker", "inspect", "--format", "{{.State.Running}}", name]) == 0:
        call(["docker", "rm", "-f", name])
    return done


def run_arguments(model_file: str = "model.yaml", results: str = "results") -> list[str]:
    """Arguments of ``omphys`` that solve a model into a results folder."""
    return ["run", model_file, "-o", results]


def validate_arguments(model_file: str = "model.yaml") -> list[str]:
    """Arguments of ``omphys`` that check a model without solving it."""
    return ["validate", model_file]


def mesh_arguments(geo_file: str = "mesh.geo") -> list[str]:
    """Arguments of ``gmsh`` that run a ``.geo`` script (it meshes and saves) and exit."""
    return [geo_file, "-parse_and_exit"]


def describe(config: RunnerConfig) -> Mapping[str, str]:
    """Return the configuration as text, for the status lines of the task panel."""
    return {item.name: str(getattr(config, item.name)) for item in fields(RunnerConfig)}
