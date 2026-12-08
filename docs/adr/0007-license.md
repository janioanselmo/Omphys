# ADR 0007: BSD-3-Clause license

- **Status:** Accepted (author's decision, 2026-12-08, before consulting the university)
- **Date:** 2026-12-06

## Context

The project targets the whole academic community and must be easy to adopt,
extend and cite. It depends on FEniCSx (LGPL-3.0), Gmsh (GPL-2.0-or-later, with
an exception limited to specific third-party libraries) and, optionally,
FreeCAD (LGPL-2.0-or-later).

## Decision

License Omphys's own code under BSD-3-Clause.

## Alternatives considered

- MIT: equivalent in practice; BSD-3 adds the non-endorsement clause common in scientific Python.
- Apache-2.0: explicit patent grant, but not compatible with GPL-2.0-only code.
- LGPL-3.0: matches dolfinx, but discourages some industrial and academic reuse.

## Consequences

- The source code stays permissive. Users install FEniCSx, Gmsh and FreeCAD themselves.
- Any distributed bundle that includes Gmsh (for example the Docker image) is
  covered by the GPL as a whole, and must be distributed with the corresponding source.
- If GPL coupling ever becomes a problem, the Gmsh adapter can be swapped, since
  it sits behind the `GeometrySource` and `MeshGenerator` ports.
- The author accepted the license without consulting the university. If the
  university's technology transfer office later requires a change, record it
  in a new ADR that supersedes this one. This is not legal advice.
