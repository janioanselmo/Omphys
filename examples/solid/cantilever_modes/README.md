# Natural frequencies of a steel cantilever

A steel beam of square section (`solid_mechanics`, 3D, P2), clamped at one end
(`fixed`) and free elsewhere. An `eigenfrequency` step (ADR 0028) gives its six
lowest natural frequencies and mode shapes, checked against beam theory.

```bash
omphys run examples/solid/cantilever_modes/model.yaml   # results in results/cantilever_modes/
```

## Data

| Quantity | Symbol | Value |
| --- | --- | --- |
| Length | L | 1 m |
| Section | b × h | 50 mm × 50 mm (I = b h³ / 12 = 5.208 × 10⁻⁷ m⁴, A = 2.5 × 10⁻³ m²) |
| Young's modulus, Poisson's ratio | E, ν | 200 GPa, 0.3 |
| Density | ρ | 7850 kg/m³ |

## Analytical solution

```text
Euler-Bernoulli:  f_n = (β_n L)² / (2π L²) · sqrt(E I / (ρ A)),  β_1 L = 1.8751, β_2 L = 4.6941
                  f_1 = 40.77 Hz (twice: bending in y and in z, equal for a square section)
                  f_2 = 255.5 Hz (twice)
```

At L/h = 20, shear and rotary inertia (Timoshenko) lower the second pair by about
1 %; the first pair is within 0.2 %.

## What to look at

- The run summary and `manifest.json`, `modes`: the frequencies in Hz, with the
  eigenvalue `ω²` (1/s²) and the relative residual of each mode.
- `effective_mass_y` and `effective_mass_z` in the same entries (and in
  `cantilever_modes_eigenvalues.csv`): the first pair of modes, added up, moves about
  61 % of the beam's mass (`total_mass`) in each direction, the second pair about 19 %.
  The run summary gives the shares, one line per direction.
- `modes_solid.xdmf` in ParaView (`Xdmf3` reader): one "time step" per mode, the
  time value being the mode number (1 to 6), not the frequency. *Warp By Vector*
  shows each shape; with `normalization: max` the largest displacement of each
  mode is 1 (a mode's scale is arbitrary). The two modes of a pair are any two
  orthogonal bending directions: their orientation may change between runs or
  numbers of processes.
