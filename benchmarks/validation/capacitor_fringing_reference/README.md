# Disc capacitor with fringing field

- **Reference:** NGSolve 6.2.2608 with Netgen 6.2.2608, both open source (LGPL-2.1-only);
  citation below. Everything in this case is public.
- **Question:** do the potential, charges, energies and capacitance matrix of `electrostatics`
  (ADR 0049) agree with an independent code on a problem with no simple closed form: field
  fringing around electrodes of finite thickness, two dielectrics, a grounded enclosure?

## Problem

`2d_axisymmetric`; half-section (r, z) in mm:

```text
z = 40  +---------------------------+  can, 0 V (z = 0, z = 40, r = 40)
        |            air            |
18..17  |======| top, 100 V         |  electrodes: r <= 10, 1 mm thick, left out of the mesh
17..15  |########| slab, eps_r = 4  |  slab: r <= 12, 2 mm thick
15..14  |======| bottom, 0 V        |
        |            air, eps_r = 1 |
z = 0   +---------------------------+
        r = 0 (axis)            r = 40
```

`top` and `bottom` are terminals of the capacitance matrix; the can is a grounded shield. The
field is singular at the four edges of the electrodes and, weakly, at the two rims of the slab.
The capacitor is not centred in the can (14 mm below, 22 mm above), so `C_top_top` and
`C_bottom_bottom` differ. eps0 = 8.8541878188e-12 F/m in both codes.

## Settings in each code

| | NGSolve | Omphys |
| --- | --- | --- |
| Elements | order 4 to 10, continuous | P2 |
| Mesh | Netgen, 4 and 2 mm, geometric refinement at the six corners (3 to 7 levels, factor 0.125); 375 to 1145 elements | Gmsh (`make_mesh.py`), graded from 0.04, 0.01, 0.0025 mm at the corners to 2, 1, 0.5 mm; 3125, 14752, 69998 triangles |
| Solver | sparse Cholesky | the default direct solver |
| Charges | consistent (bilinear form with an extension of the electrode's value) | consistent (ADR 0049) |

## Open reference: NGSolve (ADR 0054)

**NGSolve** 6.2.2608: J. Schöberl, "C++11 Implementation of Finite Elements in NGSolve",
ASC Report 30/2014, Institute for Analysis and Scientific Computing, Vienna University of
Technology, 2014 (no DOI). Its mesher **Netgen**: J. Schöberl, "NETGEN An advancing front
2D/3D-mesh generator based on abstract rules", *Computing and Visualization in Science* 1,
41–52, 1997, [DOI 10.1007/s007910050004](https://doi.org/10.1007/s007910050004).

Measured 2026-12-23. Yardstick: NGSolve order 10, 7 levels (68 956 unknowns). Its mesh error
is estimated by the order 8, 6 levels run. Relative differences from the yardstick; full tables
in [`reference_open/comparison_open.md`](reference_open/comparison_open.md):

| Quantity | Yardstick | NGSolve order 8 | Omphys coarse | Omphys middle | Omphys fine | Omphys, extrapolated |
| --- | --- | --- | --- | --- | --- | --- |
| C top, top | 6.877972 pF | +1.2e-7 | +3.6e-4 | +6.5e-5 | +1.3e-5 | +2.1e-6 |
| C top, bottom | −6.247404 pF | −1.3e-7 | −3.9e-4 | −7.0e-5 | −1.4e-5 | −2.6e-6 |
| C bottom, bottom | 6.923887 pF | +1.2e-7 | +3.7e-4 | +6.4e-5 | +1.3e-5 | +2.7e-6 |
| Two-terminal capacitance | 6.573764 pF | +1.3e-7 | +3.8e-4 | +6.7e-5 | +1.4e-5 | +2.4e-6 |
| Energy at 100 V, total | 34.38986 nJ | +1.2e-7 | +3.6e-4 | +6.5e-5 | +1.3e-5 | +2.1e-6 |
| Energy at 100 V, slab | 30.53984 nJ | +1.5e-7 | +6.4e-4 | +1.3e-4 | +2.8e-5 | +4.5e-6 |
| Potential, seven points, largest | | 7.8e-7 | 2.2e-4 | 4.0e-5 | 1.0e-5 | |
| Field strength, seven points, largest | | 2.8e-5 | 5.3e-2 | 4.5e-3 | 2.3e-3 | |

- **No discrepancy:** every difference is Omphys's own mesh error. It shrinks about five times
  per mesh, and the limit of the three meshes agrees with NGSolve to 3e-6 in the capacitances.
- The Omphys energies are above the reference, as Galerkin energies at given potentials must be.
- The potential converges faster than the field, which in P2 is linear in each cell. The
  largest field error is at `air_below`, where the field is weak (362 V/m against 50 kV/m in the
  gap) and the mesh coarse.
- For comparison, the ideal parallel-plate formula (eps A / d, no fringing) gives 5.563 pF, 15 %
  below the two-terminal value: the fringing field is a large part of this case.

## Regenerate

```bash
# NGSolve and the tables (any machine with uv; seconds)
uv run --only-group reference-ngsolve python \
    benchmarks/validation/capacitor_fringing_reference/reference_open/solve_ngsolve.py
# Omphys, in the FEM environment; then the tables, with plain Python
bash benchmarks/validation/capacitor_fringing_reference/run_variants.sh
uv run --only-group reference-ngsolve python \
    benchmarks/validation/capacitor_fringing_reference/reference_open/compare.py --from-runs
```

The weekly workflow `open-reference.yml` solves the NGSolve side again and checks it against
both committed result files (`open_reference_check.py --tool ngsolve`).
