# Disc capacitor: Omphys and NGSolve (open reference, ADR 0054)

Written by `reference_open/compare.py` from `results_ngsolve.json` (ngsolve 6.2.2608, netgen-mesher 6.2.2608, netgen-occt 7.8.1, ngsolve-openblas 0.3.33, numpy 2.5.5) and
`results_omphys.json` (main of 2026-12-23 (dolfinx 0.11.0, WSL2)). Yardstick: **NGSolve order
10**, 7 levels of geometric refinement at the singular
corners, 2 mm mesh. Every other column is that run minus the
yardstick, relative to the yardstick. The NGSolve columns show the reference's own mesh error;
"extrapolated" is Aitken's limit of the three Omphys meshes (integral quantities only).

## Runs

| Run | Elements | Unknowns |
| --- | --- | --- |
| NGSolve p4, 3 levels, 4 mm | 375 | 3799 |
| NGSolve p6, 4 levels, 4 mm | 403 | 9448 |
| NGSolve p8, 5 levels, 4 mm | 431 | 18493 |
| NGSolve p8, 6 levels, 2 mm | 1113 | 42181 |
| NGSolve p10, 7 levels, 2 mm | 1145 | 68956 |
| Omphys P2, 0.04 to 2 mm | 3125 |  |
| Omphys P2, 0.01 to 1 mm | 14752 |  |
| Omphys P2, 0.0025 to 0.5 mm | 69998 |  |

## Differences

| Capacitance (F) | Yardstick | NGSolve p4, 3 levels, 4 mm | NGSolve p6, 4 levels, 4 mm | NGSolve p8, 5 levels, 4 mm | NGSolve p8, 6 levels, 2 mm | Omphys P2, 0.04 to 2 mm | Omphys P2, 0.01 to 1 mm | Omphys P2, 0.0025 to 0.5 mm | Omphys, extrapolated |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `C_top_top` | 6.8779723e-12 | +1.2e-04 | +1.1e-05 | +1.5e-06 | +1.2e-07 | +3.6e-04 | +6.5e-05 | +1.3e-05 | +2.1e-06 |
| `C_top_bottom` | -6.2474045e-12 | -1.1e-04 | -1.1e-05 | -1.4e-06 | -1.3e-07 | -3.9e-04 | -7.0e-05 | -1.4e-05 | -2.6e-06 |
| `C_bottom_bottom` | 6.9238872e-12 | +9.5e-05 | +8.5e-06 | +1.1e-06 | +1.2e-07 | +3.7e-04 | +6.4e-05 | +1.3e-05 | +2.7e-06 |
| `C_two_terminal` | 6.5737639e-12 | +1.1e-04 | +1.0e-05 | +1.3e-06 | +1.3e-07 | +3.8e-04 | +6.7e-05 | +1.4e-05 | +2.4e-06 |

| Charge at 100 V (C) | Yardstick | NGSolve p4, 3 levels, 4 mm | NGSolve p6, 4 levels, 4 mm | NGSolve p8, 5 levels, 4 mm | NGSolve p8, 6 levels, 2 mm | Omphys P2, 0.04 to 2 mm | Omphys P2, 0.01 to 1 mm | Omphys P2, 0.0025 to 0.5 mm | Omphys, extrapolated |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `charge_top` | 6.8779723e-10 | +1.2e-04 | +1.1e-05 | +1.5e-06 | +1.2e-07 | +3.6e-04 | +6.5e-05 | +1.3e-05 | +2.1e-06 |
| `charge_bottom` | -6.2474045e-10 | -1.1e-04 | -1.1e-05 | -1.4e-06 | -1.3e-07 | -3.9e-04 | -7.0e-05 | -1.4e-05 | -2.6e-06 |

| Energy at 100 V (J) | Yardstick | NGSolve p4, 3 levels, 4 mm | NGSolve p6, 4 levels, 4 mm | NGSolve p8, 5 levels, 4 mm | NGSolve p8, 6 levels, 2 mm | Omphys P2, 0.04 to 2 mm | Omphys P2, 0.01 to 1 mm | Omphys P2, 0.0025 to 0.5 mm | Omphys, extrapolated |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `energy_slab` | 3.0539837e-08 | +1.6e-04 | +1.7e-05 | +2.2e-06 | +1.5e-07 | +6.4e-04 | +1.3e-04 | +2.8e-05 | +4.5e-06 |
| `energy_air` | 3.8500239e-09 | -2.6e-04 | -3.0e-05 | -4.7e-06 | -1.4e-07 | -1.9e-03 | -4.2e-04 | -1.0e-04 | -1.3e-05 |
| `energy_total` | 3.4389861e-08 | +1.2e-04 | +1.1e-05 | +1.5e-06 | +1.2e-07 | +3.6e-04 | +6.5e-05 | +1.3e-05 | +2.1e-06 |

| Potential (V) | Yardstick | NGSolve p4, 3 levels, 4 mm | NGSolve p6, 4 levels, 4 mm | NGSolve p8, 5 levels, 4 mm | NGSolve p8, 6 levels, 2 mm | Omphys P2, 0.04 to 2 mm | Omphys P2, 0.01 to 1 mm | Omphys P2, 0.0025 to 0.5 mm |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `V_slab_centre` | 49.999996 | +3.0e-09 | +3.4e-10 | +1.5e-11 | +7.2e-13 | -3.8e-09 | -2.5e-10 | +3.9e-11 |
| `V_slab_mid` | 24.995592 | -3.2e-06 | +2.2e-07 | +3.1e-08 | -3.1e-10 | -2.0e-06 | +3.5e-07 | -1.3e-07 |
| `V_slab_edge` | 44.378831 | +2.6e-04 | +6.2e-06 | +5.7e-06 | -7.8e-07 | +2.1e-04 | +4.0e-05 | +5.4e-06 |
| `V_air_side` | 24.969005 | +2.1e-04 | +2.5e-05 | +3.7e-06 | +4.7e-08 | +7.8e-05 | +2.9e-05 | +4.3e-06 |
| `V_air_above` | 46.27576 | +4.7e-05 | +4.5e-06 | +6.0e-07 | +1.7e-08 | +1.0e-04 | +9.7e-06 | +3.0e-06 |
| `V_air_below` | 3.1131025 | +1.6e-04 | +2.8e-05 | +4.2e-06 | -2.6e-08 | -1.2e-04 | -7.3e-06 | -1.0e-05 |
| `V_air_far` | 8.0419679 | +1.6e-04 | +1.9e-05 | +2.6e-06 | +4.1e-08 | +2.2e-04 | +3.4e-05 | +4.3e-06 |

| Field strength (V/m) | Yardstick | NGSolve p4, 3 levels, 4 mm | NGSolve p6, 4 levels, 4 mm | NGSolve p8, 5 levels, 4 mm | NGSolve p8, 6 levels, 2 mm | Omphys P2, 0.04 to 2 mm | Omphys P2, 0.01 to 1 mm | Omphys P2, 0.0025 to 0.5 mm |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `E_slab_centre` | 50000 | -1.5e-08 | -5.7e-10 | -6.1e-12 | +5.7e-13 | +2.0e-13 | -1.2e-08 | -1.1e-09 |
| `E_slab_mid` | 49993.027 | -3.7e-06 | +9.2e-07 | +2.0e-08 | -1.1e-08 | +1.1e-05 | +6.3e-06 | -5.4e-07 |
| `E_slab_edge` | 14791.853 | -1.7e-03 | -1.7e-04 | +1.8e-06 | +2.8e-05 | +1.1e-02 | +2.6e-03 | +4.6e-04 |
| `E_air_side` | 4303.3094 | +5.7e-05 | +2.5e-05 | +3.6e-06 | -2.9e-09 | +3.1e-03 | +3.6e-04 | -1.3e-04 |
| `E_air_above` | 5516.6842 | +4.2e-05 | +1.1e-06 | -3.2e-08 | +1.3e-09 | +2.3e-03 | -5.4e-04 | +1.1e-05 |
| `E_air_below` | 361.83773 | +5.6e-04 | +2.4e-05 | +4.5e-06 | -3.1e-08 | +5.3e-02 | +4.5e-03 | +2.3e-03 |
| `E_air_far` | 967.9741 | +1.1e-04 | +2.0e-05 | +2.6e-06 | +4.4e-08 | +1.2e-03 | +9.2e-04 | +2.1e-04 |
