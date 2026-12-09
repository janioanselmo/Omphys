# Steel cantilever with a load at the free end

A thin steel beam in plane stress (`solid_mechanics_plane_stress`), clamped at
one end (`fixed`) and loaded at the other by a downward traction. It checks
`omphys run` against beam theory, through the deflection on the probes and the
reaction force reported in `manifest.json`.

```bash
omphys run examples/solid/cantilever/model.yaml      # results in results/cantilever/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Length | L | 2 m |
| Height | h | 100 mm (per metre of depth: I = h³/12 = 8.333 × 10⁻⁵ m⁴/m) |
| Young's modulus, Poisson's ratio | E, ν | 200 GPa, 0.3 |
| Load at the free end | P | 1 kN per metre of depth (10 kPa over the 100 mm end) |

## Analytical solution

```text
Euler-Bernoulli:      δ = P L³ / (3 E I) = 1000 × 8 / (3 × 2e11 × 8.333e-5) = 0.1600 mm
Timoshenko (shear):   δ_s = P L / (κ G h) = 0.0003 mm   (κ = 5/6, G = E / (2 (1 + ν)))
Reaction at the clamp: +1000 N/m upward, and a moment P L = 2 kN·m/m
Bending stress at the clamp: σ = 6 P L / h² = 1.2 MPa (top and bottom fibres)
```

## What to look at

- `steady_solid_probes.csv`: `displacement[1]` along the neutral axis, 0 at the
  clamp to −0.1602 mm at the tip (Euler-Bernoulli plus a little shear). The probe
  summary printed by `omphys run` gives the first component (`displacement[0]`).
- `manifest.json`, `boundary_quantities`: `reaction_force_y` is +1000 N/m on
  `clamped` (the support holds the load up) and −1000 N/m on `tip` (the load);
  `reaction_force_x` is 0 on both.
- `steady_solid.xdmf` (displacement) and `steady_solid_von_mises_stress.xdmf` in ParaView (use the
  `Xdmf3` reader; Warp By Vector shows the deformed beam). The stress peaks at
  about 1.2 MPa at the corners of the clamp.
- With `discretization: {degree: 1}` the same mesh gives a deflection about 8 %
  smaller: P1 triangles lock in bending.

The theory page is `docs/theory/solid-mechanics.md` in the documentation.
