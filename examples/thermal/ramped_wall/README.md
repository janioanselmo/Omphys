# Wall with a ramped surface temperature

A steel wall whose front face is heated at a steady rate, written in the model
file as a fixed temperature that varies in time (ADR 0015):

```yaml
temperature: {expression: "20[degC] + 5[K/min]*t"}
```

The back face is insulated and the wall starts at 20 °C. The backend
interpolates the face temperature again at every time level (also in the
Crank-Nicolson start-up half-steps). It checks time-dependent Dirichlet data
against a series solution.

```bash
omphys run examples/thermal/ramped_wall/model.yaml   # results in results/ramped_wall/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Thickness | L | 2 cm |
| Thermal conductivity (illustrative) | k | 15 W/(m·K) |
| Density | ρ | 8000 kg/m³ |
| Specific heat | c_p | 500 J/(kg·K) |
| Diffusivity | α = k/(ρ c_p) | 3.75e-6 m²/s |
| Heating rate of the front face | β | 5 K/min |
| Initial and starting temperature | T₀ | 20 °C |

## Analytical solution

With x = 0 at the front face, θ = T − T₀ satisfies θ(0, t) = β t, ∂θ/∂x = 0 at
x = L and θ(x, 0) = 0:

```text
θ(x, t) = β t + β (x² − 2 L x) / (2 α)
          + Σₙ 2 β / (α L λₙ³) · sin(λₙ x) · exp(−α λₙ² t),   λₙ = (2n − 1) π / (2 L)
```

The series dies out after a few times L²/α ≈ 107 s; then the back face follows
the front one with a constant lag β L² / (2 α) = 4.444 K. At t = 10 min:

```text
T(0, 600 s) = 343.150 K (70.00 °C)
T(L, 600 s) = 338.706 K (65.56 °C)
```

The example (P1, 0.5 mm, Crank-Nicolson with 5 s steps) gives 338.70556 K on
the back face, within 1e-7 K of the series; the integration test
`modules/heat/tests/integration/test_heat_dirichlet.py` runs this file and
checks it.
