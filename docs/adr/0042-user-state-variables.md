# ADR 0042: User-defined state variables: an ODE per point, written in the model file, carried by a physics

- **Status:** Accepted (pre-approved, 2026-12-09)
- **Date:** 2026-12-11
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
   first.
3. **Region ODEs** (one value per region, ADR 0041 "left for later"): a variable with
   `degree: 0` on one cell per region is not the same thing; still open.
