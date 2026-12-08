# ADR 0006: Domain-Driven Design with hexagonal architecture

- **Status:** Accepted (author's decision, 2026-12-08)
- **Date:** 2026-12-06

## Context

Scientific code tends to tie the model, the engine and the I/O together, which
makes it hard to test, to extend and to put a GUI on.

## Decision

Four layers with dependencies pointing inwards: `interfaces → infrastructure →
application → domain`. The domain is pure Python and describes physics
declaratively; the application defines ports (`typing.Protocol`) and use cases;
the infrastructure implements the ports; the interfaces wire everything together.
The rules are enforced by import-linter in CI and pre-commit.

## Alternatives considered

- Procedural scripts: fast to start, impossible to grow into a platform.
- MVC: designed for UIs, says nothing about isolating the numerical engine.

## Consequences

The domain and the use cases are unit-tested without the FEM engine. CLI, Python
API, FreeCAD workbench and a future GUI share one core. Weak forms cannot live in
the domain, so each module carries an engine-specific formulation layer.
