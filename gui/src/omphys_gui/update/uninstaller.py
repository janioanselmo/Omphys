"""Start the uninstaller of an interface, and know when it does not go on (ADR 0074 §5).

A removal takes half a minute, and a slow disk may take several. One that stands still is another
matter: a window killed while it starts the uninstaller leaves a process that never runs and
holds its folder until Windows restarts (seen in the CI on 2026-12-31). So what is waited for is
not a time but work: the processor time of the uninstaller and of what it starts, and what is left
in the folder.

Nothing that ever ran is ended here: half of a removal goes on by itself, and the next start
finishes what it left. Only a process that never ran is ended: it did nothing, and never will.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Protocol

QUIET = 60.0
"""Seconds without any work after which an uninstaller is given up. An antivirus that
looks at a large file stops it for some seconds. Giving up too soon only leaves the rest for the
next start."""

NEVER_RAN_AFTER = 5.0
"""Seconds of life after which a process that never ran was left so, and is not just beginning."""

_BEGINNING = 1_000_000
"""Cycles of the processor: one that was made and never ran has some thousands, of Windows, and
the beginning of any program takes many millions."""

_NEEDS_ADMINISTRATOR = 740
"""ERROR_ELEVATION_REQUIRED, of Windows."""


class Worker(Protocol):
    """An uninstaller that was started, with everything that it starts."""

    def work(self) -> int:
        """Return a number that grows while it works."""


class _Job:
    """A job of Windows with the uninstaller in it, which adds up what its processes use.

    The uninstaller goes on from a copy of itself and ends, so one process would not tell. The
    job limits nothing, and closing it ends nothing.
    """

    def __init__(self, process: int) -> None:
        if sys.platform == "win32":
            from ctypes import wintypes

            self._kernel = _kernel()
            self._kernel.CreateJobObjectW.restype = wintypes.HANDLE
            self._job = wintypes.HANDLE(self._kernel.CreateJobObjectW(None, None))
            self._kernel.AssignProcessToJobObject(self._job, wintypes.HANDLE(process))

    def work(self) -> int:
        """Return the processor time used so far, in units of 100 ns; 0 if it is not known."""
        if sys.platform == "win32":
            # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION: four times of 64 bits, then four counts of
            # 32; the first two are of the user and of the kernel.
            said = (ctypes.c_int64 * 6)()
            size = ctypes.sizeof(said)
            if self._kernel.QueryInformationJobObject(self._job, 1, said, size, None):
                return int(said[0] + said[1])
        return 0

    def __del__(self) -> None:
        if sys.platform == "win32":
            self._kernel.CloseHandle(self._job)


def start_uninstaller(program: Path) -> Worker | None:
    """Start an uninstaller without questions; it goes on by itself.

    Returns
    -------
    Worker or None
        What tells whether it works; ``None`` if Windows asks for an administrator, who may take
        long to answer.
    """
    if sys.platform == "win32":
        folder = tempfile.gettempdir()
        # Not startfile at first: it makes the process stopped and lets it go later. One started
        # by a program that is killed in between never runs, and holds its folder until Windows
        # restarts.
        try:
            started = subprocess.Popen([program, "/S"], cwd=folder, close_fds=True)
            return _Job(int(started._handle))  # type: ignore[attr-defined]
        except OSError as error:
            if error.winerror != _NEEDS_ADMINISTRATOR:
                raise
            # As Explorer does: Windows asks for an administrator (a program for all users).
            os.startfile(program, arguments="/S", cwd=folder)
    return None


class Stall:
    """Whether an uninstaller stands still: no processor time used, and the folder as it was.

    Parameters
    ----------
    folder : Path
        The folder that it removes.
    worker : Worker
        What it is.
    quiet : float, optional
        Seconds without work after which it stands still.
    """

    def __init__(self, folder: Path, worker: Worker, quiet: float = QUIET) -> None:
        self._folder = folder
        self._worker = worker
        self._quiet = quiet
        self._work = -1
        self._left: int | None = None
        self._since = time.monotonic()

    def over(self) -> bool:
        """Look again. The files, some thousands, are only counted when no time is being used."""
        now = time.monotonic()
        work = self._worker.work()
        if work != self._work:
            self._work, self._left, self._since = work, None, now
            return False
        if self._left is None:
            if now - self._since >= self._quiet / 2:
                self._left = _count(self._folder)
            return False
        if now - self._since < self._quiet:
            return False
        left = _count(self._folder)
        if left == self._left:
            return True
        self._left, self._since = left, now
        return False


def _count(folder: Path) -> int:
    return sum(len(files) + len(folders) for _, folders, files in os.walk(folder))


def end_those_that_never_ran(program: Path, age: float = NEVER_RAN_AFTER) -> int:
    """End the processes of a program that Windows made and nobody let run; return how many."""
    ended = 0
    if sys.platform == "win32":
        from ctypes import wintypes

        query, terminate, synchronize = 0x1000, 0x1, 0x100000
        kernel = _kernel()
        kernel.OpenProcess.restype = wintypes.HANDLE
        for number in _processes():
            handle = kernel.OpenProcess(query | terminate | synchronize, False, number)
            if not handle:
                continue  # of the system or of another user, or it ended
            process = wintypes.HANDLE(handle)
            try:
                name = ctypes.create_unicode_buffer(32768)
                size = wintypes.DWORD(len(name))
                found = kernel.QueryFullProcessImageNameW(process, 0, name, ctypes.byref(size))
                if not found or not _same_file(Path(name.value), program):
                    continue
                if _never_ran(process.value or 0, age) and kernel.TerminateProcess(process, 1):
                    kernel.WaitForSingleObject(process, 5000)
                    ended += 1
            finally:
                kernel.CloseHandle(process)
    return ended


def _same_file(one: Path, other: Path) -> bool:
    try:
        return one.name.lower() == other.name.lower() and one.samefile(other)
    except OSError:
        return False


if sys.platform == "win32":

    def _kernel() -> ctypes.WinDLL:
        return ctypes.WinDLL("kernel32", use_last_error=True)

    def _processes() -> tuple[int, ...]:
        """Return the numbers of the processes of this PC."""
        from ctypes import wintypes

        room = 1024
        while True:
            numbers = (wintypes.DWORD * room)()
            used = wintypes.DWORD()
            size = ctypes.sizeof(numbers)
            if not _kernel().K32EnumProcesses(numbers, size, ctypes.byref(used)):
                return ()
            if used.value < size:
                return tuple(numbers[: used.value // ctypes.sizeof(wintypes.DWORD)])
            room *= 2

    def _never_ran(process: int, age: float) -> bool:
        """Whether a process was made some time ago and has not begun."""
        from ctypes import wintypes

        handle = wintypes.HANDLE(process)
        cycles = ctypes.c_uint64()
        if not _kernel().QueryProcessCycleTime(handle, ctypes.byref(cycles)) or (
            cycles.value >= _BEGINNING
        ):
            return False
        made, ended, in_kernel, in_user = (wintypes.FILETIME() for _ in range(4))
        times = [ctypes.byref(each) for each in (made, ended, in_kernel, in_user)]
        if not _kernel().GetProcessTimes(handle, *times):
            return False
        since_1601 = ((made.dwHighDateTime << 32) + made.dwLowDateTime) / 1e7
        return time.time() + 11_644_473_600 - since_1601 >= age
