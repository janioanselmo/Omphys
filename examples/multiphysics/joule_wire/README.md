# Copper wire heated by its own current (Joule heating)

Electric currents and heat transfer coupled by `joule_heating` (module
`omphys-multiphysics`, ADR 0018): the current through the wire heats it with
σ|∇V|², and the conductivity of copper falls with the temperature, so the two
physics read each other and are solved together, segregated, to a fixed point.
2D axisymmetric model (r, z), P2 elements.

```bash
omphys validate examples/multiphysics/joule_wire/model.yaml   # prints the coupled group
omphys run examples/multiphysics/joule_wire/model.yaml        # results in results/joule_wire/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Radius, length | R, L | 1 mm, 10 cm |
| Voltage | U | 10 mV |
| Electrical conductivity (copper) | σ(T) | 5.96 × 10⁷ S/m at 293 K, table with α = 3.93 × 10⁻³ 1/K |
| Thermal conductivity | k | 400 W/(m K) |
| Convection at the surface | h, T∞ | 20 W/(m² K), 293 K |

The ends are thermally insulated (a long wire), so the heat leaves only through
the surface.

## Estimate

The field is axial and uniform, E = U/L = 0.1 V/m, and the radial temperature
drop inside the wire is tiny (q R²/(4k) ≈ 0.35 mK), so the wire sits at the
surface temperature, which balances the Joule heat against the convection:

```text
T = T∞ + σ(T) E² R / (2 h)        (fixed point: σ ≈ 5.65e7 S/m, T ≈ 307.1 K)
I = σ(T) E π R² ≈ 17.75 A,        P = U I ≈ 0.1775 W
```

## What to look at

- The `coupling` lines of `omphys run` (and `coupling` in `manifest.json`): the
  group `electric + heat`, the settings (tolerance 1e-8), the fixed-point
  iterations (2 here: the potential stays linear along the wire, so only the
  temperature level moves) and the last residuals.
- `joule.joule_power`: 0.1775 W, equal to U I and to the heat flow out through
  `surface` (`heat.heat_flow`).
- `heat.temperature`: 307.12 K, against the estimate above.

The theory page is `docs/theory/multiphysics.md` in the documentation.
