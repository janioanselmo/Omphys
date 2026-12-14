# Steel plate with a heated copper block (cross-comparison with a reference solution)

- **Reference:** an independent reference solution (a commercial finite-element code, P2
  elements), computed internally by the maintainers on 2026-12-08; its tables are private
  (`reference/*.local.csv`, not distributed). The repository publishes only the
  differences Omphys − reference (absolute and relative) and the reference's own mesh
  spread, not the reference's values.
- **Question:** on a problem with no analytical solution (two materials, an internal
  material interface, a volume source, fixed temperature, convection, insulated faces, a
  transient), does Omphys give the same temperatures and boundary heat flows as an
  independent, established code, to within the discretisation error of both?

## Problem

SI units; the geometry is the same in both codes (`make_step.py` writes `plate.step`
for Omphys; the reference builds it from two blocks).

| | |
| --- | --- |
| Plate | steel, [0, 100] × [0, 50] × [0, 10] mm, minus the copper block |
| Block | copper, [0, 20] × [0, 20] × [0, 10] mm, in the corner at the origin |
| Steel | k = 44.5 W/(m·K), ρ = 7850 kg/m³, c_p = 475 J/(kg·K) (constant, entered by hand) |
| Copper | k = 400 W/(m·K), ρ = 8960 kg/m³, c_p = 385 J/(kg·K) (constant, entered by hand) |
| Source | 5 × 10⁶ W/m³ in the copper (20 W in total) |
| `cold` (x = 100 mm) | T = 20 °C |
| `top` (z = 10 mm, both materials) | convection, h = 25 W/(m²·K), T∞ = 20 °C |
| Other faces | insulated |
| Studies | stationary; transient 0 to 300 s from 20 °C, results every 30 s |

## Settings in each code

| | Reference code | Omphys |
| --- | --- | --- |
| Element | Lagrange P2 | Lagrange P2 (`discretization: {degree: 2}`); variants in P1 |
| Meshes | reference meshes 0–3 (coarsest to finest): 862, 1483, 4093, 17463 tetrahedra | Gmsh, `max_size` 4 mm: 4158 tetrahedra (`model.yaml`); variants 2 mm (30740) and 1 mm (231905) |
| Stationary solver | direct (linear problem) | direct (MUMPS) |
| Time scheme | BDF (variable order and step), relative tolerance 1e-6, steps forced to the output times | Crank-Nicolson, Δt = 1 s, starting with 4 backward-Euler half steps |
| Boundary heat flow | normal heat flux integrated over the faces | consistent (residual) flow in `manifest.json` |

## Quantities compared

Temperature at four points (x, y, z in mm):

| Name | Point | Where |
| --- | --- | --- |
| `copper_centre` | (10, 10, 5) | centre of the copper |
| `plate_middle` | (60, 25, 5) | middle of the steel |
| `near_cold_face` | (90, 25, 5) | 10 mm from the cold face |
| `top_far` | (50, 40, 10) | on the convective face |

Also: temperature along the line y = 10 mm, z = 5 mm, 0 ≤ x ≤ 100 mm (101 points);
largest and smallest temperature; heat flow through `cold` and `top` (W, positive
leaving); in the transient, the points and the flows every 30 s.

## The reference's own convergence

The reference is its finest mesh (mesh 3); the change from mesh 2 to mesh 3 (the
"reference spread", mesh 2 − mesh 3) bounds its own discretisation error. Stationary:
−0.009 K at `copper_centre` and in the largest temperature, +0.0002 K at `plate_middle`,
+0.00005 K at `near_cold_face`, +0.0005 K at `top_far`, ±0.0001 W in the flows through
`cold` and `top`; the reference's flows add up to the 20 W source. With a relative time
tolerance of 1e-2 the reference's transient varied by 0.7 K between meshes; at 1e-6 its
values converge monotonically with the mesh.

## Result

Measured on 2026-12-08 (Omphys `main` with the consistent boundary flow, PR #34; WSL2,
dolfinx 0.11.0, one process). `run_variants.sh` runs `model.yaml` and five variants;
`compare.py` reads the manifests and the probe CSV files and writes the full tables to
[`comparison.md`](comparison.md), `comparison.csv` (one row per quantity) and
`comparison_line.csv` (the cut line, one row per run). Reference: its finest mesh (mesh
3); "reference spread" is its mesh 2 minus mesh 3.

| Run | Element | Mesh (`max_size`) | Tetrahedra | Unknowns | Δt | Run time |
| --- | --- | --- | --- | --- | --- | --- |
| `heat_plate_reference` (`model.yaml`) | P2 | 4 mm | 4158 | 15302 | 1 s | 6.5 s |
| `p2_h4_dt05` | P2 | 4 mm | 4158 | 15302 | 0.5 s | 8.6 s |
| `p2_h2` | P2 | 2 mm | 30740 | 96874 | 1 s | 35 s |
| `p1_h4` | P1 | 4 mm | 4158 | 2476 | 1 s | 2.7 s |
| `p1_h2` | P1 | 2 mm | 30740 | 13846 | 1 s | 6.9 s |
| `p1_h1` | P1 | 1 mm | 231905 | 89746 | 1 s | 54 s |

Run time is `elapsed_s` of the manifest (mesh, stationary and 300 or 600 transient steps).

### Confirmed (measured)

Stationary, Omphys − reference (the last column is the sum of the two Omphys flows):

| Run | T max (K) | Heat flow `cold` (W) | Heat flow `top` (W) | `cold` + `top` (W) |
| --- | --- | --- | --- | --- |
| Reference spread | −0.0087 | +0.00009 | −0.00009 | |
| Omphys P2, 4 mm | −0.0065 | +0.00008 | −0.00008 | 20.00000 (error 1e-11) |
| Omphys P2, 2 mm | +0.0031 | −0.00003 | +0.00003 | 20.00000 (error 2e-11) |
| Omphys P1, 4 mm | −0.128 | +0.00088 | −0.00088 | 20.00000 |
| Omphys P1, 2 mm | −0.060 | +0.00049 | −0.00049 | 20.00000 |
| Omphys P1, 1 mm | −0.016 | +0.00014 | −0.00014 | 20.00000 |

- **The energy balance closes to round-off** in every run: the consistent (residual) flows
  add up to the 20 W source within 1e-10 W (the first run of 2026-12-08, with the flow from
  the gradient, summed 20.03 W).
- **The boundary flows agree with the reference within the reference's own mesh spread**
  (≤ 9e-5 W, relative 2e-5) already in P2 on the 4 mm mesh; P1 converges to the same
  values as the mesh is refined (error 0.00088 → 0.00049 → 0.00014 W).
- **Largest temperature:** both codes approach the limit from below as the mesh is refined
  (the reference rises by 0.019, 0.018 and 0.009 K from mesh 0 to mesh 3; Omphys P2
  360.685 → 360.694 K; P1 360.563 → 360.631 → 360.676 K). Omphys P2 at 2 mm lies 0.003 K
  above the reference's finest mesh, within the reference's own spread (0.009 K); the
  converged value is probably about 0.004 K above the reference's finest mesh (estimate,
  not measured). Smallest temperature: 293.15 K in both (the cold face; difference 6e-14 K).

Transient, heat flow at the end of the warm-up. With Crank-Nicolson Omphys reports the mean
flow over the last step at its middle (299.5 s; 299.75 s with Δt 0.5 s); the reference's
table (every 30 s) is interpolated to that instant with the quadratic through the last
three outputs (interpolation error about 5e-5 W, from comparing with cubic and quartic
fits):

| Run | `cold` Omphys (W) | `cold` Omphys − reference (W) | Rel. difference | `top` Omphys (W) | `top` Omphys − reference (W) | Rel. difference |
| --- | --- | --- | --- | --- | --- | --- |
| P2, 4 mm, Δt 1 s | 8.86713 | −0.00043 | −4.9e-5 | 2.90565 | −0.00020 | −7.0e-5 |
| P2, 4 mm, Δt 0.5 s | 8.87333 | −0.00037 | −4.2e-5 | 2.90705 | −0.00019 | −6.5e-5 |
| P2, 2 mm, Δt 1 s | 8.86684 | −0.00073 | −8.2e-5 | 2.90571 | −0.00015 | −5.1e-5 |
| P1, 1 mm, Δt 1 s | 8.86734 | −0.00022 | −2.5e-5 | 2.90567 | −0.00018 | −6.3e-5 |

The transient flows agree to better than 1e-4 (relative); the reference's own mesh spread
there is 2.6e-4 W (`cold`) and 4.6e-5 W (`top`). An offset of about −2e-4 W in `top` does
not change with the Omphys mesh nor with Δt, so it is not Omphys discretisation error; its
cause is not established (supposition: the reference's BDF time error on the derived
boundary flux, plus the table interpolation).

### Confirmed (measured): points and line

Measured on 2026-12-08 with the `probes:` of `model.yaml` (ADR 0019; the four points and
the line of the reference model, the line at the reference's 101 x positions, so no
interpolation). All six runs, serial, `OMP_NUM_THREADS=1`; run times of this rerun: P2
4 mm 9.8 s, P2 4 mm Δt 0.5 s 6.8 s, P2 2 mm 33 s, P1 4 mm 3.1 s, P1 2 mm 7.7 s, P1 1 mm
48 s (another process shared the machine, so the times are only indicative).

Stationary temperature at the points, Omphys − reference (finest mesh) (K):

| Run | `copper_centre` | `plate_middle` | `near_cold_face` | `top_far` |
| --- | --- | --- | --- | --- |
| Reference spread | −0.0085 | +0.00021 | +0.000055 | +0.00051 |
| Omphys P2, 4 mm | −0.0063 | −0.00035 | +0.000004 | +0.00048 |
| Omphys P2, 2 mm | +0.0032 | −0.00010 | −0.000014 | −0.00020 |
| Omphys P1, 4 mm | −0.134 | +0.0031 | +0.0022 | +0.016 |
| Omphys P1, 2 mm | −0.065 | +0.0029 | +0.00012 | +0.0075 |
| Omphys P1, 1 mm | −0.016 | +0.00055 | +0.000065 | +0.0018 |

Stationary temperature along the line y = 10 mm, z = 5 mm (101 points, 0 to 100 mm),
Omphys − reference (finest mesh); the reference's own spread (mesh 2 − mesh 3) along the
same line is 0.0092 K at most, 0.0042 K RMS:

| Run | Largest \|difference\| (K) | at x (mm) | RMS difference (K) |
| --- | --- | --- | --- |
| Omphys P2, 4 mm | 0.0069 | 16 | 0.0031 |
| Omphys P2, 2 mm | 0.0033 | 21 | 0.0015 |
| Omphys P1, 4 mm | 0.163 | 18 | 0.071 |
| Omphys P1, 2 mm | 0.070 | 13 | 0.032 |
| Omphys P1, 1 mm | 0.018 | 14 | 0.0081 |

Transient temperature at the points at 300 s, Omphys − reference (finest mesh) (K); the
points are compared at every 30 s in `comparison.md` (Omphys writes every 30 steps,
`output_every`, so the instants coincide and nothing is interpolated):

| Run | `copper_centre` | `plate_middle` | `near_cold_face` | `top_far` |
| --- | --- | --- | --- | --- |
| Reference spread | −0.0074 | +0.00049 | +0.00015 | +0.00084 |
| Omphys P2, 4 mm, Δt 1 s | −0.0074 | −0.0011 | −0.00026 | −0.00052 |
| Omphys P2, 4 mm, Δt 0.5 s | −0.0073 | −0.0011 | −0.00025 | −0.00047 |
| Omphys P2, 2 mm, Δt 1 s | +0.0010 | −0.0012 | −0.00031 | −0.0016 |
| Omphys P1, 1 mm, Δt 1 s | −0.016 | +0.00048 | −0.000013 | +0.0016 |

Largest \|difference\| over the ten instants 30 to 300 s (K), against the largest
reference spread over the same instants:

| Run | `copper_centre` | `plate_middle` | `near_cold_face` | `top_far` |
| --- | --- | --- | --- | --- |
| Reference spread (largest) | 0.0074 | 0.00088 | 0.00030 | 0.0012 |
| Omphys P2, 4 mm, Δt 1 s | 0.0074 | 0.0012 | 0.00033 | 0.0017 |
| Omphys P2, 2 mm, Δt 1 s | 0.0018 | 0.0012 | 0.00031 | 0.0016 |
| Omphys P1, 1 mm, Δt 1 s | 0.016 | 0.0023 | 0.00053 | 0.0035 |

- **Stationary: in P2 every point and the whole line agree with the reference within the
  reference's own mesh spread** (P2 2 mm: points within 0.0032 K, line within 0.0033 K,
  both about a third of the reference's 0.009 K). P1 converges to the same values as the
  mesh is refined (line RMS 0.071 → 0.032 → 0.0081 K; the largest difference is always
  near the copper, at x = 13 to 21 mm, where the temperature peaks).
- **Transient: P2 agrees within about 1.5 times the reference's spread** at every point
  and instant (largest 0.0017 K, relative 5e-6). The residual at `plate_middle`
  (−0.0011 K) and `near_cold_face` (−0.0003 K) does not change from the 4 mm to the 2 mm
  Omphys mesh nor with Δt (1 s or 0.5 s), so it is not Omphys discretisation error; at
  `top_far` it even grows on the finer Omphys mesh (−0.0005 → −0.0016 K). Supposition: it
  is the reference's own error in the transient (its finest mesh is not converged to
  better than its mesh 2 − mesh 3 spread, and the mesh 2 → mesh 3 change has the sign
  that moves the reference towards Omphys at these three points; plus the BDF time
  error), as for the −2e-4 W offset of the `top` flow above. Not measured: it would need
  a finer reference mesh or a tighter BDF tolerance.

### Pending

- The transient largest temperature is not compared: the reference's table has no
  transient extremes (Omphys P2, 4 mm: 342.295 K at 300 s).
- Transient flows at the intermediate output times: the manifest reports the flows only at
  the end of the study.

## Open reference: scikit-fem (ADR 0054)

The same problem redone with an open-source code, so that both codes' values can be
published: **scikit-fem** 12.0.2 (BSD-3-Clause; T. Gustafsson and G. D. McBain,
"scikit-fem: A Python package for finite element assembly", *JOSS* 5(52), 2369, 2020,
[DOI 10.21105/joss.02369](https://doi.org/10.21105/joss.02369)). It shares no code with
FEniCSx and here not even the mesh: scikit-fem uses its own structured tetrahedral grids
(sizes 5, 2.5, 1.25 and, P1 only, 0.625 mm; grid lines on the block faces), P1 and P2,
the same Crank-Nicolson scheme and start-up, and consistent (residual) boundary flows, as
Omphys. Scripts and data in [`reference_open/`](reference_open/); full tables in
[`reference_open/comparison_open.md`](reference_open/comparison_open.md).

Measured 2026-12-13. Yardstick: scikit-fem P2 on the 1.25 mm grid (221 697 unknowns);
its own change from the 2.5 mm grid is given as the yardstick's mesh error:

| Quantity | scikit-fem P2 2.5 mm − yardstick | Omphys P2 4 mm − yardstick | Omphys P2 2 mm − yardstick |
| --- | --- | --- | --- |
| Heat flow `cold`, stationary (W) | +8.0e-5 (5.1e-6) | +1.6e-4 (1.0e-5) | +5.0e-5 (3.2e-6) |
| Largest temperature, stationary (K) | −7.1e-3 | −1.4e-2 | −4.3e-3 |
| Four points, stationary, largest \|difference\| (K) | 7.2e-3 | 1.4e-2 | 4.3e-3 |
| Cut line, largest / RMS difference (K) | 7.3e-3 / 3.5e-3 | 1.4e-2 / 6.8e-3 | 4.5e-3 / 2.1e-3 |
| Heat flow `cold`, last step (W) | +2.3e-4 (2.5e-5) | +4.3e-4 (4.9e-5) | +1.4e-4 (1.5e-5) |
| Four points, every 30 s to 300 s, largest \|difference\| (K) | 6.4e-3 | 1.2e-2 | 3.8e-3 |

(relative differences in brackets.)

- **Both codes converge to the same solution.** Omphys P2 on its 2 mm Gmsh mesh is closer
  to the yardstick than scikit-fem's own 2.5 mm grid in every quantity, and each Omphys
  refinement (4 → 2 mm, P1 4 → 2 → 1 mm) moves towards it, as scikit-fem's own
  refinements do (P1 grid 5 → 0.625 mm: line RMS 0.12 → 0.0038 K).
- Both codes' boundary flows add up to the 20 W source (stationary) in every run.
- The remaining difference, a few millikelvin at the copper, is the yardstick's own mesh
  error (its 2.5 → 1.25 mm change is 7 mK there), not a disagreement between the codes.

```bash
# scikit-fem (any machine with uv, Windows included; about 45 min, most of it P2 1.25 mm)
uv run --group reference python \
    benchmarks/validation/heat_plate_reference/reference_open/solve_skfem.py
# Omphys (FEM environment): run_variants.sh below, then, with plain Python
uv run --group reference python \
    benchmarks/validation/heat_plate_reference/reference_open/compare.py --from-runs
```

## Regenerate

Reference: the reference model and its tables are kept by the maintainers outside the
repository (not distributed). To run `compare.py`, place the tables in `reference/` as
`stationary.local.csv`, `transient.local.csv`, `cutline.local.csv` and
`meshes.local.csv` (git-ignored; `%` header lines, the last one naming the columns).
Without them `compare.py` stops with a message.

Omphys (FEM environment):

```bash
python benchmarks/validation/heat_plate_reference/make_step.py      # plate.step
omphys run benchmarks/validation/heat_plate_reference/model.yaml   # the main run only
bash benchmarks/validation/heat_plate_reference/run_variants.sh    # all runs, then compare.py
```

`compare.py` needs only Python (no FEM stack): `python compare.py [RUN_DIR ...]` compares
the given result folders, or every `results/*/manifest.json` of the case.
