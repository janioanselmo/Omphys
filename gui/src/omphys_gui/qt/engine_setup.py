"""The button *Install the engine*, in the bar over the window (ADR 0074, engine button).

:mod:`omphys_gui.update.engine_setup` does the work, in a thread; here is what the user reads and
presses. The window can be used meanwhile: only a run needs the engine.
"""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING

from PySide6.QtCore import QCoreApplication, QObject, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QMenu

from omphys_gui.model import guide
from omphys_gui.model.run import EngineSettings
from omphys_gui.qt.update_bar import UpdateBar
from omphys_gui.qt.updates import omphys_source
from omphys_gui.qt.updating import size_text, this_program
from omphys_gui.update import install_programs, notice
from omphys_gui.update.engine_setup import (
    Outcome,
    Outside,
    Progress,
    Result,
    Step,
    Trouble,
    read_note,
    set_up,
)
from omphys_gui.update.install import Place

if TYPE_CHECKING:
    from omphys_gui.qt.main_window import MainWindow

ADDRESS = "https://github.com/janioanselmo/Omphys/releases/download/v{0}/omphys-update.json"
"""The signed list of one version; that of the updater is always of the latest."""

DOWNLOAD_GB, DISK_GB = 1, 6
"""Said before anything is asked of the network, so rounded and not read from the list. Version
1.5.0: 1.0 GB to download; 1.0 + 1.2 x 4.0 GB of disk while it installs."""

_LAST_WAIT = 3.0
"""Seconds that the program, as it closes, gives the work to stop."""


@dataclass(frozen=True, slots=True)
class Setup:
    """The PC and the engine it would get; the tests give others.

    Parameters
    ----------
    version : str
        The version of the window, and so of the engine.
    place : Place
        Where things are.
    outside : callable
        Makes the :class:`~omphys_gui.update.engine_setup.Outside`, from the event of the program
        closing.
    source : callable
        Returns where the signed list of a version is.
    """

    version: str
    place: Place
    outside: Callable[[Event], Outside]
    source: Callable[[str], notice.Source]


def this_setup() -> Setup | None:
    """Return the real one, or ``None`` if our Windows installer did not make this Omphys."""
    program = this_program()
    if program is None:
        return None
    place, script = program.place, Path(sys.prefix) / install_programs.ENGINE_SCRIPT

    def outside(closing: Event) -> Outside:
        return install_programs.Windows(place, script, closing=closing)

    return Setup(program.running.version, place, outside, source_of)


def source_of(version: str) -> notice.Source:
    """Return where the signed list of a version is, with the keys of the updater."""
    return replace(omphys_source(), address=ADDRESS.format(version))


def reached_by_hand(settings: EngineSettings) -> bool:
    """Whether the user said how to reach an engine, in the engine settings.

    The box of the engine file alone says nothing: without that file the dialog turns it off.
    """
    how = replace(settings, use_engine_file=True, processes=1, jobs=0)
    return how != EngineSettings()


class EngineSetup(QObject):
    """Offers the engine where there is none, and installs it when asked.

    Parameters
    ----------
    window : MainWindow
        The window.
    bar : UpdateBar
        Where to tell; one message at a time, with those about new versions.
    setup : Setup, optional
        The PC; ``None`` where there is no button.
    """

    _sent = Signal(object)

    def __init__(self, window: MainWindow, bar: UpdateBar, setup: Setup | None) -> None:
        super().__init__(window)
        self._window = window
        self._bar = bar
        self._setup = setup
        self._closing, self._cancel = Event(), Event()
        self._thread: threading.Thread | None = None
        self._then: Callable[[], None] = lambda: None
        self._step: Step | None = None
        self._told_at = 0.0
        self._offering = False
        self.working = False
        """Whether the engine is being installed: the bar is taken."""
        self._sent.connect(self._receive)
        application = QCoreApplication.instance()
        if application is not None:
            application.aboutToQuit.connect(self.stop)

    # ------------------------------------------------------------------ whether it is needed
    @property
    def needed(self) -> bool:
        """Whether there is no engine and this window can install one."""
        return (
            self._setup is not None
            and not self._setup.place.engine_file.is_file()
            and not reached_by_hand(self._window.engine_settings)
        )

    def start(self, then: Callable[[], None]) -> None:
        """Offer the engine if there is none, or to go on with it.

        Call it once, when the window is shown. ``then`` is what else has something to say at the
        start: it is called when the message about the engine is closed, or if there is none.
        """
        if not self.needed:
            then()
            return
        self._then = then
        self.offer()

    def require(self) -> bool:
        """Return whether a run may begin; if there is no engine, offer it instead."""
        if not self.needed:
            if self._offering:  # it came by another way
                self._bar.close_bar()
            return True
        if not self.working and not self._window.updating.working:
            self.offer()
        return False

    def add_to_menu(self, menu: QMenu) -> None:
        """Add the installation to a menu; it is there only while there is no engine."""
        action = QAction(self.tr("&Install the engine..."), menu)
        action.triggered.connect(lambda _checked=False: self.offer())
        menu.addAction(action)

        def show() -> None:
            action.setVisible(self.needed)
            action.setEnabled(not self.working and not self._window.updating.working)

        show()
        menu.aboutToShow.connect(show)

    def offer(self) -> None:
        """Say what the engine is and what it takes, with the button that installs it."""
        if self._setup is None or self.working:
            return
        note = read_note(self._setup.place)
        if note is not None and note.version == self._setup.version:
            text = self.tr(
                "The installation of the engine, which does the calculations, has not ended. "
                "Continue it from where it stopped?"
            )
            name = self.tr("Continue")
        else:
            text = self.tr(
                "To run models, Omphys needs its engine, which does the calculations.\n"
                "It downloads about {0} GB and needs {1} GB of disk. Windows may ask for "
                "permission and may need to restart. Meanwhile, you can go on working."
            ).format(DOWNLOAD_GB, DISK_GB)
            name = self.tr("Install the engine")
        self._say(text, [(name, self.begin)], close=self.tr("Later"))
        self._offering = True

    # ------------------------------------------------------------------ the work
    def begin(self) -> None:
        """Install the engine, or go on; the window goes on in use meanwhile."""
        if self._setup is None or self.working:
            return
        setup = self._setup
        self.working, self._offering, self._step = True, False, None
        self._cancel.clear()
        self._bar.work(self.tr("Checking this computer..."), self.cancel)

        def run() -> None:
            try:
                outcome = set_up(
                    setup.version,
                    setup.source(setup.version),
                    setup.place,
                    setup.outside(self._closing),
                    cancel=self._cancel,
                    progress=self._report,
                )
            except Exception as error:  # noqa: BLE001 (else the bar would wait for ever)
                outcome = Outcome(Result.NOT_YET, Trouble.FILES, repr(error))
            self._send(outcome)

        # A daemon: the program closes in the middle, and the next start offers to go on.
        self._thread = threading.Thread(target=run, name="omphys-engine-setup", daemon=True)
        self._thread.start()

    def cancel(self) -> None:
        """Give up; the step that began ends first."""
        self._cancel.set()
        self._bar.work(self.tr("Cancelling, once the step going on ends..."))

    def stop(self) -> None:
        """Stop because the program closes."""
        self._closing.set()  # before the other: what was downloaded stays
        self._cancel.set()
        if self._thread is not None:
            self._thread.join(_LAST_WAIT)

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
        elif isinstance(what, Outcome):
            self.working = False
            self._end(what)

    def _show(self, progress: Progress) -> None:
        if self._cancel.is_set() and progress.step is not Step.INSTALL:
            return
        text = {
            Step.CHECK: self.tr("Checking this computer..."),
            Step.WAIT: self.tr("Waiting for an installation of Omphys that is going on..."),
            Step.WSL: self.tr("Checking this computer..."),
            Step.PERMISSION: self.tr(
                "Preparing Windows. When it asks for permission, choose Yes; if you see no "
                "question, look for a shield flashing in the taskbar."
            ),
            Step.DOWNLOAD: self.tr("Downloading the engine: {0} of {1}").format(
                size_text(progress.done), size_text(progress.total)
            ),
            Step.INSTALL: self.tr(
                "Installing the engine and trying it with a small model. This takes some "
                "minutes; you can go on working."
            ),
        }[progress.step]
        cancel = None if progress.step is Step.INSTALL else self.cancel
        self._bar.work(text, cancel, progress.done, progress.total)

    def _end(self, outcome: Outcome) -> None:
        if outcome.detail:
            name = (outcome.trouble or Trouble.FILES).name.lower()
            self._window.log.write(self.tr("Engine: {0}").format(f"{name} {outcome.detail}"))
        if outcome.result is Result.READY:
            self._window.use_engine_file()
            self._say(self.tr("Ready: the engine is installed. You can run models now."), [])
        elif outcome.result is Result.RESTART:
            self._say(
                self.tr(
                    "Now restart Windows: save your work and choose Restart, not Shut down. "
                    "Then open Omphys, which continues from here."
                ),
                [],
            )
        elif outcome.trouble is Trouble.CANCELLED:
            self._say(self.tr("The installation of the engine was cancelled."), [])
        elif outcome.trouble is not Trouble.CLOSING:
            self._tell(outcome)

    def _tell(self, outcome: Outcome) -> None:
        """Say what stands in the way, and the next step."""
        trouble = outcome.trouble or Trouble.FILES
        buttons = [(self.tr("Open the guide"), self.open_guide)]
        if trouble not in (
            Trouble.OLD_WINDOWS,
            Trouble.OTHER_PROCESSOR,
            Trouble.NOT_PUBLISHED,
        ):
            buttons.insert(0, (self.tr("Try again"), self.begin))
        self._say(self._why(trouble).format(size_text(outcome.missing)), buttons)

    def _why(self, trouble: Trouble) -> str:
        return {
            Trouble.BUSY: self.tr(
                "Another window of Omphys is installing or updating. Try again when it ends."
            ),
            Trouble.UPDATING: self.tr(
                "An update of Omphys has not ended. Close Omphys, open it again to end the "
                "update, and then install the engine."
            ),
            Trouble.OLD_WINDOWS: self.tr(
                "This Windows is too old for the engine, which needs Windows 11, or Windows 10 "
                "version 2004 or later. Update Windows, in Settings, Windows Update, and then "
                "install the engine."
            ),
            Trouble.OTHER_PROCESSOR: self.tr(
                "The engine needs a 64-bit Intel or AMD processor, and this computer has another "
                "kind. Here you can build and check models, but not run them."
            ),
            Trouble.VIRTUALIZATION_OFF: self.tr(
                "Virtualization is turned off in this computer. It is a function of the "
                "processor that the engine needs. It is turned on outside Windows, in the setup "
                "of the computer (BIOS or UEFI): the guide shows how. If the computer is of a "
                "company or a school, ask its technical support."
            ),
            Trouble.NOT_PUBLISHED: self.tr(
                "This is a development version of Omphys, and its engine is not published. The "
                "guide shows other ways to have an engine."
            ),
            Trouble.NO_LIST: self.tr(
                "The list of files of Omphys did not come. Check the connection to the internet "
                "and try again."
            ),
            Trouble.WRONG_LIST: self.tr(
                "The list of files that came is not signed by Omphys for this version, so "
                "nothing was downloaded. If it happens again, report it."
            ),
            Trouble.NO_SPACE: self.tr("There is not enough room on the disk: free {0} more."),
            Trouble.NO_WSL: self.tr(
                "Windows did not install WSL, the part of Windows that the engine runs in. Try "
                "again and choose Yes when Windows asks. If it asks for a password that you do "
                "not have, call who takes care of the computer."
            ),
            Trouble.DOWNLOAD: self.tr(
                "The download failed. Check the connection to the internet and try again."
            ),
            Trouble.WRONG_FILE: self.tr(
                "The downloaded file is not the published one, and was not used. If it happens "
                "again, report it."
            ),
            Trouble.NOT_INSTALLED: self.tr(
                "Windows could not install the engine. Restart the computer and try again: what "
                "was downloaded is kept. If it goes on, the guide shows what to check."
            ),
            Trouble.DOES_NOT_WORK: self.tr(
                "The engine was installed but did not solve a test model, so it was removed. "
                "Restart the computer and try again."
            ),
            Trouble.FILES: self.tr("A file could not be read or written."),
        }[trouble]

    def open_guide(self) -> None:
        """Open the page of the site about the engine on Windows."""
        QDesktopServices.openUrl(QUrl(guide.SITE + guide.ENGINE))

    def _say(
        self, text: str, buttons: list[tuple[str, Callable[[], None]]], close: str = ""
    ) -> None:
        self._offering = False
        self._bar.say(text, buttons=buttons, closed=self._others, close=close)

    def _others(self) -> None:
        """Give the turn to what else has something to say at the start."""
        self._offering = False
        then, self._then = self._then, lambda: None
        then()
