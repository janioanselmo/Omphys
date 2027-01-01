"""The shapes, regions and boundaries of the geometry as rows of the model tree (ADR 0066).

The tree is the only list of them. Here is what it does for these rows and for no other: several
can be selected at once, in an order that the tools above the view follow
(:mod:`omphys_gui.qt.geometry_bar`), and the tick of a shape shows or hides it in the view.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from PySide6.QtCore import (
    QEvent,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QSignalBlocker,
    Qt,
    Signal,
)
from PySide6.QtGui import QKeyEvent, QMouseEvent, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QAbstractItemView, QTreeView

from omphys_gui.model.builder import BOUNDARIES, REGIONS, SHAPES
from omphys_gui.model.document import KeyPath

PATH_ROLE = Qt.ItemDataRole.UserRole + 1
"""Item data role of the tree holding the node's key path (JSON: Qt makes tuples lists)."""

_Select = QItemSelectionModel.SelectionFlag


def path_of(data: Any) -> KeyPath | None:
    """Return the key path stored in a tree item, or ``None``."""
    return tuple(json.loads(data)) if isinstance(data, str) else None


def is_part(path: KeyPath | None) -> bool:
    """Whether a node is a shape, a region or a boundary of a geometry of shapes."""
    return path is not None and path[:-1] in (SHAPES, REGIONS, BOUNDARIES)


class ModelTree(QTreeView):
    """The model tree: one row at a time, and several only among the parts of the geometry."""

    def _is_part(self, index: QModelIndex) -> bool:
        return index.isValid() and is_part(path_of(index.data(PATH_ROLE)))

    def _allow_several(self, on: bool) -> None:
        mode = QAbstractItemView.SelectionMode
        self.setSelectionMode(mode.ExtendedSelection if on else mode.SingleSelection)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 (Qt's name)
        """Let Ctrl and Shift add a part of the geometry to the others."""
        pressed = self.indexAt(event.position().toPoint())
        self._allow_several(self._is_part(pressed) and self._is_part(self.currentIndex()))
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt's name)
        """Let Shift and the arrows add a part of the geometry to the others."""
        self._allow_several(self._is_part(self.currentIndex()))
        super().keyPressEvent(event)

    def selectionCommand(  # noqa: N802 (Qt's name)
        self, index: QModelIndex | QPersistentModelIndex, event: QEvent | None = None
    ) -> QItemSelectionModel.SelectionFlag:
        """Select one row alone when the program asks, whatever keys a shortcut still holds."""
        if event is None:
            return _Select.ClearAndSelect | _Select.Rows
        return super().selectionCommand(index, event)


class GeometryRows(QObject):
    """What is selected and what is hidden among the rows of the geometry.

    Parameters
    ----------
    tree : ModelTree
        The model tree, with its model.

    Signals
    -------
    selection_changed()
        Other rows are selected (:attr:`selection`).
    hidden_changed(object)
        Other shapes are hidden in the view: the names of all that are.
    """

    selection_changed = Signal()
    hidden_changed = Signal(object)

    def __init__(self, tree: ModelTree) -> None:
        super().__init__(tree)
        self._tree = tree
        model = tree.model()
        assert isinstance(model, QStandardItemModel)
        self._model = model
        self._order: list[KeyPath] = []
        self._hidden: tuple[str, ...] = ()
        self._filling = False
        tree.selectionModel().selectionChanged.connect(lambda *_: self._selection_changed())
        model.itemChanged.connect(self._marked)

    @property
    def selection(self) -> tuple[KeyPath, ...]:
        """The key paths of the shapes, regions and boundaries selected, in the order they were."""
        return tuple(self._order)

    @property
    def hidden(self) -> tuple[str, ...]:
        """The shapes hidden in the view, which the model file does not say."""
        return self._hidden

    def item(self, path: KeyPath) -> QStandardItem | None:
        """Return the row of a shape, a region or a boundary."""
        return next((item for each, item in self._rows() if each == path), None)

    def select(self, paths: Sequence[KeyPath]) -> None:
        """Select rows, in this order; the form stays with the node that it is of."""
        rows = dict(self._rows())
        self._order = [path for path in paths if path in rows]
        chosen = self._tree.selectionModel()
        with QSignalBlocker(chosen):
            for path, item in rows.items():
                flag = _Select.Select if path in self._order else _Select.Deselect
                chosen.select(item.index(), flag | _Select.Rows)
        self._tree.viewport().update()
        self.selection_changed.emit()

    def hide_shapes(self, names: Sequence[str]) -> None:
        """Hide these shapes in the view and show the others."""
        if tuple(names) == self._hidden:
            return
        self._hidden = tuple(names)
        self._tick()
        self.hidden_changed.emit(self._hidden)

    @contextmanager
    def filling(self) -> Iterator[None]:
        """Keep what is selected and hidden while the rows of the tree are made again."""
        kept = self._order
        self._filling = True
        try:
            yield
        finally:
            self._filling = False
        shapes = [str(path[-1]) for path, _ in self._rows() if path[:-1] == SHAPES]
        self._tick()
        current = path_of(self._tree.currentIndex().data(PATH_ROLE))
        self._order = [current] if current is not None and is_part(current) else []
        if current in kept:
            self.select(kept)
        if any(name not in shapes for name in self._hidden):  # a new one of that name is seen
            self.hide_shapes([name for name in self._hidden if name in shapes])

    def _tick(self) -> None:
        """Show in the rows of the shapes which are hidden."""
        was, self._filling = self._filling, True
        for path, item in self._rows():
            if path[:-1] == SHAPES:
                hidden = path[-1] in self._hidden
                item.setCheckable(True)
                item.setCheckState(Qt.CheckState.Unchecked if hidden else Qt.CheckState.Checked)
        self._filling = was

    def _marked(self, item: QStandardItem) -> None:
        """Take a tick of the user."""
        path = None if self._filling else path_of(item.data(PATH_ROLE))
        if path is None or path[:-1] != SHAPES:
            return
        name, on = str(path[-1]), item.checkState() == Qt.CheckState.Checked
        if on == (name in self._hidden):
            others = [each for each in self._hidden if each != name]
            self._hidden = tuple(others if on else [*others, name])
            self.hidden_changed.emit(self._hidden)

    def _rows(self) -> Iterator[tuple[KeyPath, QStandardItem]]:
        pending = [self._model.item(row) for row in range(self._model.rowCount())]
        while pending:
            item = pending.pop(0)
            path = path_of(item.data(PATH_ROLE))
            if path is not None and is_part(path):
                yield path, item
            elif path is not None and path[:1] == ("geometry",):
                pending.extend(item.child(row) for row in range(item.rowCount()))

    def _selection_changed(self) -> None:
        if self._filling:
            return
        chosen = self._tree.selectionModel()
        now = [path for path, item in self._rows() if chosen.isSelected(item.index())]
        self._order = [p for p in self._order if p in now]
        self._order += [p for p in now if p not in self._order]
        if len(self._order) == 1 and (item := self.item(self._order[0])) is not None:
            # One was taken out of two: the form is of the one that is left.
            chosen.setCurrentIndex(item.index(), _Select.NoUpdate)
        self.selection_changed.emit()
