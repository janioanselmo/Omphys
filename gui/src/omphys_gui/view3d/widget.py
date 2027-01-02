"""The 3D view of the main window: the geometry preview, picking by click and by name.

A click (press and release without dragging) on the view picks the cell under the mouse; the
list of names beside it does the same without the mouse (ADR 0036 §8: everything the 3D view
does can be done from a list). A right-click, or the menu key on a name of the list, asks for the
menu of that place (:attr:`GeometryView.menu_requested`). Selecting a name in the list highlights
its cells; activating it (double-click or Enter) picks it. Both emit :attr:`GeometryView.picked`
with a :class:`~omphys_gui.model.geometry.Pick`.

The VTK window is made when the first preview is shown (:mod:`omphys_gui.view3d.canvas`). If
PyVista is missing or OpenGL is not enough, the view says why and the list still works.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from PySide6.QtCore import QEvent, QObject, QPoint, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QContextMenuEvent, QCursor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QToolTip,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model import placing
from omphys_gui.model.conditions import Shown
from omphys_gui.model.drawing import Drawing, ground_of
from omphys_gui.model.geometry import Pick, Preview, Seen
from omphys_gui.model.graphics import GraphicsCheck
from omphys_gui.model.language import later
from omphys_gui.qt.drawing import DrawingPanel
from omphys_gui.qt.legend import Legend, MaterialsLegend
from omphys_gui.qt.panels import CompactBox, paint_of
from omphys_gui.qt.placing import PlacingRow
from omphys_gui.view3d.canvas import Canvas
from omphys_gui.view3d.framing import Framing

KIND_ROLE = Qt.ItemDataRole.UserRole + 1
"""Item data role of the names list: ``(kind, name)``, ``("entity", tag)`` or
``("touching", place)``."""

NAMES_KEY = "view/names"
"""Key of the choice to see the list of names under the geometry (folded by default)."""

_DRAG_PX = 4
"""A press and release farther apart than this is a rotation, not a click."""

_COLOR_CHOICES = (
    (later("Regions"), "regions"),
    (later("Materials"), "materials"),
    (later("Boundaries"), "boundaries"),
    (later("Interfaces"), "interfaces"),
)


@dataclass(frozen=True, slots=True)
class _Placing:
    """The shape with handles: what the model has of it, and where the view has it."""

    shape: dict[str, Any]
    space: str
    handles: tuple[placing.Handle, ...]
    middle: placing.Point
    pose: placing.Pose  # from where the preview has it to where the model has it now
    contour: Any


def _near(a: tuple[int, int], b: tuple[int, int]) -> bool:
    """Whether two points of the window are as close as in a click."""
    return abs(a[0] - b[0]) <= _DRAG_PX and abs(a[1] - b[1]) <= _DRAG_PX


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
    menu_requested(object, object)
        A :class:`~omphys_gui.model.geometry.Pick` and a point of the screen (``QPoint``): the
        user asked what can be done there.
    names_requested(object)
        The user asked to name faces without a name: a tuple of their tags.
    interface_requested(int)
        A pair of regions that touch was activated: its place in ``preview.touching``.
    drawn(object)
        An outline was closed on the drawing sheet: its
        :class:`~omphys_gui.model.drawing.Drawing`. It stays there until the next preview, or
        :meth:`stop_drawing`.
    drawing_given_up()
        The user left the drawing sheet without an outline.
    placed(object)
        The shape with handles was moved or turned: its new ``move`` or ``rotate``, by key.
    all_wanted()
        The user asked to see all again: who hid shapes here is to show them.
    """

    picked = Signal(object)
    area_picked = Signal(object)
    menu_requested = Signal(object, object)
    names_requested = Signal(object)
    interface_requested = Signal(int)
    drawn = Signal(object)
    drawing_given_up = Signal()
    placed = Signal(object)
    all_wanted = Signal()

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
        self._unseen: dict[str, bool] = {}  # the regions hidden, and those see-through: False
        self._press: tuple[int, int] | None = None
        self._right_press: tuple[int, int] | None = None
        self._mesh_lines = False
        self._conditions: tuple[Shown, ...] = ()
        self._materials: Mapping[str, str] = {}
        self._places: Any = None  # where the symbols of the preview shown go
        self.symbols: Any = None
        """The symbols of the conditions (:class:`~omphys_gui.view3d.symbols.Symbols`)."""
        self.handles: Any = None
        """The handles of the shape selected (:class:`~omphys_gui.view3d.handles.Handles`)."""
        self._placing: _Placing | None = None
        self._placed_key: Any = None
        self._on_handle = False
        """Whether the button went down on a handle: the camera does not have the mouse."""
        self._strayed = False
        """Whether the mouse went away since then: brought back, it is a drag and no click."""
        self._hovered = ""
        self.takes_regions: Callable[[], bool] = lambda: False
        """Whether a click is to give a region, so that the sides near it do not catch it."""

        self.axis_names: Callable[[], Sequence[str]] = lambda: ("x", "y", "z")
        """The names of the coordinates of the model."""
        self.pairs: Callable[[], Mapping[str, Sequence[str]]] = dict
        """The two regions of each interface of the model."""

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
        self._ground_from: Preview | None = None
        self.bar = QWidget(self)
        bar = QHBoxLayout(self.bar)
        bar.setContentsMargins(0, 0, 0, 0)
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
        self.framing = Framing(self.canvas, self._frame, self)
        """The button that shows the whole, the axes and the scale."""
        self.framing.button.setText(self.tr("Frame"))
        bar.addWidget(self.framing.button)

        self.names = QTreeWidget(self)
        self.names.setHeaderHidden(True)  # the line under it says what it is
        self.names.setAccessibleName(self.tr("Names in the geometry"))
        self.names.setToolTip(
            self.tr(
                "Select a name to see it; double-click or Enter to pick it for the form. With "
                "several selected (Ctrl or Shift), Enter picks them all. A right-click or the "
                "menu key shows what can be added there."
            )
        )
        for part in (self.names, self.names.viewport()):
            part.installEventFilter(self)
        self.names.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.names.currentItemChanged.connect(self._name_selected)
        self.names.itemSelectionChanged.connect(self._names_selected)
        self.names.itemActivated.connect(self._name_activated)

        self.names_button = QToolButton(self)
        """Folds the list of names into a line, and opens it above."""
        self.names_button.setCheckable(True)
        self.names_button.setAutoRaise(True)
        self.names_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.names_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.names_button.setToolTip(
            self.tr("Regions, boundaries, interfaces and faces by name, to see and pick them")
        )
        self.names_button.setChecked(str(QSettings().value(NAMES_KEY, "false")).lower() == "true")
        self.names_button.toggled.connect(self._show_names)
        self.names_button.clicked.connect(lambda on: QSettings().setValue(NAMES_KEY, on))

        self.sheet = DrawingPanel(self)
        """Where an outline is drawn, in the place of the canvas."""
        self.sheet.finished.connect(self.drawn.emit)
        self.sheet.given_up.connect(self._give_up_drawing)
        self._pages = QStackedWidget(self)
        self._pages.addWidget(self.canvas)
        self._pages.addWidget(self.sheet)
        splitter = QSplitter(Qt.Orientation.Vertical, self)
        splitter.addWidget(self._pages)
        splitter.addWidget(self.names)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([300, 100])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.bar)
        self.legend = Legend(self)
        self.legend.toggled.connect(lambda _on: self._draw_conditions())
        layout.addWidget(self.legend)
        self.materials_legend = MaterialsLegend(self)
        layout.addWidget(self.materials_legend)
        self.unseen_row = QWidget(self)
        """What of the geometry is not seen now, and the button that brings it all back."""
        unseen = QHBoxLayout(self.unseen_row)
        unseen.setContentsMargins(0, 0, 0, 0)
        self.unseen_label = QLabel(self.unseen_row)
        self.unseen_label.setTextFormat(Qt.TextFormat.PlainText)
        self.unseen_label.setWordWrap(True)
        self.all_button = QPushButton(self.tr("Show &all"), self.unseen_row)
        self.all_button.setToolTip(
            self.tr("See every region and every shape of the geometry again")
        )
        self.all_button.clicked.connect(lambda _checked=False: self.show_all())
        unseen.addWidget(self.unseen_label, 1)
        unseen.addWidget(self.all_button)
        self.unseen_row.setVisible(False)
        layout.addWidget(self.unseen_row)
        self.row = PlacingRow(self)
        self.row.typed.connect(self._typed)
        layout.addWidget(self.row)
        layout.addWidget(splitter, 1)
        layout.addWidget(self.status)
        below = QHBoxLayout()  # under the list it names from; the bar above is wide enough
        below.addWidget(self.names_button)
        below.addStretch(1)
        below.addWidget(self.name_button)
        layout.addLayout(below)
        self._show_names()

    def add_tools(self, tools: QWidget) -> None:
        """Put a bar of tools above the view."""
        layout = self.layout()
        assert isinstance(layout, QVBoxLayout)
        layout.insertWidget(0, tools)

    # ------------------------------------------------------------------ state
    @property
    def is_solid(self) -> bool:
        """Whether the geometry shown is 3D: only its faces are seen."""
        return self.preview is not None and self.preview.dimension == 3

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
        """What the cells are coloured by, one of :data:`~omphys_gui.view3d.scene.COLOR_BY`."""
        return str(self.color_box.currentData())

    def prepare_graphics(self) -> None:
        """Start the OpenGL check in the background (the main window does it with a preview)."""
        self.canvas.prepare()

    def show_message(self, text: str) -> None:
        """Say something under the view (busy, failed, what was picked)."""
        self.status.setText(text)

    def show_state(self, text: str) -> None:
        """Say why there is no preview yet: under the view and, while there is none, in it."""
        self.show_message(text)
        self.canvas.say(text)

    def show_preview(self, preview: Preview) -> None:
        """Show a new preview: draw it, and list its names."""
        self.stop_drawing()
        self.canvas.say()
        self.place(None)
        self.preview = preview
        regions = preview.region_tags if self.is_solid else {}
        self._unseen = {name: on for name, on in self._unseen.items() if name in regions}
        self._say_unseen()
        self._keep_unnamed(())
        self._fill_names()
        self._say_materials()
        if self.scene is None:
            self._make_scene()
        if self.scene is None:
            self.names_button.setChecked(True)  # nothing else picks; the choice stays as it was
        if self.scene is not None:
            self.canvas.cover(on=False)
            self.scene.show(preview, self.color_by, self._seen(preview))
            self._draw_axes()
        self._places = None
        self._draw_conditions()
        self.highlight(())

    def show_mesh_lines(self, on: bool) -> None:
        """Draw the lines of the mesh, now and in later previews, or only the shapes."""
        self._mesh_lines = on
        if self.scene is not None:
            self.scene.show_mesh_lines(on)

    def _draw_axes(self) -> None:
        assert self.preview is not None
        names = tuple(self.axis_names())[: self.preview.dimension]
        self.framing.show(self._drawing, names, self.scene.paint, turns=self.is_solid)

    def _frame(self) -> None:
        if self.scene is not None:
            self.scene.frame()

    def hide_shapes(self, names: Sequence[str]) -> None:
        """Draw the geometry without what these shapes alone make, now and in later previews."""
        self.hidden_shapes = tuple(names)
        self._see()

    @property
    def hidden_regions(self) -> tuple[str, ...]:
        """The regions of a solid that are not drawn: their faces against others still are."""
        return tuple(name for name, hidden in self._unseen.items() if hidden)

    @property
    def faint_regions(self) -> tuple[str, ...]:
        """The regions of a solid that let what is behind them be seen, and be clicked."""
        return tuple(name for name, hidden in self._unseen.items() if not hidden)

    @property
    def sees_all(self) -> bool:
        """Whether nothing is hidden nor see-through."""
        return not self._unseen and not self.hidden_shapes

    def hide_region(self, region: str, on: bool = True) -> None:
        """Hide a region of a solid, now and in later previews, or show it again."""
        self._change_unseen(region, hidden=True, on=on)

    def see_through(self, region: str, on: bool = True) -> None:
        """Make a region of a solid see-through, now and in later previews, or whole again."""
        self._change_unseen(region, hidden=False, on=on)

    def _change_unseen(self, region: str, *, hidden: bool, on: bool) -> None:
        self._unseen.pop(region, None)
        if on:
            self._unseen[region] = hidden
            self.highlight(())  # the colour of what was clicked would hide what is inside
        self._see()

    def rename_region(self, old: str, new: str) -> None:
        """Keep a region as it is seen under its new name."""
        self._unseen = {new if name == old else name: on for name, on in self._unseen.items()}
        self._say_unseen()

    def show_all(self) -> None:
        """See all of the geometry again."""
        inside = self.all_button.hasFocus()
        self._unseen = {}
        self._see()
        if self.hidden_shapes:
            self.all_wanted.emit()
        if inside:  # the button goes away
            self.color_box.setFocus()

    def regions_at(self, pick: Pick) -> tuple[str, ...]:
        """Return the regions of a place: the two that a face lies between, or its own."""
        if self.preview is None or not pick.facet:
            return (pick.region,) if pick.region else ()
        return self.preview.around(self.pairs())[pick.cell]

    def _seen(self, preview: Preview) -> Seen:
        return preview.seen(
            self.hidden_shapes, self.hidden_regions, self.faint_regions, self.pairs()
        )

    def _see(self) -> None:
        """Draw what is seen now, and say what is not."""
        self._say_unseen()
        if self.scene is not None and self.preview is not None:
            self.scene.show_seen(self._seen(self.preview))
            self._draw_conditions()

    def _say_unseen(self) -> None:
        said = [
            text.format(", ".join(names))
            for text, names in (
                (self.tr("Hidden: {0}"), (*self.hidden_regions, *self.hidden_shapes)),
                (self.tr("See-through: {0}"), self.faint_regions),
            )
            if names
        ]
        self.unseen_label.setText(" \N{MIDDLE DOT} ".join(said))
        on = bool(said) and self.preview is not None and self.sheet.isHidden()
        self.unseen_row.setVisible(on)

    def show_conditions(self, conditions: Sequence[Shown]) -> None:
        """Show on the geometry where some conditions are, with a line that says what each is."""
        conditions = tuple(conditions)
        if conditions == self._conditions:
            return
        self._conditions = conditions
        self.legend.show_conditions(conditions)
        self._draw_conditions()

    def show_materials(self, materials: Mapping[str, str]) -> None:
        """Take the name of the material of each region, to colour the geometry by them."""
        if materials != self._materials:
            self._materials = dict(materials)
            self._say_materials()
            if self.scene is not None:
                self.scene.show_materials(materials)

    def _say_materials(self) -> None:
        """Say what the colours are, where they are of the materials."""
        regions = tuple(self.preview.region_tags) if self.preview is not None else ()
        self.materials_legend.show_materials(self._materials, regions)
        self.materials_legend.setVisible(
            self.color_by == "materials" and bool(regions) and self.sheet.isHidden()
        )

    def _draw_conditions(self) -> None:
        if self.scene is None or self.preview is None:
            return
        on = self.legend.box.isChecked() and bool(self._conditions)
        if self.symbols is None:
            if not on:
                return
            from omphys_gui.view3d.symbols import Symbols

            self.symbols = Symbols(self._drawing)
        if on:
            from omphys_gui.view3d.symbols import Places

            if self._places is None:
                self._places = Places(self.preview)
            self._places.hidden = frozenset(self._seen(self.preview).hidden)
            self.symbols.scale = self.devicePixelRatioF()
            self.symbols.show(self.scene, self._places, self._conditions, self.scene.paint)
        else:
            self.symbols.hide()
        self._drawing.render()

    def clear(self) -> None:
        """Show no preview: the model has no geometry source, or it is another model."""
        if self.drawing is None:
            self.stop_drawing()  # what it has is not in the model any more
        self.place(None)
        self.preview = None
        self._unseen = {}
        self._say_unseen()
        self._keep_unnamed(())
        self.names.clear()
        self._show_names()
        self._say_materials()
        self.highlighted = ()
        self._places = None
        if self.plotter is not None:
            if self.symbols is not None:
                self.symbols.hide()
            self.framing.hide()
            self.plotter.clear()
            self.scene.preview = None
            self.plotter.render()
        self.canvas.cover(on=True)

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
        pick = self._outlined(cell)
        self.picked.emit(pick)
        return pick

    def _outlined(self, cell: int) -> Pick:
        """Outline the face of a cell, and say what it is."""
        assert self.preview is not None
        pick = self.preview.pick(cell)
        self.highlight(
            self.preview.cells_unused(pick.shape)
            if pick.shape
            else self.preview.cells_of_entity(pick.entity, pick.dimension)
        )
        self.show_message(self.tr("Picked {0}").format(pick.text))
        return pick

    def menu_at(self, x: float, y: float) -> Pick | None:
        """Ask for the menu of what is under a point of the VTK window (display coordinates)."""
        if self.scene is None or self.preview is None:
            return None
        cell = self._side_near(x, y, regions=False)  # whatever the form takes, a side has a menu
        if cell is None:
            cell = self.scene.pick_at(x, y)
        if cell is None:
            return None
        pick = self._outlined(cell)
        self.menu_requested.emit(pick, QCursor.pos())
        return pick

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt's name)
        """Open the menu of a name of the list, with the mouse or the keyboard."""
        if event.type() != QEvent.Type.ContextMenu or not isinstance(event, QContextMenuEvent):
            return super().eventFilter(watched, event)
        by_key = event.reason() == QContextMenuEvent.Reason.Keyboard
        if not by_key and watched is self.names:
            return False  # its viewport had it, with a point of its own
        item = self.names.currentItem() if by_key else self.names.itemAt(event.pos())
        found = self._item_cells(item)
        if item is None or found is None or self.preview is None:
            return True
        cells = (
            self.preview.touching[int(found[1])].cells
            if found[0] == "touching"
            else self._cells_of(*found)
        )
        if cells:
            under = self.names.visualItemRect(item).bottomLeft() + QPoint(20, 0)
            place = self.names.viewport().mapToGlobal(under) if by_key else event.globalPos()
            pick = self.preview.pick(cells[0])
            if found[0] == "regions":  # in 3D its cells are faces, and the region was asked for
                pick = replace(pick, facet=False, boundary="", interface="", between=())
            self.highlight(cells)
            self.menu_requested.emit(pick, place)
        return True

    def pick_at(self, x: float, y: float) -> Pick | None:
        """Pick the cell under a point of the VTK window (display coordinates)."""
        if self.scene is None:
            return None
        cell = self._side_near(x, y)
        if cell is None:
            cell = self.scene.pick_at(x, y)
        return self.pick_cell(cell) if cell is not None else None

    def _side_near(self, x: float, y: float, *, regions: bool = True) -> int | None:
        """Return the cell of the side of a flat geometry that a click here takes."""
        from omphys_gui.view3d.scene import CATCH_PX

        if self.scene is None or self.preview is None or (regions and self.takes_regions()):
            return None
        reach = CATCH_PX * self.devicePixelRatioF()
        cell: int | None = self.scene.side_near(x, y, reach)
        return cell

    def _point_out(self, *_args: Any) -> None:
        """Show, before the click, the side of a flat geometry that it would take."""
        if self.scene is None or self.preview is None or self.preview.dimension > 2:
            return
        interactor = self.plotter.iren.interactor
        busy = self._press is not None or interactor.GetInteractorStyle().GetState()
        cell = None
        if not (busy or self._on_handle or self._hovered or self.rectangle_button.isChecked()):
            cell = self._side_near(*interactor.GetEventPosition())
        self.scene.hint(
            self.preview.cells_of_entity(
                self.preview.entity[cell], self.preview.cell_dimension[cell]
            )
            if cell is not None
            else ()
        )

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
            if self.preview is not None:
                self._draw_axes()
            self._draw_conditions()

    def _make_scene(self) -> None:
        plotter = self.canvas.open()
        if plotter is None:
            if self.graphics is not None and not self.graphics.ok:
                self.show_message(self.tr("3D view off: {0}").format(self.graphics.reason))
            return
        from omphys_gui.view3d.scene import Scene

        plotter.iren.add_observer("LeftButtonPressEvent", self._pressed)
        plotter.iren.add_observer("LeftButtonReleaseEvent", self._released)
        plotter.iren.add_observer("RightButtonPressEvent", self._right_pressed)
        plotter.iren.add_observer("RightButtonReleaseEvent", self._right_released)
        self._watch(plotter.iren.interactor)
        plotter.iren.add_observer("MouseMoveEvent", self._point_out)
        plotter.iren.add_observer("LeaveEvent", lambda *_: self.scene.hint(()))
        self.scene = Scene(plotter, paint_of(self.palette()), mesh_lines=self._mesh_lines)
        self.scene.show_materials(self._materials)
        self.rectangle_button.setEnabled(True)

    def _rectangle_mode(self, on: bool) -> None:
        """Make a drag draw a rectangle, or turn the view again."""
        if self.scene is None:
            return
        interactor = self.plotter.iren.interactor
        if self.handles is not None:
            self.handles.set_visible(not on)
            self.plotter.render()
        if on:
            import vtk  # type: ignore[import-untyped]

            self._turning = interactor.GetInteractorStyle()
            style = vtk.vtkInteractorStyleRubberBand2D()
            style.AddObserver("SelectionChangedEvent", self._rectangle_drawn)
            style.AddObserver("RightButtonReleaseEvent", self._right_released)
            interactor.SetInteractorStyle(style)
        elif self._turning is not None:
            interactor.SetInteractorStyle(self._turning)
            self._turning = None

    def _rectangle_drawn(self, style: Any, _event: str) -> None:
        (x0, y0), (x1, y1) = style.GetStartPosition(), style.GetEndPosition()
        if abs(x1 - x0) > _DRAG_PX or abs(y1 - y0) > _DRAG_PX:  # else a click, picked as one
            self.pick_area(x0, y0, x1, y1)

    # ------------------------------------------------------------------ the drawing sheet
    @property
    def drawing(self) -> Drawing | None:
        """The outline being drawn; ``None`` before, and once it is closed."""
        on = self._pages.currentWidget() is self.sheet and not self.sheet.drawing.closed
        return self.sheet.drawing if on else None

    def start_drawing(self, drawing: Drawing) -> None:
        """Show the drawing sheet in the place of the view, over the geometry there is."""
        self.place(None)
        self._show_sheet(on=True)
        self.sheet.start(drawing, ground_of(None))
        self.show_ground(self.preview)

    def show_ground(self, preview: Preview | None) -> None:
        """Show the geometry of a preview under the outline that is being drawn.

        Not under a section to be turned: seen from above, a body does not say where its own
        section is.
        """
        drawing = self.drawing
        if drawing is None or preview is None or drawing.primitive == "revolve":
            return
        if preview is not self._ground_from:
            self._ground_from = preview
            self.sheet.sheet.show_ground(
                ground_of(preview, preview.cells_only_of(self.hidden_shapes))
            )

    def stop_drawing(self) -> None:
        """Show the view again, whatever is on the sheet."""
        if self._pages.currentWidget() is self.sheet:
            self._show_sheet(on=False)

    def _show_sheet(self, *, on: bool) -> None:
        self._ground_from = None
        self._pages.setCurrentWidget(self.sheet if on else self.canvas)
        for widget in (self.bar, self.status, self.names_button, self.name_button):
            widget.setVisible(not on)
        self.names.setVisible(not on and self.names_button.isChecked())
        self._say_materials()
        self._say_unseen()

    def _give_up_drawing(self) -> None:
        self.stop_drawing()
        self.drawing_given_up.emit()

    # ------------------------------------------------------------------ the handles
    def place(
        self,
        shape: Mapping[str, Any] | None,
        drawn: Mapping[str, Any] | None = None,
        space: str = "3d",
        name: str = "",
    ) -> None:
        """Give handles to a shape, to move and turn it with the mouse.

        Parameters
        ----------
        shape : Mapping, optional
            The shape as the model has it now; none, or one that is not seen, has no handles.
        drawn : Mapping, optional
            The same shape as it was when the preview was built.
        space : str
            The model's ``geometry.space``.
        name : str
            Its name.
        """
        if self.drawing is not None:
            shape = None
        key = (shape, drawn, space, name, self.hidden_shapes)
        if shape is not None and self._placing is not None and key == self._placed_key:
            return  # the same as shown, maybe being dragged
        self._placing, self._placed_key = None, key
        self._on_handle = False
        found = None
        if shape is not None and drawn is not None and self.scene is not None:
            found = self._find(shape, drawn, space, name)
        if found is None:
            self.row.show_handles(())
            if self.handles is not None and self._drawing is not None:
                self.handles.hide()
                self._drawing.render()
            return
        if self.handles is None:
            from omphys_gui.view3d.handles import Handles

            self.handles = Handles(self._drawing)
        self._placing = found
        self.row.show_handles(found.handles)
        self.handles.show(
            found.handles,
            found.middle,
            placing.centre(found.shape, space, found.middle),
            found.contour,
        )
        self.handles.carry(found.pose if found.pose != placing.Pose() else None)
        self.handles.set_visible(not self.rectangle_button.isChecked())
        self._drawing.render()

    @property
    def dragging(self) -> bool:
        """Whether a handle is being dragged, or an outline drawn: the view is to stay."""
        if self.drawing is not None:
            return True
        return self.handles is not None and self.handles.held is not None

    @property
    def _drawing(self) -> Any:
        """What the scene draws in: the VTK window, or an off-screen one."""
        return self.scene.plotter if self.scene is not None else None

    def _find(
        self, shape: Mapping[str, Any], drawn: Mapping[str, Any], space: str, name: str
    ) -> _Placing | None:
        """Find the shape in the preview, its first copy when it is repeated."""
        assert self.preview is not None or self.scene is not None
        pose = placing.between(drawn, shape, space)
        if self.preview is None or pose is None or name in self.hidden_shapes:
            return None
        cells = self.preview.cells_unused(name) if name in self.preview.unused else ()
        apart = bool(cells) and "repeat" in drawn  # its copies are not told apart there
        cells = cells or self.preview.cells_of_copy(name)
        if not cells:
            return None
        contour = self.scene.contour(cells)
        low, high = self.preview.box(cells)
        size = max(b - a for a, b in zip(low, high, strict=True))
        x, y, z = ((a + b) / 2 for a, b in zip(low, high, strict=True))
        middle = pose.of(placing.rounded((x, y, z), size))
        found = placing.handles(shape, space)
        if apart:
            why = self.tr("Use the shape in a region first: its copies are not told apart yet")
            found = tuple(
                replace(h, hidden=why) if h.name == placing.TURN and not h.hidden else h
                for h in found
            )
        return _Placing(dict(shape), space, found, middle, pose, contour)

    def _watch(self, interactor: Any) -> None:
        """Take the mouse before the camera does, where there is a handle under it."""

        def first(event: str, take: Callable[[], bool]) -> None:
            tags: list[int] = []

            def call(*_args: Any) -> None:
                if take():
                    interactor.GetCommand(tags[0]).SetAbortFlag(1)

            tags.append(interactor.AddObserver(event, call, 10.0))

        first("LeftButtonPressEvent", self._handle_pressed)
        first("MouseMoveEvent", self._handle_moved)
        first("LeftButtonReleaseEvent", self._handle_released)
        first("KeyPressEvent", self._handle_key)

    def _mouse(self) -> tuple[int, int]:
        x, y = self._drawing.iren.interactor.GetEventPosition()
        return int(x), int(y)

    def _handle_pressed(self) -> bool:
        if self._placing is None or self.rectangle_button.isChecked():
            return False
        self._cancel()  # one whose release was lost
        x, y = self._mouse()
        handle = self.handles.hit(x, y)
        if handle is None:
            return False
        self._press, self._on_handle, self._strayed = (x, y), True, False
        if handle.drags:
            self.handles.grab(handle, x, y)
        return True

    def _handle_moved(self) -> bool:
        if self._placing is None or self.rectangle_button.isChecked():
            return False
        x, y = self._mouse()
        if self._press is not None and not _near((x, y), self._press):
            self._strayed = True
        held = self.handles.held
        if held is None:
            self._hover(self.handles.hit(x, y) if self._press is None else None)
            return self._on_handle
        text, new = self._dragged(held, x, y)
        now = self._placing
        pose = placing.between(now.shape, {**now.shape, **new}, now.space)
        self.row.follow(held.name, text)
        self.handles.carry(pose @ now.pose if pose is not None else None)
        moved = float(text.split(" ")[0]) - held.number
        self.handles.follow(held.to_si(moved))
        self.handles.say(text, x, y)
        self._drawing.render()
        return True

    def _handle_released(self) -> bool:
        if self._placing is None or self._press is None or not self._on_handle:
            return False
        x, y = self._mouse()
        held, start = self.handles.held, self._press
        still = not self._strayed and _near((x, y), start)
        if held is None or still:  # a click takes the face behind the handle
            self._cancel()
            if still:
                self.pick_at(x, y)
            return True
        text, new = self._dragged(held, x, y)
        same = float(text.split(" ")[0]) == held.number
        self._cancel()
        if not same:
            self.placed.emit(new)
        return True

    def _handle_key(self) -> bool:
        key = self._drawing.iren.interactor.GetKeySym()
        if key != "Escape" or self._placing is None or self.handles.held is None:
            return False
        self._cancel()
        return True

    def _dragged(self, held: placing.Handle, x: int, y: int) -> tuple[str, dict[str, Any]]:
        """Return the value of the handle held, and what the model would have."""
        assert self._placing is not None
        now = self._placing
        step = placing.step(held, self.handles.per_pixel(now.middle))
        text = f"{placing.dragged(held, self.handles.by(x, y), step)} {held.unit}"
        return text, placing.changed(now.shape, now.space, held.name, text, now.middle)

    def _cancel(self) -> None:
        """Put all back as it was before the drag."""
        self._press, self._on_handle = None, False
        if self._placing is None or self.handles.held is None:
            return
        held = self.handles.held
        self.handles.drop()
        self.row.follow(held.name, held.text)
        pose = self._placing.pose
        self.handles.carry(pose if pose != placing.Pose() else None)
        self._drawing.render()

    def _hover(self, handle: placing.Handle | None) -> None:
        """Say with the mouse what is under it."""
        name = handle.name if handle is not None else ""
        if name == self._hovered:
            return
        self._hovered = name
        import vtk

        drags = handle is not None and handle.drags
        self._drawing.render_window.SetCurrentCursor(
            vtk.VTK_CURSOR_SIZEALL if drags else vtk.VTK_CURSOR_DEFAULT
        )
        if handle is None:
            QToolTip.hideText()
            return
        said = self.row.fields[name].accessibleName()
        text = handle.locked or self.tr("{0}: {1}. Drag to change it.").format(said, handle.text)
        QToolTip.showText(QCursor.pos(), text, self.canvas)

    def _typed(self, name: str, text: str) -> None:
        now = self._placing
        if now is None:
            return
        handle = next(h for h in now.handles if h.name == name)
        text = placing.typed(handle, text)
        if text != handle.text:
            self.placed.emit(placing.changed(now.shape, now.space, name, text, now.middle))

    def _pressed(self, *_args: Any) -> None:
        x, y = self.plotter.iren.get_event_position()
        self._press = (int(x), int(y))

    def _released(self, *_args: Any) -> None:
        if self._press is None:
            return
        x, y = self.plotter.iren.get_event_position()
        start, self._press = self._press, None
        if _near((int(x), int(y)), start):
            self.pick_at(x, y)

    def _right_pressed(self, *_args: Any) -> None:
        x, y = self.plotter.iren.get_event_position()
        self._right_press = (int(x), int(y))

    def _right_released(self, *_args: Any) -> None:
        """Ask for the menu, unless the button was held to look closer."""
        # Who watches a release takes the place of what the style does: let go of the camera.
        self.plotter.iren.interactor.GetInteractorStyle().OnRightButtonUp()
        if self._right_press is None:
            return
        x, y = self.plotter.iren.get_event_position()
        start, self._right_press = self._right_press, None
        if _near((int(x), int(y)), start):
            QTimer.singleShot(0, self, lambda: self.menu_at(x, y))  # once VTK let go of the mouse

    def _recolor(self, _index: int) -> None:
        self._say_materials()
        if self.scene is not None:
            self.scene.recolor(self.color_by)

    def _show_names(self) -> None:
        """Show the list of names, or the line alone with how many faces have none."""
        on = self.names_button.isChecked()
        self.names_button.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.UpArrow)
        text = self.tr("Names in the geometry")
        if unnamed := len(self.preview.unnamed_facets()) if self.preview is not None else 0:
            text = self.tr("{0} ({1} without one)").format(text, unnamed)
        self.names_button.setText(text)
        self.names.setVisible(on and self.sheet.isHidden())

    def _fill_names(self) -> None:
        self._show_names()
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
        self._placing = None
        if self.handles is not None:
            self.handles.close()
            self.handles = None
        if self.symbols is not None:
            self.symbols.close()
            self.symbols = None
        self.framing.close()
        self.canvas.shut()
        self.scene = None
