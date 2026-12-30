# Thermal stress: exact solutions, NGSolve and Omphys (open reference, ADR 0054)

Written by `reference_open/compare.py` from `exact.py`, `results_ngsolve.json` (ngsolve 6.2.2608, netgen-mesher 6.2.2608, netgen-occt 7.8.1, ngsolve-openblas 0.3.33, numpy 2.5.5) and
`results_omphys.json` (main of 2026-12-29, dee6c0d8 (dolfinx 0.11.0, WSL2)). Yardstick: the exact solution in the first
two cases, the finest run of NGSolve in the others. Every other column is that run minus the
yardstick, relative to it. NGSolve runs: `p` order, `l` levels of refinement at the ends of the
joint, `h` mesh size in mm. Omphys runs: P2 elements, `h` mesh size in mm (`edge`: at the border of
the pad, in the same mesh); `continuous` writes the stress with `stress_field: continuous`, the others with `discontinuous`. Temperatures in degC.

## Strip of two steels, against the exact solution

| Temperature (degC) | Yardstick | NGSolve p4_l3_h5 | NGSolve p8_l6_h2.5 | NGSolve p10_l8_h2.5 | Omphys h2 | Omphys h1 | Omphys h0.5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `T_bottom` | 120 | +2.4e-16 | -7.3e-15 | +3.6e-15 | +0.0e+00 | +0.0e+00 | -4.7e-16 |
| `T_carbon` | 204.77962 | +2.7e-08 | +1.1e-15 | -1.5e-15 | +5.1e-07 | -2.9e-08 | +1.8e-09 |
| `T_stainless` | 357.55229 | -1.4e-07 | -2.1e-15 | -3.5e-15 | +1.2e-06 | -2.4e-07 | +1.1e-08 |
| `T_top` | 400 | -2.8e-15 | -2.0e-15 | +9.0e-15 | -2.8e-16 | -2.8e-16 | -5.7e-16 |
| `T_away_bottom` | 120 | -9.5e-16 | +3.4e-15 | +8.5e-15 | +0.0e+00 | -4.7e-16 | -4.7e-16 |
| `T_away_carbon` | 204.77962 | +3.1e-08 | +4.2e-16 | -8.3e-16 | -4.4e-07 | +2.2e-07 | +2.2e-08 |
| `T_away_stainless` | 357.55229 | -8.7e-08 | -2.5e-15 | -1.9e-15 | +1.2e-06 | +1.3e-06 | +1.6e-07 |
| `T_away_top` | 400 | -1.3e-15 | +1.3e-15 | -9.7e-15 | -2.8e-16 | -2.8e-16 | -2.8e-16 |

| Displacement (m) | Yardstick | NGSolve p4_l3_h5 | NGSolve p8_l6_h2.5 | NGSolve p10_l8_h2.5 | Omphys h2 | Omphys h1 | Omphys h0.5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `uy_carbon` | 9.0372384e-06 | -5.9e-07 | -1.9e-16 | -1.9e-16 | -2.4e-05 | -5.1e-06 | -4.0e-07 |
| `uy_stainless` | 2.5414191e-05 | -9.1e-08 | -2.6e-14 | -8.8e-15 | -1.5e-05 | -9.0e-07 | -1.9e-07 |
| `uy_top` | 3.1940306e-05 | -1.3e-07 | +3.0e-15 | +3.0e-15 | +6.3e-07 | +6.5e-07 | +9.2e-08 |
| `ux_away_bottom` | 8.8407363e-06 | -5.3e-08 | +1.7e-15 | +2.1e-14 | -2.4e-05 | -6.4e-07 | -5.0e-08 |
| `uy_away_bottom` | -0.00010994314 | -1.9e-08 | -5.7e-15 | -1.7e-15 | -4.2e-06 | -1.9e-07 | -1.8e-08 |
| `ux_away_carbon` | 6.3812308e-05 | +3.4e-10 | -6.4e-16 | +0.0e+00 | -9.7e-08 | +4.1e-08 | -5.1e-10 |
| `uy_away_carbon` | -0.0001009059 | -3.0e-08 | +6.7e-15 | +1.1e-14 | -8.5e-06 | -8.3e-08 | -1.4e-08 |
| `ux_away_stainless` | 0.00010778957 | +7.7e-10 | -2.5e-16 | -1.0e-15 | +1.6e-06 | +3.9e-08 | +3.3e-09 |
| `uy_away_stainless` | -8.4528953e-05 | -4.6e-08 | +1.1e-14 | +5.5e-15 | -9.3e-06 | -1.1e-06 | -1.3e-07 |
| `ux_away_top` | 0.00011878388 | -3.9e-09 | -1.1e-16 | -1.5e-15 | +9.7e-07 | +4.8e-08 | +3.7e-09 |
| `uy_away_top` | -7.8002837e-05 | -4.0e-08 | +4.3e-15 | +4.3e-15 | -2.6e-06 | -3.8e-08 | +5.9e-09 |

| Von Mises stress (Pa) | Yardstick | NGSolve p4_l3_h5 | NGSolve p8_l6_h2.5 | NGSolve p10_l8_h2.5 | Omphys h2 | Omphys h1 | Omphys h0.5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `vm_bottom` | 1.6751362e+08 | -2.6e-06 | +2.4e-13 | +7.1e-14 | -8.8e-03 | -2.2e-03 | -1.3e-04 |
| `vm_carbon` | 1.5173578e+08 | +1.1e-07 | +2.0e-13 | +3.3e-14 | -2.9e-03 | +1.9e-03 | +4.3e-04 |
| `vm_stainless` | 91053793 | -1.2e-06 | +1.2e-13 | +4.0e-14 | -4.9e-03 | +2.9e-03 | +6.8e-04 |
| `vm_top` | 1.3327635e+08 | +5.6e-06 | +5.7e-13 | -2.8e-13 | +9.0e-03 | +2.6e-03 | +6.3e-04 |
| `vm_away_bottom` | 1.6751362e+08 | -2.2e-06 | +3.9e-14 | +1.3e-13 | -3.0e-03 | -7.6e-04 | -1.7e-04 |
| `vm_away_carbon` | 1.5173578e+08 | -1.4e-06 | +4.3e-14 | -5.5e-15 | -1.9e-03 | +7.0e-05 | +3.8e-05 |
| `vm_away_stainless` | 91053793 | -4.8e-06 | +2.4e-14 | -8.4e-14 | -3.4e-03 | -9.2e-06 | +5.3e-05 |
| `vm_away_top` | 1.3327635e+08 | +1.1e-05 | +2.3e-13 | -1.5e-13 | +5.7e-03 | +9.0e-04 | +6.1e-04 |

| Run | Elements | Unknowns |
| --- | --- | --- |
| NGSolve p4_l3_h5 | 86 | 2511 |
| NGSolve p8_l6_h2.5 | 414 | 42675 |
| NGSolve p10_l8_h2.5 | 420 | 68163 |
| Omphys h2 | 608 |  |
| Omphys h1 | 2438 |  |
| Omphys h0.5 | 9608 |  |

## Compound cylinder, against the exact solution

| Temperature (degC) | Yardstick | NGSolve p4_l3_h5 | NGSolve p8_l6_h2.5 | NGSolve p10_l8_h2.5 | Omphys h2 | Omphys h1 | Omphys h0.5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `T_bore` | 400 | +2.8e-16 | +5.7e-16 | -1.7e-15 | +2.8e-16 | +0.0e+00 | -2.8e-16 |
| `T_stainless` | 306.28961 | +5.3e-10 | +1.9e-16 | +1.3e-15 | -3.8e-06 | -1.5e-07 | +1.5e-09 |
| `T_carbon` | 166.92177 | +2.8e-10 | +1.7e-16 | +3.4e-16 | -1.7e-08 | -2.2e-08 | -3.2e-11 |
| `T_outside` | 120 | -2.4e-16 | -4.7e-16 | +1.3e-15 | -7.1e-16 | -7.1e-16 | -1.7e-15 |

| Displacement (m) | Yardstick | NGSolve p4_l3_h5 | NGSolve p8_l6_h2.5 | NGSolve p10_l8_h2.5 | Omphys h2 | Omphys h1 | Omphys h0.5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `ur_bore` | 0.00015826631 | +1.2e-08 | +7.4e-15 | +1.5e-15 | -2.0e-06 | -1.7e-06 | +2.6e-07 |
| `ur_stainless` | 0.00017579284 | -3.9e-09 | +1.4e-15 | +1.2e-15 | +1.3e-05 | +2.6e-07 | +2.8e-09 |
| `ur_carbon` | 0.0001939418 | +3.5e-10 | +7.0e-16 | +8.4e-16 | +2.1e-07 | +1.9e-08 | +1.1e-09 |
| `ur_outside` | 0.00019759638 | +7.8e-09 | +0.0e+00 | +4.1e-16 | +5.4e-07 | +1.6e-07 | -3.9e-08 |

| Von Mises stress (Pa) | Yardstick | NGSolve p4_l3_h5 | NGSolve p8_l6_h2.5 | NGSolve p10_l8_h2.5 | Omphys h2 | Omphys h1 | Omphys h0.5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `vm_bore` | 1.2527521e+09 | -6.5e-06 | -2.7e-13 | -1.1e-14 | -1.2e-03 | -8.5e-04 | -1.0e-04 |
| `vm_stainless` | 8.6161466e+08 | -2.6e-06 | -2.4e-12 | +2.6e-14 | +1.3e-03 | +5.1e-05 | -2.2e-05 |
| `vm_carbon` | 4.8724859e+08 | +4.7e-07 | +5.1e-15 | -2.3e-15 | -8.0e-04 | +2.6e-04 | -1.3e-06 |
| `vm_outside` | 4.9362495e+08 | +3.9e-06 | +6.5e-14 | -2.9e-15 | -3.8e-04 | -1.1e-04 | -2.9e-05 |

| Reaction of the support at the bottom (N) | Yardstick | NGSolve p4_l3_h5 | NGSolve p8_l6_h2.5 | NGSolve p10_l8_h2.5 | Omphys h2 | Omphys h1 | Omphys h0.5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `reaction_z` | 1525873.5 | +1.2e-12 | -1.1e-14 | -1.4e-14 | +2.4e-08 | +2.1e-09 | +1.6e-10 |

| Run | Elements | Unknowns |
| --- | --- | --- |
| NGSolve p4_l3_h5 | 4 | 135 |
| NGSolve p8_l6_h2.5 | 12 | 1299 |
| NGSolve p10_l8_h2.5 | 12 | 1983 |
| Omphys h2 | 46 |  |
| Omphys h1 | 134 |  |
| Omphys h0.5 | 490 |  |

## Joint of two steels in a hot pipe, against NGSolve

| Temperature (degC) | Yardstick | NGSolve p4_l3_h5 | NGSolve p8_l6_h2.5 | Omphys h2 | Omphys h1 | Omphys h0.5 | Omphys h0.5_continuous |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `T_carbon_far` | 306.71032 | -7.7e-09 | -9.6e-15 | -3.1e-07 | -3.0e-08 | +9.3e-10 | +9.3e-10 |
| `T_carbon_bore` | 306.64442 | -6.3e-09 | -5.1e-14 | -3.1e-07 | +1.5e-08 | +1.6e-09 | +1.6e-09 |
| `T_carbon_outside` | 268.15633 | +3.3e-07 | -9.2e-13 | -1.1e-07 | +1.4e-07 | -1.6e-08 | -1.6e-08 |
| `T_carbon_near` | 285.42707 | +2.0e-07 | -1.4e-12 | -1.7e-06 | +1.2e-06 | +1.0e-07 | +1.0e-07 |
| `T_stainless_near` | 283.91348 | -3.6e-07 | +1.1e-11 | -5.5e-06 | +3.0e-06 | +2.5e-07 | +2.5e-07 |
| `T_stainless_bore` | 322.45493 | +6.7e-07 | -1.3e-13 | -6.5e-07 | +2.7e-07 | -2.1e-08 | -2.1e-08 |
| `T_stainless_outside` | 245.39818 | -5.2e-09 | -1.2e-13 | +3.4e-07 | -2.2e-08 | -5.2e-10 | -5.2e-10 |
| `T_stainless_far` | 321.80909 | -7.5e-09 | +5.3e-16 | -3.3e-07 | -1.3e-08 | +1.2e-09 | +1.2e-09 |

| Displacement (m) | Yardstick | NGSolve p4_l3_h5 | NGSolve p8_l6_h2.5 | Omphys h2 | Omphys h1 | Omphys h0.5 | Omphys h0.5_continuous |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `ur_carbon_far` | 0.00014033026 | +3.7e-08 | +1.9e-13 | +2.3e-06 | +5.4e-08 | -1.4e-08 | -1.4e-08 |
| `uz_carbon_far` | 0.00014076216 | +9.9e-09 | +2.3e-13 | -2.1e-07 | +3.2e-08 | -4.0e-09 | -4.0e-09 |
| `ur_carbon_bore` | 0.00013982287 | +3.2e-08 | +1.8e-12 | +2.1e-06 | -2.5e-08 | -1.9e-08 | -1.9e-08 |
| `uz_carbon_bore` | 0.00021181829 | -7.6e-09 | +2.5e-13 | -4.4e-07 | +9.4e-08 | +1.4e-09 | +1.4e-09 |
| `ur_carbon_outside` | 0.00018755857 | +5.0e-07 | -2.1e-12 | +8.0e-07 | +5.6e-08 | -7.2e-10 | -7.2e-10 |
| `uz_carbon_outside` | 0.00031201221 | -1.7e-06 | +1.7e-12 | +2.1e-07 | +1.1e-07 | +1.3e-09 | +1.3e-09 |
| `ur_carbon_near` | 0.00017722575 | +2.1e-06 | -6.6e-12 | -7.9e-07 | -1.4e-06 | -1.2e-07 | -1.2e-07 |
| `uz_carbon_near` | 0.00033394211 | -9.9e-06 | -2.0e-12 | +4.4e-06 | +2.2e-08 | -9.6e-10 | -9.6e-10 |
| `ur_stainless_near` | 0.00018950241 | +1.2e-06 | -1.0e-11 | -1.4e-06 | -1.8e-06 | -1.4e-07 | -1.4e-07 |
| `uz_stainless_near` | 0.00037408455 | -9.0e-06 | +1.3e-12 | +1.9e-06 | +4.0e-07 | +2.9e-08 | +2.9e-08 |
| `ur_stainless_bore` | 0.00016835599 | +7.6e-07 | -2.5e-12 | +7.2e-06 | -1.2e-06 | -4.8e-08 | -4.8e-08 |
| `uz_stainless_bore` | 0.00040122715 | -1.9e-06 | -1.4e-12 | -2.9e-07 | +1.8e-07 | -3.1e-08 | -3.1e-08 |
| `ur_stainless_outside` | 0.00022224126 | -4.0e-08 | +1.6e-12 | -1.4e-06 | +4.3e-08 | +5.4e-09 | +5.4e-09 |
| `uz_stainless_outside` | 0.00044916047 | -6.8e-08 | -3.2e-12 | +4.5e-08 | -3.1e-08 | -5.1e-10 | -5.1e-10 |
| `ur_stainless_far` | 0.0001771429 | +8.5e-08 | +2.2e-13 | +4.2e-06 | +1.9e-07 | -2.0e-09 | -2.0e-09 |
| `uz_stainless_far` | 0.00062116428 | -2.3e-08 | -2.3e-12 | -3.0e-07 | +5.7e-09 | -3.3e-09 | -3.3e-09 |

| Von Mises stress (Pa) | Yardstick | NGSolve p4_l3_h5 | NGSolve p8_l6_h2.5 | Omphys h2 | Omphys h1 | Omphys h0.5 | Omphys h0.5_continuous |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `vm_carbon_far` | 71078085 | -7.1e-05 | -6.1e-12 | -3.1e-03 | -8.7e-04 | -2.2e-04 | -2.0e-04 |
| `vm_carbon_bore` | 64834089 | -8.1e-05 | -1.2e-11 | -3.0e-03 | -4.6e-04 | -2.4e-04 | -1.9e-04 |
| `vm_carbon_outside` | 83686098 | +3.0e-03 | +1.4e-11 | +7.3e-04 | +3.5e-05 | +6.3e-05 | +5.3e-05 |
| `vm_carbon_near` | 80764076 | -7.0e-04 | +8.8e-10 | -1.9e-03 | -4.8e-05 | +9.0e-06 | -2.4e-04 |
| `vm_stainless_near` | 64825403 | -3.0e-03 | -3.8e-08 | +3.7e-03 | +3.1e-03 | +1.0e-03 | +2.5e-04 |
| `vm_stainless_bore` | 2.3009741e+08 | -2.9e-04 | +1.0e-09 | -2.3e-03 | -1.4e-03 | -3.1e-04 | -2.5e-04 |
| `vm_stainless_outside` | 1.8616878e+08 | +1.1e-05 | +2.5e-11 | +1.1e-03 | +2.8e-04 | +4.8e-05 | +5.4e-05 |
| `vm_stainless_far` | 1.9360746e+08 | -3.5e-05 | -2.8e-12 | -2.8e-03 | -7.6e-04 | -1.6e-04 | -1.4e-04 |

| Mean hoop stress of each steel (Pa) | Yardstick | NGSolve p4_l3_h5 | NGSolve p8_l6_h2.5 | Omphys h2 | Omphys h1 | Omphys h0.5 | Omphys h0.5_continuous |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `hoop_carbon` | 12388793 | +8.9e-05 | +7.5e-09 | +4.1e-05 | +5.2e-06 | +8.7e-07 | +8.7e-07 |
| `hoop_stainless` | -3792737.5 | -2.9e-04 | -2.5e-08 | -1.2e-04 | -1.6e-05 | -2.8e-06 | -2.8e-06 |

| Run | Elements | Unknowns |
| --- | --- | --- |
| NGSolve p4_l3_h5 | 168 | 4899 |
| NGSolve p8_l6_h2.5 | 698 | 72771 |
| NGSolve p10_l8_h2.5 | 710 | 116703 |
| Omphys h2 | 1428 |  |
| Omphys h1 | 5536 |  |
| Omphys h0.5 | 21678 |  |
| Omphys h0.5_continuous | 21678 |  |

## Pad on a plate (3D), against NGSolve

| Temperature (degC) | Yardstick | NGSolve p3_l1_h6 | NGSolve p4_l2_h6 | Omphys h5 | Omphys h2.5 | Omphys h1.5 | Omphys h2.5_edge0.25 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `T_bottom_centre` | 200.03365 | +3.3e-06 | -2.9e-07 | -3.8e-06 | -1.6e-06 | -9.4e-07 | -3.2e-06 |
| `T_plate_centre` | 214.75651 | -1.7e-05 | -6.1e-07 | -1.1e-06 | -5.4e-06 | -2.9e-06 | +1.1e-06 |
| `T_plate_beside` | 180.42367 | +4.2e-05 | -2.3e-05 | +3.9e-04 | +1.0e-04 | +2.6e-05 | +3.1e-05 |
| `T_plate_top` | 173.37326 | +5.9e-06 | +2.0e-06 | +1.8e-04 | +7.6e-05 | +2.6e-05 | +8.1e-06 |
| `T_pad_middle` | 256.64286 | -4.1e-06 | -6.9e-07 | +3.7e-06 | -2.0e-05 | -1.5e-05 | -8.1e-06 |
| `T_pad_centre` | 259.30319 | -5.4e-06 | -2.8e-07 | -1.0e-05 | -1.0e-05 | -4.3e-06 | -1.4e-06 |
| `T_pad_top` | 289.33395 | -5.9e-06 | +2.8e-07 | -1.5e-05 | -1.9e-05 | -4.9e-06 | -1.2e-05 |
| `T_pad_side` | 255.37977 | +1.1e-04 | -7.4e-06 | -7.4e-04 | -1.5e-04 | -3.9e-05 | -2.7e-05 |

| Displacement (m) | Yardstick | NGSolve p3_l1_h6 | NGSolve p4_l2_h6 | Omphys h5 | Omphys h2.5 | Omphys h1.5 | Omphys h2.5_edge0.25 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `uz_plate_centre` | 1.6940117e-05 | -9.7e-04 | -1.1e-04 | -3.8e-03 | -1.7e-03 | -8.2e-04 | -4.3e-04 |
| `ux_plate_beside` | 5.0573293e-05 | +4.9e-04 | -5.7e-05 | +2.2e-03 | +8.9e-04 | +3.5e-04 | +1.9e-04 |
| `uy_plate_beside` | 1.8383248e-05 | +3.4e-04 | +1.8e-05 | +2.1e-03 | +8.5e-04 | +3.5e-04 | +2.9e-04 |
| `uz_plate_beside` | 9.3531942e-06 | -1.7e-05 | +3.2e-05 | -5.4e-03 | -1.7e-03 | -8.5e-04 | -6.3e-04 |
| `ux_plate_top` | 4.8579103e-05 | +1.4e-04 | +4.0e-06 | +1.4e-03 | +6.0e-04 | +2.6e-04 | +1.4e-04 |
| `uy_plate_top` | 4.8579143e-05 | +2.1e-04 | +1.5e-05 | +1.2e-03 | +5.7e-04 | +2.6e-04 | +1.2e-04 |
| `uz_plate_top` | 1.8963053e-05 | -2.7e-04 | -1.2e-05 | -8.4e-04 | -2.2e-04 | -1.4e-04 | -1.4e-04 |
| `ux_pad_middle` | 1.6349658e-05 | -4.2e-04 | -3.9e-05 | -2.3e-03 | -1.4e-03 | -8.0e-04 | -5.5e-04 |
| `uy_pad_middle` | 1.6349664e-05 | -6.6e-04 | -7.8e-05 | -2.8e-03 | -1.5e-03 | -8.1e-04 | -6.7e-04 |
| `uz_pad_middle` | 3.8624736e-05 | -4.6e-04 | -2.3e-05 | -1.2e-03 | -6.4e-04 | -1.9e-04 | -8.7e-05 |
| `uz_pad_centre` | 3.938856e-05 | -4.6e-04 | -3.9e-05 | -2.2e-03 | -9.9e-04 | -4.3e-04 | -3.3e-04 |
| `uz_pad_top` | 5.2499058e-05 | -4.1e-04 | -1.1e-05 | -1.7e-03 | -5.9e-04 | -2.3e-04 | -2.7e-04 |
| `ux_pad_side` | 5.4382187e-05 | -6.3e-04 | -1.2e-04 | -5.8e-03 | -1.8e-03 | -8.3e-04 | -6.0e-04 |
| `uy_pad_side` | 1.6414041e-05 | -9.7e-04 | -7.4e-05 | -4.6e-03 | -2.1e-03 | -9.5e-04 | -4.5e-04 |
| `uz_pad_side` | 2.9503176e-05 | +1.8e-03 | +2.7e-04 | +9.1e-03 | +3.4e-03 | +1.5e-03 | +1.5e-03 |

| Von Mises stress (Pa) | Yardstick | NGSolve p3_l1_h6 | NGSolve p4_l2_h6 | Omphys h5 | Omphys h2.5 | Omphys h1.5 | Omphys h2.5_edge0.25 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `vm_bottom_centre` | 58392582 | -7.1e-03 | -2.3e-03 | +4.9e-02 | +4.8e-03 | -1.9e-04 | +6.0e-03 |
| `vm_plate_centre` | 35299807 | -8.0e-03 | +8.1e-03 | -1.7e-01 | -7.0e-02 | -1.7e-02 | -6.0e-02 |
| `vm_plate_beside` | 56983938 | +1.1e-02 | -5.3e-03 | +6.0e-02 | +1.4e-02 | +6.6e-03 | +6.1e-04 |
| `vm_plate_top` | 42053797 | -6.9e-03 | -5.6e-03 | +1.8e-02 | +2.3e-03 | +2.1e-03 | -5.4e-03 |
| `vm_pad_middle` | 2.0881754e+08 | +5.3e-03 | -2.1e-03 | +2.0e-02 | -7.8e-03 | +4.4e-03 | -1.4e-02 |
| `vm_pad_centre` | 2.1976525e+08 | +1.1e-02 | -1.5e-05 | +3.4e-02 | -5.2e-03 | -5.0e-04 | -9.3e-03 |
| `vm_pad_top` | 3.0015666e+08 | -9.7e-03 | +7.9e-04 | -4.5e-02 | -1.7e-02 | -2.9e-03 | -2.2e-02 |
| `vm_pad_side` | 1.4416323e+08 | +1.7e-02 | +1.7e-03 | -4.1e-02 | -3.1e-04 | -4.1e-04 | -2.5e-03 |

| Run | Elements | Unknowns |
| --- | --- | --- |
| NGSolve p3_l1_h6 | 355 | 12888 |
| NGSolve p4_l2_h6 | 444 | 45500 |
| NGSolve p5_l2_h6 | 444 | 86424 |
| Omphys h5 | 1292 |  |
| Omphys h2.5 | 4901 |  |
| Omphys h1.5 | 18536 |  |
| Omphys h2.5_edge0.25 | 13735 |  |
