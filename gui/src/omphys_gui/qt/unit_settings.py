"""The units that the user wants, kept on the computer: those of *Preferences* and of the results.

They are settings of the window: neither the model file nor the results change with them.
"""

from __future__ import annotations

import json

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QWidget

from omphys_gui.model.shown_units import Measured, ShownUnits
from omphys_gui.model.unit_table import System
from omphys_gui.model.units import system, use_system

SYSTEM_KEY = "view/units"
CHOSEN_KEY = "results/units"


def use_stored_system() -> None:
    """Use the system of units that was chosen; one that is not known is the everyday units."""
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


def system_texts(window: QWidget) -> dict[System, str]:
    """Return the systems of units in words, each with three of its units."""
    texts = {
        System.EVERYDAY: (window.tr("Everyday"), window.tr("\N{DEGREE SIGN}C, mm, MPa")),
        System.PURE: (window.tr("SI only"), window.tr("K, m, Pa")),
        System.IMPERIAL: (window.tr("Imperial"), window.tr("\N{DEGREE SIGN}F, in, psi")),
    }
    return {each: f"{name} ({examples})" for each, (name, examples) in texts.items()}


def choose_system(wanted: System) -> bool:
    """Use a system of units from now on; return whether it is another one."""
    if wanted is system():
        return False
    QSettings().setValue(SYSTEM_KEY, wanted.value)
    use_system(wanted)
    return True
