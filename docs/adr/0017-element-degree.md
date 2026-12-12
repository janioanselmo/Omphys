# ADR 0017: The model file chooses the finite-element degree per physics (`discretization`)

- **Status:** Accepted (Jânio, 2026-12-08)
- **Date:** 2026-12-08

## Context

Formulations are instances loaded by entry point (ADR 0013), and until now each
fixed the degree of its fields when it was built: the heat formulation took
`HeatFenicsxFormulation(degree=1)` and the published instance was P1. A model
file could not ask for anything else. P2 was reached only from Python, and the
integration tests replaced the published formulation by monkeypatching
`load_formulation`. Yet the degree is a modelling choice: smooth fields
(conduction, potentials) gain a lot from P2 or P3 on the same mesh (the pipe
example's outer temperature error drops from 5e-5 with P1 to 5e-7 with P2 and
2e-8 with P3, relative), and the lossless VTX output (ADR 0013 note) already
handles higher degrees.

Three questions: where the setting lives in the model, which degrees are
allowed, and how the degree reaches the weak forms without breaking ADR 0013.

## Decision

1. **Per physics, in the model file:** an optional block in each physics setup,

   ```yaml
   physics:
     heat:
       type: heat_transfer
       discretization: {degree: 2}   # Lagrange P2; omitted: P1
   ```

   still `schema_version: 1` (the field is optional, so every existing model is
   unchanged and means P1). Commercial multiphysics suites expose the same
   per-physics setting. The Lagrange (continuous) family is implied; a `family`
   key, with that default, can be added when a physics needs another one.

2. **Domain:** a value object `Discretization(degree: int = 1)` (whole number,
   at least 1) on `PhysicsSetup`. The `PhysicsInterface` lists the degrees the
   physics offers, `degrees: tuple[int, ...] = (1,)`, and the setup is checked
   against it. Only P1 by default: a module adds a degree once its formulation
   builds its spaces with the model's degree **and** its verification (MMS,
   CLAUDE.md rule 6) covers that degree. Heat offers `(1, 2, 3)`, each verified
   by MMS from model files (L2 rates 2.14, 3.16, 4.14).

3. **Validation:** a degree the physics does not offer, a degree below 1 or a
   value that is not a whole number (`2.5`, `"2"`, `true`) is a problem located
   at `physics.<label>.discretization.degree`, with its line, like every other
   problem (ADR 0004). The message lists the degrees offered.

4. **Infrastructure:** `FenicsxContext.degree` gives the chosen degree, and a
   formulation builds the spaces of its fields with it. Formulations are still
   instances published by entry point (ADR 0013); the degree comes through the
   context, not through constructing the formulation differently. (The heat
   formulation keeps an optional fixed degree in its constructor for scripts
   and tests that build forms by hand; the published instance has none.)

5. **Run manifest:** `physics.<label>` records the physics type and its
   `discretization` (`{"degree": 2}`); `omphys run` prints the element type of
   a physics that is not P1.

## Alternatives considered

- **One global setting (`mesh.element_degree` or in the study's `solver`):**
  simpler to write, but the degree belongs to the fields of a physics, not to
  the mesh (the geometry order is `mesh.geometric_order`, a different thing) or
  to the linear solver. In coupled models (phase 2) physics have different
  needs: a P2 displacement with a P1 temperature, or Taylor-Hood P2/P1 for
  flow. A per-physics setting covers these; a global default could be added
  later on top if models with many physics ask for it.
- **Per field variable (`discretization: {temperature: 2}`):** the most
  general, needed by mixed formulations (Taylor-Hood velocity P2, pressure P1).
  But a mixed pair is not free: only some combinations are stable, so it is
  the physics, not the user, that should tie the degrees of its fields
  together. One degree per physics, which a mixed physics maps to its pair
  (velocity degree p, pressure p - 1), keeps the file simple and the choice
  safe; a per-field form can be added to the same block if a physics needs it.
- **Default degrees offered `(1, 2, 3)` for every physics:** convenient, but a
  module written before this ADR, or one that builds a P1 space without reading
  the context, would then silently solve P1 while the model asked for P2. The
  default `(1,)` makes the module opt in, and only for verified degrees.
- **A global cap on the degree in the domain (say 4):** arbitrary; the physics
  knows what it has verified, so its list is the cap.
- **Keep the degree in the formulation's constructor and publish one instance
  per degree:** multiplies entry points and breaks ADR 0012/0013's rule that an
  entry point is named after its physics.

## Consequences

- Every existing model is unchanged (P1). A model gains `discretization:
  {degree: 2}` or `3` for heat.
- `PhysicsInterface.degrees` and `FenicsxContext.degree` become part of the
  module author's contract. A formulation that declares more than P1 must build
  its spaces with `context.degree`; the backend does not second-guess it.
- The P2 integration tests set the degree in their model files instead of
  monkeypatching the backend, and the new tests drive P1, P2 and P3 from model
  files through `omphys run`, serially and with `mpirun -n 2`.
- Higher degrees cost more: P2 has about four times the unknowns of P1 in 2D
  (eight in 3D), P3 about nine (27). XDMF keeps showing the field at the mesh
  nodes; the `.bp` file has it at its own degree (ADR 0013 note).
- Curved (high-order) geometry is a separate setting, `mesh.geometric_order`,
  still limited to 1 by the meshers.
- `examples/thermal/pipe_insulation` uses P2 to show the setting.

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
