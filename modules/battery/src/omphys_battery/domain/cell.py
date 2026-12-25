"""What a run needs from a cell without space, whatever solves it (ADR 0065)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class CellState:
    """The cell at the end of a time window.

    Parameters
    ----------
    voltage : float
        Terminal voltage, in V.
    state_of_charge : float
        Fraction of the capacity left: 1 full, 0 empty.
    heat : float
        Total heat of the cell in W: its mean over the window, or the instantaneous
        value at the start of the run. Positive when the cell gives heat.
    """

    voltage: float
    state_of_charge: float
    heat: float


@dataclass(frozen=True, slots=True)
class CellEnd:
    """A limit of the cell, reached before the end of a time window.

    Parameters
    ----------
    limit : str
        What was reached, for the message (``minimum voltage``).
    elapsed : float
        Time from the start of the window, in s.
    voltage : float or None
        Terminal voltage then, in V; ``None`` if unknown.
    """

    limit: str
    elapsed: float
    voltage: float | None = None


class Cell(Protocol):
    """A cell with a given current, stepped with a given temperature."""

    capacity: float
    """Charge between empty and full, in A*h."""
    volume: float | None
    """Volume of the cell in its parameters, in m^3, if they have one."""
    solver: str
    """Program that solves it and its version, for the manifest."""

    def start(self, temperature: float) -> CellState | CellEnd:
        """Set the initial state at a uniform ``temperature`` (K) and return it."""
        ...

    def advance(self, duration: float, temperature: float) -> CellState | CellEnd:
        """Go on for ``duration`` s with the cell at ``temperature`` (K)."""
        ...
