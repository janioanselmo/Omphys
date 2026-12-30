# ADR 0038: State variables: fields a physics accumulates in time from its solution, updated by the backend after every accepted step

- **Status:** Accepted (Jânio, 2026-12-11, all recommendations; before that pre-approved,
  2026-12-09)
- **Date:** 2026-12-10
- **Ticket:** `BIO_MODULE`

## Context

ADR 0032 (item 5.2, accepted) asks for Arrhenius thermal damage in `bioheat`:

```text
dΩ/dt = A exp(−E_a / (R T)),   Ω(x, 0) = Ω₀(x)
```

an ordinary differential equation at every point, driven by the solved
temperature, integrated after each accepted time step and written with the
results. It also says: "This needs an internal state variable updated by the
backend between steps: if the core has none when this starts, a short ADR adds
it (it serves plasticity and cure models too)".

What the core has:

- **Derived fields** (`DerivedFields.derived_fields`): computed once from the
  final solution of a step and written next to it. A damage integral needs the
  whole temperature history, not the last value.
- **`observe(time, state)`** in `integrate` (single physics) and `observe()` in
  the coupled loop: called at the start and after every *accepted* step (fixed
  or adaptive, ADR 0023; Crank-Nicolson's start-up half-steps count as one; a
  rejected adaptive attempt is never observed). Today only the table-range
  monitor uses it.
- **`states`**: the solutions by physics label, carried from one study step to
  the next (with `<label>.velocity` for ADR 0028).

## Decision

1. **`StateVariable`** (core, `omphys.infrastructure.fenicsx`), a protocol: a
   `name`, an SI `unit`, a dolfinx `function` holding the values, and two
   methods, `start(time, u)` (record the starting solution) and
   `advance(time, u)` (integrate from the last recorded instant to `time`, with
   `u` the solution at `time`). How it integrates (trapezoid, exact update,
   sub-steps) is the module's choice.
2. **`StateVariables`**, a new optional part of a `FenicsxFormulation`:
   `state_variables(context, setup, u) -> list[StateVariable]`, called by the
   backend in a transient step of a first-order physics, after the solution
   function `u` exists and before the march; an empty list when the setup asks
   for none (the module reads its own options, ADR 0034).
3. **The backend** (single physics and coupled clusters):
   - copies into each variable the value it had at the end of the previous
     step of the study (`states["<label>:<name>"]`; `:` cannot appear in a
     label), so the accumulation continues across steps; otherwise it keeps the
     value the formulation gave (the initial condition);
   - calls `start` at the start of the span, `advance` after every accepted
     step (from the same place as `observe`), never after a rejected attempt;
   - writes each variable to `<stem>_<name>` at the output instants of the
     field, in the model's output formats, and adds its range at the end of the
     step to the field summaries (as derived fields);
   - keeps it in `states` for the next step.
   - if the variable defines `region_quantities() -> list[StateQuantity]`
     (name, region or `None` for a total, SI unit, value already summed over
     the processes), records them at the end of the step in the run manifest
     under `region_quantities` (`RegionQuantity`: study, step, physics, name,
     region, unit, value, time). Added 10/12/2026 for the lesion volume of
     `bioheat` (`∫[Ω ≥ 1] dx`), ticket `BIO_MODULE`.
4. **Not in this ADR:** stationary steps (no time, no accumulation: the
   variables are neither advanced nor written), second-order (dynamic) physics
   and fields broken by contact (refused with a clear message when a variable
   is asked for), and a variable that feeds back into the forms (perfusion
   stopped where `Ω ≥ Ω_c`): the linear stepper factorises the matrix once, so a
   coefficient that changes between steps would be silently ignored. That
   feedback needs the stepper to reassemble (or the term moved to Newton's
   residual) and gets its own decision with the perfusion models of ADR 0032.

## Alternatives considered

- **A derived field over the history** (the backend keeps every solution and
  the formulation integrates at the end): memory grows with the steps, and the
  adaptive march discards rejected attempts in place.
- **A second "physics" for Ω** with a time derivative and no spatial operator:
  a global linear system per step for a pointwise ODE, and a mass matrix that
  couples neighbouring nodes unless lumped; and the ODE's right-hand side is
  nonlinear in another field.
- **The module wraps `write` or `observe` itself**: those callbacks are
  internal to the backend; a formulation cannot reach them without the core
  publishing a hook, which is this ADR.

## Consequences

- `bioheat` gets Arrhenius damage (ADR 0032, item 5.2) without the core knowing
  biology; plasticity, cure degree and fatigue counters can use the same hook.
- The variable's values are the module's: the core only copies, writes and
  summarises them.
- Feedback of a state variable into the forms stays open (point 4).

## Author's answers

Jânio, 2026-12-11: *"sim, aceito tudo, pode seguir"*: every question above is answered with its recommendation.

## Notes

- **Feedback into the forms (11/12/2026, agent, ticket `BIO_MODULE`; pre-approval of
  2026-12-09).** Point 4 left open how a state variable feeds back into the forms. Decided
  for `bioheat`'s perfusion (option `perfusion_damage`), without touching the core: the term
  that reads the variable goes to Newton's residual, which is reassembled at every
  iteration, so nothing is factorised with a stale coefficient. The formulation builds the
  variable in `nonlinear` (it needs the function before the forms) and hands the same object
  to the backend in `state_variables`. The variable enters explicitly through the predictor
  `Ω*(t) = Ωⁿ + (t − tₙ) k(Tⁿ)`, written with the forms' time constant: the θ scheme replaces
  `t` by `tₙ` in the old level (giving `Ωⁿ`) and uses `tₙ₊₁` in the new one (the forward
  Euler value of `Ωⁿ⁺¹`, error O(Δt²) per step), so backward Euler stays order 1 and
  Crank-Nicolson order 2 (measured 1.95–1.96); plain lagging (`Ωⁿ` at both levels) would cut
  Crank-Nicolson to order 1. `advance` updates `Ωⁿ`, `k(Tⁿ)` and `tₙ` only after an accepted
  step, so a rejected adaptive attempt reuses them. Models: `exponential`,
  `f = e^(−Ω) = 1 − F_d` (default choice when feedback is wanted; Pearce 2013), and
  `stasis`, `f = [Ω < Ω_c]` with `stasis_damage` (1 by default), the threshold model compared
  by Schutt and Haemmerich (2008); `none` stays the option's default so existing models are
  unchanged. Full references: `docs/theory/bioheat.md`. Plasticity or cure models that feed
  their forms can follow the same pattern; a linear (non-Newton) path for such terms would
  need the stepper to reassemble, which is still not offered.
- **The damage between the nodes (30/12/2026, agent, tickets `STABLE_COMPARISONS` and `BIO_MODULE`).**
  The comparison of the ablation example with NGSolve found that, with elements of degree 2, the
  interpolant of the nodal `Ω` is negative in coarse cells, so `e^(−Ω)` passed 1 without a limit.
  With degree 2 or more the forms and the lesion volume now interpolate `ln Ω` and `ln k`. Compared
  on the example with degree 2 and 1 mm (converged: 89.43 °C, 675.7 mm³): before, 84.43 °C and
  591.5 mm³; `max(Ω, 0)`, 88.76 °C and 669.9 mm³; the logarithm, 88.96 °C and 679.4 mm³, and
  89.32 °C and 675.8 mm³ with 0.2 mm at the tip. The bound removes the false cooling but keeps an
  interpolant that is wrong wherever it is not negative; damage kept at the quadrature points would need a
  second field, tied to the quadrature degree of every term that reads it (the SUPG residual,
  the boundary flows), for the same pointwise ODE. The nodal values, the files and the options do not
  change, nor does anything with degree 1.
