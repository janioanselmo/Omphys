# ADR 0003: Gmsh for geometry primitives, CAD import and meshing

- **Status:** Accepted (author's decision, 2026-12-08)
- **Date:** 2026-12-06

## Context

Simulations need named regions and boundaries, CAD import and robust meshing.

## Decision

Use the Gmsh Python API: OpenCASCADE geometry, physical groups as region and
boundary tags, and direct conversion to dolfinx meshes.

## Alternatives considered

- Netgen: good meshes, less common in the FEniCSx workflow.
- pygalmesh/CGAL: strong for implicit geometry, weaker for CAD import.

## Consequences

One tool covers primitives, STEP/IGES/BREP/STL import and meshing. Gmsh is
GPL-2.0-or-later: it is imported only inside the infrastructure adapter, and its
license affects distributed bundles (see ADR 0007).
