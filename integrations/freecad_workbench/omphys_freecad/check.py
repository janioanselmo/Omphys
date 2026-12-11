"""*Check engine*: is the Omphys engine reachable, and does its version match the add-on.

Runs ``omphys --version`` and ``omphys modules`` the way a solve would run
them (same runner configuration: native, WSL or Docker) and warns when the
add-on and the engine differ in major or minor version: the add-on writes
the model file the engine reads, so the two move together (ADR 0030, §3.4).

Nothing here needs FreeCAD; :mod:`omphys_freecad.commands` shows the report.
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from omphys_freecad import __version__
from omphys_freecad._runner.engine_file import EngineFile
from omphys_freecad._runner.process import ProcessResult, run_process
from omphys_freecad.runner import (
    RunnerConfig,
    container_name,
    omphys_command,
    stop_container,
)

TIMEOUT_S = 300.0
"""Seconds allowed to each command (a first WSL start or a Docker pull can be slow)."""

_VERSION = re.compile(r"omphys\s+(\S+)")
_RELEASE = re.compile(r"(\d+)\.(\d+)")


def release(version: str) -> tuple[int, int] | None:
    """Return ``(major, minor)`` of a version (``0.1.2`` → ``(0, 1)``), or ``None``."""
    match = _RELEASE.match(version.strip())
    return (int(match[1]), int(match[2])) if match else None


def version_warning(addon: str, engine: str) -> str | None:
    """Return a warning when the add-on and the engine differ in major or minor version."""
    ours, theirs = release(addon), release(engine)
    if ours is None or theirs is None:
        return f"cannot compare the versions: add-on {addon!r}, engine {engine!r}"
    if ours != theirs:
        return (
            f"the add-on is {addon} and the engine is {engine}: install versions with the "
            "same major.minor (the add-on writes the model file the engine reads)"
        )
    return None


@dataclass(slots=True)
class EngineCheck:
    """What *Check engine* found.

    Attributes
    ----------
    engine_version : str
        What ``omphys --version`` reported; empty if it did not run.
    lines : list of str
        Everything to show, in order (commands and their output).
    warnings : list of str
        Problems that do not stop a run (version mismatch, a module with problems).
    errors : list of str
        Problems that stop a run (the engine cannot be started).
    """

    engine_version: str = ""
    lines: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Whether the engine answered (warnings allowed)."""
        return not self.errors


def check_engine(
    config: RunnerConfig,
    *,
    engine: EngineFile | None = None,
    addon_version: str = __version__,
    working_dir: str | None = None,
    popen: Callable[..., Any] | None = None,
    timeout: float = TIMEOUT_S,
) -> EngineCheck:
    """Run ``omphys --version`` and ``omphys modules`` and compare the versions.

    Parameters
    ----------
    config : RunnerConfig
        How to reach the engine (as for a solve).
    engine : EngineFile, optional
        The engine file, if one was read: its version is compared too.
    addon_version : str, optional
        The add-on's version.
    working_dir : str, optional
        Folder to run in; the system's temporary folder by default.
    popen : callable, optional
        The process factory; tests pass a fake.
    timeout : float, optional
        Seconds allowed to each command.

    Returns
    -------
    EngineCheck
        The report.
    """
    folder = tempfile.gettempdir() if working_dir is None else working_dir
    check = EngineCheck()
    if engine is not None:
        check.lines.append(f"Engine file: {engine.path} ({engine.mode}, Omphys {engine.version})")
    check.lines.append(f"Add-on {addon_version}; runner mode {config.mode}")

    def run(arguments: list[str]) -> tuple[ProcessResult, list[str]]:
        try:
            command, cwd = omphys_command(config, arguments, folder)
        except ValueError as error:
            check.lines.append(f"Error: {error}")
            return ProcessResult(1), []
        check.lines.append("$ " + " ".join(command))
        output: list[str] = []
        name = container_name(command)
        result = run_process(
            command,
            cwd,
            lambda line: output.append(line.rstrip("\r\n")),
            timeout=timeout,
            popen=popen,
            on_stop=(lambda: stop_container(name)) if name is not None else None,
        )
        check.lines.extend(output)
        return result, output

    result, output = run(["--version"])
    found = next((m[1] for m in map(_VERSION.search, output) if m), "")
    if not result.ok or not found:
        how = "timed out" if result.timed_out else f"exit code {result.code}"
        check.errors.append(
            f"the engine did not answer `omphys --version` ({how}); check the runner "
            "preferences or the engine file, or install the engine"
        )
        return check
    check.engine_version = found
    warning = version_warning(addon_version, found)
    if warning:
        check.warnings.append(warning)
    if engine is not None and engine.version != found:
        check.warnings.append(
            f"the engine file says Omphys {engine.version} but the engine is {found}; "
            "run the installer again (or `omphys engine-file write`)"
        )
    result, _ = run(["modules"])
    if not result.ok:
        check.warnings.append(
            f"`omphys modules` reported problems (exit code {result.code}); see above"
        )
    return check


MODULE_HINTS = {
    "bio": (
        "omphys-bio joins the engine with the release after Omphys 0.1.0: update the engine "
        "(run the installer of a newer release), or install omphys-bio in its environment"
    ),
}
"""What to do when the engine lacks a module, for modules that need more than an install."""


def engine_physics(lines: list[str]) -> set[str]:
    """Physics types ``omphys modules`` lists under *Physics interfaces*."""
    found: set[str] = set()
    inside = False
    for line in lines:
        text = line.rstrip()
        if text.startswith("Physics interfaces:"):
            inside = True
            continue
        if inside:
            if not text.startswith("    ") or text.startswith("      "):
                if text and not text.startswith(" "):
                    inside = False
                continue
            found.add(text.split()[0])
    return found


def missing_modules(needed: tuple[tuple[str, str], ...], lines: list[str]) -> list[str]:
    """Return one error per module physics the model uses and the engine lacks.

    Parameters
    ----------
    needed : tuple of (str, str)
        ``(module, physics type)`` pairs (:attr:`Translation.modules`).
    lines : list of str
        The output of ``omphys modules``.

    Returns
    -------
    list of str
        Empty when the engine has every physics.
    """
    available = engine_physics(lines)
    errors = []
    for module, physics in needed:
        if physics in available:
            continue
        hint = MODULE_HINTS.get(module, f"install omphys-{module} in the engine's environment")
        errors.append(
            f"the Omphys engine has no physics {physics} (module {module}, package "
            f"omphys-{module}); {hint}. `omphys modules` lists what the engine has"
        )
    return errors
