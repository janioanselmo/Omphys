"""Geometry context: shape, named regions and boundaries, and meshing settings.

The domain does not know where a geometry came from (Gmsh primitives, a CAD
file or FreeCAD): that is the job of the ``GeometrySource`` port (ADR 0009).
"""

from omphys.domain.geometry.entities import Boundary, BoundaryTag, Region, RegionTag
from omphys.domain.geometry.geometry import Geometry, UnknownEntityError
from omphys.domain.geometry.mesh_spec import (
    SUPPORTED_GEOMETRIC_ORDERS,
    CellShape,
    MeshSize,
    MeshSpec,
)
from omphys.domain.geometry.space import Space

__all__ = [
    "SUPPORTED_GEOMETRIC_ORDERS",
    "Boundary",
    "BoundaryTag",
    "CellShape",
    "Geometry",
    "MeshSize",
    "MeshSpec",
    "Region",
    "RegionTag",
    "Space",
    "UnknownEntityError",
]
