"""The sensitivity study's page: its file as a form, its samples and its indices (ADR 0058)."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model import uq
from omphys_gui.model.document import DocumentError, ModelDocument
from omphys_gui.model.results import SWEEP_FILE, ResultsError
from omphys_gui.model.shown_units import SI, Measured, Scale, ShownUnits
from omphys_gui.model.units import Offer, pointed
from omphys_gui.model.uq import MORRIS, SOBOL, Bars, StudyResults, StudyState, Uncertain
from omphys_gui.model.validation import Finding
from omphys_gui.qt.numbers import WholeBox
from omphys_gui.qt.panels import SEVERITY_MARKS, CompactBox, ShownUnitBox
from omphys_gui.qt.plot import Note, PlotPanel
from omphys_gui.qt.sweep import SweepPanel
from omphys_gui.qt.unit_settings import choose_unit, chosen_units
from omphys_gui.qt.workers import LatestTask
from omphys_runner.progress import ProgressEvent

CHECK_MS = 300
"""Wait after the last edit before the study is checked."""

MOST_SAMPLES = 10_000
"""The end of the samples' box; how many runs are too many is for the check to say."""

MOST_GROUPS = 15
"""Parameters drawn at most, the most important ones; the table has them all."""

ROWS_SHOWN = 8
"""Parameters the form shows without a scroll bar of their own."""

_COLUMNS = ("min", "max", "mean", "std")


class SamplesBox(WholeBox):
    """The number of samples: for ``sobol`` the arrows go from a power of 2 to the next."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.powers = False
        self.setRange(2, MOST_SAMPLES)

    def stepBy(self, steps: int) -> None:  # noqa: N802 (Qt's name)
        """Go up or down."""
        if not self.powers:
            super().stepBy(steps)
            return
        value = self.value()
        for _ in range(abs(steps)):
            value = 1 << value.bit_length() if steps > 0 else 1 << ((value - 1).bit_length() - 1)
        self.setValue(value)


class StudyEditor(QWidget):
    """The study file as a form: method, samples, distributions and results.

    Each change is one edit of the file's text, whose comments stay.

    Signals
    -------
    edited()
        The study changed.
    failed(str)
        Why an edit could not be made.
    """

    edited = Signal()
    failed = Signal(str)

    def __init__(self, model: Callable[[], ModelDocument], parent: QWidget) -> None:
        super().__init__(parent)
        self._model = model
        self.study: ModelDocument | None = None
        self._inputs: tuple[Uncertain, ...] = ()

        self.method = CompactBox(self, 20)
        self.method.addItem(self.tr("Morris: which parameters matter"), MORRIS)
        self.method.addItem(self.tr("Sobol: how much each one explains"), SOBOL)
        self.method.activated.connect(self._method_chosen)
        self.samples = SamplesBox(self)
        self.samples.setToolTip(
            self.tr("Morris: usually 10 to 50. Sobol: a power of 2, usually 64 to 1024.")
        )
        self.seed = WholeBox(self)
        self.seed.setRange(0, 2**31 - 1)
        self.seed.setToolTip(self.tr("The same seed gives the same samples"))
        self.levels = WholeBox(self)
        self.levels.setRange(2, 100)
        self.levels.setSingleStep(2)
        self.levels.setToolTip(self.tr("Morris: values tried in each range (an even number)"))
        self.second_order = QCheckBox(self.tr("indices of pairs (almost twice the runs)"), self)
        self.drop = QCheckBox(self.tr("leave out the samples that fail"), self)
        self.drop.setToolTip(
            self.tr(
                "Without it there are no indices while a sample fails. With it they may be "
                "biased, if the runs fail in one corner of the ranges."
            )
        )
        for box, key in ((self.samples, "samples"), (self.seed, "seed"), (self.levels, "levels")):
            box.setKeyboardTracking(False)
            box.valueChanged.connect(lambda value, key=key: self._option(key, value))
        self.second_order.toggled.connect(lambda on: self._option("second_order", on))
        self.drop.toggled.connect(lambda on: self._option("failed_samples", _DROP[on]))
        self.patterns = QLineEdit(self)
        self.patterns.setPlaceholderText(self.tr("every scalar result; or probe.*, ..."))
        self.patterns.setToolTip(self.tr("Patterns of names, as in a sweep, between commas"))
        self.patterns.editingFinished.connect(self._patterns_edited)

        self.table = QTableWidget(0, 2 + len(_COLUMNS), self)
        self.table.setAccessibleName(self.tr("Uncertain parameters"))
        self.table.setTabKeyNavigation(False)  # Tab leaves it; the arrows go through the cells
        self.table.setHorizontalHeaderLabels(
            [self.tr("Parameter"), self.tr("Distribution"), "min", "max", "mean", "std"]
        )
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        self.table.setWordWrap(False)  # else a value with a space asks for half its width
        self.table.cellChanged.connect(self._cell_edited)
        self.table.currentCellChanged.connect(lambda *_: self._enable())
        self.add_button = QPushButton(self.tr("Add"), self)
        self.add_button.setAccessibleName(self.tr("Add an uncertain parameter"))
        self.menu = QMenu(self)
        self.menu.aboutToShow.connect(self._fill_menu)
        self.add_button.setMenu(self.menu)
        self.remove_button = QPushButton(self.tr("Remove"), self)
        self.remove_button.setAccessibleName(self.tr("Remove the parameter from the study"))
        self.remove_button.clicked.connect(lambda _checked=False: self.remove_input())

        self._form = QFormLayout()
        for text, widget in (
            (self.tr("Method"), self.method),
            (self.tr("Samples"), self.samples),
            (self.tr("Seed"), self.seed),
            (self.tr("Levels"), self.levels),
            (self.tr("Second order"), self.second_order),
            (self.tr("Failures"), self.drop),
            (self.tr("Results"), self.patterns),
        ):
            widget.setAccessibleName(text)
            self._form.addRow(text, widget)
        buttons = QHBoxLayout()
        buttons.addWidget(self.add_button)
        buttons.addWidget(self.remove_button)
        buttons.addStretch(1)
        hint = Note(self)
        hint.setText(
            self.tr(
                "Uncertain parameters, each with the values it may have. Write units, as in "
                "10 W/(m*K); $k and $(0.1*k) use the model's own values. A parameter just added "
                "goes 10 % to each side: give it the range you know."
            )
        )
        layout = QVBoxLayout(self)
        layout.addLayout(self._form)
        layout.addWidget(hint)
        layout.addWidget(self.table, 1)
        layout.addLayout(buttons)

    def show_study(self, study: ModelDocument | None) -> None:
        """Show a study (or none)."""
        self.study = study
        self.refresh()

    def refresh(self) -> None:
        """Show what the study holds."""
        study = self.study
        self.setEnabled(study is not None)
        self._inputs = () if study is None else uq.read_inputs(study)
        if study is not None:
            sobol = study.value(("method",)) == SOBOL
            with QSignalBlocker(self.method):
                self.method.setCurrentIndex(self.method.findData(study.value(("method",))))
            self.samples.powers = sobol
            for box, key in (
                (self.samples, "samples"),
                (self.seed, "seed"),
                (self.levels, "levels"),
            ):
                value = uq.option(study, key)
                with QSignalBlocker(box):
                    box.setValue(value if isinstance(value, int) else box.minimum())
            with QSignalBlocker(self.second_order):
                self.second_order.setChecked(uq.option(study, "second_order") is True)
            with QSignalBlocker(self.drop):
                self.drop.setChecked(uq.option(study, "failed_samples") == _DROP[True])
            self.patterns.setText(", ".join(uq.patterns(study)))
            self._form.setRowVisible(self.levels, not sobol)
            self._form.setRowVisible(self.second_order, sobol)
        self._fill_table()
        self._enable()

    def mark(self, findings: Sequence[Finding]) -> None:
        """Mark the parameters the findings are about, beside their names.

        The other cells stay as they are: one of them may be being typed in.
        """
        for row, item in enumerate(self._inputs):
            name = self.table.item(row, 0)
            if name is None:
                continue
            here = [f.message for f in findings if f.path[:2] == ("parameters", item.name)]
            with QSignalBlocker(self.table):
                name.setText(f"{SEVERITY_MARKS['error']} {item.name}" if here else item.name)
                name.setToolTip("\n".join(here) or item.name)

    def _fill_table(self) -> None:
        with QSignalBlocker(self.table):
            row = max(self.table.currentRow(), 0)
            self.table.setRowCount(len(self._inputs))
            for number, item in enumerate(self._inputs):
                name = QTableWidgetItem(item.name)
                name.setFlags(name.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(number, 0, name)
                self._show_kind(number, item)
                for column, key in enumerate(_COLUMNS, start=2):
                    cell = QTableWidgetItem(item.values.get(key, ""))
                    if key not in item.needs:
                        cell = QTableWidgetItem("-")
                        cell.setFlags(Qt.ItemFlag.NoItemFlags)
                    self.table.setItem(number, column, cell)
            self._fit_columns()
            shown = min(max(len(self._inputs), 2), ROWS_SHOWN)
            line = self.table.verticalHeader().defaultSectionSize()
            self.table.setMinimumHeight(line * (shown + 1) + 8)
            if self._inputs and self.table.currentRow() < 0:
                self.table.setCurrentCell(min(row, len(self._inputs) - 1), 0)

    def _fit_columns(self) -> None:
        """Give each column its longest cell and some air (some styles measure too little)."""
        self.table.resizeColumnsToContents()
        for column in range(self.table.columnCount() - 1):
            self.table.setColumnWidth(column, self.table.columnWidth(column) + 16)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt's name)
        """Fit the columns with the fonts the window really has."""
        super().showEvent(event)
        self._fit_columns()

    def _show_kind(self, row: int, item: Uncertain) -> None:
        box = self.table.cellWidget(row, 1)
        if not isinstance(box, CompactBox):
            box = CompactBox(self.table, 8)
            for kind in uq.DISTRIBUTIONS:
                box.addItem(kind, kind)
            box.activated.connect(lambda _index, row=row, box=box: self._kind_chosen(row, box))
            self.table.setCellWidget(row, 1, box)
        box.setAccessibleName(self.tr("Distribution of {0}").format(item.name))
        box.setCurrentIndex(box.findData(item.kind))

    def _enable(self) -> None:
        self.remove_button.setEnabled(0 <= self.table.currentRow() < len(self._inputs))

    # ------------------------------------------------------------------ edits
    def add_input(self, name: str) -> None:
        """Make a parameter of the model uncertain."""
        self._edit(lambda study: uq.add_input(study, self._model(), name))
        row = next((i for i, item in enumerate(self._inputs) if item.name == name), -1)
        if row >= 0:
            self.table.setCurrentCell(row, 2)

    def remove_input(self) -> None:
        """Take the chosen parameter out."""
        row = self.table.currentRow()
        if 0 <= row < len(self._inputs):
            name = self._inputs[row].name
            self._edit(lambda study: uq.remove_input(study, name))

    def _method_chosen(self, index: int) -> None:
        method = str(self.method.itemData(index))
        if self.study is not None and method != self.study.value(("method",)):
            self._edit(lambda study: uq.set_method(study, method))

    def _kind_chosen(self, row: int, box: CompactBox) -> None:
        item = self._inputs[row]
        self._edit(lambda study: uq.set_kind(study, item, str(box.currentData())))

    def _option(self, key: str, value: Any) -> None:
        self._edit(lambda study: uq.set_option(study, key, value))

    def _patterns_edited(self) -> None:
        names = [name.strip() for name in self.patterns.text().split(",")]
        names = [name for name in names if name]
        if self.study is not None and tuple(names) != uq.patterns(self.study):
            self._edit(lambda study: uq.set_patterns(study, names))

    def _cell_edited(self, row: int, column: int) -> None:
        cell = self.table.item(row, column)
        if column < 2 or cell is None or row >= len(self._inputs):
            return
        item, key, text = self._inputs[row], _COLUMNS[column - 2], pointed(cell.text().strip())
        if text != item.values.get(key, ""):
            self._edit(lambda study: uq.set_end(study, item, key, text))
        elif text != cell.text():
            self.refresh()  # 1,5 typed over 1.5: the point again

    def _edit(self, run: Callable[[ModelDocument], None]) -> None:
        if self.study is None:
            return
        try:
            run(self.study)
        except DocumentError as error:
            self.failed.emit(str(error))
        self.refresh()
        self.edited.emit()

    def _fill_menu(self) -> None:
        self.menu.clear()
        declared = self._model().value(("parameters",)) or {}
        there = {item.name for item in self._inputs}
        for name in declared:
            if str(name) not in there:
                action = self.menu.addAction(f"{name} ({declared[name]})")
                action.triggered.connect(
                    lambda _checked=False, name=str(name): self.add_input(name)
                )
        if not self.menu.actions():
            text = self.tr("(the model declares no other parameter)")
            self.menu.addAction(text).setEnabled(False)


_DROP = {False: "stop", True: "drop"}


HATCHES = (None, "//", "..", "xx", "\\\\", "++", "oo", "--")
"""The fill of each series, beside its colour."""


class BarsPanel(PlotPanel):
    """Bars for each parameter with their confidence intervals, or the indices as a table."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent, "")
        self._name = self.tr("Sensitivity indices of a result")
        self.table_view.setAccessibleName(self._name)
        self.bars: Bars | None = None
        """What is drawn."""

    def show_bars(self, bars: Bars | None, note: str) -> None:
        """Draw bars; the table is the one shown by :meth:`show_table`."""
        self.bars = bars
        self.note.setText(note)
        self._choose()

    def show_message(self, text: str) -> None:
        """Show no indices, and why."""
        self.bars = None
        super().show_message(text)

    def _can_draw(self) -> bool:
        return self.bars is not None and bool(self.bars.parameters)

    def _draw(self) -> None:
        bars = self.bars
        assert bars is not None
        axes, look = self._clean_axes()
        colours, ink, soft, paper = look.colours, look.ink, look.soft, look.paper
        names = bars.parameters[:MOST_GROUPS]
        height = 0.8 / len(bars.series)
        for place, ((label, values, halves), colour, hatch) in enumerate(
            zip(bars.series, colours, HATCHES, strict=False)
        ):
            where = [
                row + (place - (len(bars.series) - 1) / 2) * height for row in range(len(names))
            ]
            axes.barh(
                where,
                values[: len(names)],
                height * 0.92,
                color=colour,
                label=label,
                hatch=hatch,
                edgecolor=paper,
                linewidth=0.0,
            )
            widths = [0.0 if math.isnan(h) else h for h in halves[: len(names)]]
            if any(widths):
                axes.errorbar(
                    values[: len(names)],
                    where,
                    xerr=widths,
                    fmt="none",
                    ecolor=ink,
                    elinewidth=1.2,
                    capsize=3,
                )
        axes.set_yticks(range(len(names)), names)
        axes.invert_yaxis()  # the most important on top
        axes.grid(visible=False, axis="y")
        axes.axvline(0.0, color=soft, linewidth=0.8)
        axes.set_title(bars.title, color=ink, fontsize=look.letters())
        axes.set_xlabel(bars.axis, color=soft, fontsize=look.letters())
        self._canvas.figure.legend(
            loc="outside lower center",
            ncols=len(bars.series),
            fontsize=look.letters(8.5),
            labelcolor=ink,
            facecolor=paper,
            frameon=False,
        )
        self._canvas.draw_idle()

    def _hover(self, event: Any) -> None:
        """Nothing under the mouse: the values are in the table."""

    def _pressed(self, event: Any) -> None:
        """Nothing to open behind a bar."""


class IndicesPanel(QWidget):
    """The indices of a study, one result at a time.

    Signals
    -------
    units_changed()
        A unit was chosen, which holds for the other views too.
    """

    units_changed = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.results: StudyResults | None = None
        self.result_box = CompactBox(self, 12)
        self.result_box.setAccessibleName(self.tr("Result"))
        self.result_box.currentIndexChanged.connect(lambda _index: self._show())
        self.message = Note(self)
        self.message.setAccessibleName(self.tr("Messages of the study"))
        self.bars = BarsPanel(self)
        top = QHBoxLayout()
        label = QLabel(self.tr("Indices of"), self)
        label.setBuddy(self.result_box)
        top.addWidget(label)
        top.addWidget(self.result_box, 1)
        self.units = ShownUnits()
        self.unit_box = ShownUnitBox(self)
        self.unit_box.chosen.connect(self._unit_chosen)
        top.addWidget(self.unit_box)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.message)
        layout.addLayout(top)
        layout.addWidget(self.bars, 1)
        self.clear()

    def clear(self, text: str = "") -> None:
        """Show no indices, and why."""
        self.results = None
        with QSignalBlocker(self.result_box):
            self.result_box.clear()
        self.result_box.setEnabled(False)
        self.unit_box.show_units(Offer(()), "")
        self._say(text)
        self.bars.show_message(self.tr("No indices yet: run the study."))

    def show_results(self, results: StudyResults) -> None:
        """Show a study's indices."""
        self.results = results
        self.bars.folder = results.folder
        self._say("\n".join(results.notes))
        with QSignalBlocker(self.result_box):
            self.result_box.clear()
            for item in results.results:
                text = item.name if item.status == "ok" else f"{item.name} ({item.status})"
                self.result_box.addItem(text, item.name)
            first = next((i for i, r in enumerate(results.results) if r.indices), 0)
            self.result_box.setCurrentIndex(first if results.results else -1)
        self.result_box.setEnabled(bool(results.results))
        self._show()

    def _say(self, text: str) -> None:
        self.message.setText(f"{SEVERITY_MARKS['warning']} {text}" if text else "")
        self.message.setVisible(bool(text))

    def _measured(self) -> Measured | None:
        """Return what the indices shown measure; ``None`` for shares, without unit."""
        study, row = self.results, self.result_box.currentIndex()
        if study is None or not 0 <= row < len(study.results):
            return None
        return study.measured(study.results[row])

    def _unit_chosen(self, unit: str) -> None:
        what = self._measured()
        if what is not None:
            choose_unit(what, unit, self.units)
            self.units_changed.emit()
            self._show()

    def show_units(self) -> None:
        """Show the indices again, in the units wanted now."""
        if self.results is not None:
            self._show()

    def _scale(self) -> Scale:
        """List the units of what is shown; return the one in use."""
        self.units.restore(chosen_units())
        what = self._measured()
        if what is None:
            self.unit_box.show_units(Offer(()), "")
            return SI
        scale = self.units.scale(what)
        self.unit_box.show_units(self.units.offer(what), scale.unit)
        return scale

    def _show(self) -> None:
        scale = self._scale()
        study, row = self.results, self.result_box.currentIndex()
        if study is None or not 0 <= row < len(study.results):
            self.bars.show_message(self.tr("The study has no indices."))
            return
        result = study.results[row]
        if not result.indices:
            why = (
                self.tr("{0} does not vary with these parameters: it has no indices.")
                if result.status == "constant"
                else self.tr("{0} has no value in some samples: it has no indices.")
            )
            self.bars.show_message(why.format(result.name))
            return
        note = self.tr("{0}: {1} of {2} samples ({3} runs)").format(
            study.study, result.samples, study.samples, study.runs
        )
        if any(i.half_width is not None for i in result.indices):
            note += self.tr("; the lines are the {0:g} % confidence intervals").format(
                100 * study.confidence
            )
        bars = uq.bars_of(study, result, scale)
        if len(bars.parameters) > MOST_GROUPS:
            note += self.tr("; the {0} most important of {1} parameters").format(
                MOST_GROUPS, len(bars.parameters)
            )
        if any(i.other for i in result.indices):
            note += self.tr("; S2 of each pair in the table")
        self.bars.file_name = f"{Path(study.study).stem}_{_safe(result.name)}.csv"
        self.bars.show_table(study.table(result, scale))
        self.bars.show_bars(bars, f"{note}.")


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in name)


class StudyPanel(QWidget):
    """A sensitivity study of the open model: its form, its samples, its indices.

    Parameters
    ----------
    model : callable
        Gives the model being edited.
    parent : QWidget
        The owner.

    Signals
    -------
    run_requested()
        The user asked to run the study.
    save_requested()
        The user asked to save it.
    point_requested(object)
        The user asked for a sample's own results: its folder, a ``Path``.
    failed(str)
        Why an edit could not be made.
    edited()
        The study changed.
    units_changed()
        A unit was chosen, which holds for the other views too.
    """

    run_requested = Signal()
    save_requested = Signal()
    point_requested = Signal(object)
    failed = Signal(str)
    edited = Signal()
    units_changed = Signal()

    def __init__(self, model: Callable[[], ModelDocument], parent: QWidget) -> None:
        super().__init__(parent)
        self.setAccessibleName(self.tr("Sensitivity study"))
        self._model = model
        self.study: ModelDocument | None = None
        """The study being edited."""
        self.state: StudyState | None = None
        """What the latest check said; ``None`` before the first one of a study."""
        self._busy = False
        self._checker = LatestTask("omphys-study", self)
        self._checker.finished.connect(self._checked)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(CHECK_MS)
        self._timer.timeout.connect(self._request_check)

        self.title = QLabel(self)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.save_button = QPushButton(self.tr("Sa&ve study"), self)
        self.save_button.clicked.connect(lambda _checked=False: self.save_requested.emit())
        self.run_button = QPushButton(self)
        self.run_button.clicked.connect(lambda _checked=False: self.run_requested.emit())
        top = QHBoxLayout()
        top.addWidget(self.title, 1)
        top.addWidget(self.save_button)
        top.addWidget(self.run_button)
        self.size_label = Note(self)
        self.size_label.setAccessibleName(self.tr("Runs and problems of the study"))

        self.editor = StudyEditor(model, self)
        self.editor.edited.connect(self._edited)
        self.editor.failed.connect(self.failed)
        self.samples = SweepPanel(self, random=True)
        self.samples.point_requested.connect(self.point_requested)
        self.indices = IndicesPanel(self)
        for page in (self.samples, self.indices):
            page.units_changed.connect(self.units_changed)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setWidget(self.editor)
        self.pages = QTabWidget(self)
        self.pages.setAccessibleName(self.tr("Study, samples and indices"))
        self.pages.addTab(scroll, self.tr("Stud&y"))
        self.pages.addTab(self.samples, self.tr("Sa&mples"))
        self.pages.addTab(self.indices, self.tr("In&dices"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(top)
        layout.addWidget(self.size_label)
        layout.addWidget(self.pages, 1)
        self.clear()

    # ------------------------------------------------------------------ the study
    @property
    def findings(self) -> tuple[Finding, ...]:
        """What the latest check found."""
        return () if self.state is None else self.state.findings

    @property
    def runs(self) -> int:
        """How many times the study solves the model, by the latest check."""
        return 0 if self.state is None else self.state.runs

    @property
    def modified(self) -> bool:
        """Whether the study has changes not saved."""
        return self.study is not None and self.study.modified

    def clear(self) -> None:
        """Show no study."""
        self.samples.clear()
        self.indices.clear()
        self.show_study(None)

    def show_study(self, study: ModelDocument | None) -> None:
        """Edit a study."""
        self.study = study
        self.state = None
        self.editor.show_study(study)
        self.pages.setCurrentIndex(0)
        self.check()

    def set_busy(self, busy: bool) -> None:
        """Say whether a run is going on: only one at a time."""
        self._busy = busy
        self._show_state()

    def check(self) -> None:
        """Check the study soon, in the worker; until then the latest check stays shown."""
        self._checker.drop()
        self._timer.stop()
        self.editor.mark(self.findings)
        self._show_state()
        if self.study is not None:
            self._timer.start()

    def check_now(self) -> bool:
        """Check the study before a run, waiting for it; return whether it can run."""
        call = self._check()
        if call is None:
            return False
        self._timer.stop()
        self._checker.drop()
        self._take(call())
        return not self.findings

    def _check(self) -> Callable[[], StudyState] | None:
        """Return the check of the study and the model as they are now."""
        if self.study is None:
            return None
        model = self._model()
        return partial(uq.check_study, self.study.text, model.text, self.study.base_folder)

    def _request_check(self) -> None:
        call = self._check()
        if call is not None:
            self._checker.request(call)

    def _checked(self, number: int, state: object) -> None:
        if number == self._checker.number and isinstance(state, StudyState):
            self._take(state)

    def _take(self, state: StudyState) -> None:
        self.state = state
        self.editor.mark(state.findings)
        self._show_state()

    def _edited(self) -> None:
        self.check()
        self.edited.emit()

    def saved(self) -> None:
        """Show that the study is saved."""
        self._show_state()

    def _show_state(self) -> None:
        study = self.study
        self.save_button.setEnabled(self.modified)
        if study is None:
            self.title.setText(self.tr("No study open"))
            self.size_label.setText(self.tr("Run > New or Open sensitivity study."))
            self.run_button.setText(self.tr("R&un study"))
            self.run_button.setEnabled(False)
            return
        name = study.path.name if study.path is not None else ""
        self.title.setText(f"{name}*" if study.modified else name)
        state, runs = self.state, self.runs
        self.run_button.setText(
            self.tr("R&un study ({0} runs)").format(runs) if runs else self.tr("R&un study")
        )
        self.run_button.setEnabled(not self._busy and runs > 0)
        if state is None:
            self.size_label.setText(self.tr("Checking the study..."))
            return
        if self.findings:
            mark = SEVERITY_MARKS["error"]
            lines = [
                f"{mark} {'.'.join(map(str, f.path))}{': ' if f.path else ''}{f.message}"
                for f in self.findings
            ]
            self.size_label.setText("\n".join(lines[:4]))
            return
        self.size_label.setText(
            self.tr("{0} runs of the model: {1} samples of {2} runs each.").format(
                runs, state.samples, runs // state.samples
            )
        )

    # ------------------------------------------------------------------ runs
    def begin(self, place: Callable[[str], Path], jobs: int = 1) -> None:
        """Follow a study that starts (as :meth:`SweepPanel.begin`)."""
        self.samples.begin(place, jobs)
        self.indices.clear()
        self.pages.setCurrentWidget(self.samples)

    def update_run(self, event: ProgressEvent) -> None:
        """Take a progress event of the study going on."""
        self.samples.update_run(event)

    def end(self) -> None:
        """Mark the samples the engine was at when it ended as not finished."""
        self.samples.end()

    def show_problem(self, text: str) -> None:
        """Say why the study has no indices, in the engine's words."""
        if "SALib" in text:
            text += "\n" + self.tr("Install it where the engine is (Edit > Preferences, Engine).")
        self.indices.clear(text)
        self.pages.setCurrentWidget(self.indices)

    def open(self, path: Path) -> StudyResults:
        """Show a study's ``uq.json`` (or its folder) and the samples beside it.

        Raises
        ------
        ResultsError
            If it cannot be read.
        """
        results = uq.open_indices(path)
        self.indices.show_results(results)
        try:
            self.samples.open(results.folder / SWEEP_FILE)
        except ResultsError as error:
            self.samples.clear()
            self.samples.table.show_message(str(error))
        self.pages.setCurrentWidget(self.indices)
        return results

    def show_units(self) -> None:
        """Show the samples and the indices again, in the units wanted now."""
        self.samples.show_units()
        self.indices.show_units()

    def shutdown(self) -> None:
        """Stop the checks (when the window closes)."""
        self._timer.stop()
        self._checker.shutdown()
