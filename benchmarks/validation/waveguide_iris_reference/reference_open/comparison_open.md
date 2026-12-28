# Iris in a WR-90 guide: Omphys, NGSolve and mode matching (ADR 0054)

Written by `reference_open/compare.py` from `results_omphys.json`
(841d24aa, 2026-12-28, dolfinx 0.11.0), `results_ngsolve.json` (ngsolve 6.2.2608, netgen-mesher 6.2.2608, netgen-occt 7.8.1, ngsolve-openblas 0.3.33, numpy 2.5.5) and `results_modes.json`.
Every difference of S is the modulus of the complex difference, so it counts the phase too.
Reference planes at the faces of the ports, time factor exp(+j omega t).

## Error of each one, estimated from itself alone

Largest over the band.

|  | Estimate | S11 | S21 |
| --- | --- | --- | --- |
| Omphys, near0.4 | distance to its limit, observed order | 2.8e-03 | 2.5e-03 |
| Omphys, near0.4 | distance to its limit, order 4/3 | 3.1e-03 | 3.2e-03 |
| Omphys, near0.2_far3 | distance to its limit, order 4/3 | 1.4e-03 | 1.4e-03 |
| NGSolve, finest run | distance to the run before | 1.1e-05 | 9.4e-06 |
| Mode matching | distance to half the modes | 2.0e-07 | 1.7e-07 |

Order of convergence of the Omphys runs with both sizes halved, over the band: S11 1.33 to 1.71; S21 1.36 to 1.83. Power that the Omphys ports
absorb in other modes: at most 4.2e-04 of the incident one.

## Differences, largest over the band

| Run | Elements | S11 from NGSolve | S21 from NGSolve | S11 from modes | S21 from modes |
| --- | --- | --- | --- | --- | --- |
| Omphys, near1.6 | 1294 | 2.3e-02 | 2.5e-02 | 2.3e-02 | 2.5e-02 |
| Omphys, near0.8 | 3672 | 8.3e-03 | 8.4e-03 | 8.3e-03 | 8.4e-03 |
| Omphys, near0.4 | 15180 | 3.6e-03 | 3.6e-03 | 3.6e-03 | 3.6e-03 |
| Omphys, near0.4_far3 | 7325 | 3.9e-03 | 4.1e-03 | 3.9e-03 | 4.1e-03 |
| Omphys, near0.2_far3 | 18148 | 1.8e-03 | 1.9e-03 | 1.8e-03 | 1.9e-03 |
| Omphys, limit of near0.8 and near0.4, observed order |  | 1.4e-03 | 1.7e-03 | 1.4e-03 | 1.7e-03 |
| Omphys, limit of near0.8 and near0.4, order 4/3 |  | 6.1e-04 | 5.5e-04 | 6.1e-04 | 5.5e-04 |
| Omphys, limit of the two with far3, order 4/3 |  | 4.7e-04 | 5.0e-04 | 4.8e-04 | 5.0e-04 |
| NGSolve, p3_l2_h8 | 111 | 1.1e-04 | 1.0e-04 | 1.1e-04 | 1.1e-04 |
| NGSolve, p4_l3_h8 | 128 | 1.1e-05 | 9.4e-06 | 1.3e-05 | 1.1e-05 |
| NGSolve, p5_l4_h8 | 145 | 0.0e+00 | 0.0e+00 | 2.0e-06 | 1.7e-06 |
| Modes, 50 in the slot |  | 3.4e-05 | 3.2e-05 | 3.2e-05 | 3.0e-05 |
| Modes, 100 in the slot |  | 1.4e-05 | 1.3e-05 | 1.2e-05 | 1.2e-05 |
| Modes, 200 in the slot |  | 2.8e-06 | 2.5e-06 | 1.0e-06 | 8.5e-07 |
| Modes, 400 in the slot |  | 2.2e-06 | 1.9e-06 | 2.0e-07 | 1.7e-07 |
| Modes, 800 in the slot |  | 2.0e-06 | 1.7e-06 | 0.0e+00 | 0.0e+00 |

## Which cells set the error of Omphys, at 12 GHz

Distance to mode matching, by the size of the cells at the two sides of the slot (`near`) and the
largest size (`far`), in mm.

| near | far | Elements | S11 | S21 |
| --- | --- | --- | --- | --- |
| 1.6 | 6 | 1294 | 2.26e-02 | 2.54e-02 |
| 0.8 | 3 | 3672 | 7.88e-03 | 8.39e-03 |
| 0.4 | 1.5 | 15180 | 3.39e-03 | 3.60e-03 |
| 0.4 | 3 | 7325 | 3.77e-03 | 4.10e-03 |
| 0.2 | 3 | 18148 | 1.77e-03 | 1.93e-03 |
| 0.2 | 1.5 | 25402 | 1.42e-03 | 1.53e-03 |
| 0.1 | 3 | 51922 | 1.02e-03 | 1.11e-03 |

## By frequency

Values of mode matching, and each code less them (modulus, and phase in degrees).

| GHz | S11 modulus, modes | Omphys finest | Omphys limit | NGSolve | phase, modes (deg) | Omphys finest | Omphys limit | NGSolve |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 8.5 | 0.871393 | +6.2e-04 | +8.1e-05 | +6.5e-07 | -53.7089 | +9.4e-02 | +2.3e-02 | +1.1e-04 |
| 9 | 0.835715 | +7.4e-04 | +9.6e-05 | +7.8e-07 | -86.2144 | +1.0e-01 | +2.6e-02 | +1.2e-04 |
| 9.5 | 0.799293 | +8.4e-04 | +1.0e-04 | +8.8e-07 | -116.6596 | +1.1e-01 | +2.9e-02 | +1.3e-04 |
| 10 | 0.762279 | +9.3e-04 | +1.1e-04 | +9.7e-07 | -145.6138 | +1.1e-01 | +3.1e-02 | +1.3e-04 |
| 10.5 | 0.724816 | +9.9e-04 | +1.2e-04 | +1.0e-06 | -173.4355 | +1.2e-01 | +3.4e-02 | +1.4e-04 |
| 11 | 0.687040 | +1.0e-03 | +1.3e-04 | +1.1e-06 | 159.6341 | +1.2e-01 | +3.6e-02 | +1.4e-04 |
| 11.5 | 0.649077 | +1.1e-03 | +1.5e-04 | +1.1e-06 | 133.4245 | +1.3e-01 | +3.9e-02 | +1.4e-04 |
| 12 | 0.611038 | +1.1e-03 | +1.9e-04 | +1.1e-06 | 107.8103 | +1.3e-01 | +4.1e-02 | +1.5e-04 |

| GHz | S21 modulus, modes | Omphys finest | Omphys limit | NGSolve | phase, modes (deg) | Omphys finest | Omphys limit | NGSolve |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 8.5 | 0.490585 | -1.1e-03 | -1.7e-04 | -1.2e-06 | -143.7089 | +9.3e-02 | +2.1e-02 | +9.0e-05 |
| 9 | 0.549163 | -1.2e-03 | -1.7e-04 | -1.2e-06 | -176.2144 | +1.0e-01 | +2.3e-02 | +9.7e-05 |
| 9.5 | 0.600942 | -1.1e-03 | -1.6e-04 | -1.2e-06 | 153.3404 | +1.1e-01 | +2.5e-02 | +1.0e-04 |
| 10 | 0.647249 | -1.1e-03 | -1.5e-04 | -1.1e-06 | 124.3862 | +1.1e-01 | +2.6e-02 | +1.1e-04 |
| 10.5 | 0.688942 | -1.1e-03 | -1.4e-04 | -1.1e-06 | 96.5645 | +1.2e-01 | +2.7e-02 | +1.1e-04 |
| 11 | 0.726619 | -1.0e-03 | -1.5e-04 | -1.0e-06 | 69.6341 | +1.2e-01 | +2.8e-02 | +1.1e-04 |
| 11.5 | 0.760723 | -9.8e-04 | -1.7e-04 | -9.6e-07 | 43.4245 | +1.2e-01 | +3.0e-02 | +1.1e-04 |
| 12 | 0.791601 | -9.3e-04 | -1.9e-04 | -8.7e-07 | 17.8103 | +1.2e-01 | +3.3e-02 | +1.1e-04 |
