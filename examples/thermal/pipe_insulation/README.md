# Pipe insulation (axisymmetric)

Steady conduction through the insulation of a steam pipe, solved as a
`2d_axisymmetric` model: the mesh is the half-section (r, z), and every integral
is weighed by 2πr, so the result is the one of the full cylinder. It checks the
axisymmetric formulation against the closed-form radial solution.

```bash
omphys run examples/thermal/pipe_insulation/model.yaml   # results in results/pipe_insulation/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Inner radius (pipe surface) | r₁ | 5 cm |
| Outer radius | r₂ | 8 cm |
| Length (ends insulated) | | 10 cm |
| Thermal conductivity (illustrative, mineral wool) | k | 0.04 W/(m·K) |
| Pipe surface temperature | T₁ | 150 °C |
| Heat transfer coefficient | h | 10 W/(m²·K) |
| Air temperature | T∞ | 20 °C |

## Analytical solution

With insulated ends the temperature depends on r only. Conduction through the
layer and convection outside are in series (per metre of pipe):

```text
T(r) = T₁ - (T₁ - T∞) ln(r/r₁) / (ln(r₂/r₁) + k/(h r₂))
ln(r₂/r₁) = 0.470004,  k/(h r₂) = 0.05
T(r₂) = 305.650 K (32.50 °C)
q' = 2π k (T₁ - T(r₂)) / ln(r₂/r₁) = 62.83 W/m
```

The example's mesh (5 mm, P1) gives 305.633 K on the outer surface, 0.017 K
below the exact value; the logarithm is not in the P1 space. With a 1 mm mesh
the error is about 9e-7 relative (P1) and 3e-9 (P2), which the integration
tests check (`modules/heat/tests/integration/test_heat_axisymmetric.py`).
