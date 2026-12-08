# ADR 0008: Physics-agnostic core with modules as plugins

- **Status:** Accepted (author's decision, 2026-12-08)
- **Date:** 2026-12-06

## Context

The project must cover any STEM field without the core growing without bound,
and research groups must be able to publish modules for their own field.

## Decision

- The core (`omphys`) knows no concrete physics and never imports a module.
- Each module is a separate package that publishes a `ModuleManifest` in the
  `omphys.modules` entry-point group.
- Three kinds, with dependency rules checked by `ModuleRegistry`:
  `PHYSICS` (depends on nothing), `COUPLING` (depends on physics),
  `APPLICATION` (depends on physics or coupling).
- Cross-physics terms live in coupling modules, so physics modules never depend on each other.
- Official modules live in the monorepo until v1.0 and must ship verification
  benchmarks, theory, a tutorial and examples.

## Alternatives considered

- One package with every physics: simple at first, a monolith later.
- Physics hard-coded in the core: blocks external contributions.

## Consequences

`omphys modules` reports installed modules, version compatibility and dependency
problems. Adding a module touches the workspace configuration (see
`docs/how-to/create-a-module.md`). Third-party modules can live in their own repositories.
