# Permeation through a slab: Omphys, FESTIM and the series (ADR 0054)

Written by `reference_open/compare.py` from `results_festim.json` (computed by FESTIM 1.4.2, fenics-dolfin 2019.1.0, numpy 1.24.4) and
`results_omphys.json` (main of 2026-12-28 (dolfinx 0.11.0, WSL2)). Downstream flow of mobile hydrogen;
steady value D c0 / L = 1.643001e-07 mol/(m² s). Meshes: coarse 99 cells and 0.5 s (those of
the FESTIM V&V book), middle 198 and 0.25 s, fine 396 and 0.125 s; P1, backward Euler.
The effective diffusivity is D / (1 + k n / p) = 6.687967e-09 m²/s.
Each Omphys run gives the whole curve (`output.boundary_series`), every 0.5 s.

## Without the trap: the series is exact

Run minus series, over the steady flow:

| Run | 10 s | 15 s | 20 s | 30 s | 40 s | 60 s | 100 s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Series** (mol/(m² s)) | 1.123825e-07 | 1.435446e-07 | 1.560316e-07 | 1.629884e-07 | 1.640920e-07 | 1.642949e-07 | 1.643001e-07 |
| Omphys, coarse | -2.4e-02 | -1.6e-02 | -8.7e-03 | -2.2e-03 | -4.8e-04 | -2.0e-05 | -2.5e-08 |
| Omphys, middle | -1.2e-02 | -8.0e-03 | -4.3e-03 | -1.0e-03 | -2.3e-04 | -8.9e-06 | -1.0e-08 |
| Omphys, fine | -6.2e-03 | -4.0e-03 | -2.1e-03 | -5.2e-04 | -1.1e-04 | -4.2e-06 | -4.7e-09 |
| FESTIM, coarse | -2.4e-02 | -1.6e-02 | -8.7e-03 | -2.2e-03 | -4.8e-04 | -2.0e-05 | -4.2e-07 |
| FESTIM, middle | -1.2e-02 | -8.0e-03 | -4.3e-03 | -1.0e-03 | -2.3e-04 | -8.9e-06 | -6.0e-07 |
| FESTIM, fine | -6.2e-03 | -4.0e-03 | -2.1e-03 | -5.2e-04 | -1.1e-04 | -4.2e-06 | -8.9e-07 |

Omphys minus FESTIM on the same mesh and step, over the steady flow:

| Mesh | 10 s | 15 s | 20 s | 30 s | 40 s | 60 s | 100 s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| coarse | -5.5e-05 | -2.4e-05 | -9.9e-06 | -1.7e-06 | -2.9e-07 | -8.6e-09 | +4.0e-07 |
| middle | -1.3e-05 | -5.6e-06 | -2.3e-06 | -3.8e-07 | -6.3e-08 | -1.7e-09 | +5.9e-07 |
| fine | -3.3e-06 | -1.4e-06 | -5.5e-07 | -8.9e-08 | -1.4e-08 | -3.8e-10 | +8.8e-07 |

Omphys over the whole curve, where it is farthest from the series:

| Mesh | Instants | Run minus series, over the steady flow | At |
| --- | --- | --- | --- |
| coarse | 200 | +2.5e-02 | 3 s |
| middle | 200 | +1.4e-02 | 3 s |
| fine | 200 | +7.7e-03 | 3 s |

## With the trap: the series is the effective-diffusivity approximation

Run minus series, over the steady flow:

| Run | 10 s | 15 s | 20 s | 30 s | 40 s | 60 s | 100 s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Series** (mol/(m² s)) | 1.706194e-08 | 4.843083e-08 | 7.820279e-08 | 1.190601e-07 | 1.408664e-07 | 1.580388e-07 | 1.638534e-07 |
| Omphys, coarse | +8.3e-03 | -2.2e-03 | -7.7e-03 | -8.5e-03 | -6.1e-03 | -2.5e-03 | -3.0e-04 |
| Omphys, middle | +4.3e-03 | -1.2e-03 | -4.0e-03 | -4.3e-03 | -3.1e-03 | -1.2e-03 | -1.5e-04 |
| Omphys, fine | +2.2e-03 | -6.1e-04 | -2.0e-03 | -2.2e-03 | -1.5e-03 | -6.2e-04 | -7.5e-05 |
| FESTIM, coarse | +8.3e-03 | -2.1e-03 | -7.6e-03 | -8.4e-03 | -6.1e-03 | -2.5e-03 | -3.0e-04 |
| FESTIM, middle | +4.4e-03 | -1.1e-03 | -3.9e-03 | -4.2e-03 | -3.1e-03 | -1.2e-03 | -1.5e-04 |
| FESTIM, fine | +2.2e-03 | -5.9e-04 | -2.0e-03 | -2.1e-03 | -1.5e-03 | -6.1e-04 | -7.3e-05 |

Omphys minus FESTIM on the same mesh and step, over the steady flow:

| Mesh | 10 s | 15 s | 20 s | 30 s | 40 s | 60 s | 100 s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| coarse | -8.5e-05 | -1.1e-04 | -1.0e-04 | -7.3e-05 | -4.7e-05 | -1.7e-05 | -2.0e-06 |
| middle | -2.7e-05 | -4.0e-05 | -4.4e-05 | -3.8e-05 | -2.8e-05 | -1.2e-05 | -1.6e-06 |
| fine | -1.1e-05 | -2.2e-05 | -2.8e-05 | -2.9e-05 | -2.3e-05 | -1.1e-05 | -1.5e-06 |

Omphys over the whole curve, where it is farthest from the series:

| Mesh | Instants | Run minus series, over the steady flow | At |
| --- | --- | --- | --- |
| coarse | 200 | +1.1e-02 | 8 s |
| middle | 200 | +5.7e-03 | 7.5 s |
| fine | 200 | +3.0e-03 | 7.5 s |

## Trapping rate, with and without saturation

Omphys, 99 cells, steps of 0.02 s (`short_steps` and `full_rate`):

| Rate | 10 s | 15 s | 20 s | 30 s |
| --- | --- | --- | --- | --- |
| k c_m n (mol/(m² s)) | 1.710702e-08 | 4.840820e-08 | 7.814952e-08 | 1.190068e-07 |
| k c_m (n - c_t) (mol/(m² s)) | 1.710803e-08 | 4.841087e-08 | 7.815335e-08 | 1.190111e-07 |
| Difference over the steady flow | -6.2e-06 | -1.6e-05 | -2.3e-05 | -2.6e-05 |

## Trapped hydrogen as a state variable

`state_variable`, 99 cells, steps of 0.5 s, against the two-species model on the same mesh and
step (`trap_coarse`), and `state_full_rate` with the rate FESTIM uses, k c_m (n - c_t) - p c_t.
See the README, "What this case found".

| Trapped hydrogen | 10 s | 15 s | 20 s | 30 s | 40 s | 60 s | 100 s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Second species (mol/(m² s)) | 1.841748e-08 | 4.806979e-08 | 7.693553e-08 | 1.176632e-07 | 1.398561e-07 | 1.576270e-07 | 1.638034e-07 |
| State variable (mol/(m² s)) | 1.844259e-08 | 4.808822e-08 | 7.694508e-08 | 1.176640e-07 | 1.398547e-07 | 1.576257e-07 | 1.638032e-07 |
| Difference over the steady flow | +1.5e-04 | +1.1e-04 | +5.8e-05 | +5.1e-06 | -8.6e-06 | -8.0e-06 | -1.4e-06 |
| State variable, full rate (mol/(m² s)) | 1.844359e-08 | 4.809076e-08 | 7.694876e-08 | 1.176682e-07 | 1.398583e-07 | 1.576274e-07 | 1.638034e-07 |
| Full rate minus FESTIM (coarse) over the steady flow | +7.4e-05 | +1.7e-05 | -2.4e-05 | -4.2e-05 | -3.4e-05 | -1.5e-05 | -1.9e-06 |

## The source `immobile_exchange`, full rate

One species with the source `immobile_exchange` (ADR 0061), k c_m (n - c_t) - p c_t, the rate
FESTIM solves. The case of the book (`exchange_*`), where at most 1.5e-4 of the traps fill:

| Run | 10 s | 15 s | 20 s | 30 s | 40 s | 60 s | 100 s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| FESTIM, coarse (mol/(m² s)) | 1.843138e-08 | 4.808801e-08 | 7.695273e-08 | 1.176751e-07 | 1.398638e-07 | 1.576299e-07 | 1.638037e-07 |
| Omphys minus FESTIM, coarse, over the steady flow | +7.4e-05 | +1.7e-05 | -2.4e-05 | -4.2e-05 | -3.4e-05 | -1.5e-05 | -1.9e-06 |
| FESTIM, middle (mol/(m² s)) | 1.777833e-08 | 4.824418e-08 | 7.756022e-08 | 1.183621e-07 | 1.403645e-07 | 1.578356e-07 | 1.638290e-07 |
| Omphys minus FESTIM, middle, over the steady flow | +2.0e-05 | +3.6e-06 | -6.7e-06 | -1.1e-05 | -8.4e-06 | -3.7e-06 | -4.7e-07 |
| FESTIM, fine (mol/(m² s)) | 1.742879e-08 | 4.833426e-08 | 7.787841e-08 | 1.187114e-07 | 1.406166e-07 | 1.579382e-07 | 1.638414e-07 |
| Omphys minus FESTIM, fine, over the steady flow | +5.1e-06 | +8.2e-07 | -1.8e-06 | -2.7e-06 | -2.1e-06 | -9.1e-07 | -1.1e-07 |

Few traps that release slowly (`filled_*`; n = 0.02 mol/m³, p = 1000 1/s, not in the book): 93 %
of them fill at the upstream face, and the flow comes through only once they have.

| Run | 10 s | 15 s | 20 s | 30 s | 40 s | 60 s | 100 s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| FESTIM, coarse (mol/(m² s)) | 6.686969e-17 | 4.768286e-14 | 3.868717e-12 | 8.331903e-10 | 1.649741e-08 | 1.260118e-07 | 1.634555e-07 |
| Omphys minus FESTIM, coarse, over the steady flow | +2.5e-10 | +8.5e-08 | +3.4e-06 | +1.7e-04 | +2.7e-04 | -5.4e-04 | -1.4e-05 |
| FESTIM, middle (mol/(m² s)) | 2.041509e-18 | 9.260123e-15 | 1.739620e-12 | 6.868086e-10 | 1.602095e-08 | 1.268338e-07 | 1.635088e-07 |
| Omphys minus FESTIM, middle, over the steady flow | +3.2e-12 | +6.2e-09 | +5.3e-07 | +4.2e-05 | +7.2e-05 | -1.4e-04 | -3.6e-06 |
| FESTIM, fine (mol/(m² s)) | 1.044439e-19 | 2.784999e-15 | 1.027241e-12 | 6.143145e-10 | 1.578243e-08 | 1.272682e-07 | 1.635352e-07 |
| Omphys minus FESTIM, fine, over the steady flow | +6.4e-14 | +6.4e-10 | +9.7e-08 | +1.0e-05 | +1.8e-05 | -3.6e-05 | -9.0e-07 |
