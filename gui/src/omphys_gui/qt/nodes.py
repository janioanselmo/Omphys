"""The model tree with its buttons, and the menus that add to the model."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from functools import partial
from typing import Any

from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.document import KeyPath
from omphys_gui.model.icons import BLOCK_ICONS, area_icon
from omphys_gui.model.library import LibraryMaterial
from omphys_gui.model.nodes import (
    CO_SIMULATION,
    CONDITIONS,
    ENTRIES,
    OUTPUT,
    PARAMETERS,
    PHYSICS,
    SOURCES,
    STEPS,
    STUDIES,
    VERIFICATION,
    Catalog,
    Offer,
    owner,
)
from omphys_gui.model.steps import Step
from omphys_gui.model.titles import plain
from omphys_gui.qt.focus import follow_reading_order
from omphys_gui.qt.icon import icon
from omphys_gui.qt.panels import with_file_name

ID_ROLE = Qt.ItemDataRole.UserRole + 1


class AddMenus(QObject):
    """The menus that add a node: filled when they open, for the model as it is then.

    Parameters
    ----------
    data : callable
        Gives the model.
    selected : callable
        Gives the key path of the selected node, or ``None``.
    catalog : callable
        Gives what can be added, or ``None`` until the modules are read.

    Signals
    -------
    add_requested(str, object)
        Add a node: ``library``, ``materials``, ``physics``, ``boundary_conditions``,
        ``sources``, ``studies``, ``steps``, a section of
        :data:`~omphys_gui.model.nodes.ENTRIES` or
        :data:`~omphys_gui.model.nodes.BLOCKS` or ``parameters``, and the
        :class:`~omphys_gui.model.nodes.Offer` chosen (``None`` for a material or a parameter).
    search_requested()
        Find what to add by typing.
    """

    add_requested = Signal(str, object)
    search_requested = Signal()

    def __init__(
        self,
        parent: QObject,
        data: Callable[[], Any],
        selected: Callable[[], KeyPath | None],
        catalog: Callable[[], Catalog | None],
    ) -> None:
        super().__init__(parent)
        self._data = data
        self._selected = selected
        self._catalog = catalog
        self.search_action = QAction(self.tr("Searc&h..."), self)
        self.search_action.setIcon(icon("search"))
        self.search_action.setShortcut(QKeySequence("Ctrl+K"))
        self.search_action.setToolTip(self.tr("Find what to add by its name, area or use"))
        self.search_action.triggered.connect(lambda _checked=False: self.search_requested.emit())

    def fill(self, menu: QMenu) -> None:
        """Put the menus of each kind of node in a menu."""
        data, selected = self._data(), self._selected() or ()
        if self._catalog() is not None:
            menu.addAction(self.search_action)
            menu.addSeparator()
        self._materials(self._menu(menu, self.name_of("materials"), "materials"))
        catalog = self._catalog()
        if catalog is None:
            menu.addAction(self._waiting(menu))
            return

        def offer(block: str, text: str = "", *, on: bool = True) -> None:
            offers = partial(self._offered, catalog, data, block)
            self._offers(menu, text or self.name_of(block), block, offers, on=on)

        offer("physics")

        def shown(section: KeyPath, name: str) -> str:
            return catalog.entry_label(data, (*section, name)) if name else ""

        physics = owner(data, PHYSICS, selected)
        for block in (CONDITIONS, SOURCES):
            name, without = shown(PHYSICS, physics), self.tr("select a physics")
            offer(block, self._of(self.name_of(block), name, without), on=bool(physics))
        offer("studies")
        study = owner(data, STUDIES, selected)
        name, without = shown(STUDIES, study), self.tr("select a study")
        offer(STEPS, self._of(self.name_of(STEPS), name, without), on=bool(study))
        menu.addSeparator()
        for block in (*ENTRIES, OUTPUT, VERIFICATION, CO_SIMULATION):
            offer(block)
        menu.addAction(self._parameter(menu))

    def fill_with(self, menu: QMenu, blocks: Sequence[str]) -> None:
        """Put in a menu what can be added of some kinds: one alone directly, more in menus."""
        menu.clear()
        catalog, data = self._catalog(), self._data()
        if blocks == ("materials",):
            self._materials(menu)
        elif blocks == (PARAMETERS,):
            menu.addAction(self._parameter(menu))
        elif catalog is None:
            menu.addAction(self._waiting(menu))
        elif len(blocks) == 1:
            self._show(menu, blocks[0], self._offered(catalog, data, blocks[0]))
        else:
            for block in blocks:
                self._offers(
                    menu, self.name_of(block), block, partial(self._offered, catalog, data, block)
                )

    def lacking(self, block: str) -> str:
        """Say what to select before adding something of a kind, or nothing."""
        data, selected = self._data(), self._selected() or ()
        if block in (CONDITIONS, SOURCES) and not owner(data, PHYSICS, selected):
            return self.tr("Select a physics first")
        if block == STEPS and not owner(data, STUDIES, selected):
            return self.tr("Select a study first")
        return ""

    def name_of(self, block: str) -> str:
        """Return what a kind of node is called in the menus, with its access key."""
        return {
            "materials": self.tr("&Material"),
            "physics": self.tr("&Physics"),
            CONDITIONS: self.tr("&Boundary condition"),
            SOURCES: self.tr("&Source"),
            "studies": self.tr("S&tudy"),
            STEPS: self.tr("St&ep"),
            "couplings": self.tr("&Coupling"),
            "constraints": self.tr("Co&nstraint"),
            "probes": self.tr("Pr&obe"),
            "state_variables": self.tr("State &variable"),
            "global_variables": self.tr("&Global variable"),
            "events": self.tr("Even&t of the run"),
            OUTPUT: self.tr("Output (&results to write)"),
            VERIFICATION: self.tr("Veri&fication"),
            CO_SIMULATION: self.tr("Co-simu&lation"),
            PARAMETERS: self.tr("P&arameter..."),
        }[block]

    def _offered(self, catalog: Catalog, data: Any, block: str) -> Sequence[Offer]:
        """Return what there is of a kind for the model as it is."""
        selected = self._selected() or ()
        if block == PHYSICS[0]:
            return catalog.physics(data)
        if block in (CONDITIONS, SOURCES):
            return catalog.items(data, owner(data, PHYSICS, selected), block)
        if block in (STUDIES[0], STEPS):
            return catalog.steps(data)
        if block in ENTRIES:
            return catalog.entries(data, block)
        return catalog.parts(data, block)

    def _materials(self, menu: QMenu) -> None:
        for key, text in (
            ("library", self.tr("From the &library...")),
            ("materials", self.tr("With its &own properties")),
        ):
            action = QAction(text, menu)
            action.triggered.connect(partial(self._chosen, key, None))
            menu.addAction(action)

    def _parameter(self, menu: QMenu) -> QAction:
        action = QAction(icon(BLOCK_ICONS[PARAMETERS]), self.name_of(PARAMETERS), menu)
        action.triggered.connect(partial(self._chosen, PARAMETERS, None))
        return action

    def _waiting(self, menu: QMenu) -> QAction:
        action = QAction(self.tr("Reading the installed modules..."), menu)
        action.setEnabled(False)
        return action

    def _of(self, text: str, name: str, without: str) -> str:
        if not name:
            return f"{text} ({without})"
        return self.tr("{0} of {1}").format(text, name.replace("&", "&&"))

    def _menu(self, menu: QMenu, text: str, block: str) -> QMenu:
        inner = QMenu(text, menu)
        inner.setIcon(icon(BLOCK_ICONS[block]))
        inner.setAccessibleName(text.replace("&", ""))
        inner.setToolTipsVisible(True)
        menu.addMenu(inner)
        return inner

    def _offers(
        self,
        menu: QMenu,
        text: str,
        block: str,
        offers: Callable[[], Sequence[Offer]],
        *,
        on: bool = True,
    ) -> None:
        inner = self._menu(menu, text, block)
        inner.setEnabled(on)
        if on:
            inner.aboutToShow.connect(lambda: self._show(inner, block, offers()))

    def _show(self, menu: QMenu, block: str, offers: Sequence[Offer]) -> None:
        if menu.actions():
            return
        catalog = self._catalog()
        areas = catalog.areas() if block == PHYSICS[0] and catalog is not None else {}
        for offer in offers:
            inside = len(offer.place) > 1  # one of several maps that may lack the key
            text = self.tr("{0} of {1}").format(offer.title, offer.place[-1]) if inside else ""
            action = QAction(text or offer.title, menu)
            if areas:  # the rest would repeat the icon of the menu
                action.setIcon(icon(area_icon(areas.get(offer.name, ""))))
            help_text = with_file_name(
                plain(offer.description), offer.name if offer.written else ""
            )
            action.setToolTip(help_text or offer.title)
            action.setStatusTip(plain(offer.description))
            action.triggered.connect(partial(self._chosen, block, offer))
            menu.addAction(action)
        if not offers:
            none = QAction(self.tr("None for this model as it is"), menu)
            none.setEnabled(False)
            menu.addAction(none)

    def _chosen(self, block: str, offer: Offer | None, _checked: bool = False) -> None:
        self.add_requested.emit(block, offer)


MORE = "more"
"""A button of a step for several kinds of node, less used."""

STEP_BUTTONS: Mapping[Step, tuple[tuple[str, ...], ...]] = {
    Step.GEOMETRY: (("geometry",), (PARAMETERS,)),
    Step.MATERIALS: (("materials",),),
    Step.PHYSICS: (("physics",), (CONDITIONS, SOURCES), ("couplings", MORE)),
    Step.MESH: (),
    Step.STUDY: (("studies",), (STEPS, MORE)),
    Step.RESULTS: (("probes",), (OUTPUT,), (VERIFICATION,)),
}
"""The rows of buttons that add in each step."""

STEP_MORE: Mapping[Step, tuple[str, ...]] = {
    Step.PHYSICS: ("constraints", "state_variables", "global_variables", "events"),
    Step.STUDY: (CO_SIMULATION, "events", "state_variables", "global_variables"),
}
"""What *More* has in each step; the events are in both, though they are seen in Physics."""


class ModelPanel(QWidget):
    """The model tree under the buttons that add, rename, move and remove its nodes.

    Parameters
    ----------
    tree : QTreeView
        The tree.
    menus : AddMenus
        The menus of *Add*.
    geometry : QMenu
        The menu of what makes a geometry.

    Signals
    -------
    rename_requested()
        Rename the selected node.
    remove_requested()
        Remove the selected node.
    move_requested(int)
        Move the selected node that many places down among its like (negative: up).
    """

    move_requested = Signal(int)
    rename_requested = Signal()
    remove_requested = Signal()

    def __init__(
        self, tree: QTreeView, menus: AddMenus, geometry: QMenu, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._menus = menus
        self.add_button = QToolButton(self)
        self.add_button.setText(self.tr("Add"))
        self.add_button.setIcon(icon("add"))
        self.add_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.add_button.setToolTip(
            self.tr(
                "Add a material, a physics, a boundary condition, a source, a study, a step, "
                "a coupling, a constraint, a probe, a variable, an event, what to write, a "
                "verification, a co-simulation or a parameter"
            )
        )
        self.add_button.setAccessibleName(self.tr("Add to the model"))
        self.add_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.add_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.add_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.add_menu = QMenu(self)
        self.add_menu.aboutToShow.connect(self._fill)
        self.add_button.setMenu(self.add_menu)
        self.rename_action = QAction(self.tr("Re&name..."), tree)
        self.rename_action.setShortcut(Qt.Key.Key_F2)
        self.rename_action.triggered.connect(lambda _checked=False: self.rename_requested.emit())
        self.remove_action = QAction(self.tr("Remo&ve"), tree)
        self.remove_action.setShortcut(Qt.Key.Key_Delete)
        self.remove_action.triggered.connect(lambda _checked=False: self.remove_requested.emit())
        self.up_action = QAction(self.tr("Move &up"), tree)
        self.up_action.setShortcut(QKeySequence("Alt+Up"))
        self.up_action.triggered.connect(lambda _checked=False: self.move_requested.emit(-1))
        self.down_action = QAction(self.tr("Move &down"), tree)
        self.down_action.setShortcut(QKeySequence("Alt+Down"))
        self.down_action.triggered.connect(lambda _checked=False: self.move_requested.emit(1))
        for action in (self.up_action, self.down_action, self.rename_action, self.remove_action):
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            tree.addAction(action)
        self.rename_button = QPushButton(self.tr("Rename..."), self)
        self.rename_button.setToolTip(self.tr("Rename it, here and wherever the model names it"))
        self.rename_button.clicked.connect(self.rename_action.trigger)
        self.remove_button = QPushButton(self.tr("Remove"), self)
        self.remove_button.setToolTip(self.tr("Remove it; what names it is marked"))
        self.remove_button.clicked.connect(self.remove_action.trigger)
        self._geometry = geometry
        self.step_buttons: dict[str, QToolButton] = {}
        """The buttons of the step shown, by the kind of node they add."""
        self._steps = {step: self._step_page(step) for step in Step}
        below = QHBoxLayout()
        below.setSpacing(3)
        for button in (self.rename_button, self.remove_button):
            button.setMinimumWidth(30)
            below.addWidget(button, 1)
        self.up_button = self._mover(Qt.ArrowType.UpArrow, self.up_action)
        self.down_button = self._mover(Qt.ArrowType.DownArrow, self.down_action)
        below.addWidget(self.up_button)
        below.addWidget(self.down_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.add_button)
        for page, _ in self._steps.values():
            layout.addWidget(page)
        layout.addLayout(below)
        layout.addWidget(tree)
        tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        tree.customContextMenuRequested.connect(self._context)
        self._tree = tree
        self.show_step(None)

    def show_step(self, step: Step | None) -> None:
        """Show the buttons of a step, or the one that adds anything for the whole tree."""
        self.add_button.setVisible(step is None)
        for each, (page, _) in self._steps.items():
            page.setVisible(each is step)
        self.step_buttons = self._steps[step][1] if step is not None else {}
        self._enable_buttons()

    def wanted_width(self) -> int:
        """Return the width at which no button of any step is cut, in these letters and words."""
        arrows = self.up_button.sizeHint().width() + self.down_button.sizeHint().width() + 6
        rows: list[tuple[QWidget, ...]] = [(self.rename_button, self.remove_button)]
        for step, (_, buttons) in self._steps.items():
            rows += [tuple(buttons[block] for block in blocks) for blocks in STEP_BUTTONS[step]]
        widths = [
            len(row) * max(button.sizeHint().width() for button in row) + 3 * (len(row) - 1)
            for row in rows  # the buttons of a row share its width
        ]
        return max(widths[0] + arrows, *widths[1:])

    def _step_page(self, step: Step) -> tuple[QWidget, dict[str, QToolButton]]:
        page = QWidget(self)
        rows = QVBoxLayout(page)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(3)
        buttons: dict[str, QToolButton] = {}
        for blocks in STEP_BUTTONS[step]:
            row = QHBoxLayout()
            row.setSpacing(3)
            for block in blocks:
                buttons[block] = self._adder(block, step, page)
                row.addWidget(buttons[block], 1)
            rows.addLayout(row)
        return page, buttons

    def _adder(self, block: str, step: Step, page: QWidget) -> QToolButton:
        text, name = {
            "geometry": (self.tr("Add geometry"), self.tr("Add to the geometry")),
            PARAMETERS: (self.tr("Add parameter"), self.tr("Add a parameter")),
            "materials": (self.tr("Add material"), self.tr("Add a material")),
            "physics": (self.tr("Add physics"), self.tr("Add a physics")),
            CONDITIONS: (self.tr("Condition"), self.tr("Add a boundary condition")),
            SOURCES: (self.tr("Source"), self.tr("Add a source")),
            "couplings": (self.tr("Coupling"), self.tr("Add a coupling")),
            "studies": (self.tr("Add study"), self.tr("Add a study")),
            STEPS: (self.tr("Step"), self.tr("Add a step of the study")),
            "probes": (self.tr("Add probe"), self.tr("Add a probe")),
            OUTPUT: (self.tr("Add output"), self.tr("Add a result to write")),
            VERIFICATION: (self.tr("Add verification"), self.tr("Add a verification")),
            MORE: (self.tr("More"), self.tr("Add something less used")),
        }[block]
        button = QToolButton(page)
        button.setText(text)
        button.setIcon(icon("add"))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setAccessibleName(name)
        button.setToolTip(name)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        button.setMinimumWidth(30)  # on a low screen the forms keep their place
        if block == "geometry":
            button.setMenu(self._geometry)
        elif block == PARAMETERS:
            button.clicked.connect(
                lambda _checked=False: self._menus.add_requested.emit(PARAMETERS, None)
            )
        else:
            menu = QMenu(button)
            menu.setAccessibleName(name)
            menu.setToolTipsVisible(True)
            blocks = STEP_MORE[step] if block == MORE else (block,)
            menu.aboutToShow.connect(partial(self._menus.fill_with, menu, blocks))
            button.setMenu(menu)
        return button

    def _enable_buttons(self) -> None:
        """Turn off what needs something selected, and say so."""
        for block in (CONDITIONS, SOURCES, STEPS):
            if (button := self.step_buttons.get(block)) is not None:
                lacking = self._menus.lacking(block)
                button.setEnabled(not lacking)
                button.setToolTip(lacking or button.accessibleName())

    def _mover(self, arrow: Qt.ArrowType, action: QAction) -> QToolButton:
        button = QToolButton(self)
        button.setArrowType(arrow)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        name = action.text().replace("&", "")
        button.setAccessibleName(name)
        button.setToolTip(
            self.tr("{0} the selected condition, source or step ({1})").format(
                name, action.shortcut().toString()
            )
        )
        button.clicked.connect(action.trigger)
        return button

    def enable(self, *, rename: bool, remove: bool, up: bool = False, down: bool = False) -> None:
        """Say what can be done with the selected node."""
        self._enable_buttons()
        self.up_action.setEnabled(up)
        self.up_button.setEnabled(up)
        self.down_action.setEnabled(down)
        self.down_button.setEnabled(down)
        self.rename_action.setEnabled(rename)
        self.rename_button.setEnabled(rename)
        self.remove_action.setEnabled(remove)
        self.remove_button.setEnabled(remove)

    def fill_menu(self, menu: QMenu) -> None:
        """Put in a menu all that can be done with the selected node."""
        menu.clear()
        self._menus.fill(menu)
        menu.addSeparator()
        menu.addActions([self.up_action, self.down_action])
        menu.addActions([self.rename_action, self.remove_action])

    def _fill(self) -> None:
        self.add_menu.clear()
        self._menus.fill(self.add_menu)

    def _context(self, place: QPoint) -> None:
        index = self._tree.indexAt(place)
        if index.isValid():
            self._tree.setCurrentIndex(index)
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.fill_menu(menu)
        menu.popup(self._tree.viewport().mapToGlobal(place))


class MaterialDialog(QDialog):
    """Choose a material of the library, seeing its values and their references.

    Parameters
    ----------
    materials : sequence of LibraryMaterial
        What there is.
    """

    def __init__(
        self, materials: Sequence[LibraryMaterial], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Material of the library"))
        self._materials = {material.id: material for material in materials}
        self.list = QListWidget(self)
        self.list.setAccessibleName(self.tr("Materials"))
        for material in materials:
            item = QListWidgetItem(f"{material.name} ({material.id})")
            item.setData(ID_ROLE, material.id)
            self.list.addItem(item)
        self.details = QPlainTextEdit(self)
        self.details.setReadOnly(True)
        self.details.setTabChangesFocus(True)
        self.details.setAccessibleName(self.tr("Values and references"))
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.list.itemActivated.connect(lambda _item: self.accept())
        self.list.currentItemChanged.connect(lambda _now, _before: self._show())
        splitter = QSplitter(self)
        splitter.addWidget(self.list)
        splitter.addWidget(self.details)
        splitter.setSizes([280, 440])
        layout = QVBoxLayout(self)
        layout.addWidget(splitter)
        layout.addWidget(self.buttons)
        follow_reading_order(self)
        self.resize(720, 420)
        self.list.setCurrentRow(0)

    def chosen(self) -> str:
        """Return the id of the material selected."""
        item = self.list.currentItem()
        return str(item.data(ID_ROLE)) if item is not None else ""

    def _show(self) -> None:
        material = self._materials.get(self.chosen())
        self.details.setPlainText(material.details() if material is not None else "")
