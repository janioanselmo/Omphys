# ADR 0043: Global variables and events: a scalar of the model set at given instants

- **Status:** Accepted (pre-approved, 2026-12-09)
- **Date:** 2026-12-11
- **Ticket:** `THESIS_PEF_BENCHMARK` (stage 3; the thesis case is only a validation
  benchmark, everything here is generic)

## Context

ADR 0042 lets the user write an ODE per point. Pulsed and cyclic problems also need
something discrete: a value remembered at the end of every pulse (the peak voltage, the
pore density reached, a dose), a counter, a reference that a periodic protocol resets.
Commercial multiphysics suites call these *events* (explicit, periodic) with *discrete states*; CVODE and
SUNDIALS users call them root or time events. Without them, a pulse train with a reset
needs one study step per pulse, which a 100-pulse protocol makes unworkable, and the
value carried between pulses cannot be read by the next pulse's forms at all.

Requirements: the instants are known in advance (`t0 + k·T`, or a list); the stepper
must not step over them (a reset half a step late is a first-order error that does not
go away with a smaller output step); the action is general enough to sample the
solution (at a point, or a region's maximum, minimum or mean); everything reads the
result; the run says what happened.

## Decision

1. **Global variables.** `global_variables: {name: {unit, initial}}` declares scalars of
   the model, in a unit (default `"1"`), with an initial value; every study starts from
   it. Names may not clash with fields, state variables, coordinates, `t` or constants.
   They are read by name in every expression: coefficients of the physics (the `pde`
   module sends a term of `a` that reads one to Newton's residual, as for state
   variables), rates of state variables, region integrals and event values. A global
   variable is never a need of a physics on another (ADR 0018). In the backend it is one
   dolfinx `Constant` per mesh and name, whose value an event changes; nothing is
   recompiled.

2. **Events.** `events: {name: {physics, at, set, value, probe | region, aggregate}}`.
   `at` is `{start, period, end?}` (instants `start + k·period`, `k ≥ 0`, up to `end`
   or the end of the step) or `{times: [...]}` (strictly increasing). `value` is an
   expression in the scope of the physics (its fields and their gradients, its state
   variables, the other physics' fields, the global variables, `t`), evaluated with the
   solution at the instant, at the point `probe` or over `region` by `aggregate` (`max`
   by default, `min`, `mean` by volume). Its dimension must be that of the target. The
   value is interpolated into a DG space of the physics' degree; `max`/`min` reduce its
   degrees of freedom in the region, `mean` integrates.

3. **The stepper lands on the instants.** The event instants inside a transient span are
   merged with the span's instants (closer than 1e-9 of a step to one: the same instant).
   With fixed steps the step that would cross an instant is split there; the adaptive
   controller (ADR 0023) gets them as targets. Output instants, numbering and
   `output_every` do not change: an event instant that is not an output is not written.
   The first steps' Rannacher start-up counts marched steps.

4. **Order at an instant.** After the step that reaches the instant is accepted: the
   state variables (ADR 0038, 0042) advance; every event due evaluates its value and sets
   its variable (in model order, so a later event reads an earlier one's result); the user
   state variables record their coefficients again at the same instant, so their next
   update and the forms' predictor use the new value. The new value enters the forms from
   the next step on, which is exact for piecewise-constant data in time and is the usual
   meaning of a discrete state.

5. **Manifest.** Every change is listed under `engine.events` (study, event, variable,
   time, value in SI), next to the other records of the engine (`time_steps`,
   `coupling`, ...); corrected from `events` on 12/12/2026, the text had left out the
   `engine` section the backend writes it to.

6. **Scope.** Events belong to one physics with first-order transient steps, quasi-static
   ones included. Not yet: physics solved together in a coupled cluster, and physics with
   inertia (both refused with a message); stationary steps have no instants. Triggered
   events (a condition crossing zero) are not part of this decision.

## Alternatives

- **One study step per pulse.** Works today, but a long protocol becomes a long model, and
  the value carried between pulses is not readable by the forms.
- **A global as a state variable of degree 0.** A state variable cannot jump at an
  instant, and it is a field, not a scalar; the aggregate would need a region ODE (ADR
  0042, open question).
- **Instants as output instants.** Writing at every event instant would make a 1 µs
  period write a million files; landing on them without writing keeps outputs the user's.
- **Applying the event before advancing the states.** The states would then see a value
  from after the instant over a step that ends there.

## Consequences

- Positive: pulse trains, protocols and discrete memories in one study step; resets
  exactly at the instants; every expression reads the result; the manifest records it.
- Negative: the stepper may take more and shorter steps (two per event instant that
  falls between outputs); an event inside a coupled cluster or with inertia waits for a
  follow-up.
- Verification (`modules/pde/tests/integration/test_events.py`, serial and
  `mpirun -n 2`): `da/dt = 1`, `G` set to `a` every 0.3 s (`start, period` read at a probe;
  `times` and region maximum) with steps of 0.25 s: `a − G` (a region mean) is the
  sawtooth 0.25, 0.2, 0.15, 0.1 at the outputs to 1e-12, changes at 0.3, 0.6 and 0.9 s;
  `dq/dt = G` gives `q(1) = 0.36` to 1e-12 (exactly the area under the steps of `G`);
  the carrier `-u'' = G` (source and diffusion read `G`) gives `u(0.8) = 0.48·G` at every
  output, nodally exact; carriers quasi-static, backward Euler and adaptive. Validation
  and unit tests in `core/tests/unit/application/test_validate_events.py`.

## Open questions for the author

1. Triggered events (a condition crossing zero, located by bisection in time): wanted for
   stage 3, or is the periodic form enough?
2. Events inside a coupled cluster (segregated or monolithic): the instants would be
   shared by all members; worth doing now?
3. Should an event be able to reset a *state variable* (set a field, not a scalar), for
   example a damage counter back to zero at the start of every cycle?

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
