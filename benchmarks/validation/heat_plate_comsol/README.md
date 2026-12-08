# Steel plate with a heated copper block (cross-comparison with COMSOL)

- **Reference:** COMSOL Multiphysics 6.4 (build 293), Heat Transfer in Solids, built and
  solved by the script `reference/comsol/HeatPlate.java` (Java API, batch mode); its
  tables are in `reference/comsol/results/`. Run on 2026-12-08 by the maintainers.
- **Question:** on a problem with no analytical solution (two materials, an internal
  material interface, a volume source, fixed temperature, convection, insulated faces, a
  transient), does Omphys give the same temperatures and boundary heat flows as an
  established commercial code, to within the discretisation error of both?

## Problem

SI units; the geometry is the same in both codes (`make_step.py` writes `plate.step`
for Omphys; COMSOL builds it from two blocks).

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

| | COMSOL 6.4 | Omphys |
| --- | --- | --- |
| Element | Lagrange P2 (default of Heat Transfer) | Lagrange P2 (`discretization: {degree: 2}`); variants in P1 |
| Meshes | automatic sizes Normal, Fine, Finer, Extra fine: 862, 1483, 4093, 17463 tetrahedra | Gmsh, `max_size` 4 mm: 4158 tetrahedra (`model.yaml`); variants 2 mm (30740) and 1 mm (231905) |
| Stationary solver | direct, default tolerance (linear problem) | direct (MUMPS) |
| Time scheme | BDF (variable order and step), relative tolerance 1e-6, steps forced to the output times (`tstepsbdf = strict`) | Crank-Nicolson, Δt = 1 s, starting with 4 backward-Euler half steps |
| Boundary heat flow | `ht.ntflux` integrated over the faces | consistent (residual) flow in `manifest.json` |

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

## Reference values (COMSOL)

Stationary, finest mesh (Extra fine) and the change from the Finer mesh, which bounds
COMSOL's own discretisation error:

| Quantity | COMSOL (Extra fine) | Finer − Extra fine |
| --- | --- | --- |
| T at `copper_centre` | 360.0542 K | −0.009 K |
| T at `plate_middle` | 321.5901 K | +0.0002 K |
| T at `near_cold_face` | 300.1609 K | +0.00005 K |
| T at `top_far` | 327.9564 K | +0.0005 K |
| T max | 360.6914 K | −0.009 K |
| Heat flow `cold` | 15.5809 W | +0.0001 W |
| Heat flow `top` | 4.4191 W | −0.0001 W |
| Sum of flows | 20.0000 W (= source) | |

Transient at 300 s (Extra fine): `copper_centre` 341.6929 K, `plate_middle` 310.3322 K,
`near_cold_face` 297.1611 K, `top_far` 314.4713 K, `cold` 8.8798 W, `top` 2.9086 W. With
the default relative tolerance (1e-2) COMSOL's transient varied by 0.7 K between meshes;
at 1e-6 the values converge monotonically with the mesh.

## Result

Measured on 2026-12-08 (Omphys `main` with the consistent boundary flow, PR #34; WSL2,
dolfinx 0.11.0, one process). `run_variants.sh` runs `model.yaml` and five variants;
`compare.py` reads the manifests and writes the full table to
[`comparison.md`](comparison.md) and `comparison.csv`. Reference: COMSOL Extra fine;
"COMSOL spread" is COMSOL Finer minus Extra fine.

| Run | Element | Mesh (`max_size`) | Tetrahedra | Unknowns | Δt | Run time |
| --- | --- | --- | --- | --- | --- | --- |
| `heat_plate_comsol` (`model.yaml`) | P2 | 4 mm | 4158 | 15302 | 1 s | 6.5 s |
| `p2_h4_dt05` | P2 | 4 mm | 4158 | 15302 | 0.5 s | 8.6 s |
| `p2_h2` | P2 | 2 mm | 30740 | 96874 | 1 s | 35 s |
| `p1_h4` | P1 | 4 mm | 4158 | 2476 | 1 s | 2.7 s |
| `p1_h2` | P1 | 2 mm | 30740 | 13846 | 1 s | 6.9 s |
| `p1_h1` | P1 | 1 mm | 231905 | 89746 | 1 s | 54 s |

Run time is `elapsed_s` of the manifest (mesh, stationary and 300 or 600 transient steps).

### Confirmed (measured)

Stationary, Omphys − COMSOL:

| Run | T max (K) | Heat flow `cold` (W) | Heat flow `top` (W) | `cold` + `top` (W) |
| --- | --- | --- | --- | --- |
| COMSOL Extra fine (value) | 360.6914 | 15.58092 | 4.41908 | 20.00000 |
| COMSOL spread | −0.0087 | +0.00009 | −0.00009 | |
| Omphys P2, 4 mm | −0.0065 | +0.00008 | −0.00008 | 20.00000 (error 1e-11) |
| Omphys P2, 2 mm | +0.0031 | −0.00003 | +0.00003 | 20.00000 (error 2e-11) |
| Omphys P1, 4 mm | −0.128 | +0.00088 | −0.00088 | 20.00000 |
| Omphys P1, 2 mm | −0.060 | +0.00049 | −0.00049 | 20.00000 |
| Omphys P1, 1 mm | −0.016 | +0.00014 | −0.00014 | 20.00000 |

- **The energy balance closes to round-off** in every run: the consistent (residual) flows
  add up to the 20 W source within 1e-10 W (the first run of 2026-12-08, with the flow from
  the gradient, summed 20.03 W).
- **The boundary flows agree with COMSOL within COMSOL's own mesh spread** (≤ 9e-5 W,
  relative 2e-5) already in P2 on the 4 mm mesh; P1 converges to the same values as the
  mesh is refined (error 0.00088 → 0.00049 → 0.00014 W).
- **Largest temperature:** both codes approach the limit from below as the mesh is refined
  (COMSOL 360.645, 360.665, 360.683, 360.691 K; Omphys P2 360.685 → 360.694 K; P1
  360.563 → 360.631 → 360.676 K). Omphys P2 at 2 mm lies 0.003 K above COMSOL Extra fine,
  within COMSOL's own spread (0.009 K); the converged value is probably about 360.695 K
  (estimate, not measured). Smallest temperature: 293.15 K in both (the cold face).

Transient, heat flow at the end of the warm-up. With Crank-Nicolson Omphys reports the mean
flow over the last step at its middle (299.5 s; 299.75 s with Δt 0.5 s); COMSOL's table
(every 30 s) is interpolated to that instant with the quadratic through the last three
outputs (interpolation error about 5e-5 W, from comparing with cubic and quartic fits):

| Run | `cold` Omphys (W) | `cold` COMSOL (W) | Rel. error | `top` Omphys (W) | `top` COMSOL (W) | Rel. error |
| --- | --- | --- | --- | --- | --- | --- |
| P2, 4 mm, Δt 1 s | 8.86713 | 8.86757 | −4.9e-5 | 2.90565 | 2.90585 | −7.0e-5 |
| P2, 4 mm, Δt 0.5 s | 8.87333 | 8.87370 | −4.2e-5 | 2.90705 | 2.90724 | −6.5e-5 |
| P2, 2 mm, Δt 1 s | 8.86684 | 8.86757 | −8.2e-5 | 2.90571 | 2.90585 | −5.1e-5 |
| P1, 1 mm, Δt 1 s | 8.86734 | 8.86757 | −2.5e-5 | 2.90567 | 2.90585 | −6.3e-5 |

The transient flows agree to better than 1e-4 (relative); COMSOL's own mesh spread there is
2.6e-4 W (`cold`) and 4.6e-5 W (`top`). An offset of about −2e-4 W in `top` does not change
with the Omphys mesh nor with Δt, so it is not Omphys discretisation error; its cause is not
established (supposition: COMSOL's BDF time error on the derived boundary flux, plus the
table interpolation).

### Pending

- **Point and line temperatures** (the four points and the line y = 10 mm, z = 5 mm,
  stationary and every 30 s in the transient) need probes in Omphys (`probes:` in the YAML,
  being implemented). `compare.py` has the hook (`probe_rows`); until then this part is not
  compared.
- The transient largest temperature is not compared: COMSOL's table has no transient
  extremes (Omphys P2, 4 mm: 342.295 K at 300 s).
- Transient flows at the intermediate output times: the manifest reports the flows only at
  the end of the study.

## Regenerate

COMSOL (Windows, licence with the Heat Transfer Module, about 3 minutes):

```bat
cd benchmarks\validation\heat_plate_comsol\reference\comsol
"C:\Program Files\COMSOL\COMSOL64\Multiphysics\bin\win64\comsolcompile.exe" HeatPlate.java
"C:\Program Files\COMSOL\COMSOL64\Multiphysics\bin\win64\comsolbatch.exe" -inputfile HeatPlate.class -outputfile heat_plate.mph
```

COMSOL's default security settings forbid a Java class to read environment variables or
write files, so the script stores its numbers in COMSOL tables and saves them with
COMSOL's table export to `results/` (the folder must exist). The `.mph` file is not kept in
the repository (15 MB, and it carries the licence number); the script rebuilds it.

Omphys (FEM environment):

```bash
python benchmarks/validation/heat_plate_comsol/make_step.py      # plate.step
omphys run benchmarks/validation/heat_plate_comsol/model.yaml   # the main run only
bash benchmarks/validation/heat_plate_comsol/run_variants.sh    # all runs, then compare.py
```

`compare.py` needs only Python (no FEM stack): `python compare.py [RUN_DIR ...]` compares
the given result folders, or every `results/*/manifest.json` of the case.
