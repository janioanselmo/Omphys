# ADR 0035: A setup may name its own field, where the physics allows it, so a model holds several species

- **Status:** Accepted (pre-approved until the first version, Jânio, 2026-12-09)
- **Date:** 2026-12-09

## Context

Ticket `SPECIES_MULTIPLE`: several diluted species in one model, coupled by
reactions (A → B at the rate k c_A consumes A and produces B). A model can
already hold several setups of one physics under different labels
(`PhysicsSetup`), and ADR 0018 already couples physics through fields: an
expression of one physics may read the field of another, the core orders the
solves by those reads and iterates groups that read each other, segregated or
monolithic. What is missing is a *name*: every `species_transport` setup solves
a field called `concentration`, so a production `k * concentration` in B cannot
say which species it reads, and ADR 0018 (rule 4) reports it as ambiguous
("qualified names may come later"). The user-written PDE (ADR 0026) does not
have the problem, because its `equation` block names the field.

The forces:

- The core knows no physics (CLAUDE.md rule 2); the fix must be generic.
- A formulation must know its own field's name: the species formulation passes
  `{concentration: c}` to its expressions and tables (`D(c)`, Arrhenius) and
  returns the name in `LinearForms`. A physics whose formulation hard-codes its
  name would break silently if a model renamed it.
- PR #153 (ADR 0034, physics options) touches the same files (`PhysicsDoc`,
  `PhysicsInterface`, `PhysicsSetup`); the change should stay small.

## Decision

1. **`field:` on a physics setup.** The model file gains an optional key
   `physics.<label>.field`: the name of the field this setup solves. The
   conversion replaces the interface of that setup by a copy whose one field
   variable has that name (same unit, conditions, sources, degrees, rules);
   everything downstream (scopes, `other_fields`, initial values, the solve
   plan, outputs, probes, the manifest) already reads the field's name from
   `setup.interface`, so nothing else changes.
2. **Opt-in per physics.** `PhysicsInterface.renamable_field` (default `False`)
   says that its formulation takes the name from the setup; only a physics with
   one field may set it. `with_field(name)` builds the renamed interface and
   refuses a physics that does not allow it and names that are not valid
   expression variables or that mean something else in expressions
   (coordinates, `t`, `time`, `pi`, `diff`, function names), located at the
   `field` key. A configurable physics (`pde`) refuses `field:` (it names its
   field in `equation`).
3. **Species first.** `species_transport` sets `renamable_field`; its
   formulation reads its field's name from the setup. Its `species_source`
   `production_rate` may now read fields (`varies_in` adds `FIELD`): other
   species (the reactions), or its own concentration, which then goes to the
   nonlinear terms (Newton's method). A reaction is written on both species
   (consumption on A, production `k * c_a` on B); no coupling module.

## Alternatives considered

- **Qualified names in expressions (`a.concentration`).** No change to the
  setups, but the expression language, its parser, the dependence analysis and
  every place that maps field names to functions would learn a second form of
  name; outputs and probes would still show two fields called `concentration`.
- **A coupling `reaction` in `omphys-multiphysics`** (roles A and B, rate
  constant), adding `k c_A` to B. It still needs to tell the two species apart
  (roles bind physics, but the coupling's reads are by field name), and a
  coupling per reaction scheme (A → B, A + B → C, reversible, Michaelis-Menten)
  is less general than an expression. It may come later as a convenience.
- **One physics with n species on a mixed element** (as in commercial
  multiphysics suites, with a list of species). Needs a contract with several fields
  per physics (ADR 0026, N3) and a vector of concentrations; much larger. The
  ADR 0018 monolithic strategy already solves n single-field species together
  with the full Jacobian when the coupling is strong.
- **Renaming for every physics.** Two heat setups (a solid and a separate
  fluid) would also benefit, but each formulation must first take its name from
  the setup and be verified with it; `renamable_field` lets each module opt in
  when it does.

## Consequences

- A model holds any number of species, each with its own field, outputs
  (`<step>_<label>.xdmf`, probes columns named after the field) and conditions,
  coupled by expressions in `production_rate`; validation reports a reaction
  that reads a species no setup solves, or one solved by two setups.
- Verified (`modules/species/tests/integration/test_species_multiple.py`,
  serial and `mpirun -n 2`): MMS of a reversible pair (coupled group), the
  steady consecutive reaction in a slab and the batch A → B → with
  Crank-Nicolson (order 2 in B), plus the example
  `examples/species/consecutive_reactions`.
- Other physics may opt in later (heat, electric) once their formulations take
  the name from the setup. Mass-action kinetics with several reactants
  (`k c_A c_B`) can be written as expressions (not verified yet); a reaction catalogue (stoichiometry
  written once) would be a convenience on top.
- The material's `diffusivity` is shared by the species of a region; a species
  with another diffusivity gives a `diffusion` source. Per-species material
  properties would need named properties (later, if asked).

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
