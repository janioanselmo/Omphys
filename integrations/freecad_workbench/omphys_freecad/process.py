"""Run the engine as a separate process: stream its output, cancel it, time it out.

FreeCAD's machine framework runs each solver task in a thread and stops it by
calling the callables in the task's ``signalAbort`` set. :func:`run_process`
starts a command, sends each output line to a callback (the solver task panel),
and stops the process when a :class:`Cancellation` is triggered or the timeout
passes: first politely (``terminate``), then by force (``kill``). Ending
``wsl.exe`` ends the Linux processes it started.

Nothing here needs FreeCAD; the process factory can be replaced in tests.
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

NOT_FOUND = 127
"""Exit code reported when the program cannot be started (as a shell does)."""

GRACE_S = 5.0
"""Seconds between ``terminate`` and ``kill`` when a process is stopped."""

_POLL_S = 0.1

# FreeCAD's own Python must not leak into the engine's (a conda Python 3.12+).
_DROPPED_VARIABLES = ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONUSERBASE")


@dataclass(frozen=True, slots=True)
class ProcessResult:
    """How a process ended.

    Parameters
    ----------
    code : int
        Its exit code; :data:`NOT_FOUND` if it could not be started.
    timed_out : bool, optional
        It was stopped because the timeout passed.
    cancelled : bool, optional
        It was stopped by a :class:`Cancellation`.
    """

    code: int
    timed_out: bool = False
    cancelled: bool = False

    @property
    def ok(self) -> bool:
        """Whether the process ran to the end and succeeded."""
        return self.code == 0 and not self.timed_out and not self.cancelled


class Cancellation:
    """A flag another thread sets to stop a running process (FreeCAD's *Abort*)."""

    def __init__(self) -> None:
        """Start not cancelled."""
        self._event = threading.Event()

    def cancel(self) -> None:
        """Ask the process to stop; safe to call from any thread, more than once."""
        self._event.set()

    @property
    def cancelled(self) -> bool:
        """Whether :meth:`cancel` was called."""
        return self._event.is_set()


def child_environment(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return the environment for the engine: ``base`` without FreeCAD's Python variables."""
    source = os.environ if base is None else base
    env = {key: value for key, value in source.items() if key not in _DROPPED_VARIABLES}
    env["PYTHONUNBUFFERED"] = "1"  # stream a Python engine's output line by line
    return env


def _creation_flags() -> int:
    # No console window flashing up when FreeCAD (a GUI program) starts wsl.exe or docker.
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) if sys.platform == "win32" else 0


def _stop(process: Any) -> None:
    """Terminate the process, then kill it if it is still alive after :data:`GRACE_S`."""
    try:
        process.terminate()
        process.wait(timeout=GRACE_S)
    except subprocess.TimeoutExpired:
        process.kill()
    except OSError:
        pass  # already gone


def run_process(
    command: Sequence[str],
    cwd: str | None,
    on_line: Callable[[str], None],
    *,
    timeout: float | None = None,
    cancellation: Cancellation | None = None,
    popen: Callable[..., Any] | None = None,
    on_stop: Callable[[], Any] | None = None,
) -> ProcessResult:
    """Run a command, sending its output (stdout and stderr) line by line to ``on_line``.

    Parameters
    ----------
    command : sequence of str
        The program and its arguments.
    cwd : str or None
        The folder to start it in.
    on_line : callable
        Called with each output line (with its line end), in the calling thread.
    timeout : float, optional
        Seconds after which the process is stopped; ``None`` or 0 waits for ever.
    cancellation : Cancellation, optional
        Stops the process when cancelled.
    popen : callable, optional
        The process factory; ``subprocess.Popen`` by default.
    on_stop : callable, optional
        Called first when the process is stopped (cancel or timeout), for what
        ending the process alone does not end (a Docker container).

    Returns
    -------
    ProcessResult
        The exit code and whether the process was stopped.
    """
    factory = subprocess.Popen if popen is None else popen
    try:
        process = factory(
            list(command),
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=child_environment(),
            creationflags=_creation_flags(),
        )
    except OSError as error:
        on_line(f"Error: cannot start {command[0]!r}: {error}\n")
        return ProcessResult(NOT_FOUND)

    lines: queue.Queue[str | None] = queue.Queue()

    output: Any = process.stdout

    def read() -> None:
        try:
            for line in output:
                lines.put(line)
        finally:
            lines.put(None)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    deadline = time.monotonic() + timeout if timeout else None
    timed_out = cancelled = False
    drain_until: float | None = None  # after a stop, stop waiting for output too
    while True:
        try:
            line = lines.get(timeout=_POLL_S)
        except queue.Empty:
            line = ""
        if line is None:
            break
        if line:
            on_line(line)
        if drain_until is not None:
            if time.monotonic() > drain_until:
                break  # a child of the process still holds the pipe open
            continue
        if cancellation is not None and cancellation.cancelled:
            cancelled = True
            on_line("Stopping the process (cancelled)...\n")
        elif deadline is not None and time.monotonic() > deadline:
            timed_out = True
            on_line(f"Stopping the process: no result after {timeout:g} s (timeout)...\n")
        else:
            continue
        if on_stop is not None:
            try:
                on_stop()
            except Exception as error:  # noqa: BLE001 - stopping must go on
                on_line(f"Warning: could not stop cleanly: {error}\n")
        _stop(process)
        drain_until = time.monotonic() + GRACE_S
    reader.join(timeout=_POLL_S)
    return ProcessResult(int(process.wait()), timed_out=timed_out, cancelled=cancelled)
