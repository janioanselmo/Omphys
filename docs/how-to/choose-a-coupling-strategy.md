# Choose a coupling strategy

Physics that read each other's fields (Joule heating with a conductivity that
depends on temperature, for example) form a **coupled group**, solved by one of
two strategies (ADR 0018; theory in
[Coupled physics: Joule heating and thermal stress](../theory/multiphysics.md)).

## See whether a step has a coupled group

```console
$ omphys validate model.yaml
study steady, step 1: solves electric + heat; coupled: electric + heat, segregated (tolerance 1e-06, at most 30 iterations, relaxation 1)
```

"electric, then heat" (a one-way chain, constant σ) has no coupled group: each
physics is solved once and the strategy does not matter.

## Start with the default, `segregated`

Each physics is solved in turn, the others held, until they agree. It reuses
each physics' own solver and keeps the linear systems small. `omphys run` prints
how many iterations it took:

```text
coupling (steady, step 1): electric + heat; segregated (tolerance 1e-08, at most 30 iterations, relaxation 1): 10 iteration(s) in 1 solve(s), at most 10 per solve; ...
```

## Switch to `monolithic` when the fixed point struggles

Signs: many iterations per solve, the run stops with *the segregated loop did
not converge*, or it only converges with `relaxation` below 1. First try an
acceleration of the fixed point, which keeps each physics' own solver:

```yaml
      - type: stationary
        coupling: {tolerance: 1e-8, acceleration: anderson}   # or aitken
```

On a strongly coupled Joule bar that plain sweeps do not converge in 200
iterations, Aitken takes 21 and Anderson 25 (`relaxation: 0.5` takes 39). If it
still struggles, solve the group with one Newton's method on all its fields:

```yaml
studies:
  steady:
    coupling_strategy: monolithic        # for every step of the study
    steps:
      - type: stationary
        solver: {relative_tolerance: 1e-10}   # Newton's tolerance; coupling: is not used
```

or for one step only:

```yaml
      - type: transient
        span: {end: 600 s, step: 5 s}
        coupling_strategy: monolithic
```

Newton's method converges quadratically: a handful of iterations per solve,
also where the fixed point fails (a conductivity that rises steeply with
temperature). `omphys run` then prints Newton's iterations:

```text
coupling (steady, step 1): electric + heat; monolithic (tolerance 1e-10, at most 25 iterations): 5 iteration(s) in 1 solve(s), at most 5 per solve; ...
```

## Precondition the monolithic system by blocks (`fieldsplit`)

The monolithic system is factorised by the direct solver (MUMPS) by default.
`linear_solver: fieldsplit` solves it by flexible GMRES with one preconditioner
block per physics (PETSc's `PCFIELDSPLIT`), and `linear_solver: iterative` does
the same with the default blocks:

```yaml
studies:
  steady:
    coupling_strategy: monolithic
    steps:
      - type: stationary
        solver:
          linear_solver: fieldsplit
          relative_tolerance: 1e-10
          fieldsplit: {type: multiplicative}   # or additive, schur
```

- `multiplicative` (the default) is a block Gauss-Seidel in the group's solve
  order: each physics' block with the latest values of the earlier ones.
- `additive` is a block Jacobi: cheaper per iteration, more iterations when
  the coupling is strong.
- `schur` (groups of two physics) factorises the block system with the Schur
  complement of the second physics.

Each block gets one algebraic multigrid cycle: BoomerAMG for a scalar field
(temperature, potential, concentration), GAMG with the rigid-body modes for a
vector field (displacement). Change it per physics with `blocks`, e.g.
`fieldsplit: {blocks: {solid: lu}}` (`amg`, `hypre`, `gamg` or `lu`).

It needs a coupled group solved `monolithic`: a one-way chain (thermal
expansion alone, heat then solid; Joule heating with a constant σ) has no
block system, and `omphys validate` refuses `fieldsplit` there, as it does in
a `segregated` step.

The equations of each physics are measured on their own scale: GMRES stops when
the residual of every one is small next to what drives it, so an electric field
in an insulator, whose currents are 1e-12 of the heat, is solved as closely as
the temperature.

`omphys run` prints the linear iterations; the manifest records them under
`coupling[].linear_solver`:

```text
coupling (steady, step 1): electric + heat; monolithic (...): 3 iteration(s) in 1 solve(s), ...; linear solver fieldsplit multiplicative: 25 iteration(s), 8.33 per Newton iteration
```

Measured (10/12/2026, `mpirun -n 2` on WSL2, solve time from the manifest,
`relative_tolerance: 1e-10`; in parentheses the linear iterations per Newton
iteration). The column "one multigrid" is GMRES with a single GAMG over the
whole block matrix, which does not know that the rows are different physics;
`iterative` was that until 1.7. A copper wire in 3D (the `joule_wire` example on a Gmsh cylinder,
1 cm long, σ(T), P2, 3 Newton iterations):

| Mesh | Unknowns | Direct | One multigrid (until 1.7) | Multiplicative | Additive | Schur |
|---|---|---|---|---|---|---|
| 0.4 mm | 8 880 | 1.8 s | 222 s (1271; 46 Newton) | 1.3 s (8.3) | 1.4 s (8.3) | 3.1 s (8.3) |
| 0.25 mm | 31 566 | 5.3 s | over 900 s | 6.2 s (8.7) | 6.4 s (8.7) | 13.5 s (8.7) |
| 0.16 mm | 110 232 | 36.6 s | not run | 17.2 s (9.3) | 14.0 s (9.3) | 38.0 s (9.0) |

The strongly coupled Kohlrausch bar in 3D (319 K rise, 10 Newton iterations):

| Mesh | Unknowns | Direct | One multigrid (until 1.7) | Multiplicative | Additive | Schur |
|---|---|---|---|---|---|---|
| 5 mm | 1 996 | 1.2 s | 2.0 s (103) | 1.2 s (12.2) | 1.2 s (16.5) | 2.0 s (10.9) |
| 2.5 mm | 13 354 | 4.0 s | over 300 s | 7.5 s (12.8) | 6.3 s (16.4) | 9.9 s (10.5) |
| 1.67 mm | 36 622 | 15.5 s | not run | 13.1 s (13.3) | 14.3 s (16.7) | 22.6 s (11.0) |

Every field split gives the direct solver's answer (temperatures within
1.3e-7 K over a 14 K rise, 1e-9 K over 319 K) and its iterations barely grow
with the mesh. **On small models the direct solver is as fast or faster**:
the field split pays off from some 10⁵ unknowns (2 to 2.6 times faster at
110 232) and needs far less memory. `schur` takes the fewest iterations but is
the slowest (it forms its approximate Schur complement); `multiplicative` is
the safe choice when the coupling is strong.

## What to watch

- **Memory.** The monolithic system holds every field of the group in one
  matrix, factorised by the direct solver; on a large 3D model that needs more
  memory than the segregated systems. A field-split preconditioner (below)
  avoids the factorisation.
- **Tolerance.** Monolithic follows the step's `solver:` settings, relative to
  the problem's data (temperatures near 300 K converge to about 3e-6 K with the
  default 1e-8); lower `relative_tolerance` for tighter answers. The settings in
  `coupling:` apply only to `segregated`: left in a step solved by `monolithic`
  (after switching a study, say), they make `omphys validate` and `omphys run`
  print a warning at their line, and the model still runs:

  ```text
    warning: model.yaml:31: studies.steady.steps[0].coupling: coupling settings (tolerance, relaxation) are those of the segregated loop; the monolithic strategy (set by the study) ignores them: its Newton's method follows the step's solver settings
  ```

  Move those values to the step's `solver:` (`relative_tolerance`,
  `max_iterations`), or delete them.
- **Periodic conditions.** A physics with a [periodic
  condition](../reference/model-physics.md#periodic-conditions) is solved in a `segregated`
  group, with any relaxation or acceleration; `omphys validate` refuses it in a
  `monolithic` one.
- **Same answer.** Both strategies converge to the same discrete solution;
  running both on a coarse mesh is a quick check of a new coupled model.
- **Adaptive steps.** Both strategies take `adaptive:`; a solid with inertia in the
  group is measured by the Zienkiewicz–Xie estimate (ADR 0028). Give
  `absolute_tolerance` in metres when the displacement starts at rest: it bounds the
  displacement only.
