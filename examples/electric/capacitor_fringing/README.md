# Capacitor with fringing field

Two metal discs in air, one at 100 V and one grounded: `electrostatics` (ADR 0049) with the
field that spreads around the edges, which the parallel-plate formula leaves out. It shows
conductors left out of the mesh, the capacitance matrix and the force between the discs.

```bash
omphys run examples/electric/capacitor_fringing/model.yaml   # results in results/capacitor_fringing/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Radius of the discs | R | 5 mm |
| Thickness of the discs | t | 0.5 mm |
| Gap | d | 1 mm |
| Relative permittivity of air | ε_r | 1.0006 (illustrative) |
| Voltage | U | 100 V |

The model is axisymmetric (r, z). The air ends at r = 20 mm and z = ±10 mm, where no
condition means no normal displacement.

## What to look at

| Quantity | This model | Parallel plates, no fringing |
| --- | --- | --- |
| Capacitance | 0.978 pF | ε π R² / d = 0.696 pF |
| Force on each disc | 3.79 µN, attractive | ε π R² U² / (2 d²) = 3.48 µN |

- **Capacitance:** `two_terminal_capacitance` under `engine.matrices` in `manifest.json`, and
  `main_es_capacitance_matrix.csv`. The fringing field adds 41 %.
- **Force:** `maxwell_force_z` in `boundary_quantities`. It grows less than the capacitance
  (9 %): the field at the edges and on the backs of the discs barely depends on the gap.
- **Field:** `main_es_electric_field_norm_probes.csv`, along the middle plane: uniform,
  100 kV/m, between the discs, and fading beyond r = 5 mm.

## How good are these numbers

- **Mesh:** on 0.5, 0.25 (this model) and 0.125 mm the capacitance is 0.9819, 0.9781 and
  0.9767 pF, the force 3.799, 3.786 and 3.781 µN. The edges of the discs are singular, so
  convergence is slow.
- **Air box:** one twice as large gives 0.982 pF (+0.4 %).
- **Against a formula:** Kirchhoff's approximation for thin discs in open space,
  C = (ε π R² / d) [1 + d/(πR) (ln(16πR/d) − 1)], gives 0.896 pF. The discs here are thick, and
  their rims hold charge too: with t = 0.2 and 0.1 mm the model gives 0.948 and 0.935 pF.

For a check against an independent code, on a similar capacitor with a dielectric slab in a
grounded can, see `benchmarks/validation/capacitor_fringing_reference`.
