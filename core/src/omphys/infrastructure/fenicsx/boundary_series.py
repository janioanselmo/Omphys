r"""Boundary quantities at every output instant of a transient step (``output.boundary_series``).

The run manifest's ``boundary_quantities`` hold the flows, forces and interface
quantities at the end of each study step. :class:`BoundarySeries` evaluates the same
quantities, with the same function (so its last instant equals them bit by bit), each
time the backend writes the fields, and writes them to ``<stem>_boundaries.csv``
(rank 0), in a long format::

    time [s], output [s], interval [s], quantity, boundary, from, to, unit, value

**When a value holds.** A consistent flow (see :mod:`.reaction`) is the residual of one
step of the θ scheme, so it belongs to that step, not to the instant of the fields:

- ``output`` is the output instant (that of the fields in the other files);
- ``time`` is the instant the value approximates, :math:`t_n + \theta \Delta t`: the
  output instant with backward Euler, the **middle of the step** with Crank-Nicolson;
- ``interval`` is :math:`\Delta t`, the length of the step that ends at ``output``. The
  value times it is what crossed the boundary in that step, exactly, in the balance of
  the scheme: with Crank-Nicolson the value is the mean over the step (a second-order
  value at its middle), and must not be read as the flow at ``output``. In a step
  taken as two halves (the Crank-Nicolson start-up, adaptive steps) it is the second.

``interval`` is empty where nothing is balanced over the step: a quasi-static physics,
a physics with inertia, and quantities integrated from the solution (``time`` is then
``output``).

**Coefficients.** The values are taken before the state variables and the events of the
instant change the coefficients, so a flow is that of the step as it was solved. The
manifest's ``boundary_quantities`` are evaluated after them: with an event at the end
of the step, or a state variable corrected after each step (``coupling: explicit``),
the two may differ there.

**The initial instant** is left out: no step ends there, and the coefficients some
quantities read (the irradiation of an enclosure) exist only after a solve. A
quasi-static physics solves the initial instant, so it has its value.

**Co-simulation.** The outputs of a time window wait until it is accepted (ADR 0053),
but a flow needs both levels of its own step, which the next step overwrites.
:meth:`~BoundarySeries.measure` is therefore called when a step is solved and
:meth:`~BoundarySeries.record` when its window is accepted; the values of a repeated
window are replaced by those of its next solve.
"""

from __future__ import annotations

import csv
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import Any, Self, TextIO

from omphys.domain.study import Transient

BoundaryEntry = tuple[str, str, str, float, float | None, tuple[str, str] | None]
"""Quantity, boundary, unit, value, instant (s) and, on an interface, the regions it leaves
and enters."""

Evaluate = Callable[[Any, float | None, float | None], list[BoundaryEntry]]
"""``(residual, instant of the flows, instant of the fields)`` to every quantity."""


@dataclass(slots=True)
class BoundaryHistory:
    """One quantity on one boundary (or one side of an interface) over a step, in SI."""

    name: str
    boundary: str
    unit: str
    sides: tuple[str, str] | None = None
    times: list[float] = field(default_factory=list)
    outputs: list[float] = field(default_factory=list)
    intervals: list[float | None] = field(default_factory=list)
    values: list[float] = field(default_factory=list)


def boundaries_file(directory: Path, stem: str) -> Path:
    """CSV file with the boundary series of the field written to ``<stem>.xdmf``."""
    return directory / f"{stem}_boundaries.csv"


class BoundarySeries:
    """Boundary quantities of one physics in one transient step, at every instant written.

    Use it as a context manager on every MPI process (the evaluation is collective).

    Parameters
    ----------
    output_dir : Path
        Results folder.
    stem : str
        Stem of the solved field's files.
    due : collection of float
        The output instants, in s (:func:`output_instants`).
    evaluate : callable
        The function that also gives the values at the end of the step.
    root : bool
        Whether this process writes the file.
    """

    def __init__(
        self,
        output_dir: Path,
        stem: str,
        due: Collection[float],
        evaluate: Evaluate,
        *,
        root: bool,
    ) -> None:
        self.file = boundaries_file(output_dir, stem)
        self._due = due
        self._evaluate = evaluate
        self._root = root
        self._stream: TextIO | None = None
        self._writer: Any = None
        self._held: dict[float, tuple[float | None, list[BoundaryEntry]]] = {}
        self._histories: dict[Any, BoundaryHistory] = {}

    def __enter__(self) -> Self:
        """Open the file on the writing process."""
        if self._root:
            self._stream = self.file.open("w", encoding="utf-8", newline="")
            self._writer = csv.writer(self._stream)
            self._writer.writerow(
                [
                    "time [s]",
                    "output [s]",
                    "interval [s]",
                    "quantity",
                    "boundary",
                    "from",
                    "to",
                    "unit",
                    "value",
                ]
            )
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the file."""
        if self._stream is not None:
            self._stream.close()

    def measure(
        self,
        output: float,
        residual: Any,
        instant: float,
        interval: float | None,
        always: bool = False,
    ) -> None:
        """Evaluate every quantity for the step just solved, if its end is an output instant.

        Nothing is written until :meth:`record`; measuring the same instant again (a
        repeated time window) replaces the values held.

        Parameters
        ----------
        output : float
            The end of the step, in s.
        residual : Any
            UFL residual of the step at its solution.
        instant : float
            Instant the flows refer to, in s.
        interval : float or None
            Length of the step, in s, if the flows balance it.
        always : bool, optional
            Evaluate at any instant: one that may turn out to be the last (a co-simulation
            that ends early).
        """
        if not always and output not in self._due:
            return
        self._held[output] = (interval, self._evaluate(residual, instant, None))

    def record(self, output: float) -> None:
        """Write the values held for the accepted instant ``output`` (s), if there are any."""
        length, found = self._held.pop(output, (None, []))
        for name, boundary, unit, value, at, sides in found:
            time = output if at is None else at  # integrated from the solution: no instant
            interval = None if at is None else length
            history = self._histories.setdefault(
                (name, boundary, unit, sides), BoundaryHistory(name, boundary, unit, sides)
            )
            history.times.append(time)
            history.outputs.append(output)
            history.intervals.append(interval)
            history.values.append(value)
            if self._writer is not None:
                self._writer.writerow(
                    [
                        repr(float(time)),
                        repr(float(output)),
                        "" if interval is None else repr(float(interval)),
                        name,
                        boundary,
                        *(sides or ("", "")),
                        unit,
                        repr(value),
                    ]
                )

    @property
    def histories(self) -> list[BoundaryHistory]:
        """The values written so far, one history per quantity, boundary and side."""
        return list(self._histories.values())


def output_instants(step: Transient) -> frozenset[float]:
    """Instants (s) at which the backend writes the fields of a transient step."""
    times = step.span.times
    return frozenset((*times[:: step.output_every], times[-1]))
