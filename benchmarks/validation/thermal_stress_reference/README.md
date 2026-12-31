# Thermal stress of two steels bonded to each other

- **Reference:** exact solutions for two parts; NGSolve 6.2.2608 with Netgen 6.2.2608, both open
  source (LGPL-2.1-only), for the rest; citation below. Everything in this case is public.
- **Question:** do the temperature, the displacement and the stress of `heat_transfer`,
  `solid_mechanics` and the coupling `thermal_expansion` agree with an independent code where two
  materials expand differently, the temperature comes from heat conduction and every property but
  Poisson's ratio follows the temperature?

## Problem

Carbon steel and austenitic stainless steel 1.4301, without stress at 20 degC. Four models:

| Model | What it is | Compared with |
| --- | --- | --- |
| `strip.yaml` | A strip of 6 mm of carbon and 4 mm of stainless steel, 100 mm long (half), plane stress; its faces at 120 and 400 degC. It bends | exact |
| `cylinder.yaml` | A long cylinder, stainless from 40 to 44 mm of radius and carbon to 50 mm, 400 degC inside and 120 degC outside, its length held; **constant** properties, those of 260 degC | exact |
| `joint.yaml` | A pipe, bore 80 mm and wall 10 mm, of carbon steel below and stainless steel above, 100 mm each (axisymmetric). Inside a fluid at 400 degC, 2000 W/(m² K); outside one at 120 degC, 1000 W/(m² K). The lower end slides on a plane, the upper end is free | NGSolve |
| `pad.yaml` | 3D: a quarter of a stainless pad, 30 x 30 x 5 mm, on a carbon steel plate, 60 x 60 x 10 mm. The hot fluid above the pad, the cool one below the plate, whose lower face stays flat (free to slide) | NGSolve |

The data are written once, in [`two_steels.py`](two_steels.py): NGSolve and the exact solutions import
them, and the four models are written from them (a test checks that the files are up to date).

| Property | Carbon steel | Stainless steel 1.4301 | Source |
| --- | --- | --- | --- |
| Conductivity, W/(m K) | 54 − 0.0333 θ | 14.6 + 0.0127 θ | EN 1993-1-2:2005, 3.4.1.3 and C.3.3 |
| Expansion from 20 degC, 10⁻⁶/K | 12.48 at 100, 13.68 at 400 degC, linear | 16.467 at 100, 17.717 at 400 degC, linear | the same, 3.4.1.1 and C.3.1 |
| Young's modulus, GPa | 210 to 100 degC, 189, 168, 147 at 200, 300, 400 degC | 192, 184, 176, 168 at 100, 200, 300, 400 degC | the same, tables 3.1 and C.1; at 20 degC EN 1993-1-1:2005, 3.2.6 (210 GPa) and EN 1993-1-4:2006, 2.1.3 (200 GPa) |
| Poisson's ratio | 0.3 | 0.3 | the same two |

θ is the temperature in degC. The expansion is a table because the coupling takes no expression; for
carbon steel the line is the standard's formula exactly, for stainless steel it is within 0.17 % of it.

**It is a comparison of programs, not of steels.** Both are linear elastic, without yielding or
creep. The stress in the pipe (up to 230 MPa) is about the yield strength of 1.4301; in the
pad and in the cylinder it is above it (300 and 1250 MPa).

## Settings in each code

| | NGSolve | Omphys |
| --- | --- | --- |
| Elements | order 4, 8 and 10 (3D: 3, 4 and 5) | P2, both fields |
| Mesh | Netgen; smaller by 0.15 at each of 3 to 8 levels (3D: 1 and 2) towards the ends of the joint | Gmsh from the shapes of the models; pipe 2, 1 and 0.5 mm, a tenth of that at the ends of the joint; 3D 5, 2.5 and 1.5 mm |
| Heat | unknown in degC; the conductivity of the last solution, again until it settles | in kelvin; Newton's method |
| Solid | least elastic energy of strain − thermal strain, differentiated by the program | the weak form of the module |
| Von Mises stress | from the gradient at the point | from the projected components at the point (ADR 0079), `stress_field: discontinuous` |

The weak forms of NGSolve were written for this case, from the equations; only the numbers of
`two_steels.py` are shared.

## Where the stress is not compared

- **At the ends of the joint between the steels** (the circles where it meets the bore and the outside,
  the free end of the strip, the border of the pad) the stress of linear elasticity has no limit: the
  largest value of a run only says how small its cells are. No peak is compared there. The points are
  5 mm or more from the joint in the pipe, and 3 mm or more in 3D. The largest stress of the bore away from
  the joint, `stainless_bore`, is compared.
- **Where the stress is nearly zero** the points of the table avoid it, since a relative difference says
  little there. Up to version 1.6 the von Mises stress of Omphys was poor in such places and could be
  negative: at 3 mm in the strip, x = 20 mm, the exact value is 33.9 MPa, and with cells of 2 mm the probe
  gave −9.0 MPa. It now gives 34.6 MPa (ADR 0079; `test_stress_near_zero_in_the_strip`). The mean hoop
  stress of each steel, computed from the displacement and with its sign, is compared too.

## Open reference: NGSolve (ADR 0054)

**NGSolve** 6.2.2608: J. Schöberl, "C++11 Implementation of Finite Elements in NGSolve",
ASC Report 30/2014, Institute for Analysis and Scientific Computing, Vienna University of
Technology, 2014 (no DOI). Its mesher **Netgen**: J. Schöberl, "NETGEN An advancing front
2D/3D-mesh generator based on abstract rules", *Computing and Visualization in Science* 1,
41–52, 1997, [DOI 10.1007/s007910050004](https://doi.org/10.1007/s007910050004).

Measured 2026-12-30 (von Mises stress as in ADR 0079): largest relative difference over the points (eight; four in the cylinder). Every
value is in [`reference_open/comparison_open.md`](reference_open/comparison_open.md).

**Parts with an exact answer** ([`exact.py`](reference_open/exact.py): Timoshenko's bimetal strip with a
temperature that varies through it; the compound cylinder of Timoshenko and Goodier):

| | NGSolve, order 10 | Omphys 2 mm | Omphys 1 mm | Omphys 0.5 mm |
| --- | --- | --- | --- | --- |
| Strip: temperature (degC) | 1e-14 | 1.2e-6 | 1.3e-6 | 1.6e-7 |
| Strip: displacement | 2e-14 | 2.4e-5 | 5.1e-6 | 4.0e-7 |
| Strip: von Mises stress | 3e-13 | 9.0e-3 | 2.9e-3 | 6.8e-4 |
| Cylinder: displacement | 2e-15 | 1.3e-5 | 1.7e-6 | 2.6e-7 |
| Cylinder: von Mises stress | 3e-14 | 6.9e-4 | 5.4e-4 | 6.0e-5 |
| Cylinder: axial force | 1e-14 | 2.4e-8 | 2.1e-9 | 1.6e-10 |

**Joint in a hot pipe**, against NGSolve at order 10 (116 703 unknowns):

| | NGSolve, order 8 | Omphys 2 mm | Omphys 1 mm | Omphys 0.5 mm |
| --- | --- | --- | --- | --- |
| Temperature (degC) | 1e-11 | 5.5e-6 | 3.0e-6 | 2.5e-7 |
| Displacement | 1e-11 | 7.2e-6 | 1.8e-6 | 1.4e-7 |
| Von Mises stress | 4e-8 | 4.2e-3 | 1.3e-3 | 3.7e-4 |
| Von Mises stress, largest of the bore away from the joint (230.10 MPa) | 1e-9 | −2.1e-3 | −1.3e-3 | −3.0e-4 |
| Mean hoop stress of each steel | 3e-8 | 1.2e-4 | 1.6e-5 | 2.8e-6 |

With `stress_field: continuous`, the default, the von Mises stress at 0.5 mm is within 2.8e-4.

**Pad on a plate (3D)**, against NGSolve at order 5 (86 424 unknowns):

| | NGSolve, order 4 | Omphys 5 mm | Omphys 2.5 mm | Omphys 1.5 mm | Omphys 2.5 mm, 0.25 at the border |
| --- | --- | --- | --- | --- | --- |
| Temperature (degC) | 2.3e-5 | 7.4e-4 | 1.5e-4 | 3.9e-5 | 3.1e-5 |
| Displacement | 2.7e-4 | 9.1e-3 | 3.4e-3 | 1.5e-3 | 1.5e-3 |
| Von Mises stress | 8.1e-3 | 0.092 | 0.054 | 0.015 | 0.044 |

- **No discrepancy:** every difference falls as the mesh of Omphys is refined, and no parameter was
  adjusted. In 3D the reference is itself only good to about 3e-4 in displacement and 1 % in stress.
- In 3D the difference in displacement comes mostly from the border of the pad: smaller cells there
  alone (last column) bring it to that of the finer mesh.
- The largest stress differences of 3D are at `plate_beside` (5 mm), at `plate_centre` (2.5 mm), a low stress
  (35 MPa) in a steep field, and at `pad_side` (1.5 mm).

## Regenerate

```bash
# NGSolve (any machine with uv; about 4 minutes, nearly all of it the 3D case; or name the cases)
uv run --only-group reference-ngsolve python \
    benchmarks/validation/thermal_stress_reference/reference_open/solve_ngsolve.py
# Omphys, in the FEM environment (a few minutes); then the tables
bash benchmarks/validation/thermal_stress_reference/run_variants.sh
uv run --only-group reference-ngsolve python \
    benchmarks/validation/thermal_stress_reference/reference_open/compare.py --from-runs
```

`modules/multiphysics/tests/integration/test_thermal_stress_reference.py` runs the three plane cases
with cells of 2 mm in the continuous integration. The weekly workflow `open-reference.yml` solves their
NGSolve side again (`open_reference_check.py --tool ngsolve`). The 3D case is run by hand.
