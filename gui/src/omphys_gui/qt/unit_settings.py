"""The units that the user wants, kept on the computer: the *Units* menu and the results.

They are settings of the window: neither the model file nor the results change with them.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from PySide6.QtCore import QSettings
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QMenu, QWidget

from omphys_gui.model.shown_units import Measured, ShownUnits
from omphys_gui.model.unit_table import System
from omphys_gui.model.units import system, use_system

SYSTEM_KEY = "view/units"
CHOSEN_KEY = "results/units"


def use_stored_system() -> None:
    """Take the choice of the *Units* menu; one that is not known is the everyday units."""
    kept = str(QSettings().value(SYSTEM_KEY, System.EVERYDAY.value))
    use_system(System(kept) if kept in set(System) else System.EVERYDAY)


def chosen_units() -> tuple[tuple[str, str, str], ...]:
    """Return the units chosen for the results, as :attr:`.ShownUnits.chosen` gives them."""
    try:
        found = json.loads(str(QSettings().value(CHOSEN_KEY, "[]")))
    except ValueError:
        return ()
    if not isinstance(found, list):
        return ()
    return tuple(
        (one[0], one[1], one[2])
        for one in found
        if isinstance(one, list) and len(one) == 3 and all(isinstance(text, str) for text in one)
    )


def choose_unit(what: Measured, unit: str, units: ShownUnits) -> None:
    """Show a quantity in a unit from now on, in every page and in the next runs.

    An empty unit leaves it to the size of the values.
    """
    units.restore(chosen_units())
    units.choose(what, unit)
    QSettings().setValue(CHOSEN_KEY, json.dumps(units.chosen))


def add_units_menu(view: QMenu, window: QWidget, changed: Callable[[], None]) -> QMenu:
    """Add *Units* to the *View* menu, with a mark at the choice, which holds at once."""
    menu = view.addMenu(window.tr("&Units"))
    menu.setToolTipsVisible(True)
    group = QActionGroup(menu)
    texts = {
        System.EVERYDAY: (window.tr("Everyday"), window.tr("\N{DEGREE SIGN}C, mm, MPa")),
        System.PURE: (window.tr("SI only"), window.tr("K, m, Pa")),
        System.IMPERIAL: (window.tr("Imperial"), window.tr("\N{DEGREE SIGN}F, in, psi")),
    }
    for each, (name, examples) in texts.items():
        action = QAction(f"{name} ({examples})", group)
        action.setCheckable(True)
        action.setChecked(each is system())
        action.setData(each.value)
        action.setToolTip(
            window.tr("What is offered first and shown; a unit chosen beside a value stays")
        )
        action.triggered.connect(lambda _checked=False, each=each: _use(each, changed))
        menu.addAction(action)
    return menu


def _use(wanted: System, changed: Callable[[], None]) -> None:
    if wanted is system():
        return
    QSettings().setValue(SYSTEM_KEY, wanted.value)
    use_system(wanted)
    changed()
