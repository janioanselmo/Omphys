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

## Addendum: nor has any other solver one (2026-12-31)

The two uses that kept the old `1e-10` had the same defect, from 0.1.0 to 1.6.0. They have no
absolute test either now, unless the step gives `absolute_tolerance`, which applies as before.

- **The iterative linear solver** (`ksp_atol`). PETSc measures the preconditioned residual, which is
  about the error in the units of the field: 1e-10 m, V or mol/m³. A steel beam of 10 × 2 mm under
  10 Pa was 30 % off, and below that kept no displacement at all; two species that read each other
  at 1 mol/m³ came out 72 % off, or failed. The solve now stops by `relative_tolerance` alone. It
  always starts from zero, so the tolerance is relative to the load, and a load of zero ends at once.
- **The check of each physics of a coupled group.** In a monolithic group Newton's method stops by
  the norm of all the rows, which one physics may dominate, and a row below 1e-10 then passed
  unsolved, with the direct solver too: 1 nV across a heated body gave 0.13 nV next to the
  electrode for 0.99 nV, and a negative potential inside. In a segregated group no wrong field was found with the direct solver: the change of
  each field is tested too.

A row may still be asked for less than its round-off (`relative_tolerance: 1e-13`), which the floor
used to hide for data of ordinary size. It is now accepted at `1e-13` of the size of the terms it
adds up, `‖ Σⱼ |Jᵢⱼ| |uⱼ| ‖`, which follows the problem's own scale; it is computed only
for a group whose rows are not converged otherwise.

The floor also hid that such a row could not improve. Where the largest row is at round-off (heat in W/m
next to species in mol), no step lowers the norm of the whole, and the line search refused the one that the
others needed: three more runs of Newton's method moved nothing, and the species stayed at 7e-11
for the 1e-11 asked. Those runs, which start from a state already accepted, now take whole steps; one was enough at each instant.

Measured, against the direct solver at a tight tolerance: one relative error at every load from
1e7 to 1e-6 Pa (4e-7) and from 1 to 1e-15 mol/m³ (1e-7), where it grew to 1; no new failure with
`relative_tolerance` from 1e-8 to 1e-15 (conjugate gradients, GMRES, field split); a nonlinear
problem started on its solution stays there. Fields small only next to an absolute level, such as a
warming of 1e-6 K at 300 K, are still bounded by `relative_tolerance` times that level.

## Addendum: a step that is small before the residual is (2026-12-31)

The step test accepts a solve whose residual hardly fell. Ticket `NEWTON_SMALL_STEP_ACCEPTED` asked
whether such a solution is wrong. Each solve was followed by eight more iterations, whole, with the
direct solver, and its residual compared with the round-off of the terms it adds up,
`2.2e-16 ‖ Σⱼ |Jᵢⱼ| |uⱼ| ‖`:

- **At round-off, whatever the fall.** The slab whose sink is `exp(-dose)`, with the dose negative
  between the nodes, stops at 1.4e4 from 2.9e4. Its Jacobian is so large that this is 1e-5 of the
  round-off, and eight more iterations move the field by less than 1e-8.
- **At round-off that the Jacobian does not show.** An exchange with a rate of 8e7 is the
  difference of two large terms, equal at equilibrium: its residual stays at 4e-10 to 6e-9 in all
  eight iterations, 2e4 times the limit below. Changing the field in its last digit changes the
  residual as much as the residual itself (0.7 to 1.2 times).
- **Too early.** A sink that switches within a width of 1e-6 K or less at 310 K (a tanh) stops at
  2.0e2 from 2.1e4, 3e3 to 4e6 times the round-off. One step of Newton's method crosses the switch
  and is below 1e-8 of the field, which is right to 6e-8; the balance is not.
- **Not solved at all.** The first slab with a fixed step of 5 s: at 55 s the residual is 2.4e125,
  the line search fails on a step of 1e100 times the field, and PETSc still gives the reason of a
  small step. No iteration was made, and the field stays at the previous instant. The warning says
  that the results from there on are not to be trusted. Whether such a solve should fail
  instead is open.

A line search that cuts the step does not cause this: PETSc compares the whole step.

**Decision.** A solve ended by its step warns, once in each step of a study, if its residual

- fell by less than `POOR_DECREASE` (1e-4);
- is above `1e-13 ‖ Σⱼ |Jᵢⱼ| |uⱼ| ‖`, the limit that coupled groups already use for their rows; and
- is above 100 times its own change when the field changes in its last digit. That ratio was 2.9 at
  most at round-off (21 solves), and 7.8e3 at least in the solves that were not done.

Nothing else changes: not the iterates, the tolerances or the result. It costs something only for a
residual that hardly fell, as in each time step of a steady state: the diagonal of the matrix
(0.06 % of a 2D solve of 23 000 unknowns), all of it if that is not enough, and two evaluations of
the residual before a warning. With `adaptive`, the warning waits until the time step is accepted.
Coupled groups and flows are left out, because they have tests of their own by row.

Rejected for the solves that are only early: an error, or a refused time step, because the field is
right to 1e-7 and such runs work today; the fall of the residual alone, which would warn at
round-off; one more iteration, which would change results (it may be worth a decision of its own).

## Addendum: equations smaller than the prescribed values (2027-01-01)

The check of each physics of a monolithic group passed equations that were not solved (ticket
`MONOLITHIC_TINY_ROW`). Its scale, the residual at the zero field, has the rows of the prescribed
values in it, `0 - g`, in volts or mol/m³. With 1 V across an insulator of 1e-12 S/m that scale is 1,
and the equations, in amperes, are of 1e-8. Newton's method stopped by the rows of the heat after
one iteration, with 8.9e-9 left in those of the potential: less than 1e-8 of the scale, and as large
as the equations themselves. The potential was 0.7475 V for 0.625 V, and the run said "ok".

It took a second physics with much larger rows, which decide when Newton's method stops, and a
property that depends on it. Measured against the segregated group, in 2D with a cell of 0.5 mm:

| Group, stationary, direct solver | Size of the property | Error of the field |
| --- | --- | --- |
| electrostatics and heat | relative permittivity 10 to 80 | 2.4 % (3.6 % in 3D) |
| species and heat | diffusivity 1e-8 to 1e-10 m²/s | 2.4 % (3.6 % in 3D) |
| electric currents and heat | 1e-9 S/m and below (1e-8 with elements of degree 2) | 0.4 % (1.4 % in 3D) |
| two `pde` | 1e-9 m²/s; 1e-11 m²/s | 0.04 %; 3 % |

A permittivity is always that small. In a transient step with a
fixed step the error was 2e-5 to 4e-2, and up to 5e-8 with `adaptive`, whose steps are short. All releases with
the monolithic strategy have it, from 0.1.0 to 1.6.2. A physics on its own starts from its prescribed
values, so the residual at its start has none of them; the loop of a segregated group and a group with
a flow also test the change of each field. None of these was wrong.

**Decision.** The check stays as it was, and what it accepts is judged once more without the rows of the
prescribed values. For each physics `i`, over its free values,

- `‖Rᵢ‖ ≤ relative_tolerance · ‖Rᵢ − Jᵢᵢ uᵢ‖`: what is left of the equations against what drives them
  (sources, prescribed values through the matrix, the other fields, the last instant), in their own unit;
- or `‖Rᵢ‖` is round-off: `1e-13 ‖ Σⱼ |Jᵢⱼ| |uⱼ| ‖`, or 100 times its change when the fields change in
  their last digit, which sees sources that cancel. A load below that drives nothing, and the first
  check is enough.

If not, Newton's method goes on with whole steps, while that helps, and until no field moves by
more than 1e-8. If the equations do not get there and a field still moves by more than 1e-6, the run
warns, with the physics and what to do, and goes on.

Consequences:

- It costs a residual and two products with the matrix per solve; a Jacobian too after a single
  iteration, or where the last one is not enough; and a further iteration where one is needed.
- A result that had not reached `relative_tolerance` in the equations of one physics may
  change, by about that tolerance.
- With `linear_solver: fieldsplit` the linear systems stop by the residual of all the rows, and the
  smaller ones may stay unsolved. The run warns.

Rejected: an error, because some of those runs are right to a few digits; a tighter tolerance for the
whole, which only moves the limit (1e-12 did not help an electrostatic field in a transient step);
scaling the rows before Newton's method, which changes its line search and so the iterates of every
group.
