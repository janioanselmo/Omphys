# ADR 0009: Geometry sources and FreeCAD integration

- **Status:** Accepted (author's decision, 2026-12-08)
- **Date:** 2026-12-06

## Context

Users build geometry in many ways: simple primitives, CAD files from any
program, or parametric models in FreeCAD. Building our own CAD or GUI is out of scope.

## Decision

Define a `GeometrySource` port with three adapters:

1. **Gmsh primitives** (phase 1).
2. **CAD files**: STEP, IGES, BREP and STL through OpenCASCADE in Gmsh,
   preserving solid and face names as regions and boundaries, with a mapping report (phases 1–2).
3. **FreeCAD** (optional): read `.FCStd` with labels and groups (phase 2), use
   Spreadsheet parameters for geometric sweeps (phase 3), and a FreeCAD workbench
   that selects faces, assigns materials and conditions, exports the YAML and runs it (phase 4).

**Amended by ADR 0021 (Jânio, 2026-12-08):** the first FreeCAD GUI is a solver inside the FEM
workbench (phase 2, heat first); the own workbench of item 3 comes later and only if users
miss something; the `.FCStd` reader drops to low priority.

**Amended by ADR 0066 (Jânio, 2026-12-24):** the interface builds geometry from shapes, booleans,
transformations and profiles. A sketcher with constraints, assemblies and free surfaces stay out of
scope.

## Alternatives considered

- Gmsh only: loses parametric CAD and a ready-made GUI.
- Our own CAD or GUI from the start: large effort, outside the project's purpose.

## Consequences

- The domain does not know where a geometry came from.
- FreeCAD is free (LGPL), scriptable in Python and familiar in academia; the
  workbench becomes the first graphical interface without us building one.
- FreeCAD is heavy and not pip-installable, so it stays optional and is imported
  only inside its adapter.
- Name preservation is the hard part: STEP export often drops names, and face
  identity can change when the model changes (FreeCAD 1.0 reduced, but did not
  remove, this "topological naming" problem). RF-31 makes the mapping report mandatory.
