"""The button *Update* and what an earlier update left (ADR 0074, part 5).

:mod:`omphys_gui.update.install` does the work, in a thread; here are the bar, the exchange of
windows and what is said at the end. The thread never touches the window: it sends what happens,
and asks before the new version opens.
"""

from __future__ import annotations

import ssl
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING, NamedTuple

from PySide6.QtCore import QCoreApplication, QObject, QStandardPaths, Signal
from PySide6.QtWidgets import QApplication

from omphys_gui import __version__
from omphys_gui.model.run import EngineSettings
from omphys_gui.qt.old_versions import AVAILABLE, keep, outcome_text
from omphys_gui.qt.update_bar import UpdateBar
from omphys_gui.update import install_programs
from omphys_gui.update import install_record as records
from omphys_gui.update import old_versions as old
from omphys_gui.update.install import (
    Offer,
    Outcome,
    Outside,
    Place,
    Problem,
    Progress,
    Result,
    Step,
    install,
    resume,
)
from omphys_gui.update.installed import INSTALLER_FILE
from omphys_gui.update.notice import Release
from omphys_gui.update.old_versions import Interface
from omphys_gui.update.versions import is_older
from omphys_runner import engine_file

if TYPE_CHECKING:
    from omphys_gui.qt.main_window import MainWindow

HANDOVER = 60.0
"""Seconds for the old version to close, once the new one said that it works."""

WSL_TIMEOUT = 60.0
"""Seconds for WSL to say whether the engine in use is ours."""

_LAST_WAIT = 3.0
"""Seconds that the program, as it closes, gives the update to stop; the next start goes on."""

Arguments = Callable[[], Sequence[str]]


@dataclass(frozen=True, slots=True)
class Program:
    """The Omphys in use and its PC; the tests give others.

    Parameters
    ----------
    running : Interface
        The version in use and its folder.
    place : Place
        Where things are.
    outside : callable
        Makes the :class:`~omphys_gui.update.install.Outside`, from the event of the program
        closing and what gives the arguments of the new window.
    offered : callable
        What the button would install, or ``None`` where it must not; it may take seconds.
    """

    running: Interface
    place: Place
    outside: Callable[[Event, Arguments], Outside]
    offered: Callable[[Release, EngineSettings], Offer | None]


def this_program() -> Program | None:
    """Return the real one, or ``None`` if our Windows installer did not make this Omphys."""
    folder = Path(sys.prefix)
    script = folder / install_programs.ENGINE_SCRIPT
    needed = (folder / old.UNINSTALLER, folder / INSTALLER_FILE, script)
    if not AVAILABLE or not all(file.is_file() for file in needed):
        return None
    ours = old.record_folder().parent
    place = Place(
        updates=ours / "updates",
        engines=old.record_folder(),
        engine_file=engine_file.default_path(),
        documents=Path(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        ),
        engine_disk=ours.parent,
    )

    def outside(closing: Event, arguments: Arguments) -> Outside:
        return install_programs.Windows(place, script, arguments, closing=closing)

    running = Interface(__version__, folder)
    return Program(running, place, outside, partial(offered, folder.parent))


def offered(programs: Path, release: Release, settings: EngineSettings) -> Offer | None:
    """Return what to install, or ``None`` if the commands must be shown instead.

    The button replaces the engine too, so the one in use must be ours, or there must be none.
    """
    offer = install_programs.offer(release, programs)
    if offer is None or not settings.use_engine_file or not _can_write(programs):
        return None
    try:
        engine = engine_file.read()
    except engine_file.EngineFileError:
        return None
    if engine is None:
        return replace(offer, engine=None)
    if engine.mode != "wsl" or offer.engine is None:
        return None
    stop = Event()
    timer = threading.Timer(WSL_TIMEOUT, stop.set)
    timer.daemon = True
    timer.start()
    name = engine.wsl_distribution
    # The one without a version in its name would be started only to know whose it is.
    without = () if name.lower() == old.ENGINE.lower() else (old.ENGINE,)
    try:
        ours = old.engines(partial(old.run_wsl, stop=stop), old.record_folder(), without)
    except OSError:  # the update itself will say that WSL does not answer
        return offer
    finally:
        timer.cancel()
    found = next((each for each in ours if each.distribution == name), None)
    if found is None:
        return None
    if found.version == offer.version or is_older(offer.version, found.version):
        return replace(offer, engine=None)
    return offer


def _can_write(folder: Path) -> bool:
    """Whether this user may install there: not if it was installed for everyone."""
    try:
        with tempfile.TemporaryFile(dir=folder):
            return True
    except OSError:
        return False


class _Question:
    """Whether the old window may give place to the new one, asked by the thread."""

    def __init__(self) -> None:
        self.answered = Event()
        self.wait = True


class _End(NamedTuple):
    outcome: Outcome
    version: str
    old_version: str


class Updating(QObject):
    """Updates this Omphys when asked, and at the start ends what an update left.

    Parameters
    ----------
    window : MainWindow
        The window, which closes when the new one works.
    bar : UpdateBar
        Where to tell.
    program : Program, optional
        This Omphys; ``None`` where there is no button.
    """

    _sent = Signal(object)

    def __init__(self, window: MainWindow, bar: UpdateBar, program: Program | None) -> None:
        super().__init__(window)
        self._window = window
        self._bar = bar
        self._program = program
        self._thread: threading.Thread | None = None
        self._closing, self._cancel = Event(), Event()
        self._offer: Offer | None = None
        self._tls: ssl.SSLContext | None = None
        self._version = ""
        self._agreed = False
        self._asked = ""
        self._step: Step | None = None
        self._told_at = 0.0
        self._arguments: tuple[str, ...] = ()
        self._then: Callable[[], None] = lambda: None
        self.working = False
        """Whether an update is going on: the bar is taken."""
        self._sent.connect(self._receive)
        application = QCoreApplication.instance()
        if application is not None:
            application.aboutToQuit.connect(self.stop)

    # ------------------------------------------------------------------ what is asked of it
    def offered(self, release: Release) -> Offer | None:
        """Return what the button would install, or ``None``; call it in another thread."""
        if self._program is None:
            return None
        return self._program.offered(release, self._window.engine_settings)

    def begin(self, offer: Offer, tls: ssl.SSLContext | None = None) -> None:
        """Update to a version; the window goes on in use meanwhile.

        Parameters
        ----------
        offer : Offer
            What :meth:`offered` returned.
        tls : ssl.SSLContext, optional
            Whom to trust as the server of the files: as for the list they are in
            (:class:`~omphys_gui.update.notice.Source`), the system's authorities by default.
        """
        if self.working or self._program is None:
            return
        self._offer, self._tls, self._version = offer, tls, offer.version
        self._agreed = False
        self._bar.work(self.tr("Getting ready to update..."), self.cancel)
        self._work(partial(self._install, self._program, offer, tls))

    def start(self, then: Callable[[], None]) -> None:
        """Say that this version works, and finish or undo what an update left.

        Call it once, when the window is shown. ``then`` is what else has something to say at the
        start: it is called when there is no update to finish and nothing being told of one.
        """
        if self._program is None or not self._left(self._program):
            then()
            return
        self._then = then
        self._window.when_it_works(self._resume)

    def cancel(self) -> None:
        """Give up; the step that began ends first."""
        self._cancel.set()
        self._bar.work(self.tr("Cancelling, once the step going on ends..."))

    def stop(self) -> None:
        """Stop because the program closes: the next start goes on from the record."""
        self._closing.set()  # before the other: nothing is undone now
        self._cancel.set()
        if self._thread is not None:
            self._thread.join(_LAST_WAIT)

    # ------------------------------------------------------------------ in the thread
    def _work(self, call: Callable[[], _End]) -> None:
        self.working = True
        self._step, self._asked = None, ""
        self._cancel.clear()

        def run() -> None:
            try:
                end = call()
            except Exception as error:  # noqa: BLE001 (else the bar would wait for ever)
                end = _End(Outcome(Result.LATER, Problem.FILES, repr(error)), "", "")
            self._send(end)

        # A daemon: the program closes in the middle, and the next start goes on.
        self._thread = threading.Thread(target=run, name="omphys-updating", daemon=True)
        self._thread.start()

    def _install(self, program: Program, offer: Offer, tls: ssl.SSLContext | None) -> _End:
        outcome = install(
            offer,
            program.running,
            program.place,
            program.outside(self._closing, lambda: self._arguments),
            busy=self._busy,
            cancel=self._cancel,
            progress=self._report,
            tls=tls,
        )
        return _End(outcome, offer.version, program.running.version)

    def _finish(self, program: Program, keep: tuple[str, ...]) -> _End:
        place, folder = program.place, program.running.folder
        try:
            left = records.read(place.updates)
        except (records.RecordError, OSError):
            left = None
        try:
            waited_for = records.say_it_works(place.updates, folder)
        except OSError:  # the old version gives up on this one, and undoes the update
            waited_for = False
        outcome = resume(
            folder,
            place,
            program.outside(self._closing, tuple),
            wait=HANDOVER if waited_for else 0.0,
            keep=keep,
            progress=self._report,
        )
        return _End(outcome, left.version if left else "", left.old_version if left else "")

    def _busy(self) -> bool:
        """Whether to wait: at the beginning for a run, later for all that keeps the window."""
        if self._step is Step.CHECK:
            return self._window.running
        question = _Question()
        self._send(question)
        while not question.answered.wait(0.1):
            if self._cancel.is_set():
                return True
        return question.wait

    def _report(self, progress: Progress) -> None:
        now = time.monotonic()
        same = progress.step is self._step
        if same and progress.done < progress.total and now - self._told_at < 0.2:
            return
        self._step, self._told_at = progress.step, now
        self._send(progress)

    def _send(self, what: object) -> None:
        try:
            self._sent.emit(what)
        except RuntimeError:  # the window went away meanwhile
            return

    # ------------------------------------------------------------------ in the window
    def _receive(self, what: object) -> None:
        if isinstance(what, Progress):
            self._show(what)
        elif isinstance(what, _Question):
            what.wait = self._must_wait()
            what.answered.set()
        elif isinstance(what, _End):
            self.working = False
            self._log(what.outcome)
            if self._offer is not None:
                offer, self._offer = self._offer, None
                self._installed(offer, what)
            else:
                self._resumed(what)

    def _show(self, progress: Progress) -> None:
        if progress.step is Step.WAIT_FOR_RUN:  # said by _must_wait, which knows for what
            return
        if self._cancel.is_set() and progress.step is not Step.UNDO:
            return
        finishing = self.tr("Finishing the update: removing the older version...")
        text = {
            Step.CHECK: self.tr("Getting ready to update..."),
            Step.DOWNLOAD: self.tr("Downloading Omphys {0}: {1} of {2}"),
            Step.INSTALL_ENGINE: self.tr(
                "Installing the engine of Omphys {0}. This takes some minutes; you can go on "
                "working."
            ),
            Step.INSTALL_INTERFACE: self.tr("Installing the interface of Omphys {0}..."),
            Step.TRY: self.tr("Trying Omphys {0}..."),
            Step.OPEN: self.tr("Opening Omphys {0}. This window closes when the new one works."),
            Step.SWITCH: self.tr("Finishing the update..."),
            Step.REMOVE_OLD: finishing,
            Step.UNDO: self.tr("Undoing the update..."),
        }[progress.step]
        text = text.format(self._version, size_text(progress.done), size_text(progress.total))
        late = progress.step in (Step.SWITCH, Step.REMOVE_OLD, Step.UNDO)
        cancel = None if late or self._offer is None else self.cancel
        self._bar.work(text, cancel, progress.done, progress.total)

    def _must_wait(self) -> bool:
        """Whether the new version must not open yet; if it may, the old window is held."""
        if self._cancel.is_set():
            return True
        if self._agreed:
            return False
        window = self._window
        why = ""
        if window.running:
            why = self.tr("Omphys {0} is ready. It opens when the run ends.")
        elif window.unsaved:
            why = self.tr(
                "Omphys {0} is ready. There are changes to save before this window gives place to "
                "the new one."
            )
        elif QApplication.activeModalWidget() is not None:
            return True
        if not why:
            self._agree()
            return False
        if why != self._asked:
            self._asked = why
            buttons = [] if window.running else [(self.tr("Save and open"), self._save)]
            self._bar.work(why.format(self._version), self.cancel, buttons=buttons)
        return True

    def _save(self) -> None:
        if not self._cancel.is_set() and self._window.confirm_discard():
            self._agree()

    def _agree(self) -> None:
        """Keep the window as it is: what is changed from here on would not reach the new one."""
        self._agreed = True
        self._arguments = self._model()
        self._window.hold(on=True)

    def _model(self) -> tuple[str, ...]:
        path = self._window.model_path
        return (str(path.absolute()),) if path is not None and path.is_file() else ()

    # ------------------------------------------------------------------ the end of an update
    def _installed(self, offer: Offer, end: _End) -> None:
        outcome = end.outcome
        if outcome.result is Result.OPENED:
            if not self._window.leave():
                self._window.hold(on=False)
                self._bar.say(
                    self.tr("Omphys {0} is open. Close this window to end the update.").format(
                        end.version
                    )
                )
            return
        self._window.hold(on=False)
        buttons = []
        if outcome.result is not Result.LATER and outcome.problem not in (
            Problem.OTHER_RECORD,
            Problem.UNFINISHED,
        ):
            buttons = [(self.tr("Try again"), partial(self.begin, offer, self._tls))]
        self._bar.say(self._failure(outcome), buttons=buttons)

    def _failure(self, outcome: Outcome) -> str:
        problem = outcome.problem or Problem.FILES
        said = [self._why(problem).format(size_text(outcome.missing))]
        if outcome.result is Result.NOTHING:
            said.append(self.tr("Nothing was changed."))
        elif outcome.result is Result.UNDONE:
            said.append(self.tr("This version goes on as it was."))
        else:
            said.append(self.tr("Omphys tries to put this right the next time it opens."))
        return "\n".join([" ".join(said), *self._kept(outcome)])

    def _why(self, problem: Problem) -> str:
        return {
            Problem.BUSY: self.tr(
                "Another update or installation of Omphys is going on. Try again when it ends."
            ),
            Problem.OTHER_RECORD: self.tr(
                "Another version of Omphys began an update that this one cannot finish. Open that "
                "version."
            ),
            Problem.UNFINISHED: self.tr(
                "An earlier update is not finished. Close Omphys and open it again to finish it."
            ),
            Problem.RUNNING: self.tr("A model is running. Update when it ends."),
            Problem.NO_SPACE: self.tr("There is not enough room on the disk: free {0} more."),
            Problem.DOWNLOAD: self.tr(
                "The download failed. Check the connection to the internet and try again."
            ),
            Problem.WRONG_FILE: self.tr(
                "The downloaded file is not the published one, and was not used. If it happens "
                "again, report it."
            ),
            Problem.WSL: self.tr(
                "Windows did not answer about the engine (WSL). Try again; if it goes on, restart "
                "the computer."
            ),
            Problem.ENGINE_NOT_INSTALLED: self.tr("The new engine could not be installed."),
            Problem.ENGINE_DOES_NOT_WORK: self.tr("The new engine did not solve a test model."),
            Problem.INTERFACE_NOT_INSTALLED: self.tr("The new interface could not be installed."),
            Problem.INTERFACE_DOES_NOT_WORK: self.tr("The new interface does not work here."),
            Problem.DID_NOT_OPEN: self.tr("The new version did not open."),
            Problem.ENGINE_FILE: self.tr("It was not possible to change to the new engine."),
            Problem.FILES: self.tr("A file could not be read or written."),
            Problem.CANCELLED: self.tr("The update was cancelled."),
        }[problem]

    # ------------------------------------------------------------------ the start
    @staticmethod
    def _left(program: Program) -> bool:
        return any(program.place.updates.glob("update-*.json"))

    def _resume(self) -> None:
        if self._program is None or self.working:
            return
        settings = self._window.engine_settings
        by_hand = "" if settings.use_engine_file else settings.wsl_distribution
        self._work(partial(self._finish, self._program, (by_hand,) if by_hand else ()))

    def _resumed(self, end: _End) -> None:
        outcome = end.outcome
        text, buttons = "", []
        if outcome.result is Result.DONE:
            text = self.tr("Omphys was updated to {0}.").format(end.version)
        elif outcome.result is Result.OLD_KEPT:
            text = self.tr(
                "Omphys was updated to {0}, but the older version could not be removed. To remove "
                "it later, use Remove older versions, in the menu Help."
            ).format(end.version)
            keep(removal.part for removal in outcome.removals if removal.kept is not None)
        elif outcome.result is Result.OLD_ENGINE_KEPT:
            text = self.tr(
                "Omphys was updated to {0}, but its engine does not work here: the engine of "
                "before stays in use."
            ).format(end.version)
        elif outcome.result is Result.UNDONE:
            text = self.tr(
                "The update to Omphys {0} did not get to its end and was undone. This version "
                "goes on as it was."
            ).format(end.version)
        elif outcome.result in (Result.OPEN_NEW, Result.OPEN_OLD) and outcome.folder is not None:
            if outcome.result is Result.OPEN_NEW:
                text = self.tr("Omphys {0} is installed, and this is an older version.")
                version = end.version
            else:
                text = self.tr(
                    "The update to this version was being undone. Go back to Omphys {0}."
                )
                version = end.old_version
            text = text.format(version)
            name = self.tr("Open Omphys {0}").format(version)
            buttons = [(name, partial(self._change_to, outcome.folder))]
        elif outcome.problem is Problem.OTHER_RECORD:
            text = self._why(Problem.OTHER_RECORD)
        elif outcome.result is Result.LATER and outcome.problem is not Problem.BUSY:
            text = self.tr(
                "The update is not finished yet. Omphys tries again the next time it opens."
            )
        if text:
            text = "\n".join([text, *self._kept(outcome)])
            self._bar.say(text, buttons=buttons, closed=self._others)
        else:  # nothing to say, or another window does it
            self._bar.close_bar()
            self._others()

    def _others(self) -> None:
        """Give the turn to what else has something to say, unless an update still waits."""
        if self._program is not None and not self._left(self._program):
            then, self._then = self._then, lambda: None
            then()

    def _change_to(self, folder: Path) -> None:
        if self._program is None:
            return
        if not folder.is_dir():
            self._bar.say(self.tr("The new version did not open."))
        elif self._window.close():
            self._program.outside(Event(), self._model).open_interface(folder)

    # ------------------------------------------------------------------ parts
    @staticmethod
    def _kept(outcome: Outcome) -> list[str]:
        """Say what was not removed, and where the files of the user are."""
        return [
            outcome_text(removal)
            for removal in outcome.removals
            if removal.kept is not None or removal.copies is not None
        ]

    def _log(self, outcome: Outcome) -> None:
        if outcome.problem is not None and outcome.problem is not Problem.CANCELLED:
            name = outcome.problem.name.lower()
            self._window.log.write(
                self.tr("Update: {0}").format(f"{name} {outcome.detail}".strip())
            )


def size_text(count: int) -> str:
    """Return a number of bytes for a person; what is missing is never said to be nothing."""
    if count >= 10**9:
        return f"{count / 1e9:.1f} GB"
    return f"{max(1, round(count / 1e6))} MB"
