# The `pde` physics (coefficient form)

Module `omphys-pde` (ADR 0026). A physics of type `pde` solves one scalar
equation written in the model file, for problems no dedicated module covers.
Its field, its unit and its conditions come from the `equation` block.

```yaml
physics:
  drug:
    type: pde
    equation:
      form: coefficient               # the only form for now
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
method), the fields of other physics, the coordinates and `t`.

Units are checked by `omphys validate`: a wrong one is reported at its key
with the rule, e.g. `diffusion (c) must have the dimension of m**2/s
(source_unit * m**2 / unit)`.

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
  second-order scheme (ADR 0026); `omphys validate` notes it.

## Validation rules

Unknown keys and coefficients, units, vector lengths, a positive (definite)
constant diffusion, a spatial term (`diffusion` or `conservative_convection`)
on every region, `by_region` regions that exist, lie in the physics' regions
and appear once, a field name free for expressions (not `x, y, z, r, t, pi` or a
function name) and solved by no other physics; a warning when a quasi-static
equation has no Dirichlet condition and no absorption (the solution is then
determined only up to a constant).

Theory and verification: [the theory page](../theory/pde.md). How to write a
model: [Write your own equation](../how-to/write-your-own-equation.md).
