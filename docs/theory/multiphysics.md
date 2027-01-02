# Coupled physics: Joule heating and thermal stress

Module `omphys-multiphysics` (kind `COUPLING`, depends on `omphys-electric` and
`omphys-heat`); coupling framework in the core. Decision record:
[ADR 0018](../adr/0018-coupling.md). This page covers both strategies: the
segregated one (implementation plan, item 2) and the monolithic one (item 3).

## Two ways physics depend on each other

1. **A value reads the field of another physics.** A material table or an
   expression of one physics is written in a field that another physics
   solves: `electrical_conductivity` tabulated in `temperature`, a heat source
   that depends on `electric_potential`. No coupling entry is needed: the
   data say what they depend on (ADR 0018, answer 2). The physics then reads
   that field as a coefficient (`FenicsxContext.fields`), linear in its own
   unknown, so σ(T) stays in the bilinear form of the electric physics.
2. **A coupling adds terms.** A coupling interface, published by a `COUPLING`
   module, has *roles* bound to physics by the fields they solve (not by their
   type), *reads* fields of some roles and *writes* terms into the residual of
   others. `joule_heating` reads the potential of the role `electric` and
   writes the source σ|∇V|² into the role `heat`.

```yaml
couplings:
  joule:
    type: joule_heating
    physics: {electric: electric, heat: heat}   # role: physics label
    regions: [wire]                             # optional; default: shared regions
```

## Groups and solve order

From these needs the core builds a dependence graph over the physics of each
step: an edge from a physics to every physics whose field it reads (through a
table, an expression or a coupling). Its strongly connected components are the
**coupled groups**, solved in topological order: a one-way chain (constant σ,
Joule heating) is "electric, then heat"; σ(T) closes a loop and makes one
group, "electric + heat". `omphys validate` prints the plan of each step:

```text
study steady, step 1: solves electric + heat; coupled: electric + heat, segregated (tolerance 1e-08, at most 30 iterations, relaxation 1)
  electric reads temperature from heat (material model/copper: electrical_conductivity)
  heat reads electric_potential from electric (coupling joule)
```

A field of a physics that the step does not solve is held at the result of the
earlier step that solved it; if no step up to it does, validation fails and
names the physics to add. A field solved by two physics is ambiguous and
refused.

## Segregated strategy (fixed point)

Each coupled group is iterated by block Gauss-Seidel: every member is solved
in turn with Newton's method, the others held at their latest values, until

```{math}
\frac{\lVert u_i^{k+1} - u_i^k \rVert_{L^2}}{\lVert u_i^{k+1} \rVert_{L^2}} \le \varepsilon
\quad\text{and}\quad
\frac{\lVert R_i(u^{k+1}) \rVert}{\lVert R_i(u^{0}) \rVert} \le \varepsilon
```

for every member *i* (or the residual is below the solver's absolute
tolerance), with ε the step's `coupling.tolerance`. Norms are global (MPI).
`coupling.relaxation` ω ∈ (0, 1] under-relaxes each update,
u ← u_old + ω (u_new − u_old). If `coupling.max_iterations` is reached, the
run stops and names the member with the largest change and residual.

**Acceleration.** `coupling.acceleration: aitken` or `anderson` (default
`none`) treats one sweep over the group, taken without relaxation, as a
fixed-point map x ↦ G(x) of all the group's fields together, with change
f = G(x) − x, and sets the start of the next sweep from the last sweeps:

- Aitken's Δ² dynamic relaxation (Irons and Tuck 1969; Küttler and Wall
  2008): x ← x + ω_k f_k with
  ω_k = −ω_{k−1} f_{k−1}·(f_k − f_{k−1}) / |f_k − f_{k−1}|², the first ω being
  `relaxation` (bounded by 2 in magnitude);
- Anderson mixing (Anderson 1965; Walker and Ni 2011) over the last
  `history` sweeps (default 5): γ minimises |f_k − F_k γ| over the columns
  F_k of differences of changes, and x ← x + β f_k − (X_k + β F_k) γ, with
  X_k the differences of starts and β the `relaxation`.

The fields have different units (V and K), so each member's values are
divided by the norm of its field after the first sweep: the inner products add
relative changes, which is what the convergence test measures. Both updates
combine iterates with coefficients that add to one, so Dirichlet values are
kept. The convergence test is the same, taken after the sweep, before mixing.
Measured on the Kohlrausch bar (1D, P2, tolerance 1e-11; sweeps):

| Case | plain | `relaxation: 0.5` | Aitken | Anderson |
| --- | --- | --- | --- | --- |
| moderate (β = −0.004 1/K, U = 0.15 V) | 11 | 49 | 8 | 7 |
| strong (β = 0.02 1/K, U = 0.2 V, 319 K rise) | not in 200 | 39 | 21 | 25 |

The monolithic strategy converges in 11 Newton iterations on the strong case;
the acceleration is for groups whose physics should keep their own solvers.

```yaml
        coupling: {tolerance: 1e-8, acceleration: anderson, history: 5}
```

```yaml
studies:
  steady:
    coupling_strategy: segregated        # default; or monolithic
    steps:
      - type: stationary
        coupling: {tolerance: 1e-8, max_iterations: 30, relaxation: 1.0}
```

A Newton solve of a member already contains the terms that depend on its own
unknown: in Joule heating with σ(T), the heat residual differentiates σ(T)|∇V|²
with respect to T, so a temperature-only change converges in the heat solve
itself; the fixed point only has to carry the redistribution of the current.

**Transient steps.** All groups linked by needs march together: at every
time step each group iterates to its fixed point at the new instant with the
θ scheme (backward Euler, Crank-Nicolson with the Rannacher start-up), the old
level of every field kept. A step with a flow takes backward Euler or BDF2 for every
physics solved with it ([laminar flow](laminar-flow.md#a-flow-that-reads-what-it-carries)). A quasi-static physics (electric currents, no
stored quantity) is solved at each instant inside the heat step, including at
the initial instant before the first step.

**Members affine in their field.** When a member's residual is affine in its own
field (constant properties, or properties of another field or of time; the Joule
source of a potential), R(u) = J u + R(0), and Newton's method takes one
iteration. The member then keeps J with its factorisation, and evaluates the
residual as a product with it plus R(0), as long as nothing in them has changed:
with a fixed Δt and constant coefficients each time step assembles one vector.
This is detected from the forms, not asked for: any table, condition, power or
absolute value of the field itself (k(T), σ(T) in the heat equation, radiation)
keeps the full Newton's method, and the values of everything else in the forms
(other fields, time, Δt, θ, Dirichlet data) are compared before each use, so a
k(t) or a new Δt assembles again. The manifest's `coupling` entry counts the
evaluations and assemblies per member (`affine`). In a flow chamber (100
Crank-Nicolson steps, 66 000 unknowns) the residual assemblies fell from 408 to
108, the Jacobians from 102 to 2 and the CPU time of the solves from 610 s to
147 s, with the same temperatures to round-off. The block systems of the
monolithic strategy are assembled in full.

**Adaptive time steps.** With `adaptive:` on the transient step (ADR 0023)
the cluster marches with the step-doubling controller: each attempt solves the
whole cluster (segregated loop or monolithic Newton's method) with a step h
and with two of h/2 from the same start, and the error of member i is ADR
0023's estimate on its own field,
e_i = ‖u_{i,h/2} − u_{i,h}‖_∞ / (2^p − 1) / (max(‖u_{i,h/2}‖_∞, ‖u_i(t)‖_∞) + atol/tol).
The step's error is max_i e_i: a weighted maximum norm with one weight per
field (SUNDIALS weights per component in the same way). One norm over the
values of all fields end to end would mix units and let the larger number (a
temperature of 300 K) hide the error of the smaller (a potential of a few
millivolts); the maximum asks every field to meet the tolerance on its own
scale. The quasi-static members are measured too: their error at the new
instant is what the error of the time-dependent fields makes of them.
`absolute_tolerance` bounds the fields of its unit (it must have the unit of at
least one solved field, `omphys validate` says so); the others are measured
relative to their size. A step whose
coupled solve fails (Newton's method, the linear solver or the segregated loop
not converging) is retried with a quarter of the step.

A member with inertia (a solid with `dynamics: dynamic`, generalized-α, ADR
0028) is measured by the Zienkiewicz–Xie estimate of the attempt with h,
e_i = h² |β − 1/6| ‖a_{i,n+1} − a_{i,n}‖_∞ / (max(‖u_{i,n+1}‖_∞, ‖u_{i,n}‖_∞) + atol/tol),
as for a lone dynamic physics. If the other members are quasi-static, that one
solve is the attempt (order 2); if one has a first time derivative, the halves
are solved for it as above and the inertial member's estimate (of a step h) is
on the safe side. A rejected attempt also restores the velocity, acceleration,
work and dissipation. A displacement starting at rest has no size of its own
to be relative to, so give `absolute_tolerance` in metres (with a temperature in
the group it bounds the displacement only). Measured on the bar of
`test_thermal_expansion_adaptive.py` (ρ∞ = 1, end at 2.25 T): the solid alone in
the step from its first mode shape (the heat solved before), errors 5.2e-2 and
1.0e-2 of the amplitude at tol 1e-3 and 1e-4 in 84 and 189 steps (slope 0.70;
1.6e-3 in 489 steps at 1e-5); heat (Crank–Nicolson, source sin²(πt/T)) and
solid together, errors 2.0e-2 and 4.4e-3 of αΔT L against a fixed step of T/400
in 39 and 81 steps (slope 0.67; 1.1e-3 in 167 steps at 1e-5, against T/2000); theory 2/3; the
same under `mpirun -n 2`.

Measured (serial and `mpirun -n 2`): on the coupled manufactured solution
(1D, P2), the error at the end scales as tol^0.51 (backward Euler, theory 1/2)
and tol^0.64 (Crank-Nicolson, theory 2/3), both strategies, the steps as
tol^-0.50 and tol^-0.27; the copper wire of `examples/multiphysics/joule_wire`
heated from 293 K (Crank-Nicolson, tolerance 1e-6, 600 s, output every 60 s)
follows a fixed step of 1.5 s to 1.6e-3 K of its 14.1 K rise at every output
instant, in 42 steps instead of 400 (0.6 s at first, then 30 s; none
rejected), with either strategy. The manifest's `coupling` entry gets
`adaptive`: accepted, rejected and failed steps, the smallest and largest, and
the accepted steps one by one (`steps_s`).

The manifest gets a `coupling` entry per step and cluster: groups, strategy,
tolerance, iteration limit, relaxation (and acceleration), number of solves (instants), total
fixed-point iterations, the largest per solve, the last residuals and changes
of each member, and the couplings' region quantities. `omphys run` prints it.
The residual of a member is relative to the one at zero fields. Where that is
next to nothing (a product whose reaction stops without reactant) and the
equations were accepted at the round-off of their terms, the residual given is
relative to what drives them instead, with the other fields as they are.

## Monolithic strategy (one Newton's method)

With `coupling_strategy: monolithic` a coupled group is one block system. Its
rows are the residuals of the members, each as the segregated strategy builds
it (time scheme and coupling terms included; a quasi-static row has no mass),
its unknowns the members' fields, each in its own space and degree (a
mixed solid is one block, ADR 0037), and one Newton's method solves them together:

```{math}
\begin{bmatrix} \partial R_V/\partial V & \partial R_V/\partial T \\
\partial R_T/\partial V & \partial R_T/\partial T \end{bmatrix}
\begin{bmatrix} \delta V \\ \delta T \end{bmatrix}
= -\begin{bmatrix} R_V \\ R_T \end{bmatrix}
```

UFL derives every block, so the cross terms are exact: ∂R_V/∂T is
∇·(σ'(T) δT ∇V) from σ(T), ∂R_T/∂V is −2σ ∇V·∇δV from the Joule source. The
convergence is quadratic however strong the coupling: in a bar whose
conductivity rises with temperature (σ = σ₀(1 + β(T − T₀)), β = 0.02 1/K,
heating it by 319 K), the fixed point does not converge in 100 iterations and
Newton's method converges in 11. The cost is a larger linear system (the
step's linear solver, direct by default, on one PETSc matrix of all the
fields); iterative solves would need field-split preconditioners, not offered
yet.

```yaml
studies:
  steady:
    coupling_strategy: monolithic        # the study's default; a step may override it
    steps:
      - type: stationary
        solver: {relative_tolerance: 1e-10, max_iterations: 25}   # Newton's settings
```

The step's `solver:` settings control Newton's method; `coupling:` (the
fixed-point settings) does not apply. Newton's method stops when the norm of
the whole residual has dropped by `relative_tolerance` (relative to the smaller
of its start and its value at zero, as every Newton solve in Omphys); the rows
of different physics have different units (A and W for Joule heating), so each
member's rows must then also satisfy ‖R_i‖ ≤ `relative_tolerance` ‖R_i(0)‖
(or be below `absolute_tolerance`, if given, or at the round-off of its own terms), or Newton's method runs again (at most
three more times). When R_i(0) is zero, or has no value (a rate with exp(H/T) or 1/T at
0 K), the row is measured against its residual at the start of the solve or, since that one
vanishes as a transient comes to rest, against ‖R_i(u) − J_ii(u) u_i‖ if larger: the
residual at the zero of its own field, linearised at the present state. The segregated loop
does the same. As in a single-physics Newton solve, the accuracy is
relative to the data: with the default 1e-8 a temperature near 300 K is
converged to about 3e-6 K; lower `relative_tolerance` for tighter answers.

A group with a flow (velocity and pressure) has one row per field and other tests; see
[laminar flow](laminar-flow.md#a-flow-that-reads-what-it-carries).

Transient steps march exactly as with the segregated strategy (same θ scheme,
Rannacher start-up, quasi-static rows at the new instant); at the first
instant the quasi-static members are solved together with the others held at
their initial values. The manifest's `coupling` entry gives the Newton
iterations as `iterations` (total) and `max_iterations_per_solve`, the
relative residual of each member, and `tolerance` and `max_iterations` from
the step's solver (no `relaxation`); `newton_iterations` of the run counts
them once.

**Which one to use.** Segregated (the default) for weak or one-way coupling and
large 3D models: small systems, each physics' own solver. Monolithic when the
fixed point needs many iterations, needs relaxation or does not converge
(strong dependence of a property on another field), or when a tight answer is
wanted in few iterations: in the tests below it takes 4 to 5 iterations where
the fixed point takes 10 to 11, and 2 per time step instead of 4 to 5. Both
give the same discrete solution to the tolerances.

## Joule heating

With *V* the potential of the role `electric`, σ its conductivity (constant or
tabulated, also in *T*) and *v* the test function of the role `heat`, the
coupling adds to the heat residual

```{math}
-\int_{\Omega_c} \sigma \, \nabla V \cdot \nabla V \; v \, \mathrm{d}x ,
```

a power density in W/m³ over the coupling regions Ω_c (where both physics
apply, by default); on `2d_axisymmetric` models the measure carries 2πr. It
reports `joule_power`, ∫σ|∇V|² dx per region and in total (W, or W/m on plane
2D models), which equals the electric power Σ V I of the terminals when the
other sides are insulated. The manifest's `coupling` entry has the values at
the end of the step (`quantities`) and, for a transient step, at every output
instant (`quantity_series`: `times_s`, and the `values` of each region and of the
total, `region: null`).

**Duty factor** (ADR 0040). A pulsed field heats, over times much longer than its
period, as its cycle mean: `duty_factor` $D \in [0, 1]$ (1 by default) multiplies
the source, $D \sigma |\nabla V|^2$, with $V$ the potential *during* a pulse. It is
dimensionless, so it may be written as the pulse width times the repetition rate
(`100 us * 1 kHz` is 0.1), or as an expression in space and time (a train switched
on later). `joule_power` is then the cycle-mean power, $D$ times $\sum V I$.
`test_joule_duty_factor.py` checks the wire of radius $R$,
$T(r) = T_s + D \sigma (U/L)^2 (R^2 - r^2)/(4k)$, to 1e-9 K, and the power to
1e-9, for $D$ = 0.1 (as `100 us * 1 kHz`), 0.25 (an expression in $t$) and 1.

**A wave instead of a current** (ADR 0072). The coupling `electromagnetic_heating` does the same with the
losses of a time-harmonic wave, $D (\omega \varepsilon_0 \varepsilon'' + \sigma) |\mathbf{E}|^2 / 2$, and with that of the walls of a real metal. Its role
`electric` needs a physics that solves `electric_field_real` and `electric_field_imag`: only
`electromagnetic_waves`, of the module `omphys-rf`, **which is in development and in no release yet**. Where the permittivity, the dielectric loss or the conductivity reads
the temperature, the two physics are one coupled group, segregated only. See
[Losses and heat](electromagnetic-waves.md#losses-and-heat).

**Contacts** (ADR 0020). An electrical contact between the regions $a$ and $b$ dissipates
$q_c = g_c (V_a - V_b)^2 = J_n^2 R_c$ (W/m²) on its interface $\Gamma$. The coupling adds
half of it to each side,

```{math}
-\int_\Gamma D \, q_c \, \tfrac{1}{2} (v_a + v_b) \, \mathrm{d}S .
```

With a continuous temperature $v_a = v_b$, and how the heat is split does not matter. With
a thermal contact resistance $R_{th}$ on the same interface it does: the heat balances of
the two sides are $q_a + q_c/2 = (T_a - T_b)/R_{th} = q_b - q_c/2$, with $q_a$ the flux
reaching the interface in $a$ and $q_b$ the flux leaving it in $b$. Half and half is an
assumption: it is what a uniform thin film heated through its thickness gives, and what
two like materials give by symmetry; a joint of unlike materials may differ.

A field broken by a contact is solved, inside the segregated iteration, as its own block
system of continuity groups; the state iterated is the broken field on the whole mesh.
A monolithic group with such a field is refused.

## Verification

All checks run serial and with `mpirun -n 2` (same numbers and iterations),
in `modules/multiphysics/tests/integration/`.

| Case | Result |
| --- | --- |
| Heated bar, affine members against the full path: constant, source, wall temperature, k and h in time, k(T), σ(T), radiation, adaptive Δt | same temperatures to 1e-11 at every instant; matrices assembled only when they change |
| Insulated bar in two regions, σ(T) linear, constant voltage, transient: `quantity_series` | Joule power = U²σ(T(t))/L at every output instant to 1e-9, per region and total, both strategies |
| Wire, 2D axisymmetric, P2: T(r) = T_s + σ(U/L)²(R² − r²)/(4k) | exact to 1e-9 K at r = 0 and R/2; Joule power = U I to 1e-9 |
| Wire, 3D, P2, Gmsh mesh of a cylinder (first-order, 64 edges around) | T(0) and T(R/2) − T_s within 1.7e-3 relative (the meshed section is 0.12 % short of πR², as the current shows); Joule power = U I to 1e-8 |
| Kohlrausch, σ(T) linear table, 1D bar and 3D block: ∫k/σ dT = (V − V₁)(V₂ − V)/2 | T − T₀ within 2e-10 (1D) and 1e-8 (3D) relative; 10 fixed-point iterations to 1e-10 |
| Kohlrausch, monolithic against segregated, 1D and 3D | same probes to 4e-11 K (1D) and 7e-10 K (3D); 5 Newton iterations against 11 sweeps; Newton's residual norms 4.1e8, 2.7e7, 5.8e4, 8.9e2, 0.50, 5.8e-7 (local order 1.8) |
| Strong coupling, σ rising with T (β = 0.02 1/K), T − T₀ = 319 K | segregated does not converge in 100 iterations; monolithic in 11 Newton iterations, Kohlrausch relation within 4e-5 |
| Coupled MMS in space (2D, σ(T) and Joule, sources as expressions), both strategies | P1 rate 1.99, P2 rate 3.11 (pointwise); 5 sweeps or 4 Newton iterations per solve |
| Coupled MMS in time (1D, P2, quasi-static electric in each heat step), both strategies | backward Euler 0.98, Crank-Nicolson 2.08; 4 to 5 sweeps or 2 Newton iterations per step |
| Energy balance at every time step (1D, P1, σ(T), convection at both ends, no fixed temperature): ρc_p ∫∂T/∂t = Joule input − losses, each term integrated from the nodal fields | closes to 3e-13 of the Joule power at every step, backward Euler and Crank-Nicolson, both strategies |
| Bar, contact, bar (1D, P2), R_c = 1e-5 Ω·m², R_th = 2e-3 m²·K/W or none on the same interface: temperatures of the two sides from each side's heat balance (rises 0.0721 K and 0.2434 K; 0.0911 K without R_th) | exact (probes 1 nm from the joint to 1e-4 K, inside a bar to 1e-9 K); heat that leaves = U I to 1e-10 |
| The same bars, insulated, transient: heat stored = U I t | to 1e-9, backward Euler and Crank-Nicolson |
| MMS, 2D, both fields with a jump, the contact's heat on the interface (h = 0.2 to 0.05 m), L2 | T: P1 rates 1.48, 1.95; P2 3.65, 3.40. V: P1 1.87, 1.96; P2 2.89, 2.84 |
| σ(T) without coupling, one step and two steps (field held) | series conductance closed form to 1e-6 |

Example: [`examples/multiphysics/joule_wire`](https://github.com/janioanselmo/Omphys/tree/main/examples/multiphysics/joule_wire)
(copper wire cooled by air; 307.1 K and 17.75 A, two fixed-point iterations).

### Why σ is linear in T in the Kohlrausch tests

The Kohlrausch relation ∫_{T₀}^{T} k/σ ds = (V − V₁)(V₂ − V)/2 holds for any
σ(T). The tests write σ as a two-point table in temperature, which Omphys
interpolates linearly: the table *is* σ₀(1 + β(T − T₀)), exactly, so the only
error left is the discretization's. The other classic form, σ₀/(1 + β(T −
T₀)), which gives T(V) in closed form, would need a fine table whose
interpolation error would mix with the one being measured. With σ linear and
k constant the relation still has a closed form,
T = T₀ + (exp(σ₀β V(U − V)/(2k)) − 1)/β, so nothing is lost (Jânio,
09/12/2026, answer 2 to the questions of PR #89).

## Thermal expansion (thermal stress)

With *T* the temperature of the role `heat` and **v** the test function of the
role `solid`, the coupling writes the isotropic thermal strain
**ε**_th = α(T − T_ref)**I** into the solid, whose stress becomes
**σ** = **C** : (**ε**(**u**) − **ε**_th). It adds to the solid's residual

```{math}
-\int_{\Omega_c} \boldsymbol{\sigma}^* : \boldsymbol{\varepsilon}(\mathbf{v}) \, \mathrm{d}x ,
\qquad \boldsymbol{\sigma}^* = \mathbf{C} : \boldsymbol{\varepsilon}_{th},
```

the stress of the fully restrained thermal strain. The solid formulation
computes **σ**\* for its hypothesis: 3D and axisymmetric, (3λ + 2μ)αΔT**I**
(the hoop strain included); plane strain, the in-plane part (3λ + 2μ)αΔT**I**₂,
with σ_zz = λ tr**ε** − (3λ + 2μ)αΔT; plane stress, (2λ\* + 2μ)αΔT**I**₂ =
EαΔT/(1 − ν)**I**₂. α is a constant, a table in the
temperature or an expression of the temperature, the position and the fields of other physics. In every form it is
the secant coefficient from T_ref: it multiplies the whole T − T_ref and is not integrated (a tangent coefficient
has to be [converted](../how-to/compute-thermal-stress.md)). The coupling does not import the solid module: the solid
publishes an *eigenstrain* function in its context's `store` (key
`solid.eigenstrain`), which takes a 3×3 strain and the test function and
returns σ\*:ε(**v**); it also records the strain, so the von Mises stress
subtracts it (the backend copies a coupled member's `store` into the context
of its derived fields). The reactions come from the residual, so they include
the thermal load. The coupling is one-way: heat is solved first, then the
solid (a group of one each, ADR 0018); a transient step solves the solid,
quasi-static, at every instant of the heat physics. With
`coupling_strategy: monolithic` both are one block system (the cross block
∂R_u/∂T is the thermal load's derivative), with the same answer.

Measured serial and with `mpirun -n 2` (same numbers),
`modules/multiphysics/tests/integration/test_thermal_expansion.py`:

| Case | Result |
| --- | --- |
| Free expansion, uniform T, on rollers: 3D, plane stress, axisymmetric (u = αΔT **x**, no stress); plane strain (u = (1 + ν)αΔT **x**, σ_zz = −EαΔT) | corner displacement exact to 3e-15 relative (P1); von Mises ≤ 2.2e-6 Pa (against EαΔT = 2.4e8 Pa), or EαΔT to 1e-15 in plane strain; same numbers with both strategies |
| Bar clamped at both ends (3D): σ_xx = −EαΔT, lateral strain (1 + ν)αΔT | von Mises EαΔT to 5e-15, reaction on each end ∓EαΔT A to 3e-16, lateral displacement (1 + ν)αΔT to 1e-9 |
| Thick cylinder, logarithmic T(r) (axisymmetric, plane strain, P2): Timoshenko and Goodier §150 | u_r within 1.3e-6 relative at five radii, bore to outside (mesh 2.5 mm); u_z ≤ 3.6e-11 m |
| Transient heat (T uniform, rising linearly), quasi-static plane-stress solid | u = αΔT(t) **x** to 1e-9 at every instant (t = 0 to 2 s, Δt = 0.5 s) |
| α = A(1 + bθ), θ = T − T_ref, as an expression (`test_thermal_expansion_expression.py`): free bar, strain A θ(1 + bθ); bar between supports with T linear along it, σ = −E A(Θ/2 + bΘ²/3) | 4e-14 and 2e-14 relative (P2), both strategies and with the temperature of an earlier step; same with the law as a table; drift of the energy with inertia 5e-14 |
| α = A exp(θ/150 K), bar between supports: expression; tables of 11 and 21 points | 2e-14 relative (P2, cells of 50 mm); 1.5e-3 and 3.5e-4 (second order in the spacing of the table) |
| Coupled MMS with α = A(1 + bθ) | P1 rate 2.01, P2 rate 3.09; both strategies identical |
| Coupled MMS (plane strain, T and **u** manufactured, sources as expressions) | P1 rate 1.96, P2 rate 3.09 (pointwise, 16 points off the nodes); both strategies identical |

**Joints.** The terms are integrated cell by cell, so the temperature may jump on an interface
(`thermal_contact`) and so may the displacement (`elastic_interface`, in stationary steps and in
transient ones without inertia), each side with its own thermal strain; see
[elastic interfaces](solid-mechanics.md#elastic-interfaces).

**Stiffness that follows the temperature.** $E$ and $\nu$ may be given in the temperature too: the
thermal strain is then multiplied by the stiffness of the same temperature. See
[a stiffness that follows the temperature](solid-mechanics.md#a-stiffness-that-follows-the-temperature).

**Incompressible solids** (with inertia too, `spectral_radius` below 1). A solid with `formulation: mixed` takes the thermal strain in
the equation of its pressure, up to $\nu = 0.5$
([theory](solid-mechanics.md#nearly-incompressible-and-incompressible-solids-mixed-form)).
Measured (`test_thermal_expansion_mixed.py`; same with `mpirun -n 2`), P2-P1:

| Case | Result |
| --- | --- |
| Thick cylinder above, cells of 10 and 5 mm, ν = 0.3, 0.499, 0.5 | L2 errors at ν = 0.5: **u** 1.3e-5 and 1.9e-6, p 6.7e-4 and 1.8e-4 (0.3: 1.5e-6 and 1.7e-4); axial force 1.2e-8; von Mises at the bore 6e-4 |
| MMS, plane strain (ν = 0.499, 0.5) and 3D (0.5), T from its source | L2 rates: **u** 3.01, p 2.09 in 2D; **u** 2.80, p 2.06 between the finer 3D meshes (1/6, 1/12) |
| Free expansion, ν = 0.5: 3D, axisymmetric; plane strain (1.5 αΔT **x**, σ_zz = −EαΔT) | displacement to 1e-9, stresses below 1e-9 EαΔT |
| `incompressible_neo_hookean`, stretch 1.1, ν = 0.5: free (3D, axisymmetric, plane strain); bar held at both ends (3D; also ν = 0.3, 0.499); two materials in a row | displacement to 1e-9, stresses and reaction to 1e-8 of the closed forms |
| The same, MMS: plane strain (ν = 0.49, 0.5) and 3D (0.5), 2.5 % displacements | L2 rates: **u** 3.34 and 3.36, p 2.05 in 2D; **u** 3.15, p 1.97 between the finer 3D meshes (1/6, 1/12) |
| The same, ν = 0.3, bar held in x, αΔT = 1e-3 and 1e-4: against the linear mixed form and `neo_hookean` in displacement | 2.2e-3 and 2.2e-4; 6.6e-4 and 6.6e-5 (first order in the strain: another law) |

**With inertia.** A solid with `dynamics: dynamic` is a generalized-α member of
the coupled loop (ADR 0028): its rows are M a_{n+1−α_m} + C v_{n+1−α_f} +
(1 − α_f) R(u_{n+1}, t_{n+1}) + α_f R(u_n, t_n), R the stationary residual with
the thermal term, the old level of every member's field in the second. The
energies in `engine.dynamics` then use the elastic energy of the strain left
after the thermal one,

```{math}
S = \tfrac12 \int (\boldsymbol{\varepsilon} - \boldsymbol{\varepsilon}_{th}) : \mathbf{C} :
(\boldsymbol{\varepsilon} - \boldsymbol{\varepsilon}_{th}) \, \mathrm{d}x
= \tfrac12 a(\mathbf{u}, \mathbf{u}) + g(\mathbf{u}) + c ,
```

with g(**u**) the coupling term at the displacement (the backend forms it) and c
the energy of the fully restrained thermal strain, which the coupling gives
(`zero_field_energy`): (3/2) E s² / (1 − 2ν) per unit volume in 3D, axisymmetric
and plane strain (ε_zz restrained), E s² / (1 − ν) in plane stress, s = αΔT. The
work of a step is that of the loads of L and of coupling terms without such an
energy, −Δu·((1 − α_f) ℓ_{n+1} + α_f ℓ_n), plus the work of the heating,
E_c(T_{n+1}, ū) − E_c(T_n, ū) with E_c = g + c and ū = (u_n + u_{n+1})/2. With
ρ∞ = 1, kinetic + S + dissipated − work is constant to round-off, whatever the
time dependence of the temperature. Measured
(`test_thermal_expansion_dynamic.py`, bar fixed at one end on rollers, plane
stress, ν = 0, P2, Δt = T/100): heated at once by ΔT, S at rest = E s² A L
(the rollers keep the y half for ever), balance drift 2.1e-13 of it, largest
kinetic energy 0.488 of it (the x half, sampled every T/100), both strategies;
heated by a ramp lasting one period, drift 1.4e-14, final work 0.500011 E s² A L
(the y half; the bar ends at rest, kinetic 5.5e-6); with 10 % stiffness damping
and a sudden 10 MPa end traction, drift 3.4e-14 of the work, 7.35 % of it
dissipated.

Example: [`examples/multiphysics/thermal_stress_pipe`](https://github.com/janioanselmo/Omphys/tree/main/examples/multiphysics/thermal_stress_pipe).

## Writing a coupling module

A coupling interface (`omphys.domain.coupling.CouplingInterface`) is published
in the entry-point group `omphys.couplings` and its FEniCSx terms
(`omphys.infrastructure.fenicsx.coupling.FenicsxCoupling`: a `terms(group,
setup)` method returning `CouplingTerm`s, optionally `region_quantities`, and
`zero_field_energy` returning `CouplingEnergy`s for the energy balance of a physics
with inertia; without it the coupling's terms count as loads there) in
`omphys.fenicsx.couplings`, both under the coupling's name. A written role
must declare the unit of its residual (W/m³ for heat), and a term is added to
the residual, so a source enters with a minus sign. A coupling module imports
no physics module: roles bind by fields.

Four things are optional (ADR 0064):

- **A role of several physics** (`CouplingRole(several=True)`): one field, matched by its dimension
  whatever its name; the model gives a mapping from the coupling's own names to physics. The setup has
  a slot for each, `role.name`, which is the role of a `CouplingTerm`; `group.members(role)` gives
  them all. A role may also be left out of the model (`optional=True`, `setup.binds(role)`).
- **A data file** (`CouplingDataFile`): the key of the model that names it and the function that turns
  its content into the coupling's own object, `setup.data.content`. The manifest records its SHA-256
  and what the object's `record()` returns.
- **Tables** (`tables(group, setup)` of the FEniCSx terms): the tables the terms read in a field of a
  bound physics, as `CouplingTable(name, role, limits)`. The run warns if the field left one, as it
  does for the tables of materials.
- **Rules** (`rules`): functions of the setup that return findings, the errors and notes of
  `omphys validate` that only the coupling can know.

A coupling whose terms take a field that jumps on an interface (a contact, ADR 0020) says so in both
places: `supports_contact = True` on the FEniCSx terms and on the `CouplingInterface`. With `False`
on the interface `omphys validate` refuses such a physics solved in a coupled group; left out, only
the run does. A vector field that jumps (a displacement, `elastic_interface`) needs `True`.
