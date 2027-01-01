"""The pages beside the results' picture: a line plot, the probes and the run's tables.

None needs OpenGL. The slow parts (reading a probe file, sampling a large mesh) run in a worker
thread; only the latest request is shown.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QModelIndex, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model import views
from omphys_gui.model.language import tr
from omphys_gui.model.plots import (
    MASSES_TITLE,
    MODES_TITLE,
    Plot,
    ProbeData,
    ProbeSeries,
    Table,
    in_units,
    parse_point,
    probe_plot,
    probe_series,
    quantity_tables,
    read_probes,
)
from omphys_gui.model.results import Frame, ResultField, ResultsError, RunResults, TypeTitles
from omphys_gui.model.shown_units import SI, Measured, Scale, ShownUnits
from omphys_gui.model.units import Offer
from omphys_gui.qt.numbers import WholeBox
from omphys_gui.qt.panels import CompactBox, ShownUnitBox, with_file_name
from omphys_gui.qt.plot import PlotPanel, TablePanel, prepare_matplotlib
from omphys_gui.qt.workers import LatestTask
from omphys_gui.view3d.results import colour_limits, sample_line

Point = tuple[float, float, float]

LINE_POINTS = views.LINE_POINTS
"""Points along a line, unless it is a probe's, which has its own number."""

AXIS_ROLE = Qt.ItemDataRole.UserRole + 1
"""The axis that a line of the list follows through the middle, if it does."""

_PLACE = ("physics", "field", "study", "step")
"""What tells the field of a probe in the run's manifest."""


def _labelled(row: QHBoxLayout, text: str, widget: QWidget, stretch: int = 0) -> QLabel:
    label = QLabel(text, widget.parentWidget())
    label.setBuddy(widget)
    row.addWidget(label)
    row.addWidget(widget, stretch)
    return label


def _wide_box(parent: QWidget) -> QComboBox:
    """Return a box that does not ask for the width of its longest name."""
    return CompactBox(parent, 12)


@dataclass(frozen=True, slots=True)
class LineRequest:
    """What the line page plots: a frame, the component and the vertical axis' ends, in SI.

    ``shown`` is the unit of the plot.
    """

    mesh: Any
    field: ResultField
    frame: Frame
    component: int | None
    limits: tuple[float, float] | None = None
    shown: Scale = SI


class LinePage(QWidget):
    """The field shown, along a segment.

    Signals
    -------
    done()
        The plot (or why there is none) is shown.
    """

    done = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.line_box = _wide_box(self)
        self.start_edit = QLineEdit(self)
        self.end_edit = QLineEdit(self)
        self.points_box = WholeBox(self)
        self.points_box.setRange(2, 10001)
        self.points_box.setValue(LINE_POINTS)
        self.points_box.setKeyboardTracking(False)
        for widget, name in (
            (self.line_box, self.tr("Line plotted")),
            (self.start_edit, self.tr("Start of the line")),
            (self.end_edit, self.tr("End of the line")),
            (self.points_box, self.tr("Points along the line")),
        ):
            widget.setAccessibleName(name)
        for edit in (self.start_edit, self.end_edit):
            edit.setToolTip(self.tr("x, y, z in m, or with a unit: 0, 50 mm, 0"))
        self.panel = PlotPanel(self, self.tr("Plot over the line"))
        row = QHBoxLayout()
        _labelled(row, self.tr("Line"), self.line_box, 2)
        _labelled(row, self.tr("from"), self.start_edit, 1)
        _labelled(row, self.tr("to"), self.end_edit, 1)
        _labelled(row, self.tr("Points"), self.points_box)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(row)
        layout.addWidget(self.panel, 1)
        self.line_box.currentIndexChanged.connect(self._line_chosen)
        self.start_edit.editingFinished.connect(self._ends_typed)
        self.end_edit.editingFinished.connect(self._ends_typed)
        self.points_box.valueChanged.connect(self._sample)
        self._results: RunResults | None = None
        self._request: LineRequest | None = None
        self._typed = ("", "")
        self._limits: tuple[float, float] | None = None
        self._shown = SI
        self._asked: views.View | None = None
        self._task = LatestTask("omphys-line", self)
        self._task.finished.connect(self._sampled)

    def open(self, results: RunResults | None) -> None:
        """Start with another run (its lines are listed with its first frame)."""
        self._results = results
        self._request = self._asked = None
        self._task.drop()
        with QSignalBlocker(self.line_box):
            self.line_box.clear()
        for edit in (self.start_edit, self.end_edit):
            edit.clear()
        self.panel.show_message(self.tr("No field to plot."))
        if results is not None:
            self.panel.folder = results.folder

    def show_field(self, request: LineRequest) -> None:
        """Plot a frame along the line chosen; ``done`` follows."""
        self._request = request
        if self.line_box.count() == 0:
            self._list_lines(request.mesh)
        if self._asked is not None:
            self._set_line(self._asked)
            self._asked = None
        self.panel.file_name = f"{request.field.stem}_line.csv"
        self._sample()

    def show_nothing(self) -> None:
        """Take the plot away: no field is chosen."""
        self._request = self._asked = None
        self._task.drop()
        self.panel.show_message(self.tr("No field to plot."))

    def ask(self, view: views.View) -> None:
        """Plot the next field over the line of a view."""
        self._asked = view

    def as_view(self) -> dict[str, Any] | None:
        """Return the line as a view has it; ``None`` when its ends are not points."""
        found: dict[str, Any] = {"points": self.points_box.value()}
        found["as_table"] = self.panel.table_button.isChecked()
        if (axis := self.line_box.currentData(AXIS_ROLE)) is not None:
            return {"along": axis, **found}
        try:
            ends = parse_point(self.start_edit.text()), parse_point(self.end_edit.text())
        except ResultsError:
            return None
        start, end = ([f"{v:.12g} m" for v in point] for point in ends)
        return {"from": start, "to": end, **found}

    def _set_line(self, view: views.View) -> None:
        place = self.line_box.findData(view.get("along"), AXIS_ROLE) if view.get("along") else -1
        last = self.line_box.count() - 1  # between two points
        with QSignalBlocker(self.line_box):
            self.line_box.setCurrentIndex(last if place < 0 else place)
        self._fill()
        if view.get("from") and view.get("to"):
            self.start_edit.setText(", ".join(map(str, view["from"])))
            self.end_edit.setText(", ".join(map(str, view["to"])))
            self._typed = self.start_edit.text(), self.end_edit.text()
        with QSignalBlocker(self.points_box):
            self.points_box.setValue(int(view.get("points", LINE_POINTS)))
        self.panel.table_button.setChecked(bool(view.get("as_table")))

    def shutdown(self) -> None:
        """Stop working (when the window closes)."""
        self._task.shutdown()

    def _list_lines(self, mesh: Any) -> None:
        """Offer the axes through the middle of the geometry and the run's line probes."""
        assert self._results is not None
        results = self._results
        lines: list[tuple[str, tuple[Point, Point, int] | None]] = []
        followed: dict[str, str] = {}
        for axis in range(3):
            if (ends := views.axis_ends(mesh.bounds, axis)) is not None:
                text = self.tr("Along {0}, through the middle").format(results.axes[axis])
                followed[text] = "xyz"[axis]
                lines.append((text, (*ends, LINE_POINTS)))
        # The longest one first: a beam is looked at along its axis.
        lines.sort(key=lambda line: -max(b - a for a, b in zip(*line[1][:2], strict=True)))  # type: ignore[index]
        names = []
        for entry in results.manifest.get("probes") or ():
            if entry.get("kind") == "line" and entry.get("probe") not in names:
                names.append(entry["probe"])
                text = self.tr("Probe {0}").format(entry["probe"])
                start, end = _point(entry["from"]), _point(entry["to"])
                lines.append((text, (start, end, int(entry["points"]))))
        lines.append((self.tr("Between two points"), None))
        with QSignalBlocker(self.line_box):
            for place, (text, data) in enumerate(lines):
                self.line_box.addItem(text, data)
                self.line_box.setItemData(place, followed.get(text), AXIS_ROLE)
        self._fill()

    def _fill(self) -> None:
        """Write the ends of the line chosen in the boxes."""
        data = self.line_box.currentData()
        if data is None:
            return
        start, end, points = data
        self.start_edit.setText(_write(start))
        self.end_edit.setText(_write(end))
        self._typed = self.start_edit.text(), self.end_edit.text()
        with QSignalBlocker(self.points_box):
            self.points_box.setValue(points)

    def _line_chosen(self, _index: int = 0) -> None:
        self._fill()
        self._sample()

    def _ends_typed(self) -> None:
        typed = self.start_edit.text(), self.end_edit.text()
        if typed == self._typed:  # only the focus went away
            return
        self._typed = typed
        with QSignalBlocker(self.line_box):
            self.line_box.setCurrentIndex(self.line_box.count() - 1)
        self._sample()

    def _sample(self, _value: int = 0) -> None:
        request = self._request
        if request is None:
            return
        try:
            start, end = parse_point(self.start_edit.text()), parse_point(self.end_edit.text())
        except ResultsError as error:
            self._task.drop()
            self.panel.show_message(str(error))
            self.done.emit()
            return
        self._limits, self._shown = request.limits, request.shown
        mesh = request.mesh.copy(deep=False)  # VTK keeps its search tables in the mesh
        points = self.points_box.value()

        def sample() -> Plot:
            prepare_matplotlib()
            return sample_line(
                mesh,
                request.field,
                request.component,
                start,
                end,
                points,
                request.frame.label,
            )

        self._task.request(sample)

    def _sampled(self, number: int, answer: object) -> None:
        if number != self._task.number:
            return
        if isinstance(answer, Plot):
            limits = None
            if self._limits is not None:
                low, high = map(self._shown.value, self._limits)
                limits = colour_limits(low, high, self._shown.shift)
            self.panel.show_plot(in_units(answer, self._shown), limits)
        else:
            self.panel.show_message(str(answer))
        self.done.emit()


def _point(values: Any) -> Point:
    x, y, z = [*(float(v) for v in values), 0.0, 0.0][:3]
    return x, y, z


def _write(point: Point) -> str:
    return ", ".join(f"{v:.12g}" for v in point)


class ProbePage(QWidget):
    """The run's probes: the points over time, or a line at one instant.

    Signals
    -------
    shown(str)
        A plot is there; the text says where it is not at the time that a view asked for.
    """

    shown = Signal(str)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.series_box = _wide_box(self)
        self.series_box.setAccessibleName(self.tr("Probes plotted"))
        self.time_box = CompactBox(self)
        self.time_box.setAccessibleName(self.tr("Instant of the line plotted"))
        self.panel = PlotPanel(self, self.tr("Plot of the probes"))
        row = QHBoxLayout()
        _labelled(row, self.tr("Probes"), self.series_box, 2)
        _labelled(row, self.tr("At"), self.time_box, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(row)
        layout.addWidget(self.panel, 1)
        self.series_box.currentIndexChanged.connect(self._read)
        self.time_box.currentIndexChanged.connect(self._plot)
        self._series: tuple[ProbeSeries, ...] = ()
        self._data: ProbeData | None = None
        self._file: Path | None = None
        self._titles: TypeTitles | None = None
        self.units = ShownUnits()
        """The unit of each field, which the owner of the page sets."""
        self._results: RunResults | None = None
        self._asked: views.View | None = None
        self._task = LatestTask("omphys-probes", self)
        self._task.finished.connect(self._loaded)

    def set_titles(self, titles: TypeTitles) -> None:
        """Call each physics by the title of its type, also in the probes already listed."""
        self._titles = titles
        if self._results is not None:
            self._series = probe_series(self._results, titles)
            for index, series in enumerate(self._series):
                self.series_box.setItemText(index, series.label)

    def open(self, results: RunResults | None) -> None:
        """List a run's probes; their file is read when the page is looked at."""
        self._task.drop()
        self._data = self._file = self._asked = None
        self._results = results
        self._series = probe_series(results, self._titles) if results is not None else ()
        with QSignalBlocker(self.series_box):
            self.series_box.clear()
            self.series_box.addItems([s.label for s in self._series])
            for index, series in enumerate(self._series):
                names = [str(series.entries[0].get(key) or "") for key in ("physics", "field")]
                tip = with_file_name("", ", ".join(filter(None, names)))
                self.series_box.setItemData(index, tip, Qt.ItemDataRole.ToolTipRole)
        with QSignalBlocker(self.time_box):
            self.time_box.clear()
        self.series_box.setEnabled(bool(self._series))
        self.time_box.setEnabled(False)
        if results is not None:
            self.panel.folder = results.folder
        self.panel.show_message(
            self.tr("The run has no probes. Add one to the model, in Results.")
        )
        if self.isVisible():
            self.refresh()

    def show_units(self) -> None:
        """Plot again: a unit was chosen."""
        if self._data is not None:
            self._plot()

    def refresh(self) -> None:
        """Read what the page shows, unless it is there already (when it is looked at)."""
        if self._series and self._data is None:
            self._read()

    def choose(self, view: views.View) -> None:
        """Plot the probes of a view.

        Raises
        ------
        ViewGoneError
            If the run does not have them.
        """
        found = views.find_probes(view, self._series)
        self._asked = view
        self.panel.table_button.setChecked(bool(view.get("as_table")))
        with QSignalBlocker(self.series_box):
            self.series_box.setCurrentIndex(found)
        self._read()

    def as_view(self) -> dict[str, Any] | None:
        """Return the plot as a view has it; ``None`` when there is none."""
        series, data = self.series, self._data
        if series is None or data is None or self.panel.plot is None:
            return None
        entry = series.entries[0]
        alike = [
            s.entries[0]
            for s in self._series
            if all(s.entries[0].get(k) == entry.get(k) for k in ("physics", "field"))
        ]
        view: dict[str, Any] = {"type": views.PROBES, "field": entry.get("field")}
        view["physics"] = entry.get("physics")
        if len({e.get("study") for e in alike}) > 1:
            view["study"] = entry.get("study")
        if len({e.get("step") for e in alike if e.get("study") == entry.get("study")}) > 1:
            view["step"] = entry.get("step")
        if series.components > 1:
            view["component"] = views.AXES[series.component]
        if series.line:
            view["probe"] = str(entry.get("probe"))
            view |= views.time_of(data.times, self.time_box.currentIndex())
        view["as_table"] = self.panel.table_button.isChecked()
        return view

    def shutdown(self) -> None:
        """Stop working (when the window closes)."""
        self._task.shutdown()

    @property
    def series(self) -> ProbeSeries | None:
        """The probes chosen."""
        index = self.series_box.currentIndex()
        return self._series[index] if 0 <= index < len(self._series) else None

    def _read(self, _index: int = 0) -> None:
        series = self.series
        if series is None:
            return
        if self._data is not None and series.file == self._file:
            self._offer_times()
            self._plot()
            return
        self._data, self._file = None, series.file
        self.panel.show_message(self.tr("Reading the probes..."))

        def read() -> ProbeData:
            prepare_matplotlib()
            return read_probes(series)

        self._task.request(read)

    def _loaded(self, number: int, answer: object) -> None:
        if number != self._task.number:
            return
        if not isinstance(answer, ProbeData):
            self.panel.show_message(str(answer))
            return
        self._data = answer
        self._offer_times()
        self._plot()

    def _offer_times(self) -> None:
        assert self._data is not None
        texts = [f"t = {t:.6g} s" for t in self._data.times]
        if len(texts) == 1:
            texts = [self.tr("the only instant")]
        now = [self.time_box.itemText(i) for i in range(self.time_box.count())]
        if now != texts:
            with QSignalBlocker(self.time_box):
                self.time_box.clear()
                self.time_box.addItems(texts)
                self.time_box.setCurrentIndex(len(texts) - 1)
        series = self.series
        self.time_box.setEnabled(series is not None and series.line and len(texts) > 1)

    def _go_to_time(self) -> str:
        """Go to the time that a view asked for; say what is not as it asked."""
        view, self._asked = self._asked, None
        if view is None or self._data is None or self.series is None or not self.series.line:
            return ""
        try:
            instant = views.find_time(view, self._data.times)
        except views.ViewGoneError as gone:
            return str(gone)
        with QSignalBlocker(self.time_box):
            self.time_box.setCurrentIndex(instant.index)
        return instant.note

    def _plot(self, _index: int = 0) -> None:
        series, data = self.series, self._data
        if series is None or data is None:
            return
        note = self._go_to_time()
        self.panel.file_name = f"{series.file.stem if series.file else 'probes'}_plot.csv"
        try:
            plot = probe_plot(series, data, self.time_box.currentIndex())
            entry = series.entries[0]
            shown = self.units.of(str(entry.get("physics")), str(entry.get("field")), series.unit)
            self.panel.show_plot(in_units(plot, shown))
        except ResultsError as error:
            self.panel.show_message(str(error))
        self.shown.emit(note)


class QuantityPage(QWidget):
    """The manifest's tables: boundary and region quantities, modes, probe ranges.

    Signals
    -------
    mode_chosen(object)
        A mode's row was activated (double click, Enter): the row, by column name.
    unit_chosen(object, str)
        A unit was chosen: the :class:`.Measured` quantity and the unit, empty for the automatic.
    """

    mode_chosen = Signal(object)
    unit_chosen = Signal(object, str)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.table_box = _wide_box(self)
        self.table_box.setAccessibleName(self.tr("Table shown"))
        self.panel = TablePanel(self, self.tr("Quantities of the run"))
        row = QHBoxLayout()
        _labelled(row, self.tr("Table"), self.table_box, 1)
        self.quantity_box = _wide_box(self)
        self.quantity_box.setAccessibleName(self.tr("Quantity to choose the unit of"))
        self.quantity_box.currentIndexChanged.connect(lambda _index: self._list_units())
        self.quantity_label = _labelled(row, self.tr("Unit of"), self.quantity_box, 1)
        self.unit_box = ShownUnitBox(self)
        self.unit_box.chosen.connect(self._unit_chosen)
        row.addWidget(self.unit_box)
        row.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(row)
        layout.addWidget(self.panel, 1)
        self.table_box.currentIndexChanged.connect(self._show)
        self.panel.table_view.activated.connect(self._activated)
        self._tables: tuple[Table, ...] = ()
        self._quantities: tuple[tuple[str, Measured], ...] = ()
        self._results: RunResults | None = None
        self.units = ShownUnits()
        """The unit of each field, which the owner of the page sets."""

    def open(self, results: RunResults | None) -> None:
        """Show a run's tables."""
        self._results = results
        self._tables = self._read()
        if results is not None:
            self.panel.folder = results.folder
        with QSignalBlocker(self.table_box):
            self.table_box.clear()
            self.table_box.addItems([t.title for t in self._tables])
        self.table_box.setEnabled(bool(self._tables))
        self._show()

    def _read(self) -> tuple[Table, ...]:
        if self._results is None:
            return ()
        return quantity_tables(self._results.manifest, self.units)

    def show_units(self) -> None:
        """Show the tables again: a unit was chosen."""
        self._tables = self._read()
        self._show()

    @property
    def chosen(self) -> str:
        """Which table is shown, by its name in the model file; empty for none."""
        index = self.table_box.currentIndex()
        return self._tables[index].key if index >= 0 else ""

    def choose(self, key: str) -> None:
        """Show a table by that name.

        Raises
        ------
        ViewGoneError
            If the run does not have it.
        """
        keys = [table.key for table in self._tables]
        if key not in keys:
            raise views.ViewGoneError(self.tr("These results do not have this table."))
        self.table_box.setCurrentIndex(keys.index(key))

    def _show(self, _index: int = 0) -> None:
        index = self.table_box.currentIndex()
        if index < 0:
            self._list_quantities(())
            self.panel.show_message(self.tr("The run manifest has no quantities."))
            return
        table = self._tables[index]
        self._list_quantities(table.quantities)
        self.panel.file_name = f"{table.title.lower().replace(',', '').replace(' ', '_')}.csv"
        note = self.tr("From the run manifest.")
        if table.title in (tr(MODES_TITLE), tr(MASSES_TITLE)):
            note += self.tr(" Double-click a mode to see its shape.")
        self.panel.show_table(table, note)

    def _list_quantities(self, quantities: tuple[tuple[str, Measured], ...]) -> None:
        """List what the table has in a unit that can be another; the one listed stays."""
        before = self.quantity_box.currentText()
        self._quantities = quantities
        with QSignalBlocker(self.quantity_box):
            self.quantity_box.clear()
            self.quantity_box.addItems([name for name, _ in quantities])
            self.quantity_box.setCurrentIndex(max(self.quantity_box.findText(before), 0))
        self.quantity_box.setVisible(bool(quantities))
        self.quantity_label.setVisible(bool(quantities))
        self._list_units()

    def _list_units(self) -> None:
        index = self.quantity_box.currentIndex()
        if not 0 <= index < len(self._quantities):
            self.unit_box.show_units(Offer(()), "")
            return
        what = self._quantities[index][1]
        self.unit_box.show_units(self.units.offer(what), self.units.scale(what).unit)

    def _unit_chosen(self, unit: str) -> None:
        self.unit_chosen.emit(self._quantities[self.quantity_box.currentIndex()][1], unit)

    def _activated(self, index: QModelIndex) -> None:
        table = self.panel.table
        if table is not None and table.title in (tr(MODES_TITLE), tr(MASSES_TITLE)):
            self.mode_chosen.emit(dict(zip(table.header, table.rows[index.row()], strict=True)))
