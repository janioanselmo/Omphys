"""How a geometry is to be meshed."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from omphys.domain.shared import InvariantViolationError, Quantity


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


@dataclass(frozen=True, slots=True)
class MeshSpec:
    """Settings for meshing a geometry.

    All fields are optional; without sizes, the mesher picks them from the
    geometry. Local refinement by region or distance (RF-05) comes in phase 2.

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

    Raises
    ------
    InvariantViolationError
        If ``min_size`` exceeds ``max_size`` or the order is not supported.
    """

    max_size: MeshSize | None = None
    min_size: MeshSize | None = None
    geometric_order: int = 1
    cell_shape: CellShape = CellShape.SIMPLEX

    def __post_init__(self) -> None:
        """Validate the invariants."""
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
