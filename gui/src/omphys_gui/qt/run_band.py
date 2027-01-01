"""The line over the results that says what changed since the run before, and shows both."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtWidgets import QWidget

from omphys_gui.model.language import tr
from omphys_gui.model.results import ResultsError, RunResults, open_results
from omphys_gui.model.run_changes import Changes, changes_between
from omphys_gui.model.run_folders import RunFolders
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.titles import in_words
from omphys_gui.qt.ready_bar import OfferBar
from omphys_gui.qt.workers import LatestTask
from omphys_gui.view3d.compare import comparable, twin
from omphys_gui.view3d.results_widget import ResultsView


@dataclass(frozen=True, slots=True)
class Before:
    """What is known of the run before the one shown.

    Parameters
    ----------
    changes : Changes
        What changed in the model.
    results : RunResults or None
        Its results, where they can be seen beside those of now.
    why : str, optional
        Why they cannot.
    lost : tuple of str, optional
        The fields that only it has.
    """

    changes: Changes
    results: RunResults | None
    why: str = ""
    lost: tuple[str, ...] = ()


def look_before(
    results: RunResults, folders: RunFolders, index: SchemaIndex | None
) -> Before | None:
    """Return what is known of the run before some results; ``None`` if none was kept."""
    folder = folders.before(results.folder)
    if folder is None:
        return None
    changes = changes_between(folder, results.folder, index)
    try:
        previous = open_results(folder)
    except ResultsError as error:
        return Before(changes, None, tr("The previous run cannot be shown: {0}").format(error))
    why = _why_not(results, previous)
    titles = index.type_title if index is not None else None
    lost = [f for f in previous.fields if results.fields and twin(f, results) is None]
    names = tuple(previous.label(field, titles) for field in lost)
    return Before(changes, None if why else previous, why, names)


def _why_not(now: RunResults, previous: RunResults) -> str:
    """Return why two runs cannot be seen side by side, or ``""``."""
    if not previous.fields:
        why = " ".join(previous.notes) or tr("it has no fields.")
        return tr("The previous run cannot be shown: {0}").format(why)
    if now.space and previous.space and now.space != previous.space:
        return tr("They cannot be seen side by side: that one is {0} and this one is {1}.").format(
            in_words(previous.space), in_words(now.space)
        )
    if comparable(now, previous):
        return ""
    if now.fields and all(field.modes for field in now.fields):
        return tr("Mode shapes are not seen side by side: they have any scale.")
    return tr("They cannot be seen side by side: they have no field in common.")


class RunBand(OfferBar):
    """What changed since the run before, with a button to see both and to see only the latest.

    Parameters
    ----------
    view : ResultsView
        Where the results are.
    folders : callable
        Gives the folders of the runs of a model, from the folder of its file and its name.
    parent : QWidget
        The owner.
    """

    def __init__(
        self, view: ResultsView, folders: Callable[[Path, str], RunFolders], parent: QWidget
    ) -> None:
        super().__init__(tr("Changes since the previous run"), "", "", "results", parent)
        self._view, self._folders = view, folders
        self.before: Before | None = None
        """What is known of the run before; ``None`` where there is none."""
        self.looking = False
        """Whether the run before is being looked for."""
        self._again = False
        self._instead = ""
        self._here = False
        self._task = LatestTask("omphys-before", self)
        self._task.finished.connect(self._found)
        self.requested.connect(self._use)
        view.comparison.changed.connect(lambda _on: self._write())

    def follow(self, index: SchemaIndex | None, *, again: bool = False, instead: str = "") -> None:
        """Look for the run before the results that the view shows now.

        Parameters
        ----------
        index : SchemaIndex or None
            The schema, for the words.
        again : bool, optional
            Whether both runs were seen together: the new two are then too.
        instead : str, optional
            What to say where none was kept.
        """
        self.forget()
        results = self._view.results
        self._instead = instead
        if results is None:
            return
        self._again = again
        base = results.folder.absolute().parent.parent
        folders = self._folders(base, results.model)
        if results.folder.absolute().parent == folders.results:
            self.looking = True
            self._task.request(lambda: look_before(results, folders, index))
        self._write()

    def forget(self) -> None:
        """Say nothing: other results are shown, or none."""
        self._task.drop()
        self.looking = False
        self.before, self._again, self._instead = None, False, ""
        self._write()

    def say_instead(self, text: str) -> None:
        """Say something in the place of what changed, until other results are shown."""
        self._instead = text
        self._write()

    def show_here(self, here: bool) -> None:
        """Show it only where the results are seen."""
        self._here = here
        self._write()

    def shutdown(self) -> None:
        """Stop looking (when the main window closes)."""
        self._task.shutdown()

    def _found(self, number: int, answer: object) -> None:
        if number != self._task.number:
            return
        self.looking = False
        if not isinstance(answer, Before):
            return  # a run whose files cannot be read has no line: its own results say why
        self.before = answer
        if self._again and answer.results is not None:
            self._view.comparison.enter(answer.results, answer.changes.heads)
        self._again = False
        self._write()

    def _use(self) -> None:
        comparison = self._view.comparison
        if comparison.on:
            comparison.leave()
        elif self.before is not None and self.before.results is not None:
            comparison.enter(self.before.results, self.before.changes.heads)

    def _write(self) -> None:
        before, on = self.before, self._view.comparison.on
        text, tip = self._instead, ""
        if before is not None:
            tips = [before.changes.tip]
            if before.lost:
                tips.append(tr("Only the previous run has: {0}.").format(", ".join(before.lost)))
            tip = "\n".join(filter(None, tips))
            text = text or f"{before.changes.sentence} {before.why}".rstrip()
        self.message.setToolTip(tip)
        self.message.setAccessibleDescription(tip)
        if on:
            self.offer(tr("See only the latest"), tr("See only the run of now (Esc)"))
        else:
            self.offer(tr("See side by side"), tr("See the previous run beside the one of now"))
        self.button.setVisible(on or (before is not None and before.results is not None))
        self.say(text if self._here and self._view.results is not None else "")
