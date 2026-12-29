# Radiant oven (surface-to-surface radiation, reference solution)

- **Reference:** an independent reference solution computed internally by the maintainers
  with a commercial finite-element code (surface-to-surface radiation coupled to heat
  conduction); its tables are private, `reference/stationary.local.csv` and
  `reference/transient.local.csv` (git-ignored, not distributed). This repository
  publishes only Omphys's values, the differences Omphys − reference (absolute and
  relative) and the reference's own mesh spread.
- **Question:** does Omphys's surface-to-surface radiation (ADR 0022, one patch per
  facet) give the same temperatures and boundary heat flows as the reference on a small
  closed cavity with constant emissivities, at steady state and while it warms up? (ADR
  0022, test 13.)

## Problem

The model of `examples/thermal/radiant_oven` (2D planar, per metre of depth):

- firebrick walls (k = 0.5 W/(m·K)) between the squares [-0.22, 0.22]² m and
  [-0.2, 0.2]² m; steel heater (k = 20) [-0.1, 0.1] × [0.12, 0.14] m with 5e5 W/m³
  (2 kW/m); ceramic load (k = 1.5) [-0.08, 0.08] × [-0.15, -0.09] m;
- heater, load and inner wall faces: one closed grey diffuse enclosure, emissivity 0.85,
  0.7 and 0.6; the cavity gas is transparent (not meshed);
- outer faces: convection, h = 10 W/(m²·K) to 20 °C; stationary study.

## Settings

| | Reference | Omphys |
|---|---|---|
| Element degree | quadratic | P2 |
| Meshes | triangles, maximum size 10 / 5 / 2.5 mm (reference meshes 0–2, coarsest to finest) | Gmsh, `max_size` 10 / 5 / 2.5 mm |
| View factors | its own approximation | `auto` (crossed strings, exact in 2D, times the visibility of 16 rays per pair) |
| Irradiation | per mesh node | one patch per boundary facet |
| Solver | its default stationary solver | Newton, exact Jacobian |

## Run

```bash
# Omphys (FEM environment, from the repository root); needs the private reference tables
python benchmarks/validation/radiant_oven_reference/compare.py
python benchmarks/validation/radiant_oven_reference/compare_transient.py   # about 12 min
```

Without `reference/*.local.csv` the scripts stop with a message: the reference tables
are private and not distributed.

## Result

Table: `comparison.md` (written by `compare.py`, measured 28/12/2026, after the correction of
the rays between flat facets, note in ADR 0022; differences from the
reference's finest mesh).

- **Temperatures:** on the 2.5 mm mesh Omphys and the reference's finest mesh differ by
  at most 0.012 K (heater 650.472 K, +0.010 K; wall top 514.577 K, +0.007 K; load centre
  509.637 K, +0.012 K). The reference itself moves by up to 0.04 K between its 5 and
  2.5 mm meshes.
- **Heat flows:** every boundary within 0.05 W/m (0.01 %); heater 2000.00 W/m (the source),
  load net 0 in both codes. The reference's own spread between meshes: up to 0.27 W/m.
- **Newton:** 7 to 8 iterations, quadratic (exact Jacobian).
- **Accepted:** the difference is inside the reference's own mesh dispersion, as in
  `heat_plate_reference`. The two approximations of the view factors leave no visible bias at
  this resolution. Before the correction the largest difference was 0.018 K (wall top).

## Transient: warming up

The model of `examples/thermal/radiant_oven/warm_up.yaml`: the same oven with density
and heat capacity (firebrick 2000 kg/m³ and 1000 J/(kg·K), steel 7850 and 475, ceramic
2400 and 900), everything at 20 °C when the heater is switched on, followed for 2 h. In
that time Omphys's heater goes from 293 to 617 K and the load's centre to 372 K (still
far from the 510 K of the steady state).

| | Reference | Omphys |
|---|---|---|
| Meshes | as above: 10 / 5 / 2.5 mm | as above: 10 / 5 / 2.5 mm |
| Time scheme | BDF, steps forced to the outputs; relative tolerance 1e-6 (and 1e-4 on 2.5 mm, for the time error) | Crank-Nicolson, Δt = 30 s (and 15 s on 2.5 mm), exact irradiation at both time levels |
| Outputs | every 900 s, and 7185 s, 7192.5 s | every 900 s; boundary flows as the mean over the last step, at its middle (7185 or 7192.5 s) |

Table: `comparison_transient.md` (written by `compare_transient.py`, measured 28/12/2026;
temperatures at the six points every 15 min, boundary flows at the end, net radiation at
7200 s). The reference is its 2.5 mm mesh with tolerance 1e-6.

- **Temperatures:** Omphys on 2.5 mm (30 or 15 s steps) is within 0.009 K of the
  reference at every point and time (for instance, at 7200 s heater 616.512 K, load
  centre 371.643 K, wall top 459.389 K, each within 0.009 K). The reference's own
  spread: up to 0.033 K between its meshes and 0.19 K between tolerances 1e-6 and 1e-4.
- **Heat flows:** every boundary within 0.06 W/m (heater 1928.22 W/m at 7185 s, −0.06 W/m;
  load −322.56 W/m, 0.00 W/m); net radiation at 7200 s within 0.06 W/m. The reference's
  own spread: 0.14 W/m between meshes, 1.3 W/m between tolerances.
- **Omphys on 10 mm** (the integration test): within 0.04 K except the middle of the top
  wall, 0.14 K low at 7200 s (Omphys moves by 0.13 K from 10 to 2.5 mm there; the
  reference's 10 mm mesh is within 0.02 K everywhere: the difference is Omphys's own
  discretisation error on that mesh, as in the stationary case, 0.13 K at the same
  point); flows within 0.22 W/m.
- **Accepted:** on 2.5 mm the difference is well inside the reference's own spread.

The integration test `modules/heat/tests/integration/test_heat_surface_to_surface_reference.py`
runs `warm_up.yaml` (10 mm, 30 s; about 35 s serial) against `transient.local.csv`, with
tolerances above the differences measured on that mesh; it passes serial and with
`mpirun -n 2`, and skips where the private tables are absent (as in CI).
