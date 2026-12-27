"""Co-simulation context: one transient step solved together with another program (ADR 0053).

A :class:`CoSimulation` says which step of which study exchanges data, through which
:class:`CoSimulationInterface` (named boundaries of one physics), and which
:class:`ExternalField` each interface reads. A boundary condition reads an external
field by name, as an :class:`~omphys.domain.expressions.ExternalDatum` of its
expression. Nothing here names a coupling library: the ``type`` selects the module
that talks to the other program (a :class:`CoSimulationType`), and its ``settings`` are
opaque to the core.
"""

from omphys.domain.cosimulation.checks import IMPLICIT_EVENTS, co_simulation_problems
from omphys.domain.cosimulation.keys import (
    CoSimulationKey,
    CoSimulationKeys,
    ExchangePlace,
    FlagSpec,
    SettingKind,
    SettingSpec,
)
from omphys.domain.cosimulation.setup import (
    CoSimulation,
    CoSimulationInterface,
    ExternalField,
)
from omphys.domain.cosimulation.types import CoSimulationType

__all__ = [
    "IMPLICIT_EVENTS",
    "CoSimulation",
    "CoSimulationInterface",
    "CoSimulationKey",
    "CoSimulationKeys",
    "CoSimulationType",
    "ExchangePlace",
    "ExternalField",
    "FlagSpec",
    "SettingKind",
    "SettingSpec",
    "co_simulation_problems",
]
