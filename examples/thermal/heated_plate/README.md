# Plate heated by a non-uniform heat flux

Steady conduction in a plate heated from below by a heat flux that varies
along it, written in the model file as an expression in `x` (ADR 0015):

```yaml
heat_flux: {expression: "20[kW/m^2] + 10[kW/m^2] * cos(pi * x / 10[cm])"}
```

The top face is held at 20 °C and the ends are insulated. The model is a 2D
section of a long plate, so heat flows are per metre of depth. It checks the
spatial expressions against a closed-form solution.

```bash
omphys run examples/thermal/heated_plate/model.yaml   # results in results/heated_plate/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Length (ends insulated) | W | 10 cm |
| Thickness | H | 2 cm |
| Thermal conductivity (illustrative) | k | 20 W/(m·K) |
| Mean heat flux on the bottom face | q₀ | 20 kW/m² |
| Amplitude of its variation | q₁ | 10 kW/m² |
| Top face temperature | T₀ | 20 °C |

## Analytical solution

With y = 0 at the heated face, separation of variables gives

```text
T(x, y) = T₀ + q₀ (H - y) / k
            + q₁ W / (k π) · cos(π x / W) · sinh(π (H - y) / W) / cosh(π H / W)
```

It meets the conditions: T = T₀ at y = H; ∂T/∂x = 0 at x = 0 and x = W; and
k ∂T/∂y = -(q₀ + q₁ cos(π x / W)) at y = 0. On the heated face:

```text
T(0, 0) = T₀ + q₀ H / k + q₁ W tanh(π H / W) / (k π) = 322.013 K (48.86 °C)
T(W, 0) = T₀ + q₀ H / k - q₁ W tanh(π H / W) / (k π) = 304.287 K (31.14 °C)
heat flow through the cooled face = q₀ W = 2000 W/m (the cosine integrates to zero)
```

The example's mesh (2 mm, P1) gives 322.011 K at the hottest corner, 0.0025 K
below the exact value, and 2000 W/m through the cooled face to round-off (the
reported flow is the consistent one, so it closes the energy balance with the
prescribed flux of the heated face; the flow from the gradient of the P1 field
was 1999.4 W/m, 0.03 % low); the integration test
`modules/heat/tests/integration/test_heat_expressions.py` runs this file and
checks both.
