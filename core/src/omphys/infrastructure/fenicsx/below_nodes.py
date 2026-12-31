r"""Whether a state variable, positive at its nodes, is negative between them (ADR 0042).

A state variable is integrated at the nodes of its elements and interpolated between them. With
elements of degree 2 or more the interpolant of positive values may be negative: in one dimension,
of a variable that grows by a factor :math:`q` in each half of a cell,

.. math::

    \min y = y_0 \left(1 - (q - 3)^2 / 8\right) < 0 \quad \text{for } q > 3 + 2\sqrt 2,

a factor of 34 over the cell, which an Arrhenius dose easily has on a coarse mesh. An equation that
reads ``exp(-dose)`` there takes a value that no point ever had. With degree 0 or 1 the
interpolant stays between the nodal values.

:class:`BelowNodes` looks for it after every step, at points inside the cells, and changes
nothing. A variable that was ever negative at a node has the right to be so, and is left alone.
numpy, basix and mpi4py are imported inside the methods.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

LIMIT = 1e-3
"""Part of the variable's largest nodal value that it must pass below zero to be reported."""

PURE_LIMIT = 1e-2
"""The same for a variable without a unit, as a value: ``exp(-y)`` is then 1 % too large.
An Arrhenius dose may be 1e5 in one cell and -10 between the nodes of another."""

ROUND_OFF = 1e-9
"""A value above minus this part of the largest one is not taken as negative."""

BLOCK = 8192
"""Cells looked at together: their values stay in the processor's cache."""


@dataclass(frozen=True, slots=True)
class Dip:
    """The lowest value found between the nodes, over the instants looked at.

    Parameters
    ----------
    since : float
        First instant at which the variable was too low, in s.
    time : float
        Instant of the lowest value, in s.
    value : float
        That value, in the SI unit of the variable.
    largest : float
        Largest nodal value of the variable at that instant.
    """

    since: float
    time: float
    value: float
    largest: float


@dataclass(frozen=True, slots=True)
class Seen:
    """What was found so far; the same on every process."""

    signed: bool = False
    """Whether the variable was negative at a node."""
    dip: Dip | None = None


@dataclass(slots=True)
class BelowNodes:
    """Look at a variable between its nodes, on some cells.

    Parameters
    ----------
    space : Any
        Its scalar dolfinx function space, discontinuous Lagrange of degree 2 or more.
    cells : Any
        Local cells of its regions.
    pure : bool
        Whether the variable has no unit, so that :data:`PURE_LIMIT` holds for it.
    """

    space: Any
    cells: Any
    pure: bool
    seen: Seen = field(default_factory=Seen)
    _dofs: Any = None
    _basis: Any = None
    _points: Any = None

    def __post_init__(self) -> None:
        """Tabulate the basis at points inside the cell: those of a quadrature of its square."""
        import basix

        element = self.space.element.basix_element
        points, _ = basix.make_quadrature(element.cell_type, 2 * element.degree)
        self._points = points
        self._basis = element.tabulate(0, points)[0, :, :, 0].T
        self._dofs = self.space.dofmap.list[self.cells]

    def look(self, time: float, values: Any) -> None:
        """Look at the local ``values`` of the variable at ``time``, in s (collective)."""
        import numpy as np

        if self.seen.signed:
            return
        low = between = np.inf
        high = -np.inf
        for start in range(0, len(self._dofs), BLOCK):
            nodal = values[self._dofs[start : start + BLOCK]]
            low = min(low, float(nodal.min()))
            high = max(high, float(nodal.max()))
            between = min(between, float((nodal @ self._basis).min()))
        self.seen = self._after(time, low, between, high)

    def foresee(self, time: float, value: Any) -> Seen:
        """Return what would be known after ``time``, in s, with the values of a UFL expression.

        For what the equations read in a step that was not accepted; :attr:`seen` stays as it is
        (collective).
        """
        import numpy as np
        from dolfinx import fem

        if self.seen.signed:
            return self.seen
        nodes = self.space.element.interpolation_points
        nodal, inside = (
            fem.Expression(value, points).eval(self.space.mesh, self.cells)
            for points in (nodes, self._points)
        )
        low = float(np.min(nodal, initial=np.inf))
        high = float(np.max(nodal, initial=-np.inf))
        return self._after(time, low, float(np.min(inside, initial=np.inf)), high)

    def _after(self, time: float, low: float, between: float, high: float) -> Seen:
        """Return :func:`after` for the values of every process (collective)."""
        import numpy as np
        from mpi4py import MPI

        found = np.empty(3)
        self.space.mesh.comm.Allreduce(np.array([low, between, -high]), found, op=MPI.MIN)
        low, between, high = float(found[0]), float(found[1]), -float(found[2])
        return after(self.seen, time, low, between, high, pure=self.pure)


def after(seen: Seen, time: float, low: float, between: float, high: float, *, pure: bool) -> Seen:
    """Return what is known after an instant ``time``, in s.

    ``low`` and ``high`` are the least and the largest nodal values then, and ``between`` the
    lowest value inside the cells; ``pure`` says that they have no unit.
    """
    if low < -ROUND_OFF * high:
        return Seen(signed=True)
    limit = LIMIT * high
    if pure:
        limit = max(min(limit, PURE_LIMIT), ROUND_OFF * high)
    if not between < -limit:
        return seen
    dip = seen.dip
    if dip is None:
        return Seen(dip=Dip(time, time, between, high))
    if between < dip.value:
        return Seen(dip=Dip(dip.since, time, between, high))
    return seen


def warning(name: str, physics: str, unit: str, dip: Dip) -> str:
    """Return the line of the run's notes for a variable that was negative between its nodes."""
    return (
        f"WARNING: state variable {name} (physics {physics}): it {_measured(name, unit, dip)}: "
        f"the results may be wrong. {TO_DO}"
    )


def stopped(name: str, physics: str, unit: str, dip: Dip) -> str:
    """Return the same for the error of Newton's method, which may have failed for it."""
    return (
        f"State variable {name} (physics {physics}), which the equations read, "
        f"{_measured(name, unit, dip)}: this may be what stopped the method. {TO_DO}"
    )


TO_DO = (
    "Give the variable degree: 1 or degree: 0, or refine the mesh where it is steep, "
    "and compare two meshes (ADR 0042)"
)
"""What to do about a variable that is negative between its nodes."""


def _measured(name: str, unit: str, dip: Dip) -> str:
    """Say what was found, and what it does."""
    of = "" if unit in ("", "1") else f" {unit}"
    return (
        "is positive at the nodes of its "
        f"elements but negative between them, down to {dip.value:.3g}{of} at t = {dip.time:g} s, "
        f"when its largest value was {dip.largest:.3g}{of} (first at t = {dip.since:g} s). It is "
        "too steep for cells of this size, and an expression that reads it there, such as "
        f"exp(-{name}) or sqrt({name}), takes a value that no point has"
    )
