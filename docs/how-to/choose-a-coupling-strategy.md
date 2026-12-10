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

## What to watch

- **Memory.** The monolithic system holds every field of the group in one
  matrix, factorised by the direct solver; on a large 3D model that needs more
  memory than the segregated systems. Iterative solvers with field-split
  preconditioners are not offered for it yet.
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
- **Same answer.** Both strategies converge to the same discrete solution;
  running both on a coarse mesh is a quick check of a new coupled model.
- **Adaptive steps.** Both strategies take `adaptive:`; a solid with inertia in the
  group is measured by the Zienkiewicz–Xie estimate (ADR 0028). Give
  `absolute_tolerance` in metres when the displacement starts at rest: it bounds the
  displacement only.
