# ADR 0028: Second-order time steps by the generalized-α method and eigenvalue studies by SLEPc shift-and-invert, both built from the forms the formulations already return

- **Status:** Accepted (Jânio, 2026-12-09)
- **Date:** 2026-12-09

## Context

RF-21 (`docs/explanation/architecture.md`) asks for "stationary, transient
(fixed and adaptive step) and eigenvalue" studies; the first two exist (ADR
0013, ADR 0023), eigenvalues do not. The solid mechanics module (`omphys-solid`,
PR #82, ticket `SOLID_MECHANICS_MODULE`) is stationary only: its formulation's
`mass` refuses transient steps with "transient (elastodynamics) and natural
modes come later", and the ticket lists both as missing. ADR 0026 (generic PDE,
proposed) writes the coefficient form with a term `e_a ∂²u/∂t²` and an
eigenvalue mode, and defers both "to their own ADRs, with mechanics" (its
question 7). This ADR is that decision, for both families:

- **Second-order time:** `M ü + C u̇ + K u = f(t)`. Elastodynamics first (the
  solid module, with `M` from the density), later wave-type equations of
  `omphys-pde` (`e_a ≠ 0`) and, if ever wanted, acoustics in the time domain.
- **Eigenvalue studies:** `K φ = λ M φ` with the same `K` and `M`. For a
  second-order physics `λ = ω²` gives natural frequencies and mode shapes
  (an *eigenfrequency* study in commercial suites); for a first-order physics (heat, species,
  `pde` with `d_a`) `λ` is a decay rate in 1/s (an *eigenvalue* study in commercial suites),
  whose inverse is a time constant.

What the code offers today:

- **Formulation contract (ADR 0013):** `stationary(context, setup)` returns
  `LinearForms` (`a`, `L`, Dirichlet conditions, space); `mass(context, setup,
  space)` the form multiplying ∂u/∂t; `nonlinear` the Newton residual;
  `boundary_quantities` and `derived_fields` the outputs. The backend owns the
  time scheme (`ThetaStepper`, `NewtonThetaStepper` in
  `core/src/omphys/infrastructure/fenicsx/transient.py`), the outputs and the
  manifest. The generalized eigenproblem needs exactly `a` (stiffness) and a
  mass form; the second-order scheme needs those plus a damping form.
- **Study domain:** `Study` is a sequence of `Stationary | Transient` steps,
  each starting from the previous result (`domain/study/study.py`); a transient
  step has `span`, `scheme` (`backward_euler`, `crank_nicolson`), `output_every`
  and the optional `adaptive` mapping of ADR 0023 (step doubling, elementary
  controller, output instants hit exactly). Its docstring already says
  "Eigenvalue steps (RF-21) come later."
- **Initial values:** `physics.<label>.initial: {<field>: value}` (constant,
  expression or table, ADR 0015), required for a transient physics unless a
  previous step solves it (`domain/model.py`). Vector fields are written by
  component elsewhere (`traction_x`, `displacement_r`).
- **Coupling (ADR 0018):** segregated groups iterate inside each time step;
  monolithic blocks come in phase 3. **Sub-domains (ADR 0025):** a physics may
  live on a sub-mesh.
- **Environment:** `environment.yml` lists `fenics-dolfinx=0.11`, `mpich`,
  `petsc4py`; SLEPc is not listed, but `conda-lock.yml` pins `slepc 3.25.2` and
  `slepc4py 3.25.2` (linux-64) as **dependencies of `fenics-dolfinx 0.11.0`**,
  next to `petsc 3.25.6`. In the WSL environment `import slepc4py` works:
  `slepc4py 3.25.2, petsc4py 3.25.6, dolfinx 0.11.0, SLEPc (3, 25, 2)`.

The forces: the formulation contract must not change for modules that do not
opt in (rule 2: the core knows no concrete physics); the domain stays pure
Python, PETSc and SLEPc only in the infrastructure, imported inside functions
(rule 1); the YAML stays `schema_version: 1` (only additions); every physics is
verified by MMS and analytical solutions (rule 6), now also in time and for
spectra; same results on any number of processes (RF-24); units explicit
(frequencies in Hz in the manifest, decay rates in 1/s).

### How comparable tools do it

As recalled from the manuals, not re-read page by page for this ADR (the
reference code installed on this machine can confirm the commercial-suite items
before acceptance):

- **Commercial multiphysics suites** (their structural mechanics and general
  reference manuals): study types *eigenfrequency* (solid, acoustics; reports
  frequencies, by default six around a shift, with mass-normalised or max-normalised modes),
  *eigenvalue* (other physics), *time dependent* whose solver offers BDF and
  the generalized-α method, the latter used for structural dynamics;
  damping as a sub-node of the material model (Rayleigh: mass and stiffness
  coefficients, or two frequency–damping-ratio pairs; loss factor in the
  frequency domain); prestressed eigenfrequency and linear
  buckling studies chain a stationary step with an eigenvalue step.
- **Code_Aster:** `DYNA_VIBRA` (Newmark, HHT, generalized-α among others),
  `CALC_MODES` with shift-and-invert Lanczos/IRAM and a frequency band, mass
  normalisation and modal participation factors; Rayleigh damping via
  `AMOR_ALPHA`/`AMOR_BETA` on the material.
- **FEniCSx demos and community practice:** SLEPc through `slepc4py` with
  `EPS` + `ST` shift-and-invert, MUMPS LU, `GHEP`; Dirichlet rows assembled with
  `diag=1` in the stiffness and `diag=0` in the mass, which sends the spurious
  eigenvalues of the constrained rows to infinity; elastodynamics written with
  the generalized-α update formulas on top of the assembled forms.
- **Literature:** Newmark (1959); Hilber, Hughes and Taylor (1977); Chung and
  Hulbert (1993), generalized-α with one parameter, the spectral radius at
  infinity `ρ∞ ∈ [0, 1]`, second order and unconditionally stable for every
  `ρ∞`; Zienkiewicz and Xie (1991), a local error estimate for Newmark from the
  change of acceleration; Hughes, *The Finite Element Method* (2000), ch. 9
  (energy of Newmark, Rayleigh damping); Strang and Fix (eigenvalue errors of
  order `h^{2p}`).

### Feasibility (2026-12-09, WSL environment, dolfinx 0.11.0, SLEPc 3.25.2, serial unless noted)

Two standalone scripts (not in the repository) assembled the stiffness and
mass with `dolfinx.fem.petsc.assemble_matrix` and solved with `slepc4py`
(`GHEP`, shift-and-invert, target 0, MUMPS LU). The shared WSL was running
another agent's integration tests at the time, so timings are indicative only.

**Natural frequencies.** Steel (E = 200 GPa, ρ = 7850 kg/m³).

- Axial bar, 1 m, fixed–free, 1D scalar, exact `f_j = (2j−1)/(4L) √(E/ρ)` =
  1261.886, 3785.658, 6309.431 Hz. Relative error of modes 1, 2, 3:

  | elements | P1 | P2 |
  | --- | --- | --- |
  | 10 | 1.0e-3, 9.3e-3, 2.6e-2 | 4.2e-7, 3.4e-5, 2.6e-4 |
  | 20 | 2.6e-4, 2.3e-3, 6.4e-3 | 2.6e-8, 2.1e-6, 1.6e-5 |
  | 40 | 6.4e-5, 5.8e-4, 1.6e-3 | 1.7e-9, 1.3e-7, 1.0e-6 |
  | 80 | 1.6e-5, 1.5e-4, 4.0e-4 | 1.0e-10, 8.4e-9, 6.5e-8 |

  Rates 2.00 (P1) and 3.97–4.00 (P2): the expected `h^{2p}` of eigenvalues.
- Dirichlet rows: with `diag=1` in both K and M the solver returns a spurious
  `ω² = 1` (0.16 Hz) as the *lowest* eigenvalue, closest to the target; with
  `diag=0` in M it is gone (the four lowest are the physical ones).
- Free–free bar (no Dirichlet condition, singular K): target 0 and target
  −1e4 rad²/s² both returned the rigid mode (`|ω²|` < 1e-6) and 2526.4 Hz for
  the first elastic mode (P1, 20 elements; exact 2523.8 Hz). Target 0 relies on
  MUMPS factorising a singular matrix; a small negative shift does not.
- Cantilever 1 m × 50 mm × 50 mm, clamped, 40×2×2 hexahedra P2, 6075 degrees
  of freedom: first two (equal, square section) bending modes 40.81 Hz, +0.107 %
  from Euler–Bernoulli (40.77 Hz); second bending 252.86 Hz, −1.0 % (shear and
  rotary inertia at L/h = 20). Assembly 0.57 s (including JIT), eigensolve
  0.46 s for six modes. With `mpirun -n 2`: the same six frequencies to the
  printed digits (eigensolve 3.4 s, on the loaded machine).

**Second-order time.** The same bar, P2, 40 elements; the initial displacement
is the discrete first mode (0.1 mm amplitude), zero velocity, so the
semi-discrete solution is exactly `φ_h cos(ω_h t)` and the error measures the
time scheme alone (an SDOF in modal coordinates). Update formulas of Chung and
Hulbert on the assembled K and M (the march itself in NumPy on the free
degrees of freedom); error at t = 2.25 periods (a zero crossing), relative to
the amplitude:

| scheme | Δt = T/20 | T/40 | T/80 | T/160 | rates |
| --- | --- | --- | --- | --- | --- |
| Newmark average acceleration (β = 1/4, γ = 1/2) | 1.1e-1 | 2.9e-2 | 7.3e-3 | 1.8e-3 | 1.98, 2.00, 2.00 |
| generalized-α, ρ∞ = 1 | 1.1e-1 | 2.9e-2 | 7.3e-3 | 1.8e-3 | 1.98, 2.00, 2.00 |
| generalized-α, ρ∞ = 0.8 | 1.2e-1 | 3.1e-2 | 7.7e-3 | 1.9e-3 | 1.98, 2.00, 2.00 |
| generalized-α, ρ∞ = 0.5 | 1.7e-1 | 4.3e-2 | 1.1e-2 | 2.7e-3 | 1.95, 1.99, 2.00 |
| Newmark γ = 0.6, β = 0.3025 | 1.1e-1 | 3.4e-2 | 1.1e-2 | 3.7e-3 | 1.67, 1.64, 1.53 (→ 1) |

A first measurement at t = 2 periods (a crest of the cosine) gave rates of 4:
there the phase error enters only at second order. **The verification must
sample the error away from crests** (or over the whole history).

Energy `½ vᵀMv + ½ uᵀKu` after 10 periods, Δt = T/40:

| scheme | first mode as initial state | released uniform strain (all modes) |
| --- | --- | --- |
| average acceleration, and generalized-α ρ∞ = 1 | +1.6e-14 | +2.3e-13 (ρ∞ = 1: +3.2e-13) |
| generalized-α ρ∞ = 0.9 | | −3.2e-2 |
| generalized-α ρ∞ = 0.8 | −3.3e-4 | −6.2e-2 |
| generalized-α ρ∞ = 0.5 | −8.9e-3 | −1.5e-1 |

Rayleigh damping (stiffness-proportional, 2 % of critical on the first mode),
average acceleration, Δt = T/160, t = 2T: error 5.9e-5 against
`e^{−ζωt}(cos ω_d t + ζω/ω_d sin ω_d t)`; amplitude ratio 0.77777 against
`e^{−ζωt}` = 0.77777.

Zienkiewicz–Xie local error estimate `Δt² |β − 1/6| ‖a_{n+1} − a_n‖∞` for one
average-acceleration step from the exact state: estimate / true local error =
1.10 (Δt = T/20), 1.04 (T/40), 1.02 (T/80). (That was one starting state; from a
crest of the mode the implementation measures 0.51, see the PR 6 note: the estimate is
0.5–1 times the true local error, not "within 10 %".)

Conclusion: SLEPc is already in the locked environment and works in serial and
with two processes; frequencies converge at `h^{2p}`; generalized-α on the
assembled forms gives second order, exact energy conservation at ρ∞ = 1 and
controlled high-frequency dissipation below it; a one-solve error estimate is
accurate to a few percent.

## The equations

For a physics whose formulation offers a mass form `m(ü, v)` (inertia),
optionally a damping form `c(u̇, v)`, and the stationary bilinear form `a(u, v)`
and right-hand side `L(v; t)`:

```text
M ü + C u̇ + K u = F(t),   u(0) = u₀,  u̇(0) = v₀   (on the free degrees of freedom)
```

**Generalized-α** (Chung and Hulbert 1993), with `x_{n+1−α} = (1−α) x_{n+1} +
α x_n`:

```text
M a_{n+1−αm} + C v_{n+1−αf} + K u_{n+1−αf} = F(t_{n+1−αf})
u_{n+1} = u_n + Δt v_n + Δt² ((½ − β) a_n + β a_{n+1})
v_{n+1} = v_n + Δt ((1 − γ) a_n + γ a_{n+1})
αm = (2ρ∞ − 1)/(ρ∞ + 1),  αf = ρ∞/(ρ∞ + 1),  γ = ½ − αm + αf,  β = ¼ (1 − αm + αf)²
```

One linear solve per step, for `a_{n+1}`, with the effective matrix
`(1−αm) M + (1−αf) γ Δt C + (1−αf) β Δt² K` (constant for a fixed step). The
initial acceleration solves `M a₀ = F(0) − C v₀ − K u₀`. With `ρ∞ = 1` the
method is the (midpoint form of the) average-acceleration Newmark rule; Newmark
itself is `αm = αf = 0` with free β, γ.

**Rayleigh damping:** `C = α_M M + β_K K`, modal damping ratio
`ζ(ω) = α_M/(2ω) + β_K ω/2`.

**Eigenvalue problem:** `K φ = λ M φ`. Second-order physics: `λ = ω²`,
`f = ω/(2π)` in Hz. First-order physics: `u = φ e^{−λt}`, `λ` in 1/s, time
constant `1/λ`. Homogeneous conditions (Dirichlet values and loads are
ignored, as in commercial suites), Robin terms kept in `K`.

## Options

### T. Second-order time integrator

- **T1. Newmark-β with user β, γ.** Classical, average acceleration is
  energy-conserving and second order; any γ > ½ for dissipation drops to first
  order (measured above: 1.53 and falling).
- **T2. HHT-α.** Second order with dissipation, one parameter α ∈ [−⅓, 0];
  a special case of T3.
- **T3. Generalized-α (Chung–Hulbert), one parameter ρ∞.** Second order for
  every ρ∞, ρ∞ = 1 is average acceleration (energy-conserving, measured
  3e-13), smaller ρ∞ damps the high, mesh-dependent frequencies and hardly the
  low ones (measured: ρ∞ = 0.8 loses 3.3e-4 of the first mode's energy in 10
  periods but 6.2e-2 of a rough state's). Also offered by commercial suites and
  Code_Aster for structural dynamics.
- **T4. Explicit central difference.** Needs a lumped mass and a CFL step;
  suited to impact and wave propagation, not to the structural loads Omphys
  targets first. Out of scope.
- **T5. First-order rewrite** (`u̇ = v`, θ scheme on `(u, v)`): reuses the
  existing stepper, but doubles the unknowns, Crank–Nicolson is undamped and
  backward Euler kills the physics (artificial damping of order Δt).

### E. Eigenvalue solver

- **E1. SLEPc `EPS`, `GHEP`, shift-and-invert, MUMPS LU** (the FEniCSx
  practice): the k eigenvalues closest to a target, robust for the lowest
  modes, parallel. Already in the locked environment.
- **E2. SciPy `eigsh`** on assembled matrices: serial only, a gather of the
  matrix, no MPI (RF-24).
- **E3. Krylov–Schur without spectral transformation:** converges to the
  largest eigenvalues, useless for the lowest modes.
- **E4. LOBPCG with an AMG preconditioner:** scales better for very large
  3D problems with many modes; a later option behind the same YAML (SLEPc
  offers it as `EPSLOBPCG`).

### D. Dirichlet rows

- **D1. `diag=1` in K, `diag=0` in M:** spurious eigenvalues at infinity,
  never found by shift-and-invert near a finite target (measured).
- **D2. `diag=1` in both:** spurious `λ = 1` in SI (0.16 Hz) for every
  constrained degree of freedom, right where low targets look (measured).
- **D3. Eliminate the constrained rows** (restrict to the free dofs, e.g. a
  sub-matrix): exact, but a new index set and copies in parallel; D1 gives the
  same spectrum at no cost.

### W. How the formulation provides M and C

- **W1. Reuse `mass`** (already the form multiplying the highest time
  derivative, ADR 0013) and declare the time order of each field in the
  domain: `FieldVariable.time_order` (1 default, 2 for displacement). Add one
  optional method `damping(context, setup, space)` returning the form of a
  physics-specific damping (Rayleigh is the backend's, from `mass` and `a`).
- **W2. New `inertia` method** next to `mass`: explicit, but two methods with
  the same shape and a physics would need both for a first-order-plus-inertia
  system that does not exist yet.

### S. Study syntax for eigenvalues

- **S1. One step type `eigenvalue`**, whose result is shown as frequencies for
  second-order physics and decay rates for first-order ones.
- **S2. Two types, `eigenfrequency` and `eigenvalue`,** as in commercial suites: the
  name says what comes out (Hz or 1/s); the step refuses a physics of the
  wrong time order with a message naming the other type.

## Decision

Adopt **T3 + E1 + D1 + W1 + S2**, in steps (PR plan below).

### 1. Domain

- `FieldVariable` gains `time_order: int = 1` (1 or 2; frozen value object,
  default keeps every existing physics unchanged). `DISPLACEMENT` in
  `omphys-solid` becomes `time_order=2`; a `pde` field (ADR 0026) gets 2 when
  its equation has `inertia` (`e_a`) and is not zero.
- `TimeScheme` gains `GENERALIZED_ALPHA`; `Transient` gains
  `spectral_radius: float = 0.8` (ρ∞ in [0, 1], used only by second-order
  fields). A transient step with a second-order field and a first-order
  scheme uses generalized-α for that field and the θ scheme for the others
  (segregated coupling, ADR 0018); the manifest names the scheme of each
  physics.
- `Eigenfrequency` and `Eigenvalue` steps (frozen dataclasses, `Step` becomes
  their union with `Stationary | Transient`): `modes: int = 6`, `around:
  Quantity` (target; Hz for `Eigenfrequency`, 1/s for `Eigenvalue`, default 0),
  `normalization: "mass" | "max"`, `physics`, `solver`. Pure value objects;
  validation in the domain (`modes ≥ 1`, dimension of `around`, every solved
  physics of the right time order, no nonlinear physics unless linearized
  around the previous step, see §5).
- Rayleigh damping is a physics setting (it describes the material response,
  as in commercial suites), not a study setting: `physics.<label>.damping: {rayleigh:
  {mass: 1.2 1/s, stiffness: 2e-5 s}}` or `{rayleigh: {ratios: [{frequency:
  10 Hz, ratio: 0.02}, {frequency: 100 Hz, ratio: 0.02}]}}`, which the domain
  converts to the two coefficients. Per region only after material
  expressions (ADR 0015 out of scope).

### 2. Model file (still `schema_version: 1`)

```yaml
physics:
  solid:
    type: solid_mechanics
    discretization: {degree: 2}
    damping: {rayleigh: {mass: 0 1/s, stiffness: 2e-5 s}}
    initial:
      displacement_z: 0 m                    # by component; omitted components are 0
      velocity_z: {expression: "0.1[m/s]*x/1[m]"}

studies:
  modes:
    steps:
      - type: eigenfrequency
        modes: 6                             # default 6
        around: 0 Hz                         # target of shift-and-invert; default 0
        normalization: mass                  # mass (φᵀMφ = 1, default) or max (max |φ| = 1)
  impact:
    steps:
      - type: transient
        span: {end: 20 ms, step: 0.1 ms}
        scheme: generalized_alpha            # default for second-order fields
        spectral_radius: 0.8                 # ρ∞; 1 = no numerical dissipation
        adaptive: {tolerance: 1e-4}          # ADR 0023, unchanged syntax
  decay:
    steps:
      - type: eigenvalue                     # heat, species, first-order pde
        modes: 4
```

- **Initial values.** `displacement` as today; `velocity` is an
  initial-only quantity a second-order field declares (unit of the field per
  second; components named like the field's). Both default to zero when no
  previous step solves the field (the rest state is the natural start of a
  dynamic analysis, unlike a temperature, which has no natural zero); a
  previous stationary step gives the displacement (static preload, then
  release), a previous dynamic step both. The initial acceleration is
  computed, never given.
- **Output.** The XDMF of a dynamic step holds `displacement`, `velocity` and
  `acceleration` at the output instants (the stepper has them for free);
  probes may sample all three. The engine section of the manifest adds per
  physics the scheme, ρ∞, and at the output instants the kinetic and strain
  energies (J; J/m in plane 2D) and the work of the loads, so a user can check
  the energy balance.

### 3. Second-order stepper (infrastructure)

- `GeneralizedAlphaStepper` in `core/.../fenicsx/transient.py`, next to
  `ThetaStepper`: it builds `M` from `mass`, `K` from `stationary`'s `a`, `C`
  from `damping` and the Rayleigh coefficients, and assembles `F(t)` from `L`
  at `t_{n+1−αf}`; the effective matrix is factorised once per step size (the
  same cache as ADR 0023 point 7). Dirichlet conditions in time: the
  acceleration of a constrained dof is the second derivative of the imposed
  value (by finite difference of the expression at three instants, exact for
  polynomials of degree 2), so `u` follows the imposed value to the scheme's
  order.
- **Nonlinear** second-order physics (hyperelasticity, later) use the same
  update with Newton on `a_{n+1}`; the residual is `N(u)` at `u_{n+1−αf}`.
  Not in the first PRs.
- **Adaptive step (ADR 0023).** Same YAML, same controller (`p = 2`, exponent
  1/3), same output-instant rule; the error estimate is the Zienkiewicz–Xie
  estimate `Δt² |β − 1/6| ‖a_{n+1} − a_n‖` (one solve per attempt instead of
  step doubling's three; of the order of the true local error: 0.5–1 times it, see
  the PR 6 note), as a
  relative error over the displacement with `absolute_tolerance` in metres.
  Changing the step needs a new factorisation, so the "keep the step within
  [1, 1.25)" rule matters more here.
- **Parallel:** PETSc vectors and matrices only; energies and norms reduced
  with `MPI_SUM`/`MPI_MAX`; no gathers.

### 4. Eigenvalue step (infrastructure)

- `EigenSolver` port in `application/ports` (a `Protocol`), implemented by a
  SLEPc adapter in `infrastructure/fenicsx/eigen.py`, importing `slepc4py`
  inside its functions. It assembles `K = a` with `diag=1` and `M = mass` with
  `diag=0` on homogeneous Dirichlet conditions (D1), then `EPS` with `GHEP`,
  `ST` shift-and-invert at the target (`(2π f)²` for `around` in Hz), `KSP
  preonly` + MUMPS LU, `nev = modes`, tolerance 1e-10. The default target is
  a small negative shift (−1e-6 of the largest diagonal ratio of K to M,
  computed), not 0, so free bodies (singular K, rigid modes at 0) factorise
  without relying on MUMPS' null pivots.
- **Modes.** Sorted by eigenvalue; rigid-body modes (|λ| below 1e-8 of the
  largest returned) reported as 0 Hz and labelled `rigid` in the manifest.
  Mass normalisation `φᵀMφ = 1` by default (needed for modal mass and
  participation factors later); `max` for display. Sign fixed so that the
  largest-magnitude component is positive (same output on any number of
  processes). Repeated eigenvalues (symmetric parts) give a basis of the
  eigenspace that may differ between runs and process counts: tests compare
  frequencies and eigenspaces (projections), never single vectors.
- **Output.** One XDMF per eigenvalue step, a "time series" whose time value is
  the **mode number** (1, 2, …), not the frequency (repeated frequencies would
  give equal times and ParaView would drop one); the manifest lists, per mode,
  the eigenvalue in SI, the frequency in Hz (eigenfrequency) or the decay rate
  in 1/s and the time constant in s (eigenvalue), and the converged relative
  residual `‖Kφ − λMφ‖/‖λMφ‖`. Derived fields (von Mises of a mode shape) are
  written only on request (they scale with the arbitrary normalisation).
- Unconverged modes (fewer than requested) are a warning in the run summary
  and the manifest, not an error, as with SLEPc's own `nconv`.

### 5. What eigenvalue steps accept

- Linear physics: `K` and `M` from the forms as they are. Loads, Dirichlet
  values and sources independent of the field are ignored (homogeneous
  problem); Robin terms (convection, spring supports) stay in `K`.
- Nonlinear physics: linearized around the previous step's solution (Newton's
  Jacobian), which is also how prestressed modes work (§6). Refused in the
  first PRs with a message naming the plan.
- Coupled physics: only uncoupled steps at first; a monolithic eigenproblem of
  a coupled group (piezoelectric modes, fluid–structure) waits for the
  monolithic blocks of ADR 0018.
- Axisymmetric solids give only the axisymmetric modes (circumferential
  number 0); the manifest says so. Plane stress and strain give in-plane modes
  only.

### 6. Future, out of scope here

- **Prestressed eigenfrequencies and linear buckling:** a stationary step,
  then an eigenvalue step on `K + K_σ` (geometric stiffness from the
  stationary stress) for modes, or `K φ = −λ K_σ φ` for the critical load
  factor (a *linear buckling* study). Needs the geometric stiffness form
  (`omphys-solid`, nonlinear kinematics); the step syntax adds `prestress:
  previous` and a `type: buckling` step. Own ADR note when hyperelasticity
  arrives.
- **Damped (complex) modes:** quadratic eigenproblem with C, SLEPc `PEP`.
- **Frequency-domain (harmonic) response and modal superposition:** complex
  PETSc builds or real 2×2 block systems; their own ADR.
- **Explicit dynamics** (T4) and lumped mass.
- **Modal participation factors and effective modal mass** (direction-wise):
  cheap once modes are mass-normalised; a follow-up PR when a user asks.

## Verification plan

Rule 6 for every new path; each test serial and with `mpirun -n 2`.

1. **Spectra, analytical.** Axial bar fixed–free and fixed–fixed (1D, 3D on
   rollers): frequencies to the `h^{2p}` rates measured above (P1 2.0, P2 4.0;
   test asserts > 1.9 and > 3.8). Cantilever 3D and plane stress against
   Euler–Bernoulli (P2, within 0.5 % for L/h ≥ 20) and Timoshenko for the
   higher modes. Free–free bar: rigid mode at 0 Hz and the first elastic mode.
   Heat `eigenvalue`: slab with fixed temperatures, `λ_n = α (nπ/L)²`, and
   with convection (roots of the transcendental equation, Biot number).
2. **Dirichlet handling:** no eigenvalue near 1 rad²/s² in a clamped problem
   (regression for D2).
3. **Mode shapes:** the first mode of the bar against `sin((2j−1)πx/(2L))`
   after normalisation; repeated modes compared as subspaces.
4. **Time order, exact semi-discrete solution.** Initial state = a discrete
   mode from the eigenvalue step: the error against `φ_h cos(ω_h t)` measures
   only the integrator; error at a non-crest instant (t = 2.25 T); expected
   order 2.0 for generalized-α (every ρ∞), 1 for Newmark with γ > ½. Ties the
   two halves of this ADR together.
5. **MMS in space and time:** manufactured `u(x, t) = sin(πx) sin(ωt) + …`
   with the body force computed from it, refined in Δt with fine h (order 2 in
   time) and in h with small Δt (orders p+1 in L2 as in the stationary MMS).
6. **1D wave (d'Alembert):** a smooth pulse in a long bar travels at
   `c = √(E/ρ)` and reflects with the right sign at fixed and free ends.
7. **SDOF with Rayleigh damping:** the modal initial state decays as
   `e^{−ζωt}(cos ω_d t + ζω/ω_d sin ω_d t)` (measured 5.9e-5 at Δt = T/160).
8. **Energy:** with ρ∞ = 1 and no damping or load, total energy constant to
   1e-10 over 10 periods from a rough initial state (measured 3e-13); with ρ∞
   < 1 it never grows; with loads, energy change equals the work of the loads
   to the scheme's order.
9. **Adaptive step:** the error at the end scales as `tol^{2/3}` (ADR 0023's
   law for p = 2), output instants exact.
10. **Initial values:** a static preload (stationary step) released in a
    dynamic step oscillates about zero with the first-mode period.

## Alternatives considered

- **First-order rewrite (T5)** to reuse `ThetaStepper`: double unknowns, and
  neither θ scheme gives second order with controlled dissipation.
- **SciPy for eigenvalues (E2):** no MPI; SLEPc is already installed.
- **Rayleigh damping in the study** (as a solver option): damping is a
  property of the structure, it must be the same in a transient step and in a
  future damped-mode step; the physics is the right owner.
- **Frequency as the XDMF time of a mode:** breaks on repeated frequencies.
- **One `eigenvalue` step type (S1):** fewer types, but the output unit (Hz
  or 1/s) and the meaning of `around` would depend on the physics; two names
  read better and match commercial suites.
- **Requiring an explicit initial displacement and velocity** (like a
  temperature): zero is the physical rest state of an unloaded structure; a
  forgotten initial value cannot silently give a wrong answer as with a
  temperature in kelvin.

## Consequences

- RF-21 is complete: stationary, transient (first and second order, fixed and
  adaptive) and eigenvalue studies.
- `omphys-solid` gets elastodynamics and natural modes by implementing `mass`
  (`ρ u·v`) and optionally `damping`; `omphys-pde` gets `inertia` (`e_a`) and
  eigenvalues with no new machinery. Modules that do nothing see no change.
- The core gains `FieldVariable.time_order`, two step types, one scheme, one
  port and one adapter; `slepc4py` becomes an explicit dependency in
  `environment.yml` (today it is pulled only through `fenics-dolfinx`; making
  it explicit protects against a future dolfinx build without SLEPc), with the
  lock regenerated (ADR 0016).
- The manifest grows: per-mode records, energies of dynamic steps.
- Two things a user may trip over, documented in the theory page: the
  eigenvectors of repeated modes are not unique; ρ∞ < 1 removes energy from
  the high frequencies by design.

## Implementation plan (small PRs)

1. **Domain and schema:** `FieldVariable.time_order`, `Eigenfrequency`,
   `Eigenvalue`, `TimeScheme.GENERALIZED_ALPHA`, `spectral_radius`, Rayleigh
   `damping` and `velocity` initial values; validation rules and
   `omphys validate` messages; unit tests only. Notes to ADRs 0004 and 0013.
   `slepc4py` in `environment.yml`, lock refreshed.
2. **Eigenvalue step, linear, uncoupled:** `EigenSolver` port, SLEPc adapter,
   XDMF per mode, manifest; heat `eigenvalue` (the formulation already has
   `mass`) with tests 1 (heat), 2; serial and MPI.
3. **Solid natural modes:** `mass` and `time_order=2` in `omphys-solid`;
   tests 1 (solid), 3; example `examples/solid/cantilever_modes`; theory page.
4. **Generalized-α stepper, fixed step, linear:** `GeneralizedAlphaStepper`,
   velocity and acceleration output, energies, time-dependent Dirichlet;
   tests 4, 5, 6, 8, 10.
5. **Rayleigh damping** (physics setting, both forms of input) and the solid
   `damping` hook; test 7.
6. **Adaptive second-order step** (Zienkiewicz–Xie estimate in the ADR 0023
   controller); test 9.
7. **`omphys-pde` inertia term** (`e_a`), after ADR 0026 PR 4: wave equation
   test 6 in the PDE module; eigenvalues of a user PDE.
8. **Later, own notes:** nonlinear dynamics (with hyperelasticity),
   prestressed modes and linear buckling, damped modes (`PEP`), modal
   participation factors.

## Open questions for the author

1. **Integrator.** Generalized-α (Chung–Hulbert) with one parameter ρ∞ as the
   only second-order scheme (Newmark average acceleration = ρ∞ = 1), or also
   expose Newmark's β and γ? *Recommendation:* generalized-α only, with
   `spectral_radius`; Newmark's free β, γ add first-order variants nobody
   should pick by accident (measured: γ = 0.6 drops to order 1).
2. **Default ρ∞.** 1 (no numerical dissipation, energy exact), 0.9 or 0.8
   (damps mesh noise)? *Recommendation:* 0.8: second order kept, 3e-4 of the
   first mode's energy lost in 10 periods, high-frequency noise of rough loads
   removed; energy-check tests set ρ∞ = 1 explicitly.
3. **Eigenvalue step types.** Two types `eigenfrequency` (Hz, second-order
   physics) and `eigenvalue` (1/s, first-order), or one `eigenvalue` type for
   both? *Recommendation:* two, as commercial suites; the output unit and the unit of
   `around` follow from the name.
4. **Initial values of a dynamic step.** Default displacement and velocity to
   zero (rest state) when no previous step gives them, or require them like a
   temperature? *Recommendation:* zero by default, with `velocity` an
   initial-only quantity by component; a previous stationary step gives the
   preload.
5. **Damping.** Rayleigh as a physics setting (`physics.<label>.damping`),
   with coefficients or two (frequency, ratio) pairs? Per region later?
   *Recommendation:* yes to both input forms on the physics; per region with
   material expressions.
6. **Output of dynamic steps.** Always write `velocity` and `acceleration`
   with the displacement (three fields, ×3 file size), or only on request
   (`output: [velocity, acceleration]`)? *Recommendation:* always velocity,
   acceleration on request; energies always in the manifest.
7. **Mode normalisation default.** Mass (`φᵀMφ = 1`, needed for modal mass and
   participation factors) or max (`max |φ| = 1`, easy to
   read)? (With M in kg, mass-normalised modes are in 1/√kg.)
   *Recommendation:* mass by default, `normalization: max` available.
8. **Adaptive estimate for second order.** Zienkiewicz–Xie (one solve per
   attempt; 0.5–1 times the true local error, see the PR 6 note) or step doubling as
   in ADR 0023 (three
   solves, same code)? *Recommendation:* Zienkiewicz–Xie; step doubling as a
   check in the tests.
9. **SLEPc as an explicit dependency.** List `slepc4py` in `environment.yml`
   (today only transitive through `fenics-dolfinx`)? *Recommendation:* yes, in
   PR 1, with the lock refreshed; nothing changes in the installed versions.
10. **Prestress and buckling.** Leave prestressed modes and linear buckling
    for a note after hyperelasticity (geometric stiffness), or do the linear
    buckling of beams and plates earlier with a geometric stiffness form in the
    linear solid module? *Recommendation:* after the first five PRs, as a note
    to this ADR, since it reuses the eigen step and needs only `K_σ` from the
    stationary stress (no hyperelasticity required for the linear case).
11. **Schedule.** PRs 2–3 (modes) are independent of 4–6 (dynamics) once PR 1
    is in. *Recommendation:* modes first (smaller, immediately useful for the
    solid module, and they provide the exact initial states of the time-order
    tests), then dynamics; PR 7 after ADR 0026 PR 4.

## Answers (Jânio, 2026-12-09)

The author accepted every recommendation above ("Aceito TODAS as sugestões"):
generalized-α only, with `spectral_radius` (default 0.8); two step types,
`eigenfrequency` and `eigenvalue`; displacement and velocity start at zero unless
a previous step gives them; Rayleigh damping on the physics, by coefficients or by
two (frequency, ratio) pairs; velocity always written, acceleration on request,
energies always in the manifest; mass normalisation by default, `max` available;
Zienkiewicz–Xie estimate for the adaptive step; `slepc4py` listed in
`environment.yml` in PR 1; prestress and buckling as a note after the first five
PRs; modes first (PRs 2–3), then dynamics (PRs 4–6), PR 7 after ADR 0026 PR 4.
The commercial-suite and Code_Aster comparisons in this ADR were written from memory and
are to be checked against the reference code in the verification PRs.

## Notes

- 2026-12-09 (PR 1, foundations): PR 1 of the plan was split. This PR adds only
  `FieldVariable.time_order` and lists `slepc4py` in `environment.yml`; the
  eigenvalue step types and their schema go with PR 2 (where they are used), the
  generalized-α scheme, `spectral_radius`, Rayleigh `damping` and `velocity`
  initial values with PRs 4–5. The lock was not re-solved: `slepc4py 3.25.2` was
  already pinned as a dependency of `fenics-dolfinx`, so only `content_hash` of
  `conda-lock.yml` changed (computed with conda-lock 4.1.0, which reproduces the
  previous hash from the previous `environment.yml`). Until PR 4, the model
  validation refuses a transient step on a second-order field.
- 2026-12-09 (PR 2, eigenvalue steps; choices taken under the author's
  pre-approval): `Eigenfrequency` and `Eigenvalue` carry `modes`, `around`,
  `normalization`, `physics`, `solver` and, for the shape every step shares,
  `coupling_strategy`/`coupling`; only the direct solver is accepted (an
  iterative one is refused with a message naming LOBPCG). `around: 0` (the
  default) uses the shift `-1e-6 max_i(K_ii/M_ii)`; any other value is used as
  given (`(2π f)²` or the rate). A zero eigenvalue is one below
  `max(1e-8 max|λ|, 1e-14 max_i(K_ii/M_ii))`. `max` normalisation divides by the
  largest absolute nodal value over every component. Each physics of the step is
  solved alone (the model refuses physics of the same step that read each other
  or are coupled); fields of earlier steps are read at their result; a mode is not
  a state (the next step starts before it, and the step does not count as solving
  the physics for initial values). Probes are not sampled and no field summary is
  given for modes (their scale is arbitrary); the manifest gets a `modes` list and
  `omphys run` one line per physics and step. The port is `EigenSolver`
  (`application/ports/eigen.py`, opaque engine matrices); the residual is computed
  explicitly. Measured (heat slab, fixed ends, 10/20/40 cells): rates 2.00 (P1)
  and 3.99–4.00 (P2); the same under `mpirun -n 2`.
- 2026-12-09 (PR 3, solid natural modes): `DISPLACEMENT` has `time_order=2`;
  `mass` is `ρ u·v dx` (it refuses transient steps until PR 4); `density` is
  flagged as needed by transient (and so eigenvalue) steps, still optional for
  stationary ones. The fixed–free and free–free bars are plane-stress strips
  with rollers on the long sides and ν = 0 (the module has no 1D model), whose
  low modes are exactly the 1D ones. Measured: cantilever (3D, P2 tetrahedra of
  25 mm) 40.814/40.815 Hz (+0.11 % from Euler–Bernoulli) and 252.94/252.95 Hz
  (−1.0 %); first bar mode against `sin(πx/2L)`, relative L2 error 2.7e-6 (P2).
  Bar rates 2.01, 2.05 (P1) and 4.05, 4.09 (P2); the cantilever frequencies are
  the same under `mpirun -n 2` to 1e-10 Hz. The bar tests all pass under `mpirun
  -n 2`.
- 2026-12-09 (PR 4, generalized-alpha, fixed step; choices taken under the author's
  pre-approval): `GeneralizedAlphaStepper` and `integrate_second_order` in
  `transient.py` solve for the displacement `u_{n+1}` (not the acceleration), so
  Dirichlet conditions at `t_{n+1}` apply to it directly and the velocity and
  acceleration of constrained degrees of freedom follow from Newmark's updates
  (time-dependent Dirichlet data are then second order only if smooth; the finite
  difference of the plan is not needed for the tests here). The effective matrix is
  `w_M M + w_K K` with constants, factorised once per step size; the right-hand side
  is `L(t_{n+1-αf}) + M p + K q` with two known functions, so damping `C = a_M M +
  b_K K` costs nothing more (the stepper takes `rayleigh=(a_M, b_K)` already; the
  physics setting is PR 5). Initial acceleration from `M a0 = F - C v0 - K u0` with
  zero rows on constrained dofs. Energies `½ vᵀMv`, `½ uᵀKu` are available on the
  stepper (`energies()`); writing them to the manifest, and `velocity` (and
  `acceleration` on request) to the XDMF, go with PR 5. The step's `scheme` stays
  the scheme of first-order fields: second-order ones always use generalized-alpha,
  and `scheme: generalized_alpha` is refused on a step that solves a first-order
  physics. Refused for now, each with a message: the adaptive step (PR 6), a
  nonlinear second-order physics, a second-order physics in a coupled group.
  Boundary reactions of a dynamic step are the static ones, `a(u) - L` at the end
  (without inertia). Physics setting `dynamics: quasi_static | dynamic`
  (`PhysicsSetup.dynamics`, coordinator's request for the thermal-expansion
  coupling, PR #111, which makes the solid quasi-static by default in transient
  steps): `PhysicsSetup.quasi_static` is the setting when given, else the
  interface's; only physics with a second-order field accept it. After PR #111 the
  solid interfaces are quasi-static by default, so elastodynamics needs `dynamics:
  dynamic`. Not yet: thermal strain in dynamic mode, because the thermal-expansion
  coupling runs through the coupled-group path (`coupled.py`), which refuses a
  second-order member for now (its own time loop has no generalized-alpha member). Measured (bar
  fixed at both ends, P2, 40 cells, first mode, t = 2.25 T, Δt = T/10…T/80):
  errors 6.8e-1, 1.1e-1, 2.9e-2, 7.3e-3 at ρ∞ = 1 (rates 2.57, 1.98, 2.00), 2.52,
  1.98, 2.00 at 0.8 and 2.19, 1.95, 1.99 at 0.5; energy of a plucked bar over 10
  periods at Δt = T/40: drift 6.0e-14 at ρ∞ = 1, −6.2e-2 at 0.8 (never above the
  start), first mode alone −3.3e-4 at 0.8 (the feasibility numbers above);
  Rayleigh (`a_M = 0.2/s` or `b_K = 0.02 s`) within 1.2e-3 of the closed form at
  Δt = T/160 (the period error of the undamped scheme); suddenly loaded bar
  (`omphys run`, plane stress, P2): mean tip displacement over a period within 1 %
  of `S L / E` (+0.12 %), peak within 5 % of twice it (−2.1 %), back to 6 % of it after
  one period (Δt = T/100, the wave front); the same under `mpirun -n 2`.
- 2026-12-09 (PR 5, damping and output; choices taken under the author's
  pre-approval): `RayleighDamping` (domain, `omphys.domain.physics.damping`) with
  `mass` (1/s) and `stiffness` (s), both not negative, or `from_ratios` for two
  (frequency, ratio) pairs (a pair set that needs a negative coefficient is refused);
  YAML `damping: {rayleigh: {...}}`, a coefficient left out is 0; only physics with a
  second-order field accept it. The velocity goes to its own files,
  `<stem>_velocity.*` (one field per file, as every output); the acceleration on
  request is not done yet (it needs an output-selection key the schema does not have;
  the stepper holds it). `engine.dynamics` in the manifest: per physics and step the
  scheme, ρ∞, `rayleigh` and `energies` (`time_s`, `kinetic_J`, `strain_J`) at the
  output instants; the work of the loads is not computed (a user with a constant load
  compares with `F·u`; the test does). A later dynamic step continues from the
  displacement and velocity of an earlier dynamic step of the same physics; a
  stationary or quasi-static step in between resets the velocity to zero. Initial
  velocities by component (`velocity_x: ...` under `initial`) are not done yet: the
  initial values are checked against the field variables, and an initial-only
  quantity needs a domain notion the core does not have. Measured (suddenly loaded
  bar, `omphys run`, ρ∞ = 1, Δt = T/100): kinetic + strain energy at the peak equals
  the work `S H u_tip` to 6.1e-5; with 5 % damping at f1 and 3 f1 (ratios), 10.5 %
  of that energy is gone at the peak; serial and `mpirun -n 2`.
- 2026-12-09 (PR 6, adaptive step): `_march_second_order` in `transient.py` drives
  `GeneralizedAlphaStepper` with the ADR 0023 `StepController` (order 2, so the
  exponent 1/3); the estimate is `Δt² |β − 1/6| ‖a_{n+1} − a_n‖∞` over the owned
  degrees of freedom, relative to `max(‖u_{n+1}‖∞, ‖u_n‖∞)`, both reduced with
  `MPI_MAX`; a rejected or failed attempt restores `u`, `v`, `a`; the effective
  matrix is re-factorised when the step changes (one kept). The "within 10 %" of the
  feasibility study is not what the test measures: from a crest of the first mode the
  estimate is 0.51 of the true local error (`(ωh)⁴/24` against Newmark's `(ωh)⁴/12`),
  while step doubling gives the true local error to 0.5 %; the controller only needs
  the order, and the law `error ~ tol^{2/3}` holds: bar, ρ∞ = 1, end at 2.25 T,
  tolerances 1e-3/1e-4/1e-5 give errors 5.2e-2, 1.2e-2, 2.9e-3 (slopes 0.62, 0.63)
  with 83, 175, 380 steps. The test asserts the ratio in (0.4, 2.5) and step doubling
  within 2 %. The same under `mpirun -n 2`.
- 2026-12-09 (after PR 6: initial velocity, acceleration, work, modes, thermal shock;
  choices taken under the author's pre-approval): **initial values by component.**
  `FieldVariable.rate_name` names the initial-only first time derivative of a
  second-order field (`velocity` for the solid's displacement; `<field>_rate` by
  default) and `initial_target` (domain) resolves an initial value's name: `<field>`,
  `<field>_<axis>`, `<rate>`, `<rate>_<axis>` (`axis` one of the coordinate names; the
  model's space checks which apply). Components left out start at zero; a whole vector
  and one of its components together are refused. The solid's displacement takes
  initial expressions in space (`initial_varies_in`). **Acceleration** on request:
  `output: {acceleration: true}` (a model-wide output setting rather than a per-physics
  key, as the formats). **Work and dissipation:** `engine.dynamics[].energies[]` adds
  `work_J` (the loads of `L` at `t_{n+1-α_f}` times the step's displacement, summed) and
  `dissipated_J` (Rayleigh, `Δu·C v_{n+1-α_f}`); with ρ∞ = 1 each step's balance is
  exact (the step's displacement is `Δt v_{n+1/2}`). Reactions of a moving prescribed
  displacement are not in the work. **Thermal stress with inertia:** the coupled loop
  (`coupled.py`) has a generalized-alpha member (`_Inertia`): residual `M a_{n+1-α_m} +
  C v_{n+1-α_f} + (1 − α_f) R(u_{n+1}, t_{n+1}) + α_f R(u_n, t_n)`, with `R` its
  stationary residual and coupling terms (the old level replaces every member's field,
  as for a θ step), so the loads are averaged in time rather than taken at
  `t_{n+1-α_f}` (both second order); initial acceleration from `M a_0 = −R(u_0) − C
  v_0`; Rannacher half-steps of a Crank–Nicolson group are two generalized-alpha half
  steps. Velocity (and acceleration) written, kinetic and `½ uᵀKu` energies listed;
  no work there yet, no adaptive step. Measured: bar fixed–fixed started from `A
  sin(πx/L)` and `V sin(πx/L)` (expressions): mid-point against `A cos ωt + (V/ω) sin
  ωt` within 1.8e-3 of the amplitude over a period at Δt = T/100, initial kinetic and
  strain energies at −7.9e-8 and −2.6e-8 of the closed forms, energy drift 1.8e-13;
  suddenly loaded bar: balance closed to 6.8e-13 (undamped) and 4.8e-13 (Rayleigh) of
  the largest work, the work equal to `S H u_tip` at the peak to 1e-3, ρ∞ = 0.8 keeps
  `kinetic + strain + dissipated` below the work (by up to 4.2e-3 of it); cantilever 1 m
  × 50 mm (plane stress, P2), `eigenfrequency` step (40.7153 Hz) then a dynamic step
  from the Euler–Bernoulli first mode shape: period of the tip from its zero crossings
  over 5 periods +1.320e-3 at Δt = T/50 and +3.382e-4 at T/100, against Newmark's period
  elongation `(ωΔt)²/12` = 1.316e-3 and 3.290e-4 (ratio 3.90); suddenly heated bar
  (`thermal_expansion`, ΔT = 100 K, both strategies): mean tip over a period +0.12 % from
  `α ΔT L`, peak 1.9585 times it, 6 % of it after one period: the numbers of the
  suddenly loaded bar. All also under `mpirun -n 2`.
- 2026-12-09 (coupled groups: energy and adaptive step; choices taken under the author's
  pre-approval): **energy.** A dynamic member of the coupled loop now reports the stored
  energy and the work so that the balance closes. A coupling may give `zero_field_energy`
  (`CouplingEnergy`, `omphys.infrastructure.fenicsx.coupling`): the energy `c` its terms
  store in the receiving physics at a zero field; the backend forms `g(u)` itself, so the
  stored energy is `½ a(u, u) + g(u) + c` (`thermal_expansion`: the elastic energy of the
  strain left after the thermal one, `c = 3/2 E s²/(1 − 2ν)` per unit volume, `E s²/(1 − ν)`
  in plane stress, `s = α ΔT`). The work of a step is that of the loads of `L` and of terms
  without such an energy, `−Δu·((1 − α_f) ℓ_{n+1} + α_f ℓ_n)`, plus `E_c(fields_{n+1}, ū)
  − E_c(fields_n, ū)` (the work of the heating), `ū = (u_n + u_{n+1})/2`; the Rayleigh
  dissipation as in the lone stepper. With ρ∞ = 1 the balance is exact per step. Measured
  (bar fixed at one end on rollers, plane stress, ν = 0, P2, Δt = T/100): heated at once,
  stored energy at rest `E s² A L` exactly, drift 2.1e-13 of it, largest kinetic energy
  0.488 of it (the x half, sampled every T/100); heated by a one-period ramp, drift
  1.3e-14, work 0.500011 of it (the y half, held by the rollers); 10 % stiffness damping
  and a sudden 10 MPa traction, drift 5.1e-14 of the work, 7.35 % of it dissipated.
  **Adaptive step.** No longer refused: the coupled adaptive loop measures an inertial
  member by the Zienkiewicz–Xie estimate of the attempt with h; with only inertial and
  quasi-static members, one solve per attempt (order 2); with a first-order member, its
  halves as before (the order of its scheme) and the inertial estimate on the safe side; a
  rejected attempt also restores velocity, acceleration, work and dissipation. A
  displacement starting at rest has no size to be relative to, so `absolute_tolerance` now
  bounds the fields of its unit and leaves the others relative
  (`AdaptiveStepping.for_unit`; it must have the unit of at least one field of the step,
  where the check of the ADR 0018 note of 2026-12-09 asked for every field). Measured (same
  bar, ρ∞ = 1, end at 2.25 T): the solid alone in the step from its first mode shape,
  errors 5.2e-2, 1.0e-2, 1.6e-3 of the amplitude at tol 1e-3, 1e-4, 1e-5 in 84, 189, 489
  steps; heat (Crank–Nicolson, smooth source) and solid together, `absolute_tolerance: tol
  × 1 mm`, errors 2.0e-2, 4.5e-3, 1.1e-3 of `α ΔT L` against a fixed step of T/2000 in 39,
  81, 167 steps; slopes 0.62–0.82 (theory 2/3). All also under `mpirun -n 2`. **Not yet:**
  the work of the reactions of a moving prescribed displacement; `zero_field_energy` for
  couplings other than `thermal_expansion` (their terms count as loads); the Zienkiewicz–Xie
  estimate in place of the halves when a mixed group's first-order members are cheap.
- 2026-12-11 (nonlinear dynamics: hyperelasticity; choices taken under the author's
  pre-approval; ticket `SOLID_MECHANICS_MODULE`): a lone physics with nonlinear terms and
  inertia is solved by `NewtonAlphaStepper` (`transient.py`): the step balances
  `M a_{n+1−α_m} + C v_{n+1−α_f} + R(u_{n+1−α_f}; t_{n+1−α_f}) = 0` for `u_{n+1}`
  (Newmark's updates affine in it), as § 3 planned, by the backend's Newton solver (exact
  UFL Jacobian, continuation off in adaptive steps), started from `u_n` with the new
  Dirichlet values (the constant-acceleration prediction inverted P1 cells of the MMS at
  its first step). It reduces to `GeneralizedAlphaStepper` for `N = 0`. Rayleigh `b_K`
  uses `K_0`, the tangent of the undeformed body (a constant, linear viscous damping).
  **Energy.** The midpoint rule of ρ∞ = 1 does not conserve the energy of a nonlinear
  physics and is not unconditionally stable (Simo and Tarnow 1992): on a cantilever
  1 m × 50 mm (plane stress, neo-Hookean, P2) started with its first mode's velocity, tip
  swinging about 0.2 m, the energy grew 6.3 % in 20 periods at T/80, faster every period,
  and at T/40 Newton failed after 19.5 periods (`ln J` of NaN); at 0.05 m it stayed within
  7e-4. Two new optional formulation hooks (`context.py`): `stored_energy(u)`, the
  functional `E(u)` whose derivative is `N` (the manifest's `strain_J` is then
  `½ u·K u + E(u)`; without it, the internal work done), and `discrete_gradient(u,
  previous)`, a form `N̄` with `Δu·N̄ = E(u_{n+1}) − E(u_n)`; with ρ∞ = 1 the step uses
  `N̄` in place of `N(u_{n+1/2})` and conserves the energy to Newton's tolerance; below 1,
  the generalized midpoint (its own dissipation). The solid's `N̄` is `F_m S̄`, `S̄` the
  second Piola–Kirchhoff stress averaged along the straight path from `C_n` to `C_{n+1}`
  (Gauss–Legendre in the path parameter: 1 point for Saint Venant-Kirchhoff, exact, the
  energy-momentum method; 3 for neo-Hookean, `O(|ΔC|⁷)`), with `ΔC = F_mᵀ ΔF + ΔFᵀ F_m`
  from `ΔF = ∇(u_{n+1} − u_n)`. Rejected: Gonzalez's correction `(Δψ − ∂ψ(C_m):ΔC) ΔC /
  (ΔC:ΔC)`: the difference of nearly equal energies divided by `ΔC:ΔC` amplified round-off
  until Newton stalled on a small vibration (strains 3e-5). The manifest's `dynamics` entry
  adds `nonlinear` and `energy_conserving`. Measured (WSL, serial and `mpirun -n 2`): MMS
  in time with a homogeneous large deformation (`u = sin(ωt) G x`, gradients up to 0.4; P1
  exact in space; `E = 1 Pa` so the steps resolve the mesh's modes, with 10 Pa the coarse
  steps scattered about the `Δt²` line), L2 rates 2.03 (neo-Hookean, conserving and
  midpoint), 2.07 (Saint Venant-Kirchhoff, both), 2.06 (ρ∞ = 0.5); MMS in space of the
  static MMS displacement growing linearly in time (midpoint, exact in time for it),
  plane strain P1 1.98–2.02, P2 2.97, 3D P1 1.98; the fixed–fixed bar at small amplitude
  (strains 3e-5) moves as the linear one, 1.76e-3 of the amplitude over a period at T/100
  (as linear), energies at the start within 1e-7 of the linear closed forms; the swinging cantilever above with the discrete
  gradient, 20 periods at T/40: `kinetic + strain` within 1.9e-13 of its start (8676 Newton
  iterations, about 11 per step).
  **Not yet:** a hyperelastic solid with inertia in a coupled group (`_Inertia` still
  refuses nonlinear terms: its balance and θ-like old level would need the same hooks),
  the mixed formulation with inertia, the work of a follower pressure in `work_J`.

- 2026-12-27 (PR 7, `mass` of a `pde` in transient steps; author's request, details chosen by the
  implementation): the same two steppers and the coupled `_Inertia` take a scalar field.
  **Hook.** `viscous_damping(context, setup, space)` (`context.py`) returns a bilinear form
  `c(u, v)` of `du/dt`, or `None`: `C = a_M M + b_K K + C_v`. Without it the forms are the ones
  of before, so solids do not change. `pde` returns its `damping` there; `destination` names it
  `c`. **Energies.** An equation that declares the unit of its residual has them in that unit
  times the field's times a volume, so the manifest lists `kinetic`, `strain`, `work`,
  `dissipated` and `energy_unit`; the solids keep their `_J` names. `conserves_energy(setup)`
  is false for a `pde` whose operator is not symmetric. **Flows.** The consistent boundary flow balances inertia and damping
  (see the next note).
  **Refused**, in `omphys validate`: a region without `mass` or with a negative one, `storage`,
  `dynamics: quasi_static`, in a coupled group a term that goes to Newton's residual (as for a
  hyperelastic solid), co-simulation (not verified). A vector equation is a coupled group of
  scalar ones.
  Measured (`test_pde_inertia.py`, serial and `mpirun -n 2`): standing waves on a line (wave,
  telegraph, Klein-Gordon and damped Klein-Gordon), L2 rates in time 1.99–2.00 with ρ∞ = 1 and
  1.98–1.99 with 0.5; damped membrane (P2, step and mesh together) 1.94; MMS in time with
  convection, moving prescribed values and boundary absorption 2.00 (ρ∞ = 1) and 1.99 (0.5),
  absorption that varies in time 2.00, cubic 2.00 and 2.01, axisymmetric 2.00; in space P1 1.92,
  P2 2.93; two densities 1.96, periodic travelling wave 2.00; `kinetic + strain + dissipated −
  work` constant to 2e-14 of the energy at the start with ρ∞ = 1; adaptive steps, error against
  tolerance with slopes 0.59–0.66 (linear), 0.61–0.70 (cubic, ρ∞ = 0.8) and 0.56–0.60
  (coupled); plane-strain elasticity as two coupled equations against `solid_mechanics` with
  inertia, 5e-11 (segregated) and 7e-14 (monolithic).
  **Seen on the way.** With ρ∞ = 1 and a prescribed value that moves in time, the ringing of the
  acceleration at that boundary is not damped and the Zienkiewicz–Xie estimate reads it: the
  adaptive steps shrink without end (3 s of a linear `pde`, tolerance 1e-4: 72 672 steps, 97 with
  ρ∞ = 0.8; a plane-strain solid with a moving side, 2 s: 280 against 89). The result stays
  right. Corrected on the same day, next note.
- 2026-12-27 (reactions with inertia, and the adaptive step with ρ∞ = 1; author's request,
  details chosen by the implementation).
  **Reactions.** The reaction forces of a solid and the flows of a `pde` are taken from the
  residual the step made zero (`step_residual` of the steppers; in a coupled group, the member's
  own), inertia and damping included, at `t_{n+1−α_f}`, the instant given with the value: the
  convention of Crank–Nicolson (ADR 0041). This replaces `a(u) − L` at the end of the step for
  solids solved alone. In a coupled group the values were these already, labelled with the end of
  the step. *Rejected:* the balance at the end of the step (kept for the co-simulation, which
  exchanges values at the end of a window): with ρ∞ < 1, or loads that are not linear in time, it
  is not zero at the free nodes, so the forces miss the rate of momentum by `O(Δt²)`.
  **Estimate.** The Zienkiewicz–Xie estimate leaves out the degrees of freedom with a prescribed
  value: they have no error, and with ρ∞ = 1 the acceleration that Newmark's updates give them
  alternates undamped. Steps of the cases above, 2 s with tolerance 1e-4: `pde` 6176 → 89, solid
  280 → 106; waves between fixed ends, to the last digit the same. *Rejected:* the mean change of
  acceleration over two steps (59 and 73 steps), which changes every case.
  Measured (`test_solid_dynamic_reactions.py`, `test_thermal_expansion_dynamic.py`,
  `test_pde_inertia.py`): a bar shaken at one end against the closed form, order 1.99–2.00 in
  time and mesh together, linear and neo-Hookean, ρ∞ 1 and 0.5; the forces on every boundary
  against the rate of momentum plus the mass damping, 1e-10 to 3e-10 of the largest force (the
  round-off of integrating the momentum in the test), linear, neo-Hookean and Saint
  Venant–Kirchhoff, and in a coupled group (thermal expansion), 2e-9 to 3e-9; plane-strain
  elasticity as two `pde` against `solid_mechanics`, the support's force to 1e-10 (segregated)
  and 1e-14 (monolithic).
- 2026-12-27 (nonlinear terms with inertia in a coupled group; author's request, details chosen
  by the implementation): a hyperelastic solid and a nonlinear `pde` with `mass` are members of
  a group, both strategies; the loop is the same. Such a member is balanced as when alone, by
  the generalized midpoint rule: its terms and those of the couplings once, with every field and
  the time at `1 − α_f` of the new level and `α_f` of the old one; with ρ∞ = 1 the discrete
  gradient of the solid replaces its internal force. Linear members keep their trapezoid, so
  their results do not change. The thermal strain of a hyperelastic solid counts as a load: its
  work is in `work_J` and `strain_J` is `∫ψ(C)dX` of the total deformation.
  Measured (`test_thermal_expansion_dynamic.py`, `test_pde_inertia.py`): a bar
  stretched by up to 30 % while heated by 100 K (thermal stretch 1.1) with a known motion, order
  in time 2.06 and 1.94 (neo-Hookean and Saint Venant–Kirchhoff, ρ∞ = 1), 2.15 and 1.89 (0.5);
  the energy balance of a bar with a thermal stretch of up to 1.3 and stiffness damping, 2e-13 and
  1e-15 of the work with ρ∞ = 1; at the reference temperature, the motion, reactions and energies
  of the solid alone; a cubic `pde` beside another field, as alone to 5e-11; two that pull each
  other, order 2.00, and in adaptive steps the error of one alone.
- 2026-12-27 (work of the reactions; author's request, details chosen by the implementation).
  **What `work` counts.** The work of the reactions of prescribed values that move, and of a
  follower pressure, join that of the loads, in the solids and in a `pde`, alone and in a group.
  The reaction is that of the note above (`step_residual`), at the prescribed degrees of freedom
  only, times what each moved in the step (`ReactionWork`): what the solver leaves at the free
  ones stays visible in the balance. *Rejected:* the whole residual times the step's motion,
  shorter, but the balance would then close whatever the solver did. Under a periodic condition
  the motion that the free degrees of freedom give is taken out first, followers included, so the
  forces that tie two sides count once, over the prescribed motion. The part of a nonlinear
  physics that is a load is `NonlinearTerms.loads`. An adaptive step that is rejected, a window
  repeated by a co-simulation and a step repeated for an implicit state variable put the work
  back; that last one did not put the velocity and the acceleration back either, and a
  rejected step inside a co-simulation left its work, dissipation and internal work in the totals
  (both corrected; the fields of the second were right).
  **Manifest.** Two keys more, the others as they were: `prescribed_work_J`, the part of `work_J`
  of the prescribed values (`work_J` less it is what was reported before, less the follower
  pressure), and `work_of`, what `work` counts.
  **Order.** The force is that of `t_{n+1−α_f}`, as for the loads: with ρ∞ < 1 that is not the
  middle of the step and the work is of first order.
  Measured (`test_solid_dynamic_reactions.py`, `test_solid_periodic.py`,
  `test_thermal_expansion_dynamic.py`, `test_periodic_segregated.py`, `test_pde_inertia.py`):
  with ρ∞ = 1 the balance closes to 4e-14 of the work or better in linear solids, 9e-13 in Saint
  Venant–Kirchhoff, 1e-14 in a `pde` (linear, cubic, two in a group), fixed steps and adaptive
  ones with rejected attempts, alone and with a heated bar in a group. Neo-Hookean: 1e-10 to 6e-7,
  by the size of the step; it is the three-point average of the stress (`PATH_POINTS`), and with
  eight points it is 4e-14. The work of the reaction is force times motion, step by step, to
  1e-15; the force that shakes a bar, against the closed form, order 2.00; a constant follower
  pressure, −p times the change of area, to 1e-15. A sector of 120° whose rim moves or is
  pressed, its ends on the periodic cuts, does a third of the work of the whole circle, linear
  and neo-Hookean, in a group with heat. A neo-Hookean bar with a known motion in a group,
  adaptive steps: error against tolerance with slope 0.57 (2/3).

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
