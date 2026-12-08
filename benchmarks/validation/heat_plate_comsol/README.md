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
| Element | Lagrange P2 (default of Heat Transfer) | Lagrange P2 (`discretization: {degree: 2}`) |
| Meshes | automatic sizes Normal, Fine, Finer, Extra fine: 862, 1483, 4093, 17463 tetrahedra | Gmsh, `max_size` 4 mm: 4158 tetrahedra |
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

(To be filled in once Omphys writes probes: comparison script `compare.py`.)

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
python benchmarks/validation/heat_plate_comsol/make_step.py
omphys run benchmarks/validation/heat_plate_comsol/model.yaml
```
