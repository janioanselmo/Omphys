"""Geometry context: shape, named regions and boundaries.

Planned for phase 1: ``Geometry``, ``Region``, ``Boundary``, ``MeshSpec`` and
the value objects ``RegionTag``, ``BoundaryTag`` and ``MeshSize``. The domain
does not know where a geometry came from (Gmsh primitives, a CAD file or
FreeCAD): that is the job of the ``GeometrySource`` port (ADR 0009).
"""
