"""The conditions on the geometry: their symbols, and what a right-click on a place offers."""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPoint, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu

from omphys_gui.model.conditions import PhysicsHere, can_have, shown
from omphys_gui.model.document import KeyPath
from omphys_gui.model.geometry import Pick
from omphys_gui.model.icons import BLOCK_ICONS
from omphys_gui.model.nodes import CONDITIONS, PHYSICS, SOURCES, Offer
from omphys_gui.model.steps import Step
from omphys_gui.model.titles import plain
from omphys_gui.qt.icon import icon
from omphys_gui.qt.legend import symbol_icon
from omphys_gui.qt.panels import paint_of

if TYPE_CHECKING:
    from omphys_gui.qt.main_window import MainWindow

SHOWN_IN = (Step.PHYSICS, Step.STUDY)
"""The steps where the geometry shows its conditions; the others are about something else."""


class Conditions(QObject):
    """The conditions of a window's model, seen from its geometry view.

    Parameters
    ----------
    window : MainWindow
        The window.
    """

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self._window = window
        window.view.menu_requested.connect(self.open_menu)

    def refresh(self) -> None:
        """Show on the geometry the conditions of the model as it is now."""
        window = self._window
        index, data = window.schema_index, window.document.data
        if window.step not in SHOWN_IN or index is None:
            window.view.show_conditions(())
        elif data is not None:  # else the text cannot be read just now: they stay as they were
            window.view.show_conditions(shown(data, index))

    def open_menu(self, pick: Pick, place: QPoint) -> None:
        """Open the menu of a place of the geometry, at a point of the screen."""
        menu = QMenu(self._window)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.setToolTipsVisible(True)
        self.fill(menu, pick)
        menu.popup(place)

    def fill(self, menu: QMenu, pick: Pick) -> None:
        """Put in a menu what can be done in a place: edit what is there, or add to it."""
        menu.setAccessibleName(pick.text)
        self._say(menu, self._title(pick))
        menu.addSeparator()
        window, data = self._window, self._window.document.data
        if pick.shape:
            self._say(menu, self.tr("Use the shape in a region first"))
        elif window.catalog is None:
            self._say(menu, self.tr("Reading the installed modules..."))
        elif not (data or {}).get("physics"):
            action = QAction(icon("physics"), self.tr("Choose a physics first"), menu)
            action.triggered.connect(lambda _checked=False: window.go_to_step(Step.PHYSICS))
            menu.addAction(action)
        elif not pick.facet:
            self._offer(menu, pick, SOURCES)
        elif pick.between and not pick.interface:
            action = QAction(self.tr("Name the interface..."), menu)
            action.triggered.connect(lambda _checked=False: window.name_interface_at(pick))
            menu.addAction(action)
        elif refusal := window.why_unnamed(pick):
            self._say(menu, refusal)
        else:
            self._offer(menu, pick, CONDITIONS)
            if pick.region and window.view.is_solid:  # a click never gives the inside of a body
                inside = QMenu(self.tr('In the region "{0}"').format(pick.region), menu)
                inside.setIcon(icon(BLOCK_ICONS[SOURCES]))
                inside.setToolTipsVisible(True)
                self._offer(inside, pick, SOURCES)
                menu.addSeparator()
                menu.addMenu(inside)

    def _title(self, pick: Pick) -> str:
        if pick.shape:
            return self.tr('Shape "{0}"').format(pick.shape)
        if not pick.facet:
            return self.tr('Region "{0}"').format(pick.region)
        if pick.interface:
            return self.tr('Interface "{0}"').format(pick.interface)
        if pick.boundary:
            return self.tr('Boundary "{0}"').format(pick.boundary)
        return self.tr("Face without a name")

    def _offer(self, menu: QMenu, pick: Pick, block: str) -> None:
        """Offer what each physics has and can have; one alone directly, more in a menu each."""
        window = self._window
        assert window.catalog is not None
        data = window.document.data
        on_face = block == CONDITIONS
        here = can_have(
            data,
            window.catalog,
            block,
            (pick.interface or pick.boundary) if on_face else pick.region,
            pick.between or ((pick.region,) if pick.region else ()),
            interface=bool(pick.interface),
        )
        several = len(here) > 1
        for physics in here:
            named = window.catalog.entry_label(data, (*PHYSICS, physics.name)) if several else ""
            for path in physics.present:
                self._edit(menu, path, named)
        if any(physics.present for physics in here):
            menu.addSeparator()
        for physics in here:
            inner = menu
            if several and physics.offers:
                label = window.catalog.entry_label(data, (*PHYSICS, physics.name))
                inner = QMenu(label.replace("&", "&&"), menu)
                inner.setToolTipsVisible(True)
                menu.addMenu(inner)
            self._add(inner, pick, block, physics)
        if not here:
            self._say(menu, self.tr("None for this model as it is"))

    def _edit(self, menu: QMenu, path: KeyPath, physics: str) -> None:
        title = self._window.type_title(path).replace("&", "&&")
        text = self.tr("Edit: {0}").format(title)
        action = QAction(icon("rename"), f"{text} ({physics})" if physics else text, menu)
        action.triggered.connect(lambda _checked=False: self._window.edit_item(path))
        menu.addAction(action)

    def _add(self, menu: QMenu, pick: Pick, block: str, physics: PhysicsHere) -> None:
        for offer in physics.offers:
            action = QAction(offer.title.replace("&", "&&"), menu)
            if offer.symbol:
                action.setIcon(symbol_icon(offer.symbol, paint_of(menu.palette())))
            action.setToolTip(plain(offer.description) or offer.title)
            action.triggered.connect(partial(self._chosen, pick, block, physics.name, offer))
            menu.addAction(action)

    def _chosen(
        self, pick: Pick, block: str, physics: str, offer: Offer, _checked: bool = False
    ) -> None:
        self._window.add_at(pick, block, physics, offer)

    def _say(self, menu: QMenu, text: str) -> None:
        action = QAction(text.replace("&", "&&"), menu)
        action.setEnabled(False)
        menu.addAction(action)
