# ADR 0029: Newton's method has no absolute tolerance by default; it stops by scale-free tests

- **Status:** Accepted (pre-approved until the first version: Jânio, 2026-12-09)
- **Date:** 2026-12-09

## Context

Newton's method (PETSc SNES, `NewtonSolver`) stopped when
`||F|| <= max(atol, rtol_eff ||F(u_0)||)`, with `atol = 1e-10` by default and
`rtol_eff` relative to the smaller of the starting and zero-field residuals
(ticket `NEWTON_FALSE_CONVERGENCE`). `atol` is in the residual's units, which
carry the physics' data: 1e-10 is round-off for a heat residual of order 1e3 W
and loose for small data. A 1 cm species slab with `D = 1e-9 m^2/s`, fed at
0.05 mol/m^3 and consuming of order `5e-5 mol/(m^3 s)`, starts with a residual
between 1e-11 and 1e-9 mol/s: SNES accepted the initial value without an
iteration (Michaelis-Menten, `K = 79 mol/m^3`: `c(L) = 0.05` for `0.048459`),
or stopped after one (`K = 1 mol/m^3`: 0.009809 for 0.010766, 9 %), silently
(ticket `NEWTON_ABSOLUTE_TOLERANCE`).

## Decision

`SolverSettings.absolute_tolerance` defaults to `None`: Newton's absolute test
is then off (SNES `atol = 1e-300`, which only an exactly zero residual meets)
and Newton stops by the relative residual (unchanged) or by its step,
`||du|| < 1e-8 ||u||` (SNES `stol`, now set explicitly), both independent of
the data's units and size. A value given by the user applies as before; if
SNES stops by it after iterating while the residual fell by less than 1e-4, a
`RuntimeWarning` says it is loose. Where a number is still needed (the
iterative linear solver's `ksp_atol`, the per-physics row checks of coupled
groups) `SolverSettings.absolute_floor` gives the old `1e-10`.

## Alternatives considered

- An absolute tolerance relative to `||F(0)||`: the Dirichlet rows of `F(0)`
  are `-g`, in the field's units, and dominate it (0.05 against interior rows
  of order 1e-6 in the slab), so the test would follow the Dirichlet values'
  units, not the physics.
- Relative to `||F(u_0)||`: that is the relative test again; at a start on the
  solution (a transient at steady state) it is round-off and never met.
- Keep `1e-10` and only warn: the default would stay wrong for small data;
  the warning is kept for explicit values.

## Consequences

- Results with small residuals are now converged; the regression test
  `modules/species/tests/integration/test_species_newton_tolerance.py` checks
  the slab to 1e-6 (measured: 4e-14 first order, 3e-10 Michaelis-Menten).
- A start already on the solution, accepted before with no iteration when its
  residual was below 1e-10, now takes one iteration (the step test ends it).
- A solve that relied on the absolute test to stop at round-off must reach it
  by the relative or the step test; one whose steps stay above 1e-8 of the
  solution at round-off (condition number above about 1e8) needs an explicit
  `absolute_tolerance`.
