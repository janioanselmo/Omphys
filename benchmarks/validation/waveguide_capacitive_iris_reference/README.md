# Iris across the width of a WR-90 guide, with air and with losses

- **Reference:** mode matching, a method without mesh or elements, and NGSolve 6.2.2608 with Netgen
  6.2.2608, both open source (LGPL-2.1-only). Everything in this case is public.
- **Question:** are the S-parameters of `omphys-rf` (ADR 0072), in modulus and phase, right for a
  field that varies over the width **and** the height of the guide, and for a load with losses? The
  iris of [`waveguide_iris_reference`](../waveguide_iris_reference/README.md) does not vary over the
  height.

## Problem

A guide of 22.86 mm x 10.16 mm full of air, with metal walls without losses. In the middle, a metal
wall of 2 mm leaves a slot of 4 mm at the floor, across the whole width (a capacitive iris). A port
at each end, 20 mm from the wall. Seen from the side:

```text
z = 10.16  +-----------------###-----------------+   ### metal wall, x from 20 to 22
           |                 ###                 |
           | port 1          ###          port 2 |
z = 4      |                 ---                 |
           |                 :::                 |   ::: slot, the whole width
z = 0      +-----------------:::-----------------+
           x = 0                            x = 42 mm
```

Two cases: the slot with **air**, and **lossy**, full of a dielectric with relative permittivity
4 - 1j. TE10 comes in at port 1; S11 and S21 at 8.5, 10 and 12 GHz. In all three methods: time factor
$e^{+j \omega t}$, reference planes at the faces of the ports. The field is singular at the two edges
of the wall.

## Said before measuring

Written on 2026-12-28 before any run of Omphys. The rule: a limit of the Omphys meshes more than 2e-3
away from the other two, or an error that stops falling with the mesh, is a suspected defect.

| | Expected |
| --- | --- |
| Mode matching, all the modes less half | below 1e-5 |
| NGSolve, order 5 less order 4 | 1e-5 to 5e-5 |
| Omphys, 0.2 mm at the edges and 3 mm elsewhere, air | 1e-3 to 3e-3, order 4/3 |
| The same, lossy | below 1.5e-3, order near 1.6 |

## Settings in each one

| | Omphys | NGSolve | Mode matching |
| --- | --- | --- | --- |
| Elements | tetrahedra, H(curl), degree 2 | prisms and hexahedra, H(curl), order 3 to 5 | none |
| Mesh | Gmsh, smaller cells at the end of the wall; the whole guide | Netgen in the plan (x, z), refined geometrically at the edges (2 to 4 levels, factor 0.15), one element over half the width, with symmetry | 50 to 400 orders over the slot, 2.5 times as many over the guide |
| Modes in the slot | | | TE_1n and TM_1n together: the filling couples them |
| Ports | the impedance of TE10 for the whole tangential field | five TE_1n and four TM_1n, each with its own admittance; no impedance condition | infinite guide |

## Result

Measured 2026-12-28. Differences are $|S - S'|$ of the complex values, the largest over the three
frequencies; all the numbers in
[`reference_open/comparison_open.md`](reference_open/comparison_open.md).

| Less mode matching, 400 orders | S11, air | S21, air | S11, lossy | S21, lossy |
| --- | --- | --- | --- | --- |
| NGSolve, order 5 | 5.1e-7 | 4.8e-7 | 3.3e-8 | 2.2e-8 |
| Omphys, 0.8 mm at the edges, 3 mm elsewhere (3984 cells) | 9.5e-3 | 9.4e-3 | 3.3e-4 | 3.3e-4 |
| Omphys, 0.4 mm and 3 mm (8249 cells) | 3.8e-3 | 3.8e-3 | 1.7e-4 | 1.0e-4 |
| Omphys, 0.2 mm and 3 mm (19 942 cells) | 1.8e-3 | 1.8e-3 | 2.8e-4 | 1.2e-4 |
| **Omphys, 0.2 mm and 1.5 mm (30 618 cells)** | **1.5e-3** | **1.5e-3** | **3.0e-5** | **3.1e-5** |

What was said before, and what came out:

| | Expected | Measured | |
| --- | --- | --- | --- |
| Mode matching, 400 orders less 200 | below 1e-5 | 2.0e-7 | as said |
| NGSolve, order 5 less order 4 | 1e-5 to 5e-5 | 3.5e-6 | better than said |
| Omphys, 0.2 mm and 3 mm, air | 1e-3 to 3e-3, order 4/3 | 1.8e-3, order 1.32 to 1.48 | as said |
| The same, lossy: error | below 1.5e-3 | 2.8e-4 | as said, by a wide margin |
| The same, lossy: order | near 1.6 | 0.46 to 2.59 | **not confirmed** |
| Limit of the Omphys meshes | within 2e-3 | 4.9e-4 air, 3.4e-4 lossy | as said |
| Error that falls with the mesh | always | **it rose once**, lossy at 12 GHz | explained below |

- **The error that rose.** With the filling, at 12 GHz, the error of S11 went from 1.7e-4 to 2.8e-4
  when the cells at the edges went from 0.4 to 0.2 mm. By the rule above, a suspected defect. The
  guess was that the edges and the cells of 3 mm elsewhere have errors of opposite sign, which had
  cancelled in part; then 1.5 mm elsewhere had to bring the error to about 1e-4 or less. It gave
  2.2e-5, so the cells along the guide were the cause, not the port. For the same reason these
  meshes cannot show the order of the edges in that case, and the limit taken from them is worse than
  the finest mesh.
- **Losses.** The power absorbed is 0.12698, 0.10981 and 0.09135 of the incident one at the three
  frequencies. NGSolve integrates it from the field in the slot and mode matching gets it from
  $1 - |S_{11}|^2 - |S_{21}|^2$: they agree to 1e-7. Omphys, from its S-parameters, is within 4e-5.
- **Mode matching without its base.** With no wall it gives the closed form of a slab with losses to
  rounding; with the filling but no losses the powers add up to 1 to rounding; and S goes smoothly
  to that solution as the losses vanish (`checks` in `results_modes.json`).
- **What this comparison cannot show:** the ports always see one propagating mode, the excitation is
  always at port 1, and the filling does not touch a port.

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
    benchmarks/validation/waveguide_capacitive_iris_reference/reference_open/solve_ngsolve.py
uv run --only-group reference-ngsolve python \
    benchmarks/validation/waveguide_capacitive_iris_reference/reference_open/mode_matching.py
# Omphys, in the FEM environment with omphys-rf (up to 4 GB); then the tables, with plain Python
bash benchmarks/validation/waveguide_capacitive_iris_reference/run_variants.sh
uv run --only-group reference-ngsolve python \
    benchmarks/validation/waveguide_capacitive_iris_reference/reference_open/compare.py \
    --from-runs VERSION
```

The weekly workflow `open-reference.yml` solves the order 3 run of NGSolve again and checks it
against both committed result files (`open_reference_check.py --tool ngsolve`).
