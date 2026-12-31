# Solids that buckle, stretch and move

- **Reference:** exact answers where there is one, published values, and NGSolve 6.2.2608 with
  Netgen 6.2.2608, both open source (LGPL-2.1-only); citation below. Everything here is public.
- **Question:** do linear buckling, large strains (compressible, and nearly incompressible in
  displacement and pressure), natural frequencies and motion in time of `solid_mechanics` agree with
  an independent code?

## Problem

Sixteen models, in [`models/`](models/). The data are written once, in [`solids.py`](solids.py): NGSolve
and the exact answers import them, and the models are written from them (a test checks that).

| Model | What it is | Compared with |
| --- | --- | --- |
| `ring` | A long pipe, radius 100 mm and wall 4 mm, pressed from outside: linear buckling (plane strain) | published, NGSolve |
| `ring_fluid` | The same pipe, the pressure follows the wall | published, NGSolve |
| `shell_fluid` | A short pipe of the same wall, 200 mm long, whose ends stay round; the pressure follows the wall (3D) | published, NGSolve |
| `beam` | A steel strip clamped at one end, 200 x 20 x 2 mm, loaded at the other along its height: it buckles sideways and turns (3D) | published, NGSolve |
| `plate` | A square steel plate, 100 x 100 x 2 mm, with a hole of 40 mm, pressed: load factors, natural frequencies without the load and under it (3D) | NGSolve |
| `tube` | A rubber tube, 10 to 20 mm, blown up by a pressure that follows it: the bore grows by 88 %. Incompressible | exact |
| `cylinder` | The same of a compressible material | exact |
| `cook`, `cook_rubber` | Cook's membrane: a clamped panel sheared at its end, plane strain; Poisson's ratio 0.3 and 0.4999 | NGSolve |
| `bar`, `bar_rubber` | A square bar, 10 x 10 x 40 mm, between rigid plates, one of which turns by 90 degrees and moves away by 10 mm (3D); 0.3 and 0.4999 | NGSolve |
| `membrane` | Tapered membrane, natural frequencies: test FV32 of NAFEMS | published, NGSolve |
| `pulse` | A thick steel cylinder with one push of pressure inside, 20 µs: waves in the wall | exact |
| `knock` | The tapered membrane struck at its end, with Rayleigh damping | NGSolve |
| `swing`, `swing_rubber` | A rubber beam, 100 x 10 mm, struck at its end: the end moves by up to 70 mm; 0.3 and 0.4999 | NGSolve |

Large strains use `neo_hookean` or, for rubber, `incompressible_neo_hookean` with
`formulation: mixed`.

## Settings in each code

| | NGSolve | Omphys |
| --- | --- | --- |
| Elements | order 3 to 8 | degree 2; pressure of degree 1 |
| Mesh | Netgen, or bricks in the two 3D bars; smaller at each of 1 to 6 levels towards the corners | Gmsh, smaller at the corners that are held |
| Equations | an energy, differentiated by the program | the weak forms of the module |
| Nearly incompressible | a pressure that jumps between cells, eliminated cell by cell | a continuous pressure |
| Eigenvalues | block Krylov spaces, written for this case | SLEPc |
| Time | implicit Runge–Kutta of order 4 | generalized-α, order 2, `spectral_radius` 0.8 |

## Where nothing is compared

At the corners of a held end the stress has no limit, so no peak is compared, and the points are away
from them. In Cook's membrane the clamped corner of a compressed side is worse: with cells much
smaller than those used here, the solution of NGSolve no longer settles at the full load.
The differences are relative to the largest component at the point over the instants, because a
component may cross zero.

## Open reference: NGSolve (ADR 0054)

**NGSolve** 6.2.2608: J. Schöberl, "C++11 Implementation of Finite Elements in NGSolve",
ASC Report 30/2014, Institute for Analysis and Scientific Computing, Vienna University of
Technology, 2014 (no DOI). Its mesher **Netgen**: J. Schöberl, "NETGEN An advancing front
2D/3D-mesh generator based on abstract rules", *Computing and Visualization in Science* 1,
41–52, 1997, [DOI 10.1007/s007910050004](https://doi.org/10.1007/s007910050004).

Measured 2026-12-30: the largest relative difference of each kind. Every value is in
[`reference_open/comparison_open.md`](reference_open/comparison_open.md). "Its own" is the
difference between the two runs of NGSolve, or from the exact answer where there is one.

Buckling and frequencies (load factors; frequencies; frequencies under the load):

| Model | NGSolve, its own | Omphys, coarse to fine |
| --- | --- | --- |
| `ring`, cells of 4, 2, 1 mm | 1.5e-6 | 8.0e-4, 4.0e-5, 1.9e-6 |
| `ring_fluid`, the same | 1.5e-6 | 8.0e-4, 4.0e-5, 1.9e-6 |
| `shell_fluid`, 20, 10, 7 mm | 4.8e-5 | 9.0e-2, 6.5e-3, 2.5e-3 |
| `beam`, 8, 4, 2 mm, and 2 mm with 0.5 mm at the clamp | 1.8e-4 | 2.9e-2, 1.2e-2, 5.2e-3, 2.7e-3 |
| `plate`, 8, 4, 2, 1.4 mm: factors | 2.2e-3 | 1.1e-1, 1.9e-2, 5.1e-3, 3.8e-3 |
| the same: frequencies | 7.4e-4 | 3.0e-2, 6.5e-3, 2.2e-3, 1.3e-3 |
| the same: under the load | 2.7e-4 | 3.3e-2, 7.1e-3, 2.3e-3, 1.3e-3 |
| `membrane`, 1000, 500, 250 mm | 3.6e-5 | 3.5e-3, 2.4e-4, 1.9e-5 |

Large strains:

| Model | Quantity | NGSolve, its own | Omphys, coarse to fine |
| --- | --- | --- | --- |
| `tube`, 2, 1, 0.5 mm (exact) | displacement | 1.9e-10 | 1.2e-5, 2.4e-6, 4.5e-7 |
| | hoop stress | 9.0e-8 | 3.0e-3, 1.6e-3, 3.3e-4 |
| | pressure | 2.7e-7 | 5.8e-3, 2.9e-3, 7.1e-4 |
| | force on the ends | 4e-15 | 3.3e-5, 1.0e-5, 1.3e-6 |
| `cylinder`, 2, 1, 0.5 mm (exact) | displacement | 4e-11 | 1.4e-5, 2.4e-6, 4.4e-7 |
| | hoop stress | 1.9e-9 | 1.0e-3, 2.5e-4, 6.8e-5 |
| | force on the ends | 1e-15 | 6.3e-5, 1.3e-5, 1.6e-6 |
| `cook`, 4, 2, 1 mm | displacement | 3.1e-4 | 1.3e-3, 2.7e-4, 5.8e-5 |
| | stress components | 7.4e-5 | 9.3e-3, 9.7e-4, 4.2e-4 |
| `cook_rubber`, 4, 2, 1 mm | displacement | 7.6e-4 | 2.8e-3, 6.0e-4, 6.8e-5 |
| | stress components | 3.1e-4 | 5.4e-3, 5.0e-4, 3.4e-4 |
| `bar`, 5, 2.5, 1.5 mm | displacement | 6.6e-5 | 1.2e-3, 9.4e-4, 4.4e-4 |
| | stress components | 4.6e-3 | 1.1e-1, 4.6e-2, 3.0e-2 |
| | force | 2.6e-5 | 8.0e-4, 7.7e-4, 3.5e-4 |
| `bar_rubber`, 5, 2.5, 1.5 mm | displacement | 2.9e-3 | 8.4e-3, 2.8e-3, 1.4e-3 |
| | stress components | 3.3e-2 | 8.4e-2, 3.6e-2, 2.1e-2 |
| | force | 3.7e-4 | 4.0e-3, 2.3e-3, 1.1e-3 |

Motion (`dt`, `dt2`: a half and a quarter of the step on the same mesh):

| Model | Quantity | NGSolve, its own | Omphys, coarse to fine |
| --- | --- | --- | --- |
| `pulse`, 4, 2, 1 mm, 1 mm `dt` (exact) | displacement | 7.3e-6 | 7.6e-2, 1.6e-2, 4.2e-3, 1.1e-3 |
| `knock`, 1000, 500 mm, `dt`, `dt2` | displacement | 1.2e-3 | 2.5e-1, 6.7e-2, 1.4e-2, 3.2e-3 |
| `swing`, 5, 2.5 mm, `dt`, `dt2` | displacement | 2.1e-3 | 1.3e-1, 4.6e-2, 1.0e-2, 2.3e-3 |
| | kinetic energy | 7.0e-3 | 5.9e-2, 1.5e-2, 3.7e-3, 1.7e-3 |
| | strain energy | 4.2e-3 | 7.7e-2, 2.1e-2, 6.7e-3, 2.4e-3 |
| `swing_rubber`, the same | displacement | 3.3e-3 | 4.3e-2, 1.3e-2, 4.3e-3, 1.4e-3 |
| | kinetic energy | 2.3e-3 | 5.7e-2, 1.5e-2, 2.9e-3, 6.7e-4 |
| | strain energy | 7.1e-3 | 7.5e-2, 2.1e-2, 5.5e-3, 1.7e-3 |

- **No discrepancy:** every difference falls as the mesh, or the time step, of Omphys is refined, and
  no parameter was adjusted.
- **In motion the time step is the larger error**, and falls by about four when the step is halved.
- **In thin 3D parts the difference falls slowly.** Omphys is above NGSolve at every mesh. In the strip, smaller
  cells at the clamped end alone halve it.
- **In the twisted bars the largest stress difference is on an edge**, at one point (`edge`). At the other four it is at
  most 0.34 % (`bar`) and 0.25 % (`bar_rubber`) on the finest mesh. NGSolve's own 3.3 % in `bar_rubber` is its
  coarser run, at the axis; there its finer run and Omphys differ by 0.1 %.

### The published values

- **Pipe:** the formula is of a thin wall. With NGSolve the difference is 4.1, 2.0 and 1.0 % for a
  radius of 25, 50 and 100 times the wall (0.20, 0.05 and 0.01 % if the pressure follows the wall).
- **Strip:** the formula is of a long one. The difference is 5.1, 2.5 and 1.2 % for a length of 10, 20
  and 40 times the height.
- **Membrane:** NAFEMS's target values are up to 0.05 % above both programs.

### A pressure in a linear buckling step

`pressure_direction` (ADR 0081) says what the pressure does as the wall turns. The factors on the finest meshes:

| Pipe | Pressure | Omphys | NGSolve | Published |
| --- | --- | --- | --- | --- |
| long (`ring`) | `fixed` | 4.7213 | 4.7213 | 4.923 |
| long (`ring_fluid`) | `follows_surface` | 3.6851 | 3.6851 | 3.692 |
| short, ends kept round (`shell_fluid`) | `follows_surface` | 34.76 | 34.68 | 33.51 |

In the short pipe the choice hardly matters: with cells of 10 mm `fixed` gives 0.5 % more. It buckles in more waves, and the ends
hold it. The published value of the short pipe is von Mises's formula for a thin wall; the wall here is 1/25 of the radius.

## What this does not show

- That a material behaves as these laws: it is a comparison of programs, not an experiment.
- Buckling past the critical load, parts that touch, Saint Venant–Kirchhoff, an incompressible
  body in motion (0.5; here 0.4999), or a nearly incompressible one whose supports move.

## Regenerate

```bash
# NGSolve (any machine with uv; about 55 minutes, most of it the 3D bars and the swings; or name cases)
uv run --only-group reference-ngsolve python \
    benchmarks/validation/solid_open_reference/reference_open/solve_ngsolve.py
# Omphys, in the FEM environment; then the tables
bash benchmarks/validation/solid_open_reference/run_variants.sh
uv run --only-group reference-ngsolve python \
    benchmarks/validation/solid_open_reference/reference_open/compare.py --from-runs
```

`modules/solid/tests/integration/test_solid_open_reference.py` runs coarse models in the continuous
integration. The weekly workflow `open-reference.yml` solves the coarse NGSolve runs again
(`open_reference_check.py --tool ngsolve`), except the slowest.
