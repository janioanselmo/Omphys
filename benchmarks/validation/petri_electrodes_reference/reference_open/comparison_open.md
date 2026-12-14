# Petri dish (example parameters): Omphys and scikit-fem (open reference, ADR 0054)

Written by `reference_open/compare.py` from `results_skfem.json` (scikit-fem 12.0.2, numpy 2.5.5, scipy 1.18.1, pyamg 5.4.1, meshio 5.3.5) and
`results_omphys.json` (main of 2026-12-13 (dolfinx 0.11.0, WSL2)). **Fictitious parameters**
(`parameters.example.yaml`), not the author's model. Both codes read the same Gmsh meshes
(`make_mesh.py --near N --far 6`, N the size at the films in mm), P2 for the potential and
the temperature, backward Euler with dt = 1 s to 10 s.

## Runs

| Mesh | Tetrahedra | Unknowns, potential (scikit-fem) | Unknowns, temperature (scikit-fem) | scikit-fem run time (s) | Omphys run time (s) |
| --- | --- | --- | --- | --- | --- |
| near0.8 | 21946 | 15371 | 32482 | 34.5 | 127 |
| near0.4 | 53660 | 37724 | 75849 | 89.1 | 280 |
| near0.25 | 118685 | 83705 | 162869 | 151.5 | 815 |

## Same mesh: Omphys minus scikit-fem

Absolute (unit of the column) and relative; last column: largest |difference| of the
temperature at the three probes over the ten outputs (K).

| Mesh | Current (A) | V `gap` (V) | V `above_gap` (V) | V `far` (V) | ΔT `gap` at 10 s (K) | ΔT `above_gap` at 10 s (K) | T, every output (K) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| near0.8 | +7.8e-18 (+2e-15) | -5.7e-14 (-2e-14) | -6.3e-14 (-3e-14) | +2.5e-09 (+1e-09) | -1.8e-09 (-3e-08) | -3.5e-10 (-1e-08) | 1.8e-09 |
| near0.4 | +7.8e-18 (+2e-15) | +7.0e-14 (+3e-14) | +8.1e-14 (+3e-14) | +2.5e-14 (+1e-14) | +1.2e-09 (+2e-08) | +5.7e-10 (+2e-08) | 1.8e-09 |
| near0.25 | +6.9e-18 (+2e-15) | +1.5e-13 (+6e-14) | +1.5e-13 (+6e-14) | +1.9e-13 (+8e-14) | -1.0e-10 (-2e-09) | -1.4e-09 (-5e-08) | 1.8e-09 |

## Mesh convergence of each code

Each code's value on the finest mesh, then its coarser meshes minus it.

| Run | Current (A) | V `gap` (V) | V `above_gap` (V) | V `far` (V) | ΔT `gap` at 10 s (K) | ΔT `above_gap` at 10 s (K) |
| --- | --- | --- | --- | --- | --- | --- |
| **scikit-fem, near0.25** (value) | 0.0040848429 | 2.4999379 | 2.5000121 | 2.4821994 | 0.057167607 | 0.028589125 |
| scikit-fem, near0.8 | +6.25e-06 (+1.5e-03) | +1.05e-04 (+4.2e-05) | -7.55e-05 (-3.0e-05) | -5.30e-04 (-2.1e-04) | +4.02e-04 (+7.0e-03) | -7.71e-05 (-2.7e-03) |
| scikit-fem, near0.4 | +1.39e-06 (+3.4e-04) | +2.48e-05 (+9.9e-06) | -3.01e-05 (-1.2e-05) | -1.19e-04 (-4.8e-05) | +1.76e-06 (+3.1e-05) | +6.35e-05 (+2.2e-03) |
| **Omphys, near0.25** (value) | 0.0040848429 | 2.4999379 | 2.5000121 | 2.4821994 | 0.057167607 | 0.028589124 |
| Omphys, near0.8 | +6.25e-06 (+1.5e-03) | +1.05e-04 (+4.2e-05) | -7.55e-05 (-3.0e-05) | -5.30e-04 (-2.1e-04) | +4.02e-04 (+7.0e-03) | -7.71e-05 (-2.7e-03) |
| Omphys, near0.4 | +1.39e-06 (+3.4e-04) | +2.48e-05 (+9.9e-06) | -3.01e-05 (-1.2e-05) | -1.19e-04 (-4.8e-05) | +1.76e-06 (+3.1e-05) | +6.35e-05 (+2.2e-03) |
