"""A field of a step that was solved, as the rules about its result see it (ADR 0086)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol


class FieldMeasures(Protocol):
    """Averages of a solved field and the size of the body, worked out only if a rule asks.

    They are of the last instant of the step, from the values at the corners of the cells (a
    curved cell counts as a straight one). Every process gets the same numbers, and must ask
    for the same ones. In a 2D axisymmetric model the volumes and areas are of the whole body of
    revolution; in a plane one, per metre of depth.
    """

    def length(self) -> float:
        """Longest side of the box, along the axes, that holds the body, in m."""

    def volume(self) -> float:
        """Volume of the body, in m^3 (m^2 in a plane model, m in 1D)."""

    def area(self, boundary: str | None = None) -> float:
        """Area of a boundary or interface around the field, or of all its surface, in m^2.

        In m in a plane model; 0 for a name that is not on the outer surface of the regions
        where the field is solved.
        """

    def mean_magnitude(self) -> float:
        """Mean over the volume of the magnitude of the field, in its SI unit."""

    def strains(self) -> Mapping[str, float]:
        """Root mean square of the symmetric gradient of a vector field, by region."""

    def coarse_cells(self, diffusivity: float, limit: float) -> CoarseCells | None:
        r"""Cells where a velocity that should have no divergence has too much; ``None`` if none.

        Those with :math:`h \, |\nabla \cdot \mathbf{u}| \sqrt{|\mathbf{u}| h / \nu} > c U`:
        :math:`h` is the edge of a regular cell of the same volume, :math:`\nu` the
        ``diffusivity`` (the kinematic viscosity, in m^2/s) and :math:`U` the root mean square of
        the velocity; :math:`c` is the ``limit``. The divergence and the velocity are root mean
        squares over the cell.
        """

    def crossing(self, boundary: str) -> tuple[float, float]:
        """Flow of a velocity into the body and out of it through an outer boundary.

        Both positive, in m^3/s (m^2/s in a plane model); zero for a name that is not on the
        outer surface.
        """


@dataclass(frozen=True, slots=True)
class CoarseCells:
    """Cells too large for a flow without divergence (:meth:`FieldMeasures.coarse_cells`).

    Parameters
    ----------
    share : float
        Their part of the volume of the field, from 0 to 1.
    region : str
        The region with the largest volume of them.
    place : tuple of float
        Coordinates, in m, of the middle of one of them, the nearest to the centre of them all.
    size : float
        Their mean size, the edge of a regular cell of the same volume, in m.
    """

    share: float
    region: str
    place: tuple[float, ...]
    size: float


@dataclass(frozen=True, slots=True)
class SolvedField:
    """A field of a step that was solved.

    Parameters
    ----------
    name : str
        Name of the field.
    minimum, maximum : float
        Its smallest and largest values (over the components of a vector), over every instant
        that was written, in its SI unit.
    spread : float
        Largest difference between two values of the same component at the same instant: what a
        uniform motion of a body does not count.
    start : tuple of float
        Smallest and largest values at the first instant that was written.
    measures : FieldMeasures
        Averages, and the size of the body.
    """

    name: str
    minimum: float
    maximum: float
    spread: float
    start: tuple[float, float]
    measures: FieldMeasures
