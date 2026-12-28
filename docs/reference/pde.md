# The `pde` physics (coefficient, general and weak forms)

Module `omphys-pde` (ADR 0026). A physics of type `pde` solves one scalar
equation written in the model file, for problems no dedicated module covers.
Its field, its unit and its conditions come from the `equation` block.

```yaml
physics:
  drug:
    type: pde
    equation:
      form: coefficient               # coefficient, general or weak (below)
      field: concentration            # the unknown's name, unique in the model
      unit: mol/m^3                   # [u]; 1 for a dimensionless field
      source_unit: mol/(m^3*s)        # [f]: the unit of every term; 1 if dimensionless
      coefficients:                   # omitted coefficients are zero
        damping: 1
        diffusion: 2e-10 m^2/s
        absorption: 1e-4 1/s
      by_region:                      # optional: replace coefficients on some regions
        - regions: [tissue]
          coefficients: {diffusion: 5e-11 m^2/s}
    boundary_conditions:
      - {type: flux, boundaries: coating, flux: 1e-7 mol/(m^2*s)}
      - {type: dirichlet, boundaries: outer, concentration: 0 mol/m^3}
    initial: {concentration: 0 mol/m^3}
    discretization: {degree: 2}       # 1, 2 or 3
```

## The equation

$$
e_a \frac{\partial^2 u}{\partial t^2} + d_a \frac{\partial u}{\partial t}
+ \nabla\cdot(-c\nabla u - \alpha u + \gamma) + \beta\cdot\nabla u + a u = f
$$

| Key | Symbol | Unit | Shape | May depend on |
| --- | --- | --- | --- | --- |
| `mass` | e_a | [f]·s²/[u] | scalar | space (see [Studies](#studies)) |
| `damping` | d_a | [f]·s/[u] | scalar | space |
| `diffusion` | c | [f]·m²/[u] | scalar, list (diagonal) or list of lists (matrix) | space, time, fields |
| `conservative_convection` | α | [f]·m/[u] | vector | space, time, fields |
| `conservative_source` | γ | [f]·m | vector | space, time, fields |
| `convection` | β | [f]·m/[u] | vector | space, time, fields |
| `absorption` | a | [f]/[u] | scalar | space, time, fields |
| `source` | f | [f] | scalar | space, time, fields |

A vector has one value per coordinate of the model's space (`x, y, z`; `r, z`
on axisymmetric models). Each value is a quantity (`2e-10 m^2/s`), a bare
number when dimensionless, `{expression: ...}` or `{table: ...}` (ADR 0015).
Expressions may read the field itself (the term then goes to Newton's
method), its partial derivatives `diff(<field>, <coordinate>)` (in [u]/m, also
nonlinear), the fields of other physics, the coordinates and `t`. For example a
diffusion that grows with the gradient:

```yaml
        diffusion: {expression: "1e-3[m^2/s]*(1 + 1[m^8/mol^2]*(diff(c, x)^2 + diff(c, y)^2))"}
```

`diff` may also take the field of another physics, `diff(temperature, x)`
(ADR 0026, PR 7; see [Systems](#systems-of-equations)). It is not offered in
boundary conditions, nor in `storage`.

Units are checked by `omphys validate`: a wrong one is reported at its key
with the rule, e.g. `diffusion (c) must have the dimension of m**2/s
(source_unit * m**2 / unit)`.

## The general form

With `form: general` the flux and the source are written directly, and a
conserved quantity may carry the time term (the usual general form, plus
the conservative storage of ADR 0024):

$$
d_a \frac{\partial u}{\partial t} + \frac{\partial S(u)}{\partial t} + \nabla\cdot\Gamma = F
$$

| Key | Symbol | Unit | Shape | May depend on |
| --- | --- | --- | --- | --- |
| `mass` | e_a | [f]·s²/[u] | scalar | space (see [Studies](#studies)) |
| `damping` | d_a | [f]·s/[u] | scalar | space |
| `flux` | Γ | [f]·m | vector | space, time, fields, `diff` of the field; must read the field |
| `source` | F | [f] | scalar | space, time, fields, `diff` of the field |
| `storage` | S | [f]·s | scalar | space and the physics' own field only |

```yaml
    equation:
      form: general
      field: T
      unit: K
      source_unit: W/m^3
      coefficients:                   # also in by_region entries
        storage: {expression: "3.9e6[J/(m^3*K)] * (T + 1e-3[1/K]*T^2/2)"}   # an enthalpy H(T)
        flux:
          - {expression: "-45[W/(m*K)] * diff(T, x)"}
          - {expression: "-45[W/(m*K)] * diff(T, y)"}
        source: 1 MW/m^3
```

- `flux` must read the field (usually through `diff(<field>, <coordinate>)`):
  a flux that does not leaves the field without a spatial operator. Both
  `flux` and `source` go to Newton's residual when they read the field, else
  to the right-hand side.
- `storage` S(u) is the conservative way to write a time term that depends on
  the field (a `damping` that reads the field is refused and points here). A
  transient step takes (S(uⁿ⁺¹) − S(uⁿ))/Δt, not θ-weighted, and solves each
  step by Newton's method (ADR 0024); `damping`, when given with it, is added
  as d_a u + S(u). `storage` may not read time, `diff` or the fields of other
  physics (the scheme replaces only the own field by its old value); one that
  does not read the field is warned (its time derivative is zero).
- Without `mass`, `damping` and `storage` the physics is quasi-static.
- The conditions are those of the coefficient form below, with Γ the written
  flux. `omphys verify` works on the general form too (`--per-term` gives only
  the whole equation: the flux is one expression).

## The weak form

With `form: weak` the integrand itself is written (ADR 0026 section 9), in
the standard weak-form sign convention: the contributions sum to zero,

$$
\sum \int_\Omega W \,dx + \sum \int_{\Gamma} W_b \,ds = 0 ,
$$

so an expression written in that convention elsewhere works as is. `test(<field>)` is
the test function, with the unit of the field; `grad(a)` is a gradient (a
vector with one entry per coordinate), `dot(a, b)` and `inner(a, b)` the
products of two vectors (`inner` also of two scalars), with UFL's names.

```yaml
    equation:
      form: weak
      field: c
      unit: mol/m^3
      source_unit: mol/(m^3*s)
      weak:                           # domain contributions W, each in [f]·[u]
        - {expression: "-2e-10[m^2/s]*inner(grad(c), grad(test(c)))"}
        - {expression: "-1e-4[1/s]*(1 + c/1[mol/m^3])*c*test(c)"}
        - {expression: "1e-6[mol/(m^3*s)]*test(c)"}
      coefficients: {damping: 1}      # the time terms: mass, damping, storage
    boundary_conditions:
      - type: weak_contribution       # a boundary contribution W_b, in [f]·m·[u]
        boundaries: coating
        contribution: {expression: "(1e-7[mol/(m^2*s)] - 1e-6[m/s]*c)*test(c)"}
      - {type: dirichlet, boundaries: outer, c: 0 mol/m^3}
```

- **Linear in the test function.** Every additive term must hold `test(u)`
  exactly once: `omphys validate` refuses, with the column, a term without it
  (`u*test(u) + 1`), a product of two (`test(u)*test(u)`), and a test function
  in a denominator, a power, a function (`exp(test(u))`) or `if`. A
  contribution is a scalar (`grad(u)` alone is refused: use `dot` or `inner`).
- **Units.** A domain contribution has the unit `source_unit` × `unit`, a
  boundary one `source_unit` × m × `unit`; both are checked like any value.
- **What may appear.** The coordinates, `t`, the field and the fields of other
  physics, `diff`, and `grad` of the field, of other fields and of the test
  function (no second derivatives). `test`, `grad`, `dot` and `inner` are
  refused everywhere else.
- **Time.** The time terms are not written in `weak`: `damping` (d_a),
  `storage` (S) and `mass` (e_a) under `coefficients:` mean what they mean in
  the general form (the residual gains ∫ d_a ∂u/∂t v or ∫ ∂S(u)/∂t v).
- **Solving.** A contribution that reads the field goes to Newton's residual
  (one iteration when the form is linear in the field), one that does not to
  the right-hand side. At least one contribution must read the field. On
  axisymmetric models the measures carry 2πr (as in the other forms), so
  `-inner(grad(u), grad(test(u)))` is the cylindrical Laplacian and nothing
  is multiplied by r.
- **Conditions.** `dirichlet`, `flux` (−n·Γ = g − q u, with Γ the flux whose
  divergence the weak form integrated by parts) and `weak_contribution`. A
  boundary without a condition adds nothing.
- `by_region` is not available in the weak form; `omphys verify` runs the
  residual MMS (the manufactured residual comes from the weak form itself, so
  it checks convergence, not the translation).

## Systems of equations

A system is several `pde` physics, one field each, whose coefficients read one
another's fields and their derivatives (ADR 0026, N2). Each read makes the
physics need the other field (ADR 0018): physics that read each other form a
coupled group, solved with the study's `coupling_strategy`, `segregated`
(fixed point) or `monolithic` (one Newton's method, every Jacobian block by
UFL, so a coefficient reading `diff(w, x)` gives the block of `w`'s gradient).
A coefficient that reads only other fields keeps its term in `a` or `L`
(linear in the own field). For example two equations that read each other's
gradients (cross-diffusion and a drift along ∇w):

```yaml
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/m^2
      coefficients:
        diffusion: {expression: "1 + w^2"}
        convection: [{expression: "diff(w, x)"}, {expression: "diff(w, y)"}]
        absorption: 1 1/m^2
  w:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: 1
      source_unit: 1/m^2
      coefficients:
        diffusion: 1
        conservative_source: [{expression: "0.5*diff(u, x)"}, {expression: "0.5*diff(u, y)"}]
studies:
  main: {steps: [{type: stationary, coupling_strategy: monolithic}]}
```

A field read but solved by no physics, or a `diff` with the wrong unit, is
reported by `omphys validate` at the coefficient (`diff of 'c': no such field
here; fields: w, u`; `convection (beta, source_unit * m / unit): ...`). The
field of a dedicated module reads the same way: a concentration drifting along
a temperature gradient (Soret effect) is
`conservative_convection: [{expression: "1e-11[m^2/(s*K)]*diff(temperature, x)"}]`
next to a `heat_transfer` physics.

A `pde` may also be bound to a coupling role (roles match fields by name and
dimension). When the coupling writes into that role, the `pde`'s `source_unit`
must have the dimension of the role's residual: `joule_heating` adds W/m³ to
its `heat` role, so a `pde` for the temperature bound to it needs
`source_unit: W/m^3` (ρc_p as `damping`), not the same equation divided by
ρc_p in K/s (ADR 0026, section 6).

## Conditions

| Type | Meaning | Parameters |
| --- | --- | --- |
| `dirichlet` | u = r | `<field>`: [u], may vary in space and time; outer boundaries and interfaces |
| `flux` | −n·Γ = g − q u, Γ = −c∇u − αu + γ | `flux` (g, [f]·m, inward), `absorption` (q, [f]·m/[u]); at least one; outer boundaries |
| `weak_contribution` | ∫ W_b ds added to the weak form (weak form only) | `contribution` (W_b, [f]·m·[u]), linear in `test(<field>)`; outer boundaries |

A boundary without a condition has zero flux. After solving, `flow` is the
consistent outward flow of Γ through each boundary, in [f]·m³ (× m⁻¹ per
metre of depth on plane 2D models, [f]·m in 1D).

## Studies

- Stationary steps ignore `mass` and `damping`.
- Transient steps without `mass` use `damping` (θ scheme, adaptive steps); `damping` may vary
  in space only. Without `mass` and `damping` the physics is quasi-static: a
  transient step solves the stationary equation at each instant, and no
  initial value is needed.
- An `eigenvalue` step uses `damping` as the mass of `K φ = λ M φ`: with
  `damping: 1 s/m^2` and `diffusion: 1` its decay rates are the eigenvalues of
  `−∇²` (ADR 0051; see "Eigenvalue steps" in the model file reference). `convection` makes the
  problem non-symmetric, and its modes may oscillate; an `eigenfrequency` step
  refuses it, already in `omphys validate`.
- An `eigenfrequency` step uses `mass` (a wave equation, a membrane): with
  `mass: 1 s^2/m^2` and `diffusion: 1` its angular frequencies are the square roots of
  the eigenvalues of `−∇²`. A `mass` that is not zero makes the field second order in time,
  so an `eigenvalue` step is refused for it, and `storage` next to it is refused in an
  `eigenfrequency` step.
- With `damping` next to `mass`, an `eigenfrequency` step gives the **damped modes**,
  `(λ² M + λ C + K) u = 0` for the free motion `u e^(λt)`, with
  `λ = −ζω₀ ± iω₀√(1 − ζ²)` (ADR 0051):
  - A conjugate pair is one mode. `modes: 6` gives the six of smallest `|λ|`, and with
    `around: f` the six closest to `i 2π f`, which costs one factorisation of a real matrix of
    twice the size. A mode that
    does not oscillate has two real `λ`, which are two modes in this count, and the faster
    one may be beyond the last given. Strong damping gives slow real `λ`, which come before
    the oscillating modes: ask for more modes then.
  - Each mode in `manifest.json` and in `<name>_eigenvalues.csv` has `eigenvalue_real` and
    `eigenvalue_imaginary` (`λ`, in 1/s), `damped_frequency` (`|Im λ|/2π`, Hz), `damping_ratio`
    (`−Re λ/|λ|`) and `eigenvalue_error` (what rounding and the solver's tolerance may move `λ`,
    not the error of the mesh). `frequency` is `|λ|/2π` and `eigenvalue` is `|λ|²`: the
    undamped values only if the damping is proportional (`C = a M + b K`).
  - Flags: `overdamped` (real `λ`; no `frequency`), `unstable` (it grows: `Re λ > 0`) and
    `sensitive` (`λ` uncertain by more than 1e-3 of its size, close to critical damping).
  - The shapes are `a + i b`: `a` in the usual file and `b` in `<file>_imaginary`, at the
    same mode number. The field is `e^(Re λ t) (a cos ωt − b sin ωt)`, `ω = Im λ`. `max` makes
    the largest `|a + i b|` 1, `mass` makes `aᵀ M a + bᵀ M b = 1`.
  - A field that nothing holds (no `dirichlet` condition, `absorption` or boundary absorption)
    has a mode with `λ = 0`, flagged `rigid`, and, if the damping acts on it, another real one:
    the decay of its speed (`−d_a/e_a` for uniform coefficients). A decay below 5e-7 of the
    fastest frequency of the mesh cannot be told from rounding, and is refused.
  - With terms that read the field, the modes are those about the solution of the step before, with `prestress: previous`
    (a mode that grows, `unstable`, says that this solution does not last):

    ```yaml
    steps:
      - {type: stationary}
      - {type: eigenfrequency, modes: 6, prestress: previous}
    ```

  - Not taken yet: periodic constraints, which the step takes without `damping`. The options of the eigensolver start with `pep_`, or with `eps_` if `around` is
    not 0.
- Both need a symmetric operator: `convection` and `conservative_convection` are refused
  in them, unless they cancel. Terms that read the field need a stationary step before and
  `prestress: previous` (small oscillations about that solution); the flux of the general
  form always reads it. So does a stiffness that varies in time, or with a state or global variable: its
  modes are those at the end of that step. In any other equation the solution changes nothing, and
  `omphys validate` refuses `prestress: previous`.
- Transient steps with `mass` solve `e_a u_tt + d_a u_t − ∇·(…) + … = f` by generalized-α, as
  the solids (ADR 0028; "Time schemes" in the model file reference): `spectral_radius` 1 keeps
  the energy, below it damps what the steps do not resolve; fixed or adaptive steps. The rate
  of the field has an initial value, `initial: {u: ..., u_rate: ...}`, zero by default.
  `damping` and the Rayleigh damping of the physics add up. The consistent `flow` balances the
  inertia and the damping too, at the instant given with it (α_f Δt before the end of the step). Stationary steps ignore `mass`, with a note.
- Refused with `mass` in a transient step, in `omphys validate`: a region without `mass`;
  `storage`; `dynamics: quasi_static` (remove `mass` instead); co-simulation;
  state variables and events (ADR 0028).

```yaml
physics:
  wave:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/m^2
      coefficients: {mass: 1 s^2/m^2, damping: 0.1 s/m^2, diffusion: 1}   # speed 1 m/s
    initial: {u: {expression: "sin(pi*x/1[m])"}, u_rate: 0 1/s}
studies:
  main:
    steps:
      - {type: transient, span: {end: 2 s, step: 0.01 s}, spectral_radius: 1}
```
- With `convection` or `conservative_convection` and a `diffusion` that do not
  depend on a field (the own or another physics'), `omphys run` measures the
  largest cell Péclet number |α + β| h / (2 c_v) (c_v the diffusion along the flow, h the cell diameter)
  and leaves a note when it exceeds 1: the solution may oscillate, as no
  stabilisation is offered yet. The note is printed and kept in `manifest.json`
  (`engine.notes`), also when the physics is solved in a coupled group. In an `eigenvalue` step the note
  says that the decay rates may be far off, and there the coefficients may read a field of an earlier step.
- A coefficient that reads the field of another physics makes the physics
  need it (ADR 0018): the solve order and coupled groups take it into account,
  and `omphys validate` lists the read (`u reads w from w (equation: source)`).
  The field must be solved wherever the coefficient acts (ADR 0025, rule 3):
  in the physics' regions for a coefficient of the equation (except the
  regions whose `by_region` entry replaces it), in the entry's regions for a
  `by_region` one. Otherwise `omphys validate` reports, at the coefficient's
  key, `physics u, equation: source reads w in gel, but w is solved by physics
  w only in tissue`.

## In the run manifest

`manifest.json` keeps, under `physics.<label>.equation`, the equation as
solved: `form`, `field`, `unit`, `source_unit`, every coefficient as written
(`value`, a text or lists of texts) with its `symbol`, its SI `unit` and the
form its `term` went to, the same for each `by_region` entry (with its
`regions`) and for the terms of each `flux` condition (`flux_conditions`),
and `linear`. The weak form adds `weak` (each contribution as written, with its
unit and `term`, `N` or `L`) and `weak_conditions`:

| `term` | Meaning |
| --- | --- |
| `a` | multiplies the field; assembled once |
| `L` | right-hand side |
| `m` | the mass form: `mass` when given and not zero (transient and eigenfrequency steps), else `damping` |
| `c` | the damping form: `damping` next to `mass`, in transient and eigenfrequency steps |
| `N` | Newton's residual: the coefficient reads the field (or, multiplying it, time) |
| `storage` | the general form's `storage`, and `damping` with it: differenced in time (ADR 0024) |
| `none` | not solved: a zero `mass`, or `storage` next to `mass` |

```json
"convection": {"symbol": "beta", "value": ["1 m/s"], "unit": "m/s", "term": "a"}
"storage": {"symbol": "S", "value": "4*u", "unit": "1", "term": "storage"}
```

A physics solved through its storage is also listed in
`engine.nonlinear_storage`.

## Verification of your own equation

`omphys verify model.yaml` solves the equation with a manufactured solution on
meshes refined by halves and prints the L2 and H1 rates (expected p + 1 and p);
`--per-term` repeats it for each term with the diffusion (the `flux` boundaries
held at the manufactured solution) and for each `flux` condition with the
diffusion alone, so a failure names the term or the condition. See [Verify your own equation](../how-to/verify-your-own-equation.md).

## Validation rules

Unknown keys and coefficients, units, vector lengths, a positive (definite)
constant diffusion, a spatial term (`diffusion` or `conservative_convection`;
`flux` in the general form) on every region, a general-form `flux` that reads
the field and a `storage` that reads only its own field, weak contributions
linear in the test function with a term that reads the field, `by_region` regions that exist, lie in the physics' regions
and appear once, a field name free for expressions (not `x, y, z, r, t, pi` or a
function name) and solved by no other physics; a warning when a quasi-static
equation has no Dirichlet condition and no absorption (the solution is then
determined only up to a constant).

Theory and verification: [the theory page](../theory/pde.md). How to write a
model: [Write your own equation](../how-to/write-your-own-equation.md).
