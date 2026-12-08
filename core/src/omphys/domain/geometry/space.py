"""Kind of space a model lives in."""

from __future__ import annotations

from enum import Enum


class Space(Enum):
    """Spatial setting of a geometry (RF-01).

    Attributes
    ----------
    LINE
        1D, coordinate ``x``.
    PLANE
        2D Cartesian, coordinates ``x`` and ``y``.
    AXISYMMETRIC
        2D axisymmetric, coordinates ``r`` (``x`` in the mesh, ``r >= 0``) and
        ``z`` (``y`` in the mesh); the axis of symmetry is ``r = 0``.
    SOLID
        3D, coordinates ``x``, ``y`` and ``z``.
    """

    LINE = "1d"
    PLANE = "2d"
    AXISYMMETRIC = "2d_axisymmetric"
    SOLID = "3d"

    @property
    def dimension(self) -> int:
        """Topological dimension of the mesh cells (1, 2 or 3)."""
        return _DIMENSIONS[self]

    @property
    def coordinates(self) -> tuple[str, ...]:
        """Names of the coordinates, as written in expressions (ADR 0015).

        ``("r", "z")`` on axisymmetric models, which are the mesh ``x`` and ``y``.
        """
        return _COORDINATES[self]


_DIMENSIONS = {Space.LINE: 1, Space.PLANE: 2, Space.AXISYMMETRIC: 2, Space.SOLID: 3}
_COORDINATES = {
    Space.LINE: ("x",),
    Space.PLANE: ("x", "y"),
    Space.AXISYMMETRIC: ("r", "z"),
    Space.SOLID: ("x", "y", "z"),
}
