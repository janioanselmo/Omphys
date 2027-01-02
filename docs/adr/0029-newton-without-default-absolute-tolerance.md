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
  smaller ones may stay unsolved. The run warns. (Solved since: each physics is measured on its own
  scale, [ADR 0018](0018-coupling.md), note of 2027-01-01. The warning stays for what is left.)

Rejected: an error, because some of those runs are right to a few digits; a tighter tolerance for the
whole, which only moves the limit (1e-12 did not help an electrostatic field in a transient step);
scaling the rows before Newton's method, which changes its line search and so the iterates of every
group.

## Addendum: a solve that made no step fails (2027-01-01)

The addendum on small steps left open whether a solve that PETSc accepts without an iteration should
fail. Decision (Jânio, 2027-01-01): it should, when the field was not computed.

**The cause.** PETSc asks whether the step was below `stol` of the field after a failed line search too.
A search that fails does not store its own norms, so the question is answered with those of the last one
that worked. If that one ended the previous solve by its step, as every solve at a steady state does, the
next solve is accepted wherever it starts. Shown with PETSc 3.25.6 alone, on two equations whose
Jacobian has the wrong sign: a new SNES gives `DIVERGED_LINE_SEARCH`; the same one, after a solve
that ended well, `CONVERGED_SNORM_RELATIVE` with 0 iterations and a step of 1.1 times the field still to
make. It can only happen at the first iteration, since a small step before it would have ended the solve.

**Measured**, on slabs in 1D with a fixed step, backtracking line search (`x` is the field):

| Case | Residual left | Its round-off | Step still to make | What the run did |
| --- | --- | --- | --- | --- |
| dose, 4 cells, 55 s (steps of 5 s) | 2.4e125 | 3e113 | 6e100 `x` | warned, failed at 60 s |
| the same, 48 s (steps of 4 s) | 1.6e77 | 2e65 | 1e52 `x` | warned, failed at 52 s |
| sink `exp((T - 310 K)/0.1 K)`, 6000 s | 1.7e25 | 1e20 | 4e6 `x` | warned, ended "ok" |
| dose, 2 cells, 4 s (steps of 2 s) | 4.4e73 | 3e114 | 9e-4 `x` | nothing said, field of 2 s |
| the same, 6 and 8 s | 1e111, 5e148 | overflows | 1.8e-3 `x` | nothing said, field of 2 s |

In the last two a few rows are so large that their round-off hides the others, which are not solved. One
whole step solves them: the next is below 1e-15 of the field.

**Decision.** For a physics on its own, a solve that PETSc ended by the step, with no iteration and more than
1e-6 of the field (`LOOSE_STEP`, as for flows) still to make,

- has failed, if its residual is above round-off by both measures of the addendum on small steps. It is
  then as any other that fails: an adaptive step is refused and retried smaller, and otherwise the
  continuation is tried; if that fails too, the run stops with the instant and what to do;
- if it is at round-off, or the measures overflow, takes whole steps without a line search, until one is
  below 1e-8 of the field. If they do not settle, the field is accepted as before when its
  residual is at round-off, unless the step is above a tenth of the field (`LOST_STEP`): no digit of it
  is then known.

The same is asked of the run of Newton's method that ends the continuation. In the first case above the
continuation ends there, at round-off with a step of 2e28 times the field, and the run stops at 55 s.
The warning "did not solve the equations" is gone. "Stopped too soon" stays a warning: that field is
right to 1e-7.

Nothing changes for a solve that makes an iteration, or whose step is small, as at a steady state. None of
30 steady states kept for 200 s (sources that cancel, pulses, a field of 1e-12; backward Euler,
Crank-Nicolson and adaptive) got as far as the measures of round-off.

**Left as they are.** Coupled groups judge each row, and flows already refuse a step above 1e-6 after a failed
line search. In a segregated group, the loop accepts a member whose residual is below its round-off, which a
huge Jacobian makes meaningless: with the sink of 0.1 K and a second field, a run ended "ok" at
-2.5e9 K. Whole steps settle there too, on another field as absurd, so this test would not catch it: the
next addendum does.

Rejected: a new SNES, or cleared norms, for each solve, which would also fail the solves at round-off that
pass today; failing below round-off at once, which would stop runs that one whole step solves.

## Addendum: fields that settle far from any solution (2027-01-01)

With the sink `exp((T - 310 K)/0.1 K)`, a side raised to 320 K and elements of degree 2, a segregated group
ended "ok", without a warning, at -2.5e9 K and with a relative residual of 5e6 in its own manifest (ticket
`SEGREGATED_ABSURD_FIELD`).

**The cause.** UFL chooses the quadrature of the Jacobian and that of the residual apart, so the two are
integrated at different points. An element of degree 2 overshoots between its nodes. Where the exponential is
huge at a point of the Jacobian and not at those of the residual, the matrix has entries of 1e30 that no term
of the residual has. Three things then lose their meaning at once:

- each step, `J⁻¹ R`, is tiny, and Newton's method stops by its step, wherever it is;
- the round-off of the terms, `1e-13 ‖ Σⱼ |Jᵢⱼ| |uⱼ| ‖`, is above any residual: 4.5e26 for a residual of 2.5e12;
- so is the change of the residual when the field changes in its last digit (5e18), because what a prescribed
  value is then off by is multiplied by its column of the Jacobian. When only the free values change, it is
  0.004.

The same happens to a physics on its own, which the test of the previous addendum does not catch when the
solve made an iteration, or when whole steps settle.

**Measured** in 1D, with cells of 1 to 5 mm, steps of 500 to 2000 s and backward Euler. The last column is the
residual over its change when the free values change in their last digit:

| Case | Runs | Ended "ok" with an absurd field | Residual over the zero field's | Over its own change |
| --- | --- | --- | --- | --- |
| sink, segregated group, widths 0.05 to 0.3 K | 36 | 7 (-4.6e3 to -3.9e11 K) | 9 to 1e9 | 1e14 to 1e15 |
| sink, one physics, the widths of 0.05 to 0.2 K | 23 | 6 (-2.1e3 to -2.5e9 K) | not measured | not measured |
| sink, monolithic group, widths 0.02 to 0.3 K | 132 | 0: failed, or right | | |
| sink, segregated group, both forms integrated with degree 12 | 6 of the 7 | 0: failed | | |
| exchange of 8e23 W/(m³ K) at 310 K, all three | 16 | 0: right | up to 200 | 0.1 at most |

One more of the 23 runs of one physics ended "ok" between 300 and 320 K without having been solved: the field was
still that of the instant before, with the residual of its start, 5.2e51. It now fails too.

**Decision.** A solution is refused if its residual

- is above that of the zero field (that at the start, where this one is zero or not finite); and
- is above 1e6 times its change when the free values change in their last digit (`NO_ROUND_OFF`).

Of a physics on its own, it is asked of each solve that PETSc ended by the step. The solve has then failed, as in
the previous addendum: an adaptive step is refused and retried smaller, otherwise the continuation is tried, and
if that fails too the run stops. Of a group, segregated or monolithic, it is asked of each field once the
group has converged: the instant has failed, and the message names the physics and says what to do. An
`absolute_tolerance` that the residual meets is respected.

The first condition is a comparison of two numbers that are there already, so that an ordinary solve costs
nothing more. The second costs two evaluations of the residual. It is what lets the strong exchange go on,
whose round-off alone is 200 times the residual of the zero field.

Nothing else changes: not the iterates, nor what was accepted below the residual of the zero field. A group with a
flow, or with a field in a mixed space, measures each residual by the terms of its own rows, and is left as it is.

Rejected: whole steps after the loop, as for one physics, which settle on -4.7e9 K; the round-off without the Jacobian
for every residual, which would change what is accepted today near the limit; a limit for the values of a
field, which the engine cannot know; the quadrature of the residual for the Jacobian, which would remove the cause
but changes the iterates of every nonlinear problem, and may be worth a decision of its own.

## Addendum: the solver after a failed factorisation (2027-01-01)

Some runs with the same sink ended in PETSc's own error (code 101) instead of a message: 5 of 96 monolithic
ones, and steps of an adaptive one that should have been tried again (ticket `PETSC_ERROR_AFTER_MUMPS`).

**The cause.** MUMPS finds a matrix singular (`INFOG(1) = -10`) and the solve fails with a reason, as it
should. For the next matrix PETSc clears its own mark of the failure, and then does not factorise, because MUMPS
still holds its error. It asks MUMPS for a solution all the same, and that is an error (76, from MUMPS' -3),
raised in the middle of `KSPSolve`. The residual vector stays locked and the preconditioner believes that it is
at work, so that the solve after that one stops at either, with 101 or 56.

**Decision.**

- A factor that failed, for whatever reason, is dropped before the next solve. Before, only one that had run
  out of work space was. The error of MUMPS' -3 no longer happens, and a sound matrix after a singular one is solved.
- If MUMPS or LAPACK breaks off a solve in another way, `NewtonSolver` replaces its linear solver, with the
  same options, and the residual vector. The problem, its matrix, its forms and its callbacks stay. This is so for
  a physics on its own, a group of any kind and the continuation.

With only the second, the 4 runs tried (3 of the 5 and an adaptive one) end in clear messages, after 2 to 9
replacements; with the first, there is none.

**Whose contrast it is.** When Newton's method failed in a coupled group, the message also named the regions
that only far weaker surroundings hold (ADR 0089) in every physics of the group. Where the temperature failed, it blamed
the other field, whose matrix was read at a temperature that was no solution. It now looks only at the
physics whose solve failed (ticket `MISLEADING_SURROUNDINGS_HINT`). Those of a monolithic group are solved
in one system, and all of them are looked at.
