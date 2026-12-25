"""Domain of the battery module: its part of the ``co_simulation`` block (ADR 0065)."""

from omphys.domain.cosimulation import CoSimulationType
from omphys_battery.domain.cell import Cell, CellEnd, CellState
from omphys_battery.domain.rules import cell_findings
from omphys_battery.domain.settings import MODELS, CellSettings, read_settings

BATTERY_CELL = CoSimulationType("battery_cell", read_settings, cell_findings)
"""A lithium-ion cell that heats regions and follows their mean temperature."""

__all__ = [
    "BATTERY_CELL",
    "MODELS",
    "Cell",
    "CellEnd",
    "CellSettings",
    "CellState",
    "cell_findings",
    "read_settings",
]
