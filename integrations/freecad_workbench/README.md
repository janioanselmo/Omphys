# FreeCAD workbench (planned, phase 4)

A FreeCAD add-on that becomes omphys's first graphical interface (ADR 0009, RF-34):

1. select solids and faces in the 3D view and name them as regions and boundaries;
2. assign materials from the omphys library;
3. choose physics and boundary conditions from the installed modules (`omphys modules`);
4. export the YAML model and run it, showing progress and results.

It talks to omphys only through the public Python API (`omphys.interfaces.api`),
never through internal modules. Before the workbench, phase 2 delivers a
`GeometrySource` adapter that reads `.FCStd` files directly
(`core/src/omphys/infrastructure/freecad/`).
