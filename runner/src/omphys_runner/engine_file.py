"""Read the engine file: where the Omphys engine was installed (ADR 0030, §3).

Every Omphys installer writes a small JSON file saying how to reach the
engine it installed (``omphys engine-file write``, in the core:
``omphys.infrastructure.io.engine_file`` documents the schema). The FreeCAD
add-on reads it when FreeCAD's ``Mode`` preference is empty, and the GUI reads
it for its engine settings (:func:`omphys_runner.engine.config_from_engine_file`).

Schema version 1, keys:

``schema_version``
    ``1``.
``mode``
    ``native``, ``wsl`` or ``docker``.
``version``
    The Omphys version installed (``0.1.0``).
``omphys``, ``gmsh``
    The engine's programs: absolute paths in ``native`` mode; paths or names
    inside the distribution (``wsl``) or the image (``docker``).
``wsl_distribution``
    ``wsl`` mode only (required there).
``docker_image``
    ``docker`` mode only (required there).

The runner cannot import Omphys (it runs in FreeCAD's Python, ADR 0021), so
this reader is written again here with the standard library; a test writes
with the core and reads with this module, so the two cannot drift apart
unnoticed.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

SCHEMA_VERSION = 1
"""The schema version this reader understands."""

MODES = ("native", "wsl", "docker")
"""How the engine is reached."""

FILE_NAME = "engine.json"
"""Name of the engine file."""

_REQUIRED = ("schema_version", "mode", "version", "omphys", "gmsh")
_BY_MODE = {"native": (), "wsl": ("wsl_distribution",), "docker": ("docker_image",)}


class EngineFileError(ValueError):
    """The engine file exists but cannot be used; the message says why and where."""


@dataclass(frozen=True, slots=True)
class EngineFile:
    """What the engine file says.

    Parameters
    ----------
    mode : str
        One of :data:`MODES`.
    version : str
        The Omphys version installed.
    omphys : str
        The ``omphys`` command (absolute in ``native`` mode).
    gmsh : str
        The engine's Gmsh (absolute in ``native`` mode).
    wsl_distribution : str, optional
        The WSL distribution (``wsl`` mode).
    docker_image : str, optional
        The Docker image (``docker`` mode).
    path : str, optional
        The file it was read from, for messages.
    """

    mode: str
    version: str
    omphys: str
    gmsh: str
    wsl_distribution: str = ""
    docker_image: str = ""
    path: str = ""


def default_path(
    platform: str = sys.platform,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    r"""Return where the installers write the engine file on this system.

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


def _absolute(path: str) -> bool:
    return PurePosixPath(path).is_absolute() or PureWindowsPath(path).is_absolute()


def parse(data: object, source: str = "engine file") -> EngineFile:
    """Check a decoded engine file against the schema.

    Parameters
    ----------
    data : object
        The decoded JSON.
    source : str, optional
        Where it came from, for messages.

    Returns
    -------
    EngineFile
        The values.

    Raises
    ------
    EngineFileError
        On anything the schema does not allow, with ``source`` in the message.
    """

    def fail(problem: str) -> EngineFileError:
        return EngineFileError(f"{source}: {problem}")

    if not isinstance(data, dict):
        raise fail("expected a JSON object")
    schema = data.get("schema_version")
    if schema != SCHEMA_VERSION or isinstance(schema, bool):
        raise fail(
            f"schema_version {schema!r} is not {SCHEMA_VERSION}; "
            "this program is older or newer than the installer that wrote it"
        )
    mode = data.get("mode")
    if mode not in MODES:
        raise fail(f"mode {mode!r} is not one of {', '.join(MODES)}")
    allowed = (*_REQUIRED, *_BY_MODE[mode])
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        raise fail(f"unknown key(s) for mode {mode}: {', '.join(unknown)}")
    values: dict[str, str] = {}
    for key in allowed[1:]:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise fail(f"{key!r} must be a non-empty string, got {value!r}")
        values[key] = value.strip()
    if mode == "native":
        for key in ("omphys", "gmsh"):
            if not _absolute(values[key]):
                raise fail(
                    f"in native mode {key!r} must be an absolute path, got {values[key]!r} "
                    "(a program started from a shortcut does not see the shell's PATH)"
                )
    return EngineFile(**values, path=source)


def read(path: Path | None = None) -> EngineFile | None:
    """Read the engine file.

    Parameters
    ----------
    path : Path, optional
        The file; :func:`default_path` by default.

    Returns
    -------
    EngineFile or None
        ``None`` when there is no file (no installer ran: the defaults apply).

    Raises
    ------
    EngineFileError
        If the file exists but cannot be read, is not JSON or breaks the schema.
    """
    target = default_path() if path is None else path
    if not target.is_file():
        return None
    try:
        text = target.read_text(encoding="utf-8")
    except OSError as error:
        msg = f"{target}: cannot read the engine file: {error}"
        raise EngineFileError(msg) from error
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        msg = f"{target}: not valid JSON (line {error.lineno}, column {error.colno}): {error.msg}"
        raise EngineFileError(msg) from error
    return parse(data, str(target))
