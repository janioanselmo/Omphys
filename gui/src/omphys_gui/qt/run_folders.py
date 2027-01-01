"""Give each run its folder, and the latest its place, without holding the window (ADR 0088)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from omphys_gui.model.run_folders import NotKept, RunFolders, Running
from omphys_gui.qt import recovery

ENDING_S = 10.0
"""How long the end of the window waits for the folders."""


class RunKeeper(QObject):
    """The folder of the run of a window, from its start to its place.

    The names change in a thread: another program may hold a file for some seconds, and the run
    before the latest may have thousands of them to remove.

    Signals
    -------
    placed(object)
        The folder where the run that ended is now, in the GUI thread.
    recovered()
        What an earlier window left half done was ended.
    """

    placed = Signal(object)
    recovered = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._folders: RunFolders | None = None
        self._run: Running | None = None
        self._work: list[threading.Thread] = []
        self.not_kept: NotKept | None = None
        """Why the latest run went straight to the folder of the one before it, if it did."""

    @staticmethod
    def folders(base: Path, model: str) -> RunFolders:
        """Return the folders of the runs of a model in a folder."""
        return RunFolders(base, model, recovery.copies_folder().with_name("runs"))

    def begin(self, base: Path, model: str, text: str) -> str | None:
        """Make the folder of a new run; return it from that of the model, for the engine.

        ``None``: the run goes to the folder of the engine's own choice, over the latest.
        """
        self._folders = self.folders(base, model)
        begun = self._folders.begin(text)
        self._run = begun if isinstance(begun, Running) else None
        self.not_kept = begun if isinstance(begun, NotKept) else None
        if self._folders.left_over():  # the one that went to make room
            self._in_a_thread(self._folders.recover)
        if self._run is None:
            return None
        return self._run.folder.relative_to(base.absolute()).as_posix()

    def end(self, *, well: bool) -> bool:
        """End with the folder of the run; return whether ``placed`` follows.

        It does for a run that ended well and wrote its results there.
        """
        folders, run, self._run = self._folders, self._run, None
        if folders is None or run is None:
            return False
        if not well or not (run.folder / "manifest.json").is_file():
            self._in_a_thread(lambda: folders.discard(run))
            return False

        def work() -> None:
            # Whatever goes wrong, the window is told: it waits for this to end the run.
            folder = run.folder
            try:
                folder = folders.finish(run)
            finally:
                self.placed.emit(folder if folder.exists() else folders.now)

        self._in_a_thread(work)
        return True

    def in_its_place(self, folder: Path) -> bool:
        """Whether a run that ended is where the latest one goes."""
        return self._folders is not None and folder == self._folders.now

    def recover(self, base: Path, model: str) -> None:
        """End what an earlier window left half done with the runs of a model, if anything."""
        folders = self.folders(base, model)

        def work() -> None:
            if folders.recover():
                self.recovered.emit()

        if folders.left_over():
            self._in_a_thread(work)

    def shutdown(self) -> None:
        """End with the window: a run that was stopped leaves nothing."""
        self.end(well=False)
        for thread in self._work:
            thread.join(ENDING_S)

    def _in_a_thread(self, work: Callable[[], object]) -> None:
        self._work = [thread for thread in self._work if thread.is_alive()]
        thread = threading.Thread(target=work, name="omphys-gui-runs", daemon=True)
        self._work.append(thread)
        thread.start()
