# Radiant oven (surface-to-surface radiation, COMSOL 6.4)

- **Reference:** COMSOL Multiphysics 6.4 (Heat Transfer Module, *Surface-to-Surface
  Radiation* with the multiphysics coupling), built by `reference/comsol/RadiantOven.java`;
  tables in `reference/comsol/results/`.
- **Question:** does Omphys's surface-to-surface radiation (ADR 0022, one patch per
  facet) give the same temperatures and boundary heat flows as COMSOL on a small closed
  cavity with constant emissivities? (ADR 0022, test 13.)

## Problem

The model of `examples/thermal/radiant_oven` (2D planar, per metre of depth):

- firebrick walls (k = 0.5 W/(m·K)) between the squares [-0.22, 0.22]² m and
  [-0.2, 0.2]² m; steel heater (k = 20) [-0.1, 0.1] × [0.12, 0.14] m with 5e5 W/m³
  (2 kW/m); ceramic load (k = 1.5) [-0.08, 0.08] × [-0.15, -0.09] m;
- heater, load and inner wall faces: one closed grey diffuse enclosure, emissivity 0.85,
  0.7 and 0.6; the cavity gas is transparent (not meshed in Omphys; the void in COMSOL);
- outer faces: convection, h = 10 W/(m²·K) to 20 °C; stationary study.

## Settings in each code

| | COMSOL 6.4 | Omphys |
|---|---|---|
| Element degree | quadratic | P2 |
| Meshes | FreeTri, hmax 10 / 5 / 2.5 mm (4 350 / 12 614 / 44 078 dofs) | Gmsh, `max_size` 10 / 5 / 2.5 mm |
| View factors | hemicube (default) | `auto` (exact in 2D: crossed strings with occlusion) |
| Irradiation | per mesh node | one patch per boundary facet |
| Solver | default (stationary, segregated) | Newton, exact Jacobian |

## Run

```bash
# COMSOL (Windows, from reference/comsol, which must hold results/)
comsolcompile RadiantOven.java
comsolbatch -inputfile RadiantOven.class -nosave
# Omphys (FEM environment, from the repository root)
python benchmarks/validation/radiant_oven_comsol/compare.py
```

## Result

Table: `comparison.md` (written by `compare.py`, measured 09/12/2026).

- **Temperatures:** on the 2.5 mm mesh Omphys and COMSOL's finest mesh differ by at most
  0.02 K (heater 650.475 / 650.462 K, wall top 514.588 / 514.570 K, load centre
  509.637 / 509.625 K). COMSOL itself moves by up to 0.04 K between its 5 and 2.5 mm meshes.
- **Heat flows:** every boundary within 0.07 W/m (0.01 %); heater 2000.00 W/m (the source),
  load net 0 in both codes. COMSOL's own spread between meshes: up to 0.23 W/m.
- **Newton:** 7 to 8 iterations, quadratic (exact Jacobian).
- **Accepted:** the difference is inside the reference's own mesh dispersion, as in
  `heat_plate_comsol`. Hemicube factors (COMSOL) against exact 2D factors (Omphys) leave no
  visible bias at this resolution.

The transient part of ADR 0022 test 13 is not in this case yet (time to follow).
