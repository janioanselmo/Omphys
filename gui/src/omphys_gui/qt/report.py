"""The report of a run in one click: the button's work, from where to save to opening it."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QWidget

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.language import tr
from omphys_gui.model.report import (
    ReportJob,
    ReportOutcome,
    no_drawing,
    not_drawn,
    proposed_name,
    write_report,
)
from omphys_gui.model.units import system
from omphys_gui.qt.following import JobRow

if TYPE_CHECKING:
    from omphys_gui.view3d.results_widget import ResultsView


class ReportRow(JobRow):
    """The line that follows a report being written."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, tr("State of the report"), tr("Progress of the report"))

    def start(self, job: ReportJob) -> None:
        """Start to write a report (one at a time)."""
        target = Path(job.target)
        self.follow(
            self.tr("Making the report..."),
            lambda progress, cancellation: write_report(job, progress, cancellation),
            lambda why: ReportOutcome(target, problem=why),
        )

    def state(self, phase: str, done: int, of: int) -> str:
        """Return what is said while it is written."""
        if phase == "views":
            return self.tr("Drawing the views: {0} of {1}").format(done + 1, of)
        texts = {
            "model": self.tr("Reading the model and its results..."),
            "geometry": self.tr("Drawing the geometry..."),
        }
        return texts.get(phase, self.tr("Writing the report..."))

    def ending(self, outcome: ReportOutcome) -> str:
        """Return what is said when it ended."""
        if outcome.ok:
            return " ".join((self.tr("Saved {0}.").format(outcome.target), *outcome.notes))
        if outcome.cancelled:
            return self.tr("Cancelled: nothing was written.")
        return self.tr("Not saved: {0}").format(outcome.problem)


class ReportMaker(QObject):
    """Writes the report of the results shown, when their button is pressed.

    Parameters
    ----------
    view : ResultsView
        The results.
    document : callable
        Returns the model open.
    open_file : callable, optional
        Opens the report once it is written, with the program that the system has for it.
    log : callable, optional
        Takes a line for the log of the window: why a report has no pictures, or was not written.
    """

    def __init__(
        self,
        view: ResultsView,
        document: Callable[[], ModelDocument],
        open_file: Callable[[Path], bool] | None = None,
        log: Callable[[str], None] = lambda _line: None,
    ) -> None:
        super().__init__(view)
        self.view = view
        self._document = document
        self.open_file = open_file or _open_file
        self._log = log
        view.report_requested.connect(self.make)
        view.report_row.finished.connect(self._written)

    def make(self) -> None:
        """Ask where to save, and write the report."""
        if self.view.results is None or self.view.report_row.busy:
            return
        target = self.ask_target()
        if target is not None:
            self.view.report_row.start(self.job(target))
            self.view.report_button.setEnabled(False)  # until it ends

    def job(self, target: Path) -> ReportJob:
        """Return what to report: the results shown, with the views of the model open."""
        from omphys_gui.view3d.results_views import captured

        assert self.view.results is not None
        document = self._document()
        drawing = self.view.canvas.graphics
        return ReportJob(
            results=str(self.view.results.folder.resolve()),
            target=str(target),
            text=document.text,
            folder=str(document.base_folder.resolve()),
            shown=captured(self.view),
            no_pictures="" if drawing is None or drawing.ok else no_drawing(),
            units=self.view.units.chosen,
            system=system().value,
        )

    def ask_target(self) -> Path | None:
        """Ask for the file (a dialog; tests replace it)."""
        results = self.view.results
        assert results is not None
        document = self._document()
        folder = document.path.parent if document.path is not None else results.folder
        name, _ = QFileDialog.getSaveFileName(
            self.view,
            self.tr("Save the report"),
            str(folder / proposed_name(results)),
            self.tr("Web page (*.html)"),
        )
        path = Path(name)
        if name and path.suffix.lower() not in (".html", ".htm"):
            path = path.with_name(f"{path.name}.html")
        return path if name else None

    def _written(self, outcome: ReportOutcome) -> None:
        lines, drawing = list(outcome.log), self.view.canvas.graphics
        if drawing is not None and not drawing.ok and not outcome.cancelled:
            lines.insert(0, not_drawn(drawing.reason))  # known before: the job was not asked
        for line in lines:
            self._log(self.tr("Report: {0}").format(line))
        if outcome.ok and not self.open_file(outcome.target):
            text = self.view.report_row.label.text()
            self.view.report_row.label.setText(
                f"{text} {self.tr('No program opened it: open it from its folder.')}"
            )


def _open_file(path: Path) -> bool:
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
