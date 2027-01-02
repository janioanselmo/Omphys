"""The results view of the main window: a run's fields, their picture, plots and animation.

The controls, the plots, the tables and the values shown under the view work without OpenGL:
only the picture needs it (:mod:`omphys_gui.view3d.canvas`). One frame is read at a time, in a
worker thread (the engine's VTK files are text: a large one takes seconds), and those used last
stay in memory.

An animation shows one frame after another, each only when the one before is on the screen, so a
large model plays slowly but the window keeps answering. Its colours keep one range, over all
the instants, found first by reading them (the manifest has the last one's only). A mode shape
swings instead: its displacement times a cosine.
"""

from __future__ import annotations

import math
import threading
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass, replace
from itertools import pairwise
from pathlib import Path
from typing import Any

from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QResizeEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.graphics import GraphicsCheck
from omphys_gui.model.results import (
    Frame,
    ResultField,
    ResultsError,
    RunResults,
    TypeTitles,
    bytes_of,
    open_results,
)
from omphys_gui.model.shown_units import SI, Measured, Scale, ShownUnits, by_size
from omphys_gui.model.transforms import dimension
from omphys_gui.model.units import Offer, unit_sign
from omphys_gui.model.video import SWING_PICTURES, VideoOutcome, view_angle
from omphys_gui.model.views import SPEED, Instant
from omphys_gui.qt.no_results import NoResults
from omphys_gui.qt.numbers import NumberBox, WholeBox
from omphys_gui.qt.panels import CompactBox, ShownUnitBox, paint_of, with_file_name
from omphys_gui.qt.plot import letter_scale
from omphys_gui.qt.report import ReportRow
from omphys_gui.qt.tool_groups import ToolGroups
from omphys_gui.qt.unit_settings import choose_unit, chosen_units
from omphys_gui.qt.video import VideoDialog, VideoRow
from omphys_gui.qt.workers import LatestTask
from omphys_gui.view3d.bar import LONG
from omphys_gui.view3d.canvas import Canvas
from omphys_gui.view3d.compare_view import Comparison
from omphys_gui.view3d.ends import Ends, find_ends
from omphys_gui.view3d.framing import Framing
from omphys_gui.view3d.named import NamedNodes, named_nodes
from omphys_gui.view3d.reading import probe_place
from omphys_gui.view3d.reading_row import Readings
from omphys_gui.view3d.results import (
    BAR_BOTTOM,
    BAR_HEIGHT,
    DISPLACEMENT,
    Display,
    FieldRange,
    Marks,
    Pin,
    ResultsScene,
    Section,
    SectionKind,
    automatic_scale,
    cut_of,
    find_marks,
    load_deformable,
    load_frame,
    plane_position,
    scan_range,
    value_range,
    values,
)
from omphys_gui.view3d.results_pages import LinePage, LineRequest, ProbePage, QuantityPage
from omphys_gui.view3d.summary import bar_text, steps_text, summary_text

MEMORY_KEPT_KIB = 512 * 1024
"""Frames kept in memory, so an animation and going back and forth do not read them again."""

LEAST_PAUSE_MS = 10
"""Pause after each picture of an animation, for the window to answer."""

LIVE_CELLS = 200_000
"""Above this many cells the view follows the plane's slider only when it is released."""

SLIDER_STEPS = 100

CUT, DEFORMED, LINES, READ, ANIMATION = "cut", "deformed", "lines", "read", "animation"
"""The groups of controls that are not used all the time."""

CLICK_PX = 4
"""A press and release farther apart than this turned the view, and read nothing."""

END_ROOM = 60
"""Of the number beside each end of the colour bar, in points."""

READ_AT_ONCE = 20_000_000
"""Bytes of all the steps of a field that are read without being asked for, to say when it is
highest: a few seconds of a thread, as the files are text."""

EQUAL_VALUES = 10
"""How many equal values are drawn, until another number is written."""


@dataclass(frozen=True, slots=True)
class Loaded:
    """A frame read by :func:`read_frame`: its mesh, and what went wrong.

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


@dataclass(frozen=True, slots=True, eq=False)
class Sought:
    """What streamlines and equal values are looked for in, and how.

    It holds the mesh itself: the ``id`` of one that is gone may be given to another.
    """

    mesh: Any
    stem: str
    display: Display

    def same(self, other: Sought | None) -> bool:
        """Whether the other is the same mesh, not only an equal one, seen in the same way."""
        return (
            other is not None
            and other.mesh is self.mesh
            and (other.stem, other.display) == (self.stem, self.display)
        )


class RangeScan(QObject):
    """Find a field's range over all its instants, in a worker thread.

    Signals
    -------
    progress(int, int, object, object)
        The request's number, how many frames were read, the last one and its mesh.
    finished(int, object)
        The request's number and a :class:`~omphys_gui.view3d.results.FieldRange`, ``None`` when
        stopped, or the exception.
    """

    progress = Signal(int, int, object, object)
    finished = Signal(int, object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._task = LatestTask("omphys-range", self)
        self._task.finished.connect(self.finished)
        self._stop = threading.Event()

    @property
    def number(self) -> int:
        """The number of the latest request."""
        return self._task.number

    def start(
        self,
        field: ResultField,
        known: Mapping[Path, Any],
        sides: Mapping[str, tuple[str, ...]],
        named: NamedNodes | None,
    ) -> None:
        """Read a field's frames, except those in ``known``.

        ``sides`` and ``named`` say where its boundaries and regions are.
        """
        self.stop()
        stop = self._stop = threading.Event()
        number = self._task.number + 1  # the one request() gives

        def seen(count: int, frame: Frame, mesh: Any) -> bool:
            if stop.is_set():
                return False
            try:
                self.progress.emit(number, count, frame, mesh)
            except RuntimeError:  # the window went away
                return False
            return True

        self._task.request(lambda: scan_range(field, known, seen, sides, named))

    def stop(self) -> None:
        """Give the reading up, after the frame it is at."""
        self._stop.set()
        self._task.drop()

    def shutdown(self) -> None:
        """Stop for good (when the window closes)."""
        self.stop()
        self._task.shutdown()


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
    run_requested()
        The user asked to run the model, where there are no results yet.
    save_requested()
        The user asked to save what is shown as a view of the model (ADR 0076).
    report_requested()
        The user asked for a report of these results (ADR 0047).
    check_requested()
        The user asked whether a finer mesh changes these results (ADR 0078).
    changed()
        What is shown may have changed: the field, how it is drawn, the point of view.
    """

    open_requested = Signal()
    run_requested = Signal()
    save_requested = Signal()
    report_requested = Signal()
    check_requested = Signal()
    changed = Signal()
    units_changed = Signal()
    """A unit was chosen, which holds for the other views too."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        render: bool = True,
        graphics: GraphicsCheck | None = None,
    ) -> None:
        super().__init__(parent)
        self.setAccessibleName(self.tr("Results"))
        self._titles: TypeTitles | None = None
        self.units = ShownUnits()
        """The unit that each field is shown in, here and in the plots and tables."""
        self.results: RunResults | None = None
        self.scene: ResultsScene | None = None
        self.mesh: Any = None
        """The frame shown (``pyvista.UnstructuredGrid``); ``None`` while one is read."""
        self.busy = False
        """Whether a frame is being read."""
        self.ranges: dict[str, FieldRange] = {}
        """The range over all the instants of the fields it was found for, by their files."""
        self._scale_wanted = False
        self._loader = LatestTask("omphys-results", self)
        self._loader.finished.connect(self._read)
        self._scan = RangeScan(self)
        self._scan.progress.connect(self._scanned)
        self._scan.finished.connect(self._range_found)
        self._scanning = ""
        self._ends: tuple[Any, tuple[object, ...], Ends | None] | None = None
        """The mesh and the way of seeing it that the ends were last found for, and them."""
        self._cache: OrderedDict[Path, Any] = OrderedDict()
        self._finder = LatestTask("omphys-marks", self)
        self._finder.finished.connect(self._marks_found)
        self._finding: Sought | None = None
        """What is being looked for: the streamlines and equal values of what is shown."""
        self._found: tuple[Sought, Marks] | None = None
        self._phase = 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._advance)
        self._clock = QElapsedTimer()
        self._camera_set = False
        self._camera_asked: Mapping[str, Any] | None = None
        self._body = ""
        self._axis_asked: int | None = None
        self._position_asked: float | None = None

        self.open_button = QPushButton(self.tr("&Open results..."), self)
        self.open_button.clicked.connect(self.open_requested.emit)
        # Names may be long: the panes beside this one must keep their width.
        self.field_box = CompactBox(self, 12)
        self.field_box.currentIndexChanged.connect(self._field_chosen)
        self.component_box = CompactBox(self)
        self.component_box.currentIndexChanged.connect(self._redraw)
        self.unit_box = ShownUnitBox(self)
        self.unit_box.chosen.connect(self._unit_chosen)
        self.frame_box = CompactBox(self)
        self.frame_box.currentIndexChanged.connect(self._frame_chosen)
        self.arrows_box = QCheckBox(self.tr("&Arrows"), self)
        self.arrows_box.toggled.connect(self._redraw)
        self.streamlines_box = QCheckBox(self.tr("Streamline&s"), self)
        self.streamlines_box.setToolTip(
            self.tr("Draw lines that follow the direction of the field")
        )
        self.streamlines_box.toggled.connect(self._redraw)
        self.equal_box = QCheckBox(self.tr("Eq&ual values"), self)
        self.equal_box.setToolTip(
            self.tr(
                "Draw where the field has the same value: surfaces in a solid, lines in a flat "
                "geometry or in a slice"
            )
        )
        self.equal_box.toggled.connect(self._equal_toggled)
        self.count_box = WholeBox(self)
        self.count_box.setRange(1, 50)
        self.count_box.setValue(EQUAL_VALUES)
        self.count_box.setToolTip(self.tr("How many values, evenly spread over the colours"))
        self.count_box.valueChanged.connect(self._redraw)
        self.readings = Readings(self)
        self.readings.changed.connect(self._read_again)
        self._press: tuple[int, int] | None = None
        self.section_box = CompactBox(self)
        self._list_sections()
        self.section_box.currentIndexChanged.connect(self._section_changed)
        self.axis_box = CompactBox(self)
        self.axis_box.currentIndexChanged.connect(self._section_changed)
        self.position_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.position_slider.setRange(0, SLIDER_STEPS)
        self.position_slider.setValue(SLIDER_STEPS // 2)
        self.position_slider.valueChanged.connect(self._section_changed)
        self.position_label = QLabel(self)
        self.warp_box = QCheckBox(self.tr("Deformed, scale"), self)
        self.warp_box.setToolTip(self.tr("Move the geometry by the displacement times the scale"))
        self.warp_box.toggled.connect(self._warp_toggled)
        self.scale_box = NumberBox(self)
        self.scale_box.setDecimals(3)
        self.scale_box.setRange(0.0, 1e12)
        self.scale_box.setValue(1.0)
        self.scale_box.setKeyboardTracking(False)
        self.scale_box.setStepType(NumberBox.StepType.AdaptiveDecimalStepType)
        self.scale_box.valueChanged.connect(self._redraw)
        self.auto_button = QPushButton(self.tr("Au&to"), self)
        self.auto_button.setToolTip(self.tr("Choose a scale that makes the displacement visible"))
        self.auto_button.clicked.connect(self._auto_scale)

        self.play_button = QPushButton(self.tr("Play"), self)
        self.play_button.setCheckable(True)
        self.play_button.toggled.connect(self._play_toggled)
        self.time_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.time_slider.setPageStep(1)
        self.time_slider.valueChanged.connect(self.frame_box.setCurrentIndex)
        self.speed_box = WholeBox(self)
        self.speed_box.setRange(1, 30)
        self.speed_box.setValue(SPEED)
        self.speed_box.valueChanged.connect(lambda _value: self.changed.emit())
        self.speed_box.setSuffix(self.tr(" per second"))
        self.speed_box.setToolTip(
            self.tr("Pictures per second, at most: a large model plays slower")
        )
        self.fixed_box = QCheckBox(self.tr("Same colours at all steps"), self)
        self.fixed_box.setToolTip(
            self.tr("Colour by the range over all the steps, found by reading them once")
        )
        self.fixed_box.toggled.connect(self._fixed_toggled)

        self.video_button = QPushButton(self.tr("E&xport..."), self)
        self.video_button.setToolTip(
            self.tr("Save what is shown as a picture, or its animation as a GIF or an MP4")
        )
        self.video_button.clicked.connect(self._save_video)
        self.video_row = VideoRow(self)
        self.video_row.finished.connect(self._video_saved)

        self.report_button = QPushButton(self.tr("Report..."), self)
        self.report_button.setToolTip(
            self.tr(
                "Write a report to send or print, with the model, the saved views and the tables"
            )
        )
        self.report_button.clicked.connect(lambda _on=False: self.report_requested.emit())
        self.check_button = QPushButton(self.tr("Check mesh..."), self)
        self.check_button.setToolTip(
            self.tr("Run the model again on a finer mesh, and see how much the numbers change")
        )
        self.check_button.clicked.connect(lambda _on=False: self.check_requested.emit())
        self.report_row = ReportRow(self)
        self.report_row.finished.connect(lambda _outcome: self._enable())

        self.save_view_button = QPushButton(self.tr("Save view..."), self)
        self.save_view_button.setShortcut(QKeySequence("Ctrl+D"))
        self.save_view_button.setToolTip(
            self.tr(
                "Save what is shown with a name, in the model: it is drawn again after each "
                "run (Ctrl+D)"
            )
        )
        self.save_view_button.clicked.connect(lambda _on=False: self.save_requested.emit())
        self.notice = QLabel(self)
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setAccessibleName(self.tr("About the view shown"))
        self.notice.hide()

        for widget, name in (
            (self.save_view_button, self.tr("Save what is shown as a view of the model")),
            (self.video_button, self.tr("Save a picture or a video")),
            (self.report_button, self.tr("Write a report of these results")),
            (self.check_button, self.tr("Check the mesh of these results")),
            (self.time_slider, self.tr("Step shown, as a slider")),
            (self.speed_box, self.tr("Speed of the animation")),
            (self.fixed_box, self.tr("Same colours at all steps")),
            (self.open_button, self.tr("Open the results of a run")),
            (self.field_box, self.tr("Field shown")),
            (self.component_box, self.tr("Component shown")),
            (self.frame_box, self.tr("Step shown")),
            (self.arrows_box, self.tr("Show the vector field as arrows")),
            (self.streamlines_box, self.tr("Show lines that follow the vector field")),
            (self.equal_box, self.tr("Show where the field has the same value")),
            (self.count_box, self.tr("How many equal values")),
            (self.section_box, self.tr("Clip or slice")),
            (self.axis_box, self.tr("Normal of the plane")),
            (self.position_slider, self.tr("Position of the plane")),
            (self.warp_box, self.tr("Show the deformed geometry")),
            (self.scale_box, self.tr("Scale of the displacement")),
            (self.auto_button, self.tr("Automatic scale of the displacement")),
        ):
            widget.setAccessibleName(name)
        self._name_play(False)

        self.canvas = Canvas(
            self,
            name=self.tr("3D view of the results"),
            hint=self.tr("The results show here after a run, or open those of an earlier one."),
            without=self.tr(
                "The plots, the tables and the values below still follow the field and the step."
            ),
            render=render,
            graphics=graphics,
        )
        self.framing = Framing(self.canvas, self._frame, self)
        """The button that shows the whole, the axes and the scale."""
        self.framing.moved.connect(self.changed.emit)
        self.comparison = Comparison(self)
        """The run before, beside the one shown."""
        self.comparison.changed.connect(self._compared)
        self.line_page = LinePage(self)
        self.line_page.done.connect(self._shown)
        self.probe_page = ProbePage(self)
        self.probe_page.shown.connect(self._probes_shown)
        self.quantity_page = QuantityPage(self)
        self.probe_page.units = self.quantity_page.units = self.units
        self.quantity_page.mode_chosen.connect(self._show_mode)
        self.quantity_page.unit_chosen.connect(self._choose_unit)
        self.quantity_page.table_box.currentIndexChanged.connect(lambda _index: self._say())
        for plotted in (self.line_page, self.probe_page):
            plotted.panel.table_button.toggled.connect(lambda _on: self.changed.emit())
        self.pages = QTabWidget(self)
        self.pages.setAccessibleName(self.tr("Picture, plots and tables"))
        self.pages.addTab(self.canvas, self.tr("Pictu&re"))
        self.pages.addTab(self.line_page, self.tr("Li&ne plot"))
        self.pages.addTab(self.probe_page, self.tr("Pro&bes"))
        self.pages.addTab(self.quantity_page, self.tr("&Quantities"))
        corner = QWidget(self)
        saving = QHBoxLayout(corner)
        saving.setContentsMargins(0, 0, 0, 0)
        saving.addWidget(self.framing.button)
        saving.addWidget(self.save_view_button)
        saving.addWidget(self.report_button)
        saving.addWidget(self.check_button)
        self.pages.setCornerWidget(corner)
        self.pages.currentChanged.connect(self._page_chosen)
        self.status = QLabel(self.tr("No results yet."), self)
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        # No accessible name: it would be read in the place of the text.
        self.status.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )

        first = QHBoxLayout()
        first.addWidget(self.open_button)
        self._labelled(first, self.tr("F&ield"), self.field_box, stretch=5)
        first.addWidget(self.component_box)
        first.addWidget(self.unit_box)
        self._labelled(first, self.tr("Ste&p"), self.frame_box, stretch=4)
        self.tools = ToolGroups(self)
        """The controls that are not used all the time, one group of them open at most."""
        self._group_controls()
        self.tools.put_last(self.video_button)
        self.work = QWidget(self)
        layout = QVBoxLayout(self.work)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(first)
        layout.addWidget(self.tools)
        layout.addWidget(self.video_row)
        layout.addWidget(self.report_row)
        layout.addWidget(self.notice)
        layout.addWidget(self.pages, 1)
        said = QHBoxLayout()
        said.addWidget(self.readings.text, 1)
        said.addWidget(self.readings.keep_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(said)
        layout.addWidget(self.status)
        self.nothing = NoResults(self)
        self.nothing.run_requested.connect(self.run_requested)
        self.nothing.open_requested.connect(self.open_requested)
        self._stack = QStackedWidget(self)
        self._stack.addWidget(self.nothing)
        self._stack.addWidget(self.work)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.addWidget(self._stack)
        for page in (self.line_page, self.probe_page, self.quantity_page):
            page.open(None)
        self._enable()
        for one, other in pairwise(self._in_order()):
            self.setTabOrder(one, other)

    def _group_controls(self) -> None:
        """Put the controls that are not used all the time in their groups."""
        cut = self.tools.add(
            CUT, self.tr("Se&ction"), self.tr("See inside: clip the geometry, or take a slice")
        )
        cut.addWidget(self.section_box)
        cut.addWidget(self.axis_box)
        cut.addWidget(self.position_slider, 1)
        cut.addWidget(self.position_label)
        deformed = self.tools.add(
            DEFORMED, self.tr("&Deformed"), self.tr("See the geometry moved by the displacement")
        )
        deformed.addWidget(self.warp_box)
        deformed.addWidget(self.scale_box)
        deformed.addWidget(self.auto_button)
        deformed.addStretch(1)
        lines = self.tools.add(
            LINES,
            self.tr("Arro&ws and lines"),
            self.tr("Arrows, lines that follow the field, and places of the same value"),
        )
        lines.addWidget(self.arrows_box)
        lines.addWidget(self.streamlines_box)
        lines.addWidget(self.equal_box)
        lines.addWidget(self.count_box)
        lines.addStretch(1)
        read = self.tools.add(
            READ,
            self.tr("Read values"),
            self.tr("Click the picture to read the value there. Here, a place that is typed"),
        )
        read.addWidget(self.readings.extremes_box)
        read.addSpacing(12)
        read.addWidget(self.readings.label)
        read.addWidget(self.readings.point_edit, 1)
        animation = self.tools.add(
            ANIMATION,
            self.tr("Animation"),
            self.tr("Go through the steps and play them"),
        )
        animation.addWidget(self.play_button)
        animation.addWidget(self.time_slider, 1)
        animation.addWidget(self.speed_box)
        animation.addWidget(self.fixed_box)

    def _in_order(self) -> tuple[QWidget, ...]:
        """Return the controls over the picture in the order they are read, for the Tab key."""
        return (
            self.open_button,
            self.field_box,
            self.component_box,
            self.unit_box,
            self.frame_box,
            *self.tools.buttons.values(),
            self.video_button,
            self.section_box,
            self.axis_box,
            self.position_slider,
            self.warp_box,
            self.scale_box,
            self.auto_button,
            self.arrows_box,
            self.streamlines_box,
            self.equal_box,
            self.count_box,
            self.readings.extremes_box,
            self.readings.point_edit,
            self.readings.keep_button,
            self.play_button,
            self.time_slider,
            self.speed_box,
            self.fixed_box,
        )

    def _list_sections(self) -> None:
        """List how much of the geometry can be shown: for half a section, the body it is of."""
        half = self.results is not None and self.results.axisymmetric
        shown = [
            (self.tr("Section") if half else self.tr("Whole"), "none"),
            (self.tr("Section and its mirror image"), "mirror"),
            (self.tr("Whole body, cut open"), "turn"),
            (self.tr("Clip"), "clip"),
            (self.tr("Slice"), "slice"),
        ]
        chosen = self.section_box.currentData()
        with QSignalBlocker(self.section_box):
            self.section_box.clear()
            for text, kind in shown:
                if half or kind not in ("mirror", "turn"):
                    self.section_box.addItem(text, kind)
            self.section_box.setCurrentIndex(max(self.section_box.findData(chosen), 0))

    def _offer_groups(self) -> None:
        """Offer the groups that make sense for the field and the page, and say what is in use."""
        field = self.field
        if field is None or self.results is None:
            self.tools.offer(dict.fromkeys((CUT, DEFORMED, LINES, READ, ANIMATION)))
            return
        picture = self.pages.currentWidget() is self.canvas
        moves = self.results.displacement_for(field) is not None
        solid = self.axis_box.count() > 1  # along a line there are no lines nor equal values
        cut = "" if self.section_box.currentData() == "none" else self.section_box.currentText()
        if cut and self.axis_box.currentText() and self.display.section.plane:
            cut = f"{cut}, {self.axis_box.currentText()}"
        spot = self.readings.spot
        self.tools.offer(
            {
                CUT: cut if picture else None,
                DEFORMED: _names(self.warp_box) if picture and moves else None,
                LINES: _names(self.arrows_box, self.streamlines_box, self.equal_box)
                if picture and (field.vector or solid)
                else None,
                READ: None
                if self.comparison.on
                else ", ".join(
                    filter(
                        None,
                        (
                            _names(self.readings.extremes_box),
                            self.readings.point_edit.text() if spot is not None else "",
                        ),
                    )
                ),
                ANIMATION: (self.tr("Play") if self.playing else _names(self.fixed_box))
                if self.plays(field) and not self.comparison.on
                else None,
            }
        )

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
        cut = Section(kind, max(self.axis_box.currentIndex(), 0), self._cut_position)
        warped = self.warp_box.isChecked() and self.warp_box.isEnabled()
        return Display(
            component=self.component_box.currentData(),
            section=cut,
            warp=self.scale_box.value() if warped else None,
            arrows=self.arrows_box.isChecked() and self.arrows_box.isEnabled(),
            span=self.span,
            streamlines=self.streamlines_box.isChecked() and self.streamlines_box.isEnabled(),
            equal_values=self.count_box.value() if self.count_box.isEnabled() else 0,
            shown=self.shown_unit,
        )

    @property
    def _cut_position(self) -> float:
        """Where the plane is, from 0 to 1: as a view says it, which is finer than the slider."""
        step, asked = self.position_slider.value(), self._position_asked
        if asked is not None and round(asked * SLIDER_STEPS) == step:
            return asked
        return step / SLIDER_STEPS

    def plays(self, field: ResultField) -> bool:
        """Whether a field has an animation: several instants, or a mode that can swing."""
        if not field.modes:
            return len(field.frames) > 1
        return self.results is not None and self.results.displacement_for(field) is not None

    @property
    def shown_unit(self) -> Scale:
        """The unit that the field chosen is shown in."""
        field = self.field
        return self.units.of(field.physics, field.name, field.unit) if field is not None else SI

    @property
    def finding(self) -> bool:
        """Whether the streamlines or the equal values of what is shown are being found."""
        return self._finding is not None

    @property
    def camera(self) -> Mapping[str, Any] | None:
        """The point of view, to be kept with a view; ``None`` for the one of the start."""
        if self.scene is None or self._camera_asked is not None:
            return self._camera_asked  # not drawn yet, or never on this machine
        return self.scene.camera_moved()

    @property
    def span(self) -> FieldRange | None:
        """The range over all the instants, if it is asked for and known."""
        field = self.field
        if field is None or not self.fixed_box.isChecked() or not _has_instants(field):
            return None
        return self.ranges.get(field.stem)

    @property
    def playing(self) -> bool:
        """Whether an animation is going on."""
        return self.play_button.isChecked()

    # ------------------------------------------------------------------ results
    def set_titles(self, titles: TypeTitles) -> None:
        """Call each physics by the title of its type, also in the results already open."""
        self._titles = titles
        self.probe_page.set_titles(titles)
        if self.results is not None:
            for index, field in enumerate(self.results.fields):
                self.field_box.setItemText(index, self.results.label(field, titles))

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
        again = self.results is not None and self.results.model == results.model
        spot = self.readings.spot if again else None
        self._forget()
        self.readings.take(spot)
        self.results = results
        self._list_sections()
        self.units.follow(results.manifest)
        self.units.restore(chosen_units())
        self._show_controls()
        for page in (self.line_page, self.probe_page, self.quantity_page):
            page.open(results)
        with QSignalBlocker(self.field_box):
            self.field_box.addItems([results.label(f, self._titles) for f in results.fields])
            for index, item in enumerate(results.fields):
                tip = with_file_name("", f"{item.physics}, {item.name}")
                self.field_box.setItemData(index, tip, Qt.ItemDataRole.ToolTipRole)
        if not results.fields:
            self._tell(" ".join(results.notes))
            return results
        stems = [f.stem for f in results.fields]  # a new run of the model: the same field again
        with QSignalBlocker(self.field_box):
            self.field_box.setCurrentIndex(stems.index(previous) if previous in stems else 0)
        self._field_chosen()
        return results

    def clear(self) -> None:
        """Show no results, nor what was said of saving them."""
        self._forget()
        self.video_row.forget()
        self.report_row.forget()
        self._show_controls()

    def _show_controls(self) -> None:
        """Show the controls where there are results, else what to do to have them."""
        focus = QApplication.focusWidget()
        had = focus is not None and self.nothing.isAncestorOf(focus)
        self._stack.setCurrentWidget(self.nothing if self.results is None else self.work)
        self._enable()
        if had and self.results is not None:
            self.field_box.setEnabled(bool(self.results.fields))
            box = self.field_box if self.results.fields else self.open_button
            box.setFocus(Qt.FocusReason.OtherFocusReason)

    def _forget(self) -> None:
        self.play_button.setChecked(False)
        self.results = None
        self.comparison.leave()
        self.mesh = None
        self.busy = False
        self._loader.drop()  # a frame still being read is no longer wanted
        self._find_nothing()
        self._found = None
        self._stop_scan()
        self._ends = None
        self.status.setMinimumHeight(0)
        with QSignalBlocker(self.fixed_box):
            self.fixed_box.setChecked(False)
        self.ranges.clear()
        self._cache.clear()
        for page in (self.line_page, self.probe_page, self.quantity_page):
            page.open(None)
        self._camera_set = False
        self._camera_asked = self._axis_asked = None
        self._body = ""
        self.readings.take(None)
        self.readings.forget()
        self._say()
        for box in (self.field_box, self.frame_box, self.component_box):
            with QSignalBlocker(box):
                box.clear()
        if self.scene is not None:
            self.scene.clear()
            self.framing.hide()
        self._tell(self.tr("No results yet."))
        self._enable()

    def prepare_graphics(self) -> None:
        """Start the OpenGL check in the background (when a run starts)."""
        self.canvas.prepare()

    def close_view(self) -> None:
        """Free the VTK window and stop reading (when the main window closes)."""
        self.play_button.setChecked(False)
        self._timer.stop()
        self.video_row.shutdown()
        self.report_row.shutdown()
        self._loader.shutdown()
        self._finder.shutdown()
        self._scan.shutdown()
        self.line_page.shutdown()
        self.probe_page.shutdown()
        self.framing.close()
        self.comparison.shut()
        self.canvas.shut()
        self.scene = None

    # ------------------------------------------------------------------ controls
    def _field_chosen(self, _index: int = 0) -> None:
        field = self.field
        if field is None:
            return
        tip = self.field_box.currentData(Qt.ItemDataRole.ToolTipRole)
        self.field_box.setToolTip(str(tip or ""))
        self.play_button.setChecked(False)
        self._stop_scan()
        self.status.setMinimumHeight(0)
        self._list_frames()
        self._frame_chosen()
        self._want_range()

    def _list_units(self) -> None:
        """List the units of the field chosen; hidden where there is only its own."""
        field = self.field
        if field is None:
            self.unit_box.show_units(Offer(()), "")
            return
        what = Measured(field.physics, field.name, field.unit)
        self.unit_box.show_units(self.units.offer(what), self.shown_unit.unit)

    def _unit_chosen(self, unit: str) -> None:
        """Show the field in the unit chosen, in every page."""
        field = self.field
        if field is not None:
            self._choose_unit(Measured(field.physics, field.name, field.unit), unit)

    def _choose_unit(self, what: Measured, unit: str) -> None:
        choose_unit(what, unit, self.units)
        self.units_changed.emit()
        self.show_units()

    def show_units(self) -> None:
        """Show every value again, in the units wanted now."""
        self.units.restore(chosen_units())
        if self.results is None:
            return
        self._list_units()
        self.probe_page.show_units()
        self.quantity_page.show_units()
        if not self.busy:  # else the frame does it once read
            self._redraw()

    def _list_frames(self, instant: int | None = None) -> None:
        """List the steps and the components of the field; go to an instant, or stay in it."""
        field = self.field
        assert field is not None
        frame = self.frame_box.currentIndex()
        same = self.frame_box.count() == len(field.frames) and [
            self.frame_box.itemText(i) for i in range(self.frame_box.count())
        ] == [f.label for f in field.frames]
        with QSignalBlocker(self.frame_box):
            self.frame_box.clear()
            self.frame_box.addItems([f.label for f in field.frames])
            last = 0 if field.modes else len(field.frames) - 1
            now = frame if same else last
            self.frame_box.setCurrentIndex(now if instant is None else instant)
        self._list_units()
        with QSignalBlocker(self.component_box):
            self.component_box.clear()
            if field.vector:
                self.component_box.addItem(self.tr("magnitude"), None)
                for index in range(min(field.components, 3)):
                    self.component_box.addItem(field.axes[index], index)
        with QSignalBlocker(self.time_slider):
            self.time_slider.setRange(0, len(field.frames) - 1)

    # ------------------------------------------------------------------ views of the model
    def restore(
        self,
        place: int,
        instant: Instant,
        component: int | None,
        look: Display | None,
        *,
        same_colours: bool,
        speed: int,
        camera: Mapping[str, Any] | None,
        page: QWidget,
    ) -> None:
        """Set the controls as a view of the model has them, and draw once.

        Parameters
        ----------
        place : int
            The field, in ``results.fields``.
        instant : Instant
            Its instant or mode.
        component : int or None
            The component of a vector.
        look : Display or None
            How the picture is cut, deformed and marked; ``None`` leaves it as it is.
        same_colours : bool
            Whether the colours keep one range over all the instants.
        speed : int
            Pictures per second of the animation; not used by a field that has none.
        camera : mapping or None
            The point of view; ``None`` for the one of the start.
        page : QWidget
            The picture or the line plot.
        """
        assert self.results is not None
        self.play_button.setChecked(False)
        self._stop_scan()
        with QSignalBlocker(self.pages):
            self.pages.setCurrentWidget(page)
        with QSignalBlocker(self.field_box):
            self.field_box.setCurrentIndex(place)
        self._list_frames(instant.index)
        with QSignalBlocker(self.component_box):
            self.component_box.setCurrentIndex(max(self.component_box.findData(component), 0))
        with QSignalBlocker(self.fixed_box):
            self.fixed_box.setChecked(same_colours)
        if self.plays(self.results.fields[place]):
            self.speed_box.setValue(speed)
        if look is not None:
            self._set_display(look)
            self._camera_asked, self._camera_set = camera, False
        self._frame_chosen()
        self._want_range()
        self._say(instant.note)

    def _set_display(self, look: Display) -> None:
        cut = look.section
        with QSignalBlocker(self.section_box):
            self.section_box.setCurrentIndex(self.section_box.findData(cut.kind))
        with QSignalBlocker(self.position_slider):
            self.position_slider.setValue(round(cut.fraction * SLIDER_STEPS))
        self._position_asked = cut.fraction
        self._axis_asked = cut.axis if cut.kind != "none" else None  # offered once it is read
        with QSignalBlocker(self.warp_box):
            self.warp_box.setChecked(look.warp is not None)
        if look.warp is not None:
            with QSignalBlocker(self.scale_box):
                self.scale_box.setValue(look.warp)
        self._scale_wanted = False
        with QSignalBlocker(self.arrows_box):
            self.arrows_box.setChecked(look.arrows)
        with QSignalBlocker(self.streamlines_box):
            self.streamlines_box.setChecked(look.streamlines)
        with QSignalBlocker(self.equal_box):
            self.equal_box.setChecked(look.equal_values > 0)
        if look.equal_values:
            with QSignalBlocker(self.count_box):
                self.count_box.setValue(look.equal_values)

    def show_page(self, page: QWidget) -> None:
        """Pass to a page that a view of the model has set."""
        self.pages.setCurrentWidget(page)
        self.changed.emit()

    def show_gone(self, text: str) -> None:
        """Say why a view cannot be drawn, and draw nothing that could be taken for it."""
        self.play_button.setChecked(False)
        self._loader.drop()
        self._find_nothing()
        self._found = self._ends = None
        self._stop_scan()
        self.mesh, self.busy = None, False
        for box in (self.field_box, self.frame_box, self.component_box):
            with QSignalBlocker(box):
                if box is self.field_box:
                    box.setCurrentIndex(-1)
                else:
                    box.clear()
        if self.scene is not None:
            self.scene.clear()
        self.readings.forget()
        self.line_page.show_nothing()
        with QSignalBlocker(self.pages):
            self.pages.setCurrentWidget(self.canvas)
        self.position_label.clear()
        self._enable()
        self._tell(self.tr("Choose a field above to see what these results have."))
        self._say(text)

    def _say(self, text: str = "") -> None:
        """Say something of the view shown, or nothing."""
        self.notice.setText(f"\N{WARNING SIGN} {text}" if text else "")
        self.notice.setVisible(bool(text))
        self.changed.emit()

    def _probes_shown(self, note: str) -> None:
        if self.pages.currentWidget() is self.probe_page:
            self._say(note)

    def _frame_chosen(self, _index: int = 0) -> None:
        """Show the frame chosen, reading what is not in memory yet."""
        self.notice.hide()
        field, frame = self.field, self.frame
        if field is None or frame is None or self.results is None:
            return
        with QSignalBlocker(self.time_slider):
            self.time_slider.setValue(self.frame_box.currentIndex())
        moved = self.results.displacement_for(field) if self.warp_box.isChecked() else None
        mesh = self._cache.get(frame.file)
        self._loader.drop()
        self._find_nothing()
        if mesh is not None and (moved is None or DISPLACEMENT in mesh.point_data):
            self._loaded(Loaded(mesh))
            return
        self.mesh = None
        self.busy = True
        self._tell(self.tr("Reading {0}...").format(frame.file.name))
        self._loader.request(lambda: read_frame(field, frame, moved, mesh))

    def _read(self, number: int, answer: object) -> None:
        if number != self._loader.number:
            return  # another frame was chosen meanwhile
        if not isinstance(answer, Loaded):
            answer = Loaded(None, f"{type(answer).__name__}: {answer}")
        self._loaded(answer)

    def _loaded(self, loaded: Loaded) -> None:
        field, frame = self.field, self.frame
        if field is None or frame is None:
            return
        self.busy = False
        self.mesh = loaded.mesh
        if self._found is not None and self._found[0].mesh is not self.mesh:
            self._found = None  # so as not to keep that mesh in memory
        if self._ends is not None and self._ends[0] is not self.mesh:
            self._ends = None
        if self.mesh is not None:
            self._cache[frame.file] = self.mesh
            self._cache.move_to_end(frame.file)
            while len(self._cache) > 1 and self._memory() > MEMORY_KEPT_KIB:
                self._cache.popitem(last=False)
            if loaded.problem:  # it can be shown, not deformed
                with QSignalBlocker(self.warp_box):
                    self.warp_box.setChecked(False)
            elif self._scale_wanted and DISPLACEMENT in self.mesh.point_data:
                self._scale_wanted = False
                with QSignalBlocker(self.scale_box):
                    self.scale_box.setValue(automatic_scale(self.mesh, field))
        else:
            self.readings.forget()
            if self.scene is not None:
                self.scene.clear()
            self.line_page.panel.show_message(loaded.problem)
        self._enable()
        self._redraw()
        if loaded.problem:
            self._tell(loaded.problem)
        if self.mesh is None:
            self._shown()  # an animation goes on to the next one

    def _memory(self) -> int:
        """Return the memory of the frames kept, in KiB."""
        return sum(mesh.actual_memory_size for mesh in self._cache.values())

    def _enable(self) -> None:
        """Offer only what the field shown can do."""
        field = self.field
        shown = field is not None and self.mesh is not None
        axes = 0
        if shown:
            bounds = self.mesh.bounds
            axes = max((a + 1 for a in range(3) if bounds[2 * a] < bounds[2 * a + 1]), default=0)
        names = list(field.axes[:axes]) if field is not None else []
        listed = [self.axis_box.itemText(i) for i in range(self.axis_box.count())]
        if listed != names and not self.busy:  # else the one chosen is lost
            with QSignalBlocker(self.axis_box):
                self.axis_box.clear()
                self.axis_box.addItems(names)
        if axes and self._axis_asked is not None:
            with QSignalBlocker(self.axis_box):
                self.axis_box.setCurrentIndex(min(self._axis_asked, axes - 1))
            self._axis_asked = None
        cut = shown and self.section_box.currentData() in ("clip", "slice")
        self.field_box.setEnabled(self.results is not None and bool(self.results.fields))
        self.frame_box.setEnabled(field is not None)
        self.component_box.setVisible(field is not None and field.vector)
        self.unit_box.setVisible(field is not None and self.unit_box.count() > 0)
        self.section_box.setEnabled(shown)
        self.axis_box.setEnabled(cut)
        self.position_slider.setEnabled(cut)
        self.position_slider.setTracking(not shown or self.mesh.n_cells <= LIVE_CELLS)
        several = field is not None and _has_instants(field)
        self.time_slider.setEnabled(field is not None and len(field.frames) > 1)
        self.fixed_box.setEnabled(several and not self.playing)
        plays = field is not None and self.plays(field)
        self.play_button.setEnabled(plays)
        self.speed_box.setEnabled(plays)
        self.video_button.setEnabled(shown and not self.video_row.busy)
        self.report_button.setEnabled(self.results is not None and not self.report_row.busy)
        self.check_button.setEnabled(self.results is not None)
        self.readings.extremes_box.setEnabled(shown)
        self.readings.point_edit.setEnabled(shown)
        directed = shown and field is not None and field.vector
        self.arrows_box.setEnabled(directed)
        self.streamlines_box.setEnabled(directed and axes > 1)
        self.equal_box.setEnabled(shown and axes > 1)  # along a line they would be points
        self.count_box.setEnabled(self.equal_box.isEnabled() and self.equal_box.isChecked())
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
        self._offer_groups()

    def _section_changed(self, _value: int = 0) -> None:
        if not self.busy:  # else the frame does it once read
            self._enable()
            self._redraw()

    def _equal_toggled(self, _on: bool) -> None:
        self._enable()
        self._redraw()

    def _warp_toggled(self, on: bool) -> None:
        self._scale_wanted = on
        self._frame_chosen()

    def _auto_scale(self) -> None:
        self._scale_wanted = True
        self._frame_chosen()

    # ------------------------------------------------------------------ animation
    def _name_play(self, on: bool) -> None:
        """Name the button by what it does next, on the screen and to a screen reader."""
        self.play_button.setText(self.tr("Pause") if on else self.tr("Play"))
        self.play_button.setAccessibleName(
            self.tr("Pause the steps, or the oscillation of the mode")
            if on
            else self.tr("Play the steps, or the oscillation of the mode")
        )

    def _play_toggled(self, on: bool) -> None:
        self._name_play(on)
        field = self.field
        if field is None:
            return
        if not on:
            self._timer.stop()
            self._enable()
            if field.modes:
                self._redraw()  # the shape itself again, with its arrows
            return
        self._phase = 0
        self._clock.start()
        if field.modes:
            self.pages.setCurrentWidget(self.canvas)
            if self.warp_box.isChecked():
                self._redraw()
            else:
                self.warp_box.setChecked(True)  # reads the displacement and draws
        else:
            self.fixed_box.setChecked(True)
            self._want_range()
            self._shown()
        self._enable()

    def _shown(self) -> None:
        """Plan the animation's next picture, now that one is on the screen."""
        if not self.playing or self.busy:
            return
        left = 1000 // self.speed_box.value() - self._clock.elapsed()
        self._timer.start(max(LEAST_PAUSE_MS, left))

    def _advance(self) -> None:
        """Show the animation's next picture."""
        field = self.field
        if not self.playing or self.busy or field is None:
            return  # a frame being read plans the next one itself
        if not field.modes:
            if field.stem not in self.ranges:
                return  # the range found plans it
            self._clock.start()
            self.frame_box.setCurrentIndex(
                (self.frame_box.currentIndex() + 1) % self.frame_box.count()
            )
            return
        if self.scene is None or self.display.warp is None:
            self.play_button.setChecked(False)  # nothing to swing
            return
        self._clock.start()
        self._phase = (self._phase + 1) % SWING_PICTURES
        self.scene.swing(math.cos(2.0 * math.pi * self._phase / SWING_PICTURES))
        self._shown()

    # ------------------------------------------------------------------ video
    def _save_video(self) -> None:
        """Ask how to save a picture or the animation, and start it in the background."""
        field = self.field
        if field is None or self.results is None:
            return
        self.play_button.setChecked(False)
        check = self.canvas.graphics
        if check is not None and not check.ok:  # it draws with the same OpenGL
            self._tell(check.message(self.tr("Nor can a picture or a video be drawn.")))
            return
        dialog = VideoDialog(
            self,
            self.results.folder,
            field,
            self.frame_box.currentIndex(),
            self.speed_box.value(),
            plays=self.plays(field),
            solid=self._solid,
            turns=self.results.axisymmetric and self.display.section.kind == "none",
        )
        if not dialog.exec():
            return
        display = self.display
        section = display.section
        if dialog.turned:
            section = Section("turn")
        span = self.ranges.get(field.stem)
        if dialog.format == "picture":
            span = display.span
        camera = None
        # The presentation looks for a point of view that fills its shape, unless one was chosen.
        chosen = dialog.look == "plain" or (self.camera is not None and not dialog.turned)
        if self.canvas.plotter is not None and self._camera_set and chosen:
            seen = self.canvas.plotter.camera
            shown = self.canvas.plotter.window_size
            angle = view_angle(seen.view_angle, (shown[0], shown[1]), dialog.picture_size)
            camera = (*seen.position, *seen.focal_point, *seen.up, angle)
        self.video_row.start(
            replace(
                dialog.job,
                component=display.component,
                section=(section.kind, section.axis, section.fraction),
                warp=display.warp,
                arrows=display.arrows,
                streamlines=display.streamlines,
                equal_values=display.equal_values,
                unit=display.shown.unit,
                camera=camera,
                span=None
                if span is None
                else tuple((c, low, high) for c, (low, high) in span.limits.items()),
            )
        )
        self._enable()

    @property
    def _solid(self) -> bool:
        """Whether what is shown is a solid, and not a flat geometry or a slice."""
        kind = self.display.section.kind
        if kind in ("turn", "slice") or self.mesh is None:
            return kind == "turn"
        return bool(self.mesh.bounds[4] < self.mesh.bounds[5])

    def _video_saved(self, _outcome: VideoOutcome) -> None:
        self._enable()

    def _fixed_toggled(self, on: bool) -> None:
        if on:
            self._want_range()
        elif self.field is None or not self._few_bytes(self.field):
            self._stop_scan()
        self._redraw()

    def _want_range(self) -> None:
        """Start finding the range over all the instants, if it is not known.

        Only if it is asked for, or if there is little to read.
        """
        field = self.field
        if (
            field is None
            or self.results is None
            or not _has_instants(field)
            or field.stem in self.ranges
            or self._scanning == field.stem
            or not (self.fixed_box.isChecked() or self._few_bytes(field))
        ):
            return
        self._scanning = field.stem
        self._scan.start(
            field,
            dict(self._cache),
            self.results.plain_sides(field),
            named_nodes(self.results),
        )

    @staticmethod
    def _few_bytes(field: ResultField) -> bool:
        return _has_instants(field) and bytes_of(field) <= READ_AT_ONCE

    def _stop_scan(self) -> None:
        self._scanning = ""
        self._scan.stop()

    def _scanned(self, number: int, count: int, frame: Frame, mesh: Any) -> None:
        field = self.field
        if number != self._scan.number or field is None:
            return
        if self.fixed_box.isChecked():  # else nobody waits for it
            self._tell(
                self.tr("Reading all the steps for their range: {0} of {1}...").format(
                    count, len(field.frames)
                )
            )
        if (
            mesh is not None
            and frame.file not in self._cache
            and self._memory() + mesh.actual_memory_size <= MEMORY_KEPT_KIB
        ):
            self._cache[frame.file] = mesh

    def _range_found(self, number: int, answer: object) -> None:
        field = self.field
        if number != self._scan.number or field is None:
            return
        self._scanning = ""
        if isinstance(answer, FieldRange):
            self.ranges[field.stem] = answer
            if not self.fixed_box.isChecked():
                if self.mesh is not None and self.frame is not None and not self.finding:
                    self._say_values(field, self.frame, self.display)
                return
            self._redraw()
            if answer.problems:
                self._tell(self.tr("Left out: {0}").format("; ".join(answer.problems)))
            return
        if not self.fixed_box.isChecked():
            return  # the text says that only the step shown was read
        self.play_button.setChecked(False)
        with QSignalBlocker(self.fixed_box):
            self.fixed_box.setChecked(False)
        self._tell(str(answer))

    # ------------------------------------------------------------------ pages
    def _page_chosen(self, _index: int = 0) -> None:
        self._say()
        self._offer_groups()
        if self.pages.currentWidget() is self.probe_page:
            self.probe_page.refresh()
        if not self.busy:
            self._redraw()

    def _show_mode(self, row: Mapping[str, Any]) -> None:
        """Show the shape of the mode chosen in the table of the modes."""
        assert self.results is not None
        for index, field in enumerate(self.results.fields):
            same = (field.study, field.step, field.physics)
            if not field.modes or same != (row["study"], row["step"], row["physics"]):
                continue
            for place, frame in enumerate(field.frames):
                if frame.value == row["mode"]:
                    self.field_box.setCurrentIndex(index)
                    self.pages.setCurrentWidget(self.canvas)
                    self.frame_box.setCurrentIndex(place)
                    return

    # ------------------------------------------------------------------ drawing
    def _redraw(self, _value: object = None) -> None:
        self._offer_groups()
        field, frame = self.field, self.frame
        if field is None or frame is None or self.mesh is None:
            return
        self._timer.stop()  # what is drawn now plans the animation's next picture
        display = self.display
        self._say_values(field, frame, display)
        page = self.pages.currentWidget()
        if page is self.line_page:
            span = display.span
            limits = span.limits[display.component] if span is not None else None
            self.line_page.show_field(
                LineRequest(self.mesh, field, frame, display.component, limits, display.shown)
            )
            self._read_values()
            self.changed.emit()
            return  # it says when it is done
        if page is not self.canvas:
            self._read_values()
        elif not self._draw(field, display):
            self.changed.emit()
            return  # what is being found draws it
        self._shown()
        self.changed.emit()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt's name)
        """Draw again in the colours of a new palette (light or dark)."""
        super().changeEvent(event)
        if event.type() != QEvent.Type.PaletteChange or getattr(self, "scene", None) is None:
            return
        if not self.busy:  # else the frame does it once read
            self._redraw()

    def _marks(self, field: ResultField, display: Display) -> Marks | None:
        """Return the streamlines and equal values to draw; ``None`` while they are found.

        They are found in a thread: in a large mesh that takes seconds.
        """
        if not display.streamlines and not display.equal_values:
            self._find_nothing()
            return Marks()
        mesh = self.mesh
        # A scale of the displacement moves them, and does not change them.
        sought = Sought(mesh, field.stem, replace(display, warp=None, arrows=False))
        if self._found is not None and sought.same(self._found[0]):
            self._find_nothing()
            return self._found[1]
        if not sought.same(self._finding):
            self._finding = sought
            self._finder.request(lambda: find_marks(mesh, field, display))
        self._tell(self.tr("Drawing the lines..."))
        return None

    def _find_nothing(self) -> None:
        self._finding = None
        self._finder.drop()

    def _marks_found(self, number: int, answer: object) -> None:
        sought = self._finding
        if number != self._finder.number or sought is None:
            return  # something else is shown by now
        self._finding = None
        self._found = sought, answer if isinstance(answer, Marks) else Marks()
        self._redraw()
        if not isinstance(answer, Marks):
            self._tell(f"{type(answer).__name__}: {answer}")

    def _draw(self, field: ResultField, display: Display) -> bool:
        """Draw the picture; ``False`` when it waits for what is being found."""
        if self.scene is None:
            plotter = self.canvas.open()
            if plotter is None:
                self._read_values()
                return not self.comparison.on or self.comparison.told(display)
            self.scene = ResultsScene(plotter, max(letter_scale(self), 1.0))
            if plotter.iren is not None:  # none in a plotter without a window
                plotter.iren.add_observer("EndInteractionEvent", lambda *_: self.changed.emit())
                plotter.iren.add_observer("LeftButtonPressEvent", self._pressed)
                plotter.iren.add_observer("LeftButtonReleaseEvent", self._released)
        self.scene.paint = paint_of(self.palette())
        if self.playing and field.modes:
            # They do not move with the shape.
            display = replace(display, arrows=False, streamlines=False, equal_values=0)
        pair = self.comparison.ready(display) if self.comparison.on else None
        if self.comparison.on and pair is None:
            return False
        marks = self._marks(field, display) if pair is None else Marks()
        if marks is None:
            return False
        body = display.section.kind if display.section.kind in ("mirror", "turn") else ""
        if body != self._body:  # another shape: the point of view of the last would miss it
            self._body, self._camera_set = body, False
        if pair is not None:
            self.comparison.open(pair)
            self._draw_axes()
            self.comparison.draw(pair, keep_camera=self._camera_set, camera=self._camera_asked)
            self.comparison.tell(pair)
            self._camera_set, self._camera_asked = True, None
            return True
        self._draw_axes()
        self.scene.show(
            self.mesh,
            field,
            display,
            keep_camera=self._camera_set,
            camera=self._camera_asked,
            marks=marks,
            pins=self._read_values(),
        )
        self._camera_set, self._camera_asked = True, None
        return True

    def _draw_axes(self) -> None:
        """Draw the axes of the space and the scale, over the colour bar where it is wide."""
        assert self.scene is not None and self.mesh is not None and self.results is not None
        bounds = self.mesh.bounds
        flat = bounds[4] == bounds[5]
        turned = self.display.section.kind == "turn"
        names = ("x", "y", "z")[: 3 if not flat else 2 if bounds[2] != bounds[3] else 1]
        if self.results.axisymmetric:
            names = ("r", "z")
        self.framing.up = 1 if turned else 2  # the axis that it turns about is drawn upwards
        turns = turned or not flat
        plotter = self.comparison.corner if self.comparison.on else self.scene.plotter
        self.framing.show(plotter, names, self.scene.paint, turns=turns)
        under = (
            (0.0, 0.0) if self.comparison.on else (LONG + 2 * END_ROOM, BAR_HEIGHT + BAR_BOTTOM)
        )
        self.framing.compass.taken = under

    # ------------------------------------------------------------------ the run before
    def _compared(self, on: bool) -> None:
        """Pass to the two runs or back to the latest: what is only of one goes and comes back."""
        self.play_button.setChecked(False)
        for button in (
            self.save_view_button,
            self.report_button,
            self.check_button,
            self.video_button,
        ):
            button.setVisible(not on)
        if self.results is None:
            return
        if on:
            self.readings.forget()  # what was read is of one of the two; the place is kept
            self.show_page(self.canvas)
        if self.scene is not None and self.scene.camera_moved() is None:
            self._camera_set = False  # as from the start, with room for what is seen now
        self.status.setMinimumHeight(0)
        self._offer_groups()
        if not self.busy:  # else the frame does it once read
            self._redraw()

    def draw_again(self) -> None:
        """Draw what was being made ready."""
        if not self.busy:
            self._redraw()

    def say_problem(self, text: str) -> None:
        """Say under the picture what went wrong."""
        self._tell(text)

    def _frame(self) -> None:
        if self.scene is not None:
            self.scene.frame()

    # ------------------------------------------------------------------ values read
    @property
    def _swinging(self) -> bool:
        """Whether a mode is moving: a value has no place to stay at."""
        return self.playing and self.field is not None and self.field.modes

    def _read_values(self) -> tuple[Pin, ...]:
        """Read again at the place kept, and return the marks for the picture."""
        field = self.field
        if field is None or self.mesh is None or self.results is None:
            return ()
        if self.comparison.on:  # it would be of one of the two
            self.readings.forget()
            return ()
        pins = self.readings.refresh(self.mesh, field, self.display, self.results.manifest)
        self._offer_groups()  # the place is written by now
        return () if self._swinging else pins

    def _read_again(self) -> None:
        if self.busy or self.mesh is None:
            return  # the frame does it once read
        pins = self._read_values()
        if self.scene is not None and self.pages.currentWidget() is self.canvas:
            self.scene.pin(pins)

    def read_at(self, x: float, y: float) -> None:
        """Read the value under a point of the picture (VTK's display coordinates)."""
        off = self._swinging or self.comparison.on
        if self.scene is None or self.busy or self.mesh is None or off:
            return
        spot = self.scene.spot_at(x, y)
        if spot is not None:
            self.readings.take(spot)

    def probe_place(self) -> tuple[str, ...]:
        """Return the place read as the ``point`` of a probe; empty if none is read."""
        reading = self.readings.reading
        if reading is None or self.mesh is None or self.results is None:
            return ()
        space = self.results.space
        return probe_place(self.mesh, reading.spot, dimension(space) if space else 0)

    def _pressed(self, *_args: Any) -> None:
        x, y = self.canvas.plotter.iren.get_event_position()
        self._press = int(x), int(y)

    def _released(self, *_args: Any) -> None:
        x, y = self.canvas.plotter.iren.get_event_position()
        start, self._press = self._press, None
        if start is not None and max(abs(x - start[0]), abs(y - start[1])) <= CLICK_PX:
            self.read_at(x, y)

    def _say_values(self, field: ResultField, frame: Frame, display: Display) -> None:
        """Say how high and how low the field is, and where, so that it needs no picture.

        The tip has the range, with more digits, and the manifest's.
        """
        import numpy as np

        assert self.results is not None
        colours = values(self.mesh, field, display.component)
        shown = display.shown
        sign = unit_sign(shown.label(field.unit))
        unit = f" {sign}" if sign else ""
        known = colours[np.isfinite(colours)]
        ends = (float(known.min()), float(known.max())) if len(known) else (math.nan, math.nan)
        low, high = map(shown.value, ends)
        text = self.tr("{0}, {1}: {2}, {3:.6g} to {4:.6g}{5}").format(
            self.results.model,
            frame.label,
            field.title(display.component, shown.unit),
            low,
            high,
            unit,
        )
        if display.span is not None:
            whole = map(shown.value, display.span.limits[display.component])
            text += self.tr(". Over all steps: {0:.6g} to {1:.6g}{2}").format(*whole, unit)
        if field.minimum is not None and field.maximum is not None:
            which = self.tr("all components") if field.vector else self.tr("the field")
            text += self.tr(". Run manifest, last instant, {0}: {1:.6g} to {2:.6g}{3}").format(
                which, shown.value(field.minimum), shown.value(field.maximum), unit
            )
        spacing = ""
        if display.equal_values:
            ends = value_range(self.mesh, field, display)
            spacing = " " + self.tr("One equal value every {0:.4g}{1}.").format(
                (ends[1] - ends[0]) / (display.equal_values + 1), unit
            )
        if not display.section.plane:
            self.position_label.clear()
        else:
            axis = display.section.axis
            sides = self.mesh.bounds[2 * axis], self.mesh.bounds[2 * axis + 1]
            length = by_size("m", max(map(abs, sides)))
            where = length.value(plane_position(self.mesh, display.section))
            self.position_label.setText(
                f"{field.axes[axis]} = {where:.4g} {unit_sign(length.unit)}"
            )
        said = self._summary(field, frame, display) + spacing
        self._tell(*self.comparison.words(said, text))
        # A step with less to say leaves the picture its size, or it would jump as they play.
        room = self.status.heightForWidth(self.status.width())
        self.status.setMinimumHeight(max(self.status.minimumHeight(), room))

    def _summary(self, field: ResultField, frame: Frame, display: Display) -> str:
        """Return what the result says in words: of what is seen, and of all the steps."""
        picture = self.pages.currentWidget() is self.canvas
        cut = picture and display.section.plane
        part = self.tr("in the part shown") if cut else ""
        if not picture:  # the page shows a line or some places: not to be taken for them
            part = self.tr("in the whole geometry")
        bounds, shown = self.mesh.bounds, display.shown
        ends = self._ends_of(field, display.component, display.section if cut else None)
        said = summary_text(field, display.component, frame, ends, shown, bounds, part=part)
        if cut and ends is not None:
            low, high = value_range(self.mesh, field, replace(display, shown=SI))
            told = bar_text(field, ends, (low, high), shown, steps=display.span is not None)
            return f"{said} {told}".rstrip()
        if cut or not _has_instants(field):
            return said
        known = self.ranges.get(field.stem)
        return f"{said}\n{steps_text(field, display.component, known, shown, bounds)}"

    def _ends_of(
        self, field: ResultField, component: int | None, cut: Section | None
    ) -> Ends | None:
        """Return the ends of the frame, or of what a plane leaves of it, found once."""
        assert self.results is not None
        seen = (field.stem, component, cut)
        if self._ends is None or self._ends[0] is not self.mesh or self._ends[1] != seen:
            found = find_ends(
                self.mesh if cut is None else cut_of(self.mesh, cut),
                field.name,
                component,
                sides=self.results.plain_sides(field),
                named=named_nodes(self.results),
                bounds=None if cut is None else self.mesh.bounds,
                size_only=field.modes,
            )
            self._ends = self.mesh, seen, found
        return self._ends[2]

    def _tell(self, text: str, detail: str = "") -> None:
        """Write the line under the picture, and what else there is to know in its tip."""
        self.status.setText(text)
        self.status.setToolTip(detail)
        self.status.setAccessibleDescription(detail)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt's name)
        """Give the text under the picture the room that it needs at the new width."""
        self.status.setMinimumHeight(0)
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self.comparison.arrange)  # the figures have their size then


def _names(*boxes: QCheckBox) -> str:
    """Return the names of the boxes in use, as they are written."""
    used = (box.text().replace("&", "") for box in boxes if box.isChecked() and box.isEnabled())
    return ", ".join(used)


def _has_instants(field: ResultField) -> bool:
    """Whether the field changes over several instants (modes are not instants)."""
    return not field.modes and len(field.frames) > 1
