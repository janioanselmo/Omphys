# ADR 0024: Density and heat capacity tabulated in temperature enter the θ scheme as a difference of stored energy (enthalpy form)

- **Status:** Accepted (Jânio, 2026-12-08), with the references checked below
- **Date:** 2026-12-08

## Context

Ticket `TABULATED_RHO_CP`. A material may tabulate `density` (ρ) and
`heat_capacity` (c_p) in temperature: the domain accepts such tables and
`omphys validate` passes them (`_check_property` in `domain/model.py` checks
only units and bounds). The run refuses them: `HeatFenicsxFormulation.mass`
builds the bilinear form `m(T, v) = ρ c_p T v dx` from
`FenicsxContext.material_field`, which raises "material m: density is
tabulated in temperature; the physics heat needs it constant here"
(`test_tabulated_density_is_reported_in_a_transient_step`). With C(T) = ρ(T) c_p(T)
the storage term C(T) ∂T/∂t is no longer bilinear. So the time scheme
(`ThetaStepper`, `NewtonThetaStepper` in `infrastructure/fenicsx/transient.py`),
which takes `m` as a bilinear form and builds `m(u¹ − u⁰, v)/Δt`, cannot
express it.

The conductivity tabulated in temperature already works (ADR 0013, note on
tabulated properties). `context.material_expression` turns each table into a
UFL expression in the unknown. The heat formulation moves the term into
`nonlinear`. UFL derives the Jacobian, and `NewtonSolver` adds the
pseudo-transient fallback (ADR 0013, note on the Newton fallback). The storage
term needs the same path, plus three decisions:

1. **Which discrete form** of C(T) ∂T/∂t in the θ scheme. The choice affects
   energy conservation, the order in time and the behaviour with steep tables.
   A latent-heat peak in c_p (phase change smeared over δ = 1 K) is the case
   that users will build first.
2. **How the formulation hands a nonlinear storage term to the core.** The
   core must stay physics-agnostic (CLAUDE.md rule 2).
3. **How it meets what is coming:** the Newton continuation (merged, PR #44)
   and the adaptive time step (`ADAPTIVE_TIME_STEP`, in progress; only its
   interfaces may be assumed).

The strong form does not change:
ρ(T) c_p(T) ∂T/∂t − ∇·(k ∇T) = Q. Since
d/dt H(T) = ρ(T) c_p(T) ∂T/∂t for

    H(T) = ∫_{T_ref}^{T} ρ(s) c_p(s) ds        (J/m³)

it is also ∂H(T)/∂t − ∇·(k ∇T) = Q. The quantity whose balance the equation
states is ∫_Ω H(T) dV, the stored heat, relative to T_ref.

## Decision

### 1. Form: enthalpy difference, `(H(T^{n+1}) − H(T^n))/Δt`

One step of the θ scheme solves, for every test function v,

    F(T^{n+1}; v) = (1/Δt) ∫_Ω [H(T^{n+1}) − H(T^n)] v dx
                  + θ [a(T^{n+1}, v) − L(v; t_{n+1}) + N(T^{n+1}; v)]
                  + (1 − θ) [a(T^n, v) − L(v; t_n) + N(T^n; v)] = 0

The storage term is not θ-weighted. Constant ρ c_p gives H = ρ c_p (T − T_ref),
so the step reduces exactly to today's `m(T^{n+1} − T^n, v)/Δt`. The current
forms are unchanged for constant properties, because the heat formulation keeps
the linear path when no table is present (point 2).

Reasons, in order of weight:

- **Exact discrete energy balance.** With v = 1 (no fixed-temperature DOFs),
  or with the consistent boundary flows (ADR 0013, note on consistent boundary
  flow), the step gives
  `∫H(T^{n+1}) − ∫H(T^n) = Δt [θ (sources − outflows)^{n+1} + (1 − θ)(…)^n]`
  to the Newton tolerance. The heat_flow identity of the theory guide still
  holds, with `∫(H(T^{n+1}) − H(T^n)) dx / Δt` as the storage. Here "exact"
  means ∫H is evaluated with the quadrature of the residual. The apparent
  capacity forms, C(T*) (T^{n+1} − T^n), do not conserve ∫H: their error per
  step is of order C′ (ΔT)².
- **Steep tables (phase change).** If a point crosses a narrow peak of c_p in
  one step, the apparent-capacity forms evaluate C on either side of the peak.
  They skip the latent heat entirely, and refining Δt does not help until
  ΔT per step < δ. H jumps by the peak's area whatever Δt, so the latent heat
  is always accounted for. Measured (prototype below): lumped cooling through
  a 1 K peak gives an error of −2.1 to −2.4 K with C(T^{n+1}) or C at the
  θ-point, and it does not converge as Δt goes from 20 s to 2.5 s. The
  enthalpy form gives +1.17 → +0.14 K (Euler, order 1) and −0.034 → −0.000 K
  (CN, order 2).
- **Order in time.** `(H^{n+1} − H^n)/Δt` approximates ∂_t H at
  t_{n+1/2} to O(Δt²) for any H. Backward Euler stays at order 1 and
  Crank-Nicolson at order 2, Rannacher start-up included. "C at the new
  time" loses Crank-Nicolson's second order. Measured: order 1.02, against
  2.00 for the enthalpy form on the same smooth case.
- **Steady limit and consistency.** F has the same steady state as today, and
  for constant C it is today's scheme.

The chord (secant) capacity C̄ = (H(T^{n+1}) − H(T^n)) / (T^{n+1} − T^n) is the
same scheme pointwise, written with a 0/0 where T does not change. It is not a
separate option.

### 2. Building H(T) from the tables, and the contract with the core

**Exact antiderivative.** Material tables are piecewise linear with constant
extrapolation (`TabulatedModel`). ρ and c_p may have different points, or one
of them may be constant. The rule:

1. Knots: the union of the points of both tables. For a constant property the
   factor is constant.
2. On each interval [T_i, T_{i+1}], ρ = r₀ + r₁ s and c_p = c₀ + c₁ s with
   s = T − T_i. The product is quadratic and its integral is exact:

       H(T) = H_i + r₀c₀ s + (r₀c₁ + r₁c₀) s²/2 + r₁c₁ s³/3

   with H_{i+1} = H(T_{i+1}) accumulated from the first knot.
3. Outside the table: the end values are held, so H is linear with slope
   ρ c_p at the end point. It is the same extrapolation as k(T) and
   `interpolate_table`. A table with `extrapolation: error` is refused as for
   k(T).
4. Reference T_ref = 298.15 K, with H(T_ref) = 0 in every region (constant
   regions: H = ρ c_p (T − T_ref)). Only differences enter the residual. The
   common reference makes ∫_Ω H dx a meaningful "heat stored relative to
   25 °C" across regions, and it limits cancellation (H stays of the order of
   C · ΔT rather than C · T).

H is C¹: the tables are continuous, so C = ρ c_p is continuous. Its second
derivative jumps at the knots. The prototype checks the formula against
numerical quadrature to 1e-11 relative, with different knots for ρ and c_p and
values outside both tables.

**UFL.** A pure function in `infrastructure/fenicsx/expressions.py`,
`integrate_table_product(tables, x, reference)`, returns the nested
`ufl.conditional` of the cubic pieces. It has the same structure as
`interpolate_table`, and its coefficients come from a pure-Python helper that
the unit tests cover without dolfinx. `FenicsxContext` gains
`material_integral(names, fields, reference)`. Per region it returns the
antiderivative in the solved field of the product of the named properties
(constant regions: DG0 product × (T − T_ref); tabulated regions: indicator ×
the piecewise cubic), assembled with the indicator functions as in
`material_expression`. It names no physics ("density", "heat_capacity" are
arguments), so the core stays generic. The same errors apply: unknown variable,
`extrapolation: error`, missing property.

**Formulation contract.** An optional method, like `boundary_quantities`:

    storage(context, setup, u) -> Any | None

It returns the UFL form `S(u; v) = ∫ e(u) v dx` of the stored quantity, built
on the unknown u, nonlinear in u and linear in v. It returns `None` when the
storage is bilinear, and `mass` is then used as now. The backend obtains the
old level by `ufl.replace(S, {u: previous})`. Heat returns
`∫ H(u) v dx` with `H = context.material_integral(("density", "heat_capacity"),
{"temperature": u})` when either property is tabulated, and `None` otherwise.
`mass` is unchanged and is not called when `storage` returns a form.

**Backend.** In a transient step: if `storage` returns a form, the step uses
`NewtonThetaStepper` even when `nonlinear` returns `None` (then N = 0). The
change term becomes `rate · (S(u) − S(previous))` in place of
`rate · (m(u) − m(previous))`. The θ weighting, the old-time load, the
Rannacher half-steps, `residual`, `previous` and `instant` are all unchanged.
`integrate` gains a `storage` argument. Newton starts from T^n as it does now,
so the formulation's `guess` is not needed for this term.

### 3. Jacobian

UFL derives it, as for k(T): `derivative(F, u)` contains
`(1/Δt) ∫ C(u) δu v dx` with C = ρ c_p, interpolated from the tables. UFL
differentiates a `conditional` branch by branch. The tangent is the exact
derivative of the discrete residual, which is not true of the apparent-capacity
forms, whose Jacobians also need C′. It is continuous, because H is C¹. It is
only Lipschitz at the knots, where C has kinks, so Newton is locally
superlinear there and quadratic elsewhere. Measured: about 3 iterations per step
on average (88 to 89 for 30 steps) through the 1 K peak, with Euler and
Crank-Nicolson at Δt = 20 s. No regularisation of
the tables is added. With a steep peak a Newton step may overshoot across it.
The backtracking line search, then the pseudo-transient continuation, are the
remedies already in place (point 4).

Quadrature: UFL estimates the degree of the conditional from its cubic
branches (H(u_h)·v: 4p for Pp: P1 4, P2 8, P3 12). That is enough. If the cost
in 3D P3 matters, the formulation may fix `quadrature_degree` in the storage
measure. The energy identity holds as long as the residual and any reported
storage use the same measure.

### 4. Newton continuation and the adaptive time step (interfaces only)

- **Continuation:** nothing changes. `_PseudoTransient` adds
  `κ inner(u − u_old, v) dx` to the step residual. Its scale s comes from the
  Jacobian diagonal, which now contains C(T)/Δt, so it adapts by itself. A
  failed step leaves `state` = T^n (state is written only after success).
- **Adaptive time step:** the enthalpy form adds no history and no
  step-dependent assembly. Δt enters only through the `rate` constant set in
  `advance(new_time, dt, theta)`. What it needs from the coming work, and
  offers to it:
  1. The storage contract is "a form S(u; v) built on the unknown, which the
     backend may evaluate at any stored state through `ufl.replace`". A
     multistep scheme (variable-step BDF2:
     `(α₀ S(u^{n+1}) + α₁ S(u^n) + α₂ S(u^{n−1}))/Δt`) or an embedded pair
     works without changing the formulation. This ADR does not assume which
     one is chosen.
  2. A rejected step must restore `state` from `previous`. Nothing extra is
     stored for the storage term.
  3. If the controller prefers to cut Δt before trying the continuation (cheaper
     for a peak crossed too fast), it needs a switch on `NewtonSolver`. That
     switch belongs to the adaptive-step ADR, not here.
  4. An error estimate in T sees little change across a phase-change plateau
     and lets Δt grow there. That is safe with the enthalpy form (conservation
     does not depend on Δt), and it would not be with the apparent capacity.

### 5. Manifest and report

- `info["nonlinear_storage"]`: the labels of the physics whose transient steps
  used a nonlinear storage form, e.g. `["heat"]`. It is absent otherwise, so
  existing manifests do not change. The Newton counts (`newton_iterations`,
  `newton_strategy`, `newton_continued`) already cover these steps.
- `heat_flow` keeps its meaning. The identity "sum of the flows = sources −
  storage" of the last step now has storage `∫(H(T^{n+1}) − H(T^n)) dx / Δt`.
  The theory guide says so.
- Optional, small: a `notes` entry when the solved field leaves the range of a
  material table ("temperature 250–620 K left the table of heat_capacity of
  material m, 300–600 K; end values held"). This applies to k(T) too, from
  the field summaries (minimum, maximum) the backend already has. It may be
  left for a separate ticket.
- No change to the YAML schema or to `schema_version`: the tables are already
  valid model input.

### 6. Verification plan

All cases are in `modules/heat/tests/integration/test_heat_tabulated_capacity.py`
(new), with the expected values written in the test. Units are SI.

**T1. MMS in time, smooth C (orders 1 and 2).** Bar [0, 1] m, mesh 0.005 m, P2,
k = 1 W/(m K), T = 300 K on both ends. Tables between 200 and 400 K:
ρ: 0.8 → 1.2 kg/m³, c_p: 0.6 → 1.4 J/(kg K), so with s = T − 300 K,
C(T) = (1 + 0.002 s)(1 + 0.004 s). Exact solution
T = 300 + 50 sin(πx) cos t (it stays in 250–350 K, inside the tables, and
C is smooth there). Source

    Q = C(T_ex) · (−50 sin(πx) sin t) + 50 π² sin(πx) cos t

built with the same interpolated tables on T_ex, through `integrate`.
L2 error at t = 1 s. Expected: backward Euler (Δt = 0.1, 0.05, 0.025) rate
1.0 ± 0.15; Crank-Nicolson (Δt = 0.2, 0.1, 0.05) rate 2.0 ± 0.15. These are
the rates of the existing `test_time_convergence_rate`.

**T2. MMS in time, knots crossed (to measure).** As T1 with ρ = 1 and a
five-point c_p table (200, 260, 300, 340, 400 K → 0.6, 1.0, 0.9, 1.3,
1.4 J/(kg K)), Q from the interpolated table. Expectation: Euler 1;
Crank-Nicolson 2. At each x the quotient's local error is O(Δt) only in the
finitely many steps where T(x, ·) crosses a knot, which adds O(Δt²). This is
an argument, not yet a measurement: assert CN ≥ 1.8 and record the value
measured.

**S. MMS in space (no time error by construction).** Unit square, P1 and P2 on
meshes of h = 1/8, 1/16, 1/32, k = 1, ρ = 1 kg/m³ constant, c_p linear
200 → 400 K: 0.6 → 1.4 J/(kg K). So C is linear in T and H is quadratic.
Exact T = 300 + 50 sin(πx) sin(πy) + 20 t (K, t in s; 250–370 K), with
Dirichlet T_ex on ∂Ω (time-dependent) and Q = 20 C(T_ex) + 100 π² sin(πx) sin(πy).
H(T_ex(x, ·)) is quadratic in t, so the Crank-Nicolson quotient is exact:
(H^{n+1} − H^n)/Δt = ½ (∂_t H^{n+1} + ∂_t H^n), and Q is linear in t. The
test drives `NewtonThetaStepper.advance(theta=0.5)` directly with
Δt = 0.25 s to t = 1 s. It does not go through `integrate`, because the
Rannacher Euler half-steps are not exact for a quadratic H(t). Expected L2
rates: P1 → 2, P2 → 3 (± 0.15), as in the stationary MMS.

**E. Exact energy balance (conservation, including a steep peak).** 2D square
1 × 1 cm, two regions: A with ρ tabulated (300 → 600 K: 8000 → 7600 kg/m³)
and c_p = 500 J/(kg K); B with ρ = 1000 kg/m³ and a latent peak in c_p: base
1000 J/(kg K), a triangle of area L_f = 2 × 10⁵ J/kg between 399.5 and 400.5 K
(points 300, 399.5, 400, 400.5, 600 K → 1000, 1000, 401 000, 1000, 1000).
All boundaries insulated, initial T₀ = 350 + 100 x/(1 cm) K (crosses the peak),
source Q₀ = 10⁸ W/m³ in A for t ∈ [0, t_f], t_f = 2 s, Δt = 0.1 s, P1 and P2,
Euler and CN. With E(t) = ∫_Ω H(T_h(t)) dx (same UFL expression and measure as
the storage term):

    E(t_f) − E(0) = Q₀ |A| t_f      (relative 1e-9, Newton rtol 1e-10)

Also assert that ∫ T_h dx is *not* conserved when Q₀ = 0. This shows that the
test sees the nonlinearity: ∫ H is the invariant, ∫ T is not. A third
assertion runs the same model with a fixed-temperature face and checks that the
consistent `heat_flow` of the last step equals
`Q₀|A| − ∫(H¹ − H⁰) dx / Δt` to round-off.

**A. Analytic: lumped body with ρ(T) and c_p(T) linear.** 1D wall L = 1 cm,
k = 10⁶ W/(m K) (Biot hL/k = 10⁻⁶), convection on one face
(h = 100 W/(m² K), T_∞ = 300 K), the other face insulated, T₀ = 500 K. Tables
300 → 500 K: ρ 1000 → 900 kg/m³, c_p 500 → 1500 J/(kg K). With θ = T − T_∞:
C(θ) = (1000 − 0.5 θ)(500 + 5 θ) = C₀ + C₁θ + C₂θ², where C₀ = 5 × 10⁵,
C₁ = 4750, C₂ = −2.5 (SI). Then C(θ) dθ/dt = −β θ with β = h/L = 10⁴ W/(m³ K)
gives the closed form

    t(T) = [C₀ ln(θ₀/θ) + C₁(θ₀ − θ) + C₂(θ₀² − θ²)/2] / β,   θ₀ = 200 K

inverted by bisection in the test: T(50 s) = 432.3094 K, T(100 s) = 378.7233 K,
T(200 s) = 318.5892 K. Expected at 200 s: CN Δt = 2 s error ≤ 5 × 10⁻³ K
(measured 2.1 × 10⁻³), rate 2.0 ± 0.1 over Δt = 8, 4, 2, 1 s; Euler Δt = 0.5 s
error ≤ 0.25 K (measured 0.19), rate 1.0 ± 0.1.

**P. Phase change, lumped (the motivating case).** As A with ρ = 1000 kg/m³ and
the latent c_p table of case E, T₀ = 450 K, to t = 600 s. Reference
T(600 s) = 302.7474 K from t(T) = ∫_T^{T₀} C(s) / (β (s − T_∞)) ds (numerical
quadrature with the knots as nodes, in the test). Expected: CN errors
−0.034, −0.008, −0.002 K for Δt = 20, 10, 5 s (order 2); Euler +1.17, +0.57,
+0.28 K (order 1). This is the regression that the apparent-capacity form fails.

### Prototype (08/12/2026, WSL, dolfinx 0.11, outside the repository)

A plain dolfinx script with the three forms (enthalpy, C(T^{n+1}), C at the
θ-point), the exact-H builder and Newton (`newtonls` + `bt`), 1D:

| Case | Form | Euler errors (rate) | CN errors (rate) |
| --- | --- | --- | --- |
| A, Δt = 2, 1, 0.5 s (Euler); 8, 4, 2, 1 s (CN) | enthalpy | 0.75, 0.375, 0.188 K (1.00) | 3.4e-2, 8.6e-3, 2.1e-3, 5.4e-4 K (2.00) |
| A | C(T^{n+1}) | 0.49, 0.24, 0.12 K (1.00) | 1.09, 0.54, 0.27, 0.13 K (1.02) |
| A | C(θ-point) | 0.49, 0.24, 0.12 K (1.00) | 3.4e-2, 8.4e-3, 2.1e-3, 5.2e-4 K (2.00) |
| P, Δt = 20, 10, 5, 2.5 s | enthalpy | +1.17, +0.57, +0.28, +0.14 K | −0.034, −0.008, −0.002, −0.000 K |
| P | C(T^{n+1}) | −2.12, −2.26, −2.32, −2.35 K | Newton failed at 20 s; −2.38 K at 10, 5, 2.5 s |
| P | C(θ-point) | as C(T^{n+1}) | Newton failed at 20 s; −2.38 K at 10, 5, 2.5 s |

Newton iterations, enthalpy, case P: 88 to 89 for 30 steps (Δt = 20 s), so
about 3 per step. The θ-point capacity is as accurate as the enthalpy form on
smooth data. It is the steep table that separates them.

## Alternatives considered

- **Apparent heat capacity, C at the new time** (C(T^{n+1})(T^{n+1} − T^n)/Δt):
  this is the simplest change to the existing `mass`. It is not conservative,
  it is first order with Crank-Nicolson (measured 1.02), and it skips latent
  peaks (error −2.4 K that does not decrease with Δt in case P).
- **Apparent heat capacity at the θ-point** (C(θT^{n+1} + (1 − θ)T^n)): second
  order on smooth data, but not conservative, and it still skips peaks (same
  −2.38 K). It also needs C′ in the Jacobian for no gain.
- **Averaged apparent capacity** (Morgan, Lewis and Zienkiewicz, 1978;
  Lemmon, 1979: C from ΔH/ΔT or from spatial gradients of H): these
  approximate the chord, which the enthalpy form is exactly, and they need a
  guard for ΔT → 0.
- **Separate enthalpy unknown** (mixed H–T formulation, or H as the primary
  field with T = T(H)): this is robust for isothermal (Stefan) phase change
  with a true jump in H. It changes the field, the boundary conditions and the
  output, it needs T(H) inverted from the tables, and it is a second physics in
  all but name. Tables with a smeared peak (δ > 0), the only thing a table can
  give, do not need it. Revisit if a `phase_change` feature with δ → 0 is asked
  for.
- **Smoothing the tables** (replacing the peak by a Gaussian, as apparent-heat-
  capacity codes do): this changes the user's data. With the enthalpy form it is
  unnecessary for conservation. If Newton needs it in practice, it belongs in
  the material data, not hidden in the solver.
- **Mass lumping (nodal quadrature for the storage term):** it reduces the
  temperature oscillations and plateaus that fixed-grid enthalpy methods show
  near sharp fronts (Voller, Swaminathan and Thomas, 1990, review). It is not
  adopted now: the consistent quadrature keeps the MMS rates of the existing
  tests. It can be added later as a formulation option, compatible with this
  contract, if case E or user models show oscillations.
- **Extending `NonlinearTerms` with a `storage` field instead of a new optional
  method:** `nonlinear` is also called for stationary steps, where ρ and c_p
  are not required. A model that solves only a stationary step must not fail
  on a missing density. A separate method called only in transient steps keeps
  that rule (`needed_by_transient`).

## Consequences

- ρ(T) and c_p(T) tables run. The refusal and its test
  (`test_tabulated_density_is_reported_in_a_transient_step`) become a positive
  test. Models without tables keep the linear path, bit-identical.
- A transient step with a tabulated capacity always goes through Newton, at
  about 3 to 5 iterations per step, where the linear path factorises once.
- The FEniCSx contract gains one optional method (`storage`) and one context
  helper (`material_integral`). This is an extension without a break, and an
  ADR 0013 note records it. The core still names no physics.
- The energy balance of a transient run is exact for the stored heat ∫H, which
  makes the consistent `heat_flow` checkable against storage in any model.
- Modelling caveat (to state in the theory guide): with ρ(T) on a fixed mesh
  the model conserves ∫ H as defined. Thermal expansion of the body (mass
  conservation, a moving mesh) is not represented. This is the usual
  assumption for heat conduction in solids. Commercial codes, as far as their
  documentation describes, use ρ(T) C_p(T) ∂T/∂t on a fixed mesh as well.
- Steep tables may need smaller steps for Newton. The continuation fallback
  covers isolated failures, and the adaptive time step (when it lands) covers
  the rest. Neither changes this form.

## Implementation note (2026-12-08, ticket `TABULATED_RHO_CP`)

Implemented as planned above (`expressions.py`: `table_product_integral`, a
pure-Python piecewise polynomial for any number of factors, and its UFL
wrapper `integrate_table_product`; `context.py`: `material_integral` and the
`Storage` protocol; `transient.py`, `backend.py`, the heat formulation).
Choices where the plan left room:

- `material_integral` groups the tabulated regions by material (one
  indicator per material) and refuses a material whose tables of the product
  depend on different variables. Constant regions use the first field given.
- `NewtonThetaStepper` and `integrate` take `mass=None` with a storage form;
  a storage form with `nonlinear=None` gives N = 0 in both time levels.
- The optional note when the field leaves a table range (section 5) was left
  for a separate ticket; it is done, see the next note.
- Verification in `test_heat_tabulated_capacity.py`, all cases of section 6.
  Measured (serial): T1 Euler 1.03, CN 2.01; T2 Euler 1.04, CN 2.01; S P1
  2.08, P2 3.10; E balance to 5e-15 relative (P1, P2, Euler, CN); A Euler
  1.00 (0.188 K at Δt = 0.5 s), CN 2.02 (2.6e-3 K at Δt = 2 s); P Euler
  +1.17, +0.57, +0.28, +0.14 K, CN +0.021, +0.0056, +0.0016, +0.0005 K
  (rate 1.82; the errors have the other sign from the prototype's −0.034 …,
  probably the Rannacher start-up, which the prototype did not have: not
  checked). Adaptive CN on case P, tol 1e-5: −0.007 K in 40 steps. As section
  3 warns, the stored heat must be evaluated with the storage form's own
  quadrature (the form tested with v = 1): ∫ H(T_h) dx assembled on its own
  gets a lower quadrature degree from UFL, and the balance then closed only to
  about 1e-4.

## Implementation note (2026-12-08): leaving a table (section 5)

The optional note of section 5 is implemented as a structured `warnings`
list in the run manifest, not as an `engine.notes` string, and `omphys run`
prints each one; the run still succeeds. An entry gives study, step, physics,
material, property, regions, field, SI unit, `kind` (`extrapolated` with
`range_of_table`, or `outside_valid_for` with `valid_for`) and
`range_of_field`. The backend checks every property the formulation asked
the context for (`FenicsxContext.used_properties`: k, ρ and c_p for heat; the
core names none) that is tabulated in the solved field or has a `valid_for`
range in it, constant properties included. The range is that of the nodal
values over the cells of the material's regions (ghost cells included, so a
node on a region border counts), after a stationary solve, or over a whole
transient step: the initial value and every accepted time step, through a new
`observe` callback of `integrate`, local and cheap, with one MPI reduction at
the end (neutral elements on a process without cells of a region). Bounds
have a relative slack of 1e-9 against round-off. Code:
`infrastructure/fenicsx/table_range.py`; tests:
`core/tests/unit/infrastructure/test_fenicsx_table_range.py` and
`modules/heat/tests/integration/test_heat_table_range.py` (serial,
`mpirun -n 2` and `-n 4`).

Since 2026-12-29 the fields of other physics are compared too: the tables and `valid_for` ranges of
a property that a physics uses where another one solves the field (Young's modulus where the heat
solves the temperature), one warning per property, and the `valid_for` of a constant coefficient of
`thermal_expansion`. A value given at one temperature warned at any other.

**Decision (Jânio, 2027-01-01):** such a value warns only when the field goes more than 10 K from its
temperature (`SINGLE_TEMPERATURE_SLACK`). Of the 434 properties of the library with a temperature range, 265 have one
temperature, mostly 20 to 37 °C, so almost every run with heat had the warning. The number is a choice of use,
not a bound on the error. Ranges with two different bounds and tables keep only the slack for round-off.

## Implementation plan (after `ADAPTIVE_TIME_STEP` lands)

1. `expressions.py`: pure coefficient helper (exact cubic pieces of a product of
   piecewise-linear tables, constant extrapolation, reference T_ref) and its UFL
   wrapper. Unit tests of the coefficients (no dolfinx): agreement with
   quadrature, continuity of H and H′ at the knots, linear outside.
2. `context.py`: `material_integral(names, fields, reference)`; document
   the optional `storage` in the `FenicsxFormulation` protocol.
3. `transient.py`: `NewtonThetaStepper` takes `storage` (and `nonlinear` may be
   `None`); `integrate(..., storage=None)`.
4. `backend.py`: call `storage` in transient steps, choose the Newton path,
   `info["nonlinear_storage"]`.
5. `omphys_heat` formulation: `storage`, docstrings.
6. Tests T1, T2, S, E, A, P; update `test_heat_tabulated.py`.
7. Docs: theory guide (mass term, θ scheme, transient flows identity,
   assumptions, verification table), `docs/reference/model-file.md` (ρ and c_p
   may be tabulated), ADR 0013 note, ADR index.

## References

- V. R. Voller, C. R. Swaminathan and B. G. Thomas, "Fixed grid techniques for
  phase change problems: a review", Int. J. Numer. Methods Eng. 30 (1990)
  875–898.
- K. Morgan, R. W. Lewis and O. C. Zienkiewicz, "An improved algorithm for heat
  conduction problems with phase change", Int. J. Numer. Methods Eng. 12 (1978),
  doi:10.1002/nme.1620120710 (journal, volume and DOI checked on 2026-12-08; the
  page range 1191–1195 was not confirmed).
- "Phase-change techniques for finite element conduction codes", conference on
  numerical methods in thermal problems, Swansea, 2 July 1979, OSTI 6202489,
  report CONF-790710-2, https://www.osti.gov/servlets/purl/6202489 (title and
  conference checked on 2026-12-08; usually cited as E. C. Lemmon, author and
  publisher not confirmed).

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
