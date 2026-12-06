"""Gmsh adapter (phase 1): implements ``GeometrySource`` and ``MeshGenerator``.

Covers geometric primitives and the import of CAD files (STEP, IGES, BREP, STL)
through OpenCASCADE, keeping solid and face names as regions and boundaries
(RF-01, RF-02, RF-31; ADR 0003, 0009).
"""
