# ADR 0042: User-defined state variables: an ODE per point, written in the model file, carried by a physics

- **Status:** Accepted (pre-approved, 2026-12-09)
- **Date:** 2026-12-11; amended 2026-12-23 (implicit coupling on a carrier that stores, see
  "Decision (author, 23/12/2026)" at the end)
- **Ticket:** `THESIS_PEF_BENCHMARK` (stage 3; the thesis case is only a validation
  benchmark, everything here is generic)

## Context

ADR 0038 gave the backend *state variables*: fields a physics accumulates from its
solution, started at the start of a transient step, advanced after every accepted
step, written and carried to the next step. Only a module could define one (the
Arrhenius damage of `bioheat`), and its note of 11/12/2026 settled how such a
variable feeds back into the forms (an explicit predictor in Newton's residual).
ADR 0041 left "ODEs per region" for later.

Many models need a pointwise ODE that no module offers and that the user should be
able to write, as the `pde` module lets them write a PDE (ADR 0026): pore density of
an electroporated membrane, cure degree, a damage or fatigue counter, a
concentration bound to a wall, a lumped chemical state. The stage 3 benchmark asks
for one of these:

```text
dN/dt = a·exp((Vm/Vep)²)·[1 − (N/N_eq)·exp(−q·(Vm/Vep)²)],   Vm = |∇V|·d,   N(x, 0) = N0
```

in one region (a thin membrane), with the region's conductivity depending on `N` and
on `|∇V|` (feedback), the rate stiff (`exp((Vm/Vep)²)` reaches 1e10 inside a pulse),
and the electric problem solved at every step (quasi-static, or electroquasistatic:
another agent adds that option, ADR 0044, so the electric physics may be a transient
first-order physics too).

The forces: rule 2 (the core knows no physics; but a user's ODE is not a physics,
it is generic mathematics, like a region integral); rule 1 (UFL only in the
infrastructure); safety (the rate is an expression of ADR 0015, never code);
units checked by `omphys validate`; same result on any number of processes;
verification (rule 6).

## Decision

1. **Where it lives: the core.** A domain value object `StateVariableSpec`
   (`omphys.domain.physics.state`), a model-file block `state_variables`, checks in
   `SimulationModel`, and an infrastructure `UserStateVariable`
   (`omphys.infrastructure.fenicsx.user_state`) that implements ADR 0038's protocol.
   Not a `pde` feature: the state must ride on any physics (an electric potential, a
   temperature, a `pde`), and the core may not import a module.
2. **The block** (`schema_version: 1`, an optional addition):

   ```yaml
   state_variables:
     <name>:
       physics: <carrier label>   # its transient steps integrate it
       regions: [..]              # default: the carrier's; zero elsewhere
       unit: <unit>               # default "1"
       initial: <value>           # constant, or {expression: ...} in space
       rate: "<expression>"       # in <unit>/s
       scheme: exponential | explicit | implicit   # default: see 5
       degree: <k>                # DG degree of the values; default: the carrier's
   ```

   The rate may read the variable, the fields the carrier sees (its own and the
   other physics') with their gradients (`norm(grad(V))`, ADR 0041), the other state
   variables, coordinates, `t`, and the model's parameters by name. Its dimension
   must be the variable's per second; the initial value's, the variable's.
   Names may not be solved fields, coordinates (all of `x, y, z, r`), `t` or
   constants.
3. **To the rest of the model a state variable is a field of its carrier.**
   Every scope that reads other physics' fields also reads the state variables
   (conditions, sources, `pde` coefficients, material tables in that variable,
   `output.region_integrals`, other rates); `solvers_of(name)` is the carrier, so the
   solve order of ADR 0018 follows (a reader is solved after or with the carrier),
   and the rate's reads of other physics are needs of the carrier. The gradient of a
   state variable is not offered.
4. **Values.** Discontinuous Lagrange elements of degree `k` on the carrier's mesh;
   the ODE is integrated at the degrees of freedom of the cells of its regions,
   the rate interpolated cell by cell, so `|∇V|` is the one of the cell and a jump of
   conductivity between regions does not leak into the membrane's values.
5. **Schemes**, from `tₙ` to `tₙ₊₁`, `uⁿ⁺¹` the solution of the accepted step:
   - `exponential`, for a rate affine in the state, `f = a − b·y`. Affinity is
     decided on the expression tree (`affine_in`), `a = f|_{y=0}` and
     `b = −∂f/∂y` by UFL (never by a difference, which would cancel when `a ≫ b·y`).
     `yⁿ⁺¹ = yⁿ + (ā − b̄yⁿ)Δt·φ₁(−b̄Δt)`, `φ₁(z) = (eᶻ − 1)/z`, `ā`, `b̄` the means of
     both ends: exact for constant coefficients, second order otherwise, bounded
     however stiff (`b ≥ 0`). The default when the rate is affine.
   - `explicit`: Heun (explicit trapezoid), second order.
   - `implicit`: trapezoidal rule, solved at every point by Newton's method with
     `∂f/∂y` from UFL (tolerance 1e-12 relative, 50 iterations, a collective failure
     check). The default when the rate is not affine.
6. **Feedback into the forms** (ADR 0038, note of 11/12/2026): in the carrier's forms
   (and those of a physics marched with it on the same mesh) the variable is the
   explicit predictor written with the forms' time constant, `τ = t − tₙ`:
   `y* = yⁿ + (aⁿ − bⁿyⁿ)τφ₁(−bⁿτ)` (exponential Euler, bounded for stiff rates) or
   `y* = yⁿ + τfⁿ`. It equals `yⁿ` at `tₙ` and is wrong by `O(Δt²)` at `tₙ₊₁`, so a
   θ scheme keeps its order and a quasi-static carrier is second order. A form
   reading it depends on time: the backend refuses it in `a` (as any time-dependent
   `a`), the `pde` module sends terms that read a state variable to Newton's residual.
   The values are advanced only after an accepted step; a rejected adaptive attempt
   reuses them. A physics solved in a later group or step reads the stored values.
   This holds whether the electric physics is quasi-static or electroquasistatic
   (ADR 0044): the state and `σ(N)` enter the same time step either way.
7. **Steps.** Transient steps (quasi-static carriers included) start, advance, write
   and keep the variables exactly as ADR 0038 does (`states["<label>:<name>"]`).
   Stationary steps keep the values (they are readable there). Refused with inertia
   and on fields broken on contact interfaces.
8. **Output** (ADR 0038, ADR 0041): `<stem>_<name>` at the output instants and its
   range in the field summaries; for these variables also the probes
   (`<stem>_<name>_probes.csv`) and, when `output.region_aggregates` lists them,
   min/max/mean over their regions at every output instant
   (`<stem>_<name>_regions.csv`, totals in `region_quantities`). Region integrals
   read them like any field (fractions above a threshold, means, totals).

## Alternatives considered

- **A `pde` with no spatial operator.** Refused by the `pde` (well-posedness), a
  global linear system per step for a pointwise equation, a mass matrix that couples
  neighbours unless lumped, and no stiff integrator. Rejected (also in ADR 0038).
- **An `electroporation` feature in `omphys-bio`.** Serves one model; the generic
  ODE serves it and the others. It may still come later, built on this (decision D3
  of the stage 3 plan).
- **A feature of the `pde` module.** Would not serve the electric or heat physics.
- **Values in the carrier's continuous space.** A gradient is discontinuous between
  cells, and a node on the membrane's border would take the rate of a neighbouring
  region. Rejected for DG.
- **Coefficients `a`, `b` from `f(0)` and `f(1)`.** Cancels catastrophically when
  `a ≫ b` (the thesis case: `a ≈ 1e19`, `b ≈ 1e-16`). Rejected for the UFL derivative.
- **An implicit (monolithic) coupling of the state into Newton's residual** (the
  update written in UFL as a function of the unknown). More robust for very stiff
  feedback, but the update lives at the degrees of freedom and Newton at quadrature
  points; left as an open question.

## Consequences

- A user writes the ODE in the model file; the benchmark's pore density, memory and
  conductivity are written as data, never as code.
- Readers of a state variable in a coupled group see the predictor; the stored
  values are those of the end of the accepted step.
- The material properties are still constants or tables (RF-08): a conductivity that
  depends on `N` *and* `|∇V|` is written today as a `pde` coefficient (`by_region`);
  for `electric_currents` it needs material properties given by expressions, a
  separate decision (open question 1).
- Verified (`modules/pde/tests/integration/test_user_state_variables.py`, serial and
  `mpirun -n 2`): `dy/dt = −ky` exact with `exponential` (1e-13), explicit order 2.09,
  implicit 2.00; a rate driven by a solved field and its gradient, order 2.00; a
  current-fed bar with `σ = σ0 + c·s`, `ds/dt = k|∇V|` (closed form), order 1.92–1.96
  in `s` and 2.07–2.13 in `V`; a stiff relaxation (`bΔt = 1e5`) in one region exact,
  the other region zero, aggregates and integrals exact; readers in the same step
  (one-way and a segregated group) see the predictor to 1e-15; a θ carrier
  (`du/dt = s`, `ds/dt = −u`) keeps order 1.02 (backward Euler) and 1.98
  (Crank-Nicolson). Unit tests of the block, the affinity check and the problems.

## Open questions (for the author)

1. **Material properties as expressions** (RF-08), so that `electric_currents` can
   take `σ = σ0 + N·c·K(|∇V|·d)` in the membrane's material: a short ADR of its own
   (the formulations would treat an expression property as they treat a table in a
   field: Newton when it reads the own field). Recommendation: yes, after ADR 0044
   lands; until then the stage 3 micro model can be written with a `pde` (identical
   equation, `by_region` coefficients).
2. **Implicit coupling** (decision 6 alternative) as an option, if the benchmark's
   explicit predictor needs steps too small inside the pulses. Recommendation: measure
   first. **Answered (12/12/2026):** it did (stage 3, 1 ns steps at the rises); the
   option `coupling: implicit` is in the addendum below.
3. **Region ODEs** (one value per region, ADR 0041 "left for later"): a variable with
   `degree: 0` on one cell per region is not the same thing; still open.

## Addendum (12/12/2026): implicit coupling as an option

Ticket `PEF_STAGE3_GENERIC_GAPS`, part 3; open question 2 measured and answered. In stage
3 of the PEF benchmark the explicit predictor of decision 6 delayed the opening of the
pores at the pulses' rise with 10 ns steps (1 ns steps were needed there): the field and
the state drive each other within a step, and the field lags by one step.

**Decision.** A state variable may ask for `coupling: implicit` (default `explicit`, the
behaviour above, unchanged), with `coupling_tolerance` (relative, default 1e-8):

1. **Fixed point over the step, not a monolithic Newton.** The carrier's forms read the
   line `y*(t) = yⁿ + (t − tₙ)·s`, `s` a DG function; each step solves the field, integrates
   the ODE with that solution (the variable's own `scheme`, nothing stored), sets `s` so the
   line ends at the new value, and solves again, until the end value changes by less than
   `coupling_tolerance` times the variable's largest value (reduced over the processes).
   The first `s` is the explicit predictor's (so a step where it is already right costs
   one extra ODE evaluation and one solve); the iterates are relaxed by Aitken's factor
   (Irons and Tuck, bounded by 2, as the segregated groups of ADR 0018), over all the
   implicit variables of the solve; 50 solves at most, then `SimulationError` (an adaptive
   step is retried smaller).
2. **Where.** `transient.integrate` wraps its stepper (`_CoupledSteps`): every step,
   Crank-Nicolson start-up half-step and adaptive attempt is iterated; the state's values
   are still advanced only after an accepted step (by the same integration, so the stored
   value is the converged one). Newton's method restarts from the last solution
   (`NewtonThetaStepper.guess`); a linear carrier restores `uⁿ` and solves again with the
   factorised matrix. In a coupled group (ADR 0018) the whole group is solved again,
   `uⁿ` kept in each member's previous level (with a member with inertia, the whole step
   from `uⁿ`). The cost is in the run manifest's notes (steps, solves, most per step).
3. **Order.** Converged, the step is the carrier's θ scheme and the state's scheme solved
   together at `tₙ₊₁`: the fully implicit step of the coupled system, so backward Euler
   is order 1, Crank-Nicolson and a quasi-static carrier order 2, with no stability limit
   from the coupling (the explicit predictor keeps the same asymptotic order, decision 6,
   but with an error constant that grows with the coupling's stiffness and a stability
   limit).

**Why not monolithic** (the alternative in the list above): the state lives at the DG
degrees of freedom and Newton at the quadrature points; writing the update in UFL as a
function of the unknown means a mixed space or a static condensation per scheme
(exponential, Heun, trapezoid with its own Newton), and the fixed point reuses the
carrier's solver as is, in single physics and in groups. It may come later if a case
needs more than a few solves per step.

**Verified** (`modules/pde/tests/integration/test_user_state_implicit_coupling.py`, serial
and `mpirun -n 2`):

- Relaxation through the field, `u = p`, `dp/dt = −k u` (`k = 4 1/s`, quasi-static linear
  carrier): implicit equals the trapezoidal rule of the coupled system,
  `((1 − z/2)/(1 + z/2))ⁿ`, to 1e-9 at every step, orders 1.97 and 2.00 against
  `exp(−kt)`, 3 solves per step; explicit at `kΔt = 2` gives `p(1) = −1` (exact 0.018).
- MMS in time on a bar (P2, exact in space), `u_t − u_xx + K u = K p + f`,
  `dp/dt = K(u − p) + g`: backward Euler (`K = 1`, Δt 0.1 to 0.025) implicit order 1.007
  and 1.004 in `u` (explicit 0.80, 0.91), 3.0–3.4 solves per step; Crank-Nicolson
  (`K = 20`, Δt 0.05 to 0.0125) implicit order 1.97 and 1.99 in `p` (explicit 1.77, 1.88),
  errors 2.3 to 2.9 times smaller than explicit, 3.8–5.6 solves per step.
- Conductivity fed back by the state (Newton in the carrier), `σ = 1 + s`,
  `ds/dt = k|∇V|`: implicit order 2.00 and 2.00 in `s` (explicit 1.92, 1.96, as accurate:
  a mild coupling), 3.0–3.3 solves per step.
- A segregated group (the carrier with a physics that reads the state) gives the single
  physics' result to 1e-6.
- Unit tests of the block (`coupling`, `coupling_tolerance` in (0, 1)).

**Cost against the explicit predictor.** Per step, 2 to 8 solves of the field instead of
one (3 to 4 in the cases above at practical steps; most at the largest steps of the
stiffest case), and one more integration of the ODE per solve. It pays where the explicit
predictor would need a step several times smaller (the relaxation, the stage 3 rise);
where the state varies little over a step the explicit predictor is as accurate and
cheaper, and stays the default.

## Note (23/12/2026): an exchange with a storing field is not conserved

Ticket `STATE_IMPLICIT_STIFF`. Decision 3 above claims "the fully implicit step of the
coupled system ... with no stability limit from the coupling". **That claim is wrong** for
an exchange, that is, when the carrier has a time derivative and its equation balances the
variable's rate `f = a(u) − b y` (source `−f`).

**Cause.** The field takes `Δt[(1−θ) fⁿ + θ f(uⁿ⁺¹, y*)]` out, by its own θ scheme; the
variable gains `yⁿ⁺¹ − yⁿ` by the scheme of decision 1, which uses the *mean* of the
coefficients at both ends (`exponential`) or the trapezoidal rule (`implicit`). The fixed
point converges, but to a step in which the two amounts differ. With backward Euler,
`a = k_f u` and `z = bΔt ≫ 1`, the exponential scheme gives `yⁿ⁺¹ → (k_f/b)(uⁿ + uⁿ⁺¹)/2`,
so the field reads the rate `k_f (uⁿ⁺¹ − uⁿ)/2`: a false inertia `k_f Δt/2` that locks the
field. The explicit predictor does the same.

**What the run does now.** For a variable that may exchange with a storing field, it adds up
at each point what the variable gained minus what the field read; in a true exchange that is
the matter created or lost. Above 5 % of the variable's largest value the run's
notes carry a `WARNING` with the size. It is not an error, because a field may read a state
without any exchange (a conductivity), where the difference means nothing. In a step taken
as two backward Euler halves (Crank-Nicolson's start-up, adaptive steps) the rate at the
middle is taken as the mean of the ends, so the size is an estimate there. No number of any run changes.

**What a fix needs** (proposed in this note, decided below). Two decisions have to change.

1. With `coupling: implicit` on a storing carrier, the variable is integrated by the
   *carrier's* rule, `yⁿ⁺¹ = yⁿ + Δt[(1−θ) fⁿ + θ f(uⁿ⁺¹, yⁿ⁺¹)]`, start-up halves included.
2. The variable is eliminated at each point inside the carrier's Newton (the monolithic
   alternative put off above), because the fixed point does not converge in the stiff case.

Both were measured with a prototype of item 1 alone (backward Euler, affine rate; not in the
code). It conserves a closed box to 3e-9 at `kΔt` 0.1 and 1, and in the hydrogen permeation
case (`benchmarks/validation/hydrogen_permeation_reference`) gives the two-species flow to all
five printed digits at `pΔt` 0.046 and 0.46 (today 0.4 to 1 % and 1.7 to 7 % off). At `pΔt = 46` and
in the box at 46 and 1000 the fixed point does not settle in 50 solves and the run stops.

The price: the variable's `scheme` is ignored there; with backward Euler a variable that is
order 2 today, where nothing is exchanged, falls to order 1; Crank-Nicolson conserves but
oscillates for `z ≫ 1`. Alternative: keep the variable's scheme and give the field the
increment `(yⁿ⁺¹ − yⁿ)/Δt` as its source, which needs the model to declare the exchange
instead of writing the rate twice.

## Decision (author, 23/12/2026): the variable takes the carrier's rule and is solved with it

Ticket `STATE_IMPLICIT_STIFF`. With `coupling: implicit` on a carrier with a time derivative:

1. **The rule.** The variable is integrated by the scheme of the *step*,
   `yⁿ⁺¹ = yⁿ + Δt[(1−θ) fⁿ + θ f(uⁿ⁺¹, yⁿ⁺¹)]`, for every solve: Crank-Nicolson's start-up
   halves and the attempts of adaptive steps included. What the field's equation takes out
   through `f` is what the variable gains.
2. **Eliminated, not iterated.** The rule is solved for `yⁿ⁺¹` at every point inside the
   carrier's forms (`state_elimination.py`), which read
   `y*(t) = yⁿ + (t − tₙ)(ŝ + G⁻¹ r)`, with `ŷ = yⁿ + Δt ŝ` a frozen estimate,
   `r = (1−θ) fⁿ + θ f(u, ŷ) − ŝ` and `G = I − Δt θ ∂f/∂y`: one Newton iteration of the
   rule, in UFL, at the quadrature point.
   - A rate affine in the variables is solved exactly from `ŷ = yⁿ`.
   - For any other, `ŷ` is solved at the variable's degrees of freedom before every residual
     evaluation, so at the quadrature points the error is the square of the
     interpolation's.
   - The derivative with `ŷ` frozen is that of the implicit function, so Newton's tangent is
     consistent in both cases. This answers the objection of "Why not monolithic" (the state
     at the DG points, Newton at the quadrature points) without a mixed space.
   - Implicit variables that read each other, also of other physics solved together on the
     same mesh, are one small system per point, with `G` factorised symbolically.
3. **Where.** Single physics (a linear one is then solved by Newton's method), coupled groups
   with both strategies, periodic conditions, events, repeated windows of a co-simulation.
   Inertia and a carrier broken on contact interfaces stay refused, as before; a broken field
   of the same group (ADR 0020) may read the variable.
4. **What it replaces.** The addendum of 12/12/2026 (fixed point, the variable's own scheme)
   holds from now on only for a **quasi-static** carrier, which stores nothing to conserve.
   Its decision 3 is withdrawn for the others.
5. **The price.**
   - The variable's `scheme` and `coupling_tolerance` are not used there; the run notes a
     `scheme` that was given.
   - With backward Euler the variable is order 1, also where nothing is exchanged (the
     schemes of decision 5 are order 2).
   - Crank-Nicolson conserves but oscillates where the rate constant times the step is much
     larger than 1.
   - A linear carrier takes Newton's method, two residuals and one factorisation per step,
     instead of one factorisation for all of them.
6. **`explicit` stays the default**, with the same numbers bit for bit and the warning, which
   now advises `coupling: implicit`.

**What is conserved.** The field integrates the exchange at the quadrature points and the
variable keeps nodal values. With a rate linear in the field and the variable of the
field's degree they are the same function and the exchange is conserved to the solver's
tolerance. Otherwise they differ by the interpolation's error, whatever the step. The run adds
up that difference and writes the same `WARNING` when it passes 5 % of the variable's largest
integral: measured, not foreseen, so a model that conserves says nothing.

*Note (2026-12-24, `STATE_NODAL_EXCHANGE`):* the exchanges written in the sources of the fields are now
integrated at the nodes of the variable, so they are conserved for any rate; the cases left out
are warned from 1 % instead of 5 %. See the note in ADR 0061, item 6.

**What changes for models that already use `coupling: implicit`** on a carrier with a time
derivative. Closed box, `u' = −k(u − y)`, `y' = k(u − y)`, six steps from `u = 1, y = 0`
(`u + y` must stay 1; `y` tends to 0.5):

| `kΔt` | Scheme | `y` before | `y` now | `u + y` before | `u + y` now |
| --- | --- | --- | --- | --- | --- |
| 0.01 | backward Euler | 0.0566 | 0.0560 | 1.0006 | 1 |
| 0.1 | backward Euler | 0.358 | 0.333 | 1.034 | 1 |
| 0.7 | backward Euler | 0.661 | 0.497 | 1.32 | 1 |
| 2 | backward Euler | 0.865 | 0.500 | 1.73 | 1 |
| 0.1 | Crank-Nicolson | 0.352 | 0.347 | 1.008 | 1 |
| 0.7 | Crank-Nicolson | 0.590 | 0.500 | 1.18 | 1 |
| 2 | Crank-Nicolson | 0.773 | 0.500 | 1.55 | 1 |

An exchange was therefore off by the order of `kΔt`, and is now right. Where nothing is
exchanged and the scheme is backward Euler the variable *loses* accuracy, from order 2 to order
1: in the manufactured solution at a rate of 2/s and steps of 0.05 s its error goes from 0.2 % to
2 %. Use Crank-Nicolson, or shorter steps, there. Quasi-static carriers, `explicit` and models
without state variables are bit for bit the same (19 models: explicit with every `scheme`,
fixed and adaptive steps, a group, a quasi-static carrier with both couplings, no variable).

**Verification** (`modules/pde/tests/integration/test_user_state_elimination.py`,
`test_user_state_exchange_balance.py`, `test_user_state_implicit_coupling.py`; serial and 2
processes):

- **The rule**: against scalar arithmetic, rates affine, Langmuir and quadratic, both schemes,
  `kΔt` 0.3, 46 and 10⁴: equal to 1e-8. Box at `kΔt` 0.1, 1, 46 and 1000: `u + y` constant to
  1e-13 (the four cases that were expected failures).
- **In space**: affine rate with gradients, P1 and P2, constant to 1e-9; Langmuir 2.6e-3,
  6.5e-4 and 1.6e-4 on three meshes (order 2). A cell-wise variable under a steep field: 73 %
  lost, 74 % in the warning.
- **Marching**: adaptive steps, an event that switches the exchange on, repeated windows of a
  co-simulation (counted once), a capacity that reads the variable.
- **Groups**: two fields that feed one variable, affine and quadratic, and a group with a
  quasi-static member: segregated and monolithic agree to 1e-9 or better and conserve.
  Periodic sides: 1e-9 when affine, the interpolation's error when not.
- **Order in time** of the manufactured solution: backward Euler 1.00 and 1.00;
  Crank-Nicolson at a rate of 20/s 1.96 and 1.98 (steps 0.0125 to 0.003 s), with errors
  about 1700 times smaller than with `explicit`.
- **Hydrogen permeation** (`hydrogen_permeation_reference`, 0.5 s steps): the two-species flow
  to all ten printed digits at `pΔt` 0.046, 0.46 and 46, and to 1.4e-9 of the steady flow at
  4.6e7, where it was 1e-59. The full trapping rate, on which the two-species model stalls,
  runs too.

**Cost.** Median CPU time of a step on a unit square, `k = 1/s`, steps of 0.1 s, one process, on a
machine in use: only the ratio to `explicit` of the same series is given. The exchange is written in the field's
source, so every case uses Newton's method:

| Rate, mesh size | `implicit` now / `explicit` | `implicit` before / `explicit` |
| --- | --- | --- |
| affine, 0.05 m | 0.91 (33 ms) | 1.8 (71 ms) |
| Langmuir, 0.05 m | 1.11 (29 ms) | 2.2 (50 ms) |
| affine, 0.0125 m | 0.88 (382 ms) | 2.4 (550 ms) |

One solve of the field per step instead of the two or more of the fixed point: the step costs
about what `explicit`'s does. Where `explicit` leaves the field's equation linear, `implicit`
costs more, by item 5.

## Note (31/12/2026): negative between positive nodes

With elements of degree 2 or more, the interpolant of a steep variable that is positive at its nodes is
negative between them, and an expression such as `exp(-dose)` then has no bound (ticket
`STATE_STEEP_NOTE`). The run notes it as a `WARNING`, and changes no result. After every accepted step the
variable is evaluated at quadrature points of its cells (`below_nodes.py`). The note comes when the lowest
value passes below zero by 0.1 % of the largest nodal value or, without a unit, by 0.01. The second limit
is needed: in the slab of the how-to a dip of -17.6 beside a largest value of 3e4 (0.06 %) costs 28 K, and one of -187 costs 57 K.
Not noted: a variable that was ever negative at a node, one that no expression reads between its
nodes (the sources that `coupling: implicit` integrates at the nodes), and a `maximum`.

When Newton's method fails and ends the run, its error names the variable in the same words
(`state_failure.py`, ticket `STATE_NEWTON_MESSAGE`). Only a measured fault is named: such a negative value,
or one that is not finite, in a variable that the failed equations read. What is looked at does not depend on
the failed iterates: the predictor at the end of the step or, for `coupling: implicit` on a carrier that stores
and for a `maximum`, the values at its start. A run that does not fail does no extra work.
