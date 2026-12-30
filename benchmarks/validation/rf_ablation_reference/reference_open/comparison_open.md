# Radiofrequency ablation: Omphys and NGSolve (open reference, ADR 0054)

Written by `reference_open/compare.py` from `results_ngsolve.json`, `results_exact.json`,
`results_published.json` (ngsolve 6.2.2608, netgen-mesher 6.2.2608, netgen-occt 7.8.1, ngsolve-openblas 0.3.33, numpy 2.6.0) and `results_omphys.json` (Omphys
1.5.0 and #738, 2026-12-30 (dolfinx 0.11.0, WSL2)). Yardstick: **NGSolve order 6**,
6 levels of geometric refinement at the ends of the bare tip,
240 time steps. Differences are of each run minus the yardstick: in kelvins for
temperatures, relative for the rest (for the damage `lnD_...` too, of D itself). In the names of
the NGSolve runs, p is the order, l the levels, h the mesh size in mm and n the time steps.

## Parts with an exact answer

Differences from the exact value.

| Case and quantity | Exact | Difference |
| --- | --- | --- |
| tube, current (A) | 0.17907078 | NGSolve: +4.8e-13; Omphys: +2.1e-06 |
| tube, Joule power (W) | 5.7049273 | NGSolve: +4.8e-13; Omphys: +2.1e-06 |
| tube, temperature at the needle | 95.308817 degC | NGSolve: -0.0000 K; Omphys: +0.0071 K |
| tube, temperature at 3 mm | 86.221318 degC | NGSolve: +0.0000 K; Omphys: +0.0003 K |
| tube, temperature at 5 mm | 71.329995 degC | NGSolve: +0.0000 K; Omphys: -0.0000 K |
| tube, temperature at 10 mm | 50.782480 degC | NGSolve: +0.0000 K; Omphys: +0.0000 K |
| isothermal needle, highest temperature | 57.649942 degC | NGSolve: +0.0003 K; Omphys: +0.0021 K |
| even heating, temperature | 93.127483 degC | NGSolve 60 steps: +0.0068 K; NGSolve 120 steps: +0.0017 K; NGSolve 240 steps: +0.0004 K; Omphys 2 s: -0.0329 K; Omphys 1 s: -0.0086 K; Omphys 0.5 s: -0.0022 K |
| even heating, damage | 10622.441 | NGSolve 60 steps: +2.3e-03; NGSolve 120 steps: +5.6e-04; NGSolve 240 steps: +1.4e-04; Omphys 2 s: -2.8e-03; Omphys 1 s: -8.0e-04; Omphys 0.5 s: -2.1e-04 |
| 50 degC for 600 s, damage | 9.8275104 | NGSolve: +7.2e-16; Omphys: +2.9e-15 |

## Runs of the ablation

| Run | Elements | Unknowns | Time steps |
| --- | --- | --- | --- |
| NGSolve p3_l2_h4_n48 | 152 | 1628 | 48 |
| NGSolve p3_l2_h4_n120 | 152 | 1628 | 120 |
| NGSolve p4_l4_h2_n30 | 483 | 8494 | 30 |
| NGSolve p4_l4_h2_n60 | 483 | 8494 | 60 |
| NGSolve p4_l4_h2_n120 | 483 | 8494 | 120 |
| NGSolve p5_l5_h2_n120 | 490 | 13542 | 120 |
| NGSolve p6_l6_h1.5_n240 | 858 | 33254 | 240 |
| Omphys, coarse mesh, 1 s | 1711 |  |  |
| Omphys, middle mesh, 1 s | 7703 |  |  |
| Omphys, fine mesh, 1 s | 34974 |  |  |
| Omphys, middle mesh, 2 s | 7703 |  |  |
| Omphys, middle mesh, 0.5 s | 7703 |  |  |
| Omphys, middle mesh, Euler 5 s | 7703 |  |  |
| Omphys, middle mesh, Euler 2.5 s | 7703 |  |  |
| Omphys, middle mesh, Euler 1.25 s | 7703 |  |  |
| Omphys, the example as it ships | 1919 |  |  |

## In time: yardstick, and Omphys on the finest mesh in brackets

| Time (s) | `impedance` | `T_max` | `T_beside_tip` | `lnD_beside_tip` | `lesion_volume` |
| --- | --- | --- | --- | --- | --- |
| 20 | 206.3679 ohm (+5.8e-05) | 67.3904 degC (-0.0160 K) | 48.0633 degC (-0.0057 K) | 0.0622353 (+4.6e-05) | 13.304 mm3 (-3.7e-03) |
| 40 | 193.0714 ohm (+3.0e-05) | 74.7410 degC (-0.0099 K) | 54.7480 degC (-0.0057 K) | 0.656437 (+3.1e-06) | 120.646 mm3 (-2.6e-04) |
| 60 | 184.4044 ohm (+1.9e-05) | 79.6658 degC (-0.0035 K) | 60.5140 degC (-0.0051 K) | 4.06634 (-5.2e-04) | 248.450 mm3 (+5.4e-05) |
| 80 | 177.9797 ohm (+1.3e-05) | 83.4937 degC (-0.0028 K) | 65.2358 degC (-0.0042 K) | 18.179 (-7.4e-04) | 385.161 mm3 (+1.8e-04) |
| 100 | 172.8776 ohm (+9.3e-06) | 86.6730 degC (-0.0025 K) | 69.1705 degC (-0.0036 K) | 62.4752 (-7.7e-04) | 528.057 mm3 (+3.0e-04) |
| 120 | 168.6497 ohm (+6.5e-06) | 89.4340 degC (-0.0023 K) | 72.5425 degC (-0.0032 K) | 177.009 (-7.6e-04) | 675.714 mm3 (+3.3e-04) |

## At 120 s: convergence of NGSolve

| Quantity | Yardstick | p3_l2_h4_n48 | p3_l2_h4_n120 | p4_l4_h2_n30 | p4_l4_h2_n60 | p4_l4_h2_n120 | p5_l5_h2_n120 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `current` | 0.1304479 A | +1.4e-03 | +1.4e-03 | +7.7e-05 | +3.8e-05 | +2.8e-05 | +5.8e-06 |
| `impedance` | 168.6497 ohm | -1.4e-03 | -1.4e-03 | -7.7e-05 | -3.8e-05 | -2.8e-05 | -5.8e-06 |
| `power` | 2.869854 W | +1.4e-03 | +1.4e-03 | +7.7e-05 | +3.8e-05 | +2.8e-05 | +5.8e-06 |
| `T_max` | 89.4340 degC | -0.0341 K | -0.0361 K | +0.0009 K | -0.0036 K | -0.0047 K | -0.0003 K |
| `T_tip_end` | 89.4340 degC | -0.0343 K | -0.0362 K | -0.0011 K | -0.0056 K | -0.0067 K | -0.0004 K |
| `T_below_tip` | 60.2525 degC | -0.0152 K | -0.0166 K | +0.0022 K | -0.0010 K | -0.0018 K | +0.0004 K |
| `T_beside_1mm` | 74.9943 degC | -0.1027 K | -0.1052 K | -0.0221 K | -0.0280 K | -0.0294 K | +0.0017 K |
| `T_beside_tip` | 72.5425 degC | +0.1866 K | +0.1842 K | -0.0002 K | -0.0059 K | -0.0073 K | +0.0067 K |
| `T_beside_4mm` | 55.1936 degC | -0.1228 K | -0.1247 K | +0.0058 K | +0.0013 K | +0.0002 K | +0.0003 K |
| `T_beside_shaft` | 51.6983 degC | -0.0037 K | -0.0048 K | +0.0063 K | +0.0038 K | +0.0031 K | +0.0003 K |
| `lnD_tip_end` | 14801.1 | -8.8e-03 | -9.4e-03 | +3.6e-04 | -9.9e-04 | -1.3e-03 | +8.8e-05 |
| `lnD_below_tip` | 9.47733 | -4.3e-03 | -4.8e-03 | +9.5e-04 | -1.8e-04 | -4.5e-04 | +1.1e-04 |
| `lnD_beside_1mm` | 330.218 | -2.3e-02 | -2.4e-02 | -5.0e-03 | -6.9e-03 | -7.3e-03 | +4.6e-04 |
| `lnD_beside_tip` | 177.009 | +4.8e-02 | +4.8e-02 | +2.5e-04 | -1.6e-03 | -2.1e-03 | +1.8e-03 |
| `lnD_beside_4mm` | 1.88125 | -2.8e-02 | -2.8e-02 | +1.8e-03 | +4.3e-04 | +8.1e-05 | +8.1e-05 |
| `lnD_beside_shaft` | 0.974061 | +6.1e-03 | +5.7e-03 | +1.9e-03 | +1.1e-03 | +8.8e-04 | -2.1e-05 |
| `lesion_volume` | 675.714 mm3 | -5.2e-03 | -5.3e-03 | +4.9e-04 | +1.4e-04 | +5.4e-05 | +2.5e-05 |
| `lesion_widest` | 4.3665 mm | -4.4e-03 | -4.5e-03 | +2.3e-04 | +6.1e-05 | +1.9e-05 | +1.1e-05 |
| `lesion_bottom` | 12.1032 mm | -1.3e-04 | -1.2e-04 | -2.1e-05 | +1.3e-05 | +2.2e-05 | -1.5e-06 |
| `lesion_top` | 27.3262 mm | +1.1e-04 | +1.0e-04 | +2.5e-05 | +9.9e-06 | +6.3e-06 | +2.3e-06 |

## At 120 s: Omphys

| Quantity | Yardstick | coarse mesh, 1 s | middle mesh, 1 s | fine mesh, 1 s | middle mesh, 2 s | middle mesh, 0.5 s | middle mesh, Euler 5 s | middle mesh, Euler 2.5 s | middle mesh, Euler 1.25 s | the example as it ships |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `current` | 0.1304479 A | +2.6e-04 | +4.3e-05 | -6.5e-06 | -1.3e-05 | +5.7e-05 | -3.3e-03 | -1.6e-03 | -7.2e-04 | +3.6e-02 |
| `impedance` | 168.6497 ohm | -2.6e-04 | -4.3e-05 | +6.5e-06 | +1.3e-05 | -5.7e-05 | +3.4e-03 | +1.6e-03 | +7.2e-04 | -3.4e-02 |
| `power` | 2.869854 W | +2.6e-04 | +4.3e-05 | -6.5e-06 | -1.3e-05 | +5.7e-05 | -3.3e-03 | -1.6e-03 | -7.2e-04 | +3.6e-02 |
| `T_max` | 89.4340 degC | -0.0100 K | -0.0034 K | -0.0023 K | -0.0096 K | -0.0019 K | -0.4000 K | -0.1907 K | -0.0931 K | -2.1846 K |
| `T_tip_end` | 89.4340 degC | -0.0099 K | -0.0034 K | -0.0022 K | -0.0095 K | -0.0018 K | -0.3999 K | -0.1907 K | -0.0931 K |  |
| `T_below_tip` | 60.2525 degC | +0.0026 K | -0.0010 K | -0.0016 K | -0.0055 K | +0.0001 K | -0.2888 K | -0.1368 K | -0.0661 K |  |
| `T_beside_1mm` | 74.9943 degC | -0.0106 K | -0.0047 K | -0.0027 K | -0.0127 K | -0.0026 K | -0.5000 K | -0.2377 K | -0.1159 K |  |
| `T_beside_tip` | 72.5425 degC | -0.0091 K | -0.0049 K | -0.0032 K | -0.0128 K | -0.0029 K | -0.4878 K | -0.2320 K | -0.1133 K | -1.0540 K |
| `T_beside_4mm` | 55.1936 degC | -0.0053 K | -0.0033 K | -0.0025 K | -0.0097 K | -0.0016 K | -0.3584 K | -0.1692 K | -0.0821 K |  |
| `T_beside_shaft` | 51.6983 degC | +0.0246 K | +0.0052 K | +0.0001 K | +0.0015 K | +0.0061 K | -0.2219 K | -0.1021 K | -0.0462 K |  |
| `lnD_tip_end` | 14801.1 | -2.3e-03 | -7.9e-04 | -5.2e-04 | -2.3e-03 | -4.1e-04 | -1.0e-01 | -5.1e-02 | -2.6e-02 | -4.3e-01 |
| `lnD_below_tip` | 9.47733 | +3.6e-02 | +1.3e-03 | +6.5e-04 | -3.5e-05 | +1.6e-03 | -8.7e-02 | -4.2e-02 | -2.0e-02 | +5.2e-01 |
| `lnD_beside_1mm` | 330.218 | -1.8e-03 | -2.1e-03 | -1.3e-03 | -4.1e-03 | -1.6e-03 | -1.3e-01 | -6.5e-02 | -3.3e-02 | -2.8e-01 |
| `lnD_beside_tip` | 177.009 | -2.0e-03 | -1.1e-03 | -7.6e-04 | -3.0e-03 | -5.9e-04 | -1.3e-01 | -6.3e-02 | -3.2e-02 | -2.5e-01 |
| `lnD_beside_4mm` | 1.88125 | +2.9e-02 | +7.1e-03 | +1.9e-03 | +5.5e-03 | +7.6e-03 | -8.6e-02 | -3.8e-02 | -1.5e-02 | -8.3e-02 |
| `lnD_beside_shaft` | 0.974061 | +1.2e-02 | +3.6e-03 | +8.4e-04 | +2.6e-03 | +3.9e-03 | -6.4e-02 | -3.0e-02 | -1.3e-02 | +8.5e-01 |
| `lesion_volume` | 675.714 mm3 | +6.8e-03 | +1.7e-03 | +3.3e-04 | +1.2e-03 | +1.8e-03 | -2.5e-02 | -1.1e-02 | -4.5e-03 | +3.4e-02 |
| `lesion_widest` | 4.3665 mm | +8.9e-03 | +9.8e-04 | +4.5e-04 | +7.9e-04 | +1.0e-03 | -1.1e-02 | -4.6e-03 | -1.7e-03 | -5.3e-03 |
| `lesion_bottom` | 12.1032 mm | -1.8e-03 | -5.1e-04 | -7.6e-05 | -4.6e-04 | -5.2e-04 | +2.5e-03 | +9.3e-04 | +1.9e-04 | -1.6e-02 |
| `lesion_top` | 27.3262 mm | +5.2e-04 | +1.8e-04 | +1.9e-05 | +1.6e-04 | +1.8e-04 | -1.2e-03 | -4.6e-04 | -1.3e-04 | +1.5e-02 |

The lesion is measured here on the damage written at the vertices of the cells, its logarithm
linear in each cell. The volume that `omphys run` prints, from the damage itself, differs from the
yardstick by -2.0e-04 on the finest mesh.

## Published ablations (Chang and Nguyen 2004)

| Case | Paper, highest T (degC) | Paper, lesion (mm3) | NGSolve, T | NGSolve, lesion | Omphys, T | Omphys, lesion |
| --- | --- | --- | --- | --- | --- | --- |
| 10V no blood | 44.3 | 0 | 49.14 | 2508 | 49.14 | 2494 |
| 20V no blood | 71.1 | 121 | 95.40 | 25965 | 95.41 | 25996 |
| 10V blood | 42.3 | 0 | 45.60 | 514 | 45.60 | 514 |
| 20V blood | 60.7 | 4 | 85.80 | 10788 | 85.80 | 10769 |
| 25V blood | 79.7 | 131 | 125.99 | 21952 | 125.99 | 21915 |

| Case | Measured, width x depth (mm) | Paper, calculated | NGSolve | Omphys | NGSolve, highest T | Omphys, highest T |
| --- | --- | --- | --- | --- | --- | --- |
| 20V excised | 0 x 0 | 0 x 0 | 11.1 x 24.8 | 11.1 x 24.8 | 64.98 | 64.98 |
| 25V excised | 5 x 6 | 4 x 5 | 19.3 x 30.4 | 19.3 x 30.4 | 96.72 | 96.72 |
| 30V excised | 10 x 22 | 10 x 21 | 26.6 x 36.4 | 26.7 x 36.5 | 141.84 | 141.84 |
