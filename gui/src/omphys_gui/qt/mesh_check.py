"""The button that checks the mesh: it runs the model on a finer one and says what changed.

What it compares, and the words, are in :mod:`omphys_gui.model.mesh_check` (ADR 0078).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction, QCloseEvent, QKeyEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.mesh_check import (
    COPY_NAME,
    CannotCheckError,
    Comparison,
    Cost,
    OtherMesh,
    Size,
    clear,
    compare,
    cost,
    finer_enough,
    keep,
    lasting,
    made_by_a_check,
    model_folder,
    model_name,
    other_mesh,
    percent,
    prepare,
    read_run,
    results_folder,
    values,
    verdict,
    written,
)
from omphys_gui.model.messages import in_language
from omphys_gui.model.results import ResultsError, RunResults
from omphys_gui.model.run import computer_memory
from omphys_gui.model.units import unit_sign, with_carets
from omphys_gui.qt.icon import icon
from omphys_gui.qt.numbers import counted
from omphys_gui.qt.run import RunWorker
from omphys_runner import OutputLine, RunOutcome, RunProgress, progress_arguments
from omphys_runner.progress import MeshEnd, MeshStart, ProgressEvent

if TYPE_CHECKING:
    from omphys_gui.qt.main_window import MainWindow

ENDING_S = 10.0
"""How long the window waits for the engine to stop when it closes, to remove its files."""


class MeshCheckDialog(QDialog):
    """One screen: what the check takes, then how far it is, then what changed.

    Signals
    -------
    start_requested()
        Run the model on the other mesh.
    cancel_requested()
        Stop that run.
    open_requested()
        Show the results of the second mesh.
    again_requested()
        Check the second mesh against a finer one still.
    """

    start_requested = Signal()
    cancel_requested = Signal()
    open_requested = Signal()
    again_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Check the mesh"))
        self.busy = False
        self.title = QLabel(self)
        font = self.title.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.2)
        self.title.setFont(font)
        self.text = QLabel(self)
        for label in (self.title, self.text):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.table = QTableWidget(0, 4, self)
        self.table.setAccessibleName(self.tr("Numbers on the two meshes"))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.setTabKeyNavigation(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.bar = QProgressBar(self)
        self.bar.setAccessibleName(self.tr("Progress of the check"))
        self.start_button = QPushButton(self.tr("&Start"), self)
        self.start_button.clicked.connect(lambda _on=False: self.start_requested.emit())
        self.again_button = QPushButton(self.tr("Check &again, finer"), self)
        self.again_button.setToolTip(
            self.tr("Compare the second mesh with a finer one still, to see the change fall")
        )
        self.again_button.clicked.connect(lambda _on=False: self.again_requested.emit())
        self.open_button = QPushButton(self.tr("&Open the results of the second mesh"), self)
        self.open_button.clicked.connect(lambda _on=False: self.open_requested.emit())
        self.close_button = QPushButton(self)
        self.close_button.clicked.connect(lambda _on=False: self.close())
        for button in (self.again_button, self.open_button, self.close_button):
            button.setAutoDefault(False)
        self.start_button.setDefault(True)
        buttons = QDialogButtonBox(self)
        for button in (self.again_button, self.open_button, self.start_button):
            buttons.addButton(button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.close_button, QDialogButtonBox.ButtonRole.RejectRole)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(self.title)
        layout.addWidget(self.text)
        layout.addWidget(self.bar)
        layout.addWidget(self.table, 1)
        layout.addStretch(0)
        layout.addWidget(buttons)

    def _show(self, title: str, text: str, *, bar: bool = False, start: bool = False) -> None:
        self.busy = bar
        self.title.setText(title)
        self.text.setText(text)
        self.bar.setVisible(bar)
        self.table.hide()
        self.start_button.setVisible(start)
        self.start_button.setEnabled(start)
        self.again_button.hide()
        self.open_button.hide()
        self.close_button.setEnabled(True)
        self.close_button.setText(self.tr("Cancel") if bar or start else self.tr("Close"))
        self.setMinimumWidth(560)
        self.adjustSize()

    def ask(self, other: OtherMesh, before: int, takes: Cost, computer: float | None) -> None:
        """Say what the check does and takes, before it starts."""
        lines = [
            self.tr(
                "The model runs again on a finer mesh, and you see how much each number changes."
            )
            if other.finer
            else self.tr(
                "Your mesh is at the finest level already. The model runs again one level "
                "below, and you see how much each number changes."
            ),
            self.tr("About {0} cells, in place of {1}.").format(
                counted(takes.cells), counted(before)
            ),
        ]
        if takes.seconds is not None:
            low, high = map(lasting, takes.seconds)
            lines.append(
                self.tr("Time: {0}.").format(low)
                if low == high
                else self.tr("Time: from {0} to {1}.").format(low, high)
            )
        if takes.memory is not None:
            lines.append(self.tr("Memory: up to about {0} GB.").format(f"{takes.memory:.2g}"))
            if computer is not None and takes.memory > computer / 2:
                lines.append(
                    self.tr(
                        "\N{WARNING SIGN} This computer has {0} GB, and the engine may not get "
                        "that much: the run may stop, or make the computer slow."
                    ).format(f"{computer:.0f}")
                )
        lines.append(self.tr("Your model and its results stay as they are."))
        self._show(self.tr("Does the mesh change the result?"), "\n".join(lines), start=True)
        self.start_button.setFocus()

    def cannot(self, why: str) -> None:
        """Say why there is no check, or why it ended without an answer."""
        self._show(self.tr("The mesh was not checked"), why)

    def running(self, text: str, fraction: float | None = None) -> None:
        """Say how far the run is."""
        if not self.busy:
            self._show(self.tr("Checking the mesh..."), text, bar=True)
        self.text.setText(text)
        self.bar.setRange(0, 0 if fraction is None else 1000)
        if fraction is not None:
            self.bar.setValue(round(fraction * 1000))

    def show_comparison(
        self, comparison: Comparison, *, again: bool, chained: bool = False
    ) -> None:
        """Say what changed, and list the numbers; ``chained`` after a check of a check."""
        title, notes = verdict(comparison)
        self._show(title, "\n".join(notes))
        self.open_button.show()
        if not (comparison.same and comparison.meshes_differ and comparison.rows):
            return
        self.again_button.setVisible(again)
        second = self.tr("Finer mesh") if comparison.finer else self.tr("Coarser mesh")
        first = self.tr("Mesh before") if chained else self.tr("Your mesh")
        cells = self.tr("{0}\n{1} cells")
        self.table.setHorizontalHeaderLabels(
            [
                self.tr("Number"),
                cells.format(first, counted(comparison.before)),
                cells.format(second, counted(comparison.after)),
                self.tr("Change"),
            ]
        )
        self.table.setRowCount(len(comparison.rows))
        for place, row in enumerate(comparison.rows):
            before, after = values(row)
            unit = f" {unit_sign(row.unit)}" if row.unit else ""
            change = self.tr("almost zero") if row.zero else percent(row.change)
            if row.zero and row.size is not Size.LITTLE:
                change = self.tr("{0} of the largest").format(percent(row.change))
            for column, text in enumerate((row.what, before + unit, after + unit, change)):
                item = QTableWidgetItem(text)
                if column:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                if row.size is Size.MUCH:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.table.setItem(place, column, item)
        self.table.show()
        rows = min(len(comparison.rows), 8)
        self.table.setMinimumHeight(
            self.table.horizontalHeader().sizeHint().height()
            + rows * self.table.verticalHeader().defaultSectionSize()
            + 4
        )
        self.setMinimumWidth(700)
        self.adjustSize()
        self.close_button.setFocus()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt's name)
        """Do not lose a long run to the Esc key."""
        if self.busy and event.key() == Qt.Key.Key_Escape:
            event.ignore()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt's name)
        """Cancel the run going on; the window stays to say so."""
        if self.busy:
            event.ignore()
            self.close_button.setEnabled(False)
            self.cancel_requested.emit()
            return
        super().closeEvent(event)


class MeshCheck(QObject):
    """Runs the model of the results shown on another mesh, and compares.

    Parameters
    ----------
    window : MainWindow
        The window, for its results, its engine and its log.
    """

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self._window = window
        self.dialog = MeshCheckDialog(window)
        self.dialog.start_requested.connect(self.start)
        self.dialog.cancel_requested.connect(self.cancel)
        self.dialog.open_requested.connect(self._open)
        self.dialog.again_requested.connect(self._again)
        self.action = QAction(icon("mesh"), self.tr("Check the &mesh..."), self)
        self.action.setToolTip(
            self.tr("Run the model again on a finer mesh, and see how much the numbers change")
        )
        self.action.triggered.connect(lambda _on=False: self.ask())
        window.results_view.check_requested.connect(self.ask)
        self._worker = RunWorker(self)
        self._worker.item.connect(self._item)
        self._worker.finished.connect(self._finished)
        self._worker.failed.connect(self._failed)
        self._active = False
        self._first: RunResults | None = None
        self._other: OtherMesh | None = None
        self._folder = self._output = Path()
        self._copy: Path | None = None
        self._progress = RunProgress()
        self._cells = 0
        self._same_mesh = False
        self.comparison: Comparison | None = None
        """The latest one."""

    @property
    def busy(self) -> bool:
        """Whether the second run is going on."""
        return self._active

    def add_to_menu(self, menu: QMenu) -> None:
        """Offer the check in a menu; turned off while there are no results."""
        menu.addAction(self.action)
        menu.aboutToShow.connect(self._enable)

    def _enable(self) -> None:
        window = self._window
        self.action.setEnabled(window.results_view.results is not None and not window.running)

    def ask(self) -> None:
        """Say what a check of the results shown takes, and offer to start it."""
        results = self._window.results_view.results
        if self.busy:
            self._raise()
            return
        if results is None:
            return
        self.comparison = None
        if self._window.running:
            self.dialog.cannot(self.tr("The model is running: wait for it to end."))
        else:
            try:
                self._other = other_mesh(results.manifest)
                self._folder = model_folder(results, self._window.document.path)
                self._first = results
                cells = int(results.manifest["mesh"]["cells"])
                takes = cost(results.manifest, self._other.dimension, self._other.ratio)
                self.dialog.ask(self._other, cells, takes, computer_memory())
            except CannotCheckError as error:
                self.dialog.cannot(str(error))
        self._raise()

    def _raise(self) -> None:
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def start(self) -> None:
        """Run the model on the other mesh, in a folder of its own."""
        window, first, other = self._window, self._first, self._other
        if first is None or other is None or window.running or not window.engine_setup.require():
            return
        near = first.folder.resolve()
        if not near.is_relative_to(self._folder):  # moved: the engine may see only the model's
            near = self._folder / "results" / near.name
        copy = self._folder / COPY_NAME.format(uuid4().hex[:8])
        try:
            self._output = results_folder(near)
            prepare(self._output, model_name(first))
            self._copy = copy
            copy.write_text(written(other.content), encoding="utf-8")
            command = self._worker.start(
                window.engine_in_use(),
                progress_arguments(
                    "run", copy.name, self._output.relative_to(self._folder).as_posix()
                ),
                str(self._folder),
                processes=window.engine_settings.processes,
                popen=window.run_popen,
            )
        except (OSError, ValueError) as error:
            self._clean()
            self.dialog.cannot(self.tr("Cannot start: {0}").format(error))
            return
        self._progress, self._cells, self._same_mesh = RunProgress(), 0, False
        self._set_active(on=True)
        window.log.write("$ " + " ".join(command))
        self.dialog.running(self.tr("Starting the engine..."))

    def cancel(self) -> None:
        """Stop the second run; nothing of it stays."""
        if self.busy:
            self._worker.cancel()

    def shutdown(self) -> None:
        """End with the window, and leave no file behind."""
        if self.busy:
            self._worker.cancel()
            self._worker.wait(ENDING_S)
            self._active = False
            self._clean()
        self.dialog.busy = False
        self.dialog.close()

    def _set_active(self, *, on: bool) -> None:
        self._active = on
        self._window.run_allowed(allowed=not on)

    def _remove_copy(self) -> None:
        if self._copy is not None:
            try:
                self._copy.unlink(missing_ok=True)
                self._copy = None
            except OSError:
                return  # still read by the engine: again at the end

    def _clean(self) -> None:
        """Remove the copy of the model and what the second run wrote."""
        self._remove_copy()
        try:
            clear(self._output)
        except OSError as error:
            self._window.log.write(
                self.tr("Check of the mesh: cannot remove {0}: {1}").format(self._output, error)
            )

    def _item(self, item: object) -> None:
        if isinstance(item, OutputLine):
            if item.text.strip():
                self._window.log.write(item.text)
            return
        if not isinstance(item, ProgressEvent) or not self.busy:
            return
        self._progress.update(item)
        if isinstance(item, MeshStart):
            self.dialog.running(self.tr("Making the mesh..."))
        elif isinstance(item, MeshEnd):
            self._cells = item.cells
            self._remove_copy()  # read already
            self._look_at_the_mesh(item.cells)
        if self._cells and not self._same_mesh:
            text = self.tr("Solving on {0} cells...").format(counted(self._cells))
            fraction = self._progress.fraction
            self.dialog.running(text, fraction if fraction > 0 else None)

    def _look_at_the_mesh(self, cells: int) -> None:
        """Stop before a long run that could say nothing: the mesh is almost the same."""
        other, first = self._other, self._first
        assert other is not None
        assert first is not None
        before = int(first.manifest["mesh"]["cells"])
        if other.adaptive or finer_enough(before, cells, other.dimension, finer=other.finer):
            return
        self._same_mesh = True
        self._worker.cancel()

    def _finished(self, outcome: RunOutcome) -> None:
        if not self.busy:
            return  # the window is closing
        self._set_active(on=False)
        cancelled = self._worker.cancelled or outcome.process.cancelled
        if self._same_mesh:
            first, other = self._first, self._other
            assert first is not None
            assert other is not None
            before = int(first.manifest["mesh"]["cells"])
            self._clean()
            title, notes = verdict(
                Comparison((), before, self._cells, other.dimension, finer=other.finer)
            )
            cells = self.tr("{0} cells, and {1} before.").format(
                counted(self._cells), counted(before)
            )
            self.dialog.cannot("\n".join((title, cells, *notes)))
        elif outcome.ok and outcome.manifest:
            self._remove_copy()
            self._compare(Path(outcome.manifest))
        else:
            self._clean()
            self.dialog.cannot(
                self.tr("Cancelled. Your model and its results are as they were.")
                if cancelled
                else self._why(outcome)
            )

    def _why(self, outcome: RunOutcome) -> str:
        errors = [in_language(with_carets(error.message)) for error in outcome.errors]
        for error in errors:
            self._window.log.write(self.tr("Check of the mesh: {0}").format(error))
        if errors:
            return self.tr("The model did not run on the other mesh: {0}").format(errors[0])
        return self.tr(
            "The engine stopped before the end (code {0}). The other mesh may need more memory "
            "than the computer has. The Log has the details."
        ).format(outcome.process.code)

    def _compare(self, manifest: Path) -> None:
        window, first, other = self._window, self._first, self._other
        assert first is not None
        assert other is not None
        index = window.schema_index
        try:
            second = read_run(manifest)
            comparison = compare(
                first,
                second,
                finer=other.finer,
                units=window.results_view.units,
                titles=index.type_title if index is not None else None,
            )
            keep(self._output, comparison)
        except (ResultsError, OSError) as error:
            self.dialog.cannot(str(error))
            return
        self.comparison = comparison
        try:
            again = other.finer and other_mesh(second.manifest).finer
        except CannotCheckError:
            again = False
        chained = made_by_a_check(first.folder)
        self.dialog.show_comparison(comparison, again=again, chained=chained)
        window.log.write(
            self.tr("Check of the mesh: {0} Results: {1}").format(
                verdict(comparison)[0], self._output
            )
        )
        self._raise()

    def _failed(self, message: str) -> None:
        self._set_active(on=False)
        self._clean()
        self.dialog.cannot(self.tr("The run could not be followed: {0}").format(message))

    def _open(self) -> None:
        if self._window.open_results(self._output):
            self.dialog.close()

    def _again(self) -> None:
        if self._window.open_results(self._output):
            self.ask()
