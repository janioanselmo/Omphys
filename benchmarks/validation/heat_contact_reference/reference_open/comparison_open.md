# Contact resistance: Omphys and scikit-fem (open reference, ADR 0054)

Written by `reference_open/compare.py` from `results_skfem.json` (scikit-fem 12.0.2, numpy 2.5.5, scipy 1.18.1, pyamg 5.4.1, meshio 5.3.5) and
`results_omphys.json` (main of 2026-12-13 (dolfinx 0.11.0, WSL2)). Yardstick: **scikit-fem P2, grid 1.25 mm**; every
other row is that run minus the yardstick, absolute (unit of the column) and relative.
Contact R_c = 2e-4 m² K/W on `joint` (x = 20 mm and y = 20 mm faces of the block),
one temperature per metal in both codes. Transient: Crank-Nicolson, dt = 1 s, the
same start-up in both codes; the flows are the mean over the last step (299 to
300 s). The contact flow is the integral of (T_copper - T_steel)/R_c in both codes.

## Runs

| Run | Tetrahedra | Unknowns | Run time (s) |
| --- | --- | --- | --- |
| scikit-fem P1, grid 2.5 mm | 19200 | 4390 | 4.1 |
| scikit-fem P1, grid 1.25 mm | 153600 | 30186 | 61.1 |
| scikit-fem P1, grid 0.625 mm | 1228800 | 222802 | 123.6 |
| scikit-fem P2, grid 5 mm | 2400 | 4390 | 4.5 |
| scikit-fem P2, grid 2.5 mm | 19200 | 30186 | 107.7 |
| scikit-fem P2, grid 1.25 mm | 153600 | 222802 | 2298.7 |
| Omphys P1, Gmsh 4 mm | 4158 |  | 80 |
| Omphys P1, Gmsh 2 mm | 30740 |  | 43 |
| Omphys P1, Gmsh 1 mm | 231905 |  | 276 |
| Omphys P2, Gmsh 4 mm | 4158 |  | 55 |
| Omphys P2, Gmsh 2 mm | 30740 |  | 190 |

(Omphys run times include the Gmsh meshing of the STEP file, both studies and the output
files, in WSL2; scikit-fem's, both studies on Windows; not a speed comparison.)

## Stationary

| Run | Contact flow (W) | Mean jump (K) | `cold` (W) | `top` (W) | T max (K) | `copper_centre` (K) | `copper_corner` (K) | `steel_corner` (K) | `plate_middle` (K) | `copper_face` (K) | `steel_face` (K) | `copper_face` minus `steel_face` (K) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **scikit-fem P2, grid 1.25 mm** (value) | 19.23604575 | 9.618022877 | 15.4908204 | 4.509179596 | 370.3852899 | 369.7657078 | 368.0242906 | 353.7370233 | 321.4246064 | 368.8045801 | 357.6008564 | 11.20372374 |
| scikit-fem P1, grid 2.5 mm | +4.38e-04 (+2.3e-05) | +2.19e-04 (+2.3e-05) | +7.13e-05 (+4.6e-06) | -7.13e-05 (-1.6e-05) | -1.60e-02 (-4.3e-05) | -3.72e-02 (-1.0e-04) | -4.29e-02 (-1.2e-04) | +2.30e-01 (+6.5e-04) | +1.09e-03 (+3.4e-06) | -4.01e-02 (-1.1e-04) | +1.60e-03 (+4.5e-06) | -4.17e-02 (-3.7e-03) |
| scikit-fem P1, grid 1.25 mm | +1.18e-04 (+6.2e-06) | +5.92e-05 (+6.2e-06) | +3.69e-05 (+2.4e-06) | -3.69e-05 (-8.2e-06) | -3.41e-03 (-9.2e-06) | -1.02e-02 (-2.7e-05) | -1.12e-02 (-3.0e-05) | +6.11e-02 (+1.7e-04) | +3.09e-04 (+9.6e-07) | -1.11e-02 (-3.0e-05) | +2.12e-03 (+5.9e-06) | -1.33e-02 (-1.2e-03) |
| scikit-fem P1, grid 0.625 mm | +3.00e-05 (+1.6e-06) | +1.50e-05 (+1.6e-06) | +1.05e-05 (+6.8e-07) | -1.05e-05 (-2.3e-06) | -5.33e-04 (-1.4e-06) | -2.58e-03 (-7.0e-06) | -3.35e-03 (-9.1e-06) | +2.39e-02 (+6.8e-05) | +7.97e-05 (+2.5e-07) | -2.74e-03 (-7.4e-06) | +2.81e-04 (+7.9e-07) | -3.02e-03 (-2.7e-04) |
| scikit-fem P2, grid 5 mm | +4.73e-05 (+2.5e-06) | +2.36e-05 (+2.5e-06) | +8.24e-05 (+5.3e-06) | -8.24e-05 (-1.8e-05) | -4.74e-03 (-1.3e-05) | -4.77e-03 (-1.3e-05) | -8.61e-03 (-2.3e-05) | +1.09e-01 (+3.1e-04) | +1.46e-04 (+4.6e-07) | -4.01e-03 (-1.1e-05) | +1.63e-03 (+4.5e-06) | -5.64e-03 (-5.0e-04) |
| scikit-fem P2, grid 2.5 mm | +8.96e-06 (+4.7e-07) | +4.48e-06 (+4.7e-07) | +2.14e-05 (+1.4e-06) | -2.14e-05 (-4.7e-06) | -8.89e-04 (-2.4e-06) | -8.95e-04 (-2.4e-06) | -1.62e-03 (-4.4e-06) | +2.03e-02 (+5.7e-05) | +3.94e-05 (+1.2e-07) | -7.70e-04 (-2.1e-06) | +4.19e-04 (+1.2e-06) | -1.19e-03 (-1.1e-04) |
| Omphys P1, Gmsh 4 mm | +8.99e-04 (+4.7e-05) | +4.50e-04 (+4.7e-05) | +1.63e-04 (+1.0e-05) | -1.63e-04 (-3.6e-05) | -7.14e-02 (-1.9e-04) | -7.72e-02 (-2.1e-04) | -8.11e-02 (-2.2e-04) | +2.46e-01 (+6.9e-04) | +1.51e-03 (+4.7e-06) | -8.84e-02 (-2.4e-04) | -1.81e-02 (-5.1e-05) | -7.03e-02 (-6.3e-03) |
| Omphys P1, Gmsh 2 mm | +3.54e-04 (+1.8e-05) | +1.77e-04 (+1.8e-05) | +1.43e-04 (+9.2e-06) | -1.43e-04 (-3.2e-05) | -3.11e-02 (-8.4e-05) | -3.56e-02 (-9.6e-05) | -3.42e-02 (-9.3e-05) | +1.14e-01 (+3.2e-04) | +2.03e-03 (+6.3e-06) | -3.42e-02 (-9.3e-05) | -6.03e-03 (-1.7e-05) | -2.82e-02 (-2.5e-03) |
| Omphys P1, Gmsh 1 mm | +9.98e-05 (+5.2e-06) | +4.99e-05 (+5.2e-06) | +5.41e-05 (+3.5e-06) | -5.41e-05 (-1.2e-05) | -8.72e-03 (-2.4e-05) | -9.31e-03 (-2.5e-05) | -1.11e-02 (-3.0e-05) | +1.12e-02 (+3.2e-05) | +3.42e-04 (+1.1e-06) | -9.82e-03 (-2.7e-05) | +8.51e-04 (+2.4e-06) | -1.07e-02 (-9.5e-04) |
| Omphys P2, Gmsh 4 mm | +1.91e-05 (+9.9e-07) | +9.57e-06 (+9.9e-07) | +3.64e-05 (+2.3e-06) | -3.64e-05 (-8.1e-06) | -1.88e-03 (-5.1e-06) | -1.86e-03 (-5.0e-06) | -2.24e-03 (-6.1e-06) | +4.69e-02 (+1.3e-04) | -3.95e-04 (-1.2e-06) | -1.44e-03 (-3.9e-06) | +9.10e-04 (+2.5e-06) | -2.35e-03 (-2.1e-04) |
| Omphys P2, Gmsh 2 mm | +4.71e-06 (+2.4e-07) | +2.35e-06 (+2.4e-07) | +1.22e-05 (+7.9e-07) | -1.22e-05 (-2.7e-06) | -4.63e-04 (-1.3e-06) | -4.74e-04 (-1.3e-06) | -8.86e-04 (-2.4e-06) | +9.09e-03 (+2.6e-05) | +1.61e-05 (+5.0e-08) | -4.08e-04 (-1.1e-06) | +4.04e-04 (+1.1e-06) | -8.12e-04 (-7.2e-05) |

## Stationary diagonal (0, 0, 5) to (40, 40, 5) mm, 80 points (the contact edge left out)

| Run | Largest |difference| (K) | RMS difference (K) |
| --- | --- | --- |
| scikit-fem P1, grid 2.5 mm | 2.30e-01 | 5.34e-02 |
| scikit-fem P1, grid 1.25 mm | 8.99e-02 | 1.58e-02 |
| scikit-fem P1, grid 0.625 mm | 2.39e-02 | 4.17e-03 |
| scikit-fem P2, grid 5 mm | 1.09e-01 | 2.18e-02 |
| scikit-fem P2, grid 2.5 mm | 3.62e-02 | 5.90e-03 |
| Omphys P1, Gmsh 4 mm | 2.58e-01 | 8.50e-02 |
| Omphys P1, Gmsh 2 mm | 1.14e-01 | 3.31e-02 |
| Omphys P1, Gmsh 1 mm | 3.05e-02 | 7.93e-03 |
| Omphys P2, Gmsh 4 mm | 4.69e-02 | 8.69e-03 |
| Omphys P2, Gmsh 2 mm | 1.91e-02 | 2.55e-03 |

## Transient

| Run | `joint`, last step (W) | `cold`, last step (W) | `top`, last step (W) | `copper_centre` at 300 s (K) | `copper_corner` at 300 s (K) | `steel_corner` at 300 s (K) | `plate_middle` at 300 s (K) | `copper_face` at 300 s (K) | `steel_face` at 300 s (K) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **scikit-fem P2, grid 1.25 mm** (value) | 18.45415879 | 8.62431597 | 2.950090019 | 350.450324 | 348.7878728 | 335.1986211 | 309.903191 | 349.5588371 | 339.1542543 |
| scikit-fem P1, grid 2.5 mm | +4.05e-04 (+2.2e-05) | +2.69e-04 (+3.1e-05) | +1.78e-04 (+6.0e-05) | -3.54e-02 (-1.0e-04) | -4.07e-02 (-1.2e-04) | +2.31e-01 (+6.9e-04) | +1.12e-03 (+3.6e-06) | -3.83e-02 (-1.1e-04) | +3.43e-03 (+1.0e-05) |
| scikit-fem P1, grid 1.25 mm | +1.15e-04 (+6.2e-06) | +1.12e-04 (+1.3e-05) | +3.91e-05 (+1.3e-05) | -9.47e-03 (-2.7e-05) | -1.04e-02 (-3.0e-05) | +6.10e-02 (+1.8e-04) | +3.62e-04 (+1.2e-06) | -1.05e-02 (-3.0e-05) | +2.84e-03 (+8.4e-06) |
| scikit-fem P2, grid 5 mm | +7.02e-05 (+3.8e-06) | +1.97e-04 (+2.3e-05) | -2.49e-05 (-8.5e-06) | -3.81e-03 (-1.1e-05) | -7.51e-03 (-2.2e-05) | +1.07e-01 (+3.2e-04) | +3.54e-04 (+1.1e-06) | -3.14e-03 (-9.0e-06) | +1.50e-03 (+4.4e-06) |
| scikit-fem P2, grid 2.5 mm | +1.46e-05 (+7.9e-07) | +5.02e-05 (+5.8e-06) | -5.68e-06 (-1.9e-06) | -6.44e-04 (-1.8e-06) | -1.34e-03 (-3.9e-06) | +1.99e-02 (+5.9e-05) | +9.23e-05 (+3.0e-07) | -5.44e-04 (-1.6e-06) | +3.50e-04 (+1.0e-06) |
| Omphys P1, Gmsh 4 mm | +9.65e-04 (+5.2e-05) | +1.21e-03 (+1.4e-04) | +4.93e-04 (+1.7e-04) | -7.06e-02 (-2.0e-04) | -7.43e-02 (-2.1e-04) | +2.51e-01 (+7.5e-04) | +7.05e-03 (+2.3e-05) | -8.12e-02 (-2.3e-04) | -1.04e-02 (-3.1e-05) |
| Omphys P1, Gmsh 2 mm | +3.93e-04 (+2.1e-05) | +5.46e-04 (+6.3e-05) | +1.33e-04 (+4.5e-05) | -3.24e-02 (-9.2e-05) | -3.12e-02 (-8.9e-05) | +1.16e-01 (+3.4e-04) | +4.33e-03 (+1.4e-05) | -3.12e-02 (-8.9e-05) | -2.66e-03 (-7.8e-06) |
| Omphys P1, Gmsh 1 mm | +1.13e-04 (+6.1e-06) | +1.76e-04 (+2.0e-05) | +2.89e-05 (+9.8e-06) | -8.33e-03 (-2.4e-05) | -1.01e-02 (-2.9e-05) | +1.25e-02 (+3.7e-05) | +1.05e-03 (+3.4e-06) | -8.90e-03 (-2.5e-05) | +2.04e-03 (+6.0e-06) |
| Omphys P2, Gmsh 4 mm | +2.88e-05 (+1.6e-06) | +8.54e-05 (+9.9e-06) | -1.00e-05 (-3.4e-06) | -1.44e-03 (-4.1e-06) | -1.83e-03 (-5.2e-06) | +4.67e-02 (+1.4e-04) | -3.12e-04 (-1.0e-06) | -1.09e-03 (-3.1e-06) | +8.09e-04 (+2.4e-06) |
| Omphys P2, Gmsh 2 mm | +7.85e-06 (+4.3e-07) | +2.83e-05 (+3.3e-06) | -3.07e-06 (-1.0e-06) | -3.29e-04 (-9.4e-07) | -7.28e-04 (-2.1e-06) | +8.98e-03 (+2.7e-05) | +4.74e-05 (+1.5e-07) | -2.76e-04 (-7.9e-07) | +3.76e-04 (+1.1e-06) |

Largest |difference| from the yardstick at the points over the outputs every 30 s to
300 s (K):

| Run | Largest |difference| (K) |
| --- | --- |
| scikit-fem P1, grid 2.5 mm | 2.31e-01 |
| scikit-fem P1, grid 1.25 mm | 6.10e-02 |
| scikit-fem P2, grid 5 mm | 1.07e-01 |
| scikit-fem P2, grid 2.5 mm | 1.99e-02 |
| Omphys P1, Gmsh 4 mm | 2.52e-01 |
| Omphys P1, Gmsh 2 mm | 1.16e-01 |
| Omphys P1, Gmsh 1 mm | 1.38e-02 |
| Omphys P2, Gmsh 4 mm | 4.67e-02 |
| Omphys P2, Gmsh 2 mm | 8.98e-03 |
