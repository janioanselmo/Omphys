"""The 3D view of the main window: the geometry preview, picking by click and by name.

A click (press and release without dragging) on the view picks the cell under the mouse; the
list of names beside it does the same without the mouse (ADR 0036 §8: everything the 3D view
does can be done from a list). Selecting a name in the list highlights its cells; activating it
(double-click or Enter) picks it. Both emit :attr:`GeometryView.picked` with a
:class:`~omphys_gui.model.geometry.Pick`.

The VTK window (``pyvistaqt.QtInteractor``) is made when the first preview is shown, and only
after a separate process found OpenGL 3.2 or later (:mod:`omphys_gui.model.graphics`; an older
OpenGL may end the process that tries it). If PyVista is missing or OpenGL is not enough, the
view says why and the list still works.
"""

from __future__ import annotations

from concurrent.futures import Future
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.geometry import Pick, Preview
from omphys_gui.model.graphics import PROBE_TIMEOUT_S, GraphicsCheck, start_graphics_check

KIND_ROLE = Qt.ItemDataRole.UserRole + 1
"""Item data role of the names list: ``(kind, name)``, or ``("entity", tag)``."""

_DRAG_PX = 4
"""A press and release farther apart than this is a rotation, not a click."""

_COLOR_CHOICES = (
    ("Regions", "regions"),
    ("Boundaries", "boundaries"),
    ("Interfaces", "interfaces"),
)


class GeometryView(QWidget):
    """The geometry preview with picking.

    Parameters
    ----------
    parent : QWidget, optional
        The owner.
    render : bool, optional
        Whether to draw in a VTK window; without it only the list of names is shown (tests,
        machines without OpenGL).
    graphics : GraphicsCheck, optional
        The answer of the OpenGL check; by default it runs (once per process) in a separate
        process from :meth:`prepare_graphics` or the first preview, and is read before the
        first drawing.

    Signals
    -------
    picked(object)
        A :class:`~omphys_gui.model.geometry.Pick`: a click on the view or a name activated.
    preview_requested()
        The user asked for the preview to be built again.
    """

    picked = Signal(object)
    preview_requested = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        render: bool = True,
        graphics: GraphicsCheck | None = None,
    ) -> None:
        super().__init__(parent)
        self.setAccessibleName(self.tr("3D view"))
        self._render = render
        self.graphics: GraphicsCheck | None = None
        """The OpenGL check's answer, once read (``None`` before the first drawing)."""
        self._graphics: Future[GraphicsCheck] | None = None
        if render and graphics is not None:
            self._graphics = Future()
            self._graphics.set_result(graphics)
        self.preview: Preview | None = None
        self.scene: Any = None
        self.plotter: Any = None
        self.highlighted: tuple[int, ...] = ()
        self._press: tuple[int, int] | None = None

        self.update_button = QPushButton(self.tr("&Update preview"), self)
        self.update_button.setAccessibleName(self.tr("Update the geometry preview"))
        self.update_button.clicked.connect(self.preview_requested.emit)
        self.color_box = QComboBox(self)
        self.color_box.setAccessibleName(self.tr("Colour the geometry by"))
        for text, value in _COLOR_CHOICES:
            self.color_box.addItem(self.tr(text), value)
        self.color_box.currentIndexChanged.connect(self._recolor)
        colour_label = QLabel(self.tr("Colour by"), self)
        colour_label.setBuddy(self.color_box)
        self.status = QLabel(self.tr("No preview yet."), self)
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setAccessibleName(self.tr("Geometry preview status"))
        bar = QHBoxLayout()
        bar.addWidget(self.update_button)
        bar.addWidget(colour_label)
        bar.addWidget(self.color_box)
        bar.addStretch(1)

        self.area = QWidget(self)
        self.area.setMinimumSize(200, 150)
        self._area_layout = QVBoxLayout(self.area)
        self._area_layout.setContentsMargins(0, 0, 0, 0)
        self.placeholder = QLabel(
            self.tr("The geometry shows here once the model has a geometry source."), self.area
        )
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)
        self._area_layout.addWidget(self.placeholder)

        self.names = QTreeWidget(self)
        self.names.setHeaderLabels([self.tr("Names in the geometry")])
        self.names.setAccessibleName(self.tr("Names in the geometry"))
        self.names.setToolTip(
            self.tr("Select a name to see it; double-click or Enter to pick it for the form.")
        )
        self.names.currentItemChanged.connect(self._name_selected)
        self.names.itemActivated.connect(self._name_activated)

        splitter = QSplitter(Qt.Orientation.Vertical, self)
        splitter.addWidget(self.area)
        splitter.addWidget(self.names)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(bar)
        layout.addWidget(splitter, 1)
        layout.addWidget(self.status)

    # ------------------------------------------------------------------ state
    @property
    def rendering(self) -> bool:
        """Whether the preview is drawn in a VTK window."""
        return self.scene is not None

    @property
    def color_by(self) -> str:
        """What the cells are coloured by: ``regions``, ``boundaries`` or ``interfaces``."""
        return str(self.color_box.currentData())

    def prepare_graphics(self) -> None:
        """Start the OpenGL check in the background (the main window does it with a preview)."""
        if self._render and self._graphics is None:
            self._graphics = start_graphics_check()

    def show_message(self, text: str) -> None:
        """Say something under the view (busy, failed, what was picked)."""
        self.status.setText(text)

    def show_preview(self, preview: Preview) -> None:
        """Show a new preview: draw it, and list its names."""
        self.preview = preview
        self._fill_names()
        if self._render and self.scene is None:
            self._make_scene()
        if self.scene is not None:
            self.scene.show(preview, self.color_by)
        self.highlight(())

    def clear(self) -> None:
        """Show no preview (the model has no geometry source)."""
        self.preview = None
        self.names.clear()
        self.highlighted = ()
        if self.plotter is not None:
            self.plotter.clear()
            self.scene.preview = None
            self.plotter.render()

    # ------------------------------------------------------------------ picking
    def pick_cell(self, cell: int) -> Pick:
        """Pick one cell of the preview: highlight its face and emit :attr:`picked`.

        Raises
        ------
        RuntimeError
            If no preview is shown.
        IndexError
            If there is no such cell.
        """
        if self.preview is None:
            raise RuntimeError("no preview to pick from")
        pick = self.preview.pick(cell)
        self.highlight(self.preview.cells_of_entity(pick.entity, pick.dimension))
        self.show_message(self.tr("Picked {0}").format(pick.text))
        self.picked.emit(pick)
        return pick

    def pick_at(self, x: float, y: float) -> Pick | None:
        """Pick the cell under a point of the VTK window (display coordinates)."""
        if self.scene is None:
            return None
        cell = self.scene.pick_at(x, y)
        return self.pick_cell(cell) if cell is not None else None

    def activate(self, kind: str, name: str | int) -> Pick | None:
        """Pick a name from the list (``kind`` regions, boundaries, interfaces; or an entity)."""
        if self.preview is None:
            return None
        if kind == "entity":
            cells = self.preview.cells_of_entity(int(name), self.preview.dimension - 1)
        else:
            cells = self.preview.cells_named(kind, str(name))
        return self.pick_cell(cells[0]) if cells else None

    def highlight(self, cells: tuple[int, ...] | list[int]) -> None:
        """Outline some cells; none to clear."""
        self.highlighted = tuple(cells)
        if self.scene is not None and self.scene.preview is not None:
            self.scene.highlight(self.highlighted)

    def highlight_names(self, kind: str, names: tuple[str, ...]) -> None:
        """Outline the cells of some names (those a form's field holds)."""
        if self.preview is None:
            return
        cells = [c for name in names for c in self.preview.cells_named(kind, name)]
        self.highlight(cells)

    # ------------------------------------------------------------------ internals
    def _make_scene(self) -> None:
        if not self._graphics_ok():
            return
        try:
            from pyvistaqt import QtInteractor

            from omphys_gui.view3d.scene import Scene

            plotter = QtInteractor(self.area)
        except Exception as error:  # noqa: BLE001 (no PyVista, no OpenGL: the list still works)
            self._render = False
            self.placeholder.setText(self.tr("No 3D view: {0}").format(error))
            return
        plotter.setAccessibleName(self.tr("3D view of the geometry"))
        self.placeholder.setVisible(False)
        self._area_layout.addWidget(plotter)
        plotter.iren.add_observer("LeftButtonPressEvent", self._pressed)
        plotter.iren.add_observer("LeftButtonReleaseEvent", self._released)
        self.plotter = plotter
        self.scene = Scene(plotter)

    def _graphics_ok(self) -> bool:
        """Read the OpenGL check (waiting for it if needed); off with the reason if not ok."""
        self.prepare_graphics()
        if self._graphics is None:
            return True
        try:
            check = self._graphics.result(timeout=PROBE_TIMEOUT_S)
        except TimeoutError:
            check = GraphicsCheck(ok=False, reason="the OpenGL test did not answer")
        self.graphics = check
        if check.ok:
            return True
        self._render = False
        self.placeholder.setText(check.message())
        self.show_message(self.tr("3D view off: {0}").format(check.reason))
        return False

    def _pressed(self, *_args: Any) -> None:
        x, y = self.plotter.iren.get_event_position()
        self._press = (int(x), int(y))

    def _released(self, *_args: Any) -> None:
        if self._press is None:
            return
        x, y = self.plotter.iren.get_event_position()
        start, self._press = self._press, None
        if abs(x - start[0]) <= _DRAG_PX and abs(y - start[1]) <= _DRAG_PX:
            self.pick_at(x, y)

    def _recolor(self, _index: int) -> None:
        if self.scene is not None:
            self.scene.recolor(self.color_by)

    def _fill_names(self) -> None:
        self.names.clear()
        preview = self.preview
        if preview is None:
            return
        groups = [
            (self.tr("Regions"), "regions", sorted(preview.region_tags)),
            (self.tr("Boundaries"), "boundaries", sorted(preview.boundary_tags)),
            (self.tr("Interfaces"), "interfaces", sorted(preview.interface_tags)),
        ]
        for title, kind, names in groups:
            top = QTreeWidgetItem(self.names, [f"{title} ({len(names)})"])
            for name in names:
                item = QTreeWidgetItem(top, [name])
                item.setData(0, KIND_ROLE, (kind, name))
        unnamed = preview.unnamed_facets()
        if unnamed:
            what = self.tr("Unnamed faces") if preview.dimension == 3 else self.tr("Unnamed edges")
            top = QTreeWidgetItem(self.names, [f"{what} ({len(unnamed)})"])
            for entity in unnamed:
                item = QTreeWidgetItem(top, [f"#{entity}"])
                item.setData(0, KIND_ROLE, ("entity", entity))
        self.names.expandAll()

    def _item_cells(self, item: QTreeWidgetItem | None) -> tuple[str, Any] | None:
        data = item.data(0, KIND_ROLE) if item is not None else None
        return (str(data[0]), data[1]) if isinstance(data, tuple | list) else None

    def _name_selected(self, current: QTreeWidgetItem | None, _previous: Any) -> None:
        found = self._item_cells(current)
        if found is None or self.preview is None:
            return
        kind, name = found
        if kind == "entity":
            self.highlight(self.preview.cells_of_entity(int(name), self.preview.dimension - 1))
        else:
            self.highlight(self.preview.cells_named(kind, str(name)))

    def _name_activated(self, item: QTreeWidgetItem, _column: int) -> None:
        found = self._item_cells(item)
        if found is not None:
            self.activate(*found)

    def close_view(self) -> None:
        """Free the VTK window (when the main window closes)."""
        if self.plotter is not None:
            self.plotter.close()
            self.plotter = None
            self.scene = None
