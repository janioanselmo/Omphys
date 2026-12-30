"""The sweep's page: its points while they are solved, then their results, table and plot."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from PySide6.QtCore import QModelIndex, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.results import MANIFEST_FILE
from omphys_gui.model.shown_units import Measured, ShownUnits
from omphys_gui.model.sweep import (
    FAILED,
    SweepPlot,
    SweepPoint,
    SweepResults,
    SweepRun,
    in_shown_units,
    open_sweep,
    quantities_of,
    status_words,
    sweep_manifest,
    sweep_plot,
)
from omphys_gui.model.units import Offer, display_unit, unit_sign
from omphys_gui.qt.focus import follow_reading_order
from omphys_gui.qt.panels import CompactBox, ShownUnitBox
from omphys_gui.qt.plot import PlotPanel, TablePanel
from omphys_gui.qt.unit_settings import choose_unit, chosen_units
from omphys_runner.progress import ProgressEvent

ROWS_SHOWN = 3
"""Rows of the table that stay visible in a small window."""

REFRESH_MS = 200
"""The table of a sweep going on is drawn again at most this often."""


class SweepPanel(QWidget):
    """The points of a sweep, and one result plotted against one parameter.

    Parameters
    ----------
    parent : QWidget, optional
        The owner.
    random : bool, optional
        Whether the points are the samples of a study: they are then not joined by a line.

    Signals
    -------
    point_requested(object)
        The user asked for a point's own results: its folder, a ``Path``.
    units_changed()
        A unit was chosen, which holds for the other views too.
    """

    point_requested = Signal(object)
    units_changed = Signal()

    def __init__(self, parent: QWidget | None = None, *, random: bool = False) -> None:
        super().__init__(parent)
        self._random = random
        self.setAccessibleName(self.tr("Samples") if random else self.tr("Sweep"))
        self.results: SweepResults | None = None
        """The finished sweep shown, in SI units."""
        self.shown: SweepResults | None = None
        """The same, in the units that it is shown in."""
        self._quantities: dict[str, Measured] = {}
        self.run: SweepRun | None = None
        """The sweep going on (or that ended without a summary)."""
        self.plotted: SweepPlot | None = None
        self._place: Callable[[str], Path] = Path
        self._jobs = 1
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self._refresh)

        self.table = TablePanel(self, self.tr("Points of the sweep"))
        self.table.file_name = "sweep.csv"
        self.table.table_view.verticalHeader().hide()  # it counts from 1, the points from 0
        self.table.table_view.activated.connect(self._activated)
        self.table.table_view.clicked.connect(self._clicked)
        self.table.table_view.setMinimumHeight(ROWS_SHOWN * self.fontMetrics().height() * 2)
        self.open_button = QPushButton(self.tr("Open &point"), self)
        self.open_button.setToolTip(
            self.tr("Show the chosen point's own results (or double click on it)")
        )
        self.open_button.clicked.connect(
            lambda _checked=False: self._activated(self.table.table_view.currentIndex())
        )
        self.table.buttons.insertWidget(1, self.open_button)

        self.plot = PlotPanel(self, self.tr("A result of the sweep against a parameter"))
        self.plot.file_name = "sweep_plot.csv"
        self.plot.point_chosen.connect(self._plot_point)
        self.result_box = _combo(self, self.tr("Result plotted"), 8)
        self.against_box = _combo(self, self.tr("Parameter of the horizontal axis"))
        self.curves_box = _combo(self, self.tr("Parameter with a curve for each value"))
        self.fixed_boxes: dict[str, QComboBox] = {}
        """For each other parameter, the value kept."""
        self.result_box.activated.connect(lambda _index: self._draw())
        self.against_box.activated.connect(lambda _index: self._choose_axes())
        self.curves_box.activated.connect(lambda _index: self._choose_axes(keep_curves=True))
        controls = QHBoxLayout()
        self.units = ShownUnits()
        self.unit_box, self.against_unit_box = ShownUnitBox(self), ShownUnitBox(self)
        self.against_unit_box.setAccessibleName(self.tr("Unit of the parameter"))
        self.unit_box.chosen.connect(lambda unit: self._unit_chosen(self.result_box, unit))
        self.against_unit_box.chosen.connect(
            lambda unit: self._unit_chosen(self.against_box, unit)
        )
        for text, box, unit_box in (
            (self.tr("Plot"), self.result_box, self.unit_box),
            (self.tr("against"), self.against_box, self.against_unit_box),
            (self.tr("curves by"), self.curves_box, None),
        ):
            controls.addWidget(_label(text, box))
            controls.addWidget(box, 2 if box is self.result_box else 0)
            if unit_box is not None:
                controls.addWidget(unit_box)
        self._fixed_row = QHBoxLayout()
        self.plot_area = QWidget(self)
        lower = QVBoxLayout(self.plot_area)
        lower.setContentsMargins(0, 0, 0, 0)
        lower.addLayout(controls)
        lower.addLayout(self._fixed_row)
        lower.addWidget(self.plot, 1)
        splitter = QSplitter(Qt.Orientation.Vertical, self)
        splitter.addWidget(self.table)
        splitter.addWidget(self.plot_area)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(splitter)
        self.clear()

    # ------------------------------------------------------------------ what it shows
    @property
    def points(self) -> tuple[SweepPoint, ...]:
        """The points shown, in the order of the table."""
        if self.results is not None:
            return self.results.points
        return tuple(self.run.points) if self.run is not None else ()

    def clear(self) -> None:
        """Show no sweep."""
        self._timer.stop()
        self.results = self.shown = self.run = self.plotted = None
        self.plot_area.setVisible(False)
        self.open_button.setEnabled(False)
        self.table.show_message(
            self.tr("No samples yet.") if self._random else self.tr("No sweep yet.")
        )

    def begin(self, place: Callable[[str], Path], jobs: int = 1) -> None:
        """Follow a sweep that starts.

        ``place`` gives where a folder of its events is here; ``jobs`` points are solved at once.
        """
        self.clear()
        self._jobs = jobs
        self.run = SweepRun()
        self._place = place
        self.table.note.setText(self.tr("Starting the engine..."))

    def update_run(self, event: ProgressEvent) -> None:
        """Take a progress event of the sweep going on."""
        if self.run is not None and self.run.update(event) and not self._timer.isActive():
            self._timer.start()

    def end(self) -> None:
        """Mark the points the engine was at when it ended as not finished."""
        if self.run is not None:
            self.run.stop()
            self._refresh()

    def open(self, path: Path) -> SweepResults:
        """Show a finished sweep: its ``sweep.json`` or its folder.

        Raises
        ------
        ResultsError
            If it cannot be read.
        """
        results = open_sweep(path)
        self.clear()
        self.results = results
        self.open_button.setEnabled(True)
        self.table.folder = self.plot.folder = results.folder
        self.units.follow(sweep_manifest(results))
        self._quantities = quantities_of(results)
        self._fill_table()
        self._fill(self.result_box, [name for name, _ in results.columns])
        self._fill(self.against_box, [name for name, _ in results.parameters])
        self.plot_area.setVisible(bool(results.columns))
        # The last parameter varies fastest: with two, the first gives the curves.
        self.against_box.setCurrentIndex(self.against_box.count() - 1)
        self._choose_axes()
        return results

    def _fill_table(self) -> None:
        """Show the points in the units wanted now."""
        assert self.results is not None
        self.units.restore(chosen_units())
        self.shown = in_shown_units(self.results, self.units)
        hint = self.tr("Double click on a point to open its results.")
        self.table.show_table(self.shown.table(), " ".join((*self.shown.notes, hint)))

    def show_units(self) -> None:
        """Show every value again, in the units wanted now."""
        if self.results is None:
            return
        kept = {name: box.currentIndex() for name, box in self.fixed_boxes.items()}
        self._fill_table()
        self._choose_axes(keep_curves=True, fixed=kept)

    def _unit_chosen(self, box: QComboBox, unit: str) -> None:
        choose_unit(self._quantities[str(box.currentData())], unit, self.units)
        self.units_changed.emit()
        self.show_units()

    def _list_units(self) -> None:
        for box, unit_box in (
            (self.result_box, self.unit_box),
            (self.against_box, self.against_unit_box),
        ):
            what = self._quantities.get(str(box.currentData()))
            if what is None:
                unit_box.show_units(Offer(()), "")
                continue
            unit_box.show_units(self.units.offer(what), self.units.scale(what).unit)

    def _refresh(self) -> None:
        run = self.run
        if run is None:
            return
        self._timer.stop()
        self.open_button.setEnabled(bool(run.points))
        self.table.update_table(run.table())
        ended = sum(p.status in ("done", "skipped", FAILED) for p in run.points)
        failed = sum(p.status == FAILED for p in run.points)
        text = self.tr("{0} of {1} points solved").format(ended - failed, len(run.points))
        if failed:
            text += self.tr(", {0} failed").format(failed)
        if self._jobs > 1 and ended < len(run.points):
            text += self.tr("; {0} at a time, each shown when it ends").format(self._jobs)
        self.table.note.setText(text)

    # ------------------------------------------------------------------ plot
    def _fill(self, box: QComboBox, names: list[str]) -> None:
        with QSignalBlocker(box):
            box.clear()
            for name in names:
                box.addItem(name, name)

    def _choose_axes(
        self, *, keep_curves: bool = False, fixed: Mapping[str, int] | None = None
    ) -> None:
        """Offer the parameters left for the curves, and a value for each one after that."""
        sweep = self.shown
        if sweep is None:
            return
        against = self.against_box.currentData()
        others = [name for name, _ in sweep.parameters if name != against]
        if not keep_curves:
            with QSignalBlocker(self.curves_box):
                self.curves_box.clear()
                if not sweep.paired:
                    for name in others:
                        self.curves_box.addItem(name, name)
                self.curves_box.addItem(self.tr("(one curve)"), None)
                self.curves_box.setCurrentIndex(0)
        while self._fixed_row.count():
            item = self._fixed_row.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self.fixed_boxes = {}
        rest = [n for n in others if n != self.curves_box.currentData() and not sweep.paired]
        for name in rest:
            box = _combo(self, self.tr("Value of {0}").format(name))
            for value in sweep.values(name):
                box.addItem(f"{value:.6g}", value)
            box.setCurrentIndex((fixed or {}).get(name, 0))
            box.activated.connect(lambda _index: self._draw())
            unit = dict(sweep.parameters)[name]
            label = f"{name} [{unit_sign(display_unit(unit))}]" if unit else name
            self._fixed_row.addWidget(_label(label, box))
            self._fixed_row.addWidget(box)
            self.fixed_boxes[name] = box
        follow_reading_order(self.plot_area)
        self._draw()

    def _draw(self) -> None:
        sweep, result = self.shown, self.result_box.currentData()
        if sweep is None or result is None:
            return
        self._list_units()
        fixed = {name: float(box.currentData()) for name, box in self.fixed_boxes.items()}
        self.plotted = sweep_plot(
            sweep,
            result,
            self.against_box.currentData(),
            self.curves_box.currentData(),
            fixed,
            joined=not self._random,
        )
        self.plot.show_plot(self.plotted.plot)

    # ------------------------------------------------------------------ points
    def _activated(self, index: QModelIndex) -> None:
        if index.isValid() and index.row() < len(self.points):
            self.open_point(self.points[index.row()])

    def _clicked(self, index: QModelIndex) -> None:
        """Say why a failed point failed."""
        if index.isValid() and self.points[index.row()].status == FAILED:
            self.open_point(self.points[index.row()])

    def _plot_point(self, curve: int, place: int) -> None:
        point = self.plotted.points[curve][place] if self.plotted is not None else None
        if point is not None:
            self.open_point(point)

    def open_point(self, point: SweepPoint) -> None:
        """Ask for a point's results, or say why it has none."""
        if point.status == FAILED:
            why = "; ".join(point.problems) or self.tr("the engine did not say why")
            self.table.note.setText(self.tr("Point {0} failed: {1}").format(point.index, why))
            return
        results = self.results
        folder = results.folder_of(point) if results is not None else self._place(point.folder)
        if not (folder / MANIFEST_FILE).is_file():
            self.table.note.setText(
                self.tr("Point {0} has no results yet ({1}).").format(
                    point.index, status_words().get(point.status, point.status)
                )
            )
            return
        self.point_requested.emit(folder)


def _label(text: str, box: QComboBox) -> QLabel:
    label = QLabel(text, box.parentWidget())
    label.setBuddy(box)
    return label


def _combo(parent: QWidget, name: str, letters: int = 3) -> CompactBox:
    box = CompactBox(parent, letters)
    box.setAccessibleName(name)
    return box
