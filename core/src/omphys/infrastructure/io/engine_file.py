"""Write the engine file: where the FreeCAD add-on finds the Omphys engine (ADR 0030, §3).

Every installer (the Windows ``Install-Omphys.ps1``, the constructor
``post_install`` on Linux and macOS) records how to reach the engine it
installed in a small JSON file, at a fixed place per operating system
(:func:`default_path`). The engine runner reads it (``omphys_runner.engine_file``,
of which the FreeCAD add-on keeps a copy): the add-on when FreeCAD's own
preferences are empty (preferences win), the GUI for its engine settings.

Schema, version 1 (:data:`SCHEMA_VERSION`)::

    {
        "schema_version": 1,
        "mode": "wsl",  # "native", "wsl" or "docker"
        "version": "1.5.0",  # the Omphys version installed
        "omphys": "/opt/omphys/bin/omphys",
        "gmsh": "/opt/omphys/bin/gmsh",
        "wsl_distribution": "Omphys-1.5.0",  # wsl mode only
        "docker_image": "ghcr.io/janioanselmo/omphys:1.5.0",  # docker mode only
    }

- ``native``: ``omphys`` and ``gmsh`` are **absolute** paths; FreeCAD started
  from a desktop shortcut or Finder does not inherit the shell's ``PATH``.
- ``wsl``: ``omphys`` and ``gmsh`` are paths (or names on the ``PATH``) inside
  the WSL distribution ``wsl_distribution``.
- ``docker``: ``omphys`` and ``gmsh`` are commands inside ``docker_image``.

Keys not listed for a mode are left out. A reader refuses a schema version it
does not know and keys it does not know: a new key means a new schema version.

This module and the add-on's reader are two ends of one contract; the
add-on's tests write with this module and read with theirs.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

SCHEMA_VERSION = 1
"""Version of the engine file's schema; raised whenever a key is added or changes meaning."""

MODES = ("native", "wsl", "docker")
"""How the add-on reaches the engine."""

FILE_NAME = "engine.json"
"""Name of the engine file."""


class EngineFileError(ValueError):
    """The engine file cannot be written as asked."""


@dataclass(frozen=True, slots=True)
class EngineFile:
    """What the engine file records.

    Parameters
    ----------
    mode : str
        One of :data:`MODES`.
    version : str
        The Omphys version installed (``1.0.0``).
    omphys : str, optional
        The ``omphys`` command: absolute in ``native`` mode.
    gmsh : str, optional
        The engine's Gmsh: absolute in ``native`` mode.
    wsl_distribution : str, optional
        The WSL distribution (``wsl`` mode, required there).
    docker_image : str, optional
        The Docker image (``docker`` mode, required there).

    Raises
    ------
    EngineFileError
        If the mode is unknown, a required value is missing or a ``native``
        path is not absolute.
    """

    mode: str
    version: str
    omphys: str = "omphys"
    gmsh: str = "gmsh"
    wsl_distribution: str = ""
    docker_image: str = ""

    def __post_init__(self) -> None:
        """Check the values against the schema."""
        if self.mode not in MODES:
            msg = f"engine mode {self.mode!r} is not one of {MODES}"
            raise EngineFileError(msg)
        if not self.version.strip():
            msg = "the engine file needs the Omphys version"
            raise EngineFileError(msg)
        for key in ("omphys", "gmsh"):
            value = getattr(self, key)
            if not value.strip():
                msg = f"the engine file needs {key!r}"
                raise EngineFileError(msg)
            if self.mode == "native" and not is_absolute(value):
                msg = (
                    f"in native mode {key!r} must be an absolute path, got {value!r}: "
                    "FreeCAD started from a shortcut does not see the shell's PATH"
                )
                raise EngineFileError(msg)
        if self.mode == "wsl" and not self.wsl_distribution.strip():
            msg = "in wsl mode the engine file needs 'wsl_distribution'"
            raise EngineFileError(msg)
        if self.mode == "docker" and not self.docker_image.strip():
            msg = "in docker mode the engine file needs 'docker_image'"
            raise EngineFileError(msg)

    def to_json(self) -> dict[str, object]:
        """Return the JSON object of the schema (keys of other modes left out)."""
        data: dict[str, object] = {
            "schema_version": SCHEMA_VERSION,
            "mode": self.mode,
            "version": self.version,
            "omphys": self.omphys,
            "gmsh": self.gmsh,
        }
        if self.mode == "wsl":
            data["wsl_distribution"] = self.wsl_distribution
        if self.mode == "docker":
            data["docker_image"] = self.docker_image
        return data


def is_absolute(path: str) -> bool:
    """Whether ``path`` is absolute on POSIX or on Windows, whatever system runs this."""
    return PurePosixPath(path).is_absolute() or PureWindowsPath(path).is_absolute()


def default_path(
    platform: str = sys.platform,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    r"""Return where the engine file lives on this operating system.

    Parameters
    ----------
    platform : str, optional
        ``sys.platform``.
    environ : mapping, optional
        The environment (``APPDATA``, ``XDG_CONFIG_HOME``); ``os.environ`` by default.
    home : Path, optional
        The user's home folder; ``Path.home()`` by default.

    Returns
    -------
    Path
        ``%APPDATA%\Omphys\engine.json`` on Windows,
        ``~/Library/Application Support/Omphys/engine.json`` on macOS,
        ``$XDG_CONFIG_HOME/omphys/engine.json`` (``~/.config``) elsewhere.
    """
    env = os.environ if environ is None else environ
    base = Path.home() if home is None else home
    if platform.startswith("win"):
        appdata = env.get("APPDATA", "")
        root = Path(appdata) if appdata else base / "AppData" / "Roaming"
        return root / "Omphys" / FILE_NAME
    if platform == "darwin":
        return base / "Library" / "Application Support" / "Omphys" / FILE_NAME
    config = env.get("XDG_CONFIG_HOME", "")
    return (Path(config) if config else base / ".config") / "omphys" / FILE_NAME


def find_program(
    name: str,
    bin_dir: Path | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> str:
    """Return the absolute path of a program of the running environment.

    Parameters
    ----------
    name : str
        ``omphys`` or ``gmsh``.
    bin_dir : Path, optional
        Where the environment keeps its programs; by default the folder of the
        running Python (``<prefix>/bin`` in a conda environment).
    which : callable, optional
        ``shutil.which``, looked up when the program is not in ``bin_dir``.

    Returns
    -------
    str
        The absolute path.

    Raises
    ------
    EngineFileError
        If the program is found in neither place.
    """
    folder = Path(sys.executable).parent if bin_dir is None else bin_dir
    for candidate in (folder / name, folder / f"{name}.exe"):
        if candidate.is_file():
            return str(candidate.absolute())
    found = which(name)
    if found:
        return str(Path(found).absolute())
    msg = f"cannot find {name!r} next to {sys.executable} or on the PATH; give its path"
    raise EngineFileError(msg)


def write(engine: EngineFile, path: Path | None = None) -> Path:
    """Write the engine file, creating its folder; replace an existing one.

    Parameters
    ----------
    engine : EngineFile
        What to record.
    path : Path, optional
        Where; :func:`default_path` by default.

    Returns
    -------
    Path
        The file written.
    """
    target = default_path() if path is None else path
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(engine.to_json(), indent=2) + "\n"
    partial = target.with_name(target.name + ".partial")
    partial.write_text(text, encoding="utf-8")
    partial.replace(target)  # a reader never sees half a file
    return target
