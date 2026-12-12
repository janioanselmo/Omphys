# ADR 0002: FEniCSx as the FEM engine, behind a port

- **Status:** Accepted (author's decision, 2026-12-08)
- **Date:** 2026-12-06

## Context

Writing a FEM engine is out of scope. We need one with a high-level language for
weak forms, native PETSc and MPI support, and an active community.

## Decision

Use FEniCSx (dolfinx, UFL, basix, FFCx) through a `SolverBackend` port defined in
`omphys.application.ports`. Each module ships its own FEniCSx formulation in
`infrastructure/fenicsx/`.

## Alternatives considered

- MOOSE: strong multiphysics, but C++ only and a heavier contribution path.
- Elmer: mature and close to commercial multiphysics suites in scope, Fortran core and less scriptable.
- Firedrake: excellent, but a smaller user base outside numerical analysis.
- scikit-fem: light and pure Python, but not built for large parallel runs.

## Consequences

Weak forms read close to the math. The engine is installed through conda-forge or
Docker, not pip, so unit tests must not need it and integration tests run in the
official dolfinx image. Changing engine means rewriting the formulations, not the
domain or the models.

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
