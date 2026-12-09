# Copper busbar with a voltage between its ends

Stationary electric currents in a bar: one end at a fixed potential, the other
grounded, the four lateral faces insulated. It checks `omphys run` against
Ohm's law, through the boundary `current` reported in `manifest.json`.

```bash
omphys run examples/electric/busbar/model.yaml        # results in results/busbar/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Length | L | 100 mm |
| Cross-section | A | 10 mm × 5 mm = 5 × 10⁻⁵ m² |
| Electrical conductivity (copper, 293 K) | σ | 5.96 × 10⁷ S/m |
| Voltage | U | 10 mV |

## Analytical solution

The current density is uniform, so the potential is linear along the bar:

```text
R = L / (σ A) = 0.1 / (5.96e7 × 5e-5) = 3.3557e-5 Ω   (33.56 µΩ)
I = U / R = 298.0 A
V(x) = U (1 - x / L)
```

## What to look at

- `manifest.json`, `boundary_quantities`: `current` is +298.0 A on `ground_end`
  (current leaves there) and −298.0 A on `terminal` (it enters); both are the
  consistent currents, exact to round-off for this linear field.
- `steady_electric_probes.csv`: the potential along the axis, 10 mV to 0, linear.
- The XDMF file of `electric_potential`, in ParaView.

The theory page is `docs/theory/electric-currents.md` in the documentation.
