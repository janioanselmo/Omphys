"""Save the animation of a field: the dialog that asks how, and the row that follows it."""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.language import tr
from omphys_gui.model.results import ResultField
from omphys_gui.model.video import (
    NO_FFMPEG,
    SIZE_LIMITS,
    SWING_PICTURES,
    VideoFormat,
    VideoJob,
    VideoOutcome,
    choose_frames,
    export_video,
    find_ffmpeg,
)
from omphys_gui.qt.numbers import WholeBox
from omphys_gui.qt.panels import CompactBox
from omphys_runner.process import Cancellation


class VideoDialog(QDialog):
    """Ask for the format, the steps, the speed, the size and the file.

    Parameters
    ----------
    parent : QWidget or None
        The owner.
    folder : Path
        Where the file is proposed: the run's results folder.
    field : ResultField
        The field to show.
    shown : int
        The step or mode on the screen; the mode is the one that swings.
    rate : int
        The pictures per second proposed.
    """

    def __init__(
        self, parent: QWidget | None, folder: Path, field: ResultField, shown: int, rate: int
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Save the animation"))
        self._field = field
        self._shown = shown
        self._folder = folder.resolve()
        self._ffmpeg = find_ffmpeg()

        self.format_box = CompactBox(self)
        for text, kind in (
            (self.tr("GIF (256 colours, plays anywhere)"), "gif"),
            (self.tr("MP4 (needs ffmpeg)"), "mp4"),
            (self.tr("PNG, a folder with a picture for each step"), "png"),
        ):
            self.format_box.addItem(text, kind)
        labels = [frame.label for frame in field.frames]
        self.first_box, self.last_box = CompactBox(self), CompactBox(self)
        for box in (self.first_box, self.last_box):
            box.addItems(labels)
        self.last_box.setCurrentIndex(len(labels) - 1)
        self.every_box = self._number(1, max(len(labels) - 1, 1), 1)
        self.rate_box = self._number(1, 30, rate)
        self.width_box = self._number(*SIZE_LIMITS, 1280)
        self.height_box = self._number(*SIZE_LIMITS, 720)
        for side in (self.width_box, self.height_box):
            side.setSingleStep(2)
        self.path_edit = QLineEdit(str(self._folder / f"{field.stem}.gif"), self)
        self.path_edit.setMinimumWidth(320)
        self.browse_button = QPushButton(self.tr("&Browse..."), self)
        self.browse_button.setAutoDefault(False)
        self.browse_button.clicked.connect(self._browse)
        self.note = QLabel(self)
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        to, by = QLabel(self.tr("to"), self), QLabel("\u00d7", self)
        to.setBuddy(self.last_box)
        by.setBuddy(self.height_box)
        steps = self._row(self.first_box, to, self.last_box)
        size = self._row(self.width_box, by, self.height_box)
        file = self._row(self.path_edit, self.browse_button)
        form = QFormLayout()
        form.addRow(self.tr("&Format"), self.format_box)
        if not field.modes:
            form.addRow(self.tr("Steps"), steps)
            form.addRow(self.tr("One &in each"), self.every_box)
        form.addRow(self.tr("&Pictures per second"), self.rate_box)
        form.addRow(self.tr("Size (pixels)"), size)
        form.addRow(self.tr("Fi&le"), file)
        for row, first in (
            (steps, self.first_box),
            (size, self.width_box),
            (file, self.path_edit),
        ):
            label = form.labelForField(row)
            if isinstance(label, QLabel):
                label.setBuddy(first)
        steps.setVisible(not field.modes)
        self.every_box.setVisible(not field.modes)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.note)
        layout.addWidget(self.buttons)
        for widget, name in (
            (self.format_box, self.tr("Format of the video")),
            (self.first_box, self.tr("First step")),
            (self.last_box, self.tr("Last step")),
            (self.every_box, self.tr("One step in each")),
            (self.rate_box, self.tr("Pictures per second")),
            (self.width_box, self.tr("Width in pixels")),
            (self.height_box, self.tr("Height in pixels")),
            (self.path_edit, self.tr("File to write")),
        ):
            widget.setAccessibleName(name)

        self.format_box.currentIndexChanged.connect(self._format_chosen)
        for box in (self.first_box, self.last_box):
            box.currentIndexChanged.connect(self._check)
        for number in (self.every_box, self.rate_box, self.width_box, self.height_box):
            number.valueChanged.connect(self._check)
        self.path_edit.textChanged.connect(self._check)
        self._check()

    def _number(self, low: int, high: int, value: int) -> WholeBox:
        box = WholeBox(self)
        box.setRange(low, high)
        box.setValue(value)
        return box

    def _row(self, *widgets: QWidget) -> QWidget:
        row = QWidget(self)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in widgets:
            layout.addWidget(widget)
        layout.addStretch(1)
        return row

    @property
    def format(self) -> VideoFormat:
        """The format chosen."""
        kind: VideoFormat = self.format_box.currentData()
        return kind

    @property
    def frames(self) -> tuple[int, ...]:
        """The steps chosen (the mode on the screen, for a mode shape); empty if none."""
        if self._field.modes:
            return (self._shown,)
        return choose_frames(
            self.first_box.currentIndex(), self.last_box.currentIndex(), self.every_box.value()
        )

    @property
    def picture_size(self) -> tuple[int, int]:
        """Width and height, in pixels."""
        return self.width_box.value(), self.height_box.value()

    @property
    def job(self) -> VideoJob:
        """What was asked for, without how the field is drawn."""
        width, height = self.picture_size
        return VideoJob(
            results=str(self._folder),
            field=self._field.stem,
            target=self.path_edit.text().strip(),
            format=self.format,
            frames=self.frames,
            rate=self.rate_box.value(),
            width=width,
            height=height,
            ffmpeg=self._ffmpeg if self.format == "mp4" else "",
        )

    @property
    def problem(self) -> str:
        """Why it cannot be saved as chosen; empty if it can."""
        if self.format == "mp4" and not self._ffmpeg:
            return tr(NO_FFMPEG)
        if not self.frames:
            return self.tr("The first step comes after the last one.")
        if self.format == "mp4" and any(side % 2 for side in self.picture_size):
            return self.tr("The width and the height of an MP4 must be even.")
        text = self.path_edit.text().strip()
        path = Path(text)
        if not text or not path.is_absolute() or not path.parent.is_dir():
            return self.tr("Choose a file in a folder that exists.")
        if self.format == "png":
            if path.is_file() or (path.is_dir() and any(path.iterdir())):
                return self.tr("There is something with this name: choose a new folder.")
        elif path.is_dir():
            return self.tr("This is a folder: write the name of a file.")
        return ""

    def _check(self, _value: object = None) -> None:
        """Say what will be written, or what is wrong."""
        problem = self.problem
        self.rate_box.setEnabled(self.format != "png")
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(not problem)
        if problem:
            self.note.setText(problem)
            return
        count = SWING_PICTURES if self._field.modes else len(self.frames)
        text = self.tr("{0} pictures").format(count)
        if self.format != "png":
            text += self.tr(", {0:.3g} s").format(count / self.rate_box.value())
        if self._field.modes:
            text += self.tr(": one oscillation of the mode shown")
        self.note.setText(text + ".")

    def _format_chosen(self, _index: int) -> None:
        path = Path(self.path_edit.text().strip())
        if path.name:
            suffix = "" if self.format == "png" else f".{self.format}"
            stem = path.with_suffix("") if path.suffix in {".gif", ".mp4"} else path
            self.path_edit.setText(str(stem.with_name(stem.name + suffix)))
        self._check()

    def _browse(self) -> None:
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Save the animation"),
            self.path_edit.text(),
            self.tr("New folder (*)") if self.format == "png" else f"*.{self.format}",
            options=QFileDialog.Option.DontConfirmOverwrite,  # asked on Save, however it is named
        )
        if chosen:
            self.path_edit.setText(str(Path(chosen)))

    def confirm_replace(self, path: Path) -> bool:
        """Ask whether to replace a file that exists."""
        answer = QMessageBox.question(
            self, self.windowTitle(), self.tr("Replace {0}?").format(path.name)
        )
        return answer == QMessageBox.StandardButton.Yes

    def accept(self) -> None:
        """Close with *Save*, once the file may be written."""
        self._check()
        if self.problem:
            return
        path = Path(self.path_edit.text().strip())
        if path.is_file() and not self.confirm_replace(path):
            return
        super().accept()


class _Export(QObject):
    """One export in a thread; the drawing is in a process of its own."""

    progress = Signal(str, int, int)
    finished = Signal(object)

    def __init__(self, job: VideoJob, parent: QObject) -> None:
        super().__init__(parent)
        self._job = job
        self.cancellation = Cancellation()
        # Not a daemon: when the window closes, it still removes the unfinished file.
        self._thread = threading.Thread(target=self._work, name="omphys-video")

    def start(self) -> None:
        self._thread.start()

    def _work(self) -> None:
        def progress(phase: str, done: int, of: int) -> None:
            try:
                self.progress.emit(phase, done, of)
            except RuntimeError:  # the window went away
                self.cancellation.cancel()

        try:
            outcome = export_video(self._job, progress, self.cancellation)
        except Exception as error:  # noqa: BLE001 (shown, not lost in a thread)
            outcome = VideoOutcome(Path(self._job.target), problem=str(error))
        try:
            self.finished.emit(outcome)
        except RuntimeError:
            return


class VideoRow(QWidget):
    """A line with the state of the export, its bar and a button to cancel; hidden without one.

    Signals
    -------
    finished(object)
        The :class:`~omphys_gui.model.video.VideoOutcome`, also when cancelled.
    """

    finished = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._export: _Export | None = None
        self.label = QLabel(self)
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setAccessibleName(self.tr("State of the video"))
        self.bar = QProgressBar(self)
        self.bar.setAccessibleName(self.tr("Progress of the video"))
        self.button = QPushButton(self)
        self.button.clicked.connect(self._pressed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.label, 1)
        layout.addWidget(self.bar)
        layout.addWidget(self.button)
        self.hide()

    @property
    def busy(self) -> bool:
        """Whether an export is going on."""
        return self._export is not None

    def start(self, job: VideoJob) -> None:
        """Start an export (one at a time)."""
        if self._export is not None:
            return
        self._export = _Export(job, self)
        self._export.progress.connect(self._progress)
        self._export.finished.connect(self._ended)
        self.label.setText(self.tr("Saving {0}...").format(Path(job.target).name))
        self.bar.setRange(0, 0)
        self.bar.show()
        self.button.setText(self.tr("Cancel"))
        self.button.setEnabled(True)
        self.show()
        self._export.start()

    def cancel(self) -> None:
        """Stop the export; nothing of it stays."""
        if self._export is not None:
            self._export.cancellation.cancel()
            self.button.setEnabled(False)

    def shutdown(self) -> None:
        """Stop for good (when the window closes)."""
        self.cancel()

    def _pressed(self) -> None:
        if self.busy:
            self.cancel()
        else:
            self.hide()

    def _progress(self, phase: str, done: int, of: int) -> None:
        self.bar.setRange(0, of)
        self.bar.setValue(done)
        texts = {
            "range": self.tr("Reading the steps for their range: {0} of {1}"),
            "pictures": self.tr("Drawing the pictures: {0} of {1}"),
        }
        text = texts.get(phase, self.tr("Writing the file: {0} of {1}"))
        self.label.setText(text.format(done, of))

    def _ended(self, outcome: VideoOutcome) -> None:
        if self._export is not None:
            self._export.deleteLater()
        self._export = None
        if outcome.ok:
            text = self.tr("Saved {0}: {1} pictures.").format(outcome.target, outcome.pictures)
            if outcome.notes:
                text += " " + self.tr("Left out: {0}").format("; ".join(outcome.notes))
        elif outcome.cancelled:
            text = self.tr("Cancelled: nothing was written.")
        else:
            text = self.tr("Not saved: {0}").format(outcome.problem)
        self.label.setText(text)
        self.bar.hide()
        self.button.setText(self.tr("Close"))
        self.button.setEnabled(True)
        self.finished.emit(outcome)
