# Hollow sphere from shapes

Steady conduction through a spherical shell whose geometry is built from two
Gmsh spheres with a boolean difference (`geometry.source.shapes`, ADR 0046):
the region `wall` is `{difference: [ball, hole]}`, and the boundaries are named
by the sphere they lie on (`hole.outer`, `ball.outer`). The run manifest
(`manifest.json`, key `geometry`) reports the mapping: the expression of each
region with its exact volume, and the sides, faces and area of each boundary.

```bash
omphys run examples/thermal/hollow_sphere/model.yaml   # results in results/hollow_sphere/ next to the model
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Inner radius (cavity) | rᵢ | 1 cm |
| Outer radius | rₒ | 2 cm |
| Thermal conductivity (illustrative) | k | 10 W/(m·K) |
| Cavity temperature | Tᵢ | 400 K |
| Outer surface temperature | Tₒ | 300 K |

## Analytical solution

```text
T(r) = Tₒ + (Tᵢ - Tₒ) (1/r - 1/rₒ) / (1/rᵢ - 1/rₒ)      T(1.5 cm) = 333.33 K
Q = 4π k (Tᵢ - Tₒ) / (1/rᵢ - 1/rₒ) = 251.3 W
```

`omphys run` prints the temperature at the probe `mid_wall` (r = 1.5 cm) and the
heat flow through each sphere: 332.99 K and 249.5 W with the 2 mm mesh of
`model.yaml`, close to the exact values: the flat facets of the mesh only
approximate the spheres.

The same shell, with P2 elements, is checked against this solution in
`modules/heat/tests/integration/test_heat_csg.py`: the L2 error falls by about
4 each time the mesh size halves (1.0e-2 relative at 2 mm), limited by the
straight facets that approximate the spheres. The same file solves it as a
`2d_axisymmetric` annulus centred on the axis (a half annulus in r–z).
