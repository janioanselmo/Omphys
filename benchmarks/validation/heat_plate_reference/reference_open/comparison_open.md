# Heat plate: Omphys and scikit-fem (open reference, ADR 0054)

Written by `reference_open/compare.py` from `results_skfem.json` (scikit-fem 12.0.2, numpy 2.5.5, scipy 1.18.1, pyamg 5.4.1, meshio 5.3.5) and
`results_omphys.json` (main of 2026-12-13 (dolfinx 0.11.0, WSL2)). Yardstick: **scikit-fem P2, grid 1.25 mm**; every
other row is that run minus the yardstick, absolute (unit of the column) and relative.
Transient: Crank-Nicolson, dt = 1 s, the same start-up in both codes; the flows
are the mean over the last step (299 to 300 s), consistent (residual) flows in
both codes.

## Runs

| Run | Tetrahedra | Unknowns | Run time (s) |
| --- | --- | --- | --- |
| scikit-fem P1, grid 5 mm | 2400 | 693 | 0.4 |
| scikit-fem P1, grid 2.5 mm | 19200 | 4305 | 3 |
| scikit-fem P1, grid 1.25 mm | 153600 | 29889 | 60.2 |
| scikit-fem P1, grid 0.625 mm | 1228800 | 221697 | 121.2 |
| scikit-fem P2, grid 5 mm | 2400 | 4305 | 3.9 |
| scikit-fem P2, grid 2.5 mm | 19200 | 29889 | 111.1 |
| scikit-fem P2, grid 1.25 mm | 153600 | 221697 | 2192.6 |
| Omphys P1, Gmsh 4 mm | 4158 |  | 79 |
| Omphys P1, Gmsh 2 mm | 30740 |  | 80 |
| Omphys P1, Gmsh 1 mm | 231905 |  | 295 |
| Omphys P2, Gmsh 4 mm | 4158 |  | 44 |
| Omphys P2, Gmsh 2 mm | 30740 |  | 162 |

(Omphys run times include the Gmsh meshing of the STEP file, both studies and the output
files, in WSL2; scikit-fem's, both studies on Windows; not a speed comparison.)

## Stationary

| Run | Heat flow `cold` (W) | Heat flow `top` (W) | T max (K) | `copper_centre` (K) | `plate_middle` (K) | `near_cold_face` (K) | `top_far` (K) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **scikit-fem P2, grid 1.25 mm** (value) | 15.58084806 | 4.419151942 | 360.6987112 | 360.0617131 | 321.589874 | 300.1608546 | 327.9558996 |
| scikit-fem P1, grid 5 mm | +1.54e-03 (+9.9e-05) | -1.54e-03 (-3.5e-04) | -1.66e-01 (-4.6e-04) | -2.31e-01 (-6.4e-04) | +8.12e-03 (+2.5e-05) | +1.55e-03 (+5.2e-06) | +7.12e-03 (+2.2e-05) |
| scikit-fem P1, grid 2.5 mm | +6.57e-04 (+4.2e-05) | -6.57e-04 (-1.5e-04) | -6.10e-02 (-1.7e-04) | -8.33e-02 (-2.3e-04) | +2.65e-03 (+8.2e-06) | +5.13e-04 (+1.7e-06) | +3.67e-03 (+1.1e-05) |
| scikit-fem P1, grid 1.25 mm | +2.40e-04 (+1.5e-05) | -2.40e-04 (-5.4e-05) | -2.08e-02 (-5.8e-05) | -2.79e-02 (-7.7e-05) | +8.40e-04 (+2.6e-06) | +1.63e-04 (+5.4e-07) | +1.43e-03 (+4.4e-06) |
| scikit-fem P1, grid 0.625 mm | +6.54e-05 (+4.2e-06) | -6.54e-05 (-1.5e-05) | -5.36e-03 (-1.5e-05) | -7.50e-03 (-2.1e-05) | +2.23e-04 (+6.9e-07) | +4.33e-05 (+1.4e-07) | +3.94e-04 (+1.2e-06) |
| scikit-fem P2, grid 5 mm | +2.97e-04 (+1.9e-05) | -2.97e-04 (-6.7e-05) | -2.67e-02 (-7.4e-05) | -2.71e-02 (-7.5e-05) | +6.93e-04 (+2.2e-06) | +1.36e-04 (+4.5e-07) | +2.23e-03 (+6.8e-06) |
| scikit-fem P2, grid 2.5 mm | +8.02e-05 (+5.1e-06) | -8.02e-05 (-1.8e-05) | -7.14e-03 (-2.0e-05) | -7.23e-03 (-2.0e-05) | +1.89e-04 (+5.9e-07) | +3.69e-05 (+1.2e-07) | +5.56e-04 (+1.7e-06) |
| Omphys P1, Gmsh 4 mm | +9.57e-04 (+6.1e-05) | -9.57e-04 (-2.2e-04) | -1.36e-01 (-3.8e-04) | -1.42e-01 (-3.9e-04) | +3.34e-03 (+1.0e-05) | +2.21e-03 (+7.3e-06) | +1.69e-02 (+5.1e-05) |
| Omphys P1, Gmsh 2 mm | +5.64e-04 (+3.6e-05) | -5.64e-04 (-1.3e-04) | -6.76e-02 (-1.9e-04) | -7.29e-02 (-2.0e-04) | +3.15e-03 (+9.8e-06) | +1.57e-04 (+5.2e-07) | +7.91e-03 (+2.4e-05) |
| Omphys P1, Gmsh 1 mm | +2.14e-04 (+1.4e-05) | -2.14e-04 (-4.8e-05) | -2.29e-02 (-6.3e-05) | -2.36e-02 (-6.5e-05) | +7.51e-04 (+2.3e-06) | +1.02e-04 (+3.4e-07) | +2.32e-03 (+7.1e-06) |
| Omphys P2, Gmsh 4 mm | +1.56e-04 (+1.0e-05) | -1.56e-04 (-3.5e-05) | -1.38e-02 (-3.8e-05) | -1.38e-02 (-3.8e-05) | -1.41e-04 (-4.4e-07) | +4.10e-05 (+1.4e-07) | +9.46e-04 (+2.9e-06) |
| Omphys P2, Gmsh 2 mm | +4.97e-05 (+3.2e-06) | -4.97e-05 (-1.1e-05) | -4.27e-03 (-1.2e-05) | -4.32e-03 (-1.2e-05) | +1.09e-04 (+3.4e-07) | +2.31e-05 (+7.7e-08) | +2.72e-04 (+8.3e-07) |

## Stationary cut line (y = 10 mm, z = 5 mm, 101 points)

| Run | Largest |difference| (K) | RMS difference (K) |
| --- | --- | --- |
| scikit-fem P1, grid 5 mm | 2.54e-01 | 1.19e-01 |
| scikit-fem P1, grid 2.5 mm | 8.90e-02 | 4.20e-02 |
| scikit-fem P1, grid 1.25 mm | 2.93e-02 | 1.40e-02 |
| scikit-fem P1, grid 0.625 mm | 7.88e-03 | 3.75e-03 |
| scikit-fem P2, grid 5 mm | 2.77e-02 | 1.32e-02 |
| scikit-fem P2, grid 2.5 mm | 7.32e-03 | 3.54e-03 |
| Omphys P1, Gmsh 4 mm | 1.70e-01 | 7.50e-02 |
| Omphys P1, Gmsh 2 mm | 7.77e-02 | 3.53e-02 |
| Omphys P1, Gmsh 1 mm | 2.49e-02 | 1.17e-02 |
| Omphys P2, Gmsh 4 mm | 1.45e-02 | 6.77e-03 |
| Omphys P2, Gmsh 2 mm | 4.46e-03 | 2.14e-03 |

## Transient

| Run | `cold`, last step (W) | `top`, last step (W) | `copper_centre` at 300 s (K) | `plate_middle` at 300 s (K) | `near_cold_face` at 300 s (K) | `top_far` at 300 s (K) |
| --- | --- | --- | --- | --- | --- | --- |
| **scikit-fem P2, grid 1.25 mm** (value) | 8.866703278 | 2.905731094 | 341.6976703 | 310.3306979 | 297.1606991 | 314.469307 |
| scikit-fem P1, grid 2.5 mm | +2.00e-03 (+2.3e-04) | -1.42e-04 (-4.9e-05) | -7.52e-02 (-2.2e-04) | +4.62e-03 (+1.5e-05) | +1.03e-03 (+3.5e-06) | +5.34e-03 (+1.7e-05) |
| scikit-fem P1, grid 1.25 mm | +7.20e-04 (+8.1e-05) | -7.26e-05 (-2.5e-05) | -2.50e-02 (-7.3e-05) | +1.57e-03 (+5.1e-06) | +3.56e-04 (+1.2e-06) | +2.12e-03 (+6.8e-06) |
| scikit-fem P2, grid 5 mm | +8.41e-04 (+9.5e-05) | -1.49e-04 (-5.1e-05) | -2.39e-02 (-7.0e-05) | +1.61e-03 (+5.2e-06) | +3.80e-04 (+1.3e-06) | +3.34e-03 (+1.1e-05) |
| scikit-fem P2, grid 2.5 mm | +2.26e-04 (+2.5e-05) | -4.07e-05 (-1.4e-05) | -6.37e-03 (-1.9e-05) | +4.34e-04 (+1.4e-06) | +1.02e-04 (+3.4e-07) | +8.42e-04 (+2.7e-06) |
| Omphys P1, Gmsh 4 mm | +3.55e-03 (+4.0e-04) | +5.60e-05 (+1.9e-05) | -1.27e-01 (-3.7e-04) | +1.15e-02 (+3.7e-05) | +3.97e-03 (+1.3e-05) | +2.17e-02 (+6.9e-05) |
| Omphys P1, Gmsh 2 mm | +1.79e-03 (+2.0e-04) | -9.93e-05 (-3.4e-05) | -6.52e-02 (-1.9e-04) | +6.79e-03 (+2.2e-05) | +8.02e-04 (+2.7e-06) | +1.20e-02 (+3.8e-05) |
| Omphys P1, Gmsh 1 mm | +6.38e-04 (+7.2e-05) | -6.11e-05 (-2.1e-05) | -2.10e-02 (-6.1e-05) | +1.96e-03 (+6.3e-06) | +3.49e-04 (+1.2e-06) | +3.62e-03 (+1.2e-05) |
| Omphys P2, Gmsh 4 mm | +4.31e-04 (+4.9e-05) | -8.11e-05 (-2.8e-05) | -1.22e-02 (-3.6e-05) | +3.30e-04 (+1.1e-06) | +1.03e-04 (+3.5e-07) | +1.48e-03 (+4.7e-06) |
| Omphys P2, Gmsh 2 mm | +1.37e-04 (+1.5e-05) | -2.56e-05 (-8.8e-06) | -3.81e-03 (-1.1e-05) | +2.58e-04 (+8.3e-07) | +5.61e-05 (+1.9e-07) | +4.42e-04 (+1.4e-06) |

Largest |difference| from the yardstick at the points over the outputs every 30 s to
300 s (K):

| Run | Largest |difference| (K) |
| --- | --- |
| scikit-fem P1, grid 2.5 mm | 7.52e-02 |
| scikit-fem P1, grid 1.25 mm | 2.50e-02 |
| scikit-fem P2, grid 5 mm | 2.39e-02 |
| scikit-fem P2, grid 2.5 mm | 6.37e-03 |
| Omphys P1, Gmsh 4 mm | 1.27e-01 |
| Omphys P1, Gmsh 2 mm | 6.52e-02 |
| Omphys P1, Gmsh 1 mm | 2.10e-02 |
| Omphys P2, Gmsh 4 mm | 1.22e-02 |
| Omphys P2, Gmsh 2 mm | 3.81e-03 |
