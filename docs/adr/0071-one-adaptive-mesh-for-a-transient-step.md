# ADR 0071: One adaptive mesh for a transient step

- **Status:** Accepted (Jânio, 2026-12-27)
- **Date:** 2026-12-27

## Context

`mesh.adaptive` (ADR 0062) refines the mesh of a stationary solution where its estimated error
is. A transient step was refused, for two reasons:

- The estimate solves small problems with the derivative of the equation, and measures the
  solution with the same form. In a time step that form has the mass divided by $\Delta t$. As
  $\Delta t$ gets shorter the mass takes over: on one mesh, with steps from 0.1 s to 1e-4 s, the
  relative estimate fell from 0.48 to 0.0015 while the true error stayed, and the estimate went
  from 0.83 to 0.44 of the error. A target could be reached by shortening the time step.
- A mesh that changes along the time needs the fields carried from one mesh to the next.

## Decision

One mesh serves the whole transient step. The step is solved on it from start to end, the error
of the mesh is estimated after every time step and summed over the time, the cells with most of
it are split, and the step is solved again from its start, until the target of ADR 0062 or one of
its limits.

### The estimate

With $R^n(w)$ the residual of the time step that was solved, $(u^n - u^{n-1})/\Delta t$ and the
two levels of Crank-Nicolson in it, and $a$ the derivative of the equation **without its time
derivative**, the problem of each edge, face and cell $S$ (ADR 0062) is
$a(e_S^n, w) = -R^n(w)$, and

$$
\eta^2 = \sum_n \Delta t_n \sum_S a(e_S^n, e_S^n), \qquad
\eta_\mathrm{rel}^2 = \frac{\eta^2}{\sum_n \Delta t_n\, a(u^n - \bar u^n, u^n - \bar u^n)} .
$$

The solution $u^n$ is also that of a stationary problem whose source has the time derivative in
it, and $\eta$ is the estimate of ADR 0062 for that problem. The mass is only in the residual,
so the norm does not depend on the step.

The difference of two nearly equal fields divided by a very short step is mostly round-off. What
it can add to the estimate is computed once on each mesh, from the mass, and an estimate below
that is zero; without it, a uniform field with a step of 1 microsecond was refined to the limit.

### What the target means

The target is the error of the mesh, **not** that of the time steps, which nothing here
estimates. The validation, the end of the run and the manifest (`time_error: not estimated`) say
so.

### What is taken and what is refused

A physics takes a transient step only after a check against an exact solution, as in ADR 0062:
its interface says `adaptive_transient=True`. For now `heat_transfer`, alone, with backward Euler
and Crank-Nicolson, and with fixed or adaptive steps. When the model is validated, these are
refused, each with its reason: several physics in the transient step, other physics, inertia,
events, more than one study step, eigenvalue and buckling steps, and what ADR 0062 refuses
(co-simulation, state variables, periodic conditions, contacts, radiation between surfaces).

`bdf2` is refused by the model for a heat physics alone (ADR 0033), so it is not covered here.

## Measurements

`benchmarks/verification/adaptive_mesh/run_transient.py`, 2026-12-27.

**The estimate against the time step.** Estimated over true error, both integrated over the time,
on the first mesh and after one and two refinements, with backward Euler. The step goes from
0.02 s to 1e-5 s; with Crank-Nicolson the numbers are within 0.02 of these.

| Case | N | 0.02 s | 1e-3 s | 1e-4 s | 1e-5 s |
| --- | --- | --- | --- | --- | --- |
| linear in time, P1 | 98, 357, 1361 | 0.99 / 1.03 / 1.05 | 0.99 / 1.03 / 1.05 | 0.99 / 1.03 / 1.05 | 0.99 / 1.03 / 1.05 |
| linear in time, P2 | 105, 385, 1473 | 0.89 / 0.94 / 0.96 | 0.89 / 0.94 / 0.96 | 0.89 / 0.94 / 0.96 | 0.89 / 0.94 / 0.96 |
| conductivity of the temperature, P1 | 98, 357, 1361 | 0.98 / 1.02 / 1.04 | 0.98 / 1.02 / 1.04 | 0.98 / 1.02 / 1.04 | 0.98 / 1.02 / 1.04 |
| carried by a velocity, P1 | 98, 357, 1361 | 1.21 / 1.10 / 1.07 | 1.21 / 1.10 / 1.07 | 1.21 / 1.10 / 1.07 | 1.21 / 1.10 / 1.07 |
| re-entrant corner, P1 | 81, 289, 1089 | 0.91 / 0.91 / 0.91 | 0.91 / 0.91 / 0.91 | 0.92 / 0.92 / 0.92 | 0.94 / 0.95 / 0.94 |
| source that stays, P1 | 338, 384, 522 | 0.92 / 0.96 / 0.95 | 0.92 / 0.96 / 0.96 | 0.92 / 0.96 / 0.95 | 0.92 / 0.96 / 0.96 |
| layer under a wall, P1 | 338, 456, 732 | 0.61 / 0.86 / 0.94 | 0.57 / 0.84 / 0.95 | 0.37 / 0.77 / 0.92 | 0.40 / 0.78 / 0.95 |

The last row changes in its first column of meshes because its span is shorter with the shorter
steps (0.1 s, 0.1 s, 0.02 s and 0.002 s), so the solution averaged is another one, and that mesh
has one cell across the layer; over the same 0.02 s it is 0.37 with steps from 0.01 s to 2e-5 s.
**The ratio does not depend on the step.** On a mesh that does not resolve the solution the
estimate may be a third of the error (or twice as much, over a whole period), as in any estimate
of this kind; it approaches 1 as the mesh is refined.

**The cost.** The span is 1 s, in 50 or 100 Crank-Nicolson steps. The work is the unknowns times
the time steps, summed over **all** the meshes of the adaptive run; the uniform mesh is solved
once. That of the adaptive run is interpolated, on a logarithmic scale, to the error of the uniform
mesh.

| Case | Error | Uniform: N, work | Adaptive: N, work of all meshes | Work, uniform / adaptive |
| --- | --- | --- | --- | --- |
| layer under a wall, P1 | 0.270 | 4889, 489k | 453, 157k | 3.1 |
| layer under a wall, P1 | 0.136 | 19240, 1.92M | 1663, 400k | 4.8 |
| source that stays, P1 | 0.139 | 4889, 489k | 438, 122k | 4.0 |
| source that stays, P1 | 0.069 | 19240, 1.92M | 1394, 349k | 5.5 |
| layer under a wall, P2 | 0.117 | 4917, 492k | 823, 296k | 1.7 |
| layer under a wall, P2 | 0.032 | 19297, 1.93M | 2277, 790k | 2.4 |
| source that stays, P2 | 0.039 | 4917, 492k | 780, 261k | 1.9 |
| source that stays, P2 | 0.010 | 19297, 1.93M | 2182, 692k | 2.8 |
| re-entrant corner, P1 | 0.032 | 3710, 186k | 499, 58k | 3.2 |
| re-entrant corner, P1 | 0.020 | 14503, 725k | 1228, 137k | 5.3 |
| re-entrant corner, P2 | 0.021 | 3789, 189k | 369, 51k | 3.7 |
| re-entrant corner, P2 | 0.013 | 14581, 729k | 452, 80k | 9.2 |
| source that moves, P1 | 0.138 | 4889, 489k | 1500, 343k | 1.4 |
| source that moves, P1 | 0.069 | 19240, 1.92M | 5550, 1.23M | 1.6 |
| source that moves, P2 | 0.040 | 4917, 492k | 1956, 503k | 1.0 |
| source that moves, P2 | 0.011 | 19297, 1.93M | 7140, 1.84M | 1.1 |

- **What stays in its place gains**: at the smallest errors, 2.4 to 5.5 times less work under a wall
  and with a source that does not move, and 5.3 to 9.2 at a corner. With large errors the gain is
  small or none, because the rounds before the last are a larger part.
- **What moves gains little or nothing** (1.0 to 1.6): the cells on the whole path of the source
  stay small.

On the clock, one process, the best of three runs, to the same error (uniform without any
estimate):

| Case | Adaptive (s) | Uniform (s) |
| --- | --- | --- |
| layer, P1, error 0.14 | 1.4 | 3.0 |
| source that stays, P1, error 0.07 | 3.5 | 8.9 |
| layer, P2, error 0.03 | 2.0 | 1.7 |
| source that stays, P2, error 0.01 | 2.8 | 2.8 |

**In small 2D problems with P2 elements there is no gain in time**: the uniform mesh solves with
one factorisation for all the steps, and the estimate is most of the time of a round. The gain
there is in not having to know the size of the cells. The matrices of the local problems are
assembled and inverted again only when a coefficient changes; assembling them at every step was
enough to make these runs 1.6 to 2.7 times longer. With a conductivity that follows the
temperature both are done at every step (not timed).

**Advection.** With the velocity five times that of the table and cells of 0.25 m (a cell Péclet
number near 18), the estimate was 3.3 times the error on the first mesh and 1.8 after two
refinements.

## Alternatives considered

- **B: a mesh that changes along the time**, refined and coarsened every few steps. It is what a
  moving source or front needs. It also needs the field, and the state of the time scheme,
  projected from one mesh to the next without losing the balance of heat; results files with
  several meshes; probes and integrals across them; and coarsening, which `dolfinx` does not have.
  Left as a future option, which this decision does not block: the estimate is the same.
- **The derivative with the mass in it**, as the solver has it: refused by the measurement in
  the context.
- **Only the error at the end**, which does not see an error that was large before and has died out.
- **An estimate of the error of the time too**, to choose the step. The adaptive time steps of ADR
  0023 have their own, in the largest value of the field, which cannot be added to this one.

## Consequences

- A layer, a corner or a source that stays in its place can be resolved without knowing its size
  beforehand.
- A run costs the sum of its rounds, and a good part of each is the estimate, made at every time
  step.
- What falls between the nodes of the first mesh, in the initial field or in a source, is not
  seen by the estimate.
- Where advection dominates conduction inside a cell, the estimate is larger than the error, and
  the mesh is finer than needed.
- Several physics in a transient step are the next part.
