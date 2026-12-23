"""The results view of the main window: a run's fields, with their steps, sections and warp.

The controls and the values shown under the view work without OpenGL: only the picture needs
it (:mod:`omphys_gui.view3d.canvas`). One frame is read at a time, in a worker thread (the
engine's VTK files are text: a large one takes seconds), and the last few stay in memory.
"""

from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.graphics import GraphicsCheck
from omphys_gui.model.results import Frame, ResultField, ResultsError, RunResults, open_results
from omphys_gui.model.units import display_unit
from omphys_gui.view3d.canvas import Canvas
from omphys_gui.view3d.results import (
    DISPLACEMENT,
    Display,
    ResultsScene,
    Section,
    SectionKind,
    automatic_scale,
    load_deformable,
    load_frame,
    plane_position,
    values,
)

FRAMES_KEPT = 8
"""Frames kept in memory, so going back and forth between a few does not read them again."""

LIVE_CELLS = 200_000
"""Above this many cells the view follows the plane's slider only when it is released."""

SLIDER_STEPS = 100


@dataclass(frozen=True, slots=True)
class Loaded:
    """A frame read by :class:`FrameLoader`: its mesh, and what went wrong.

    With a mesh and a problem, the frame can be shown but not deformed.
    """

    mesh: Any
    problem: str = ""


def read_frame(field: ResultField, frame: Frame, moved: ResultField | None, mesh: Any) -> Loaded:
    """Read a frame (unless ``mesh`` holds it already) and the displacement ``moved``."""
    try:
        if mesh is None:
            mesh = load_frame(field, frame)
        if moved is not None:
            mesh = load_deformable(mesh, field, frame, moved)
    except ResultsError as error:
        return Loaded(mesh, str(error))
    return Loaded(mesh)


class FrameLoader(QObject):
    """Read frames one at a time in a worker thread.

    Signals
    -------
    finished(int, object)
        The request's number and a :class:`Loaded`, in the GUI thread.
    """

    finished = Signal(int, object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="omphys-results")
        self._waiting: Future[Loaded] | None = None

    def request(
        self, number: int, field: ResultField, frame: Frame, moved: ResultField | None, mesh: Any
    ) -> None:
        """Read a frame; one asked for before and not started yet is given up."""
        if self._waiting is not None:
            self._waiting.cancel()
        self._waiting = self._executor.submit(read_frame, field, frame, moved, mesh)
        self._waiting.add_done_callback(lambda done: self._done(number, done))

    def shutdown(self) -> None:
        """Stop taking requests (a read going on ends on its own)."""
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _done(self, number: int, future: Future[Loaded]) -> None:
        if future.cancelled():
            return
        error = future.exception()
        loaded = Loaded(None, f"{type(error).__name__}: {error}") if error else future.result()
        try:
            self.finished.emit(number, loaded)
        except RuntimeError:  # the window went away while the frame was read
            return


class ResultsView(QWidget):
    """The fields of a finished run.

    Parameters
    ----------
    parent : QWidget, optional
        The owner.
    render : bool, optional
        Whether to draw in a VTK window; without it only the controls and values are shown.
    graphics : GraphicsCheck, optional
        The answer of the OpenGL check, given instead of running it (tests).

    Signals
    -------
    open_requested()
        The user asked to open a run's results.
    """

    open_requested = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        render: bool = True,
        graphics: GraphicsCheck | None = None,
    ) -> None:
        super().__init__(parent)
        self.setAccessibleName(self.tr("Results"))
        self.results: RunResults | None = None
        self.scene: ResultsScene | None = None
        self.mesh: Any = None
        """The frame shown (``pyvista.UnstructuredGrid``); ``None`` while one is read."""
        self.busy = False
        """Whether a frame is being read."""
        self._request = 0
        self._scale_wanted = False
        self._loader = FrameLoader(self)
        self._loader.finished.connect(self._loaded)
        self._cache: OrderedDict[Path, Any] = OrderedDict()
        self._camera_set = False

        self.open_button = QPushButton(self.tr("&Open results..."), self)
        self.open_button.clicked.connect(self.open_requested.emit)
        self.field_box = QComboBox(self)
        # Names may be long: the panes beside this one must keep their width.
        self.field_box.setMinimumContentsLength(16)
        self.field_box.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.field_box.currentIndexChanged.connect(self._field_chosen)
        self.component_box = QComboBox(self)
        self.component_box.currentIndexChanged.connect(self._redraw)
        self.frame_box = QComboBox(self)
        self.frame_box.currentIndexChanged.connect(self._frame_chosen)
        self.arrows_box = QCheckBox(self.tr("&Arrows"), self)
        self.arrows_box.toggled.connect(self._redraw)
        self.section_box = QComboBox(self)
        for text, kind in (
            (self.tr("Whole"), "none"),
            (self.tr("Clip"), "clip"),
            (self.tr("Slice"), "slice"),
        ):
            self.section_box.addItem(text, kind)
        self.section_box.currentIndexChanged.connect(self._section_changed)
        self.axis_box = QComboBox(self)
        self.axis_box.currentIndexChanged.connect(self._section_changed)
        self.position_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.position_slider.setRange(0, SLIDER_STEPS)
        self.position_slider.setValue(SLIDER_STEPS // 2)
        self.position_slider.valueChanged.connect(self._section_changed)
        self.position_label = QLabel(self)
        self.warp_box = QCheckBox(self.tr("&Deformed, scale"), self)
        self.warp_box.setToolTip(self.tr("Move the geometry by the displacement times the scale"))
        self.warp_box.toggled.connect(self._warp_toggled)
        self.scale_box = QDoubleSpinBox(self)
        self.scale_box.setDecimals(3)
        self.scale_box.setRange(0.0, 1e12)
        self.scale_box.setValue(1.0)
        self.scale_box.setKeyboardTracking(False)
        self.scale_box.setStepType(QDoubleSpinBox.StepType.AdaptiveDecimalStepType)
        self.scale_box.valueChanged.connect(self._redraw)
        self.auto_button = QPushButton(self.tr("Au&to"), self)
        self.auto_button.setToolTip(self.tr("Choose a scale that makes the displacement visible"))
        self.auto_button.clicked.connect(self._auto_scale)

        for widget, name in (
            (self.open_button, self.tr("Open the results of a run")),
            (self.field_box, self.tr("Field shown")),
            (self.component_box, self.tr("Component shown")),
            (self.frame_box, self.tr("Step shown")),
            (self.arrows_box, self.tr("Show the vector field as arrows")),
            (self.section_box, self.tr("Clip or slice")),
            (self.axis_box, self.tr("Normal of the plane")),
            (self.position_slider, self.tr("Position of the plane")),
            (self.warp_box, self.tr("Show the deformed geometry")),
            (self.scale_box, self.tr("Scale of the displacement")),
            (self.auto_button, self.tr("Automatic scale of the displacement")),
        ):
            widget.setAccessibleName(name)

        self.canvas = Canvas(
            self,
            name=self.tr("3D view of the results"),
            hint=self.tr("The results show here after a run, or open those of an earlier one."),
            without=self.tr("The values below still follow the field and the step chosen."),
            render=render,
            graphics=graphics,
        )
        self.status = QLabel(self.tr("No results yet."), self)
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setAccessibleName(self.tr("Values of the field shown"))

        first = QHBoxLayout()
        first.addWidget(self.open_button)
        self._labelled(first, self.tr("F&ield"), self.field_box, stretch=2)
        first.addWidget(self.component_box)
        self._labelled(first, self.tr("Ste&p"), self.frame_box, stretch=1)
        second = QHBoxLayout()
        self._labelled(second, self.tr("Se&ction"), self.section_box)
        second.addWidget(self.axis_box)
        second.addWidget(self.position_slider, 1)
        second.addWidget(self.position_label)
        third = QHBoxLayout()
        third.addWidget(self.warp_box)
        third.addWidget(self.scale_box)
        third.addWidget(self.auto_button)
        third.addWidget(self.arrows_box)
        third.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(first)
        layout.addLayout(second)
        layout.addLayout(third)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.status)
        self._enable()

    def _labelled(self, row: QHBoxLayout, text: str, widget: QWidget, *, stretch: int = 0) -> None:
        label = QLabel(text, self)
        label.setBuddy(widget)
        row.addWidget(label)
        row.addWidget(widget, stretch)

    # ------------------------------------------------------------------ state
    @property
    def field(self) -> ResultField | None:
        """The field chosen."""
        index = self.field_box.currentIndex()
        return self.results.fields[index] if self.results is not None and index >= 0 else None

    @property
    def frame(self) -> Frame | None:
        """The instant or mode chosen."""
        field, index = self.field, self.frame_box.currentIndex()
        return field.frames[index] if field is not None and index >= 0 else None

    @property
    def display(self) -> Display:
        """How the controls say to draw the field."""
        kind: SectionKind = self.section_box.currentData()
        cut = Section(
            kind, max(self.axis_box.currentIndex(), 0), self.position_slider.value() / SLIDER_STEPS
        )
        warped = self.warp_box.isChecked() and self.warp_box.isEnabled()
        return Display(
            component=self.component_box.currentData(),
            section=cut,
            warp=self.scale_box.value() if warped else None,
            arrows=self.arrows_box.isChecked() and self.arrows_box.isEnabled(),
        )

    # ------------------------------------------------------------------ results
    def open(self, path: str | Path) -> RunResults:
        """Show the results of a run: its first field, at its last instant.

        Parameters
        ----------
        path : str or Path
            The run's ``manifest.json`` or its folder.

        Raises
        ------
        ResultsError
            If there is no readable manifest; what was shown stays.
        """
        results = open_results(path)
        previous = self.field.stem if self.field is not None else ""
        self.clear()
        self.results = results
        with QSignalBlocker(self.field_box):
            for item in results.fields:
                self.field_box.addItem(results.label(item))
        if not results.fields:
            self.status.setText(" ".join(results.notes))
            return results
        stems = [f.stem for f in results.fields]  # a new run of the model: the same field again
        with QSignalBlocker(self.field_box):
            self.field_box.setCurrentIndex(stems.index(previous) if previous in stems else 0)
        self._field_chosen()
        return results

    def clear(self) -> None:
        """Show no results."""
        self.results = None
        self.mesh = None
        self.busy = False
        self._request += 1  # a frame still being read is no longer wanted
        self._cache.clear()
        self._camera_set = False
        for box in (self.field_box, self.frame_box, self.component_box):
            with QSignalBlocker(box):
                box.clear()
        if self.scene is not None:
            self.scene.clear()
        self.status.setText(self.tr("No results yet."))
        self._enable()

    def prepare_graphics(self) -> None:
        """Start the OpenGL check in the background (when a run starts)."""
        self.canvas.prepare()

    def close_view(self) -> None:
        """Free the VTK window and stop reading (when the main window closes)."""
        self._loader.shutdown()
        self.canvas.shut()
        self.scene = None

    # ------------------------------------------------------------------ controls
    def _field_chosen(self, _index: int = 0) -> None:
        field = self.field
        if field is None:
            return
        frame = self.frame_box.currentIndex()
        same = self.frame_box.count() == len(field.frames) and [
            self.frame_box.itemText(i) for i in range(self.frame_box.count())
        ] == [f.label for f in field.frames]
        with QSignalBlocker(self.frame_box):
            self.frame_box.clear()
            self.frame_box.addItems([f.label for f in field.frames])
            last = 0 if field.modes else len(field.frames) - 1
            self.frame_box.setCurrentIndex(frame if same else last)
        with QSignalBlocker(self.component_box):
            self.component_box.clear()
            if field.vector:
                self.component_box.addItem(self.tr("magnitude"), None)
                for index in range(min(field.components, 3)):
                    self.component_box.addItem("xyz"[index], index)
        self._frame_chosen()

    def _frame_chosen(self, _index: int = 0) -> None:
        """Show the frame chosen, reading what is not in memory yet."""
        field, frame = self.field, self.frame
        if field is None or frame is None or self.results is None:
            return
        moved = self.results.displacement_for(field) if self.warp_box.isChecked() else None
        mesh = self._cache.get(frame.file)
        self._request += 1
        if mesh is not None and (moved is None or DISPLACEMENT in mesh.point_data):
            self._loaded(self._request, Loaded(mesh))
            return
        self.mesh = None
        self.busy = True
        self.status.setText(self.tr("Reading {0}...").format(frame.file.name))
        self._loader.request(self._request, field, frame, moved, mesh)

    def _loaded(self, number: int, loaded: Loaded) -> None:
        field, frame = self.field, self.frame
        if number != self._request or field is None or frame is None:
            return  # another frame was chosen meanwhile
        self.busy = False
        self.mesh = loaded.mesh
        if self.mesh is not None:
            self._cache[frame.file] = self.mesh
            self._cache.move_to_end(frame.file)
            while len(self._cache) > FRAMES_KEPT:
                self._cache.popitem(last=False)
            if loaded.problem:  # it can be shown, not deformed
                with QSignalBlocker(self.warp_box):
                    self.warp_box.setChecked(False)
            elif self._scale_wanted and DISPLACEMENT in self.mesh.point_data:
                self._scale_wanted = False
                with QSignalBlocker(self.scale_box):
                    self.scale_box.setValue(automatic_scale(self.mesh, field))
        elif self.scene is not None:
            self.scene.clear()
        self._enable()
        self._redraw()
        if loaded.problem:
            self.status.setText(loaded.problem)

    def _enable(self) -> None:
        """Offer only what the field shown can do."""
        field = self.field
        shown = field is not None and self.mesh is not None
        axes = 0
        if shown:
            bounds = self.mesh.bounds
            axes = max((a + 1 for a in range(3) if bounds[2 * a] < bounds[2 * a + 1]), default=0)
        if self.axis_box.count() != axes:
            with QSignalBlocker(self.axis_box):
                self.axis_box.clear()
                self.axis_box.addItems(list("xyz"[:axes]))
        cut = shown and self.section_box.currentData() != "none"
        self.field_box.setEnabled(field is not None)
        self.frame_box.setEnabled(field is not None)
        self.component_box.setVisible(field is not None and field.vector)
        self.section_box.setEnabled(shown)
        self.axis_box.setEnabled(cut)
        self.position_slider.setEnabled(cut)
        self.position_slider.setTracking(not shown or self.mesh.n_cells <= LIVE_CELLS)
        self.arrows_box.setEnabled(shown and field is not None and field.vector)
        movable = (
            shown
            and field is not None
            and self.results is not None
            and self.results.displacement_for(field) is not None
        )
        self.warp_box.setEnabled(movable)
        warped = movable and self.warp_box.isChecked()
        self.scale_box.setEnabled(warped)
        self.auto_button.setEnabled(warped)

    def _section_changed(self, _value: int = 0) -> None:
        if not self.busy:  # else the frame does it once read
            self._enable()
            self._redraw()

    def _warp_toggled(self, on: bool) -> None:
        self._scale_wanted = on
        self._frame_chosen()

    def _auto_scale(self) -> None:
        self._scale_wanted = True
        self._frame_chosen()

    # ------------------------------------------------------------------ drawing
    def _redraw(self, _value: object = None) -> None:
        field, frame = self.field, self.frame
        if field is None or frame is None or self.mesh is None:
            return
        display = self.display
        self._say_values(field, frame, display)
        if self.scene is None:
            plotter = self.canvas.open()
            if plotter is None:
                return
            self.scene = ResultsScene(plotter)
        self.scene.show(self.mesh, field, display, keep_camera=self._camera_set)
        self._camera_set = True

    def _say_values(self, field: ResultField, frame: Frame, display: Display) -> None:
        """Write the range shown and the manifest's, so the numbers need no picture."""
        assert self.results is not None
        shown = values(self.mesh, field, display.component)
        unit = f" {display_unit(field.unit)}" if field.unit else ""
        text = self.tr("{0}, {1}: {2}, {3:.6g} to {4:.6g}{5}").format(
            self.results.model,
            frame.label,
            field.title(display.component),
            float(shown.min()),
            float(shown.max()),
            unit,
        )
        if field.minimum is not None and field.maximum is not None:
            which = self.tr("all components") if field.vector else self.tr("the field")
            text += self.tr(". Run manifest, last instant, {0}: {1:.6g} to {2:.6g}{3}").format(
                which, field.minimum, field.maximum, unit
            )
        if display.section.kind == "none":
            self.position_label.clear()
        else:
            where = plane_position(self.mesh, display.section)
            self.position_label.setText(f"{'xyz'[display.section.axis]} = {where:.4g} m")
        self.status.setText(text)
