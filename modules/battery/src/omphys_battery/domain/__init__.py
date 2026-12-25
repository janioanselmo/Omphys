"""Domain of the battery module: its part of the ``co_simulation`` block (ADR 0065)."""

from omphys.domain.cosimulation import CoSimulationType
from omphys_battery.domain.cell import Cell, CellEnd, CellState
from omphys_battery.domain.current import Current, Piece
from omphys_battery.domain.rules import cell_findings
from omphys_battery.domain.settings import (
    MODELS,
    BatterySettings,
    CellSettings,
    Exchange,
    read_settings,
)

BATTERY_CELL = CoSimulationType("battery_cell", read_settings, cell_findings)
"""Lithium-ion cells, each one heating regions and following their mean temperature."""

__all__ = [
    "BATTERY_CELL",
    "MODELS",
    "BatterySettings",
    "Cell",
    "CellEnd",
    "CellSettings",
    "CellState",
    "Current",
    "Exchange",
    "Piece",
    "cell_findings",
    "read_settings",
]
