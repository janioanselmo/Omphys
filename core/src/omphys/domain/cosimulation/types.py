"""The kinds of co-simulation a module offers (ADR 0053, decision 2)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from omphys.domain.cosimulation.keys import CoSimulationKeys
from omphys.domain.physics import Finding
from omphys.domain.physics.discretization import SettingsReader
from omphys.domain.shared.titles import check_title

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
    keys : CoSimulationKeys or None, optional
        Every key that ``read`` takes, for the complete schema of the model file and the
        forms made from it. ``None`` by default: the schema leaves the block open.
    description : str, optional
        What the other program does, in one line.
    title : str, optional
        What a person reads for ``name``; made from it when empty.
    """

    name: str
    read: SettingsReader
    check: Callable[[SimulationModel], Iterable[Finding]] = _nothing
    keys: CoSimulationKeys | None = None
    description: str = ""
    title: str = ""

    def __post_init__(self) -> None:
        """Check the title."""
        check_title(self.title, f"co-simulation {self.name}")
