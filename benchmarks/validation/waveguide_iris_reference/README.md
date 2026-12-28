# Iris in a WR-90 guide: ports and S-parameters

- **Reference:** NGSolve 6.2.2608 with Netgen 6.2.2608, both open source (LGPL-2.1-only), and mode
  matching, a method without mesh or elements. Everything in this case is public.
- **Question:** are the S-parameters of `omphys-rf` (ADR 0072), in modulus **and phase**, right for
  a discontinuity with no elementary solution, over the band of the guide?

## Problem

A guide of 22.86 mm x 10.16 mm full of air, with metal walls without losses. In the middle, a metal
wall of 2 mm with a slot of 12 mm, centred, across the whole height (an inductive iris). A port at
each end, 15 mm from the wall. Seen from above:

```text
y = 22.86  +---------------###---------------+   ### metal wall, x from 15 to 17
           |               ###               |
 17.43     |               ---               |
           | port 1        slot       port 2 |
  5.43     |               ---               |
           |               ###               |
y = 0      +---------------###---------------+
           x = 0                        x = 32 mm
```

TE10 comes in at port 1; S11 and S21 at 8.5, 9, ... 12 GHz (the cut-off of TE10 is 6.56 GHz, and no
other mode propagates below 13.1 GHz). In all three: time factor $e^{+j \omega t}$, reference planes
at the faces of the ports, the same positive direction of the field at both ports. The field is
singular at the four edges of the slot, where $E \sim r^{-1/3}$.

## Settings in each one

| | Omphys | NGSolve | Mode matching |
| --- | --- | --- | --- |
| Unknown | electric field, H(curl), complex | the same, real for each mode of the ports | amplitudes of the TE_m0 modes |
| Elements | tetrahedra, degree 2 | triangular prisms and hexahedra, order 3 to 5 | none |
| Mesh | Gmsh, smaller cells at the two narrow sides of the slot | Netgen in the plan, one element over the height, refined geometrically (2 to 4 levels, factor 0.15) at the edges | 50 to 800 modes in the slot, 1.9 times as many in the guide |
| Ports | the impedance of TE10 for the whole tangential field | six modes TE_m0 at each port, each with its own constant; no impedance condition | infinite guide |

The port of NGSolve is not the expression of `omphys-rf`: the ends are left as magnetic walls, the
impedance matrix of the modes is computed, and the ports are joined to it afterwards
(`solve_ngsolve.py`). In an empty guide it gave S21 within 1e-10 of $e^{-j \beta L}$.

**What this comparison cannot show.** Omphys and NGSolve both use finite elements in H(curl): an
error common to that approach would show only against mode matching. The solution does not vary along
the height, so nothing here tests a field that does (a capacitive iris), nor a guide with losses. No
finite-difference code was used: the ones found are GPL and only importable as a library, which ADR
0050 leaves out, or not packaged.

## Result

Measured 2026-12-28. Differences are $|S - S'|$ of the complex values, the largest over the band;
all the numbers in [`reference_open/comparison_open.md`](reference_open/comparison_open.md).

| | S11 | S21 |
| --- | --- | --- |
| Mode matching, 800 modes less 400 | 2.0e-7 | 1.7e-7 |
| NGSolve, order 5 less order 4 | 1.1e-5 | 9.4e-6 |
| **NGSolve, order 5, less mode matching** | **2.0e-6** | **1.7e-6** |
| Omphys, 0.8 mm at the edges, 3 mm elsewhere (3672 cells), less mode matching | 8.3e-3 | 8.4e-3 |
| Omphys, 0.4 mm and 1.5 mm (15 180 cells) | 3.6e-3 | 3.6e-3 |
| **Omphys, 0.2 mm and 3 mm (18 148 cells)** | **1.8e-3** | **1.9e-3** |
| Omphys, limit of the two meshes 0.4 and 0.2 mm, for the order 4/3 of the edges | 4.8e-4 | 5.0e-4 |

- **The three converge to the same values.** NGSolve and mode matching, two different methods, agree
  to 2e-6. Omphys gets to 1.9e-3 of them with 0.2 mm at the edges: the moduli within 1.2e-3 and the
  phases within 0.13 degrees, with no sign or reference plane to correct.
- **What is left in Omphys is the mesh, not the port.** At 12 GHz the error of S11 is 3.8e-3, 1.8e-3
  and 1.0e-3 with 0.4, 0.2 and 0.1 mm at the edges and 3 mm elsewhere. That is the order 4/3 of the
  edges plus about 4e-4 that does not fall with them. The cells elsewhere explain that part: with
  1.5 mm there, the error with 0.2 mm at the edges falls from 1.8e-3 to 1.4e-3. An error of the port
  itself, if any, is hidden below about 1e-4.
- **Omphys's own error estimate is optimistic here.** Three meshes with both sizes halved show an
  order of 1.3 to 1.8, higher than the 4/3 of the edges, because the coarsest is not yet in the
  asymptotic range. The limit that follows puts the error of the finest at 2.8e-3 (S11), and it is
  3.6e-3; with the order 4/3 it gives 3.1e-3. The finest mesh of all is the same: 1.4e-3 estimated,
  1.8e-3 true. With singular edges, do not take the extrapolated limit as exact.
- Straight-sided cells of degree 2 are an expensive way to resolve the edges: refine them, not the
  whole guide. 0.2 mm at the edges with 3 mm elsewhere is twice as good as 0.4 mm with 1.5 mm, for a
  similar number of cells.

## Open reference: NGSolve (ADR 0054)

**NGSolve** 6.2.2608: J. Schöberl, "C++11 Implementation of Finite Elements in NGSolve", ASC Report
30/2014, Institute for Analysis and Scientific Computing, Vienna University of Technology, 2014 (no
DOI). Its mesher **Netgen**: J. Schöberl, "NETGEN An advancing front 2D/3D-mesh generator based on
abstract rules", *Computing and Visualization in Science* 1, 41–52, 1997,
[DOI 10.1007/s007910050004](https://doi.org/10.1007/s007910050004).

## Regenerate

```bash
# NGSolve and mode matching (any machine with uv; order 5 is the slow one)
uv run --only-group reference-ngsolve python \
    benchmarks/validation/waveguide_iris_reference/reference_open/solve_ngsolve.py
uv run --only-group reference-ngsolve python \
    benchmarks/validation/waveguide_iris_reference/reference_open/mode_matching.py
# Omphys, in the FEM environment with omphys-rf; then the tables, with plain Python
bash benchmarks/validation/waveguide_iris_reference/run_variants.sh
uv run --only-group reference-ngsolve python \
    benchmarks/validation/waveguide_iris_reference/reference_open/compare.py --from-runs VERSION
```

The weekly workflow `open-reference.yml` solves the order 3 run of NGSolve again and checks it
against both committed result files (`open_reference_check.py --tool ngsolve`).
