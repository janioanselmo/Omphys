"""The ``Geometry`` aggregate: the space and the named regions and boundaries."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from omphys.domain.geometry.entities import Boundary, Region
from omphys.domain.geometry.space import Space
from omphys.domain.shared import DomainError, Identifier, InvariantViolationError


class UnknownEntityError(DomainError):
    """Raised when a model refers to a region or boundary the geometry lacks."""


def _duplicates(items: Iterable[object]) -> list[str]:
    return sorted(str(item) for item, count in Counter(items).items() if count > 1)


def _as_identifier(name: Identifier | str) -> Identifier:
    return name if isinstance(name, Identifier) else Identifier(name)


@dataclass(frozen=True, slots=True)
class Geometry:
    """Named regions and boundaries of a model, independent of their source.

    The domain does not know whether the geometry came from Gmsh primitives, a
    CAD file or FreeCAD (ADR 0009); a ``GeometrySource`` adapter builds it.

    Parameters
    ----------
    space : Space
        1D, 2D, 2D axisymmetric or 3D.
    regions : tuple of Region
        At least one region. Names and tags are unique.
    boundaries : tuple of Boundary, optional
        Names and tags are unique, and no boundary shares a name with a region.

    Raises
    ------
    InvariantViolationError
        If there is no region, or names or tags repeat.
    """

    space: Space
    regions: tuple[Region, ...]
    boundaries: tuple[Boundary, ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "regions", tuple(self.regions))
        object.__setattr__(self, "boundaries", tuple(self.boundaries))
        if not self.regions:
            msg = "a geometry needs at least one region"
            raise InvariantViolationError(msg)
        checks: list[tuple[str, list[object]]] = [
            ("region names", [r.name for r in self.regions]),
            ("boundary names", [b.name for b in self.boundaries]),
            ("region tags", [r.tag.value for r in self.regions if r.tag is not None]),
            ("boundary tags", [b.tag.value for b in self.boundaries if b.tag is not None]),
        ]
        for what, values in checks:
            if repeated := _duplicates(values):
                msg = f"repeated {what} in geometry: {', '.join(repeated)}"
                raise InvariantViolationError(msg)
        shared = sorted(
            str(name)
            for name in {r.name for r in self.regions} & {b.name for b in self.boundaries}
        )
        if shared:
            msg = f"names used both as region and boundary: {', '.join(shared)}"
            raise InvariantViolationError(msg)

    @property
    def region_names(self) -> tuple[Identifier, ...]:
        """Region names, in declaration order."""
        return tuple(region.name for region in self.regions)

    @property
    def boundary_names(self) -> tuple[Identifier, ...]:
        """Boundary names, in declaration order."""
        return tuple(boundary.name for boundary in self.boundaries)

    @property
    def is_tagged(self) -> bool:
        """Whether every region and boundary has a physical tag."""
        return all(r.tag is not None for r in self.regions) and all(
            b.tag is not None for b in self.boundaries
        )

    def has_region(self, name: Identifier | str) -> bool:
        """Whether a region with this name exists."""
        return _as_identifier(name) in self.region_names

    def has_boundary(self, name: Identifier | str) -> bool:
        """Whether a boundary with this name exists."""
        return _as_identifier(name) in self.boundary_names

    def region(self, name: Identifier | str) -> Region:
        """Return the region called ``name``.

        Raises
        ------
        UnknownEntityError
            If there is no such region; the message lists the valid names.
        """
        wanted = _as_identifier(name)
        for region in self.regions:
            if region.name == wanted:
                return region
        msg = f"unknown region {str(wanted)!r}; regions: {_listing(self.region_names)}"
        raise UnknownEntityError(msg)

    def boundary(self, name: Identifier | str) -> Boundary:
        """Return the boundary called ``name``.

        Raises
        ------
        UnknownEntityError
            If there is no such boundary; the message lists the valid names.
        """
        wanted = _as_identifier(name)
        for boundary in self.boundaries:
            if boundary.name == wanted:
                return boundary
        msg = f"unknown boundary {str(wanted)!r}; boundaries: {_listing(self.boundary_names)}"
        raise UnknownEntityError(msg)


def _listing(names: tuple[Identifier, ...]) -> str:
    return ", ".join(str(name) for name in names) or "(none)"
