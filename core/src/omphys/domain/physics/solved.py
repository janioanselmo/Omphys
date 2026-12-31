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
