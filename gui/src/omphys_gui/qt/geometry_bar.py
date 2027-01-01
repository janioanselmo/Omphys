"""The tools of the geometry, above its view: create, combine and place shapes (ADR 0066)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFrame, QHBoxLayout, QMenu, QToolButton, QWidget

from omphys_gui.model.builder import OPERATIONS
from omphys_gui.model.geometry import shape_title
from omphys_gui.model.geometry_tools import CREATE, DRAW, IMPORT, TRANSFORMS, Tool
from omphys_gui.qt.icon import icon

SHAPE_ICONS: Mapping[str, str] = {
    "interval": "shape_interval",
    "rectangle": "shape_rectangle",
    "disk": "shape_disk",
    "annulus": "shape_annulus",
    "box": "shape_box",
    "cylinder": "shape_cylinder",
    "sphere": "shape_sphere",
    "polygon": "shape_polygon",
    "profile": "shape_profile",
    "extrude": "shape_extrude",
    "revolve": "shape_revolve",
}
"""The drawing of each kind of shape."""

_ICONS: Mapping[str, str] = {
    CREATE: "add",
    DRAW: "draw",
    "union": "union",
    "difference": "difference",
    "intersection": "intersection",
    "move": "move",
    "rotate": "rotate",
    "mirror": "mirror",
    "repeat": "repeat",
}
_GROUPS = ((CREATE, DRAW), OPERATIONS, TRANSFORMS)


class GeometryBar(QWidget):
    """One button per tool, in groups. A tool that is off says in its tip what is missing.

    Signals
    -------
    create_requested(str)
        Create a shape: its primitive.
    draw_requested(str)
        Draw an outline with the mouse: the primitive it is to be.
    combine_requested(str, object)
        Combine shapes and regions: the operation and their key paths, in order.
    transform_requested(str, object)
        Transform a shape: which transformation, and the shape's key path.
    """

    create_requested = Signal(str)
    draw_requested = Signal(str)
    combine_requested = Signal(str, object)
    transform_requested = Signal(str, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAccessibleName(self.tr("Tools of the geometry"))
        self._words = {
            CREATE: (self.tr("Create"), self.tr("Create a shape, or import it from a file")),
            DRAW: (self.tr("Draw"), self.tr("Draw an outline with the mouse")),
            "union": (self.tr("Join"), self.tr("Join into a single region")),
            "difference": (self.tr("Cut"), self.tr("Cut the others from the first one")),
            "intersection": (self.tr("Common"), self.tr("Keep only what they have in common")),
            "move": (self.tr("Move"), self.tr("Move the shape")),
            "rotate": (self.tr("Rotate"), self.tr("Rotate the shape")),
            "mirror": (self.tr("Mirror"), self.tr("Turn the shape into its mirror image")),
            "repeat": (self.tr("Repeat"), self.tr("Make equal copies, in a line or a circle")),
        }
        self.buttons: dict[str, QToolButton] = {}
        self._tools: dict[str, Tool] = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        for place, group in enumerate(_GROUPS):
            if place:
                line = QFrame(self)
                line.setFrameShape(QFrame.Shape.VLine)
                line.setFrameShadow(QFrame.Shadow.Sunken)
                layout.addWidget(line)
            for name in group:
                layout.addWidget(self._button(name))
        layout.addStretch(1)
        self.create_menu = QMenu(self)
        self.create_menu.setAccessibleName(self._words[CREATE][1])
        self.create_menu.setToolTipsVisible(True)
        self._created: tuple[tuple[str, ...], tuple[QAction, ...]] = ((), ())
        self.buttons[CREATE].setMenu(self.create_menu)
        self.buttons[CREATE].setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.draw_menu = QMenu(self)
        self.draw_menu.setAccessibleName(self._words[DRAW][1])
        self._draws: tuple[str, ...] = ()
        self.show_tools({})

    def _button(self, name: str) -> QToolButton:
        button = QToolButton(self)
        button.setText(self._words[name][0])
        button.setIcon(icon(_ICONS[name]))
        button.setIconSize(QSize(20, 20))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.setAccessibleName(self._words[name][1])
        if name != CREATE:
            button.clicked.connect(lambda _checked=False: self._chosen(name))
        self.buttons[name] = button
        return button

    def show_primitives(self, primitives: Sequence[str], files: Sequence[QAction] = ()) -> None:
        """Offer the shapes that fit the model's space, and what takes them from a file."""
        if self._created == (tuple(primitives), tuple(files)):
            return  # one of them may be what is running now
        self._created = (tuple(primitives), tuple(files))
        self.create_menu.clear()
        for name in primitives:
            action = QAction(icon(SHAPE_ICONS[name]), shape_title(name), self.create_menu)
            action.setData(name)
            action.triggered.connect(lambda _checked=False, n=name: self.create_requested.emit(n))
            self.create_menu.addAction(action)
        self.create_menu.addSeparator()
        self.create_menu.addActions(list(files))
        self.show_tools(self._tools)

    def show_draws(self, primitives: Sequence[str]) -> None:
        """Offer what a drawing can be: with one choice the button draws, with two it asks."""
        if self._draws == tuple(primitives):
            return
        self._draws = tuple(primitives)
        words = {
            "extrude": self.tr("a base, to be given a height"),
            "revolve": self.tr("half a section, to be turned about an axis"),
        }
        self.draw_menu.clear()
        for name in self._draws:
            text = f"{shape_title(name)}: {words[name]}" if name in words else shape_title(name)
            action = QAction(icon(SHAPE_ICONS[name]), text, self.draw_menu)
            action.setData(name)
            action.triggered.connect(lambda _checked=False, n=name: self.draw_requested.emit(n))
            self.draw_menu.addAction(action)
        asks = len(self._draws) > 1
        button = self.buttons[DRAW]
        button.setMenu(self.draw_menu if asks else None)  # type: ignore[arg-type]
        mode = QToolButton.ToolButtonPopupMode
        button.setPopupMode(mode.InstantPopup if asks else mode.DelayedPopup)

    def show_tools(self, tools: Mapping[str, Tool]) -> None:
        """Turn each tool on or off, and say in its tip what it acts on or what is missing."""
        self._tools = dict(tools)
        for name, button in self.buttons.items():
            tool = tools.get(name, Tool())
            files = name == CREATE and tools.get(IMPORT, Tool()).ready
            button.setEnabled(tool.ready or files)
            what = self._words[name][1]
            if tool.ready:
                button.setToolTip(f"{what}: {tool.text}" if tool.text else what)
            else:
                button.setToolTip("\n".join(filter(None, (what, tool.text))))
            button.setAccessibleDescription(tool.text)
        create = tools.get(CREATE, Tool())
        for action in self.create_menu.actions():
            if action.data() is not None:  # a shape; what takes a file works when the button does
                action.setEnabled(create.ready)
                action.setToolTip(create.text)

    def _chosen(self, name: str) -> None:
        if name == DRAW:
            if len(self._draws) == 1:  # else the menu asks
                self.draw_requested.emit(self._draws[0])
            return
        tool = self._tools[name]
        if name in OPERATIONS:
            self.combine_requested.emit(name, tool.targets)
        else:
            self.transform_requested.emit(name, tool.targets[0])
