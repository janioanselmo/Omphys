# Two 3D flows: published values, NGSolve and Omphys (open reference, ADR 0054)

Written by `reference_open/compare.py` from `results_ngsolve.json`
(ngsolve 6.2.2608, netgen-mesher 6.2.2608, netgen-occt 7.8.1, ngsolve-openblas 0.3.33, numpy 2.5.5)
and `results_omphys.json` (main of 2026-12-30, 9efee288 (dolfinx 0.11.0, WSL2)).
Every column after the yardstick is that run minus the yardstick, relative to it; a component of
the velocity at a point, relative to the speed there. NGSolve runs: `p` order, `l` level of the
grid. Omphys runs of the duct: `h` cells at the cylinder in mm; of the cube: `n` cells per side
inside (`../flows.py`).

## Cylinder in a square duct, Re 20 (DFG 3D-1Z)

Yardstick: NGSolve p5_l1.

| Quantity | Yardstick | Published | NGSolve p3_l1 | NGSolve p4_l1 | Omphys h20 | Omphys h14 | Omphys h10 | Omphys h7 | Omphys h14n5 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `drag` | 6.18553 | -3.2e-05 | +2.5e-03 | +1.1e-04 | -6.0e-04 | -3.2e-04 | +5.4e-05 | -2.7e-05 | +1.0e-03 |
| `lift` | 0.009390048 | +1.2e-03 | -9.9e-02 | -1.3e-02 | -1.8e+00 | +1.1e-01 | -2.8e-03 | +2.7e-02 | -2.0e-01 |
| `pressure_drop` | 0.1710109 | -6.4e-05 | +2.6e-02 | -7.1e-03 | +7.0e-02 | -9.7e-03 | +1.5e-02 | -8.5e-03 | -2.6e-03 |
| `ux_above` | 0.4205378 |  | +7.9e-03 | +1.3e-03 | +4.5e-03 | -2.4e-04 | +6.6e-05 | +1.7e-04 | -1.9e-03 |
| `uy_above` | 0.05198592 |  | +1.0e-03 | -1.8e-04 | -4.1e-03 | -3.0e-03 | +1.4e-03 | -2.9e-04 | +1.2e-04 |
| `ux_wake` | 0.06922032 |  | +7.9e-03 | +6.8e-03 | +4.1e-02 | +1.6e-02 | +3.4e-03 | +6.4e-04 | -5.4e-03 |
| `uy_wake` | 0.001719207 |  | +1.9e-03 | +1.4e-05 | +1.8e-02 | -1.1e-04 | +4.7e-04 | -2.6e-05 | +6.8e-04 |
| `ux_side` | 0.3842581 |  | -2.0e-03 | -5.2e-05 | -3.8e-03 | -5.3e-03 | -7.5e-04 | -8.3e-04 | -9.9e-05 |
| `uy_side` | -0.03991415 |  | +4.3e-04 | -3.3e-04 | +9.2e-04 | +6.4e-04 | +7.3e-04 | +2.7e-04 | +1.7e-03 |
| `uz_side` | -0.001262556 |  | -1.2e-03 | +3.3e-04 | +1.7e-03 | +4.6e-04 | +3.2e-04 | -2.7e-05 | -9.6e-04 |
| `ux_far` | 0.3632973 |  | -1.5e-04 | -2.0e-04 | +7.6e-03 | +2.7e-03 | -6.6e-05 | +1.4e-04 | +7.7e-04 |
| `uy_far` | -0.000532561 |  | -6.1e-05 | +5.3e-06 | +1.2e-03 | -4.0e-04 | +6.9e-06 | +4.1e-05 | -2.1e-04 |

| Run | Elements | Unknowns |
| --- | --- | --- |
| NGSolve p3_l1 | 234 | 25428 |
| NGSolve p4_l1 | 234 | 59598 |
| NGSolve p5_l1 | 234 | 115956 |
| Omphys h20 | 4184 | 23665 |
| Omphys h14 | 10890 | 57111 |
| Omphys h10 | 26898 | 133904 |
| Omphys h7 | 71973 | 341440 |
| Omphys h14n5 | 32290 | 165040 |

## Heated cube, Ra 1e3

Yardstick: NGSolve p5_l2.

| Quantity | Yardstick | Published | NGSolve p4_l1 | NGSolve p5_l1 | Omphys n4 | Omphys n6 | Omphys n8 | Omphys n10 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `nusselt` | 1.071087 | -1.0e-03 | -1.5e-05 | -4.6e-07 | -2.4e-03 | -8.9e-04 | -3.0e-04 | -1.2e-04 |
| `nusselt_middle` | 1.088454 | -1.3e-03 | -2.1e-05 | -3.8e-07 |  |  |  |  |
| `largest_ux` | 3.532817 |  | -5.6e-05 | -2.9e-06 | -6.4e-03 | -1.9e-03 | +4.4e-03 | -6.9e-04 |
| `largest_uz` | 3.540482 |  | -6.6e-05 | -2.1e-06 | -1.0e-02 | +9.8e-04 | -5.0e-04 | -2.0e-03 |
| `T_low` | 0.6651416 |  | -5.6e-07 | -6.2e-08 | +2.6e-03 | +6.2e-04 | +2.2e-04 | +1.7e-04 |
| `T_high` | 0.8015393 |  | +1.5e-06 | -1.7e-08 | -6.4e-04 | -3.6e-04 | -1.1e-04 | -7.5e-05 |
| `T_aside` | 0.7942047 |  | +5.8e-06 | +1.5e-06 | -1.8e-03 | -7.4e-04 | -7.2e-07 | -1.1e-04 |

| Run | Elements | Unknowns |
| --- | --- | --- |
| NGSolve p4_l1 | 72 | 25027 |
| NGSolve p5_l1 | 72 | 47909 |
| NGSolve p5_l2 | 192 | 121741 |
| Omphys n4 | 428 | 3809 |
| Omphys n6 | 964 | 7698 |
| Omphys n8 | 2237 | 16920 |
| Omphys n10 | 4570 | 32519 |

## Heated cube, Ra 1e4

Yardstick: NGSolve p5_l2.

| Quantity | Yardstick | Published | NGSolve p4_l1 | NGSolve p5_l1 | Omphys n4 | Omphys n6 | Omphys n8 | Omphys n10 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `nusselt` | 2.055107 | -5.4e-04 | -4.1e-04 | -7.1e-06 | -2.8e-02 | -1.0e-02 | -2.5e-03 | -1.0e-03 |
| `nusselt_middle` | 2.251599 | -2.7e-04 | -5.1e-04 | +4.3e-06 |  |  |  |  |
| `largest_ux` | 16.69456 |  | -4.4e-04 | +2.4e-05 | +1.3e-02 | -6.7e-04 | +5.3e-03 | +1.3e-03 |
| `largest_uz` | 18.62906 |  | -4.4e-04 | -6.8e-05 | +3.5e-02 | -1.3e-03 | -1.1e-03 | -9.7e-04 |
| `T_low` | 0.3772873 |  | -5.1e-05 | -5.7e-06 | +3.7e-02 | +1.5e-02 | +4.4e-03 | -5.3e-04 |
| `T_high` | 0.7744103 |  | +3.3e-05 | -3.8e-06 | -5.9e-03 | -1.4e-03 | -5.5e-04 | -4.3e-04 |
| `T_aside` | 0.7983089 |  | -4.5e-05 | +7.5e-06 | -3.7e-03 | -2.6e-03 | +9.3e-05 | -5.1e-04 |

| Run | Elements | Unknowns |
| --- | --- | --- |
| NGSolve p4_l1 | 72 | 25027 |
| NGSolve p5_l1 | 72 | 47909 |
| NGSolve p5_l2 | 192 | 121741 |
| Omphys n4 | 428 | 3809 |
| Omphys n6 | 964 | 7698 |
| Omphys n8 | 2237 | 16920 |
| Omphys n10 | 4570 | 32519 |

## Heated cube, Ra 1e5

Yardstick: NGSolve p5_l2.

| Quantity | Yardstick | Published | NGSolve p4_l1 | NGSolve p5_l1 | Omphys n6 | Omphys n8 | Omphys n8w | Omphys n10 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `nusselt` | 4.336891 | -4.4e-04 | -4.7e-03 | -4.9e-04 | -2.5e-02 | -6.7e-03 | -3.3e-03 | -1.4e-03 |
| `nusselt_middle` | 4.612621 | -5.7e-04 | -4.6e-03 | -5.6e-04 |  |  |  |  |
| `largest_ux` | 37.66776 |  | +2.5e-03 | -1.3e-04 | -1.4e-02 | -8.7e-03 | -6.0e-03 | +2.8e-03 |
| `largest_uz` | 65.40291 |  | -2.1e-03 | +1.8e-04 | +2.3e-02 | -8.9e-03 | -6.0e-03 | -1.8e-03 |
| `T_low` | 0.2806489 |  | -1.0e-04 | +6.3e-05 | +2.3e-02 | +4.0e-03 | +4.2e-03 | +1.7e-03 |
| `T_high` | 0.6806498 |  | -5.7e-04 | -9.2e-06 | -1.1e-02 | -4.5e-03 | -2.0e-03 | -5.5e-04 |
| `T_aside` | 0.6921366 |  | -7.2e-05 | -1.4e-04 | -5.7e-03 | -1.6e-03 | -1.8e-03 | -4.6e-04 |

| Run | Elements | Unknowns |
| --- | --- | --- |
| NGSolve p4_l1 | 72 | 25027 |
| NGSolve p5_l1 | 72 | 47909 |
| NGSolve p5_l2 | 192 | 121741 |
| Omphys n6 | 1666 | 13023 |
| Omphys n8 | 3478 | 25655 |
| Omphys n8w | 6585 | 47351 |
| Omphys n10 | 11777 | 81667 |
