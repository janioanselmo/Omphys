"""How the add-on reaches the Omphys engine: FreeCAD's preferences over the engine runner.

The commands themselves (native, WSL, Docker), the engine file and the process
runner live in the engine runner shared with the Omphys GUI (``omphys-runner``,
ADR 0036 §5); the add-on keeps a copy of it in :mod:`omphys_freecad._runner`
(``scripts/vendor_runner.py`` writes it, a test checks it is identical), because
nothing can be installed into FreeCAD's Python without the Addon Manager.

What is FreeCAD's own is here: the preferences (:data:`PARAMETER_GROUP`) and
how they meet the engine file an installer wrote
(:mod:`omphys_freecad._runner.engine_file`): :func:`config_from_parameters`.
The names of the engine module are re-exported, for the add-on's modules.
Nothing here needs FreeCAD.
"""

from __future__ import annotations

from dataclasses import fields
from typing import Any

from omphys_freecad._runner.engine import (
    MODES,
    NO_DOCKER_USER,
    RunnerConfig,
    config_from_engine_file,
    container_name,
    default_mode,
    describe,
    docker_user,
    engine_command,
    gmsh_command,
    mesh_arguments,
    omphys_command,
    run_arguments,
    stop_container,
    validate_arguments,
    windows_to_wsl,
)
from omphys_freecad._runner.engine_file import EngineFile

__all__ = [
    "MODES",
    "NO_DOCKER_USER",
    "NO_MICROMAMBA",
    "PARAMETER_GROUP",
    "RunnerConfig",
    "config_from_engine_file",
    "config_from_parameters",
    "container_name",
    "default_mode",
    "describe",
    "docker_user",
    "engine_command",
    "gmsh_command",
    "mesh_arguments",
    "omphys_command",
    "parameter_key",
    "run_arguments",
    "stop_container",
    "validate_arguments",
    "windows_to_wsl",
]

PARAMETER_GROUP = "User parameter:BaseApp/Preferences/Mod/Omphys"
"""Where FreeCAD keeps the add-on's preferences."""

NO_MICROMAMBA = "none"
"""Value of the ``Micromamba`` preference that runs the engine without micromamba."""


def parameter_key(name: str) -> str:
    """Return the preference name of a field (``wsl_distribution``: ``WslDistribution``)."""
    return "".join(part.capitalize() for part in name.split("_"))


def config_from_parameters(parameters: Any, engine: EngineFile | None = None) -> RunnerConfig:
    """Read a :class:`RunnerConfig` from FreeCAD preferences and the engine file.

    Parameters
    ----------
    parameters : Any
        A FreeCAD parameter group (``FreeCAD.ParamGet(PARAMETER_GROUP)``), or
        anything with ``GetString(name, default)``. Keys are the field names
        of :class:`RunnerConfig` in CamelCase (:func:`parameter_key`: ``Mode``,
        ``WslDistribution``...); all are strings, ``Timeout`` too (in seconds).
        ``Micromamba`` set to :data:`NO_MICROMAMBA` runs without micromamba.
    engine : EngineFile, optional
        The engine file an installer wrote (:func:`omphys_freecad._runner.engine_file.read`).

    Returns
    -------
    RunnerConfig
        Preferences win. When the ``Mode`` preference is empty and there is an
        engine file, the file gives the starting values and each non-empty
        preference still replaces its own; when ``Mode`` is set, the engine
        file is ignored. Empty or missing preferences keep the starting
        values (the defaults without an engine file).

    Raises
    ------
    ValueError
        If ``Timeout`` is not a number, or a value is not allowed.
    """
    mode = str(parameters.GetString(parameter_key("mode"), "")).strip()
    base = config_from_engine_file(engine) if engine is not None and not mode else RunnerConfig()
    values: dict[str, Any] = {}
    for item in fields(RunnerConfig):
        start = getattr(base, item.name)
        text = str(parameters.GetString(parameter_key(item.name), "")).strip()
        if not text:
            values[item.name] = start
        elif isinstance(start, float):
            values[item.name] = float(text)
        elif item.name == "micromamba" and text.lower() == NO_MICROMAMBA:
            values[item.name] = ""
        else:
            values[item.name] = text
    return RunnerConfig(**values)
