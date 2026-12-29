r"""Install the engine for an interface that has none (ADR 0074, engine button).

:func:`set_up` does it all, from the click to an engine that has solved a model:

1. look at the PC, by reading only (:mod:`~omphys_gui.update.this_pc`);
2. read the signed list **of the version of the window**, with the keys of the updater;
3. let ``Install-Omphys.ps1 -PrepareWsl`` install WSL if it is missing. Windows asks for its
   permission now, while the user is there, and not after the long download;
4. download the engine and check its size and SHA-256 against the list;
5. if Windows must restart first, stop here;
6. check the file again and give it to ``Install-Omphys.ps1``, which installs it beside whatever
   there is, tries it with a model and only then writes the engine file.

What a stop leaves is a note (:data:`NOTE`) that says only that somebody began, and perhaps a file.
Neither is trusted: calling :func:`set_up` again reads the list again, checks its signature, and
uses the file only if it is the one of the list.

Nothing here has text for the user. It takes minutes: call it out of the thread of the window.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from threading import Event
from typing import Protocol

from omphys_gui.update import install_record as records
from omphys_gui.update import notice
from omphys_gui.update.install import FAILED_TRIAL, Place, Ran
from omphys_gui.update.install_files import (
    MARGIN,
    CancelledError,
    DownloadError,
    File,
    WrongFileError,
    check,
    download,
    missing_space,
)
from omphys_gui.update.this_pc import Obstacle, Pc

NOTE = "engine-setup.json"
"""In the folder of the updates; not ``update-*.json``, which are records of the updater."""

SYSTEM = "windows-x86_64"

_FORMAT = 1
_CLOCK = 5.0
"""Seconds by which the two clocks of a PC may differ."""


class Script(Enum):
    """Exit codes of ``Install-Omphys.ps1`` that mean something here."""

    OK = 0
    UNSUPPORTED = 2
    WSL_MISSING = 3
    RESTART = 4
    CHECKSUM = 6
    FAILED_TRIAL = FAILED_TRIAL
    OLD_KEPT = 12


class Outside(Protocol):
    """What the installation does to the PC, or asks of it."""

    @property
    def closing(self) -> Event:
        """Set when the program closes."""

    def look(self) -> Pc:
        """Read what the engine needs of the PC."""

    def seconds_running(self) -> float | None:
        """Return how long ago Windows started."""

    def installing(self) -> bool:
        """Whether an installer of Omphys is running."""

    def prepare_wsl(self) -> Ran:
        """Install WSL if it is missing: ``Install-Omphys.ps1 -PrepareWsl``."""

    def set_up_engine(self, file: File, path: Path, version: str) -> Ran:
        """Install the engine, try it and use it: ``Install-Omphys.ps1 -WslFile``."""


class Step(Enum):
    """What is being done."""

    CHECK = auto()
    WAIT = auto()
    """For an installer that a window which closed left running."""
    WSL = auto()
    """Checking WSL, which is there."""
    PERMISSION = auto()
    """Installing WSL: Windows asks for permission."""
    DOWNLOAD = auto()
    INSTALL = auto()


@dataclass(frozen=True, slots=True)
class Progress:
    """How far a step is; bytes in a download, and no total in the others."""

    step: Step
    done: int = 0
    total: int = 0


class Result(Enum):
    """How the PC is now."""

    READY = auto()
    """There is an engine, tried and in use."""
    RESTART = auto()
    """Windows must restart; then call again."""
    NOT_YET = auto()
    """No engine; ``trouble`` says why."""


class Trouble(Enum):
    """Why there is no engine yet."""

    BUSY = auto()
    """Another window is installing or updating."""
    UPDATING = auto()
    """An update is to be finished first."""
    OLD_WINDOWS = auto()
    OTHER_PROCESSOR = auto()
    VIRTUALIZATION_OFF = auto()
    NOT_PUBLISHED = auto()
    """There is no engine for this version of the window: a development one."""
    NO_LIST = auto()
    """The signed list did not come."""
    WRONG_LIST = auto()
    """The list is not signed by the project, or is of another version."""
    NO_SPACE = auto()
    NO_WSL = auto()
    """WSL was not installed: no permission, or Windows refused."""
    DOWNLOAD = auto()
    WRONG_FILE = auto()
    NOT_INSTALLED = auto()
    DOES_NOT_WORK = auto()
    FILES = auto()
    CANCELLED = auto()
    CLOSING = auto()


@dataclass(frozen=True, slots=True)
class Outcome:
    """What came of it.

    Parameters
    ----------
    result : Result
        How the PC is now.
    trouble : Trouble, optional
        Why there is no engine yet.
    detail : str, optional
        What the system or a program said, for the log.
    missing : int, optional
        The bytes that are missing in the disk.
    """

    result: Result
    trouble: Trouble | None = None
    detail: str = ""
    missing: int = 0


class _Stop(Exception):  # noqa: N818 - it never leaves this module
    def __init__(self, trouble: Trouble, detail: str = "", missing: int = 0) -> None:
        super().__init__(detail)
        self.outcome = Outcome(Result.NOT_YET, trouble, detail, missing)


# ------------------------------------------------------------------ the note
@dataclass(frozen=True, slots=True)
class Note:
    """What a stop leaves written.

    Parameters
    ----------
    version : str
        The version of the engine that was wanted.
    restart_at : float
        When Windows was found to need a restart (seconds since 1970); 0 if it was not.
    """

    version: str
    restart_at: float = 0.0


def read_note(place: Place) -> Note | None:
    """Return the note of an installation that did not end, or ``None``."""
    try:
        content = json.loads(records.read_text(place.updates / NOTE))
        if content["format"] != _FORMAT:
            return None
        return Note(str(content["version"]), float(content["restart_at"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write_note(place: Place, note: Note) -> None:
    content = {"format": _FORMAT, "version": note.version, "restart_at": note.restart_at}
    records.write_whole(place.updates / NOTE, json.dumps(content) + "\n")


def _forget(place: Place, file: File | None = None) -> None:
    if file is not None:
        (place.downloads / file.name).unlink(missing_ok=True)
    (place.updates / NOTE).unlink(missing_ok=True)


# ------------------------------------------------------------------ the work
def _silent(_: Progress) -> None:
    pass


def set_up(
    version: str,
    source: notice.Source,
    place: Place,
    outside: Outside,
    *,
    cancel: Event,
    progress: Callable[[Progress], None] = _silent,
    now: Callable[[], float] = time.time,
) -> Outcome:
    """Install the engine of a version, or go on from where a call before stopped.

    Parameters
    ----------
    version : str
        The version of the window; the engine must be of the same.
    source : Source
        Where the signed list of that version is, and the keys that may have signed it.
    place, outside
        The PC.
    cancel : Event
        Set when the user gives up. It counts until the installation begins: half of it would go
        on in the service of WSL.
    progress : callable, optional
        Told of each step, in this thread.
    now : callable, optional
        The clock.
    """
    work = _Work(version, source, place, outside, cancel, progress, now)
    try:
        with records.only_one(place.updates) as mine:
            if not mine:
                return Outcome(Result.NOT_YET, Trouble.BUSY)
            try:
                return work.run()
            except _Stop as stop:
                return stop.outcome
            except CancelledError:
                if outside.closing.is_set():
                    return Outcome(Result.NOT_YET, Trouble.CLOSING)
                _forget(place, work.file)
                return Outcome(Result.NOT_YET, Trouble.CANCELLED)
    except OSError as error:
        return Outcome(Result.NOT_YET, Trouble.FILES, str(error))


@dataclass
class _Work:
    version: str
    source: notice.Source
    place: Place
    outside: Outside
    cancel: Event
    progress: Callable[[Progress], None]
    now: Callable[[], float]
    file: File | None = None

    def run(self) -> Outcome:
        self.progress(Progress(Step.CHECK))
        if any(self.place.updates.glob("update-*.json")):
            raise _Stop(Trouble.UPDATING)
        self._wait_for_the_other()
        if self.place.engine_file.is_file():
            _forget(self.place)
            return Outcome(Result.READY)
        note = read_note(self.place)
        if note is not None and not self._restarted(note):
            return Outcome(Result.RESTART)
        pc = self.outside.look()
        obstacle = pc.obstacle()
        if obstacle is not None:
            raise _Stop(
                {
                    Obstacle.OLD_WINDOWS: Trouble.OLD_WINDOWS,
                    Obstacle.OTHER_PROCESSOR: Trouble.OTHER_PROCESSOR,
                    Obstacle.VIRTUALIZATION_OFF: Trouble.VIRTUALIZATION_OFF,
                }[obstacle],
                str(pc),
            )
        self.file = file = self._published()
        path = self.place.downloads / file.name
        there = self._is_there(file, path)
        self._need_space(file, there=there)
        self._go_on()
        _write_note(self.place, Note(self.version))
        restart = self._prepare_wsl(pc, tried_before=note is not None and note.restart_at > 0)
        self._go_on()
        if not there:
            self._download(file)
        if restart:
            return Outcome(Result.RESTART)
        self._go_on()  # the last chance to give up
        self._install(file, path)
        _forget(self.place, file)
        return Outcome(Result.READY)

    def _go_on(self) -> None:
        if self.cancel.is_set():
            raise CancelledError

    def _wait_for_the_other(self) -> None:
        while self.outside.installing():
            self.progress(Progress(Step.WAIT))
            self._go_on()
            time.sleep(0.5)

    def _restarted(self, note: Note) -> bool:
        """Whether Windows restarted since it was asked to, if it was; in doubt, yes."""
        running = self.outside.seconds_running()
        since = self.now() - note.restart_at
        if not note.restart_at or running is None or since < 0:
            return True
        return running < since + _CLOCK

    # -------------------------------------------------------------- the list and the file
    def _published(self) -> File:
        try:
            release = notice.latest(self.source)
        except notice.NoListError as error:
            raise _Stop(Trouble.NOT_PUBLISHED, str(error)) from error
        except notice.UnreachableError as error:
            raise _Stop(Trouble.NO_LIST, str(error)) from error
        except notice.NoticeError as error:
            raise _Stop(Trouble.WRONG_LIST, str(error)) from error
        if release.version != self.version:  # signed, but not what was asked for
            raise _Stop(Trouble.WRONG_LIST, f"it is of {release.version}, not {self.version}")
        found = release.file(SYSTEM, "engine")
        if found is None:
            raise _Stop(Trouble.NOT_PUBLISHED, f"no engine for {SYSTEM}")
        return File(found.name, found.url, found.size, found.sha256, found.installed_size)

    @staticmethod
    def _is_there(file: File, path: Path) -> bool:
        """Whether an earlier download is whole; what is not the file of the list is deleted."""
        if not path.is_file():
            return False
        try:
            check(file, path)
        except WrongFileError:
            return False
        return True

    def _need_space(self, file: File, *, there: bool) -> None:
        missing = missing_space(
            [
                (self.place.updates, 0 if there else file.size),
                (self.place.engine_disk, int(file.installed_size * MARGIN)),
            ]
        )
        if missing:
            raise _Stop(Trouble.NO_SPACE, missing=missing)

    def _download(self, file: File) -> None:
        def report(done: int, total: int) -> None:
            self.progress(Progress(Step.DOWNLOAD, done, total))

        folder = self.place.downloads
        for left in folder.glob("*.wsl*"):  # of another version, or a part of one
            left.unlink()
        try:
            download(file, folder, self.cancel, report, self.source.tls)
        except DownloadError as error:
            raise _Stop(Trouble.DOWNLOAD, str(error)) from error
        except WrongFileError as error:
            raise _Stop(Trouble.WRONG_FILE, str(error)) from error

    # -------------------------------------------------------------- the script
    def _prepare_wsl(self, pc: Pc, *, tried_before: bool) -> bool:
        """Have WSL installed; return whether Windows must restart before it can be used."""
        self.progress(Progress(Step.PERMISSION if pc.has_wsl is False else Step.WSL))
        ran = self.outside.prepare_wsl()
        if ran.code == Script.RESTART.value:
            if tried_before:  # another restart would change nothing
                raise _Stop(Trouble.NO_WSL, "WSL is still not there after a restart")
            _write_note(self.place, Note(self.version, self.now()))
            return True
        if ran.code != Script.OK.value:
            raise self._failed(ran)
        return False

    def _install(self, file: File, path: Path) -> None:
        self.progress(Progress(Step.INSTALL))
        try:
            check(file, path)
        except WrongFileError as error:
            raise _Stop(Trouble.WRONG_FILE, str(error)) from error
        ran = self.outside.set_up_engine(file, path, self.version)
        if ran.code not in (Script.OK.value, Script.OLD_KEPT.value):
            raise self._failed(ran)
        if not self.place.engine_file.is_file():
            raise _Stop(Trouble.NOT_INSTALLED, "there is no engine file")

    def _failed(self, ran: Ran) -> _Stop:
        if self.outside.closing.is_set():
            return _Stop(Trouble.CLOSING)
        trouble = {
            Script.UNSUPPORTED.value: Trouble.OLD_WINDOWS,
            Script.WSL_MISSING.value: Trouble.NO_WSL,
            Script.RESTART.value: Trouble.NO_WSL,
            Script.CHECKSUM.value: Trouble.WRONG_FILE,
            Script.FAILED_TRIAL.value: Trouble.DOES_NOT_WORK,
        }.get(ran.code, Trouble.NOT_INSTALLED)
        return _Stop(trouble, f"{ran.detail} ({ran.code})")
