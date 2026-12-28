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

A quasi-static physics (a potential, a displacement) has no time derivative: its residual is that
of a stationary problem at every instant, and only the sum over the time is the same. It is also
solved at the start of the step, before any time step; since 2026-12-28 that solution counts, and
the trapezoidal rule sums the instants (see "What is switched during the step").

With several physics, each has its own estimate, relative to its own solution, and each has to
reach the target, as in ADR 0062. A physics that reads another one inherits part of its error,
which its own estimate does not see; the run says so where it matters, as in a stationary step.

### What the target means

The target is the error of the mesh, **not** that of the time steps, which nothing here
estimates. The validation, the end of the run and the manifest (`time_error: not estimated`) say
so.

### Several study steps (2026-12-28)

One mesh serves all the steps of all the studies, and every round solves all of them again. Each
physics has an estimate in each step, relative to its own solution there, and each has to reach
the target; they are summed to mark the cells as those of several physics are. The energy of a
stationary step and the one of a transient step, integrated over time, have different units, and
the ratio has none. A physics solved in a step without an estimate stops the run: its error would
pass for zero.

The manifest only gains: with more than one step, each round has `steps`, with the study, the
number of the step and what a round of one step has. `unknowns` is then that of the step with
most of them, and `estimated_relative_energy_error` the largest.

### What is taken and what is refused

A physics takes a transient step only after a check against an exact solution, as in ADR 0062:
its interface says `adaptive_transient=True`. Taken: `heat_transfer`, `bioheat`,
`species_transport`, `pde` (with `damping` or `storage`, or quasi-static), `electric_currents`,
`electrostatics` and the quasi-static linear solids, alone or together, also through
`joule_heating` and `thermal_expansion`, one way and both ways, segregated or monolithic; with
backward Euler and Crank-Nicolson, and with fixed or adaptive steps. When the model is validated,
these are refused, each with its reason: inertia, eigenvalue and
buckling steps, and what ADR 0062 refuses (co-simulation, state variables, periodic conditions,
contacts, radiation between surfaces), and:

- **`formulation: electroquasistatic`** of `electric_currents`. Its time derivative is of the
  displacement current, $\nabla\cdot(\varepsilon\nabla V)$, of the order of the equation itself,
  and the estimate measures the error of the rate with it. For a potential switched on over an
  L-shaped plate it was 0.9 to 1.1 times the error with a relaxation time $\varepsilon/\sigma$ of
  1 ms, but 19 times (steps of 0.02 s) and 395 times (1 ms) with one of 1 s.
- **A perfusion that depends on the damage** in `bioheat` (taken since 2026-12-28, see the note at
  the end). The exchange of `species_transport`
  with an immobile form brings a state variable, refused already by ADR 0062.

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

**Other physics and shapes.** Fields that are linear in time, P1, three meshes, the steps from
0.02 s to 1e-5 s, both schemes: the smallest and the largest ratio of estimated to true error of
all of them.

| Case | Estimated / true |
| --- | --- |
| heat: a side that radiates to the surroundings | 0.97 to 1.02 |
| heat: axisymmetric | 0.97 to 1.01 |
| heat: between two circles | 0.89 to 1.10 |
| heat: part of the regions, re-entrant corner | 0.85 to 0.89 |
| species, `pde`: a jump of the coefficient, singular | 0.74 to 0.80 |
| species, `pde`: reaction and velocity | 0.87 to 0.98 |
| bioheat: perfusion, in all and in part of the regions | 0.85 to 0.98 |
| currents, electrostatics, quasi-static `pde`: a jump of the coefficient | 0.73 to 0.74 |
| solid: smooth, corner in plane stress, axisymmetric tube | 0.91 to 1.17 |
| Joule heating, corner: potential, temperature | 0.83 to 0.91 |
| Joule heating both ways, corner, segregated and monolithic | 0.82 to 0.91 |
| Joule heating and thermal expansion: potential, temperature, displacement | 0.95 to 1.20 |
| the same, axisymmetric | 0.93 to 1.18 |

These are the ratios of the stationary estimate of ADR 0062 in the same kind of problem.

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
| Joule heating, re-entrant corner, P1 | 0.032 | 7420, 371k | 1137, 122k | 3.0 |
| Joule heating, re-entrant corner, P1 | 0.020 | 29006, 1.45M | 2711, 295k | 4.9 |
| Joule heating, re-entrant corner, P2 | 0.021 | 7578, 379k | 737, 102k | 3.7 |
| Joule heating, re-entrant corner, P2 | 0.013 | 29162, 1.46M | 902, 156k | 9.4 |
| Joule heating both ways, P1 (20 steps) | 0.052 | 1960, 39k | 504, 22k | 1.7 |
| Joule heating both ways, P1 (20 steps) | 0.033 | 7420, 148k | 1210, 53k | 2.8 |
| source that moves, P1 | 0.138 | 4889, 489k | 1500, 343k | 1.4 |
| source that moves, P1 | 0.069 | 19240, 1.92M | 5550, 1.23M | 1.6 |
| source that moves, P2 | 0.040 | 4917, 492k | 1956, 503k | 1.0 |
| source that moves, P2 | 0.011 | 19297, 1.93M | 7140, 1.84M | 1.1 |

With several physics the unknowns are those of all of them and the error is the largest of the
relative ones: here always that of the potential, which is singular at the corner.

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

Joule heating over a re-entrant corner, one way, on a computer with other work running;
where there are two numbers, they are two series of three runs, the best of each:

| Case | Adaptive (s) | Uniform (s) |
| --- | --- | --- |
| P1, error 0.032 | 19, 21 | 10, 15 |
| P1, error 0.020 | 17, 26 | 31, 68 |
| P2, error 0.013 | 10 | 22 |

**There is a gain only for small errors**: 1.8 to 2.6 times, and none at 0.032, where the uniform
mesh is faster. Both ways, the benchmark itself (with the measurement of
the true error in it) took 133 s for all the meshes down to an error of 0.026, and 256 s on the
uniform mesh with 0.033. There the solution takes most of the time and not the estimate, about
77 % and 7 % of a short run.

**Advection.** With the velocity five times that of the table and cells of 0.25 m (a cell Péclet
number near 18), the estimate was 3.3 times the error on the first mesh and 1.8 after two
refinements.

### What is switched during the step (2026-12-28)

Events (ADR 0043) and coefficients that read the time (the electrodes of ADR 0069) are taken: the
estimate of a step is made before the event that ends it changes anything, so each step is measured
with the values it was solved with.

- **Every state counts, the one at the start too.** The electrodes of ADR 0069 are on in turns, with
  the first pair on at the start of the span. The potential is quasi-static, and without its error
  at the start the cells near the first pair stayed large. Cells within 1 mm of each needle, for an
  estimated error of 0.06, P1: 127 and 125 at the first pair and 806 and 810 at the second without
  it, and 798, 785, 776 and 790 with it. The tables above are from before this change, which weighs
  the first instant by half a step and does not touch a physics with a time derivative.
  Version 1.4.0 has the estimate without it: there, a state that is on only at the start gets no
  small cells of its own, and the target may be reached without them.
- **What is on at the end.** A source of heat moves from one place to another at 0.9 s of 1 s, by an
  event (`switched` in `transient_cases.py`, exact solution, P1, 20 Crank-Nicolson steps). Estimated
  over true error: 0.77 to 0.86. With 2053 unknowns there were 4046 cells around the first place,
  1200 around the second and 25 in the same area between them. For an error of 0.138 the uniform
  mesh has 4889 unknowns and the adaptive one 826; all its meshes together, 1.9 times less work.
  For 0.28, 1.1 times.
- **It weighs by its energy and its duration.** What is on for a short time takes small cells only
  with a small target.
- **An event that reads the solution** may switch at another instant on each mesh. With a
  thermostat looked at every 0.05 s, the first two of six meshes switched at other instants than
  the last four, which switched as a uniform mesh of 19 529 vertices does; the estimate went down at every round: 0.32, 0.21, 0.14, 0.10, 0.07, 0.05. The rounds cannot
  go back and forth, since the cells are only split. The last mesh (2436 vertices) and the uniform
  one agree within 0.0005 K at the thermostat, 1.03 K above the start.

State variables of the user stay refused.

The same move of the source as **two study steps** (`two_steps` in `transient_cases.py`, backward
Euler, 18 steps and then 10) gives each state its own target. The two true errors stay close, 0.059
and 0.069 on the last mesh, and the estimate is 0.87 to 0.98 of them. Work with all the meshes
against the uniform one: 1.1 times less for an error of 0.28, 1.8 for 0.14 and 2.6 for 0.07 (2850
unknowns instead of 19 240). A stationary potential, singular at a corner, followed by the heat it
gives in time is an integration test: the step of the potential decides the mesh.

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
- With several physics one mesh serves them all, and the one furthest from the target decides.

## Note of 2026-12-28: a perfusion that depends on the damage

`perfusion_damage: exponential` and `stasis` of `bioheat` are now taken. The perfusion left is a
factor in the equation of the step, so the residual and the energy norm have it, and the damage
advances after the estimate of the step is made. What stays out is the error of the **accumulated**
damage, which the temperature inherits; a note of the run and of the validation says so.

Checked with an exact solution whose hot spot of 6 mm grows in a plate of 10 cm, P1, 10
Crank-Nicolson steps of 1 s (`benchmarks/verification/adaptive_mesh/run_damage.py`). With `stasis`
the perfusion, and the source with it, jumps on a front that moves out from the spot.

- **Estimated over true error**: 0.73 and 0.75 on the first mesh, 0.78 to 0.93 on the next ones,
  0.81 to 0.99 on uniform meshes. The error inherited from the damage is thus a small part here.
- **Work** (unknowns times steps, all the meshes of the adaptive run, interpolated to the error of
  the uniform mesh):

| Case | Error | Uniform: N | Adaptive: N, sum of all meshes | Work, uniform / adaptive |
| --- | --- | --- | --- | --- |
| exponential | 0.130 | 1935 | 282, 836 | 2.3 |
| exponential | 0.063 | 7549 | 701, 2028 | 3.7 |
| stasis | 0.127 | 1935 | 289, 832 | 2.3 |
| stasis | 0.062 | 7549 | 699, 2012 | 3.8 |

In a plate of 4 cm there was almost no gain (1.0 to 1.1, `stasis`, errors of 0.064 and 0.039).

**The lesion needs a smaller target than the temperature**: the rate of the damage grows by almost
half for each kelvin here. The area with a damage of 1 or more was 4.5 % (exponential) and 3.3 %
(stasis) too large with errors of 0.039 and 0.034, and 17 % with 0.063 on the uniform mesh.
