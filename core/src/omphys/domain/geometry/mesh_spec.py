"""How a geometry is to be meshed."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum

from omphys.domain.geometry.geometry import Geometry
from omphys.domain.geometry.mesh_level import MeshLevel
from omphys.domain.shared import (
    Identifier,
    InvariantViolationError,
    Quantity,
    UnknownEntityError,
)


@dataclass(frozen=True, slots=True)
class MeshSize:
    """Target edge length of mesh cells.

    Parameters
    ----------
    length : Quantity
        A positive length, stored in m.

    Raises
    ------
    UnitError
        If ``length`` is not a length.
    InvariantViolationError
        If ``length`` is not positive.

    Examples
    --------
    >>> MeshSize.parse("2 mm").meters
    0.002
    """

    length: Quantity

    def __post_init__(self) -> None:
        """Validate the invariants."""
        self.length.require_dimension("m", name="mesh size")
        if self.length.si_value <= 0:
            msg = f"mesh size must be positive, got {self.length}"
            raise InvariantViolationError(msg)

    @classmethod
    def parse(cls, text: str) -> MeshSize:
        """Create a mesh size from text such as ``"2 mm"``."""
        return cls(Quantity.parse(text))

    @property
    def meters(self) -> float:
        """Length in m."""
        return self.length.si_value

    def scaled(self, factor: float) -> MeshSize:
        """Return this size times ``factor``."""
        return MeshSize(Quantity.of(self.meters * factor, "m"))


class CellShape(Enum):
    """Shape of the mesh cells.

    Attributes
    ----------
    SIMPLEX
        Segments, triangles and tetrahedra. Works with any geometry.
    HYPERCUBE
        Segments, quadrilaterals and hexahedra. Needs a geometry that can be
        recombined or meshed in a structured way.
    """

    SIMPLEX = "simplex"
    HYPERCUBE = "hypercube"


SUPPORTED_GEOMETRIC_ORDERS = (1, 2)

REFINEMENT_GROWTH = 0.5
"""Growth of the cell size per unit of length in the default transition of a refinement."""


@dataclass(frozen=True, slots=True)
class MeshBox:
    """An axis-aligned box given by two opposite corners, in any order.

    Parameters
    ----------
    first, second : tuple of Quantity
        The corners: one length per coordinate of the model's space (``r`` and
        ``z`` on axisymmetric models), stored in m.

    Raises
    ------
    UnitError
        If a coordinate is not a length.
    InvariantViolationError
        If the corners have different numbers of coordinates (or not 1 to 3),
        or a coordinate is the same in both.
    """

    first: tuple[Quantity, ...]
    second: tuple[Quantity, ...]

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "first", tuple(self.first))
        object.__setattr__(self, "second", tuple(self.second))
        for value in (*self.first, *self.second):
            value.require_dimension("m", name="box coordinate")
        if len(self.first) != len(self.second) or len(self.first) not in (1, 2, 3):
            msg = (
                "the two corners of a box need the same number of coordinates (1 to 3), "
                f"got {len(self.first)} and {len(self.second)}"
            )
            raise InvariantViolationError(msg)
        if any(a == b for a, b in zip(self.low, self.high, strict=True)):
            msg = "the two corners of a box must differ in every coordinate"
            raise InvariantViolationError(msg)

    @property
    def low(self) -> tuple[float, ...]:
        """Smallest coordinates, in m."""
        return tuple(
            min(a.si_value, b.si_value) for a, b in zip(self.first, self.second, strict=True)
        )

    @property
    def high(self) -> tuple[float, ...]:
        """Largest coordinates, in m."""
        return tuple(
            max(a.si_value, b.si_value) for a, b in zip(self.first, self.second, strict=True)
        )


@dataclass(frozen=True, slots=True)
class MeshRefinement:
    """A smaller cell size in part of the geometry (RF-05).

    The size is ``size`` in the zone and grows linearly to the size of the rest
    of the mesh over ``transition``. Where refinements overlap, the smallest
    size applies.

    Parameters
    ----------
    name : Identifier
        Name of the refinement, for messages.
    size : MeshSize
        Cell size in the zone.
    regions : tuple of Identifier, optional
        The zone is these regions.
    boundaries : tuple of Identifier, optional
        The zone is these boundaries (outer ones or interfaces), and the points
        up to ``distance`` from them.
    box : MeshBox or None, optional
        The zone is this box.
    distance : Quantity or None, optional
        Only with ``boundaries``: a length, not negative; 0 when omitted.
    transition : Quantity or None, optional
        A positive length; when omitted it follows from the sizes
        (:meth:`transition_to`).

    Raises
    ------
    UnitError
        If ``distance`` or ``transition`` is not a length.
    InvariantViolationError
        If not exactly one of ``regions``, ``boundaries`` and ``box`` is given,
        ``distance`` comes without ``boundaries`` or is negative, or
        ``transition`` is not positive.
    """

    name: Identifier
    size: MeshSize
    regions: tuple[Identifier, ...] = ()
    boundaries: tuple[Identifier, ...] = ()
    box: MeshBox | None = None
    distance: Quantity | None = None
    transition: Quantity | None = None

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "regions", tuple(self.regions))
        object.__setattr__(self, "boundaries", tuple(self.boundaries))
        if sum((bool(self.regions), bool(self.boundaries), self.box is not None)) != 1:
            msg = "a mesh refinement needs exactly one of regions, boundaries and box"
            raise InvariantViolationError(msg)
        if self.distance is not None:
            self.distance.require_dimension("m", name="distance")
            if not self.boundaries:
                msg = "distance is measured from boundaries: give it only with boundaries"
                raise InvariantViolationError(msg)
            if self.distance.si_value < 0:
                msg = f"distance must not be negative, got {self.distance}"
                raise InvariantViolationError(msg)
        if self.transition is not None:
            self.transition.require_dimension("m", name="transition")
            if self.transition.si_value <= 0:
                msg = f"transition must be positive, got {self.transition}"
                raise InvariantViolationError(msg)

    def transition_to(self, size: float) -> float:
        """Length over which the cells grow from the zone's size to ``size``, both in m.

        ``transition`` when given; else the one along which the size grows by
        :data:`REFINEMENT_GROWTH` times the distance travelled.
        """
        if self.transition is not None:
            return self.transition.si_value
        # A size equal to ``size`` refines nothing, but the length must be positive.
        return max((size - self.size.meters) / REFINEMENT_GROWTH, self.size.meters)

    def problems(self, geometry: Geometry) -> list[tuple[str, str]]:
        """Return what does not fit ``geometry``: each message and the key it is about."""
        found: list[tuple[str, str]] = []
        for region in self.regions:
            try:
                geometry.region(region)
            except UnknownEntityError as error:
                found.append((f"mesh refinement {self.name}: {error}", "regions"))
        for boundary in self.boundaries:
            try:
                geometry.boundary(boundary)
            except UnknownEntityError as error:
                found.append((f"mesh refinement {self.name}: {error}", "boundaries"))
        space = geometry.space
        if self.box is not None and len(self.box.first) != space.dimension:
            msg = (
                f"mesh refinement {self.name}: a {space.value} model needs box corners of "
                f"{space.dimension} coordinate(s) ({', '.join(space.coordinates)}), "
                f"got {len(self.box.first)}"
            )
            found.append((msg, "box"))
        return found


@dataclass(frozen=True, slots=True)
class AdaptiveRefinement:
    """Refinement of the mesh where the estimated error of the solution is large (ADR 0062).

    The model is solved, its error estimated, the cells that hold most of it
    split, and so on until the target or a limit is reached.

    Parameters
    ----------
    target_energy_error : float
        Estimated error at which to stop, in the energy norm, relative to the
        solution minus its mean; between 0 and 1, both excluded.
    max_cells : int, optional
        Most cells of a mesh to solve on; a finer mesh is not solved.
    max_rounds : int, optional
        Most times the mesh is refined.
    marking : float, optional
        Fraction of the squared error that the cells marked in a round hold,
        above 0 and at most 1. Less gives more rounds and a mesh closer to the best.

    Raises
    ------
    InvariantViolationError
        If a value is out of its range.
    """

    target_energy_error: float
    max_cells: int = 200_000
    max_rounds: int = 20
    marking: float = 0.5

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if not 0 < self.target_energy_error < 1:
            msg = f"target_energy_error must be between 0 and 1, got {self.target_energy_error}"
            raise InvariantViolationError(msg)
        if not 0 < self.marking <= 1:
            msg = f"marking must be above 0 and at most 1, got {self.marking}"
            raise InvariantViolationError(msg)
        for name, value in (("max_cells", self.max_cells), ("max_rounds", self.max_rounds)):
            if value < 1:
                msg = f"{name} must be at least 1, got {value}"
                raise InvariantViolationError(msg)


@dataclass(frozen=True, slots=True)
class MeshSpec:
    """Settings for meshing a geometry.

    All fields are optional; without sizes, the mesher picks them from the
    geometry.

    Parameters
    ----------
    max_size : MeshSize or None, optional
        Largest cell size.
    min_size : MeshSize or None, optional
        Smallest cell size; not larger than ``max_size``.
    geometric_order : int, optional
        Order of the cell geometry: 1 (straight edges) or 2 (curved edges,
        follows curved boundaries better). Independent of the order of the
        finite element used for the fields.
    cell_shape : CellShape, optional
        Simplex (default) or hypercube cells.
    refinements : tuple of MeshRefinement, optional
        Zones with smaller cells (RF-05); their names are unique. A size
        outside ``min_size`` to ``max_size`` is clamped to that range.
    adaptive : AdaptiveRefinement or None, optional
        Refine the mesh where the error of the solution is large; only with
        simplex cells. ``None``: one mesh, as built.
    optimize : bool, optional
        Improve the worst tetrahedra of the mesh once it is made, moving and
        reconnecting the nodes inside the regions; their surfaces are kept. With
        ``adaptive``, every refined mesh too.
    level : MeshLevel or None, optional
        Sizes taken from the geometry (ADR 0075), instead of ``max_size`` and
        ``min_size``. With ``refinements`` the smallest size applies; with
        ``adaptive`` it is the first mesh.

    Raises
    ------
    InvariantViolationError
        If ``level`` comes with ``max_size`` or ``min_size``, ``min_size``
        exceeds ``max_size``, the order is not supported, two refinements share
        a name, or ``adaptive`` comes with other cells.
    """

    max_size: MeshSize | None = None
    min_size: MeshSize | None = None
    geometric_order: int = 1
    cell_shape: CellShape = CellShape.SIMPLEX
    refinements: tuple[MeshRefinement, ...] = ()
    adaptive: AdaptiveRefinement | None = None
    optimize: bool = False
    level: MeshLevel | None = None

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "refinements", tuple(self.refinements))
        if self.level is not None and (self.max_size, self.min_size) != (None, None):
            given = "max_size" if self.max_size is not None else "min_size"
            msg = (
                f"level ({self.level.value}) chooses the cell sizes from the geometry and "
                f"{given} gives them by hand: keep one of the two (refinements work with both)"
            )
            raise InvariantViolationError(msg)
        names = [r.name for r in self.refinements]
        if len(set(names)) != len(names):
            msg = f"repeated mesh refinement names: {', '.join(map(str, names))}"
            raise InvariantViolationError(msg)
        if (
            self.max_size is not None
            and self.min_size is not None
            and self.min_size.meters > self.max_size.meters
        ):
            msg = (
                f"min_size ({self.min_size.length}) must not exceed "
                f"max_size ({self.max_size.length})"
            )
            raise InvariantViolationError(msg)
        if (
            type(self.geometric_order) is not int
            or self.geometric_order not in SUPPORTED_GEOMETRIC_ORDERS
        ):
            msg = (
                f"geometric_order must be one of {SUPPORTED_GEOMETRIC_ORDERS}, "
                f"got {self.geometric_order!r}"
            )
            raise InvariantViolationError(msg)
        if self.adaptive is not None and self.cell_shape is not CellShape.SIMPLEX:
            msg = "adaptive refines triangles and tetrahedra only: it needs cell_shape: simplex"
            raise InvariantViolationError(msg)

    def scaled(self, factor: float) -> MeshSpec:
        """Return settings whose cells are ``factor`` times as large everywhere.

        For the meshes of a convergence study. Every *size* is scaled:
        ``max_size``, ``min_size`` and the size of each refinement. The lengths
        that say where the refinements are (box, ``distance``, ``transition``)
        are parts of the geometry and stay, so the size wanted at each point
        is scaled by the same factor and the meshes are one family. If they
        shrank with the cells, a point near a zone would be in it on the first
        mesh and out of it on the next. A default ``transition`` depends on
        the sizes, so it is fixed at its length before scaling.

        Raises
        ------
        InvariantViolationError
            If ``factor`` is not positive, a refinement has no
            ``transition`` and there is no ``max_size`` to take one from, or
            the sizes come from a ``level``.
        """
        if self.level is not None:
            msg = f"level ({self.level.value}) has no size to scale: give max_size instead"
            raise InvariantViolationError(msg)
        refinements = []
        for refinement in self.refinements:
            if refinement.transition is None and self.max_size is None:
                msg = f"mesh refinement {refinement.name}: scaling it needs mesh.max_size"
                raise InvariantViolationError(msg)
            far = 0.0 if self.max_size is None else self.max_size.meters
            refinements.append(
                replace(
                    refinement,
                    size=refinement.size.scaled(factor),
                    transition=Quantity.of(refinement.transition_to(far), "m"),
                )
            )
        return replace(
            self,
            max_size=None if self.max_size is None else self.max_size.scaled(factor),
            min_size=None if self.min_size is None else self.min_size.scaled(factor),
            refinements=tuple(refinements),
        )

    def reference_problems(self, geometry: Geometry) -> list[tuple[str, tuple[str, str, str]]]:
        """Return the refinements' problems with ``geometry``: unknown names, box dimension.

        Each is a message and its path under the ``mesh`` block, e.g.
        ``("refinements", "edge", "boundaries")``.
        """
        return [
            (message, ("refinements", str(refinement.name), key))
            for refinement in self.refinements
            for message, key in refinement.problems(geometry)
        ]
