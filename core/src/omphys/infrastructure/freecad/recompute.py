"""Run FreeCAD, as a separate program, to recompute a document with other cells (ADR 0067, §2).

Only when a value differs from the one in the file. ``freecadcmd`` works on a copy, in a
temporary folder, with the script of :mod:`~omphys.infrastructure.freecad.recompute_script`;
the copy that it saves is read like any other document.

FreeCAD fails in silence, so nothing is taken for granted here: the script must have
written its result, and every cell must read back as the value asked for. The state of the
objects and the faces of the binders are checked when the copy is read.
"""

from __future__ import annotations

import atexit
import contextlib
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from omphys.domain.shared import Quantity
from omphys.infrastructure.freecad.cells import Cell, content_of, is_read_back, shown
from omphys.infrastructure.freecad.document import FreeCadDocument, read_document
from omphys.infrastructure.freecad.errors import FreeCadError

EXECUTABLE_VARIABLE = "OMPHYS_FREECADCMD"
"""Environment variable with the path of ``freecadcmd``."""

TIMEOUT_VARIABLE = "OMPHYS_FREECAD_TIMEOUT"
"""Environment variable with the time limit of one recomputation, in s."""

CACHE_VARIABLE = "OMPHYS_FREECAD_CACHE"
"""Environment variable with a folder of recomputed copies shared by the processes of a sweep."""

DEFAULT_TIMEOUT_S = 600.0
_GRACE_S = 10
"""What a process gets, after the limit, to end by itself before it is stopped."""

_SCRIPT = Path(__file__).with_name("recompute_script.py")
_SCRIPT_COPY = "omphys_recompute.py"
_SOURCE, _OUTPUT, _RESULT, _LOG = "source.FCStd", "output.FCStd", "result.json", "freecad.log"
_TAIL_LINES = 8
_NOT_PASSED = re.compile(r"PYTHON|PMI|MPI|OMPI|PRTE|HYD|MPIEXEC", re.IGNORECASE)
"""Start of the variables that FreeCAD does not get: those of our Python and of ``mpirun``."""


@dataclass(frozen=True, slots=True)
class Change:
    """A cell to set, and its new value."""

    cell: Cell
    value: Quantity

    def __str__(self) -> str:
        """Return ``alias = value``."""
        return f"{self.cell.alias} = {shown(self.value)}"


@dataclass(frozen=True, slots=True)
class Recomputed:
    """A document recomputed by FreeCAD.

    Parameters
    ----------
    document : FreeCadDocument
        The copy, read.
    program : str
        Version of the FreeCAD that ran.
    lifeless : tuple of str
        Names of the objects whose add-on it did not load: their shapes are the earlier ones.
    """

    document: FreeCadDocument
    program: str
    lifeless: tuple[str, ...]


def recompute(document: FreeCadDocument, changes: Sequence[Change]) -> Recomputed:
    """Return a document with some cells changed; a copy made before for the same values serves.

    Raises
    ------
    FreeCadError
        If FreeCAD is not found, fails, takes too long, or a cell does not have its value.
    """
    executable = find_freecad()
    data = document.path.read_bytes()
    cells = sorted((c.cell.sheet, c.cell.address, content_of(c.value)) for c in changes)
    key = json.dumps([hashlib.sha256(data).hexdigest(), str(executable), cells])
    kept = _cache_folder() / hashlib.sha256(key.encode()).hexdigest()[:32]
    # Its own name, so that messages show it.
    output = kept / document.path.name
    if not output.is_file():
        with tempfile.TemporaryDirectory(
            prefix="omphys-freecad-", ignore_cleanup_errors=True
        ) as folder:
            work = Path(folder)
            (work / _SOURCE).write_bytes(data)
            _run(executable, work, changes)
            _keep(work, kept, document.path.name)
    result = json.loads((kept / _RESULT).read_text(encoding="utf-8"))
    return Recomputed(read_document(output), result["freecad"], tuple(result["lifeless"]))


def _keep(work: Path, kept: Path, name: str) -> None:
    """Put a recomputed copy in the cache, whole or not at all: other processes may read it."""
    ready = Path(tempfile.mkdtemp(prefix="new-", dir=kept.parent))
    shutil.move(work / _OUTPUT, ready / name)
    shutil.move(work / _RESULT, ready / _RESULT)
    try:
        ready.rename(kept)
    except OSError:  # another process of the sweep was first
        shutil.rmtree(ready, ignore_errors=True)
        if not (kept / name).is_file():
            raise


@cache
def _own_cache() -> Path:
    folder = tempfile.mkdtemp(prefix="omphys-freecad-cache-")
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    return Path(folder)


def _cache_folder() -> Path:
    shared = os.environ.get(CACHE_VARIABLE)
    return Path(shared) if shared else _own_cache()


# ------------------------------------------------------------------------- the process
def _run(executable: Path, work: Path, changes: Sequence[Change]) -> None:
    """Run FreeCAD in a folder that has the source; leave the output and the result there."""
    seconds = _timeout()
    job = {
        "document": _SOURCE,
        "output": _OUTPUT,
        "seconds": seconds,
        "cells": [
            {"sheet": c.cell.sheet, "address": c.cell.address, "content": content_of(c.value)}
            for c in changes
        ],
    }
    (work / "job.json").write_text(json.dumps(job), encoding="utf-8")
    script = work / _SCRIPT_COPY
    shutil.copyfile(_SCRIPT, script)
    foreign = os.name != "nt" and executable.suffix.lower() == ".exe"  # Windows, from WSL
    command = [str(executable), _windows_path(script) if foreign else str(script)]
    ended = _finish(command, work, seconds + _GRACE_S)
    result = _result(work)
    problem = None
    if not ended or (result is None and _has_text(work / "timeout.log")):
        problem = (
            f"FreeCAD did not finish in {seconds:g} s; "
            f"{TIMEOUT_VARIABLE} sets another limit, in seconds"
        )
    elif result is None:
        problem = "FreeCAD ended without a result"
    elif "error" in result:
        problem = f"FreeCAD could not recompute the document: {result['error']}"
    elif not (work / _OUTPUT).is_file():
        problem = "FreeCAD did not save the recomputed document"
    if problem is not None:
        raise FreeCadError(f"{problem} ({executable}){_tail(work / _LOG)}")
    assert result is not None
    for change, found in zip(changes, result["cells"], strict=True):
        if not is_read_back(change.value, found["value"], found["kind"]):
            msg = (
                f"FreeCAD did not take the value of a cell: {change} was asked for, and the "
                f"cell has {found['value']!r} ({found['kind'] or 'no unit'})"
            )
            raise FreeCadError(msg)


def _finish(command: Sequence[str], work: Path, seconds: float) -> bool:
    """Run a command to its end; return whether it ended in time. No process is left behind.

    Its standard input stays open while this process lives: the script ends when it closes.
    """
    with (work / _LOG).open("wb") as log:
        try:
            process = subprocess.Popen(
                command,
                cwd=work,
                env=_environment(work),
                stdin=subprocess.PIPE,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=os.name != "nt",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as error:
            msg = f"cannot start FreeCAD ({command[0]}): {error}"
            raise FreeCadError(msg) from error
        try:
            process.wait(seconds)
        except subprocess.TimeoutExpired:
            return False
        finally:  # also when this process is interrupted
            _stop(process)
        return True


def _stop(process: subprocess.Popen[bytes]) -> None:
    """End a process and those it started."""
    if process.poll() is None:
        if sys.platform == "win32":
            system = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32"
            subprocess.run(
                [str(system / "taskkill.exe"), "/T", "/F", "/PID", str(process.pid)],
                capture_output=True,
                check=False,
            )
        else:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
        process.kill()
    if process.stdin is not None:
        with contextlib.suppress(OSError):
            process.stdin.close()
    process.wait()


def _environment(work: Path) -> dict[str, str]:
    """Return the environment of FreeCAD: ours without what is of our Python and MPI."""
    kept = {k: v for k, v in os.environ.items() if not _NOT_PASSED.match(k)}
    folder = str(work)
    return {
        "QT_QPA_PLATFORM": "offscreen",
        **kept,
        "TMPDIR": folder,
        "TMP": folder,
        "TEMP": folder,
    }


def _timeout() -> float:
    text = os.environ.get(TIMEOUT_VARIABLE)
    if not text:
        return DEFAULT_TIMEOUT_S
    try:
        seconds = float(text)
    except ValueError:
        seconds = 0.0
    if not 0 < seconds < 1e6:
        msg = f"{TIMEOUT_VARIABLE} must be a time in seconds, got {text!r}"
        raise FreeCadError(msg)
    return seconds


def _result(work: Path) -> Mapping[str, Any] | None:
    try:
        found = json.loads((work / _RESULT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def _has_text(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def _tail(log: Path) -> str:
    """Return the last lines that FreeCAD wrote, to end a message."""
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    lines = [line.strip() for line in text.replace("\r", "\n").splitlines()]
    lines = [line for line in lines if line and "%)" not in line]
    return "".join(f"\n  {line}" for line in lines[-_TAIL_LINES:])


# ---------------------------------------------------------------------- the executable
def find_freecad() -> Path:
    """Return ``freecadcmd``: of :data:`EXECUTABLE_VARIABLE`, ``PATH`` or the usual folder.

    Raises
    ------
    FreeCadError
        If there is none.
    """
    if given := os.environ.get(EXECUTABLE_VARIABLE):
        path = Path(given)
        if not path.is_absolute() or not path.is_file():
            msg = f"{EXECUTABLE_VARIABLE} is not the full path of a file: {given}"
            raise FreeCadError(msg)
        return path
    for path in _candidates():
        if path.is_file():
            return path
    msg = (
        "FreeCAD was not found; install it, or give the full path of freecadcmd in the "
        f"environment variable {EXECUTABLE_VARIABLE}"
    )
    raise FreeCadError(msg)


def _candidates() -> Iterator[Path]:
    wsl = "microsoft" in platform.release().lower()
    names = ["freecadcmd.exe"] if os.name == "nt" else ["freecadcmd", "FreeCADCmd"]
    if wsl:
        names.append("freecadcmd.exe")
    # Not shutil.which: on Windows it looks in the current folder first.
    folders = [Path(f) for f in os.environ.get("PATH", "").split(os.pathsep) if f]
    for name in names:
        yield from (folder / name for folder in folders if folder.is_absolute())
    roots: list[Path] = []
    if os.name == "nt":
        roots = [Path(os.environ[v]) for v in ("PROGRAMFILES", "LOCALAPPDATA") if v in os.environ]
        roots += [root / "Programs" for root in roots]
    elif wsl:
        roots = [Path("/mnt/c/Program Files")]
    for root in roots:
        found = root.glob("FreeCAD*/bin/freecadcmd.exe")
        yield from sorted(found, key=lambda p: _version(p.parent.parent.name), reverse=True)


def _version(name: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", name))


def _windows_path(path: Path) -> str:
    """Return a path of WSL as Windows sees it."""
    try:
        done = subprocess.run(
            ["wslpath", "-w", str(path)], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError) as error:
        msg = f"cannot give {path} to the FreeCAD of Windows: {error}"
        raise FreeCadError(msg) from error
    return done.stdout.strip()
