"""The ``Geometry`` aggregate: the space and the named regions, boundaries and interfaces."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from omphys.domain.geometry.entities import Boundary, Region
from omphys.domain.geometry.space import Space
from omphys.domain.shared import Identifier, InvariantViolationError, UnknownEntityError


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
        Outer boundaries and interfaces (boundaries with ``sides``, ADR 0020).
        Names and tags are unique, and no boundary shares a name with a
        region. An interface is between two declared regions, and two
        interfaces between the same two regions (in either order) must both
        be ``restricted``, or they would take the same facets.

    Raises
    ------
    InvariantViolationError
        If there is no region, names or tags repeat, an interface names an
        undeclared region, or two unrestricted interfaces share their regions.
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
        self._check_interfaces()

    def _check_interfaces(self) -> None:
        """Check that interfaces name declared regions and do not overlap (ADR 0020, rule 1)."""
        declared = set(self.region_names)
        pairs: dict[frozenset[Identifier], list[Boundary]] = {}
        for interface in self.interfaces:
            assert interface.sides is not None
            unknown = [str(side) for side in interface.sides if side not in declared]
            if unknown:
                msg = (
                    f"interface {interface.name} is between unknown region(s) "
                    f"{', '.join(unknown)}; regions: {_listing(self.region_names)}"
                )
                raise InvariantViolationError(msg)
            pairs.setdefault(frozenset(interface.sides), []).append(interface)
        for same in pairs.values():
            if len(same) > 1 and not all(i.restricted for i in same):
                first, second = sorted(str(side) for side in same[0].sides or ())
                msg = (
                    f"interfaces {_listing(tuple(i.name for i in same))} are all between "
                    f"{first} and {second}: without a selector in geometry.source.interfaces "
                    "for each, they would take the same facets"
                )
                raise InvariantViolationError(msg)

    @property
    def region_names(self) -> tuple[Identifier, ...]:
        """Region names, in declaration order."""
        return tuple(region.name for region in self.regions)

    @property
    def boundary_names(self) -> tuple[Identifier, ...]:
        """Boundary names, interfaces included, in declaration order."""
        return tuple(boundary.name for boundary in self.boundaries)

    @property
    def interfaces(self) -> tuple[Boundary, ...]:
        """Boundaries between two regions (ADR 0020), in declaration order."""
        return tuple(b for b in self.boundaries if b.is_interface)

    @property
    def interface_names(self) -> tuple[Identifier, ...]:
        """Interface names, in declaration order."""
        return tuple(interface.name for interface in self.interfaces)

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
        """Whether a boundary (outer or interface) with this name exists."""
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
        """Return the boundary (outer or interface) called ``name``.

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
