"""Domain of the co-simulation module: its part of the ``co_simulation`` block (ADR 0053)."""

from omphys.domain.cosimulation import CoSimulationType
from omphys_cosim.domain.rules import exchange_findings
from omphys_cosim.domain.settings import (
    InterfaceSettings,
    PreciceSettings,
    ReadData,
    WrittenData,
    read_settings,
)

PRECICE = CoSimulationType("precice", read_settings, exchange_findings)
"""Co-simulation through the preCICE coupling library."""

__all__ = [
    "PRECICE",
    "InterfaceSettings",
    "PreciceSettings",
    "ReadData",
    "WrittenData",
    "exchange_findings",
    "read_settings",
]
