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

    A boundary is a surface in 3D, a curve in 2D and a point in 1D. It lies
    either on the outer surface of the domain or, as an **interface**, between
    two regions (ADR 0020). Boundary conditions and surface sources are
    assigned to boundaries; region, boundary and interface names share one
    namespace.

    Parameters
    ----------
    name : Identifier
        Name used in the model file (e.g. ``ground_plate``).
    tag : BoundaryTag or None, optional
        Physical tag in the mesh. ``None`` until a geometry source assigns it.
    sides : (Identifier, Identifier) or None, optional
        For an interface, the two regions it separates, ``(first, second)``;
        the order is the orientation: the normal points from ``first`` into
        ``second``, and flows through the interface are counted from
        ``first`` into ``second``. ``None`` (default) for an outer boundary.
    restricted : bool, optional
        For an interface only: whether the geometry source selects some of
        the facets between its two regions (``geometry.source.interfaces``)
        instead of all of them. ``False`` by default.

    Raises
    ------
    InvariantViolationError
        If the two sides are the same region, or ``restricted`` is set on an
        outer boundary.
    """

    name: Identifier
    tag: BoundaryTag | None = None
    sides: tuple[Identifier, Identifier] | None = None
    restricted: bool = False

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if self.sides is None:
            if self.restricted:
                msg = (
                    f"boundary {self.name}: only an interface (between two regions) "
                    "can be restricted to some of its facets"
                )
                raise InvariantViolationError(msg)
            return
        sides = tuple(self.sides)
        if len(sides) != 2:
            msg = f"interface {self.name} must be between exactly two regions, got {len(sides)}"
            raise InvariantViolationError(msg)
        first, second = sides
        if first == second:
            msg = f"interface {self.name} must be between two different regions, got {first} twice"
            raise InvariantViolationError(msg)
        object.__setattr__(self, "sides", (first, second))

    @property
    def is_interface(self) -> bool:
        """Whether the boundary lies between two regions instead of on the outer surface."""
        return self.sides is not None
