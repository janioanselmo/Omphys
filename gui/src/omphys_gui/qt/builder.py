"""The panel that builds the geometry from shapes: a list and the operations on it (ADR 0066)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QGridLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.builder import BOUNDARIES, OPERATIONS, REGIONS, SHAPES
from omphys_gui.model.document import KeyPath
from omphys_gui.model.outline import OutlineNode
from omphys_gui.model.validation import Finding, worst
from omphys_gui.qt.panels import SEVERITY_MARKS

PATH_ROLE = Qt.ItemDataRole.UserRole + 1
"""Item data role holding ``(block, name)``: ``shapes``, ``regions`` or ``boundaries``."""

_BLOCKS: Mapping[str, KeyPath] = {
    "shapes": SHAPES,
    "regions": REGIONS,
    "boundaries": BOUNDARIES,
}
_MOST_ROWS = 8
"""Rows of the list seen at once: the form needs the rest of the height."""


class BuilderPanel(QWidget):
    """The shapes, regions and boundaries of the geometry, and what can be done with them.

    Signals
    -------
    add_requested(str)
        Add a shape: its primitive.
    combine_requested(str, object)
        An operation on the selection: its name and the key paths, in the order selected.
    rename_requested(object)
        Rename an entry: its key path.
    remove_requested(object)
        Remove entries: their key paths.
    entry_selected(object)
        An entry became the only one selected: its key path.
    hidden_changed(object)
        Other shapes are hidden in the view: the names of all that are.
    """

    add_requested = Signal(str)
    combine_requested = Signal(str, object)
    rename_requested = Signal(object)
    remove_requested = Signal(object)
    entry_selected = Signal(object)
    hidden_changed = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAccessibleName(self.tr("Build the geometry from shapes"))
        self._order: list[KeyPath] = []
        self._shown: object = None
        self._hidden: tuple[str, ...] = ()
        self.add_button = QToolButton(self)
        self.add_button.setText(self.tr("&Add shape"))
        self.add_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.add_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.add_menu = QMenu(self)
        self.add_button.setMenu(self.add_menu)
        self.operation_buttons: dict[str, QPushButton] = {}
        tips = {
            "union": self.tr("One region with all that is selected"),
            "difference": self.tr("The first one selected without the others"),
            "intersection": self.tr("What the ones selected have in common"),
        }
        labels = {
            "union": self.tr("&Union"),
            "difference": self.tr("&Difference"),
            "intersection": self.tr("Inte&rsection"),
        }
        for operation in OPERATIONS:
            button = QPushButton(labels[operation], self)
            button.setToolTip(tips[operation] + self.tr(" (Ctrl or Shift selects several)"))
            button.clicked.connect(
                lambda _checked=False, o=operation: self.combine_requested.emit(o, self.selection)
            )
            self.operation_buttons[operation] = button
        self.rename_button = QPushButton(self.tr("Rena&me..."), self)
        self.rename_button.setToolTip(self.tr("Rename it, here and wherever the model names it"))
        self.rename_button.clicked.connect(
            lambda _checked=False: self.rename_requested.emit(self.selection[0])
        )
        self.remove_button = QPushButton(self.tr("Remo&ve"), self)
        self.remove_button.clicked.connect(
            lambda _checked=False: self.remove_requested.emit(self.selection)
        )
        grid = QGridLayout()
        grid.setSpacing(3)
        rows: tuple[tuple[QWidget, ...], ...] = (
            (self.add_button, self.rename_button, self.remove_button),
            tuple(self.operation_buttons.values()),
        )
        for row, buttons in enumerate(rows):
            for column, widget in enumerate(buttons):
                widget.setMinimumWidth(40)
                grid.addWidget(widget, row, column)
                grid.setColumnStretch(column, 1)
        self.list = QTreeWidget(self)
        self.list.setAccessibleName(self.tr("Shapes, regions and boundaries"))
        self.list.setHeaderLabels([self.tr("Name"), self.tr("Made of")])
        self.list.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.list.itemSelectionChanged.connect(self._selection_changed)
        self.list.itemChanged.connect(self._marked)
        remove = QAction(self.tr("Remove"), self.list)
        remove.setShortcut(Qt.Key.Key_Delete)
        remove.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        remove.triggered.connect(lambda _checked=False: self.remove_button.click())
        rename = QAction(self.tr("Rename"), self.list)
        rename.setShortcut(Qt.Key.Key_F2)
        rename.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        rename.triggered.connect(lambda _checked=False: self.rename_button.click())
        self.list.addActions([rename, remove])
        self.hint = QLabel(self)
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(grid)
        layout.addWidget(self.list)
        layout.addWidget(self.hint)
        self._enable()

    @property
    def selection(self) -> tuple[KeyPath, ...]:
        """The key paths of the entries selected, in the order they were."""
        return tuple(self._order)

    @property
    def hidden(self) -> tuple[str, ...]:
        """The shapes hidden in the view, which the model file does not say."""
        return self._hidden

    def hide_shapes(self, names: Sequence[str]) -> None:
        """Hide these shapes in the view and show the others."""
        if tuple(names) == self._hidden:
            return
        self._hidden = tuple(names)
        with QSignalBlocker(self.list):
            for item in self._items():
                path = _path(item)
                if path[:-1] == SHAPES:
                    self._mark(item, str(path[-1]))
        self.hidden_changed.emit(self._hidden)

    def show_primitives(self, primitives: Sequence[str]) -> None:
        """Offer the shapes that fit the model's space."""
        if [action.text() for action in self.add_menu.actions()] == list(primitives):
            return  # one of them may be what is running now
        self.add_menu.clear()
        for name in primitives:
            action = QAction(name, self.add_menu)
            action.triggered.connect(lambda _checked=False, n=name: self.add_requested.emit(n))
            self.add_menu.addAction(action)

    def show_geometry(self, groups: Sequence[OutlineNode], findings: Sequence[Finding]) -> None:
        """Show the entries of the geometry, with the problems of each; keep the selection."""
        shown = (tuple(groups), tuple(findings))
        if shown == self._shown:  # the list may be telling its selection: leave its rows alone
            return
        self._shown = shown
        kept = self.selection
        shapes = [str(n.path[-1]) for g in groups if g.path == SHAPES for n in g.children]
        if gone := [name for name in self._hidden if name not in shapes]:
            self.hide_shapes([name for name in self._hidden if name not in gone])
        with QSignalBlocker(self.list):
            self.list.clear()
            for group in groups:
                top = QTreeWidgetItem(self.list, [group.label])
                top.setFlags(Qt.ItemFlag.ItemIsEnabled)
                for node in group.children:
                    item = QTreeWidgetItem(top)
                    item.setData(0, PATH_ROLE, [str(group.path[-1]), str(node.path[-1])])
                    self._fill(item, node, findings)
                    item.setSelected(node.path in kept)
            self.list.expandAll()
            self.list.resizeColumnToContents(0)
        self._fit(len(groups) + sum(len(group.children) for group in groups))
        there = {node.path for group in groups for node in group.children}
        self._order = [path for path in kept if path in there]
        self.hint.setText(
            ""
            if there
            else self.tr("Add a shape to start. Several make a region by union or difference.")
        )
        self.hint.setVisible(not there)
        self._enable()

    def select(self, paths: Sequence[KeyPath]) -> None:
        """Select entries, in this order, without saying so."""
        with QSignalBlocker(self.list):
            for item in self._items():
                item.setSelected(_path(item) in paths)
        there = [_path(item) for item in self._items()]
        self._order = [path for path in paths if path in there]
        self._enable()

    def item(self, path: KeyPath) -> QTreeWidgetItem | None:
        """Return the row of an entry."""
        return next((item for item in self._items() if _path(item) == path), None)

    def _fit(self, rows: int) -> None:
        """Make the list as high as its rows, up to a limit."""
        row = max(self.list.sizeHintForRow(0), self.list.fontMetrics().lineSpacing())
        header = self.list.header().sizeHint().height()
        self.list.setFixedHeight(min(max(rows, 3), _MOST_ROWS) * row + header + 6)

    def _fill(self, item: QTreeWidgetItem, node: OutlineNode, findings: Sequence[Finding]) -> None:
        here = [f for f in findings if f.path[: len(node.path)] == node.path]
        severity = worst(here)
        item.setText(0, f"{SEVERITY_MARKS[severity]} {node.label}" if severity else node.label)
        item.setText(1, node.detail)
        tip = "\n".join(f"{f.severity}: {f.message}" for f in here) or node.detail
        for column in (0, 1):
            item.setToolTip(column, tip)
        if node.path[:-1] == SHAPES:
            self._mark(item, str(node.path[-1]))
            item.setToolTip(0, f"{tip}\n{self.tr('Unticked, the view hides it')}".strip())

    def _mark(self, item: QTreeWidgetItem, shape: str) -> None:
        hidden = shape in self._hidden
        item.setCheckState(0, Qt.CheckState.Unchecked if hidden else Qt.CheckState.Checked)

    def _marked(self, item: QTreeWidgetItem, _column: int) -> None:
        """Take a tick of the list: the rows stay as they are."""
        if item.data(0, PATH_ROLE) is None or (path := _path(item))[:-1] != SHAPES:
            return
        name, on = str(path[-1]), item.checkState(0) == Qt.CheckState.Checked
        if on == (name in self._hidden):
            others = [n for n in self._hidden if n != name]
            self._hidden = tuple(others if on else [*others, name])
            self.hidden_changed.emit(self._hidden)

    def _items(self) -> list[QTreeWidgetItem]:
        tops = [self.list.topLevelItem(i) for i in range(self.list.topLevelItemCount())]
        rows = [top.child(i) for top in tops if top is not None for i in range(top.childCount())]
        return [row for row in rows if row is not None]

    def _selection_changed(self) -> None:
        now = [_path(item) for item in self._items() if item.isSelected()]
        self._order = [p for p in self._order if p in now]
        self._order += [p for p in now if p not in self._order]
        self._enable()
        if len(self._order) == 1:
            self.entry_selected.emit(self._order[0])

    def _enable(self) -> None:
        combines = len(self._order) > 1 and all(p[:-1] != BOUNDARIES for p in self._order)
        for button in self.operation_buttons.values():
            button.setEnabled(combines)
        self.rename_button.setEnabled(len(self._order) == 1)
        self.remove_button.setEnabled(bool(self._order))


def _path(item: QTreeWidgetItem) -> KeyPath:
    block, name = item.data(0, PATH_ROLE)
    return (*_BLOCKS[block], name)
