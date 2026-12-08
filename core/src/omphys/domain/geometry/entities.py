"""Named regions and boundaries of a geometry, and their physical tags."""

from __future__ import annotations

from dataclasses import dataclass

from omphys.domain.shared import Identifier, InvariantViolationError


def _check_tag(value: int, kind: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"{kind} tag must be an integer, got {value!r}"
        raise InvariantViolationError(msg)
    if value <= 0:
        msg = f"{kind} tag must be positive, got {value}"
        raise InvariantViolationError(msg)


@dataclass(frozen=True, slots=True, order=True)
class RegionTag:
    """Integer physical tag of a region in the mesh (a Gmsh physical group).

    Parameters
    ----------
    value : int
        Positive integer.

    Raises
    ------
    InvariantViolationError
        If ``value`` is not a positive integer.
    """

    value: int

    def __post_init__(self) -> None:
        """Validate the invariants."""
        _check_tag(self.value, "region")


@dataclass(frozen=True, slots=True, order=True)
class BoundaryTag:
    """Integer physical tag of a boundary in the mesh (a Gmsh physical group).

    Parameters
    ----------
    value : int
        Positive integer.

    Raises
    ------
    InvariantViolationError
        If ``value`` is not a positive integer.
    """

    value: int

    def __post_init__(self) -> None:
        """Validate the invariants."""
        _check_tag(self.value, "boundary")


@dataclass(frozen=True, slots=True)
class Region:
    """A named part of the domain with the geometry's full dimension.

    A region is a volume in 3D, a surface in 2D and a segment in 1D. Materials
    and volumetric sources are assigned to regions.

    Parameters
    ----------
    name : Identifier
        Name used in the model file (e.g. ``tissue``).
    tag : RegionTag or None, optional
        Physical tag in the mesh. ``None`` until a geometry source assigns it.
    """

    name: Identifier
    tag: RegionTag | None = None


@dataclass(frozen=True, slots=True)
class Boundary:
    """A named part of the domain one dimension lower than the geometry.

    A boundary is a surface in 3D, a curve in 2D and a point in 1D. It may lie
    on the outer surface or between two regions. Boundary conditions and
    surface sources are assigned to boundaries.

    Parameters
    ----------
    name : Identifier
        Name used in the model file (e.g. ``ground_plate``).
    tag : BoundaryTag or None, optional
        Physical tag in the mesh. ``None`` until a geometry source assigns it.
    """

    name: Identifier
    tag: BoundaryTag | None = None
