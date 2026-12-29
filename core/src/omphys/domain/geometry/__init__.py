"""Geometry context: shape, named regions and boundaries, and meshing settings.

The domain does not know where a geometry came from (Gmsh primitives, a CAD
file or FreeCAD): that is the job of the ``GeometrySource`` port (ADR 0009).
"""

from omphys.domain.geometry.continuity import check_contact_separates, continuity_groups
from omphys.domain.geometry.contour import Contour, ContourError, Segment
from omphys.domain.geometry.entities import Boundary, BoundaryTag, Region, RegionTag
from omphys.domain.geometry.geometry import Geometry
from omphys.domain.geometry.mesh_level import LevelRule, MeshLevel
from omphys.domain.geometry.mesh_spec import (
    SUPPORTED_GEOMETRIC_ORDERS,
    AdaptiveRefinement,
    CellShape,
    MeshBox,
    MeshRefinement,
    MeshSize,
    MeshSpec,
)
from omphys.domain.geometry.space import Space
from omphys.domain.shared import UnknownEntityError  # re-exported for convenience

__all__ = [
    "SUPPORTED_GEOMETRIC_ORDERS",
    "AdaptiveRefinement",
    "Boundary",
    "BoundaryTag",
    "CellShape",
    "Contour",
    "ContourError",
    "Geometry",
    "LevelRule",
    "MeshBox",
    "MeshLevel",
    "MeshRefinement",
    "MeshSize",
    "MeshSpec",
    "Region",
    "RegionTag",
    "Segment",
    "Space",
    "UnknownEntityError",
    "check_contact_separates",
    "continuity_groups",
]
