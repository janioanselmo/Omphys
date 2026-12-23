# Arrhenius diffusivity in a temperature gradient: Omphys and FESTIM (ADR 0054)

Written by `reference_open/compare.py` from `results_festim.json` (computed by FESTIM 1.4.2, fenics-dolfin 2019.1.0, numpy 1.24.4) and
`results_omphys.json` (main of 2026-12-23 (dolfinx 0.11.0, WSL2)). L2 errors against the manufactured
solution c = 1 + 2 x² + 3 y², P1, on the same meshes in both codes.

## The book's measure: distance to the P1 projection of c

| Squares | Omphys | FESTIM (run here) | Omphys - FESTIM | Omphys rate | FESTIM, printed in the book |
| --- | --- | --- | --- | --- | --- |
| 25 x 25 | 1.332146e-03 | 1.332147e-03 | -4.4e-09 |  |  |
| 50 x 50 | 3.330331e-04 | 3.330331e-04 | -1.0e-09 | 2.000 |  |
| 100 x 100 | 8.325806e-05 | 8.325806e-05 | +1.1e-09 | 2.000 | 8.33e-05 |

## Distance to c itself

| Squares | Omphys | FESTIM (run here) | Omphys - FESTIM | Omphys rate |
| --- | --- | --- | --- | --- |
| 25 x 25 | 1.399811e-03 | 1.399811e-03 | -3.9e-09 |  |
| 50 x 50 | 3.499516e-04 | 3.499516e-04 | -9.3e-10 | 2.000 |
| 100 x 100 | 8.748783e-05 | 8.748782e-05 | +1.0e-09 | 2.000 |
