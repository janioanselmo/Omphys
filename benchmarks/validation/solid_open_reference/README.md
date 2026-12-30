# Solids that buckle, stretch and move

- **Reference:** exact answers where there is one, published values, and NGSolve 6.2.2608 with
  Netgen 6.2.2608, both open source (LGPL-2.1-only); citation below. Everything here is public.
- **Question:** do linear buckling, large strains (compressible, and nearly incompressible in
  displacement and pressure), natural frequencies and motion in time of `solid_mechanics` agree with
  an independent code?

## Problem

Fourteen models, in [`models/`](models/). The data are written once, in [`solids.py`](solids.py): NGSolve
and the exact answers import them, and the models are written from them (a test checks that).

| Model | What it is | Compared with |
| --- | --- | --- |
| `ring` | A long pipe, radius 100 mm and wall 4 mm, pressed from outside: linear buckling (plane strain) | published, NGSolve |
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

@TABLES@

- **No discrepancy:** every difference falls as the mesh, or the time step, of Omphys is refined, and
  no parameter was adjusted.
- **In motion the time step is the larger error**, and falls by four when the step is halved.
- **In thin 3D parts the difference falls slowly**: @THIN@

### The published values

- **Pipe:** the formula is of a thin wall. With NGSolve the difference is 4.1, 2.0 and 1.0 % for a
  radius of 25, 50 and 100 times the wall (0.20, 0.05 and 0.01 % if the pressure follows the wall).
- **Strip:** the formula is of a long one. The difference is 5.1, 2.5 and 1.2 % for a length of 10, 20
  and 40 times the height.
- **Membrane:** NAFEMS's target values are up to 0.05 % above both programs.

### A pressure in a linear buckling step

`buckling` keeps the direction of the pressure. A fluid's follows the wall, and buckles a thin pipe at three
quarters of that load. For the pipe of this case Omphys gives a factor of @RING@, as NGSolve
does with the load kept in direction (@DEAD@); with the pressure of a fluid NGSolve gives @FLUID@
(published, 3.692). Do not take the factor of Omphys as the limit of a wall under a fluid.

## What this does not show

- That a material behaves as these laws: it is a comparison of programs, not an experiment.
- Buckling past the critical load, parts that touch, Saint Venant–Kirchhoff, an incompressible
  body in motion (0.5; here 0.4999), or a nearly incompressible one whose supports move.

## Regenerate

```bash
# NGSolve (any machine with uv; about @MINUTES@ minutes, most of it the 3D bars and the swings; or name cases)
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
