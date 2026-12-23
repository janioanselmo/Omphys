# Finite plate with a circular hole

- **Reference:** NGSolve 6.2.2608 with Netgen 6.2.2608, both open source (LGPL-2.1-only);
  citation below. Everything in this case is public.
- **Question:** do the reaction, displacements and stresses of `solid_mechanics_plane_stress` and
  `solid_mechanics` (plane strain) agree with an independent code on a stress concentration in a
  finite plate?

## Problem

A plate of 100 x 60 mm with a central hole of 10 mm radius, stretched along x by moving its two
ends apart by 0.04 mm. By symmetry a quarter is solved: 50 x 30 mm, the hole centred at the
origin.

| Edge | Condition |
| --- | --- |
| x = 0 (`symmetry_x`) | u_x = 0 |
| y = 0 (`symmetry_y`) | u_y = 0 |
| x = 50 mm (`pulled`) | u_x = 0.02 mm, free to slide along y |
| hole, y = 30 mm | free |

E = 70 GPa, nu = 0.33. The solution has no singular point, so the reference converges to
round-off. The load is a displacement, so the reaction is a result and not an input.

## Settings in each code

| | NGSolve | Omphys |
| --- | --- | --- |
| Elements | order 3 to 10, curved to the same order | P2, straight cells (`geometric_order: 1`) |
| Mesh | Netgen, 5 and 2.5 mm; 117 and 494 elements | Gmsh from the shapes of `model.yaml`, 1, 0.5, 0.25 mm; 3354, 13316, 52809 triangles |
| Solver | sparse Cholesky | the default direct solver |
| Von Mises stress | from the gradient at the point | projected onto continuous P2 |

## Open reference: NGSolve (ADR 0054)

**NGSolve** 6.2.2608: J. Schöberl, "C++11 Implementation of Finite Elements in NGSolve",
ASC Report 30/2014, Institute for Analysis and Scientific Computing, Vienna University of
Technology, 2014 (no DOI). Its mesher **Netgen**: J. Schöberl, "NETGEN An advancing front
2D/3D-mesh generator based on abstract rules", *Computing and Visualization in Science* 1,
41–52, 1997, [DOI 10.1007/s007910050004](https://doi.org/10.1007/s007910050004).

Measured 2026-12-23. Yardstick: NGSolve order 10 (50 022 unknowns); its mesh error is estimated
by the order 8 run. Plane stress, relative differences (displacements: relative to the
prescribed 0.02 mm); plane strain is alike, see
[`reference_open/comparison_open.md`](reference_open/comparison_open.md):

| Quantity | Yardstick | NGSolve order 8 | Omphys 1 mm | Omphys 0.5 mm | Omphys 0.25 mm |
| --- | --- | --- | --- | --- | --- |
| Reaction at `pulled` | 712 021.0 N/m | 2e-14 | +2.8e-4 | +7.0e-5 | +1.8e-5 |
| Displacements, eight components, largest | | 3e-10 | 3.6e-4 | 8.8e-5 | 2.3e-5 |
| Von Mises, four points away from the hole, largest | | 1.1e-8 | 3.2e-3 | 1.9e-4 | 1.6e-4 |
| Von Mises at the top of the hole (the maximum) | 82.634 MPa | −1.9e-7 | −7.4e-3 | −2.0e-3 | −5.1e-4 |
| Von Mises at the side of the hole | 30.829 MPa | −4.3e-7 | −1.5e-2 | −4.2e-3 | −2.0e-3 |

**Where the difference comes from.** Omphys's cells are straight, so its hole is a polygon of
16, 32 and 63 chords per quarter (counted in the meshes). NGSolve was also run on the same
polygons; against them:

| Quantity, plane stress | 1 mm, 16 chords | 0.5 mm, 32 chords | 0.25 mm, 63 chords |
| --- | --- | --- | --- |
| Reaction | +8.2e-6 | +8.9e-7 | +1.1e-7 |
| Displacements away from the hole, largest | 9.8e-6 | 1.0e-6 | 1.3e-7 |
| Von Mises away from the hole, largest | 2.2e-3 | 2.3e-4 | 9.8e-5 |

- **No discrepancy:** on the same geometry the two codes agree to 1.1e-7 in the reaction.
  Over 99 % of the reaction's difference from the circle at 0.25 mm is the straight cells, an error of
  order h² that P2 does not remove.
- On the hole itself the points are corners of the polygon, where the polygon's stress is
  singular; the projected stress still tends to the circle's, but slowly (0.05 % at the maximum
  and 0.2 % at the side, 0.25 mm), and those points are not in the weekly check.
- Check of the reference: with these conditions the ratio of the two reactions must be
  E'/E = 1/(1 − nu²) = 1.1222085; NGSolve gives 1.1222085.

## Regenerate

```bash
# NGSolve and the tables (any machine with uv; under a minute)
uv run --only-group reference-ngsolve python \
    benchmarks/validation/plate_hole_reference/reference_open/solve_ngsolve.py
# Omphys, in the FEM environment; then the tables, with plain Python
bash benchmarks/validation/plate_hole_reference/run_variants.sh
uv run --only-group reference-ngsolve python \
    benchmarks/validation/plate_hole_reference/reference_open/compare.py --from-runs
```

The weekly workflow `open-reference.yml` solves the NGSolve side again and checks it against
both committed result files (`open_reference_check.py --tool ngsolve`).
