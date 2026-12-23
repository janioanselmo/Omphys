# Plate with a hole: Omphys and NGSolve (open reference, ADR 0054)

Written by `reference_open/compare.py` from `results_ngsolve.json` (ngsolve 6.2.2608, netgen-mesher 6.2.2608, netgen-occt 7.8.1, ngsolve-openblas 0.3.33, numpy 2.5.5) and
`results_omphys.json` (main of 2026-12-23 (dolfinx 0.11.0, WSL2)). Yardstick: **NGSolve order
10**, curved elements, 2.5 mm mesh. Every other
column is that run minus the yardstick, relative to the yardstick (displacements: relative to
the prescribed 0.02 mm). The NGSolve columns show the reference's own mesh error;
"extrapolated" is Aitken's limit of the three Omphys meshes (blank: not geometric).

## Runs

| Run (each mode) | Elements | Unknowns |
| --- | --- | --- |
| NGSolve p3, 5 mm, circle | 117 | 1148 |
| NGSolve p5, 5 mm, circle | 117 | 3082 |
| NGSolve p7, 5 mm, circle | 117 | 5952 |
| NGSolve p8, 2.5 mm, circle | 494 | 32114 |
| NGSolve p10, 2.5 mm, circle | 494 | 50022 |
| NGSolve p6, 2.5 mm, 16 chords | 582 | 21398 |
| NGSolve p6, 2.5 mm, 32 chords | 652 | 24026 |
| NGSolve p6, 2.5 mm, 63 chords | 892 | 32870 |
| Omphys P2, 1 mm | 3354 |  |
| Omphys P2, 0.5 mm | 13316 |  |
| Omphys P2, 0.25 mm | 52809 |  |

## Plane stress, against the circular hole

| Reaction (N/m) | Yardstick | NGSolve p3, 5 mm | NGSolve p5, 5 mm | NGSolve p7, 5 mm | NGSolve p8, 2.5 mm | Omphys P2, 1 mm | Omphys P2, 0.5 mm | Omphys P2, 0.25 mm | Omphys, extrapolated |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `reaction_x` | 712021 | +1.3e-05 | +2.2e-07 | -1.4e-09 | -1.9e-14 | +2.8e-04 | +7.0e-05 | +1.8e-05 | +1.1e-06 |

| Displacement, difference over 0.02 mm (m) | Yardstick | NGSolve p3, 5 mm | NGSolve p5, 5 mm | NGSolve p7, 5 mm | NGSolve p8, 2.5 mm | Omphys P2, 1 mm | Omphys P2, 0.5 mm | Omphys P2, 0.25 mm | Omphys, extrapolated |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `u_hole_top_y` | -4.7776546e-06 | +7.1e-07 | +3.7e-05 | +4.5e-07 | -2.6e-10 | +4.2e-05 | +1.7e-05 | +5.4e-06 | -3.8e-06 |
| `u_hole_side_x` | 1.1588302e-05 | +3.4e-05 | -2.9e-05 | -2.4e-07 | +3.0e-10 | -3.3e-04 | -8.6e-05 | -2.2e-05 | -2.1e-07 |
| `u_ligament_y` | -5.8777725e-06 | +5.7e-05 | +4.5e-07 | -1.7e-09 | -1.2e-14 | +2.6e-04 | +6.3e-05 | +1.6e-05 | +1.1e-06 |
| `u_near_hole_x` | 7.2499323e-06 | -3.2e-04 | +6.9e-07 | -5.5e-08 | +1.5e-12 | -3.6e-04 | -8.8e-05 | -2.3e-05 | -2.3e-06 |
| `u_near_hole_y` | -2.4519319e-06 | +2.8e-04 | -2.3e-06 | +7.6e-08 | -2.9e-11 | +1.9e-04 | +4.6e-05 | +1.2e-05 | +2.0e-06 |
| `u_middle_x` | 1.1603002e-05 | -8.5e-06 | -7.2e-08 | +7.0e-10 | +1.3e-14 | -1.3e-04 | -3.1e-05 | -8.1e-06 | -6.2e-07 |
| `u_middle_y` | -1.2903026e-06 | +2.6e-06 | -9.8e-09 | +2.1e-10 | -1.0e-15 | -3.9e-05 | -9.7e-06 | -2.5e-06 | -1.9e-07 |
| `u_free_corner_y` | -2.7759202e-06 | -5.8e-06 | -7.2e-08 | +4.3e-10 | +8.2e-15 | -8.9e-05 | -2.2e-05 | -5.7e-06 | -3.6e-07 |

| Von Mises stress, away from the hole (Pa) | Yardstick | NGSolve p3, 5 mm | NGSolve p5, 5 mm | NGSolve p7, 5 mm | NGSolve p8, 2.5 mm | Omphys P2, 1 mm | Omphys P2, 0.5 mm | Omphys P2, 0.25 mm | Omphys, extrapolated |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `vm_ligament` | 29149880 | -3.5e-04 | -2.0e-05 | -4.7e-08 | +1.1e-11 | -7.2e-04 | -1.9e-04 | -4.3e-05 | +9.2e-06 |
| `vm_near_hole` | 31548002 | +1.2e-04 | -6.9e-04 | -1.6e-06 | +1.1e-08 | +3.2e-03 | +5.2e-06 | +1.6e-04 |  |
| `vm_middle` | 25887058 | +4.5e-05 | +6.0e-08 | +7.5e-09 | -9.5e-13 | +2.0e-04 | +6.5e-05 | +6.2e-06 | -3.9e-05 |
| `vm_free_corner` | 26845540 | -1.4e-04 | +6.8e-08 | -5.1e-10 | -4.3e-12 | +1.5e-04 | +3.9e-05 | +9.8e-06 | -2.2e-07 |

| Von Mises stress, on the hole (Pa) | Yardstick | NGSolve p3, 5 mm | NGSolve p5, 5 mm | NGSolve p7, 5 mm | NGSolve p8, 2.5 mm | Omphys P2, 1 mm | Omphys P2, 0.5 mm | Omphys P2, 0.25 mm | Omphys, extrapolated |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `vm_hole_top` | 82634287 | +2.5e-02 | -4.8e-04 | -4.5e-05 | -1.9e-07 | -7.4e-03 | -2.0e-03 | -5.1e-04 | +7.5e-05 |
| `vm_hole_side` | 30828926 | +3.6e-02 | -6.3e-04 | -1.0e-04 | -4.3e-07 | -1.5e-02 | -4.2e-03 | -2.0e-03 | -1.4e-03 |

## Plane stress, against the same polygon

Omphys on each mesh minus NGSolve (order 6) on a hole with the same number of chords:
what is left once the straight cells are taken out. The points on the hole are left
out: they are corners of the polygon, where its stress is singular.

| Quantity | 1 mm, 16 chords | 0.5 mm, 32 chords | 0.25 mm, 63 chords |
| --- | --- | --- | --- |
| `reaction_x` | +8.2e-06 | +8.9e-07 | +1.1e-07 |
| `u_hole_top_y` | +1.4e-04 | +3.9e-05 | +1.2e-05 |
| `u_hole_side_x` | -5.0e-05 | -1.4e-05 | -4.0e-06 |
| `u_ligament_y` | +9.8e-06 | +1.0e-06 | +1.3e-07 |
| `u_near_hole_x` | -6.4e-06 | +6.9e-07 | +1.4e-08 |
| `u_near_hole_y` | +5.4e-06 | -9.7e-07 | +8.1e-08 |
| `u_middle_x` | -4.3e-06 | -3.6e-07 | -5.7e-08 |
| `u_middle_y` | -1.1e-06 | -9.6e-08 | -2.3e-08 |
| `u_free_corner_y` | -3.0e-06 | -3.2e-07 | -3.9e-08 |
| `vm_ligament` | -4.9e-04 | -1.3e-04 | -2.8e-05 |
| `vm_near_hole` | +2.2e-03 | -2.3e-04 | +9.8e-05 |
| `vm_middle` | +7.8e-05 | +3.4e-05 | -1.8e-06 |
| `vm_free_corner` | +9.5e-05 | +2.4e-05 | +6.1e-06 |

## Plane strain, against the circular hole

| Reaction (N/m) | Yardstick | NGSolve p3, 5 mm | NGSolve p5, 5 mm | NGSolve p7, 5 mm | NGSolve p8, 2.5 mm | Omphys P2, 1 mm | Omphys P2, 0.5 mm | Omphys P2, 0.25 mm | Omphys, extrapolated |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `reaction_x` | 799036.03 | +1.8e-05 | +2.3e-07 | -1.4e-09 | -5.4e-15 | +2.8e-04 | +7.0e-05 | +1.8e-05 | +1.1e-06 |

| Displacement, difference over 0.02 mm (m) | Yardstick | NGSolve p3, 5 mm | NGSolve p5, 5 mm | NGSolve p7, 5 mm | NGSolve p8, 2.5 mm | Omphys P2, 1 mm | Omphys P2, 0.5 mm | Omphys P2, 0.25 mm | Omphys, extrapolated |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `u_hole_top_y` | -4.7776546e-06 | +9.2e-05 | +4.7e-05 | +4.9e-07 | -4.2e-10 | -5.2e-05 | -5.1e-06 | +8.8e-08 | +7.4e-07 |
| `u_hole_side_x` | 1.1588302e-05 | -1.4e-05 | -3.7e-05 | -2.3e-07 | +4.4e-10 | -2.9e-04 | -7.7e-05 | -2.0e-05 | +3.2e-07 |
| `u_ligament_y` | -6.9198676e-06 | +6.6e-05 | +5.0e-07 | -1.9e-09 | -6.7e-15 | +2.3e-04 | +5.8e-05 | +1.5e-05 | +1.1e-06 |
| `u_near_hole_x` | 7.1997203e-06 | -3.4e-04 | +1.2e-06 | -6.0e-08 | -5.6e-12 | -3.6e-04 | -8.9e-05 | -2.3e-05 | -2.2e-06 |
| `u_near_hole_y` | -2.5881487e-06 | +3.1e-04 | -3.1e-06 | +8.5e-08 | -2.6e-11 | +1.7e-04 | +3.9e-05 | +1.1e-05 | +2.1e-06 |
| `u_middle_x` | 1.1647719e-05 | -1.1e-05 | -7.5e-08 | +7.2e-10 | +1.6e-14 | -1.3e-04 | -3.2e-05 | -8.3e-06 | -6.5e-07 |
| `u_middle_y` | -1.9613882e-06 | +5.4e-07 | -2.8e-08 | +3.2e-10 | +1.4e-15 | -6.2e-05 | -1.5e-05 | -4.0e-06 | -2.9e-07 |
| `u_free_corner_y` | -4.4292056e-06 | -9.0e-06 | -9.5e-08 | +5.4e-10 | +1.7e-14 | -1.1e-04 | -2.8e-05 | -7.2e-06 | -4.7e-07 |

| Von Mises stress, away from the hole (Pa) | Yardstick | NGSolve p3, 5 mm | NGSolve p5, 5 mm | NGSolve p7, 5 mm | NGSolve p8, 2.5 mm | Omphys P2, 1 mm | Omphys P2, 0.5 mm | Omphys P2, 0.25 mm | Omphys, extrapolated |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `vm_ligament` | 26632095 | +7.4e-04 | -2.9e-05 | -3.0e-07 | -4.9e-12 | -8.7e-04 | -2.4e-04 | -5.1e-05 | +3.1e-05 |
| `vm_near_hole` | 33084431 | -1.2e-03 | -8.2e-04 | -3.3e-06 | +1.7e-08 | +3.9e-03 | +3.0e-05 | +1.7e-04 |  |
| `vm_middle` | 26244520 | -4.9e-05 | +3.7e-07 | +1.0e-08 | -9.9e-13 | +1.4e-04 | +6.0e-05 | +3.4e-06 | -1.1e-04 |
| `vm_free_corner` | 26588054 | -1.4e-04 | +8.0e-08 | -5.5e-10 | -4.8e-12 | +1.7e-04 | +4.5e-05 | +1.1e-05 | -9.0e-07 |

| Von Mises stress, on the hole (Pa) | Yardstick | NGSolve p3, 5 mm | NGSolve p5, 5 mm | NGSolve p7, 5 mm | NGSolve p8, 2.5 mm | Omphys P2, 1 mm | Omphys P2, 0.5 mm | Omphys P2, 0.25 mm | Omphys, extrapolated |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `vm_hole_top` | 81841710 | +3.6e-02 | +2.6e-05 | -1.0e-04 | -2.1e-07 | -9.0e-03 | -2.5e-03 | -5.9e-04 | +1.5e-04 |
| `vm_hole_side` | 30533234 | +4.6e-02 | +5.0e-04 | -2.4e-04 | -4.7e-07 | -1.8e-02 | -5.1e-03 | -2.5e-03 | -1.9e-03 |

## Plane strain, against the same polygon

Omphys on each mesh minus NGSolve (order 6) on a hole with the same number of chords:
what is left once the straight cells are taken out. The points on the hole are left
out: they are corners of the polygon, where its stress is singular.

| Quantity | 1 mm, 16 chords | 0.5 mm, 32 chords | 0.25 mm, 63 chords |
| --- | --- | --- | --- |
| `reaction_x` | +8.7e-06 | +9.4e-07 | +1.1e-07 |
| `u_hole_top_y` | +4.4e-05 | +1.8e-05 | +6.5e-06 |
| `u_hole_side_x` | -1.2e-05 | -5.4e-06 | -1.8e-06 |
| `u_ligament_y` | +1.0e-05 | +1.0e-06 | +1.3e-07 |
| `u_near_hole_x` | -5.1e-06 | +7.4e-07 | +3.2e-08 |
| `u_near_hole_y` | +5.6e-06 | -1.1e-06 | +8.4e-08 |
| `u_middle_x` | -4.7e-06 | -3.9e-07 | -6.0e-08 |
| `u_middle_y` | -1.9e-06 | -1.8e-07 | -3.4e-08 |
| `u_free_corner_y` | -4.0e-06 | -4.2e-07 | -5.0e-08 |
| `vm_ligament` | -7.2e-04 | -2.0e-04 | -4.0e-05 |
| `vm_near_hole` | +2.9e-03 | -2.3e-04 | +9.9e-05 |
| `vm_middle` | +6.4e-05 | +3.9e-05 | -1.8e-06 |
| `vm_free_corner` | +1.2e-04 | +3.0e-05 | +7.2e-06 |
