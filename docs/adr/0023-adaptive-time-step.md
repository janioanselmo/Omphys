# ADR 0023: Adaptive time stepping by step doubling, with the span as output grid

- **Status:** Accepted (Jânio, 2026-12-08), with the answers to the questions below
- **Date:** 2026-12-08

## Context

Transient steps march with a fixed step (`span: {end, step}`), backward Euler
or Crank-Nicolson through the θ scheme, with the Rannacher start-up for
Crank-Nicolson (ADR 0013). A fixed step is either wasteful or inaccurate when
the solution changes on very different time scales: a body at 400 K whose
faces are suddenly held at 300 K needs steps of microseconds at the start and
of seconds later; a radiating part cools fast while hot and slowly afterwards.
The user also has to guess the step. Ticket `ADAPTIVE_TIME_STEP` asks for
error control, a model-file syntax with tolerances, output at the instants the
user asks for (hit exactly, not wherever the controller happens to land),
verification of the order, and support for nonlinear (Newton) transients,
where a failed Newton step must be retried with a smaller step. Five questions:
the syntax, the error estimator, the controller, the output instants and the
parallel behaviour.

## Decision

1. **Model file.** An optional `adaptive` mapping on a transient step turns
   adaptive stepping on; without it nothing changes (the fixed step is the
   same code path, bit for bit). Still `schema_version: 1`.

   ```yaml
   - type: transient
     span: {end: 10 min, step: 30 s}   # with adaptive: the output interval
     scheme: crank_nicolson
     output_every: 2                   # every second output instant
     adaptive:
       tolerance: 1e-4                 # relative local error per step; default 1e-4
       absolute_tolerance: 10 mK       # in the unit of the field; default none
       initial_step: 0.1 s             # default: 1 % of span.step
       min_step: 1 us                  # default: 1e-10 of the span; the run stops below it
       max_step: 10 s                  # default: none (steps never cross an output instant)
   ```

   With `adaptive`, `span.step` is the **output interval**: the instants
   `start, start + step, ..., end` (`TimeSpan.times`, the same grid as a fixed
   step) are output instants, each reached exactly, and `output_every` keeps
   its meaning over them (written: the start, every `output_every`-th instant
   and the end). The controller chooses the time steps between them.
   `min_step` and `initial_step` may not exceed `span.step`.

2. **Domain.** `AdaptiveStepping` (frozen value object: tolerance, steps as
   `Quantity` in s) on `Transient.adaptive`; `StepController` (pure logic:
   proposes the next step, judges an error estimate, shrinks after a solver
   failure) and `StepStatistics` (counts) in `omphys.domain.study.adaptive`.
   The controller is unit-tested without dolfinx.

3. **Error estimator: step doubling (Richardson).** From `u(t)` with step
   `h`, one step of `h` gives `u_h` and two steps of `h/2` give `u_{h/2}`;
   for a scheme of order `p`

   `err = max_i |u_{h/2,i} - u_{h,i}| / (2^p - 1) / max(max_i |u_{h/2,i}|, max_i |u_i(t)|)`

   estimates the relative local error of `u_{h/2}`, which is kept (no local
   extrapolation: Richardson-extrapolated Crank-Nicolson amplifies stiff modes,
   |R(-inf)| = 5/3). Norms are maximum norms over the owned degrees of freedom,
   reduced with `MPI_MAX`.

4. **Controller: elementary, error per step.** Accept if `err <= tol`; the
   next step is `h * min(3, 0.9 (tol/err)^(1/(p+1)))`, kept unchanged if that
   factor is in [1, 1.25) (so the linear solver reuses its factorisation); a
   rejected step is retried with `h * max(0.2, 0.9 (tol/err)^(1/(p+1)))`; a
   failed solve (`SimulationError`: Newton or the linear solver did not
   converge) is retried with `h / 4`. Below `min_step` the run stops with a
   message that names the time and the cause. With error per step the global
   error scales as `tol^(p/(p+1))`: `tol^(1/2)` for backward Euler and
   `tol^(2/3)` for Crank-Nicolson.

5. **Output instants.** A step that would reach or nearly reach (within 10 %)
   the next output instant ends exactly on it; one that would leave less than
   a step splits the rest in two. A step shortened this way only teaches the
   controller to shrink, never to grow.

6. **Crank-Nicolson start-up.** The first two accepted steps are backward
   Euler (order 1 in the estimate), the adaptive counterpart of the Rannacher
   start-up of the fixed step.

7. **Linear solver.** `ThetaStepper` keeps the factorised matrices of the two
   most recently used (step, θ) pairs (a step and its half), each with its KSP;
   a fixed step keeps one, as before.

8. **Manifest.** `time_steps` counts accepted steps; with adaptive steps the
   engine section adds `time_steps_rejected`, `time_steps_failed`,
   `time_step_min_s` and `time_step_max_s` (accepted steps). Newton
   iterations include those of rejected and failed attempts.

9. **Parallel.** Every branch depends only on the two globally reduced norms
   and on `SimulationError`, which PETSc raises on every process (converged
   reasons are collective), so all processes take the same decisions. The
   adaptive loop keeps no references from the stepper to itself (no cycle that
   would delay the collective destruction of dolfinx objects).

## Alternatives considered

- **Backward Euler × Crank-Nicolson on the same step** (the ticket's first
  suggestion): two solves per step instead of three, and the difference
  estimates the error of backward Euler well. But it estimates nothing for
  Crank-Nicolson (it would control it with Euler's error, too small steps and
  the wrong exponent), needs both matrices factorised for every step, and with
  rough data the two schemes differ mostly by Crank-Nicolson's undamped
  oscillations.
- **Predictor-corrector (Milne device; Gresho and Sani's AB2/trapezoidal,
  embedded BDF2):** about one solve per step, the cheapest. It needs the
  history of previous steps (restarted after each rejection, output instant
  and the start-up), a time derivative that is noisy with Crank-Nicolson and
  undefined at a rough initial condition, and separate formulas per scheme.
  It is the natural next step if the factor ~3 in solves matters; the
  controller and the YAML do not change.
- **Error per unit step** (`err <= tol h / T`, global error proportional to
  `tol`): hard to meet near a rough initial condition, where the local error
  of small steps does not fall as fast as `h` and the bound shrinks with `h`
  (with error per step the 400 K slab already starts with steps of 3e-5 s);
  error per step is the usual choice of ODE codes (Hairer, Nørsett and
  Wanner, section II.4).
- **An explicit list of output times** (`output_times: [1 s, 5 s, 60 s]`):
  natural for irregular instants; left as an open question, since the span
  grid covers the cases so far and keeps one meaning for `output_every`.
- **`time_step: adaptive`** as a string with tolerances elsewhere: two keys
  for one setting; the mapping turns the feature on and holds its options.

## Consequences

- Verified (`modules/heat/tests/integration/test_heat_adaptive.py`): the
  error at the end against the manufactured solution scales as
  `tol^0.51` (Euler; theory 1/2) and `tol^0.74` (Crank-Nicolson; theory 2/3),
  the steps as `tol^(-1/(p+1))`; output instants are exact in the XDMF and the
  probe CSV; the cooling slab follows the Fourier series, the lumped radiative
  cooling (Newton) its closed form; failed Newton steps are retried smaller.
- Each attempt costs three solves; the linear solver factorises again only
  when the step changes by 25 % or more, or at an output instant.
- The tolerance is relative to the largest value of the field. For a
  temperature in kelvin, 1e-4 allows about 0.03 K per step at 300 K whatever
  the size of the change; hence `absolute_tolerance` (answer 2).
- Newton's pseudo-transient fallback (ADR 0013) still runs inside a time step
  before the controller sees a failure; in adaptive mode a smaller time step
  is usually the cheaper cure; so it is off there (answer 3).

## Answers to the questions left open

Jânio (2026-12-08) accepted every recommendation, implemented in the same PR:

1. **Syntax:** the `adaptive:` mapping with `span.step` as the output
   interval; an `output_times` list only when a user needs irregular instants.
2. **Tolerance:** `absolute_tolerance` added, in the unit of the field (the
   model checks the dimension against every solved field of the step); a step
   passes when its error is at most `absolute_tolerance + tolerance * max|u|`.
   Implemented as the relative error to an effective size
   `max|u| + absolute_tolerance / tolerance`
   (`StepController.relative_error`), so the controller is unchanged.
3. **Newton fallback:** off inside adaptive steps (`NewtonSolver.continuation`);
   a failed Newton solve shrinks the step. Only when the step would fall below
   `min_step` is the continuation turned on for one attempt at `min_step`, as a
   last resort, and off again after it. Measured: the plate of
   `test_heat_newton_continuation` started at 10 K, adaptive, reaches the steady
   solution with failed steps and no continuation.
4. **Cost:** step doubling (three solves per attempt) for now; a
   predictor-corrector later behind the same YAML.
5. **Control:** error per step.
6. **Defaults:** as proposed, except the tolerance: `1e-4` (with `1e-3`
   relative to a temperature in kelvin, about 0.3 K per step at 300 K).

The questions as they were proposed:

1. **Syntax:** keep the `adaptive:` mapping with `span.step` as the output
   interval, or prefer an explicit `output_times` list (or both)?
2. **Tolerance:** add an `absolute_tolerance` in the unit of each field (and
   mix them as `atol + rtol |u|`, as SUNDIALS does), or keep the relative
   tolerance on the largest value only?
3. **Newton fallback:** in adaptive mode, turn off the pseudo-transient
   continuation inside time steps and let the controller shrink the step
   instead (faster, the step is the natural continuation)?
4. **Estimator cost:** is the factor ~3 in solves of step doubling acceptable
   for now, with a predictor-corrector (Milne/AB2, BDF2) as a later
   optimisation behind the same YAML?
5. **Error per step** (global error ~ `tol^(p/(p+1))`) or **per unit step**
   (~ `tol`, but fails near rough initial data): confirm error per step.
6. **Defaults:** tolerance 1e-3, first step 1 % of the output interval,
   smallest step 1e-10 of the span; growth at most ×3 per step.

## Note of 2026-12-31: data that change in time

Step doubling sees the data at the end and the middle of a step. A pulse of 1 s in a table, within a
span of 100 s, fell between those instants: the run gave +0 K where the balance by hand gives +100 K.
Steps now end where the data bend or jump, as they do on the instants of the events (ADR 0043). The
output instants do not change.

- **Where the instants come from.** Tables in time, and expressions made of straight pieces in `t`
  (`if`, `abs`, `min`, `max` and arithmetic), in any value that the physics solved together read:
  conditions, sources, parameters, coefficients of a `pde`, properties, rates of the state variables
  and parameters of the couplings (`omphys.domain.time_data`). They reach every march through
  `AdaptiveStepping.land_on` and `StepController.propose`. A smooth pulse, such as
  `exp(-((t - 14[s])/1[s])^2)`, has no bend and is not recognised: it still needs `max_step`.
- **How many.** A measured table may have thousands of points, and one step for each would undo the
  adaptive steps. The points are taken by their departure from the straight line between those
  already taken (Douglas and Peucker, 1973), the largest first, until what is left departs less than
  0.1 % of the range of the value, or there are 200. The departure is one of value, not of time, so
  a pulse is kept however short it is. A sine sampled at 10 000 points gives 83 stops. If more than
  5 % of the range is left out at the 200th, the validation and the run say so and ask for `max_step`.
- **Fixed steps** do not move. The validation and the run say which stretch of the data they miss, or
  count more than it is, with the value, the interval and the step. A jump between two instants says
  nothing: there the step is late by a part of its length, as with any data.
- **Jumps.** The step that ends on a jump already has the value after it, so the controller rejects it
  until the part taken with the wrong value is within the tolerance: 12 to 26 rejected steps for a
  pulse of two jumps, against 4 or 5 with ramps of 0.1 s.

Measured with the pulse of 1 s (1 MW/m² on 1 cm of a material with ρc = 1e6 J/(m³ K)), by the smallest
and the largest nodal value at the end: 399.89 and 400.03 K with backward Euler (363 steps), 399.96
and 400.04 K with Crank-Nicolson (71 steps).

## Note of 2026-12-31: steps and the digits of the time

- **A rounded step is not a shortened one.** The end of a step, `t + h`, is rounded to the digits of
  `t`, and the step solved is `(t + h) - t`. Where it came out less than `h` by more than 1e-12 of it
  (`h` below about `t / 10 000`), the controller took it for one cut to land on an instant (item 5),
  from which it learns only to shrink: the step stayed there for the rest of the span, with no
  message. `StepController` now keeps the length of the step it proposed. A slab cooled for 10 s with
  the clock at 1e5 s had gone 0.12 s in 4000 steps; it now takes the 491 steps (backward Euler) and 84
  (Crank-Nicolson) of the same slab with the clock at zero, with the same error against the series.
- **The smallest step** is never below 8 units in the last digit of the present time (`MIN_ROUNDED`),
  whatever `min_step` says. Below that a step may end where it starts, or its two halves not be
  halves. The time that counts is the one the run is at, not the end of the span: Robertson's problem
  goes to 1e11 s and starts with steps of 1e-6 s. The message of the run that stops says which
  limit it met.

## Note of 2026-12-31: a run that hardly moves

A run without `min_step` stops only when a step falls below 1e-10 of the span. Before that it may
drag for hours: a slab with a dose whose rate grows without bound fails half its solves and lives on
the steps that pass, some 1e-5 s of 60 s.

- **It is told, and goes on** (Jânio, 31/12/2026). `StepController.dragging` looks back at the last
  200 attempts and speaks when at least a third of them were rejected or failed **and**, at their pace,
  the rest of the span would take more than 100 000 attempts. It is the pace that counts, not the
  length of the last step: a step may be large and fail.
- **Once in each step of a study**, as soon as it is true: a Python warning, which is a `warning`
  event too, and a note of the run. The four marches ask (one field, several, a coupled group, second
  order). A co-simulation does not: its windows go back to their start.
- **Measured.** That slab refuses 42 to 45 % of any 200 attempts and is told at the 245th, some
  seconds after it starts to drag (at 30.8 s of 60 s; 20 000 attempts later it was at 30.9 s). Runs
  that arrive refuse up to 25 % of 200 attempts at their worst (a measured table, pulses, a
  co-simulated solid, a Newton's method that starts far off), and Robertson's problem, which starts
  with 1e-7 s of 1e11 s and needs up to 2531 attempts, 1.5 %. One that starts far off would need
  7e7 attempts at the pace of its first 200, which is why the pace alone does not decide.
