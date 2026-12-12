# ADR 0027: Four extension points of the physics interface (settings blocks, rules, conditions beside an essential one, unsolved conditions) are recorded; physics-level parameters are proposed

- **Status:** Accepted (Jânio, 2026-12-09) for the four mechanisms (section 1);
  physics-level parameters (section 2) accepted on 2026-12-10 through ADR 0032, answer 2
- **Date:** 2026-12-09

## Context

PR 3 of the surface-to-surface radiation (ADR 0022, PR #78, merged on
2026-12-09) needed the core to accept things a physics declares and the core
does not understand: a block of numerical settings, checks that span several
conditions, a condition that may sit on a boundary with a fixed temperature,
and a condition that `omphys validate` checks before `omphys run` can solve
it. Four small, physics-agnostic mechanisms were added to
`omphys.domain.physics` and described only in a note of ADR 0022 ("Note
(2026-12-09): PR 3 implemented"). They change what every physics module may
declare, so rule 8 of `CLAUDE.md` (structural change, new ADR) asks for a
record of their own (question 1 of `ADR_0022_PR3_QUESTIONS`).

The species module (PR #83) met a neighbouring gap. The velocity of the
advection and the rate of the first-order reaction belong to the physics (one
flow, one kinetics), but the core has no parameter at physics level, so they
are written as **sources per region** (`advection`, `reaction`), repeated in
every region where they apply (question 2 of `SPECIES_PR83_QUESTIONS`).

## Decision

### 1. The four mechanisms, as built (Accepted, Jânio, 2026-12-09)

No code changes; this section records what PR #78 added.

1. **`DiscretizationSection`** (`domain/physics/discretization.py`): a physics
   declares, in `PhysicsInterface.discretization_sections`, named blocks it
   accepts under `discretization` (`surface_to_surface`), each with a `read`
   function that builds an object opaque to the core and raises a
   `SettingsError` with the key inside the block. `Discretization.sections`
   holds the objects read; the JSON Schema accepts any object besides
   `degree`, since the keys depend on the physics.
2. **`PhysicsInterface.rules`** (`domain/physics/interface.py`): functions of
   the setup and the model's space (`SetupRule`) that return `Finding` items
   (error, warning or note, each with a path under the setup). The model
   raises the errors at their fields; the validation report carries the
   warnings and the notes (for radiation: each enclosure, its surfaces and
   whether it is closed). This is the place for checks that span several
   conditions of one physics.
3. **`BoundaryConditionType.with_essential`** (`domain/physics/conditions.py`):
   a type may share a boundary with an essential (Dirichlet) condition, which
   the generic rule otherwise refuses. Only non-essential types may set it.
   Used by `surface_to_surface`: a surface at a fixed temperature still
   radiates to the surfaces it sees.
4. **`BoundaryConditionType.unsolved`**: a reason text. `omphys validate`
   checks a condition of such a type; `omphys run` refuses the model before
   meshing with that text. It lets the schema and the validation of a
   condition be merged before its solver; no type uses it on 2026-12-09 (ADR
   0022 PR 4 removed it from `surface_to_surface`).

The decisions inside ADR 0022 PR 3 that rest on these mechanisms are answered
in ADR 0022 ("Note (2026-12-09): answers to the PR 3 questions").

### 2. Physics-level parameters (accepted 2026-12-10, ADR 0032 answer 2)

Add to `PhysicsInterface` a tuple of `ParameterSpec` for parameters that
belong to the physics as a whole, written once under the physics in the model
file and read by the formulation like a source parameter (constants,
expressions or tables, ADR 0015; units checked, ADR 0005):

```yaml
physics:
  species:
    type: species_transport
    parameters:
      velocity_x: 0.01 m/s
      rate_constant: 2e-3 1/s
```

A per-region source would stay available to override the value in some
regions, as per-domain features of commercial multiphysics suites do. The species velocity and reaction
rate would move there (keeping the sources as the per-region form, or as a
deprecated alias), and ADR 0026's `pde` physics would use the same block for
its coefficients (`by_region` remaining the override). To be designed in its
own PR, with the schema, the conversion, the validation rules (unknown names,
units) and the migration of the species examples; no date fixed.

## Alternatives considered

- **Leave the mechanisms recorded only in the ADR 0022 note.** Rejected: a
  module author looking for what a physics may declare would not look in a
  radiation ADR.
- **One mechanism per ADR.** Rejected: each is small and they come from the
  same PR; one record is easier to find.
- **Physics-level parameters as a special region `all`** in the sources.
  Rejected for the proposal: it keeps the per-region shape for something that
  is not per region, and the validation would still have to forbid other
  regions.

## Consequences

- A module author finds the four mechanisms in
  `docs/how-to/create-a-module.md` (a short list pointing here) and in the
  docstrings of `omphys.domain.physics`; this ADR is the decision behind them.
- Physics-level parameters, if accepted, change the model file schema
  (`schema_version` stays 1 if the key is optional) and the species module;
  until then the species velocity and rate stay sources per region.

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
