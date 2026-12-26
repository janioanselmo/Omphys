"""FreeCAD documents (``.FCStd``) read from the file, without FreeCAD (RF-32, ADR 0067).

:mod:`~omphys.infrastructure.freecad.document` reads the objects, their labels, groups and
positions, and the shapes that the document keeps in OpenCASCADE's format. Gmsh imports those
shapes in :mod:`omphys.infrastructure.gmsh.freecad`.
"""
