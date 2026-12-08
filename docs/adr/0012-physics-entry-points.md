# ADR 0012: Modules publish physics interfaces through the `omphys.physics` entry points

- **Status:** Accepted (author's request to proceed, 2026-12-08)
- **Date:** 2026-12-08

## Context

A model file names a physics by type (`type: heat_transfer`). To validate and
build the model, the core needs that physics' `PhysicsInterface` (fields,
boundary condition and source types, required material properties), but the
core must never import a module (ADR 0008). The `ModuleManifest` lists only the
names of the physics a module offers.

## Decision

Each physics interface is published in its own entry-point group:

```toml
[project.entry-points."omphys.physics"]
heat_transfer = "omphys_heat.domain.heat_transfer:HEAT_TRANSFER"
```

The entry-point name must equal the interface's `name`. The application layer
reads interfaces through a `PhysicsCatalog` port; the infrastructure adapter
loads the entry points lazily and reports broken or mismatched ones.

## Alternatives considered

- **Put the interfaces inside `ModuleManifest`:** one entry point per module,
  but loading the manifest (to list modules) would import every physics
  definition, and the manifest would grow from metadata into behaviour.
- **A registry function each module calls at import:** implicit, depends on
  import order, and hard to test.

## Consequences

- A module now publishes two kinds of entry points: its manifest
  (`omphys.modules`) and one entry per physics (`omphys.physics`).
- `omphys modules` can later cross-check that every name in
  `ModuleManifest.physics` has a matching `omphys.physics` entry.
- Coupling interfaces will follow the same pattern (`omphys.couplings`) in phase 2.
