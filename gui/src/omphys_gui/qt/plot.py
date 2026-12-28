"""Plots and tables: a panel that draws a :class:`~omphys_gui.model.plots.Plot`, or lists it.

The curves are drawn with matplotlib, which needs no OpenGL. The table
shows every value drawn, and the CSV export writes the same table with every digit.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QModelIndex,
    QPersistentModelIndex,
    Qt,
    Signal,
)
from PySide6.QtGui import QPalette, QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.plots import MAX_CURVES, Plot, Table, write_table
from omphys_gui.model.units import display_unit
from omphys_gui.qt.panels import dark, letter_points

LIGHT = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
DARK = ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263")
"""The curves' colours, in a fixed order that colour-blind readers can follow."""

MARKERS = ("o", "s", "^", "D", "v", "P", "X", "*")
"""The curves' marks, in the same order: each is told from the others without its colour."""

USUAL_LETTERS = 9.0
"""The size of the system's letters, in points, for which those of the drawings were chosen."""

MARKED = 30
"""Curves of at most this many points show each of them."""

LONGEST_LABEL = 32
"""A longer name of the vertical axis would be cut: its unit stays there, its name in the title."""

_Index = QModelIndex | QPersistentModelIndex
_TOP = QModelIndex()


def soft_colour(palette: QPalette) -> str:
    """Return the colour of a drawing's numbers and axes, read on the palette's background."""
    return "#9c9c9c" if dark(palette) else "#666666"


def letter_scale(widget: QWidget) -> float:
    """Return how many times the usual size the letters of a widget have, set in the system."""
    return letter_points(widget.font()) / USUAL_LETTERS


def prepare_matplotlib() -> None:
    """Import matplotlib's slow parts; call it in a worker thread.

    The first time on a machine it lists the fonts, which takes seconds. Nothing happens
    where matplotlib is missing: the panel then shows the table.
    """
    try:
        import matplotlib.backends.backend_agg
        import matplotlib.figure  # noqa: F401
    except ImportError:
        return


class TableModel(QAbstractTableModel):
    """A :class:`~omphys_gui.model.plots.Table`: six digits in the cell, all in its tooltip."""

    def __init__(self, table: Table, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.table = table

    def rowCount(self, parent: _Index = _TOP) -> int:  # noqa: N802 (Qt's name)
        """Return the number of rows."""
        return 0 if parent.isValid() else len(self.table.rows)

    def columnCount(self, parent: _Index = _TOP) -> int:  # noqa: N802 (Qt's name)
        """Return the number of columns."""
        return 0 if parent.isValid() else len(self.table.header)

    def data(self, index: _Index, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        """Return a cell's text, its tooltip or its alignment."""
        if not index.isValid():
            return None
        value = self.table.rows[index.row()][index.column()]
        number = isinstance(value, int | float) and not isinstance(value, bool)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            side = Qt.AlignmentFlag.AlignRight if number else Qt.AlignmentFlag.AlignLeft
            return side | Qt.AlignmentFlag.AlignVCenter
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return ""
        if isinstance(value, float) and role == Qt.ItemDataRole.DisplayRole:
            return f"{value:.6g}"
        if isinstance(value, float):
            return repr(value)
        text = str(value)
        names = self.table.names.get(self.table.header[index.column()], {})
        if names.get(text, text) != text:
            return names[text] if role == Qt.ItemDataRole.DisplayRole else text
        return self.table.words.get(text, text)

    def headerData(  # noqa: N802 (Qt's name)
        self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        """Return a column's name or a row's number; the tooltip has the name of the file."""
        header = self.table.header
        if role == Qt.ItemDataRole.ToolTipRole and orientation == Qt.Orientation.Horizontal:
            return header[section] if section < len(header) and "_" in header[section] else None
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            # Qt may still ask for a column of the table shown before.
            names = self.table.labels or self.table.header
            return names[section] if section < len(names) else None
        return section + 1


class Note(QLabel):
    """A text of several lines that keeps the height they need, also in a splitter."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.PlainText)

    def setText(self, text: str) -> None:  # noqa: N802 (Qt's name)
        """Show a text."""
        super().setText(text)
        self._fit()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt's name)
        """Ask for the height the text has at the new width."""
        super().resizeEvent(event)
        self._fit()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt's name)
        """Ask for the height, now that the width is known."""
        super().showEvent(event)
        self._fit()

    def _fit(self) -> None:
        if self.isVisible():  # before that the width says nothing
            self.setMinimumHeight(self.heightForWidth(self.width()))


class TablePanel(QWidget):
    """A table with a button that exports it as CSV.

    Parameters
    ----------
    parent : QWidget
        The owner.
    name : str
        The table's accessible name.
    """

    def __init__(self, parent: QWidget, name: str) -> None:
        super().__init__(parent)
        self.table: Table | None = None
        """The table shown, which the export writes."""
        self.file_name = "table.csv"
        """The name the export proposes."""
        self.folder = Path()
        """The folder the export proposes."""
        self.table_view = QTableView(self)
        self.table_view.setAccessibleName(name)
        self.table_view.setTabKeyNavigation(False)  # Tab leaves it, the arrows go through it
        self.table_view.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        header = self.table_view.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.note = Note(self)
        self.export_button = QPushButton(self.tr("Export CSV..."), self)
        self.export_button.setToolTip(self.tr("Write the values shown, with every digit"))
        self.export_button.clicked.connect(lambda _checked=False: self.export())
        self.buttons = QHBoxLayout()
        self.buttons.addWidget(self.note, 1)
        self.buttons.addWidget(self.export_button)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.addWidget(self.table_view, 1)
        self.body.addLayout(self.buttons)
        self.export_button.setEnabled(False)

    def show_table(self, table: Table, note: str = "") -> None:
        """Show a table."""
        self.table = table
        old = self.table_view.model()
        self.table_view.setModel(TableModel(table, self))
        if old is not None:
            old.deleteLater()
        self._fit_columns()
        self.note.setText(note)
        self.export_button.setEnabled(True)

    def update_table(self, table: Table) -> None:
        """Show new values; with the same shape as before, the scroll and the choice stay."""
        model = self.table_view.model()
        old = self.table
        if (
            old is None
            or not isinstance(model, TableModel)
            or old.header != table.header
            or len(old.rows) != len(table.rows)
        ):
            self.show_table(table, self.note.text())
            return
        self.table = model.table = table
        if table.rows:
            last = model.index(len(table.rows) - 1, len(table.header) - 1)
            model.dataChanged.emit(model.index(0, 0), last)

    def _fit_columns(self) -> None:
        """Give each column the width of its longest cell and some air."""
        self.table_view.resizeColumnsToContents()
        for column in range(self.table_view.horizontalHeader().count()):
            self.table_view.setColumnWidth(column, self.table_view.columnWidth(column) + 16)

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt's name)
        """Fit the columns with the fonts and margins the window really has."""
        super().showEvent(event)
        self._fit_columns()

    def show_message(self, text: str) -> None:
        """Show no table, and why."""
        self.show_table(Table("", (), ()), text)
        self.table = None
        self.export_button.setEnabled(False)

    def export(self, path: Path | None = None) -> bool:
        """Write the table as CSV, asking where when ``path`` is ``None``."""
        if self.table is None:
            return False
        path = path or self.ask_export_path()
        if path is None:
            return False
        try:
            write_table(self.table, path)
        except OSError as error:
            self.note.setText(self.tr("Not written: {0}").format(error))
            return False
        self.note.setText(self.tr("Written: {0}").format(path))
        return True

    def ask_export_path(self) -> Path | None:
        """Ask for the CSV file (a dialog; tests replace it)."""
        name, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Export CSV"),
            str(self.folder / self.file_name),
            self.tr("CSV table (*.csv)"),
        )
        return Path(name) if name else None


class PlotPanel(TablePanel):
    """A plot, its values as a table, and their export.

    The values under the mouse are written below the plot. A plot of a single point is shown as
    a table, and so is every one where matplotlib is missing.

    Parameters
    ----------
    parent : QWidget
        The owner.
    name : str
        The accessible name of the plot and of its table.

    Signals
    -------
    point_chosen(int, int)
        A double click on the plot: the nearest point's curve and place along ``x``.
    """

    point_chosen = Signal(int, int)

    def __init__(self, parent: QWidget, name: str) -> None:
        super().__init__(parent, name)
        self.plot: Plot | None = None
        """The plot shown."""
        self.limits: tuple[float, float] | None = None
        """The ends of the vertical axis asked for, if any."""
        self.axes: Any = None
        """The matplotlib axes, once something is drawn."""
        self._name = name
        self._canvas: Any = None
        self._cursor: Any = None
        self._drawable = True
        self.stack = QStackedWidget(self)
        self.body.replaceWidget(self.table_view, self.stack)
        self.body.setStretch(0, 1)
        self.stack.addWidget(self.table_view)
        self.table_button = QPushButton(self.tr("Table"), self)
        self.table_button.setCheckable(True)
        self.table_button.setToolTip(self.tr("Show the values as a table instead of the plot"))
        self.table_button.toggled.connect(lambda _on: self._choose())
        self.buttons.insertWidget(1, self.table_button)
        self.table_button.setEnabled(False)

    def show_plot(self, plot: Plot, limits: tuple[float, float] | None = None) -> None:
        """Draw a plot; ``limits`` fixes the vertical axis (an animation), else it fits."""
        self.plot = plot
        self.limits = limits
        note = plot.note
        if len(plot.curves) > MAX_CURVES:
            note += self.tr(" The first {0} of {1} curves are drawn; the table has all.").format(
                MAX_CURVES, len(plot.curves)
            )
        self.show_table(plot.table(), note)
        self._choose()

    def show_message(self, text: str) -> None:
        """Show no plot, and why."""
        self.plot = None
        super().show_message(text)
        self._choose()

    @property
    def drawn(self) -> bool:
        """Whether the plot is shown, not its table."""
        return self._canvas is not None and self.stack.currentWidget() is self._canvas

    def _can_draw(self) -> bool:
        return self.plot is not None and len(self.plot.x) > 1

    def _choose(self) -> None:
        can = self._can_draw() and self._make_canvas()
        self.table_button.setEnabled(can)
        if can and not self.table_button.isChecked():
            self.stack.setCurrentWidget(self._canvas)
            self._draw()
        else:
            self.stack.setCurrentWidget(self.table_view)

    def _make_canvas(self) -> bool:
        if self._canvas is None and self._drawable:
            try:
                from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
                from matplotlib.figure import Figure
            except ImportError:  # the table still works
                self._drawable = False
                return False
            canvas: Any = FigureCanvasQTAgg  # matplotlib does not type it
            self._canvas = canvas(Figure(layout="constrained"))
            self._canvas.setAccessibleName(self._name)
            self._canvas.setMinimumSize(200, 110)
            self._canvas.mpl_connect("motion_notify_event", self._hover)
            self._canvas.mpl_connect("axes_leave_event", self._leave)
            self._canvas.mpl_connect("button_press_event", self._pressed)
            self.stack.addWidget(self._canvas)
        return self._canvas is not None

    def _clean_axes(self) -> tuple[Any, tuple[str, ...], str, str, str]:
        """Start a drawing: the axes, the series' colours, and those of text, notes and paper."""
        palette = self.palette()
        base = palette.color(QPalette.ColorRole.Base)
        night = dark(palette)
        ink = palette.color(QPalette.ColorRole.Text).name()
        soft = soft_colour(palette)
        figure = self._canvas.figure
        figure.clear()
        figure.set_facecolor(base.name())
        axes = self.axes = figure.add_subplot()
        self._cursor = None
        axes.set_facecolor(base.name())
        axes.tick_params(colors=soft, labelsize=self.letters())
        axes.grid(visible=True, color="#303030" if night else "#e7e7e7", linewidth=0.8)
        axes.set_axisbelow(True)
        for side, spine in axes.spines.items():
            spine.set_visible(side in ("left", "bottom"))
            spine.set_color("#474747" if night else "#c2c2c2")
        return axes, DARK if night else LIGHT, ink, soft, base.name()

    def letters(self, points: float = 10.0) -> float:
        """Return a size of letters, in points, at the scale of the system's."""
        return points * letter_scale(self)

    def _draw(self) -> None:
        plot = self.plot
        assert plot is not None
        axes, colours, ink, soft, paper = self._clean_axes()
        few = len(plot.x) <= MARKED
        several = len(plot.curves) > 1
        for curve, colour, marker in zip(plot.curves, colours, MARKERS, strict=False):
            axes.plot(
                plot.x,
                curve.y,
                color=colour,
                linewidth=1.8 if plot.joined else 0.0,
                marker=marker if few or several or not plot.joined else None,
                markevery=1 if few or not plot.joined else len(plot.x) // 10,
                markersize=5 if few or (several and plot.joined) else 3,
                label=curve.label,
            )
        axes.set_title(plot.title, color=ink, fontsize=self.letters())
        axes.set_xlabel(plot.x_label, color=soft, fontsize=self.letters())
        long = len(plot.y_label) > LONGEST_LABEL and plot.y_name in plot.title
        unit = f"({display_unit(plot.y_unit)})" if plot.y_unit else ""
        axes.set_ylabel(unit if long else plot.y_label, color=soft, fontsize=self.letters())
        axes.ticklabel_format(useOffset=False)
        low, high = self.limits or self._ends(plot)
        margin = 0.05 * (high - low)
        axes.set_ylim(low - margin, high + margin)
        if several:
            axes.legend(
                fontsize=self.letters(8.5), labelcolor=ink, facecolor=paper, framealpha=0.8
            )
        self._canvas.draw_idle()

    @staticmethod
    def _ends(plot: Plot) -> tuple[float, float]:
        """Return the curves' range; round-off of a constant one is not stretched."""
        from omphys_gui.view3d.results import colour_limits

        numbers = [v for c in plot.curves[:MAX_CURVES] for v in c.y if math.isfinite(v)]
        return colour_limits(min(numbers, default=0.0), max(numbers, default=1.0))

    def _hover(self, event: Any) -> None:
        plot = self.plot
        if plot is None or event.inaxes is not self.axes or event.xdata is None:
            return
        self.point_at(min(range(len(plot.x)), key=lambda i: abs(plot.x[i] - event.xdata)))

    def _pressed(self, event: Any) -> None:
        plot = self.plot
        if plot is None or not event.dblclick or event.inaxes is not self.axes:
            return
        places = [
            (c, i) for c, curve in enumerate(plot.curves[:MAX_CURVES]) for i in range(len(curve.y))
        ]
        places = [(c, i) for c, i in places if math.isfinite(plot.curves[c].y[i])]
        if not places:
            return
        on_screen = self.axes.transData.transform(
            [(plot.x[i], plot.curves[c].y[i]) for c, i in places]
        )
        far = [math.hypot(x - event.x, y - event.y) for x, y in on_screen]
        self.point_chosen.emit(*places[far.index(min(far))])

    def point_at(self, index: int) -> None:
        """Mark a place of the horizontal axis and write every curve's value there."""
        plot = self.plot
        assert plot is not None
        x = plot.x[index]
        if self._cursor is None:
            self._cursor = self.axes.axvline(x, color="#9c9c9c", linewidth=0.8)
        self._cursor.set_xdata([x, x])
        unit = plot.y_unit.replace("**", "^")
        values = ", ".join(
            f"{c.label} {c.y[index]:.6g} {unit}".rstrip()
            if math.isfinite(c.y[index])
            else self.tr("{0} no value").format(c.label)
            for c in plot.curves[:MAX_CURVES]
        )
        self.note.setText(f"{plot.x_name} {x:.6g} {plot.x_unit}: {values}")
        self._canvas.draw_idle()

    def _leave(self, _event: Any) -> None:
        if self.plot is not None and self._cursor is not None:
            self._cursor.remove()
            self._cursor = None
            self.note.setText(self.plot.note)
            self._canvas.draw_idle()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt's name)
        """Draw again in the colours of a new palette (light or dark) or with new letters."""
        super().changeEvent(event)
        changed = event.type() in (QEvent.Type.PaletteChange, QEvent.Type.FontChange)
        if changed and getattr(self, "_canvas", None):
            self._choose()
