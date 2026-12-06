"""Optional FreeCAD adapter (phase 2): implements ``GeometrySource``.

Reads ``.FCStd`` files with their labels and groups (RF-32) and, later, the
FreeCAD Spreadsheet parameters for geometric sweeps (RF-33). FreeCAD is a heavy
dependency installed through conda or its own installer, so it is imported only
inside this adapter and never required by the rest of the core (ADR 0009).
"""
