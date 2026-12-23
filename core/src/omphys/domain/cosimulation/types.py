"""The kinds of co-simulation a module offers (ADR 0053, decision 2)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from omphys.domain.physics import Finding
from omphys.domain.physics.discretization import SettingsReader

if TYPE_CHECKING:
    from omphys.domain.model import SimulationModel


def _nothing(model: SimulationModel) -> Iterable[Finding]:
    return ()


@dataclass(frozen=True, slots=True)
class CoSimulationType:
    """How a module reads and checks its part of the ``co_simulation`` block.

    Published by the module in the entry-point group ``omphys.cosimulation``, under
    the name used as ``co_simulation.type``.

    Parameters
    ----------
    name : str
        That name.
    read : SettingsReader
        Turns the block (a mapping of plain values, without ``type``, ``study`` and
        ``step``) into the settings stored in :attr:`CoSimulation.settings`. Raises
        :class:`~omphys.domain.physics.discretization.SettingsError` with the path of a wrong key.
    check : callable, optional
        Returns what is wrong or worth saying once the whole model is valid; the paths
        are inside the block.
    """

    name: str
    read: SettingsReader
    check: Callable[[SimulationModel], Iterable[Finding]] = _nothing
