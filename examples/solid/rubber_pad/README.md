# Rubber pad compressed between two bonded plates

A disc of soft rubber, 100 mm across and 20 mm high, bonded to two rigid plates;
the upper plate moves down by 2 mm (10 % of the height). Rubber is practically
incompressible (ν = 0.5): the displacement-only form would lock, so the model
uses the mixed displacement-pressure form (`formulation: mixed`, Taylor-Hood
P2-P1, ADR 0037) with the incompressible neo-Hookean material, in 2D
axisymmetric. The squeeze is applied in 5 increments (a quasi-static transient
step).

```bash
omphys run examples/solid/rubber_pad/model.yaml      # results in results/rubber_pad/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Radius, height | R, h | 50 mm, 20 mm (shape factor S = R / (2 h) = 1.25) |
| Young's modulus, Poisson's ratio | E, ν | 3 MPa, 0.5 (shear modulus μ = E / 3 = 1 MPa) |
| Squeeze | δ | 2 mm (10 %), in 5 increments |

## Estimate

A bonded incompressible disc is much stiffer in compression than the material:
for small strains its compression modulus is about E_c = E (1 + 2 S²)
(Gent and Lindley, 1959), here 12.4 MPa, so the force is about

```text
F ≈ E_c (δ / h) π R² = 12.4e6 × 0.1 × 7.85e-3 = 9.7 kN
```

The computed force (2.5 mm triangles) is 11.2 kN: the estimate is a
small-strain one (the neo-Hookean stiffens as the pad bulges), so it is a check
of order of magnitude, not a verification (the verification is in
`modules/solid/tests/integration/test_solid_incompressible.py`).

## What to look at

```text
solid.displacement: -0.002 to 0.00373694 m at t = 1 s
solid.pressure: -259527 to 2.27686e+06 Pa at t = 1 s
solid.reaction_force_z through base: 11217.7 N at t = 1 s
solid.reaction_force_z through top: -11217.7 N at t = 1 s
```

- `pressure` (`squeeze_solid_pressure.xdmf`): highest at the centre of the pad
  (about 2.3 MPa), falling towards the free rim, the parabolic profile of a
  squeezed incompressible layer; it is an unknown of the mixed form, not
  computed from the displacement.
- The rim bulges outwards by 3.7 mm (`displacement`, radial component; the probe
  line `mid_plane` samples it at mid-height).
- The plates hold the same force, 11.2 kN, with opposite signs.
- In ParaView, open `squeeze_solid.xdmf` with the `Xdmf3` reader and apply *Warp
  By Vector* to see the bulge.
- Without the mixed form (`material_model: neo_hookean`, the default
  `formulation: displacement`, `poissons_ratio: 0.4999`) Newton's method does not
  converge at the last increment on this mesh: the displacement-only form cannot
  carry the incompressibility (volumetric locking).
