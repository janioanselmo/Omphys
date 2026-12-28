"""Build the command that runs the Omphys engine as a separate program (ADR 0021, ADR 0036).

Omphys runs as a separate program, in one of three ways:

``native``
    ``omphys`` and ``gmsh`` of the conda environment (Linux, macOS): the
    absolute paths of the engine file, or the names on the ``PATH``.
``wsl``
    On Windows, the default (ADR 0021, answer 5). Two variants:

    - the Omphys WSL distribution (ADR 0030), ``omphys`` on its ``PATH``:
      ``wsl.exe -d Omphys-1.5.0 --cd <folder> -- env PYTHONUNBUFFERED=1 omphys ...``
      (:attr:`RunnerConfig.micromamba` empty, as the engine file sets it);
    - the developer environment that ``scripts/setup-wsl.sh`` creates (the
      default without an engine file):
      ``wsl.exe -d <distro> --cd <folder> -- bash -lc '<micromamba> run -r <root>
      -n omphys omphys ...'``.
``docker``
    The official image (``docker/Dockerfile``), with the working folder
    mounted at ``/work``. On Linux and macOS the container runs as the
    current user (``--user <uid>:<gid>``, :func:`docker_user`), so that it
    can write to the folder and the files it writes belong to that user.

Where the settings come from is the caller's business: the FreeCAD add-on
reads its preferences and the engine file, the GUI its settings and the
engine file (:func:`config_from_engine_file`).

The functions here only build argument lists (and translate the paths the
engine writes back to paths the caller sees); :mod:`omphys_runner.process`
and :mod:`omphys_runner.session` start them.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, fields
from itertools import pairwise
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from .engine_file import EngineFile

MODES = ("native", "wsl", "docker")
"""Ways to run Omphys."""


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
        micromamba inside WSL; ``~/`` means the Linux home folder. Empty: no
        micromamba, ``executable`` and ``gmsh`` are run directly in the
        distribution (the Omphys WSL distribution).
    micromamba_root : str, optional
        micromamba's root prefix inside WSL.
    environment : str, optional
        The conda environment with Omphys.
    docker_image : str, optional
        The Docker image with Omphys.
    docker_user : str, optional
        Who the container runs as (:func:`docker_user`): empty for the
        current user on Linux and macOS and the image's user on Windows;
        :data:`NO_DOCKER_USER` for the image's user everywhere; anything else
        (``1000:1000``, ``omphys``) is passed to ``docker run --user`` as is.
    gmsh : str, optional
        The Gmsh command inside the same environment; the FreeCAD add-on
        meshes with the engine's Gmsh, so FreeCAD needs no Gmsh of its own.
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
    docker_user: str = ""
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


NO_DOCKER_USER = "none"
"""Value of the ``DockerUser`` preference that runs the container as the image's user."""


def docker_user(
    setting: str = "",
    platform: str = sys.platform,
    user_ids: Callable[[], tuple[int, int]] | None = None,
) -> str | None:
    """Return the ``docker run --user`` value, or ``None`` to keep the image's user.

    The image runs as ``omphys`` (uid 1000). On Linux the mounted working
    folder keeps the host's owners and permissions, so a user with another
    uid would get a folder the container cannot write to, or files it cannot
    delete; running the container as the current user avoids both. Its
    entrypoint copes with a uid it does not know (``HOME`` falls back to a
    writable folder in ``/tmp``). Docker Desktop on Windows maps the
    permissions of a mounted folder itself, so nothing is passed there.

    Parameters
    ----------
    setting : str, optional
        :attr:`RunnerConfig.docker_user`: empty for automatic,
        :data:`NO_DOCKER_USER` (any case) for none, anything else as is.
    platform : str, optional
        ``sys.platform``.
    user_ids : callable, optional
        Returns the current ``(uid, gid)``; ``os.getuid`` and ``os.getgid`` by
        default (they exist only on Linux and macOS).

    Returns
    -------
    str or None
        ``"<uid>:<gid>"``, the setting itself, or ``None``.
    """
    value = setting.strip()
    if value.lower() == NO_DOCKER_USER:
        return None
    if value:
        return value
    if platform.startswith("win"):
        return None
    if user_ids is None:
        uid, gid = os.getuid(), os.getgid()  # type: ignore[attr-defined,unused-ignore]
    else:
        uid, gid = user_ids()
    return f"{uid}:{gid}"


def _docker_mount(working_dir: str, platform: str) -> list[str]:
    """Return the ``docker run`` options that mount ``working_dir`` at ``/work``.

    ``-v`` splits its value at each colon, so on Linux and macOS a folder such as
    ``run 12:30`` needs ``--mount``, whose value is a line of comma-separated fields.
    """
    if ":" not in working_dir or platform.startswith("win"):
        return ["-v", f"{working_dir}:/work"]
    source = working_dir.replace('"', '""')
    return ["--mount", f'type=bind,"source={source}",target=/work']


def config_from_engine_file(engine: EngineFile) -> RunnerConfig:
    """Return the configuration an engine file describes (the other settings at their defaults).

    ``wsl`` mode runs the programs directly in the distribution, without micromamba.
    """
    return RunnerConfig(
        mode=engine.mode,
        executable=engine.omphys,
        gmsh=engine.gmsh,
        wsl_distribution=engine.wsl_distribution,
        micromamba="",
        docker_image=engine.docker_image or RunnerConfig().docker_image,
    )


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


def wsl_to_windows(path: str, distribution: str = "") -> str:
    r"""Translate a path WSL wrote into the path Windows sees (:func:`windows_to_wsl` reversed).

    Parameters
    ----------
    path : str
        An absolute Linux path (``/mnt/f/...``, ``/home/...``); other paths are
        returned as they are.
    distribution : str, optional
        The WSL distribution, for paths outside ``/mnt/<drive>``; empty: the
        path is returned as it is.

    Examples
    --------
    >>> wsl_to_windows("/mnt/f/Projects/run/manifest.json")
    'F:\\Projects\\run\\manifest.json'
    >>> wsl_to_windows("/home/me/run", "Omphys")
    '\\\\wsl.localhost\\Omphys\\home\\me\\run'
    """
    if not path.startswith("/"):
        return path
    parts = PurePosixPath(path).parts[1:]
    if len(parts) >= 2 and parts[0] == "mnt" and len(parts[1]) == 1 and parts[1].isalpha():
        return str(PureWindowsPath(f"{parts[1].upper()}:\\", *parts[2:]))
    if not distribution:
        return path
    return str(PureWindowsPath(f"\\\\wsl.localhost\\{distribution}\\", *parts))


def host_path(config: RunnerConfig, path: str, working_dir: str) -> str:
    r"""Return a path the engine wrote (a manifest, a results folder) as the caller sees it.

    Parameters
    ----------
    config : RunnerConfig
        How the engine was reached.
    path : str
        The path as the engine wrote it: relative to the working folder, or
        absolute in the engine's file system.
    working_dir : str
        The working folder, as the caller sees it.

    Returns
    -------
    str
        ``native``: relative paths joined to ``working_dir``. ``wsl``:
        ``/mnt/<drive>/...`` as ``<DRIVE>:\...``, other Linux paths through
        ``\\wsl.localhost\<distribution>``. ``docker``: ``/work/...`` inside
        ``working_dir``.
    """
    if config.mode == "docker":
        posix = PurePosixPath(path)
        if posix.is_absolute():
            if posix == PurePosixPath("/work") or PurePosixPath("/work") in posix.parents:
                return str(Path(working_dir, *posix.relative_to("/work").parts))
            return path
        return str(Path(working_dir, path))
    if config.mode == "wsl":
        if path.startswith("/"):
            return wsl_to_windows(path, config.wsl_distribution)
        return str(PureWindowsPath(working_dir, path)) if working_dir else path
    return path if Path(path).is_absolute() else str(Path(working_dir, path))


def mpirun_program(config: RunnerConfig) -> str:
    """Return the ``mpirun`` of the engine's environment.

    Next to :attr:`RunnerConfig.executable` when it is an absolute Linux or
    macOS path (an engine file's ``native`` mode: a conda environment's
    ``bin``), else ``mpirun`` on the environment's ``PATH``.
    """
    executable = PurePosixPath(config.executable)
    if executable.is_absolute():
        return str(executable.with_name("mpirun"))
    return "mpirun"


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
    config: RunnerConfig,
    program: str,
    arguments: Sequence[str],
    working_dir: str,
    *,
    platform: str = sys.platform,
    user_ids: Callable[[], tuple[int, int]] | None = None,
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
        The working folder, as the caller (FreeCAD, the GUI) sees it.
    platform : str, optional
        ``sys.platform``; decides the Docker ``--user`` (:func:`docker_user`).
    user_ids : callable, optional
        The current ``(uid, gid)``, for :func:`docker_user`; tests pass a fake.

    Returns
    -------
    command : list of str
        The program and its arguments.
    cwd : str or None
        The folder to start it in; ``None`` when the command sets it itself.

    Notes
    -----
    Python output is unbuffered (``PYTHONUNBUFFERED=1``) so that it streams to
    the caller line by line. A Docker container gets a unique ``--name``
    (:func:`container_name` reads it back), so that *Abort* can stop the
    container and not only the ``docker`` client (:func:`stop_container`),
    and on Linux and macOS runs as the current user (:func:`docker_user`).
    """
    if config.mode == "native":
        return [program, *arguments], working_dir
    if config.mode == "docker":
        user = docker_user(config.docker_user, platform, user_ids)
        return [
            "docker",
            "run",
            "--rm",
            "--name",
            f"omphys-{uuid.uuid4().hex[:12]}",
            *(["--user", user] if user else []),
            "-e",
            "PYTHONUNBUFFERED=1",
            *_docker_mount(working_dir, platform),
            "-w",
            "/work",
            config.docker_image,
            program,
            *arguments,
        ], working_dir
    command = ["wsl.exe"]
    if config.wsl_distribution:
        command += ["-d", config.wsl_distribution]
    command += ["--cd", windows_to_wsl(working_dir), "--"]
    if not config.micromamba:
        # The Omphys distribution: the program is on its PATH (or absolute); no shell.
        # Windows variables do not reach WSL, hence ``env``.
        return [*command, "env", "PYTHONUNBUFFERED=1", program, *arguments], None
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
    return [*command, "bash", "-lc", script], None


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
    """Return the configuration as text, for status lines and logs."""
    return {item.name: str(getattr(config, item.name)) for item in fields(RunnerConfig)}
