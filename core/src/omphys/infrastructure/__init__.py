"""Infrastructure layer: concrete adapters for the application ports.

Sub-packages:

- ``plugins``: module discovery through entry points (available);
- ``fenicsx``: ``SolverBackend`` on FEniCSx/PETSc (phase 1);
- ``gmsh``: Gmsh primitives and STEP/IGES/BREP/STL import (phase 1);
- ``freecad``: optional ``GeometrySource`` that reads ``.FCStd`` files (phase 2);
- ``io``: YAML models, XDMF/VTX results and run manifests (phase 1);
- ``material_db``: reading the material library in ``data/materials`` (phase 1).

Heavy dependencies (dolfinx, gmsh, FreeCAD) are imported lazily inside their
adapters, so the core installs and its unit tests run without them.
"""
