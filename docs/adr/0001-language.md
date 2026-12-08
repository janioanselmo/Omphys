# ADR 0001: Python as the project language

- **Status:** Accepted (author's decision, 2026-12-08)
- **Date:** 2026-12-06

## Context

The users are researchers from many STEM fields, most of whom script in Python.
The heavy numerical work (assembly, linear algebra, MPI) already runs in C++ and
C inside FEniCSx and PETSc.

## Decision

Write omphys in Python ≥ 3.11. Add C++ only when a measured bottleneck requires it.

> Amended by ADR 0016 (2026-12-08): the minimum is now Python 3.12, and it follows that
> ADR's support policy.

## Alternatives considered

- C++ only (as MOOSE): faster to run, much slower to contribute to for researchers.
- Julia: good performance and syntax, smaller FEM and scientific ecosystem.

## Consequences

Low entry barrier and access to the scientific Python ecosystem. Performance-critical
loops must stay inside the engine (UFL/FFCx-generated kernels, PETSc), never in Python.
