# The `pde` physics (coefficient and general forms)

Module `omphys-pde` (ADR 0026). A physics of type `pde` solves one scalar
equation written in the model file, for problems no dedicated module covers.
Its field, its unit and its conditions come from the `equation` block.

```yaml
physics:
  drug:
    type: pde
    equation:
      form: coefficient               # coefficient or general (below)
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

| Key | Symbol (COMSOL) | Unit | Shape | May depend on |
| --- | --- | --- | --- | --- |
| `mass` | e_a | [f]·s²/[u] | scalar | space (see below) |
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

`diff` is not offered in boundary conditions, nor of the fields of other
physics (ADR 0026, PR 7).

Units are checked by `omphys validate`: a wrong one is reported at its key
with the rule, e.g. `diffusion (c) must have the dimension of m**2/s
(source_unit * m**2 / unit)`.

## The general form

With `form: general` the flux and the source are written directly, and a
conserved quantity may carry the time term (COMSOL's General Form PDE, plus
the conservative storage of ADR 0024):

$$
d_a \frac{\partial u}{\partial t} + \frac{\partial S(u)}{\partial t} + \nabla\cdot\Gamma = F
$$

| Key | Symbol (COMSOL) | Unit | Shape | May depend on |
| --- | --- | --- | --- | --- |
| `mass` | e_a | [f]·s²/[u] | scalar | space (refused in transient steps, as above) |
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

## Conditions

| Type | Meaning | Parameters |
| --- | --- | --- |
| `dirichlet` | u = r | `<field>`: [u], may vary in space and time; outer boundaries and interfaces |
| `flux` | −n·Γ = g − q u, Γ = −c∇u − αu + γ | `flux` (g, [f]·m, inward), `absorption` (q, [f]·m/[u]); at least one; outer boundaries |

A boundary without a condition has zero flux. After solving, `flow` is the
consistent outward flow of Γ through each boundary, in [f]·m³ (× m⁻¹ per
metre of depth on plane 2D models, [f]·m in 1D).

## Studies

- Stationary steps ignore `mass` and `damping`.
- Transient steps use `damping` (θ scheme, adaptive steps); `damping` may vary
  in space only. Without `mass` and `damping` the physics is quasi-static: a
  transient step solves the stationary equation at each instant, and no
  initial value is needed.
- `mass` (second-order time) is refused by transient steps until Omphys has a
  second-order scheme (ADR 0026): `omphys validate` reports it at the `mass`
  key, naming the study and step; stationary steps get a note that it is
  ignored.
- With `convection` or `conservative_convection` and a `diffusion` that do not
  depend on the field, `omphys run` measures the largest cell Péclet number
  |α + β| h / (2 c_v) (c_v the diffusion along the flow, h the cell diameter)
  and leaves a note when it exceeds 1: the solution may oscillate, as no
  stabilisation is offered yet. The note is printed and kept in `manifest.json`
  (`engine.notes`), also when the physics is solved in a coupled group.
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
and `linear`:

| `term` | Meaning |
| --- | --- |
| `a` | multiplies the field; assembled once |
| `L` | right-hand side |
| `m` | the mass form of `damping` (transient steps) |
| `N` | Newton's residual: the coefficient reads the field (or, multiplying it, time) |
| `storage` | the general form's `storage`, and `damping` with it: differenced in time (ADR 0024) |
| `none` | `mass`, not solved |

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
the field and a `storage` that reads only its own field, `by_region` regions that exist, lie in the physics' regions
and appear once, a field name free for expressions (not `x, y, z, r, t, pi` or a
function name) and solved by no other physics; a warning when a quasi-static
equation has no Dirichlet condition and no absorption (the solution is then
determined only up to a constant).

Theory and verification: [the theory page](../theory/pde.md). How to write a
model: [Write your own equation](../how-to/write-your-own-equation.md).
