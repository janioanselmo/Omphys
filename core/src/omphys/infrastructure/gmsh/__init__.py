"""Gmsh adapter: implements ``GeometryMesher``.

Available: primitives (interval, rectangle, box) with named sides. Planned: CAD
files (STEP, IGES, BREP, STL) through OpenCASCADE, keeping solid and face names
as regions and boundaries (RF-02, RF-31; ADR 0003, 0009).
"""

from omphys.infrastructure.gmsh.primitives import (
    GmshPrimitiveMesher,
    PrimitiveSource,
    parse_source,
)

__all__ = ["GmshPrimitiveMesher", "PrimitiveSource", "parse_source"]
