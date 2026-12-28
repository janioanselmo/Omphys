# Iris across the width: Omphys, NGSolve and mode matching (ADR 0054)

Written by `reference_open/compare.py` from `results_omphys.json`
(992c9fd9, 2026-12-28, dolfinx 0.11.0), `results_ngsolve.json` (ngsolve 6.2.2608, netgen-mesher 6.2.2608, netgen-occt 7.8.1, ngsolve-openblas 0.3.33, numpy 2.5.5) and `results_modes.json`.
Every difference of S is the modulus of the complex difference, so it counts the phase too, and
the largest over the frequencies. Reference planes at the faces of the ports, time factor
exp(+j omega t). Power that the Omphys ports absorb in other modes: at most 1.9e-04 of the
incident one.

## Air: relative permittivity 1+0j in the slot

Error of each one, estimated from itself alone:

|  | Estimate | S11 | S21 |
| --- | --- | --- | --- |
| Omphys, near0.2 | distance to the limit with near0.4, order 1.33 | 1.3e-03 | 1.3e-03 |
| Omphys, near0.2 | distance to near0.2_far1.5 | 3.2e-04 | 3.1e-04 |
| NGSolve, finest run | distance to the run before | 3.5e-06 | 3.4e-06 |
| Mode matching | distance to half the modes | 2.0e-07 | 2.0e-07 |

Order seen in the three Omphys meshes with 3 mm elsewhere: 1.32 to 1.48.

Differences:

| Run | Elements | S11, modes | S21, modes | S11, NGSolve | S21, NGSolve |
| --- | --- | --- | --- | --- | --- |
| Omphys, near0.8 | 3984 | 9.5e-03 | 9.4e-03 | 9.5e-03 | 9.4e-03 |
| Omphys, near0.4 | 8249 | 3.8e-03 | 3.8e-03 | 3.8e-03 | 3.8e-03 |
| Omphys, near0.2 | 19942 | 1.8e-03 | 1.8e-03 | 1.8e-03 | 1.8e-03 |
| Omphys, near0.2_far1.5 | 30618 | 1.5e-03 | 1.5e-03 | 1.5e-03 | 1.5e-03 |
| Omphys, that limit |  | 4.9e-04 | 4.8e-04 | 4.9e-04 | 4.8e-04 |
| NGSolve, p3_l2_h8 | 55 | 3.6e-05 | 3.7e-05 | 3.6e-05 | 3.7e-05 |
| NGSolve, p4_l3_h8 | 64 | 4.0e-06 | 3.9e-06 | 3.5e-06 | 3.4e-06 |
| NGSolve, p5_l4_h8 | 73 | 5.1e-07 | 4.8e-07 | 0.0e+00 | 0.0e+00 |
| Modes, 50 orders in the slot |  | 4.2e-06 | 4.1e-06 | 3.7e-06 | 3.7e-06 |
| Modes, 100 orders in the slot |  | 1.0e-06 | 9.8e-07 | 4.9e-07 | 5.5e-07 |
| Modes, 200 orders in the slot |  | 2.0e-07 | 2.0e-07 | 3.5e-07 | 3.3e-07 |
| Modes, 400 orders in the slot |  | 0.0e+00 | 0.0e+00 | 5.1e-07 | 4.8e-07 |

By frequency, mode matching and each one less it (modulus, phase in degrees):

| GHz |  | modulus, modes | Omphys finest | Omphys limit | NGSolve | phase, modes | Omphys finest | Omphys limit | NGSolve |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 8.5 | S11 | 0.563418 | +1.2e-03 | +4.2e-04 | +3.8e-07 | -29.3330 | -8.7e-02 | -2.6e-02 | -2.9e-05 |
| 8.5 | S21 | 0.826172 | -8.6e-04 | -3.2e-04 | -2.6e-07 | 60.6670 | -8.5e-02 | -2.5e-02 | -2.6e-05 |
| 10 | S11 | 0.693041 | +9.6e-04 | +3.4e-04 | +3.4e-07 | -144.0505 | -7.9e-02 | -1.6e-02 | -3.2e-05 |
| 10 | S21 | 0.720898 | -9.6e-04 | -3.7e-04 | -3.3e-07 | -54.0505 | -7.6e-02 | -1.6e-02 | -2.8e-05 |
| 12 | S11 | 0.795399 | +6.2e-04 | +1.5e-04 | +2.6e-07 | 83.9813 | -7.0e-02 | +5.3e-04 | -3.2e-05 |
| 12 | S21 | 0.606087 | -9.6e-04 | -3.5e-04 | -3.4e-07 | 173.9813 | -6.1e-02 | +1.3e-02 | -2.6e-05 |

## Lossy: relative permittivity 4-1j in the slot

Error of each one, estimated from itself alone:

|  | Estimate | S11 | S21 |
| --- | --- | --- | --- |
| Omphys, near0.2 | distance to the limit with near0.4, order 1.59 | 7.9e-05 | 5.5e-05 |
| Omphys, near0.2 | distance to near0.2_far1.5 | 2.7e-04 | 1.1e-04 |
| NGSolve, finest run | distance to the run before | 2.7e-06 | 8.5e-07 |
| Mode matching | distance to half the modes | 8.9e-08 | 8.7e-08 |

Order seen in the three Omphys meshes with 3 mm elsewhere: 0.46 to 2.59.

Differences:

| Run | Elements | S11, modes | S21, modes | S11, NGSolve | S21, NGSolve |
| --- | --- | --- | --- | --- | --- |
| Omphys, near0.8 | 3984 | 3.3e-04 | 3.3e-04 | 3.3e-04 | 3.3e-04 |
| Omphys, near0.4 | 8249 | 1.7e-04 | 1.0e-04 | 1.7e-04 | 1.0e-04 |
| Omphys, near0.2 | 19942 | 2.8e-04 | 1.2e-04 | 2.8e-04 | 1.2e-04 |
| Omphys, near0.2_far1.5 | 30618 | 3.0e-05 | 3.1e-05 | 3.0e-05 | 3.1e-05 |
| Omphys, that limit |  | 3.4e-04 | 1.6e-04 | 3.4e-04 | 1.6e-04 |
| NGSolve, p3_l2_h8 | 55 | 5.4e-05 | 2.4e-05 | 5.4e-05 | 2.4e-05 |
| NGSolve, p4_l3_h8 | 64 | 2.7e-06 | 8.2e-07 | 2.7e-06 | 8.5e-07 |
| NGSolve, p5_l4_h8 | 73 | 3.3e-08 | 2.2e-08 | 0.0e+00 | 0.0e+00 |
| Modes, 50 orders in the slot |  | 1.8e-06 | 1.7e-06 | 1.8e-06 | 1.7e-06 |
| Modes, 100 orders in the slot |  | 4.3e-07 | 4.3e-07 | 4.3e-07 | 4.2e-07 |
| Modes, 200 orders in the slot |  | 8.9e-08 | 8.7e-08 | 8.7e-08 | 8.2e-08 |
| Modes, 400 orders in the slot |  | 0.0e+00 | 0.0e+00 | 3.3e-08 | 2.2e-08 |

By frequency, mode matching and each one less it (modulus, phase in degrees):

| GHz |  | modulus, modes | Omphys finest | Omphys limit | NGSolve | phase, modes | Omphys finest | Omphys limit | NGSolve |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 8.5 | S11 | 0.875785 | -1.4e-06 | +2.6e-06 | +4.7e-09 | -66.6834 | +2.0e-03 | +3.6e-03 | +1.1e-06 |
| 8.5 | S21 | 0.325603 | +2.0e-05 | -1.7e-05 | +1.0e-08 | 35.9545 | +2.9e-04 | +3.3e-03 | -9.8e-07 |
| 10 | S11 | 0.887546 | +2.2e-05 | +2.6e-05 | +2.0e-08 | -172.1970 | +4.3e-04 | +9.2e-03 | -1.5e-07 |
| 10 | S21 | 0.320074 | -1.1e-05 | -4.6e-05 | -5.2e-09 | -71.5338 | -2.0e-03 | +8.3e-03 | -2.9e-06 |
| 12 | S11 | 0.902734 | +2.1e-05 | -2.5e-06 | +2.8e-08 | 63.5084 | +2.8e-04 | +2.2e-02 | -1.1e-06 |
| 12 | S21 | 0.306145 | -3.1e-05 | -3.8e-05 | -9.6e-09 | 161.8859 | -7.2e-05 | +2.9e-02 | -3.8e-06 |

Power absorbed, over the incident one: from the S-parameters, and integrated from the field.

| GHz | modes | NGSolve | NGSolve, from the field in the slot | Omphys finest | Omphys limit |
| --- | --- | --- | --- | --- | --- |
| 8.5 | 0.1269840 | 0.1269840 | 0.1269840 | 0.1269734 | 0.1269909 |
| 10 | 0.1098142 | 0.1098141 | 0.1098141 | 0.1097820 | 0.1097977 |
| 12 | 0.0913463 | 0.0913463 | 0.0913463 | 0.0913269 | 0.0913739 |

## Mode matching by itself

Errors that do not depend on the number of modes (`mode_matching.py`, `checks`):

| Check | Error |
| --- | --- |
| slab | 3.4e-16 |
| power | 4.4e-16 |
| small_loss | 2.3e-04 |
