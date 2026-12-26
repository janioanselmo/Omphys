"""FreeCAD documents (``.FCStd``) read from the file, and their cells (RF-32, RF-33, ADR 0067).

:mod:`~omphys.infrastructure.freecad.document` reads the objects, their labels, groups and
positions, and the shapes that the document keeps in OpenCASCADE's format. Gmsh imports those
shapes in :mod:`omphys.infrastructure.gmsh.freecad`. FreeCAD itself is only called to change
cells of a Spreadsheet, as a separate program
(:mod:`~omphys.infrastructure.freecad.recompute`).
"""
