# Boundary layer (generic PDE, coefficient form)

A convection–diffusion–reaction equation written in the model file with the
`pde` physics (ADR 0026), no dedicated module needed:

```
−∇·(c ∇u) + β·∇u + a u = 0       c = 0.01 m²/s,  β = (1, 0) m/s,  a = 1 1/s
```

on a strip 1 m long and 10 cm high, with `u = 1 mol/m³` at the inlet (`x = 0`)
and `u = 0` at the outlet (`x = 1 m`). The walls have no condition (zero flux),
so `u` varies only along `x`. Convection dominates (Péclet `β L / c` = 100): the
field decays slowly with the reaction and drops to zero in a layer about
`c / β` = 1 cm thick at the outlet.

```bash
omphys run examples/pde/boundary_layer/model.yaml
```

## The closed form

`−c u'' + β u' + a u = 0` has the roots `λ₁,₂ = (β ± sqrt(β² + 4 a c)) / (2 c)`,
`λ₁` = 100.990 1/m (the layer) and `λ₂` = −0.990195 1/m (the reaction decay).
With `u(0) = 1`, `u(L) = 0`:

```
u(x) = A e^{λ₁ (x − L)} + B e^{λ₂ x},   B = 1 / (1 − e^{−λ₁ L} e^{λ₂ L}),   A = −B e^{λ₂ L}
```

(`A` = −0.371504, `B` = 1 to 10⁻⁴⁴). The outward `flow` of the flux
`Γ = −c ∇u` is `c u'(0) H` at the inlet and `−c u'(L) H` at the outlet, per
metre of depth (`H` = 10 cm; a plane 2D model).

## Computed against exact

P1 elements on a 2.5 mm mesh (36 844 triangles; four elements across the layer,
cell Péclet `β h / (2 c)` = 0.125, so Galerkin needs no stabilisation). Run
with the WSL2 environment on 09/12/2026:

| Quantity | Computed | Exact | Where |
| --- | --- | --- | --- |
| `u` at x = 0.5 m | 0.60951 | 0.60951 | probe `middle` |
| `u` at x = 0.97 m | 0.36484 | 0.36475 | probe `centre` |
| `u` at x = 0.98 m | 0.32968 | 0.32964 | probe `centre` |
| `u` at x = 0.99 m | 0.23946 | 0.23988 | probe `centre` |
| `u` at x = 0.995 m | 0.14800 | 0.14913 | probe `centre` |
| `flow`, inlet | −9.9023e-4 mol/(m·s) | −9.9020e-4 mol/(m·s) | manifest |
| `flow`, outlet | 3.78862e-2 mol/(m·s) | 3.78861e-2 mol/(m·s) | manifest |

Values in mol/m³ unless stated. Outside the layer the field agrees to five
digits; inside it the pointwise error is below 1 % (the P1 interpolation of an
exponential over four elements), while the boundary flows, computed
consistently from the residual, agree to about 10⁻⁵. A smaller `mesh.max_size`
narrows the gap in the layer.
