r"""Install a new version beside the old one, try it, use it and remove the old one (ADR 0074 §5).

:func:`install` runs in the old version, steps 0 to 6; :func:`resume` runs at every start, in
whatever version was opened, and finishes or undoes what is left: step 7 is its ordinary work.
At every point one version works, with its engine:

- nothing old is touched before the new interface has said that it works;
- the new engine is installed and tried before the new interface exists, and removed after it. So
  a new interface that somebody opens always has its engine, and the update can go on from there;
- the engine file changes once, in one operation;
- each step is written down before it begins (:mod:`~omphys_gui.update.install_record`).

Nothing here knows Omphys: names and folders are in :class:`Offer` and :class:`Place`, and what
touches Windows is an :class:`Outside`, which :mod:`~omphys_gui.update.install_programs` has and
the tests replace. A program that may only tell of a new version does not take this module.

The functions take minutes: call them out of the thread of the window. They have no text for the
user, only what happened.
"""

from __future__ import annotations

import json
import re
import shutil
import ssl
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import Enum, auto
from pathlib import Path
from threading import Event
from typing import Protocol

from omphys_gui.update import install_record as records
from omphys_gui.update import old_versions as old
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
from omphys_gui.update.install_record import Phase, Record, RecordError, same_folder
from omphys_gui.update.old_versions import Answer, Engine, Interface, Kept, Removal
from omphys_gui.update.uninstaller import Worker
from omphys_gui.update.versions import is_before_release, is_older

OPEN_TIMEOUT = 300.0
"""Seconds for the new interface to say that it works: its first start is the slowest."""

MOST_TRIES = 3
"""Starts after which a version that cannot be removed, new or old, is left where it is."""

FAILED_TRIAL = 9
"""Exit code of ``Install-Omphys.ps1`` when the new engine did not solve the model."""


# ------------------------------------------------------------------ what the program gives
@dataclass(frozen=True, slots=True)
class Offer:
    """A new version: its files, from a list whose signature was checked, and where it goes.

    Parameters
    ----------
    version : str
        The new version.
    interface, engine : File
        The two installers. The engine is used only if there is one of ours to replace.
    folder : Path
        The folder of the new interface; it gets a number if it is taken.
    """

    version: str
    interface: File
    engine: File | None
    folder: Path


@dataclass(frozen=True, slots=True)
class Place:
    r"""Where things are.

    Parameters
    ----------
    updates : Path
        ``%LOCALAPPDATA%\Omphys\updates``, only for this.
    engines : Path
        Where ``Install-Omphys.ps1`` records what it installs.
    engine_file : Path
        ``%APPDATA%\Omphys\engine.json``, which says the engine in use.
    documents : Path
        Where the files of the user that are in an old version go.
    engine_disk : Path
        The folder that gets the virtual disk of the engine, to see if there is room.
    """

    updates: Path
    engines: Path
    engine_file: Path
    documents: Path
    engine_disk: Path

    @property
    def downloads(self) -> Path:
        """The folder of the installers."""
        return self.updates / "downloads"


@dataclass(frozen=True, slots=True)
class Ran:
    """How a program ended: its exit code (-1 if it did not) and what it said last."""

    code: int
    detail: str = ""


class Opened(Protocol):
    """The process of the new interface; a ``subprocess.Popen`` is one."""

    def poll(self) -> int | None:
        """Return its exit code, or ``None`` while it runs."""

    def terminate(self) -> None:
        """End it."""


class Outside(Protocol):
    """What an update does to the PC."""

    @property
    def closing(self) -> Event:
        """Set when the program closes: what waits gives up, and the next start goes on."""

    def wsl(self, arguments: Sequence[str]) -> Answer:
        """Run ``wsl.exe``."""

    def interfaces(self) -> tuple[Interface, ...]:
        """Return the interfaces in the list of installed programs."""

    def install_engine(self, file: File, path: Path, version: str, engine_file: Path) -> Ran:
        """Install and try the engine, and write its engine file apart from the one in use."""

    def install_interface(self, path: Path, folder: Path) -> Ran:
        """Install the interface in a folder, without questions."""

    def installing(self) -> bool:
        """Whether an installer is still running, that a program which closed left behind."""

    def try_interface(self, folder: Path) -> Ran:
        """Run a command of the new interface."""

    def open_interface(self, folder: Path) -> Opened:
        """Open the window of the new interface."""

    def uninstall(self, uninstaller: Path) -> Worker | None:
        """Start the uninstaller of an interface, and return what tells whether it works."""

    def discard(self, folder: Path) -> None:
        """Delete an interface that has no uninstaller, or half of one, and its shortcuts."""


# ------------------------------------------------------------------ what comes back
class Step(Enum):
    """What is being done."""

    CHECK = auto()
    DOWNLOAD = auto()
    INSTALL_ENGINE = auto()
    INSTALL_INTERFACE = auto()
    TRY = auto()
    WAIT_FOR_RUN = auto()
    OPEN = auto()
    SWITCH = auto()
    REMOVE_OLD = auto()
    UNDO = auto()


@dataclass(frozen=True, slots=True)
class Progress:
    """How far a step is; bytes in a download, and no total in the others."""

    step: Step
    done: int = 0
    total: int = 0


class Result(Enum):
    """How the PC is now."""

    NOTHING = auto()
    """There was nothing to do, or nothing was begun."""
    OPENED = auto()
    """The new version is open and works: close this one, and the new one ends the update."""
    DONE = auto()
    """The new version is in use and the old one is gone."""
    OLD_KEPT = auto()
    """The new version is in use; something of the old one, in ``removals``, could not go, and no
    start tries again."""
    OLD_ENGINE_KEPT = auto()
    """The new interface stays, with the old engine: the new engine does not work."""
    UNDONE = auto()
    """The old version is as it was; the new one is gone, but for what ``removals`` says."""
    OPEN_NEW = auto()
    """The new version is in use, but this is another: open the one in ``folder``."""
    OPEN_OLD = auto()
    """This version was being removed when the PC stopped: open the old one, in ``folder``."""
    LATER = auto()
    """Something could not be finished now: the next start tries again."""


class Problem(Enum):
    """What went wrong."""

    BUSY = auto()
    """Another window is updating."""
    OTHER_RECORD = auto()
    """An update that this version does not understand is waiting; nothing was touched."""
    UNFINISHED = auto()
    """An earlier update is still to be finished or undone: see :func:`resume`."""
    RUNNING = auto()
    """A model is being solved."""
    NO_SPACE = auto()
    DOWNLOAD = auto()
    WRONG_FILE = auto()
    WSL = auto()
    """WSL does not say which engines there are."""
    ENGINE_NOT_INSTALLED = auto()
    ENGINE_DOES_NOT_WORK = auto()
    INTERFACE_NOT_INSTALLED = auto()
    INTERFACE_DOES_NOT_WORK = auto()
    DID_NOT_OPEN = auto()
    ENGINE_FILE = auto()
    """The engine file could not be replaced."""
    FILES = auto()
    """A file could not be written."""
    CANCELLED = auto()


@dataclass(frozen=True, slots=True)
class Outcome:
    """What came of an update.

    Parameters
    ----------
    result : Result
        How the PC is now.
    problem : Problem, optional
        Why it is not the end of an update.
    detail : str, optional
        What the system or a program said.
    missing : int, optional
        The bytes that are missing in the disk.
    folder : Path, optional
        The new interface; with ``OPEN_OLD``, the old one.
    removals : tuple of Removal
        What was removed, or stayed, and where the files of the user were copied to.
    """

    result: Result
    problem: Problem | None = None
    detail: str = ""
    missing: int = 0
    folder: Path | None = None
    removals: tuple[Removal, ...] = ()


class _Failure(Exception):  # noqa: N818 - it never leaves this module
    def __init__(self, problem: Problem, detail: str = "", missing: int = 0) -> None:
        super().__init__(detail)
        self.problem, self.detail, self.missing = problem, detail, missing


def _silent(_: Progress) -> None:
    pass


# ------------------------------------------------------------------ the two functions
def install(
    offer: Offer,
    running: Interface,
    place: Place,
    outside: Outside,
    *,
    busy: Callable[[], bool],
    cancel: Event,
    progress: Callable[[Progress], None] = _silent,
    tls: ssl.SSLContext | None = None,
    open_timeout: float = OPEN_TIMEOUT,
) -> Outcome:
    """Bring, install, try, open and use a new version.

    Parameters
    ----------
    offer : Offer
        The new version.
    running : Interface
        This one, which an installer made.
    place, outside
        The PC.
    busy : callable
        Whether a model is being solved. Asked at the beginning, where it refuses, and before the
        new version opens, where it waits.
    cancel : Event
        Set when the user gives up; an installer that runs is left to end, and then undone. Once
        the new version works it is too late.
    progress : callable, optional
        Told of each step, in this thread.
    tls : ssl.SSLContext, optional
        Whom to trust as the server; the system's authorities by default.
    open_timeout : float, optional
        Seconds for the new interface to say that it works.

    Returns
    -------
    Outcome
        ``OPENED``: close this window now. With any other, this version goes on as it was.
    """
    try:
        with records.only_one(place.updates) as mine:
            if not mine:
                return Outcome(Result.NOTHING, Problem.BUSY)
            work = _Work(place, outside, progress)
            try:
                record, files = work.prepare(offer, running, busy)
            except _Failure as why:
                return Outcome(Result.NOTHING, why.problem, why.detail, why.missing)
            except OSError as error:
                return Outcome(Result.NOTHING, Problem.FILES, str(error))
            work.record = record
            try:
                work.bring_and_try(offer, files, cancel, tls)
                work.open(busy, cancel, open_timeout)
            except _Failure as why:
                return work.give_up(why)
            except CancelledError:
                return work.give_up(_Failure(Problem.CANCELLED))
            except OSError as error:
                return work.give_up(_Failure(Problem.FILES, str(error)))
            folder = Path(work.record.interface)
            try:
                work.switch()
            except _Failure as why:  # the new one, which is open, tries again
                return Outcome(Result.OPENED, why.problem, why.detail, folder=folder)
            return Outcome(Result.OPENED, folder=folder)
    except OSError as error:
        return Outcome(Result.LATER, Problem.FILES, str(error))


def resume(
    running: Path,
    place: Place,
    outside: Outside,
    *,
    wait: float = 0.0,
    keep: Sequence[str] = (),
    progress: Callable[[Progress], None] = _silent,
) -> Outcome:
    """Finish or undo what an update left; at every start, once the window works.

    Parameters
    ----------
    running : Path
        The folder of the interface that calls it.
    place, outside
        The PC.
    wait : float, optional
        Seconds to wait for the old version to let go of the update and to close. For the new
        version, after :func:`~omphys_gui.update.install_record.say_it_works` gave ``True``.
    keep : sequence of str, optional
        Distributions not to remove, because something is set to use them.
    progress : callable, optional
        Told of each step, in this thread.
    """
    if not any(place.updates.glob("update-*.json")):
        return Outcome(Result.NOTHING)
    end = time.monotonic() + wait
    try:
        with records.only_one(place.updates, wait) as mine:
            if not mine:
                return Outcome(Result.LATER, Problem.BUSY)
            try:
                record = records.read(place.updates)
            except RecordError as error:
                return Outcome(Result.NOTHING, Problem.OTHER_RECORD, str(error))
            if record is None:
                return Outcome(Result.NOTHING)
            if outside.installing():
                return Outcome(Result.LATER, Problem.BUSY)
            work = _Work(place, outside, progress)
            work.record = record
            return work.resume(running, end, {name.lower() for name in keep})
    except OSError as error:
        return Outcome(Result.LATER, Problem.FILES, str(error))


# ------------------------------------------------------------------ the steps
class _Work:
    """An update going on, with the lock held."""

    record: Record

    def __init__(
        self, place: Place, outside: Outside, progress: Callable[[Progress], None]
    ) -> None:
        self.place = place
        self.outside = outside
        self.progress = progress

    def write(self, phase: Phase | None = None, **changes: object) -> None:
        """Write the record down with some changes, and only then go by it."""
        if phase is not None:
            changes["phase"] = phase
        record = replace(self.record, **changes)  # type: ignore[arg-type]
        records.write(self.place.updates, record)
        self.record = record

    # -------------------------------------------------------------- step 0
    def prepare(
        self, offer: Offer, running: Interface, busy: Callable[[], bool]
    ) -> tuple[Record, tuple[File, ...]]:
        """Refuse what cannot go on, with nothing changed; return the record and the files."""
        self.progress(Progress(Step.CHECK))
        self._no_other_update(running)
        if self.outside.installing():
            raise _Failure(Problem.BUSY)
        if busy():
            raise _Failure(Problem.RUNNING)
        engine = None
        present: tuple[str, ...] = ()
        if offer.engine is not None:
            try:
                engine = self._engine_to_replace(offer.version)
                present = old.distributions(self.outside.wsl) if engine is not None else ()
            except OSError as error:
                raise _Failure(Problem.WSL, str(error)) from error
        there = [
            each.folder for each in self.outside.interfaces() if each.version == offer.version
        ]
        files = []
        needs = []
        if engine is not None and offer.engine is not None:
            files.append(offer.engine)
            needs.append((self.place.engine_disk, offer.engine))
        if not there:
            files.append(offer.interface)
            needs.append((offer.folder, offer.interface))
        missing = missing_space(
            [(self.place.updates, sum(file.size for file in files))]
            + [(folder, int(file.installed_size * MARGIN)) for folder, file in needs]
        )
        if missing:
            raise _Failure(Problem.NO_SPACE, missing=missing)
        record = Record(
            version=offer.version,
            phase=Phase.DOWNLOAD,
            old_version=running.version,
            old_interface=str(running.folder),
            old_engine=engine.distribution if engine is not None else "",
            old_engine_version=engine.version if engine is not None else "",
            distributions=present,
            interface=str(there[0]) if there else "",
            installed=bool(there),
        )
        return record, tuple(files)

    def _no_other_update(self, running: Interface) -> None:
        try:
            left = records.read(self.place.updates)
        except RecordError as error:
            raise _Failure(Problem.OTHER_RECORD, str(error)) from error
        if left is None:
            return
        # Only an old version is still to be removed: that is offered apart, too.
        if left.phase is Phase.CLEAN and same_folder(left.interface, running.folder):
            records.forget(self.place.updates)
            return
        raise _Failure(Problem.UNFINISHED)

    def _engine_to_replace(self, version: str) -> Engine | None:
        """Return the engine in use, if our installer made it and it is not of the new version."""
        current = self.engine_in_use()
        if not current:
            return None
        ours = old.engines(self.outside.wsl, self.place.engines)
        found = next((engine for engine in ours if engine.distribution == current), None)
        if found is None or found.version == version or is_older(version, found.version):
            return None
        return found

    def engine_in_use(self) -> str | None:
        """Return the distribution in the engine file; ``None`` without a file that can be read."""
        try:
            content = json.loads(records.read_text(self.place.engine_file))
        except (OSError, ValueError):
            return None
        if not isinstance(content, dict) or content.get("mode") != "wsl":
            return ""
        return str(content.get("wsl_distribution", ""))

    # -------------------------------------------------------------- steps 1 to 4
    def bring_and_try(
        self, offer: Offer, files: tuple[File, ...], cancel: Event, tls: ssl.SSLContext | None
    ) -> None:
        """Download, check, install and try both parts."""
        self.write()
        downloads = self.place.downloads
        shutil.rmtree(downloads, ignore_errors=True)
        total, before = sum(file.size for file in files), 0
        for file in files:

            def report(done: int, _: int, before: int = before) -> None:
                self.progress(Progress(Step.DOWNLOAD, before + done, total))

            try:
                download(file, downloads, cancel, report, tls)
            except DownloadError as error:
                raise _Failure(Problem.DOWNLOAD, str(error)) from error
            except WrongFileError as error:
                raise _Failure(Problem.WRONG_FILE, str(error)) from error
            before += file.size
        for file in files:
            if file is offer.engine:
                self._install_engine(offer, file)
            else:
                self._install_interface(offer, file)
            _go_on(cancel)
        self.write(Phase.TRY)
        self.progress(Progress(Step.TRY))
        ran = self.outside.try_interface(Path(self.record.interface))
        if ran.code != 0:
            raise _Failure(Problem.INTERFACE_DOES_NOT_WORK, f"{ran.detail} ({ran.code})")
        _go_on(cancel)
        shutil.rmtree(downloads, ignore_errors=True)

    def _checked(self, file: File) -> Path:
        path = self.place.downloads / file.name
        try:
            check(file, path)
        except WrongFileError as error:
            raise _Failure(Problem.WRONG_FILE, str(error)) from error
        return path

    def _install_engine(self, offer: Offer, file: File) -> None:
        """Install the engine beside the other; ``Install-Omphys.ps1`` tries it with a model."""
        self.write(Phase.ENGINE)
        self.progress(Progress(Step.INSTALL_ENGINE))
        draft = self.place.updates / "engine-new.json"
        draft.unlink(missing_ok=True)
        ran = self.outside.install_engine(file, self._checked(file), offer.version, draft)
        if ran.code != 0:
            failed = ran.code == FAILED_TRIAL
            problem = Problem.ENGINE_DOES_NOT_WORK if failed else Problem.ENGINE_NOT_INSTALLED
            raise _Failure(problem, f"{ran.detail} ({ran.code})")
        try:
            text = draft.read_text(encoding="utf-8")
            content = json.loads(text)
            name = content["wsl_distribution"]
            if content["mode"] != "wsl" or not isinstance(name, str) or not name:
                raise ValueError(text)
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise _Failure(Problem.ENGINE_NOT_INSTALLED, f"{draft.name}: {error!r}") from error
        # From here on the record has it, whatever happens to the file.
        self.write(engine=name, engine_file=text)
        draft.unlink(missing_ok=True)

    def _install_interface(self, offer: Offer, file: File) -> None:
        folder, number = offer.folder, 2
        while folder.exists():
            folder = offer.folder.with_name(f"{offer.folder.name}-{number}")
            number += 1
        self.write(Phase.INTERFACE, interface=str(folder), made_interface=True)
        self.progress(Progress(Step.INSTALL_INTERFACE))
        ran = self.outside.install_interface(self._checked(file), folder)
        if ran.code != 0 or not (folder / old.UNINSTALLER).is_file():
            raise _Failure(Problem.INTERFACE_NOT_INSTALLED, f"{ran.detail} ({ran.code})")
        self.write(installed=True)

    # -------------------------------------------------------------- step 5
    def open(self, busy: Callable[[], bool], cancel: Event, timeout: float) -> None:
        """Open the new interface and wait for it to say that it works."""
        while busy():
            _go_on(cancel)
            self.progress(Progress(Step.WAIT_FOR_RUN))
            time.sleep(0.5)
        self.write(Phase.OPEN)
        self.progress(Progress(Step.OPEN))
        try:
            opened = self.outside.open_interface(Path(self.record.interface))
        except OSError as error:
            raise _Failure(Problem.DID_NOT_OPEN, str(error)) from error
        end = time.monotonic() + timeout
        try:
            while not self._said():
                _go_on(cancel)
                code = opened.poll()
                # It may have said so, and been closed, since the last look.
                if code is not None and not self._said():
                    raise _Failure(Problem.DID_NOT_OPEN, f"it ended ({code})")
                if time.monotonic() > end:
                    raise _Failure(Problem.DID_NOT_OPEN, f"no answer in {timeout:.0f} s")
                time.sleep(0.2)
        except (_Failure, CancelledError):
            self._close(opened)
            raise

    def _said(self) -> bool:
        return records.said_it_works(self.place.updates, self.record)

    def _close(self, opened: Opened) -> None:
        if opened.poll() is None:
            opened.terminate()
        self._wait_until_closed(Path(self.record.interface), time.monotonic() + 15)

    def _wait_until_closed(self, folder: Path, end: float) -> None:
        while old.interface_in_use(folder) and time.monotonic() < end:
            if self.outside.closing.wait(0.3):
                return

    # -------------------------------------------------------------- step 6
    def switch(self, *, again: bool = False) -> None:
        """Make the engine file point to the new engine.

        ``again``: some time has passed since the engine was tried, so it is tried once more.
        """
        self.write(Phase.SWITCH)
        self.progress(Progress(Step.SWITCH))
        name = self.record.engine
        if name:
            current = self.engine_in_use()
            if current not in (None, self.record.old_engine, name):
                raise _Failure(Problem.ENGINE_DOES_NOT_WORK, f"{current} was chosen meanwhile")
            if again:
                self._try_engine(name)
            if current != name:
                try:
                    records.write_whole(self.place.engine_file, self.record.engine_file)
                except OSError as error:
                    raise _Failure(Problem.ENGINE_FILE, str(error)) from error
        self.write(Phase.CLEAN, tries=0)

    def _try_engine(self, name: str) -> None:
        try:
            present = old.distributions(self.outside.wsl)
        except OSError as error:
            raise _Failure(Problem.WSL, str(error)) from error
        if name not in present:
            raise _Failure(Problem.ENGINE_DOES_NOT_WORK, f"{name} is not there")
        said = old.look_inside(self.outside.wsl, name, "trial", as_root=False)
        if "done" not in said and self.record.tries + 1 < MOST_TRIES:
            raise _Failure(Problem.WSL, f"{name} does not answer")
        if "done" not in said or "solved" not in said:
            raise _Failure(Problem.ENGINE_DOES_NOT_WORK, f"{name} did not solve the model")

    # -------------------------------------------------------------- the next start
    def resume(self, running: Path, end: float, keep: set[str]) -> Outcome:
        """Finish, if the new interface works or is in use already; undo otherwise."""
        record = self.record
        new = Path(record.interface) if record.interface else None
        is_new = same_folder(record.interface, running)
        if is_new and record.interface in record.uninstalling:
            return Outcome(Result.OPEN_OLD, folder=Path(record.old_interface))
        if record.phase is not Phase.CLEAN:
            works = is_new or record.phase is Phase.SWITCH
            works = works or (record.phase is not Phase.UNDO and self._said())
            # Without its engine only when the interface was there before this update.
            if not works or (record.old_engine and not record.engine):
                return self.undo()
            try:
                self.switch(again=True)
            except _Failure as why:
                if why.problem is not Problem.ENGINE_DOES_NOT_WORK:
                    self.write(tries=self.record.tries + 1)
                    return Outcome(Result.LATER, why.problem, why.detail, folder=new)
                if not is_new:
                    return self.undo(why)
                gone = self._remove_new_engines()
                records.forget(self.place.updates)
                return Outcome(
                    Result.OLD_ENGINE_KEPT, why.problem, why.detail, folder=new, removals=gone
                )
        if is_new:
            return self._remove_old(end, keep)
        if new is not None and (new / old.UNINSTALLER).is_file():
            return Outcome(Result.OPEN_NEW, folder=new)
        # The user removed the new interface since; this one works with the new engine.
        records.forget(self.place.updates)
        return Outcome(Result.NOTHING)

    # -------------------------------------------------------------- step 7
    def _remove_old(self, end: float, keep: set[str]) -> Outcome:
        self.progress(Progress(Step.REMOVE_OLD))
        record = self.record
        gone = []
        folder = Path(record.old_interface)
        if folder.exists() and not same_folder(folder, record.interface):
            self._wait_until_closed(folder, end)
            gone.append(self._remove_interface(folder, record.old_version))
        engine = Engine(record.old_engine, record.old_engine_version)
        # A candidate is tried beside a final version and may use its engine, which then stays.
        borrowed = is_before_release(record.old_version) and not is_before_release(engine.version)
        if record.engine and not borrowed and engine.distribution.lower() not in keep:
            gone += self._remove_old_engine(engine)
        kept = any(removal.kept is not None for removal in gone)
        if kept and self._try_again():
            return Outcome(Result.LATER, removals=tuple(gone))
        self._end()
        return Outcome(Result.OLD_KEPT if kept else Result.DONE, removals=tuple(gone))

    def _try_again(self) -> bool:
        """Count a start that could not remove something; ``False`` if it was the last one."""
        if self.outside.closing.is_set():  # it had no time to: it does not count
            return True
        if self.record.tries + 1 >= MOST_TRIES:
            return False
        self.write(tries=self.record.tries + 1)
        return True

    def _remove_old_engine(self, engine: Engine) -> list[Removal]:
        try:
            present = old.distributions(self.outside.wsl)
        except OSError as error:
            return [Removal(engine, Kept.CANNOT_LOOK, str(error))]
        # Never without another that is there and in use.
        if engine.distribution not in present or self.engine_in_use() != self.record.engine:
            return []
        if self.record.engine not in present:
            return []
        documents, engines = self.place.documents, self.place.engines
        return [old.remove_engine(self.outside.wsl, engine, documents, engines)]

    # -------------------------------------------------------------- undoing
    def give_up(self, why: _Failure) -> Outcome:
        """Undo what this update did, unless the program is closing: the next start does it."""
        if self.outside.closing.is_set():
            return Outcome(Result.LATER, why.problem, why.detail)
        return self.undo(why)

    def undo(self, why: _Failure | None = None) -> Outcome:
        """Remove the new version: the interface first, and its engine only if that is gone."""
        self.progress(Progress(Step.UNDO))
        problem, detail = (why.problem, why.detail) if why is not None else (None, "")
        if self.outside.installing():
            return Outcome(Result.LATER, problem or Problem.BUSY, detail)
        self.write(Phase.UNDO)
        gone: tuple[Removal, ...] = ()
        folder = Path(self.record.interface)
        if self.record.made_interface and folder.exists():
            gone = (self._remove_interface(folder, self.record.version),)
        if all(removal.kept is None for removal in gone):
            gone += self._remove_new_engines()
        kept = any(removal.kept is not None for removal in gone)
        if kept and self._try_again():
            return Outcome(Result.LATER, problem, detail, removals=gone)
        self._end()
        return Outcome(Result.UNDONE, problem, detail, removals=gone)

    def _remove_new_engines(self) -> tuple[Removal, ...]:
        """Remove the engines that this update made: with its version, and not there before."""
        if not self.record.old_engine:
            return ()
        name = re.compile(
            rf"{re.escape(old.ENGINE)}-{re.escape(self.record.version)}(-\d+)?", re.IGNORECASE
        )
        before = {each.lower() for each in self.record.distributions}
        before.add((self.engine_in_use() or "").lower())
        made = [
            path
            for path in sorted(self.place.engines.glob("*.json"))
            if name.fullmatch(path.stem) and path.stem.lower() not in before
        ]
        if not made:
            return ()
        engines = [Engine(path.stem, self.record.version) for path in made]
        try:
            present = old.distributions(self.outside.wsl)
        except OSError as error:
            return tuple(Removal(engine, Kept.CANNOT_LOOK, str(error)) for engine in engines)
        gone = []
        for path, engine in zip(made, engines, strict=True):
            if engine.distribution not in present:
                path.unlink(missing_ok=True)
            elif self.record.made_interface and self.record.installed:
                # The new version was complete: somebody may have used it.
                gone.append(
                    old.remove_engine(
                        self.outside.wsl, engine, self.place.documents, self.place.engines
                    )
                )
            else:
                gone.append(self._unregister(engine, path))
        return tuple(gone)

    def _unregister(self, engine: Engine, path: Path) -> Removal:
        answer = self.outside.wsl(["--unregister", engine.distribution])
        if answer.code != 0:
            return Removal(engine, Kept.NOT_REMOVED, " ".join(answer.lines))
        path.unlink(missing_ok=True)
        return Removal(engine)

    def _remove_interface(self, folder: Path, version: str) -> Removal:
        """Remove an interface, also one whose installer or uninstaller did not end."""
        part = Interface(version, folder)
        listed = any(same_folder(each.folder, folder) for each in self.outside.interfaces())
        # An uninstaller begins by leaving the list; it started after the files were copied.
        half_removed = str(folder) in self.record.uninstalling and not listed
        has_uninstaller = (folder / old.UNINSTALLER).is_file()
        never_ended = same_folder(folder, self.record.interface) and not self.record.installed
        if half_removed or (never_ended and not has_uninstaller):
            if old.interface_in_use(folder):
                return Removal(part, Kept.IN_USE)
            try:
                self.outside.discard(folder)
            except OSError as error:
                return Removal(part, Kept.NOT_REMOVED, str(error))
            return Removal(part)
        if not has_uninstaller:
            return Removal(part, Kept.CANNOT_LOOK, f"no {old.UNINSTALLER}")

        def uninstall(program: Path) -> Worker | None:
            if str(folder) not in self.record.uninstalling:
                self.write(uninstalling=(*self.record.uninstalling, str(folder)))
            return self.outside.uninstall(program)

        return old.remove_interface(
            part, self.place.documents, uninstall=uninstall, stop=self.outside.closing
        )

    def _end(self) -> None:
        shutil.rmtree(self.place.downloads, ignore_errors=True)
        (self.place.updates / "engine-new.json").unlink(missing_ok=True)
        records.forget(self.place.updates)


def _go_on(cancel: Event) -> None:
    if cancel.is_set():
        raise CancelledError
