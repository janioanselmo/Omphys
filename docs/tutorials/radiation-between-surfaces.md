# Radiation between surfaces (a radiant oven)

In this tutorial you model a small oven in which a heater plate warms a load by
radiation only, across a cavity that is not meshed. You will read the model block by
block, check it, run it, read the radiation balance from the manifest, and see how
the result is verified against analytical cases and COMSOL.

The model is `examples/thermal/radiant_oven/model.yaml` in the repository. The
condition used is `surface_to_surface` of heat transfer (ADR 0022); the step-by-step
guide for your own models is
[Model radiation between surfaces](../how-to/model-radiation-between-surfaces.md), and
every key is in the [model-file reference](../reference/model-file.md)
(*Surface-to-surface radiation*).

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

## 5. How it is verified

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

**Comparison with COMSOL 6.4** is in `benchmarks/validation/radiant_oven_comsol`, on
this same oven (quadratic elements in both codes; hemicube view factors in COMSOL,
exact 2D factors in Omphys). From its README and `comparison.md`, measured on
09/12/2026:

| quantity | COMSOL finest | Omphys 2.5 mm |
|---|---|---|
| heater centre temperature | 650.462 K | 650.475 K |
| load centre temperature | 509.625 K | 509.637 K |
| wall top, mid-point temperature | 514.570 K | 514.588 K |
| heat flow, heater surface | 1999.99 W/m | 2000.00 W/m |
| heat flow, load surface | −0.00 W/m | −0.00 W/m |

The temperatures differ by at most 0.02 K, while COMSOL itself moves by up to 0.04 K
between its 5 and 2.5 mm meshes; every boundary heat flow agrees within 0.07 W/m
(0.01 %). Newton takes 7 to 8 iterations. The difference is inside the reference's
own mesh dispersion. To repeat it:

```bash
python benchmarks/validation/radiant_oven_comsol/compare.py
```

## Next steps

- Your own enclosure, an opening to the outside (`ambient_temperature`), several
  enclosures, or a transient study:
  [Model radiation between surfaces](../how-to/model-radiation-between-surfaces.md).
- The theory of heat transfer: [Heat transfer](../theory/heat-transfer.md).
