"""Offer to remove the earlier versions of Omphys that are still installed (ADR 0074 §5).

What to look for and how to remove it are in :mod:`omphys_gui.update.old_versions`; here are the
question, always asked, and the answer.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from threading import Event

from PySide6.QtCore import QCoreApplication, QSettings, QStandardPaths, Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from omphys_gui import __version__
from omphys_gui.model.language import tr
from omphys_gui.model.run import EngineSettings
from omphys_gui.qt.workers import LatestTask
from omphys_gui.update import old_versions as old
from omphys_gui.update.old_versions import Engine, Interface, Kept, Removal
from omphys_gui.update.versions import is_before_release
from omphys_runner import engine_file

AVAILABLE = sys.platform == "win32"
"""Whether versions stay side by side here, and this program knows how to remove them."""

KEPT_KEY = "update/kept_versions"
"""Key of the versions the user chose to keep: they are not offered again at the start."""

Part = Engine | Interface


@dataclass(frozen=True, slots=True)
class Actions:
    """What the dialog does outside the window; the tests give others."""

    find: Callable[..., tuple[Part, ...]]
    """Look for older versions; ``without`` has the keys of those to leave alone."""
    remove: Callable[[Part], Removal]


def actions(settings: EngineSettings) -> Actions:
    """Return the real ones, for this user and with the engine that the window uses.

    When the program closes they stop: a copy going on is deleted and its version stays; an
    uninstaller that began ends by itself.
    """
    stop = Event()
    program = QCoreApplication.instance()
    if program is not None:
        program.aboutToQuit.connect(stop.set)
    documents = Path(
        QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    )
    return Actions(partial(_find, settings, stop), partial(_remove, documents, stop))


def _find(
    settings: EngineSettings, stop: Event, without: frozenset[str] = frozenset()
) -> tuple[Part, ...]:
    try:
        engine = engine_file.read()
    except engine_file.EngineFileError:
        engine = None
    current, version = (engine.wsl_distribution, engine.version) if engine else ("", "")
    set_by_hand = [] if settings.use_engine_file else [settings.wsl_distribution]
    interfaces = tuple(
        part
        for part in old.old_interfaces(old.interfaces(), __version__, Path(sys.prefix))
        if _key(part) not in without
    )
    wsl = partial(old.run_wsl, stop=stop)
    leave = [*set_by_hand, *without]
    try:
        engines = old.old_engines(wsl, old.record_folder(), current, version, leave)
    except OSError:  # WSL does not answer: the interfaces can go all the same
        if not interfaces:
            raise
        engines = ()
    return (*interfaces, *engines)


def _remove(documents: Path, stop: Event, part: Part) -> Removal:
    if isinstance(part, Engine):
        wsl = partial(old.run_wsl, stop=stop)
        return old.remove_engine(wsl, part, documents, old.record_folder())
    return old.remove_interface(part, documents, stop=stop)


def show(parent: QWidget, settings: EngineSettings) -> OldVersionsDialog:
    """Open the dialog, which then looks for older versions."""
    dialog = OldVersionsDialog(actions(settings), parent)
    dialog.show()
    dialog.look()
    return dialog


def offer_at_start(
    parent: QWidget,
    settings: EngineSettings,
    found_by: Actions | None = None,
    then: Callable[[], None] = lambda: None,
) -> None:
    """Open the dialog if the installed program finds older versions not yet offered.

    The search runs apart from the window, says nothing if there are none, and does not start the
    WSL distribution of an engine that the user chose to keep. The dialog does not hold the
    window, which can be used, and closed, before it is answered.

    ``then`` is called once: when there is nothing to offer, or when the dialog closes. What else
    has something to say at the start waits for it, so that two messages never come together.

    A candidate offers nothing: who tries it goes on needing the final version that is beside
    it. The menu *Help* still looks for all.
    """
    if is_before_release(__version__):
        then()
        return
    if found_by is None:
        if not AVAILABLE or not (Path(sys.prefix) / old.UNINSTALLER).is_file():
            then()
            return
        found_by = actions(settings)
    task = LatestTask("omphys-old-versions", parent)

    def found(_number: int, parts: object) -> None:
        task.shutdown()
        if not isinstance(parts, tuple) or not parts:
            then()
            return
        dialog = OldVersionsDialog(found_by, parent)
        dialog.list_parts(parts)
        dialog.finished.connect(lambda _result: then())
        dialog.show()

    task.finished.connect(found)
    task.request(partial(found_by.find, without=frozenset(_kept())))


def _key(part: Part) -> str:
    return part.distribution if isinstance(part, Engine) else str(part.folder)


def _kept() -> set[str]:
    return set(str(QSettings().value(KEPT_KEY, "")).split("\n")) - {""}


def keep(parts: Iterable[Part]) -> None:
    """Do not offer these versions by themselves again; the menu *Help* still does."""
    kept = _kept() | {_key(part) for part in parts}
    QSettings().setValue(KEPT_KEY, "\n".join(sorted(kept)))


class OldVersionsDialog(QDialog):
    """The older versions found, each with a box to tick; removes the ticked ones."""

    def __init__(self, does: Actions, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(self.tr("Older versions"))
        self.resize(560, 320)
        self._does = does
        self._parts: tuple[Part, ...] = ()
        self._waiting: list[Part] = []
        self._results: list[Removal] = []
        self._working = False
        self._task = LatestTask("omphys-old-versions", self)
        self._task.finished.connect(self._done)
        self.text = QLabel(self)
        self.text.setWordWrap(True)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.list = QListWidget(self)
        self.list.setAccessibleName(self.tr("Older versions"))
        buttons = QDialogButtonBox(self)
        self.remove_button = buttons.addButton(
            self.tr("&Remove"), QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.close_button = buttons.addButton(
            self.tr("&Not now"), QDialogButtonBox.ButtonRole.RejectRole
        )
        buttons.accepted.connect(self.remove_ticked)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.text)
        layout.addWidget(self.list, 1)
        layout.addWidget(buttons)
        self.list_parts(())

    def look(self) -> None:
        """Look for older versions."""
        self._work(self.tr("Looking for older versions..."))
        self._task.request(self._does.find)

    def list_parts(self, parts: tuple[Part, ...]) -> None:
        """Show the versions found, all ticked, and the question."""
        self._parts = parts
        self.list.clear()
        for part in parts:
            item = QListWidgetItem(name_text(part), self.list)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
        self._rest(
            self.tr(
                "These older versions are still installed. Remove the ticked ones? Files of yours "
                "inside them are first copied to the folder Omphys, in Documents. The version in "
                "use stays."
            )
            if parts
            else self.tr("No older version was found.")
        )
        self.remove_button.setEnabled(bool(parts))

    def remove_ticked(self) -> None:
        """Remove the ticked versions, one after another."""
        self._waiting = [
            part
            for row, part in enumerate(self._parts)
            if self.list.item(row).checkState() == Qt.CheckState.Checked
        ]
        self._results = []
        self._next()

    def reject(self) -> None:
        """Close, unless something is being removed; what stays is not offered again by itself."""
        if self._working and self._parts:
            return
        if self._parts and not self._results:
            keep(self._parts)
        self._task.shutdown()
        super().reject()

    def _next(self) -> None:
        if self._waiting:
            part = self._waiting.pop(0)
            self._work(
                self.tr("Removing {0}. This may take some minutes...").format(name_text(part))
            )
            self._task.request(partial(self._does.remove, part))
        elif self._results:
            self.list.clear()
            self.list.addItems([outcome_text(result) for result in self._results])
            self.list.setWordWrap(True)
            self._rest(
                self.tr("Some versions were kept. You can try again from the Help menu.")
                if any(result.kept for result in self._results)
                else self.tr("Done.")
            )
            self.close_button.setText(self.tr("&Close"))

    def _done(self, number: int, answer: object) -> None:
        if number != self._task.number:
            return
        if isinstance(answer, Removal):
            self._results.append(answer)
            self._next()
        elif isinstance(answer, tuple):
            self.list_parts(answer)
        else:
            self._waiting.clear()
            self._rest(self.tr("It did not work: {0}").format(answer))

    def _work(self, text: str) -> None:
        self._working = True
        self.text.setText(text)
        self.list.setEnabled(False)
        self.remove_button.setEnabled(False)
        self.close_button.setEnabled(not self._parts)

    def _rest(self, text: str) -> None:
        self._working = False
        self.text.setText(text)
        self.list.setEnabled(True)
        self.remove_button.setEnabled(False)
        self.close_button.setEnabled(True)


def name_text(part: Part) -> str:
    """Return the name of a version for the user."""
    if isinstance(part, Engine):
        text = tr("Engine {0} (WSL distribution {1})")
        return text.format(part.version, part.distribution)
    return tr("Interface {0} ({1})").format(part.version, part.folder)


def outcome_text(result: Removal) -> str:
    """Say what came of a removal, and where the files of the user are."""
    said = {
        None: tr("removed"),
        Kept.IN_USE: tr("kept, because it is in use: close it first"),
        Kept.CANNOT_LOOK: tr("kept, because it was not possible to look for your files"),
        Kept.COPY_FAILED: tr("kept, because your files could not be copied"),
        Kept.NOT_REMOVED: tr("kept, because Windows did not remove it"),
        Kept.STALLED: tr("not removed yet, because its uninstaller stopped"),
    }[result.kept]
    text = f"{name_text(result.part)}: {said}"
    if result.kept is not None and result.detail:
        text += f" ({result.detail})"
    if result.copies is not None:
        text += ". " + tr("Your files were copied to {0}").format(result.copies)
    return text
