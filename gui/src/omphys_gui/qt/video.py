"""Save a picture or the animation of a field: the dialog that asks how, and the row for it."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox,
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
    ARC,
    LARGE_TEXT,
    NO_FFMPEG,
    SIZE_LIMITS,
    SIZES,
    SPEEDS,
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

LOOK_KEY, FORMAT_KEY = "export/look", "export/format"
"""Keys of the look and of the format saved last, in the GUI's settings store (QSettings)."""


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
    solid : bool, optional
        Whether what is shown is a solid, or is one in the presentation (``turns``): the camera
        can go around it, also where there is no animation.
    turns : bool, optional
        Whether half a section is shown, which the presentation turns about its axis.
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
        solid: bool = False,
        turns: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Save a picture or a video"))
        self._field = field
        self._shown = shown
        self._turns = turns
        self._solid = solid or turns
        self._still = not plays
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
        for text, kind in animated if plays or self._solid else ():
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
        self.speed_box = CompactBox(self)
        for text, name in (
            (self.tr("Usual"), "usual"),
            (self.tr("Slow motion: half"), "half"),
            (self.tr("Slow motion: a quarter"), "quarter"),
        ):
            self.speed_box.addItem(text, SPEEDS[name])
        self.speed_box.setToolTip(
            self.tr("Slower with more pictures in each oscillation, so it does not jump")
        )
        self.around_box = QCheckBox(self.tr("Tu&rn slowly around the body"), self)
        self.around_box.setToolTip(
            self.tr(
                "The camera goes a little to one side and back, while the light and the floor "
                "stand still. In the presentation look"
            )
        )
        self.seconds_box = self._number(1 if self._still else 0, 600, 8 if self._still else 0)
        self.seconds_box.setSuffix(self.tr(" s"))
        if self._still:
            self.rate_box.setValue(30)  # nothing but the camera moves
        else:
            self.seconds_box.setSpecialValueText(self.tr("one oscillation"))
            self.seconds_box.setToolTip(
                self.tr(
                    "The mode swings again until about this time, always a whole number of times"
                )
            )
        self.size_box = CompactBox(self)
        for text, name in (
            (self.tr("Usual"), "usual"),
            (self.tr("Horizontal"), "horizontal"),
            (self.tr("Square"), "square"),
            (self.tr("Vertical"), "vertical"),
            (self.tr("Other"), OTHER),
        ):
            self.size_box.addItem(text, name)
        self.width_box = self._number(*SIZE_LIMITS, 1280)
        self.height_box = self._number(*SIZE_LIMITS, 720)
        for side in (self.width_box, self.height_box):
            side.setSingleStep(2)
        self.text_box = CompactBox(self)
        for text, name in (
            (self.tr("Usual"), "usual"),
            (self.tr("Large, to be seen on a phone"), "large"),
            (self.tr("None: no label and no colour bar"), "none"),
        ):
            self.text_box.addItem(text, name)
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
        form.addRow(self.tr("Sp&eed"), self.speed_box)
        form.addRow("", self.around_box)
        form.addRow(self.tr("&Duration"), self.seconds_box)
        form.addRow(self.tr("Size (pixels)"), size)
        form.addRow(self.tr("&Texts"), self.text_box)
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
            (self.speed_box, self.tr("Speed of the oscillation")),
            (self.seconds_box, self.tr("Duration in seconds")),
            (self.text_box, self.tr("Size of the texts")),
            (self.size_box, self.tr("Shape of the picture")),
            (self.width_box, self.tr("Width in pixels")),
            (self.height_box, self.tr("Height in pixels")),
            (self.path_edit, self.tr("File to write")),
        ):
            widget.setAccessibleName(name)

        self.look_box.currentIndexChanged.connect(self._check)
        self.around_box.toggled.connect(self._check)
        self.format_box.currentIndexChanged.connect(self._format_chosen)
        for box in (self.first_box, self.last_box):
            box.currentIndexChanged.connect(self._check)
        for number in (self.every_box, self.rate_box, self.seconds_box):
            number.valueChanged.connect(self._check)
        self.speed_box.currentIndexChanged.connect(self._check)
        self.size_box.activated.connect(self._shape_chosen)
        for side in (self.width_box, self.height_box):
            side.valueChanged.connect(self._sized)
        self.path_edit.textChanged.connect(self._check)
        self._size_chosen()
        self._as_last_time()

    def _as_last_time(self) -> None:
        """Choose the look and the format saved last, where this field can have them."""
        kept = QSettings()
        for box, key in ((self.look_box, LOOK_KEY), (self.format_box, FORMAT_KEY)):
            place = box.findData(str(kept.value(key, "")))
            if place >= 0 and (box.itemData(place) != "mp4" or self._ffmpeg):
                box.setCurrentIndex(place)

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
    def turned(self) -> bool:
        """Whether the section is turned about its axis, to show the whole body."""
        return self._turns and self.look == "presentation"

    @property
    def around(self) -> bool:
        """Whether the camera goes around the body: where nothing else moves, it always does."""
        if not self._solid or self.format == "picture" or self.look != "presentation":
            return False
        return self._still or self.around_box.isChecked()

    @property
    def swings(self) -> int:
        """How many times a mode shape swings: once, except in a video of a chosen length."""
        seconds = self.seconds_box.value()
        if self.format != "mp4" or not self._field.modes or not seconds:
            return 1
        return whole_swings(seconds, self.rate_box.value(), self.swing_pictures)

    @property
    def swing_pictures(self) -> int:
        """Pictures in one oscillation of a mode shape."""
        return int(self.speed_box.currentData())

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
        texts = self.text_box.currentData()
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
            swing_pictures=self.swing_pictures,
            label=texts != "none",
            bar=texts != "none",
            text=LARGE_TEXT if texts == "large" else 1.0,
            arc=ARC if self.around else 0.0,
            arc_pictures=self.seconds_box.value() * self.rate_box.value() if self._still else 1,
        )

    @property
    def problem(self) -> str:
        """Why it cannot be saved as chosen; empty if it can."""
        if self.format == "mp4" and not self._ffmpeg:
            return tr(NO_FFMPEG)
        if self._still and self.format != "picture" and not self.around:
            return self.tr("Nothing moves here but in the presentation look, which turns around.")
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
            (self._steps, moving and not swings and not self._still),
            (self.every_box, moving and not swings and not self._still),
            (self.rate_box, moving),
            (self.speed_box, moving and swings and not self._still),
            (self.around_box, moving and self._solid and self.look == "presentation"),
            (self.seconds_box, moving and (self._still or (self.format == "mp4" and swings))),
        ):
            self._form.setRowVisible(row, seen)
        self.rate_box.setEnabled(self.format != "png" or self._still)
        self.around_box.setEnabled(not self._still)
        if self._still:
            with QSignalBlocker(self.around_box):
                self.around_box.setChecked(self.around)
        self.buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(not problem)
        if problem:
            self.note.setText(problem)
            return
        body = ""
        if self.turned:
            body = " " + self.tr("The section is turned about its axis: the whole body, cut open.")
        if not moving:
            self.note.setText(self.tr("One picture, of what is shown now.") + body)
            return
        count = self.swing_pictures * self.swings if swings else len(self.frames)
        if self._still:
            count = self.job.arc_pictures
        text = self.tr("{0} pictures").format(count)
        if self.format != "png":
            text += self.tr(", {0:.3g} s").format(count / self.rate_box.value())
        if self.swings > 1:
            text += self.tr(": {0} oscillations of the mode shown").format(self.swings)
        elif swings and not self._still:
            text += self.tr(": one oscillation of the mode shown")
        self.note.setText(text + "." + body)

    def _format_chosen(self, _index: int) -> None:
        if self._still and self.format != "picture":  # the look that turns around
            with QSignalBlocker(self.look_box):
                self.look_box.setCurrentIndex(self.look_box.findData("presentation"))
        path = Path(self.path_edit.text().strip())
        if path.name:
            suffix = {"png": "", "picture": ".png"}.get(self.format, f".{self.format}")
            stem = path.with_suffix("") if path.suffix in {".gif", ".mp4", ".png"} else path
            self.path_edit.setText(str(stem.with_name(stem.name + suffix)))
        self._size_chosen()
        self._check()

    def _shape_chosen(self, _index: int) -> None:
        """Take the size, and with the one of a phone the texts that are read on it."""
        if self.size_box.currentData() == "vertical" and self.text_box.currentData() == "usual":
            self.text_box.setCurrentIndex(self.text_box.findData("large"))
        self._size_chosen()

    def _size_chosen(self, _index: int = 0) -> None:
        """Take the size chosen from the list; *Other* leaves the numbers to be written."""
        name = self.size_box.currentData()
        if name == OTHER:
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
        kept = QSettings()
        kept.setValue(LOOK_KEY, self.look)
        kept.setValue(FORMAT_KEY, self.format)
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
