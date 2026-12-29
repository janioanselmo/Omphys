"""The 3D view of the main window: the geometry preview, picking by click and by name.

A click (press and release without dragging) on the view picks the cell under the mouse; the
list of names beside it does the same without the mouse (ADR 0036 §8: everything the 3D view
does can be done from a list). Selecting a name in the list highlights its cells; activating it
(double-click or Enter) picks it. Both emit :attr:`GeometryView.picked` with a
:class:`~omphys_gui.model.geometry.Pick`.

The VTK window is made when the first preview is shown (:mod:`omphys_gui.view3d.canvas`). If
PyVista is missing or OpenGL is not enough, the view says why and the list still works.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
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
from omphys_gui.model.graphics import GraphicsCheck
from omphys_gui.model.language import later
from omphys_gui.qt.panels import CompactBox, paint_of
from omphys_gui.view3d.canvas import Canvas

KIND_ROLE = Qt.ItemDataRole.UserRole + 1
"""Item data role of the names list: ``(kind, name)``, ``("entity", tag)`` or
``("touching", place)``."""

_DRAG_PX = 4
"""A press and release farther apart than this is a rotation, not a click."""

_COLOR_CHOICES = (
    (later("Regions"), "regions"),
    (later("Boundaries"), "boundaries"),
    (later("Interfaces"), "interfaces"),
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
    area_picked(object)
        A tuple of picks: the faces seen wholly inside a rectangle drawn on the view, or
        several names of the list picked together.
    preview_requested()
        The user asked for the preview to be built again.
    names_requested(object)
        The user asked to name faces without a name: a tuple of their tags.
    interface_requested(int)
        A pair of regions that touch was activated: its place in ``preview.touching``.
    """

    picked = Signal(object)
    area_picked = Signal(object)
    preview_requested = Signal()
    names_requested = Signal(object)
    interface_requested = Signal(int)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        render: bool = True,
        graphics: GraphicsCheck | None = None,
    ) -> None:
        super().__init__(parent)
        self.setAccessibleName(self.tr("3D view"))
        self.preview: Preview | None = None
        self.scene: Any = None
        self.highlighted: tuple[int, ...] = ()
        self.hidden_shapes: tuple[str, ...] = ()
        self._press: tuple[int, int] | None = None

        self.update_button = QPushButton(self.tr("&Update preview"), self)
        self.update_button.setAccessibleName(self.tr("Update the geometry preview"))
        self.update_button.clicked.connect(self.preview_requested.emit)
        self.color_box = CompactBox(self)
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
        self.rectangle_button = QPushButton(self.tr("Select &rectangle"), self)
        self.rectangle_button.setCheckable(True)
        self.rectangle_button.setEnabled(False)  # until something is drawn
        self.rectangle_button.setAccessibleName(self.tr("Select faces with a rectangle"))
        self.rectangle_button.setToolTip(
            self.tr(
                "Drag a rectangle on the view instead of turning it: the visible faces wholly "
                "inside are added to the form's field. Press again to turn the view."
            )
        )
        self.rectangle_button.toggled.connect(self._rectangle_mode)
        self.name_button = QPushButton(self.tr("&Name faces..."), self)
        self.name_button.setEnabled(False)  # until a rectangle takes faces without a name
        self.name_button.setAccessibleName(self.tr("Name the selected faces"))
        self.name_button.setToolTip(
            self.tr(
                "Name the faces of the last selection that have no name: one boundary for all, "
                "or a numbered series. Select them with a rectangle, or several in the list of "
                "names (Ctrl or Shift)."
            )
        )
        self.name_button.clicked.connect(lambda _checked=False: self._ask_names())
        self.unnamed: tuple[int, ...] = ()
        """The faces without a name in the last selection."""
        self._turning: Any = None
        bar = QHBoxLayout()
        bar.addWidget(self.update_button)
        bar.addWidget(colour_label)
        bar.addWidget(self.color_box)
        bar.addWidget(self.rectangle_button)
        bar.addStretch(1)

        self.canvas = Canvas(
            self,
            name=self.tr("3D view of the geometry"),
            hint=self.tr("The geometry shows here once the model has a geometry source."),
            without=self.tr("The list of names below still picks."),
            render=render,
            graphics=graphics,
        )

        self.names = QTreeWidget(self)
        self.names.setHeaderLabels([self.tr("Names in the geometry")])
        self.names.setAccessibleName(self.tr("Names in the geometry"))
        self.names.setToolTip(
            self.tr(
                "Select a name to see it; double-click or Enter to pick it for the form. With "
                "several selected (Ctrl or Shift), Enter picks them all."
            )
        )
        self.names.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.names.currentItemChanged.connect(self._name_selected)
        self.names.itemSelectionChanged.connect(self._names_selected)
        self.names.itemActivated.connect(self._name_activated)

        splitter = QSplitter(Qt.Orientation.Vertical, self)
        splitter.addWidget(self.canvas)
        splitter.addWidget(self.names)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([300, 100])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(bar)
        layout.addWidget(splitter, 1)
        below = QHBoxLayout()  # beside the list it names from; the bar above is wide enough
        below.addWidget(self.status, 1)
        below.addWidget(self.name_button)
        layout.addLayout(below)

    def add_tools(self, tools: QWidget) -> None:
        """Put a bar of tools above the view."""
        layout = self.layout()
        assert isinstance(layout, QVBoxLayout)
        layout.insertWidget(0, tools)

    # ------------------------------------------------------------------ state
    @property
    def rendering(self) -> bool:
        """Whether the preview is drawn in a VTK window."""
        return self.scene is not None

    @property
    def plotter(self) -> Any:
        """The VTK window (``pyvistaqt.QtInteractor``), or ``None``."""
        return self.canvas.plotter

    @property
    def placeholder(self) -> QLabel:
        """The text shown where there is no VTK window."""
        return self.canvas.placeholder

    @property
    def graphics(self) -> GraphicsCheck | None:
        """The OpenGL check's answer, once read (``None`` before the first drawing)."""
        return self.canvas.graphics

    @property
    def color_by(self) -> str:
        """What the cells are coloured by: ``regions``, ``boundaries`` or ``interfaces``."""
        return str(self.color_box.currentData())

    def prepare_graphics(self) -> None:
        """Start the OpenGL check in the background (the main window does it with a preview)."""
        self.canvas.prepare()

    def show_message(self, text: str) -> None:
        """Say something under the view (busy, failed, what was picked)."""
        self.status.setText(text)

    def show_state(self, text: str) -> None:
        """Say why there is no preview yet: under the view and, until the first one, in it."""
        self.show_message(text)
        self.canvas.say(text)

    def show_preview(self, preview: Preview) -> None:
        """Show a new preview: draw it, and list its names."""
        self.canvas.say()
        self.preview = preview
        self._keep_unnamed(())
        self._fill_names()
        if self.scene is None:
            self._make_scene()
        if self.scene is not None:
            hidden = preview.cells_only_of(self.hidden_shapes)
            self.scene.show(preview, self.color_by, hidden)
        self.highlight(())

    def hide_shapes(self, names: Sequence[str]) -> None:
        """Draw the geometry without what these shapes alone make, now and in later previews."""
        self.hidden_shapes = tuple(names)
        if self.scene is not None and self.preview is not None:
            self.scene.hide(self.preview.cells_only_of(self.hidden_shapes))

    def clear(self) -> None:
        """Show no preview (the model has no geometry source)."""
        self.preview = None
        self._keep_unnamed(())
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
        self.highlight(
            self.preview.cells_unused(pick.shape)
            if pick.shape
            else self.preview.cells_of_entity(pick.entity, pick.dimension)
        )
        self.show_message(self.tr("Picked {0}").format(pick.text))
        self.picked.emit(pick)
        return pick

    def pick_at(self, x: float, y: float) -> Pick | None:
        """Pick the cell under a point of the VTK window (display coordinates)."""
        if self.scene is None:
            return None
        cell = self.scene.pick_at(x, y)
        return self.pick_cell(cell) if cell is not None else None

    def pick_area(self, x0: float, y0: float, x1: float, y1: float) -> tuple[Pick, ...]:
        """Pick the faces seen wholly inside a rectangle of the VTK window.

        They are highlighted and emitted together, by :attr:`area_picked`.
        """
        if self.scene is None or self.preview is None:
            return ()
        cells = [
            self.preview.cells_of_entity(entity, self.preview.dimension - 1)
            for entity in self.scene.facets_in(x0, y0, x1, y1)
        ]
        picks = tuple(self.preview.pick(found[0]) for found in cells)
        self.highlight([c for found in cells for c in found])
        self.show_message(
            self.tr("{0} faces in the rectangle").format(len(picks))
            if picks
            else self.tr("No face is wholly inside the rectangle.")
        )
        self._keep_unnamed(
            [p.entity for p in picks if p.facet and not p.boundary and not p.interface]
        )
        if picks:
            self.area_picked.emit(picks)
        return picks

    def activate(self, kind: str, name: str | int) -> Pick | None:
        """Pick a name from the list.

        ``kind`` is regions, boundaries, interfaces, shapes (in no region) or entity.
        """
        if self.preview is None:
            return None
        cells = self._cells_of(kind, name)
        return self.pick_cell(cells[0]) if cells else None

    def _cells_of(self, kind: str, name: str | int) -> tuple[int, ...]:
        """Return the cells of a name of the list, or of a face without one."""
        if self.preview is None:
            return ()
        if kind == "entity":
            return tuple(self.preview.cells_of_entity(int(name), self.preview.dimension - 1))
        return tuple(self.preview.cells_named(kind, str(name)))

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
    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt's name)
        """Draw again in the colours of a new palette (light or dark)."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and getattr(self, "scene", None) is not None:
            self.scene.repaint(paint_of(self.palette()))

    def _make_scene(self) -> None:
        plotter = self.canvas.open()
        if plotter is None:
            if self.graphics is not None and not self.graphics.ok:
                self.show_message(self.tr("3D view off: {0}").format(self.graphics.reason))
            return
        from omphys_gui.view3d.scene import Scene

        plotter.iren.add_observer("LeftButtonPressEvent", self._pressed)
        plotter.iren.add_observer("LeftButtonReleaseEvent", self._released)
        self.scene = Scene(plotter, paint_of(self.palette()))
        self.rectangle_button.setEnabled(True)

    def _rectangle_mode(self, on: bool) -> None:
        """Make a drag draw a rectangle, or turn the view again."""
        if self.scene is None:
            return
        interactor = self.plotter.iren.interactor
        if on:
            import vtk  # type: ignore[import-untyped]

            self._turning = interactor.GetInteractorStyle()
            style = vtk.vtkInteractorStyleRubberBand2D()
            style.AddObserver("SelectionChangedEvent", self._rectangle_drawn)
            interactor.SetInteractorStyle(style)
        elif self._turning is not None:
            interactor.SetInteractorStyle(self._turning)
            self._turning = None

    def _rectangle_drawn(self, style: Any, _event: str) -> None:
        (x0, y0), (x1, y1) = style.GetStartPosition(), style.GetEndPosition()
        if abs(x1 - x0) > _DRAG_PX or abs(y1 - y0) > _DRAG_PX:  # else a click, picked as one
            self.pick_area(x0, y0, x1, y1)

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
        if preview.unused:
            groups.append((self.tr("Shapes in no region"), "shapes", list(preview.unused)))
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
                face = preview.face(entity)
                sides = ", ".join(face.names) if face is not None else ""
                item = QTreeWidgetItem(top, [f"#{entity} {sides}".rstrip()])
                item.setData(0, KIND_ROLE, ("entity", entity))
        if preview.touching:
            what = self.tr("Regions that touch, without an interface")
            top = QTreeWidgetItem(self.names, [f"{what} ({len(preview.touching)})"])
            for place, pair in enumerate(preview.touching):
                item = QTreeWidgetItem(top, [" | ".join(pair.between)])
                item.setToolTip(0, self.tr("Double-click or Enter to name an interface here"))
                item.setData(0, KIND_ROLE, ("touching", place))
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
        elif kind == "touching":
            self.highlight(self.preview.touching[int(name)].cells)
        else:
            self.highlight(self.preview.cells_named(kind, str(name)))

    def _names_selected(self) -> None:
        """Take the faces without a name selected in the list; outline them when several."""
        if self.preview is None:
            return
        found = [self._item_cells(item) for item in self.names.selectedItems()]
        entities = [int(f[1]) for f in found if f is not None and f[0] == "entity"]
        self._keep_unnamed(entities)
        if len(entities) > 1:
            facet = self.preview.dimension - 1
            self.highlight([c for e in entities for c in self.preview.cells_of_entity(e, facet)])

    def _keep_unnamed(self, entities: Sequence[int]) -> None:
        self.unnamed = tuple(entities)
        self.name_button.setEnabled(bool(entities))

    def _ask_names(self) -> None:
        if self.unnamed:
            self.names_requested.emit(self.unnamed)

    def _name_activated(self, item: QTreeWidgetItem, _column: int) -> None:
        found = self._item_cells(item)
        several = self._selected_cells() if item.isSelected() else []
        if len(several) > 1:
            self._pick_together(several)
        elif found is not None and found[0] == "touching":
            self.interface_requested.emit(int(found[1]))
        elif found is not None:
            self.activate(*found)

    def _selected_cells(self) -> list[tuple[int, ...]]:
        """Return the cells of each name selected in the list (of pairs that touch, none)."""
        found = [self._item_cells(item) for item in self.names.selectedItems()]
        cells = [self._cells_of(*each) for each in found if each and each[0] != "touching"]
        return [each for each in cells if each]

    def _pick_together(self, several: Sequence[tuple[int, ...]]) -> None:
        """Do from the list what a rectangle does on the view."""
        assert self.preview is not None
        picks = tuple(self.preview.pick(cells[0]) for cells in several)
        self.highlight([cell for cells in several for cell in cells])
        self.show_message(self.tr("Picked {0} names of the list").format(len(picks)))
        self.area_picked.emit(picks)

    def close_view(self) -> None:
        """Free the VTK window (when the main window closes)."""
        self.canvas.shut()
        self.scene = None
