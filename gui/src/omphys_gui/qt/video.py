"""Save a picture or the animation of a field: the dialog that asks how, and the row for it."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.language import tr
from omphys_gui.model.results import ResultField
from omphys_gui.model.video import (
    NO_FFMPEG,
    SIZE_LIMITS,
    SIZES,
    SWING_PICTURES,
    Look,
    VideoFormat,
    VideoJob,
    VideoOutcome,
    choose_frames,
    export_video,
    find_ffmpeg,
    whole_swings,
)
from omphys_gui.qt.following import JobRow
from omphys_gui.qt.numbers import WholeBox
from omphys_gui.qt.panels import CompactBox

OTHER = "other"
"""The size that is written by hand."""


class VideoDialog(QDialog):
    """Ask for the look, the format, the steps, the speed, the size and the file.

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
    plays : bool, optional
        Whether the field has an animation; without one only a picture can be saved.
    """

    def __init__(
        self,
        parent: QWidget | None,
        folder: Path,
        field: ResultField,
        shown: int,
        rate: int,
        *,
        plays: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Save a picture or a video"))
        self._field = field
        self._shown = shown
        self._folder = folder.resolve()
        self._ffmpeg = find_ffmpeg()

        self.look_box = CompactBox(self)
        self.look_box.addItem(self.tr("Plain: as in the window, on white"), "plain")
        self.look_box.addItem(self.tr("Presentation: dark, with light and shade"), "presentation")
        self.look_box.setToolTip(
            self.tr(
                "The presentation has colours of its own, which its colour bar shows. A solid "
                "gets a gentle shade; what is flat keeps the exact colours of the bar"
            )
        )
        self.format_box = CompactBox(self)
        self.format_box.addItem(self.tr("PNG, the picture shown"), "picture")
        animated = (
            (self.tr("GIF (256 colours, plays anywhere)"), "gif"),
            (self.tr("MP4 (needs ffmpeg)"), "mp4"),
            (self.tr("PNG, a folder with a picture for each step"), "png"),
        )
        for text, kind in animated if plays else ():
            self.format_box.addItem(text, kind)
        if plays:
            self.format_box.setCurrentIndex(1)
        labels = [frame.label for frame in field.frames]
        self.first_box, self.last_box = CompactBox(self), CompactBox(self)
        for box in (self.first_box, self.last_box):
            box.addItems(labels)
        self.last_box.setCurrentIndex(len(labels) - 1)
        self.every_box = self._number(1, max(len(labels) - 1, 1), 1)
        self.rate_box = self._number(1, 30, rate)
        self.seconds_box = self._number(0, 600, 0)
        self.seconds_box.setSpecialValueText(self.tr("one oscillation"))
        self.seconds_box.setSuffix(self.tr(" s"))
        self.seconds_box.setToolTip(
            self.tr("The mode swings again until about this time, always a whole number of times")
        )
        self.size_box = CompactBox(self)
        for _ in (*SIZES, OTHER):
            self.size_box.addItem("")
        self.width_box = self._number(*SIZE_LIMITS, 1280)
        self.height_box = self._number(*SIZE_LIMITS, 720)
        for side in (self.width_box, self.height_box):
            side.setSingleStep(2)
        self.path_edit = QLineEdit(
            str(self._folder / f"{field.stem}.{'gif' if plays else 'png'}"), self
        )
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
        size = self._row(self.size_box, self.width_box, by, self.height_box)
        file = self._row(self.path_edit, self.browse_button)
        form = self._form = QFormLayout()
        form.addRow(self.tr("&Look"), self.look_box)
        form.addRow(self.tr("&Format"), self.format_box)
        form.addRow(self.tr("Steps"), steps)
        form.addRow(self.tr("One &in each"), self.every_box)
        form.addRow(self.tr("&Pictures per second"), self.rate_box)
        form.addRow(self.tr("&Duration"), self.seconds_box)
        form.addRow(self.tr("Size (pixels)"), size)
        form.addRow(self.tr("Fi&le"), file)
        for row, first in (
            (steps, self.first_box),
            (size, self.size_box),
            (file, self.path_edit),
        ):
            label = form.labelForField(row)
            if isinstance(label, QLabel):
                label.setBuddy(first)
        self._steps = steps
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.note)
        layout.addWidget(self.buttons)
        for widget, name in (
            (self.look_box, self.tr("Look of the picture")),
            (self.format_box, self.tr("Format of the file")),
            (self.first_box, self.tr("First step")),
            (self.last_box, self.tr("Last step")),
            (self.every_box, self.tr("One step in each")),
            (self.rate_box, self.tr("Pictures per second")),
            (self.seconds_box, self.tr("Duration in seconds")),
            (self.size_box, self.tr("Shape of the picture")),
            (self.width_box, self.tr("Width in pixels")),
            (self.height_box, self.tr("Height in pixels")),
            (self.path_edit, self.tr("File to write")),
        ):
            widget.setAccessibleName(name)

        self.format_box.currentIndexChanged.connect(self._format_chosen)
        for box in (self.first_box, self.last_box):
            box.currentIndexChanged.connect(self._check)
        for number in (self.every_box, self.rate_box, self.seconds_box):
            number.valueChanged.connect(self._check)
        self.size_box.activated.connect(self._size_chosen)
        for side in (self.width_box, self.height_box):
            side.valueChanged.connect(self._sized)
        self.path_edit.textChanged.connect(self._check)
        self._offer_sizes("usual")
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
    def look(self) -> Look:
        """The look chosen."""
        look: Look = self.look_box.currentData()
        return look

    @property
    def swings(self) -> int:
        """How many times a mode shape swings: once, except in a video of a chosen length."""
        seconds = self.seconds_box.value()
        if self.format != "mp4" or not self._field.modes or not seconds:
            return 1
        return whole_swings(seconds, self.rate_box.value())

    @property
    def frames(self) -> tuple[int, ...]:
        """The steps chosen (the one on the screen, for a picture or a mode); empty if none."""
        if self._field.modes or self.format == "picture":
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
            look=self.look,
            swings=self.swings,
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
        moving, swings = self.format != "picture", self._field.modes
        for row, seen in (
            (self._steps, moving and not swings),
            (self.every_box, moving and not swings),
            (self.rate_box, moving),
            (self.seconds_box, self.format == "mp4" and swings),
        ):
            self._form.setRowVisible(row, seen)
        self.rate_box.setEnabled(self.format != "png")
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(not problem)
        if problem:
            self.note.setText(problem)
            return
        if not moving:
            self.note.setText(self.tr("One picture, of what is shown now."))
            return
        count = SWING_PICTURES * self.swings if swings else len(self.frames)
        text = self.tr("{0} pictures").format(count)
        if self.format != "png":
            text += self.tr(", {0:.3g} s").format(count / self.rate_box.value())
        if self.swings > 1:
            text += self.tr(": {0} oscillations of the mode shown").format(self.swings)
        elif swings:
            text += self.tr(": one oscillation of the mode shown")
        self.note.setText(text + ".")

    def _format_chosen(self, _index: int) -> None:
        path = Path(self.path_edit.text().strip())
        if path.name:
            suffix = {"png": "", "picture": ".png"}.get(self.format, f".{self.format}")
            stem = path.with_suffix("") if path.suffix in {".gif", ".mp4", ".png"} else path
            self.path_edit.setText(str(stem.with_name(stem.name + suffix)))
        self._offer_sizes(str(self.size_box.currentData()))
        self._check()

    def _offer_sizes(self, chosen: str) -> None:
        """Write the sizes of this format in their list, and take the one chosen."""
        times = 2 if self.format == "picture" else 1
        names = {
            "usual": self.tr("Usual, {0}"),
            "horizontal": self.tr("Horizontal, {0}"),
            "square": self.tr("Square, {0}"),
            "vertical": self.tr("Vertical, {0}"),
        }
        for place, (name, (width, height)) in enumerate(SIZES.items()):
            pixels = f"{times * width} \u00d7 {times * height}"
            self.size_box.setItemText(place, names[name].format(pixels))
            self.size_box.setItemData(place, name)
        self.size_box.setItemText(len(SIZES), self.tr("Other"))
        self.size_box.setItemData(len(SIZES), OTHER)
        self.size_box.setCurrentIndex(self.size_box.findData(chosen))
        self._size_chosen()

    def _size_chosen(self, _index: int = 0) -> None:
        """Take the size chosen from the list; *Other* leaves the numbers to be written."""
        name = self.size_box.currentData()
        if name == OTHER:
            self.width_box.setFocus()
            return
        times = 2 if self.format == "picture" else 1
        width, height = SIZES[name]
        for box, side in ((self.width_box, width), (self.height_box, height)):
            with QSignalBlocker(box):
                box.setValue(times * side)
        self._check()

    def _sized(self, _value: int) -> None:
        """Take a size written by hand for one that is not in the list."""
        self.size_box.setCurrentIndex(self.size_box.findData(OTHER))
        self._check()

    def _browse(self) -> None:
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            self.windowTitle(),
            self.path_edit.text(),
            {"png": self.tr("New folder (*)"), "picture": "*.png"}.get(
                self.format, f"*.{self.format}"
            ),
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


class VideoRow(JobRow):
    """The line that follows a video being saved; its outcome is a ``VideoOutcome``."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, tr("State of the video"), tr("Progress of the video"))

    def start(self, job: VideoJob) -> None:
        """Start an export (one at a time)."""
        target = Path(job.target)
        self.follow(
            self.tr("Saving {0}...").format(target.name),
            lambda progress, cancellation: export_video(job, progress, cancellation),
            lambda why: VideoOutcome(target, problem=why),
        )

    def state(self, phase: str, done: int, of: int) -> str:
        """Return what is said while it is drawn."""
        texts = {
            "range": self.tr("Reading the steps for their range: {0} of {1}"),
            "pictures": self.tr("Drawing the pictures: {0} of {1}"),
        }
        return texts.get(phase, self.tr("Writing the file: {0} of {1}")).format(done, of)

    def ending(self, outcome: VideoOutcome) -> str:
        """Return what is said when it ended."""
        if outcome.cancelled:
            return self.tr("Cancelled: nothing was written.")
        if not outcome.ok:
            return self.tr("Not saved: {0}").format(outcome.problem)
        text = self.tr("Saved {0}: {1} pictures.").format(outcome.target, outcome.pictures)
        if outcome.pictures == 1:
            text = self.tr("Saved {0}.").format(outcome.target)
        if outcome.notes:
            text += " " + self.tr("Left out: {0}").format("; ".join(outcome.notes))
        return text
