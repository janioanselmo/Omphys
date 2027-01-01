# Radiation between surfaces (a radiant oven)

In this tutorial you model a small oven in which a heater plate warms a load by
radiation only, across a cavity that is not meshed. You will read the model block by
block, check it, run it, read the radiation balance from the manifest, follow the oven
as it warms up from cold, and see how the result is verified against analytical cases
and an independent reference solution.

The model is `examples/thermal/radiant_oven/model.yaml` in the repository. The
condition used is `surface_to_surface` of heat transfer (ADR 0022); the step-by-step
guide for your own models is
[Model radiation between surfaces](../how-to/model-radiation-between-surfaces.md), and
every key is in the model-file reference
([Surface-to-surface radiation](../reference/model-physics.md#surface-to-surface-radiation)).

## What you need

- Omphys with the `omphys-heat` module and the FEM engine, with Gmsh
  ([Getting started](getting-started.md)).
- Optionally [ParaView](https://www.paraview.org/) to look at the temperature.

Run every command from the repository root.

## What you will build

A 2D cross-section, per metre of depth: firebrick walls 20 mm thick around a 400 mm
square cavity, a steel heater plate near the top that produces 2 kW per metre, and a
ceramic load near the bottom. The heater, the load and the inner faces of the walls
form one closed radiation enclosure: every surface exchanges radiation with every
surface it sees. The outside of the walls loses heat to air at 20 °C by convection.

The geometry is a STEP file with three named faces. Write it once with:

```bash
python examples/thermal/radiant_oven/make_step.py   # writes oven.step (needs Gmsh)
```

## 1. Read the model

### Geometry

```yaml
geometry:
  space: 2d
  regions: [walls, heater, load]
  boundaries: [heater_surface, load_surface, wall_top, wall_bottom, wall_left, wall_right,
               outside_top, outside_bottom, outside_left, outside_right]
  source:
    cad: oven.step                # millimetres in the file; Omphys converts to metres
    regions: {walls: Walls, heater: Heater, load: Load}
    boundaries:
      heater_surface: {box: [[-100 mm, 120 mm], [100 mm, 140 mm]]}
      load_surface: {box: [[-80 mm, -150 mm], [80 mm, -90 mm]]}
      wall_top: {line: {y: 200 mm}}
      ...
      outside_top: {line: {y: 220 mm}}
      ...
```

Only the solids are meshed: walls, heater and load. The cavity between them is a
transparent medium (vacuum, or a gas whose absorption is negligible), so it has no
region. Each radiating boundary gets a name: the heater's and load's outlines are
picked with a box around each part, the inner wall faces (at ±200 mm) and the outer
ones (at ±220 mm) with a line.

### Materials

```yaml
materials:
  firebrick: {regions: walls, properties: {thermal_conductivity: 0.5 W/(m*K)}}
  steel: {regions: heater, properties: {thermal_conductivity: 20 W/(m*K)}}
  ceramic: {regions: load, properties: {thermal_conductivity: 1.5 W/(m*K)}}
```

A stationary study needs only the conductivity. The values are illustrative.

### Physics

```yaml
physics:
  heat:
    type: heat_transfer
    discretization:
      degree: 2
      # surface_to_surface: {patches: {size: 50 mm}}
    sources:
      - {type: heat_source, regions: heater, power_density: 5e5 W/m^3}   # 2 kW per metre
    boundary_conditions:
      - {type: surface_to_surface, boundaries: heater_surface, emissivity: 0.85}
      - {type: surface_to_surface, boundaries: load_surface, emissivity: 0.7}
      - type: surface_to_surface
        boundaries: [wall_top, wall_bottom, wall_left, wall_right]
        emissivity: 0.6
      - type: convection
        boundaries: [outside_top, outside_bottom, outside_left, outside_right]
        heat_transfer_coefficient: 10 W/(m^2*K)
        external_temperature: 20 degC
```

- The heater plate (200 mm × 20 mm) with 5 × 10⁵ W/m³ produces 2 kW per metre.
- Each `surface_to_surface` condition makes its boundaries grey, diffuse and opaque,
  with the given `emissivity`. All three conditions share the enclosure `default`, so
  heater, load and inner walls see each other.
- None of them has `ambient_temperature`: the enclosure is *closed*. Omphys checks
  that the other surfaces cover each surface's whole view (98 %, `closure_tolerance`)
  and stops the run, naming the surface, if they do not.
- The default `patches: facets` makes the irradiation uniform per boundary facet, so
  it varies along each surface: the top of the load, facing the heater, receives more
  than its sides. For large meshes the commented line groups the facets into patches
  of about 50 mm.
- The outer faces lose heat by `convection`: they carry the 2 kW per metre to the air.

The study is a single `stationary` step. The radiation is nonlinear (T⁴), so the
run uses Newton's method with the exact Jacobian.

## 2. Check the model

```bash
omphys validate examples/thermal/radiant_oven/model.yaml
```

This reads the YAML, converts the units to SI and checks the cross-references
(regions, boundaries, materials) without the FEM engine.

## 3. Run it

```bash
omphys run examples/thermal/radiant_oven/model.yaml
```

For each enclosure the run prints a summary: the patches, the view factor time and
whether the factors came from the cache, the corrections made to the factors and the
radiosity solves. The same summary goes to `manifest.json` under `engine.nonlocal`.
The view factors are saved in `results/radiant_oven/cache/`; a second run with the
same radiating geometry and settings reads them instead of computing them again.

## 4. Read the manifest

Per boundary, `manifest.json` gives `net_radiation` (W/m here, per metre of depth in
plane 2D) and the consistent `heat_flow`. At steady state the energy balance shows:

- the load is heated by radiation only, so its net radiation sums to zero;
- the heater's net radiation equals its 2 kW per metre;
- the cavity is a closed enclosure, so the net radiation of all its surfaces sums to
  zero;
- `heat_flow` on the outer walls carries the 2 kW per metre to the air.

In ParaView (reader *XDMF Reader*, the Xdmf3 one) colour by `temperature`: the
load is hotter on its top, which faces the heater, than on its bottom.

## 5. Follow the warm-up

The steady state takes hours to reach. `examples/thermal/radiant_oven/warm_up.yaml` is
the same oven switched on cold and followed for two hours. It adds three things to
`model.yaml`:

```yaml
materials:
  firebrick:
    regions: walls
    properties:
      thermal_conductivity: 0.5 W/(m*K)
      density: 2000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
  # steel: 7850 kg/m^3, 475 J/(kg*K); ceramic: 2400 kg/m^3, 900 J/(kg*K)

probes:
  heater_centre: {point: [0 mm, 130 mm]}
  load_centre: {point: [0 mm, -120 mm]}
  ...

physics:
  heat:
    ...
    initial: {temperature: 20 degC}

studies:
  warm_up:
    steps:
      - type: transient
        span: {end: 2 h, step: 30 s}
        scheme: crank_nicolson
        output_every: 30          # every 15 min
```

- A transient study needs `density` and `heat_capacity` in every region.
- `initial` starts everything at 20 °C; the heater's 2 kW per metre is on from t = 0.
- In each step the radiation enters both time levels of Crank-Nicolson, and Newton's
  method uses the exact Jacobian (about two iterations per step here). The view factors
  are computed once, before the first step.
- The `probes` sample the temperature at six points at every output instant.

Run it:

```bash
omphys run examples/thermal/radiant_oven/warm_up.yaml
```

It takes 240 steps (22 s on one process on the machine where this tutorial was
written). The probe values are in
`examples/thermal/radiant_oven/results/radiant_oven_warm_up/warm_up_heat_probes.csv`;
some of them, from that run:

| time | heater centre | load top | load centre | load bottom | wall top, middle |
|---|---|---|---|---|---|
| 0 | 293.15 K | 293.15 K | 293.15 K | 293.15 K | 293.15 K |
| 15 min | 405.51 K | 296.90 K | 293.74 K | 293.45 K | 297.09 K |
| 30 min | 491.87 K | 306.73 K | 297.10 K | 295.45 K | 313.14 K |
| 1 h | 577.96 K | 337.25 K | 315.17 K | 309.58 K | 373.39 K |
| 1 h 30 min | 604.87 K | 369.50 K | 342.52 K | 334.39 K | 427.65 K |
| 2 h | 616.47 K | 399.56 K | 371.65 K | 362.02 K | 459.26 K |

The heater, light and holding the source, rises fastest: 578 K after an hour and 616 K
after two (650 K at steady state). The load, heated only by what the heater and the
walls radiate to it, is still at 372 K after two hours, far from the 510 K of the steady
state. Its top, which
faces the heater, leads its bottom by about 37 K.

At the end the manifest gives, per boundary, `heat_flow` as the mean over the last step
(reported at its middle, 7185 s) and `net_radiation` at 7200 s:

```text
heat.heat_flow through heater_surface: 1928.27 W/m at t = 7185 s
heat.heat_flow through load_surface: -322.578 W/m at t = 7185 s
heat.net_radiation through heater_surface: 1928.53 W/m at t = 7200 s
heat.net_radiation through load_surface: -322.315 W/m at t = 7200 s
...
net radiation sums to 4.38e-12
```

The heater still keeps about 72 W per metre of its 2 kW (it is still warming), and the
load absorbs 322 W per metre, which is stored in it: the load has no other way in or
out. The net radiation of the closed cavity still sums to zero (4.4e-12 W/m).

## 6. How it is verified

**Analytical and convergence tests** live in
`modules/heat/tests/integration/test_heat_surface_to_surface.py`, among them:

- parallel strips that approach infinite plates, and strips open to the ambient;
- concentric surfaces at fixed temperatures, and a heated rod in a cooled shell
  (conduction and radiation together);
- a three-surface duct with a reradiating wall;
- one large patch per boundary reproduces the lumped (textbook) enclosure, and facet
  patches conserve energy and converge with the mesh;
- the exact Jacobian converges quadratically to the same answer;
- in time, a rod cooling by radiation follows the lumped ODE at second order, also
  with an adaptive step; the view factor cache is hit on a second run.

**Comparison with an independent reference solution** is in
`benchmarks/validation/radiant_oven_reference`, on this same oven (quadratic elements in
both codes; hemicube view factors in the reference, crossed strings and rays in Omphys).
Cross-checks against an independent reference solution are run internally; the
repository publishes only relative differences. From its README and `comparison.md`,
measured on 28/12/2026, the difference Omphys (2.5 mm) − reference (finest mesh) is:

| quantity | Omphys − reference |
|---|---|
| heater centre temperature | +0.010 K |
| load centre temperature | +0.012 K |
| wall top, mid-point temperature | +0.007 K |
| heat flow, heater surface | +0.01 W/m |
| heat flow, load surface | 0.00 W/m |

The temperatures differ by at most 0.012 K, while the reference itself moves by up to
0.04 K between its 5 and 2.5 mm meshes; every boundary heat flow agrees within 0.05 W/m
(0.01 %). Newton takes 7 to 8 iterations. The difference is inside the reference's
own mesh dispersion.

The warm-up of section 5 is compared too (`comparison_transient.md`, measured on
28/12/2026; the reference with BDF steps at relative tolerance 1e-6, Omphys with
Crank-Nicolson steps of 30 s), at 2 h, against the reference on its 2.5 mm mesh:

| quantity | Omphys 2.5 mm − reference | Omphys 10 mm − reference |
|---|---|---|
| heater centre temperature | +0.000 K | −0.040 K |
| load centre temperature | +0.007 K | +0.017 K |
| wall top, mid-point temperature | −0.009 K | −0.135 K |
| heat flow, heater surface (7185 s) | −0.06 W/m | 0.00 W/m |
| heat flow, load surface (7185 s) | 0.00 W/m | −0.01 W/m |

On the 2.5 mm mesh the two codes agree within 0.009 K at six points every 15 minutes
and within 0.06 W/m on every boundary, while the reference itself moves by up to
0.19 K and 1.3 W/m between time tolerances 1e-6 and 1e-4. The 10 mm mesh of the example
is 0.14 K low at the middle of the top wall (its own mesh error there); the integration
test `test_heat_surface_to_surface_reference.py` runs the example on it against the
reference table. The reference tables are private (not in git); with them in place, the
comparisons are repeated with:

```bash
python benchmarks/validation/radiant_oven_reference/compare.py
python benchmarks/validation/radiant_oven_reference/compare_transient.py
```

## Next steps

- Your own enclosure, an opening to the outside (`ambient_temperature`), several
  enclosures, or adaptive time steps:
  [Model radiation between surfaces](../how-to/model-radiation-between-surfaces.md).
- The theory of heat transfer: [Heat transfer](../theory/heat-transfer.md).
