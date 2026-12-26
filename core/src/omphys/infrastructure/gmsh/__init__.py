"""Gmsh adapter: implements ``GeometryMesher``.

Primitives (interval, rectangle, box, disk, annulus, cylinder, sphere) with
named sides, shapes combined by union, difference and intersection (ADR 0046), and CAD files (STEP,
IGES, BREP) through OpenCASCADE, with CAD solid names as regions and geometric
selectors for boundaries (RF-02, RF-31; ADR 0003, 0009, 0014), and ready-made
Gmsh meshes (``.msh``) whose physical groups are the regions and boundaries,
and STL surface meshes (closed shells become solids, faceted). FreeCAD documents
are read without FreeCAD (ADR 0067).
"""

from omphys.infrastructure.gmsh.cad import (
    CadEntity,
    CadSource,
    GmshCadMesher,
    inventory,
    parse_cad_source,
)
from omphys.infrastructure.gmsh.csg import CsgSource, GmshCsgMesher, ShapeSource, parse_csg_source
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
from omphys.infrastructure.gmsh.stl import (
    GmshStlMesher,
    StlSource,
    parse_stl_source,
    read_stl,
    stl_inventory,
)

__all__ = [
    "CadEntity",
    "CadSource",
    "CsgSource",
    "GmshCadMesher",
    "GmshCsgMesher",
    "GmshMeshFileReader",
    "GmshMesher",
    "GmshPrimitiveMesher",
    "GmshStlMesher",
    "MeshFileSource",
    "PrimitiveSource",
    "ShapeSource",
    "StlSource",
    "inventory",
    "parse_cad_source",
    "parse_csg_source",
    "parse_mesh_source",
    "parse_source",
    "parse_stl_source",
    "read_stl",
    "stl_inventory",
]
