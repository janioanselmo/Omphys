"""Run the engine as a separate process: stream its output, cancel it, time it out.

:func:`run_process` starts a command, sends each output line to a callback,
and stops the process when a :class:`Cancellation` is triggered or the timeout
passes: first politely, then by force. Standard output and standard error go
to one callback, or to two (``on_error_line``) when the caller reads
standard error apart, as the progress reader does (``--progress jsonl``
writes its events there).

Stopping ends the whole process tree, not only the program started:

- on Linux and macOS the process starts in a session of its own, and the
  stop signals (``SIGTERM``, then ``SIGKILL`` after :data:`GRACE_S`) go to its
  process group, so ``mpirun`` and every MPI process it started stop together;
- on Windows the engine runs through ``wsl.exe`` or ``docker``; ending
  ``wsl.exe`` ends the Linux processes it started, and a Docker container is
  stopped by name (``on_stop``, :func:`omphys_runner.engine.stop_container`).

Lines are decoded as UTF-8 (undecodable bytes replaced), and the child gets
``PYTHONIOENCODING=utf-8``, so names with accents survive on Windows too.
Nothing here needs FreeCAD or a GUI toolkit; the process factory can be
replaced in tests.
"""

from __future__ import annotations

import contextlib
import os
import queue
import signal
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
"""Seconds between the polite stop and the forced one."""

_POLL_S = 0.1

_POPEN = subprocess.Popen  # the real class, even when a test replaces subprocess.Popen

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
    """A flag another thread sets to stop a running process (an *Abort* button)."""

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
    env["PYTHONIOENCODING"] = "utf-8"  # what the reader decodes, whatever the code page
    return env


def _creation_flags() -> int:
    # No console window flashing up when a GUI program starts wsl.exe or docker.
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) if sys.platform == "win32" else 0


def _own_group(process: Any) -> bool:
    """Whether ``process`` leads a process group of its own (started here on POSIX)."""
    return os.name == "posix" and isinstance(process, _POPEN) and process.pid is not None


def _signal_group(process: Any, number: int) -> bool:
    """Send ``number`` to the process group of ``process``; ``False`` if it is gone."""
    try:
        os.killpg(process.pid, number)  # type: ignore[attr-defined,unused-ignore]
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _stop(process: Any) -> None:
    """Stop the process (and its group on POSIX); force it after :data:`GRACE_S`."""
    group = _own_group(process)
    try:
        if group:
            _signal_group(process, signal.SIGTERM)
        else:
            process.terminate()
        process.wait(timeout=GRACE_S)
    except subprocess.TimeoutExpired:
        if group:
            _signal_group(process, signal.SIGKILL)  # type: ignore[attr-defined,unused-ignore]
        else:
            process.kill()
    except OSError:
        pass  # already gone
    if group:
        # The leader may have ended first; do not leave its children (MPI ranks) behind.
        with contextlib.suppress(OSError):
            _signal_group(process, signal.SIGKILL)  # type: ignore[attr-defined,unused-ignore]


def run_process(
    command: Sequence[str],
    cwd: str | None,
    on_line: Callable[[str], None],
    *,
    timeout: float | None = None,
    cancellation: Cancellation | None = None,
    popen: Callable[..., Any] | None = None,
    on_stop: Callable[[], Any] | None = None,
    on_error_line: Callable[[str], None] | None = None,
) -> ProcessResult:
    """Run a command, sending its output line by line to ``on_line``.

    Parameters
    ----------
    command : sequence of str
        The program and its arguments.
    cwd : str or None
        The folder to start it in.
    on_line : callable
        Called with each output line (with its line end), in the calling
        thread: standard output and, without ``on_error_line``, standard error.
    timeout : float, optional
        Seconds after which the process is stopped; ``None`` or 0 waits for ever.
    cancellation : Cancellation, optional
        Stops the process when cancelled.
    popen : callable, optional
        The process factory; ``subprocess.Popen`` by default.
    on_stop : callable, optional
        Called first when the process is stopped (cancel or timeout), for what
        ending the process alone does not end (a Docker container).
    on_error_line : callable, optional
        Called with each line of standard error, in the calling thread; the
        two streams are then read apart (their relative order is kept only
        approximately).

    Returns
    -------
    ProcessResult
        The exit code and whether the process was stopped.
    """
    factory = subprocess.Popen if popen is None else popen
    options: dict[str, Any] = {}
    if os.name == "posix" and factory is _POPEN:
        options["start_new_session"] = True  # one process group to stop: mpirun and its ranks
    try:
        process = factory(
            list(command),
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if on_error_line is None else subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=child_environment(),
            creationflags=_creation_flags(),
            **options,
        )
    except OSError as error:
        on_line(f"Error: cannot start {command[0]!r}: {error}\n")
        return ProcessResult(NOT_FOUND)

    lines: queue.Queue[tuple[bool, str] | None] = queue.Queue()

    def read(stream: Any, is_error: bool) -> None:
        try:
            for line in stream:
                lines.put((is_error, line))
        except (OSError, ValueError):
            pass  # the pipe closed under us (the process was killed)
        finally:
            lines.put(None)

    streams: list[tuple[Any, bool]] = [(process.stdout, False)]
    if on_error_line is not None:
        streams.append((process.stderr, True))
    readers = [
        threading.Thread(target=read, args=(stream, is_error), daemon=True)
        for stream, is_error in streams
    ]
    for reader in readers:
        reader.start()
    open_streams = len(readers)
    deadline = time.monotonic() + timeout if timeout else None
    timed_out = cancelled = False
    drain_until: float | None = None  # after a stop, stop waiting for output too
    while True:
        try:
            item = lines.get(timeout=_POLL_S)
        except queue.Empty:
            item = (False, "")
        if item is None:
            open_streams -= 1
            if open_streams == 0:
                break
            continue
        is_error, line = item
        if line:
            (on_error_line if is_error and on_error_line is not None else on_line)(line)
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
    for reader in readers:
        reader.join(timeout=_POLL_S)
    return ProcessResult(int(process.wait()), timed_out=timed_out, cancelled=cancelled)
