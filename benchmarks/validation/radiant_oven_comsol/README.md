# Radiant oven (surface-to-surface radiation, COMSOL 6.4)

- **Reference:** COMSOL Multiphysics 6.4 (Heat Transfer Module, *Surface-to-Surface
  Radiation* with the multiphysics coupling), built by `reference/comsol/RadiantOven.java`;
  tables in `reference/comsol/results/`.
- **Question:** does Omphys's surface-to-surface radiation (ADR 0022, one patch per
  facet) give the same temperatures and boundary heat flows as COMSOL on a small closed
  cavity with constant emissivities, at steady state and while it warms up? (ADR 0022,
  test 13.)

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
comsolcompile RadiantOvenTransient.java
comsolbatch -inputfile RadiantOvenTransient.class -nosave
# Omphys (FEM environment, from the repository root)
python benchmarks/validation/radiant_oven_comsol/compare.py
python benchmarks/validation/radiant_oven_comsol/compare_transient.py   # about 12 min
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

## Transient: warming up

The model of `examples/thermal/radiant_oven/warm_up.yaml`: the same oven with density
and heat capacity (firebrick 2000 kg/m³ and 1000 J/(kg·K), steel 7850 and 475, ceramic
2400 and 900), everything at 20 °C when the heater is switched on, followed for 2 h. In
that time the heater goes from 293 to 617 K and the load's centre to 372 K (still far
from the 510 K of the steady state).

| | COMSOL 6.4 | Omphys |
|---|---|---|
| Meshes | as above: 10 / 5 / 2.5 mm | as above: 10 / 5 / 2.5 mm |
| Time scheme | BDF, steps forced to the outputs; relative tolerance 1e-6 (and 1e-4 on 2.5 mm, for the time error) | Crank-Nicolson, Δt = 30 s (and 15 s on 2.5 mm), exact irradiation at both time levels |
| Outputs | every 900 s, and 7185 s, 7192.5 s | every 900 s; boundary flows as the mean over the last step, at its middle (7185 or 7192.5 s) |

Table: `comparison_transient.md` (written by `compare_transient.py`, measured 09/12/2026;
temperatures at the six points every 15 min, boundary flows at the end, net radiation at
7200 s). The reference is COMSOL's 2.5 mm mesh with tolerance 1e-6.

- **Temperatures:** Omphys on 2.5 mm (30 or 15 s steps) is within 0.012 K of COMSOL at
  every point and time (for instance, at 7200 s heater 616.515 / 616.511 K, load centre
  371.643 / 371.637 K, wall top 459.401 / 459.398 K). COMSOL's own spread: up to
  0.033 K between its meshes and 0.19 K between tolerances 1e-6 and 1e-4.
- **Heat flows:** every boundary within 0.06 W/m (heater 1928.22 / 1928.28 W/m at 7185 s,
  load −322.57 / −322.57 W/m); net radiation at 7200 s within 0.06 W/m. COMSOL's own
  spread: 0.14 W/m between meshes, 1.3 W/m between tolerances.
- **Omphys on 10 mm** (the integration test): within 0.06 K except the middle of the top
  wall, 0.23 K low at 7200 s (Omphys moves by the same 0.23 K from 10 to 5 mm there;
  COMSOL's 10 mm mesh is within 0.02 K everywhere: the difference is Omphys's own
  discretisation error on that mesh, as in the stationary case, 0.21 K at the same
  point); flows within 0.14 W/m.
- **Accepted:** on 2.5 mm the difference is well inside COMSOL's own spread.

The integration test `modules/heat/tests/integration/test_heat_surface_to_surface_comsol.py`
runs `warm_up.yaml` (10 mm, 30 s; about 35 s serial) against `transient.csv`, with about
twice the differences measured on that mesh as tolerances; it passes serial and with
`mpirun -n 2`.
