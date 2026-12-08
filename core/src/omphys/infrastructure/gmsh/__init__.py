"""Gmsh adapter: implements ``GeometryMesher``.

Primitives (interval, rectangle, box) with named sides, and CAD files (STEP,
IGES, BREP) through OpenCASCADE, with CAD solid names as regions and geometric
selectors for boundaries (RF-02, RF-31; ADR 0003, 0009, 0014), and ready-made
Gmsh meshes (``.msh``) whose physical groups are the regions and boundaries.
STL and FreeCAD files come later.
"""

from omphys.infrastructure.gmsh.cad import (
    CadEntity,
    CadSource,
    GmshCadMesher,
    inventory,
    parse_cad_source,
)
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.infrastructure.gmsh.meshfile import (
    GmshMeshFileReader,
    MeshFileSource,
    parse_mesh_source,
)
from omphys.infrastructure.gmsh.primitives import (
    GmshPrimitiveMesher,
    PrimitiveSource,
    parse_source,
)

__all__ = [
    "CadEntity",
    "CadSource",
    "GmshCadMesher",
    "GmshMeshFileReader",
    "GmshMesher",
    "GmshPrimitiveMesher",
    "MeshFileSource",
    "PrimitiveSource",
    "inventory",
    "parse_cad_source",
    "parse_mesh_source",
    "parse_source",
]
