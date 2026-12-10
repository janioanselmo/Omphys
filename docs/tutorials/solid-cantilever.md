# A steel cantilever (solid mechanics)

In this tutorial you compute the deflection of a steel beam clamped at one end
and loaded at the other. You will read the model block by block, check it, run
it, read the tip deflection from a probe line and the support reaction from the
manifest, look at the deformed beam and the von Mises stress in ParaView, and
compare with beam theory.

The model is `examples/solid/cantilever/model.yaml` in the repository. The
physics comes from the module `omphys-solid`; its theory is in
[Solid mechanics](../theory/solid-mechanics.md).

## What you need

- Omphys with the `omphys-solid` module and the FEM engine
  ([Getting started](getting-started.md)).
- [ParaView](https://www.paraview.org/) to look at the result.

Run every command from the repository root.

## What you will build

A beam 2 m long and 100 mm high, in plane stress (a thin plate loaded in its
plane, per metre of depth). The left end is clamped; the right end carries
1 kN per metre of depth, downward. Euler-Bernoulli beam theory gives the tip
deflection, with $I = h^3/12 = 8.333\times10^{-5}$ m⁴/m:

$$
\delta = \frac{P L^3}{3 E I} = \frac{1000 \times 8}{3 \times 2\times10^{11} \times 8.333\times10^{-5}}
= 0.1600\ \text{mm},
$$

and the clamp must hold the load up: a reaction of +1000 N/m, with a bending
stress $\sigma = 6 P L / h^2 = 1.2$ MPa in the top and bottom fibres there.

## 1. Read the model

```yaml
schema_version: 1
name: cantilever
description: Steel cantilever, 2 m x 100 mm, plane stress, 1 kN/m at the free end.
```

The header: schema version, model name (it names the results folder) and free
text.

```yaml
geometry:
  space: 2d
  regions: [beam]
  boundaries: [clamped, tip]
  source:
    primitive: rectangle
    size: [2 m, 100 mm]
    sides: {clamped: xmin, tip: xmax}
  # The top and bottom faces are free (no condition).
```

A plane 2D rectangle, x along the beam and y across it. The left side is
`clamped`, the right side `tip`. In solid mechanics a side with no condition is
free (no traction).

```yaml
mesh:
  max_size: 25 mm
```

Four elements across the height. Gmsh builds triangles.

```yaml
materials:
  steel:
    regions: beam
    properties:
      youngs_modulus: 200 GPa       # structural steel, typical value
      poissons_ratio: 0.3
```

Linear isotropic elasticity needs Young's modulus (Pa) and Poisson's ratio
(dimensionless, below 0.5). `density` is needed only for `gravity`.

```yaml
physics:
  solid:
    type: solid_mechanics_plane_stress
    discretization: {degree: 2}
    boundary_conditions:
      - {type: fixed, boundaries: clamped}
      # 1 kN per metre of depth spread over the 100 mm end: 10 kPa, downward.
      - {type: traction, boundaries: tip, traction_y: -10 kPa}
```

- `solid_mechanics_plane_stress` is the plane stress physics; `solid_mechanics`
  on a `2d` model is plane strain, and on `3d` or `2d_axisymmetric` models the
  full or axisymmetric elasticity. The field is the displacement vector, in m.
- `discretization: {degree: 2}` asks for quadratic (P2) elements. Linear
  triangles are too stiff in bending ("locking"); see step 6.
- `fixed` clamps the left side (both components zero). `prescribed_displacement`
  would fix chosen components only.
- `traction` applies a force per area on the tip, by component, named after the
  model's coordinates (`traction_x`, `traction_y`). 1000 N/m over 0.1 m is
  10 kPa. The module also offers `pressure` (normal, positive pushes) and the
  sources `body_force` (`force_density_x`, ...) and `gravity` (`acceleration_x`, ...).

```yaml
studies:
  steady:
    steps:
      - type: stationary
```

A stationary step: the static equilibrium. Natural frequencies (`eigenfrequency` steps) and
vibrations (`dynamics: dynamic` with a transient step) are in
[Vibrations of steel parts](solid-vibrations.md).

```yaml
probes:
  axis: {line: {from: [0 m, 50 mm], to: [2 m, 50 mm], points: 11}}
```

11 points along the neutral axis, every 0.2 m.

## 2. Check the model

```bash
omphys validate examples/solid/cantilever/model.yaml
```

```text
ok  examples/solid/cantilever/model.yaml: model cantilever with 1 region(s), 1 physics, 1 study(ies)
```

## 3. Run it

```bash
omphys run examples/solid/cantilever/model.yaml
```

```text
ok  examples/solid/cantilever/model.yaml: 834 cells, 502 vertices
    solid: Lagrange P2 elements
    solid.displacement: -0.000160152 to 5.99807e-06 m
    solid.von_mises_stress: 9803.72 to 1.20707e+06 Pa
    solid.reaction_force_x through clamped: 5.96865e-08 N/m
    solid.reaction_force_x through tip: 0 N/m
    solid.reaction_force_y through clamped: 1000 N/m
    solid.reaction_force_y through tip: -1000 N/m
    solid.displacement at probe axis: x -3.25367e-12 to 8.98898e-12, y -0.00016015 to 1.22401e-25 m (11 points)
    results in examples/solid/cantilever/results/cantilever
```

- The displacement range covers both components. The most negative value,
  −0.160152 mm, is the downward deflection at the tip; the small positive one
  (6 µm) is the horizontal displacement of the upper fibre at the tip, as the
  section rotates.
- The von Mises stress peaks at 1.207 MPa, at the corners of the clamp.
- Reactions are reported per boundary and component, in N/m because the model
  is plane 2D (per metre of depth). A reaction is the force the surroundings
  exert on the body: +1000 N/m (upward) at the clamp, and −1000 N/m at the tip,
  the resultant of the load you applied.

## 4. Read the results

```text
examples/solid/cantilever/results/cantilever/
├── steady_solid.xdmf                     # mesh and displacement
├── steady_solid.h5
├── steady_solid_von_mises_stress.xdmf    # von Mises stress (Pa)
├── steady_solid_von_mises_stress.h5
├── steady_solid.bp, steady_solid_von_mises_stress.bp   # the P2 fields at full order (ADIOS2)
├── steady_solid_probes.csv
└── manifest.json
```

The probe file gives both components along the axis (abridged):

```text
time [s],probe,index,x [m],y [m],displacement[0] [m],displacement[1] [m]
0.0,axis,0,0.0,0.05,1.6241839225753478e-24,1.2240087028302287e-25
0.0,axis,5,1.0,0.05,4.135193082051621e-12,-5.006924269262769e-05
0.0,axis,10,2.0,0.05,-3.2536667378685117e-12,-0.00016014977369634693
```

On the neutral axis the horizontal displacement is zero (1e-12 m is
round-off), and the deflection at the tip is −0.160150 mm. The manifest holds
the reactions with every digit:

```json
{"name": "reaction_force_y", "boundary": "clamped", "unit": "N/m", "value": 1000.0000007875495},
{"name": "reaction_force_y", "boundary": "tip", "unit": "N/m", "value": -1000.0}
```

## 5. Open it in ParaView

1. *File → Open*, choose `steady_solid.xdmf` with the *Xdmf3 Reader S* (not
   the plain *XDMF Reader*, which crashes on these files). *Apply*.
2. *Filters → Warp By Vector* on `displacement`, with a scale factor of about
   1000: the beam bends down, with zero slope at the clamp.
3. Open `steady_solid_von_mises_stress.xdmf` the same way and colour by
   `von_mises_stress`: the stress grows linearly from the tip to the clamp, is
   zero on the neutral axis and largest in the top and bottom fibres.

The XDMF files hold the fields interpolated on the mesh vertices; the `.bp`
files keep the quadratic fields at full order (open the `.bp` folder in ParaView and pick
the *ADIOS2VTXReader*; see [Run a model](../how-to/run-a-model.md)).

## 6. How it is verified

The computed tip deflection, 0.160150 mm, is 0.09 % above Euler-Bernoulli's
0.1600 mm. The difference is physical: Euler-Bernoulli ignores shear, and
Timoshenko's shear term $P L / (\kappa G h)$, with $\kappa = 5/6$ and
$G = E / (2(1+\nu))$, adds 0.0003 mm. At mid-span, Euler-Bernoulli gives
$P x^2 (3L - x) / (6 E I) = 0.0500$ mm at $x = 1$ m; the probe reads
0.05007 mm. The reactions balance the load to 1e-9 relative.

Change `degree: 2` to `degree: 1` and run again: the tip deflection comes out
about 8 % smaller. Linear triangles lock in bending; refining helps slowly
(−32 %, −7.6 %, −2.1 % in the module's tests), P2 removes the problem.

The module's integration tests (`modules/solid/tests/integration/`), serial and
with `mpirun -n 2`:

- `test_solid_analytic.py`: this cantilever against Euler-Bernoulli (P2 within
  +0.06 % to +0.10 %), a bar in tension (displacement, stress and reaction
  exact to 1e-9 with P1, also with pressure), a block under its own weight
  (reaction ρgV), and Lamé's thick cylinder under internal pressure, in
  axisymmetric and 3D models.
- `test_solid_mms.py`: manufactured solutions, with L2 rates about 2 (P1) and
  3 (P2) in plane strain, plane stress, 3D and axisymmetric models.

The full table is in [Solid mechanics: verification](../theory/solid-mechanics.md#verification).

## Try next

- Hang the beam under its own weight: add `density: 7850 kg/m^3` to the
  material and a source `{type: gravity, acceleration_y: -9.81 m/s^2}`; the clamp
  reaction grows by ρ g h L.
- Make the model 3D with a `box` and `solid_mechanics`; the reactions are then
  in N.
- Find its natural frequencies and make it vibrate:
  [Vibrations of steel parts](solid-vibrations.md).
- Heat it: [Compute thermal stress](../how-to/compute-thermal-stress.md).
