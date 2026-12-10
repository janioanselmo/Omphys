# Thermal stress in a heated bar (multiphysics)

In this tutorial you heat a steel bar that is held between two rigid walls and
compute the stress the walls cause. Two physics are coupled one way: heat
transfer gives the temperature, and solid mechanics turns it into a thermal
strain. You will read the model block by block, check it, run it, read the
stress and the forces on the walls, and compare them with the closed form
$\sigma = -E\alpha\Delta T$; then you take one wall away and watch the bar
expand freely by $\alpha \Delta T L$.

The model is `examples/multiphysics/thermal_stress_bar/model.yaml` in the
repository. It needs the modules `omphys-heat`, `omphys-solid` and
`omphys-multiphysics`; the theory is in
[Coupled physics: thermal expansion](../theory/multiphysics.md#thermal-expansion-thermal-stress).
Read the [heat tutorial](first-heat-simulation.md) and the
[cantilever tutorial](solid-cantilever.md) first if you have not.

## What you need

- Omphys with the three modules and the FEM engine
  ([Getting started](getting-started.md)); `omphys modules` lists the
  coupling `thermal_expansion`.
- [ParaView](https://www.paraview.org/) to look at the result.

Run every command from the repository root.

## What you will build

A steel bar 1 m long and 50 mm high fits exactly between two walls at
20 °C. Both ends are then held at 120 °C and the long faces are insulated, so
the steady temperature is 120 °C everywhere: $\Delta T$ = 100 K above the
stress-free temperature. Free, the bar would grow by $\alpha \Delta T L$; the
walls do not let it, so the thermal strain $\alpha\Delta T$ is cancelled by an
elastic strain, and

$$
\varepsilon_{xx} = \frac{\sigma_{xx}}{E} + \alpha \Delta T = 0
\quad\Rightarrow\quad
\sigma_{xx} = -E \alpha \Delta T
= -200\ \text{GPa} \times 12\times10^{-6}\ \text{K}^{-1} \times 100\ \text{K}
= -240\ \text{MPa}.
$$

The bar is thin (plane stress, $\sigma_{yy} = 0$) and rests on a smooth
floor, so it is free to grow in height, by
$\varepsilon_{yy} = \alpha\Delta T - \nu\sigma_{xx}/E = (1+\nu)\alpha\Delta T$:
78 µm at the top face. Each wall pushes with $E\alpha\Delta T H$ =
1.2 × 10⁷ N per metre of depth.

## 1. Read the model

```yaml
schema_version: 1
name: thermal_stress_bar
description: Steel bar 1 m x 50 mm between rigid walls, heated from 20 degC to 120 degC.

geometry:
  space: 2d
  regions: [bar]
  boundaries: [left, right, floor]
  source:
    primitive: rectangle
    size: [1 m, 50 mm]
    sides: {left: xmin, right: xmax, floor: ymin}
  # The top face is free (no condition).

mesh:
  max_size: 10 mm
```

A rectangle with three named sides: the two ends, against the walls, and the
floor. Both physics use the same mesh and the same names.

```yaml
materials:
  steel:
    regions: bar
    properties:
      youngs_modulus: 200 GPa                    # round values for a carbon steel
      poissons_ratio: 0.3
      thermal_expansion_coefficient: 12e-6 1/K
      thermal_conductivity: 50 W/(m*K)           # does not change the uniform temperature
```

One material for both physics: $k$ for heat transfer, $E$ and $\nu$ for the
solid, and the coefficient of linear thermal expansion $\alpha$ in 1/K, which
the coupling needs (a table in `temperature` is also accepted).

```yaml
physics:
  heat:
    type: heat_transfer
    # Both ends at 120 degC, the long faces insulated: T = 120 degC everywhere.
    boundary_conditions:
      - {type: temperature, boundaries: [left, right], temperature: 120 degC}
  solid:
    type: solid_mechanics_plane_stress
    discretization: {degree: 2}
    boundary_conditions:
      # The walls hold the ends along the bar; the bar slides on a smooth floor.
      - {type: prescribed_displacement, boundaries: [left, right], displacement_x: 0 m}
      - {type: prescribed_displacement, boundaries: floor, displacement_y: 0 m}
```

- The heat physics is the simplest possible: an insulated bar with both ends
  at the same temperature reaches that temperature everywhere. Hold the ends
  at different temperatures and the same model gives a linear temperature
  instead.
- `prescribed_displacement` fixes only the components it names: the walls fix
  $u_x$ and leave the ends free to slide up and down; the floor fixes $u_y$
  and lets the bar slide along it. Together they stop every rigid motion
  without holding back the growth in height. (`fixed` would hold both
  components and add stress near the corners.)

```yaml
couplings:
  expansion:
    type: thermal_expansion
    physics: {heat: heat, solid: solid}
    reference_temperature: 20 degC     # the bar fits between the walls without stress at 20 degC
```

The coupling gives the solid the thermal strain $\alpha (T - T_\text{ref})$,
reading $T$ from the physics labelled `heat`. $T_\text{ref}$ is the
temperature at which the bar has no thermal strain. The solid reads the
temperature but the heat does not read the displacement, so the coupling is
one way: heat first, then the solid, once.

```yaml
studies:
  steady:
    steps:
      - type: stationary

probes:
  middle: {point: [500 mm, 25 mm]}     # the centre of the bar
  top_end: {point: [1 m, 50 mm]}       # the upper corner at the right wall
```

## 2. Check the model

```bash
omphys validate examples/multiphysics/thermal_stress_bar/model.yaml
```

```text
ok  examples/multiphysics/thermal_stress_bar/model.yaml: model thermal_stress_bar with 1 region(s), 2 physics, 1 study(ies)
    study steady, step 1: solves heat, then solid
      solid reads temperature from heat (coupling expansion)
```

The solve plan: heat, then the solid, which reads the temperature through the
coupling `expansion`. `omphys validate` also checks that the material of every
coupled region has `thermal_expansion_coefficient`.

## 3. Run it

```bash
omphys run examples/multiphysics/thermal_stress_bar/model.yaml
```

```text
ok  examples/multiphysics/thermal_stress_bar/model.yaml: 1208 cells, 710 vertices
    solid: Lagrange P2 elements
    heat.temperature: 393.15 to 393.15 K
    solid.displacement: -3.73907e-18 to 7.8e-05 m
    solid.von_mises_stress: 2.4e+08 to 2.4e+08 Pa
    heat.heat_flow through left: -1.25424e-10 W/m
    heat.heat_flow through right: -3.05472e-11 W/m
    heat.heat_flow through floor: 0 W/m
    solid.reaction_force_x through left: 1.2e+07 N/m
    solid.reaction_force_x through right: -1.2e+07 N/m
    solid.reaction_force_x through floor: 0 N/m
    solid.reaction_force_y through left: 0 N/m
    solid.reaction_force_y through right: 0 N/m
    solid.reaction_force_y through floor: -2.89611e-07 N/m
    heat.temperature at probe middle: 393.15 K
    heat.temperature at probe top_end: 393.15 K
    solid.displacement at probe middle: x 2.5733e-18, y 3.9e-05 m
    solid.displacement at probe top_end: x 7.74187e-35, y 7.8e-05 m
    coupling (steady, step 1): heat, then solid; segregated (tolerance 1e-06, at most 30 iterations, relaxation 1)
    results in examples/multiphysics/thermal_stress_bar/results/thermal_stress_bar
```

- The temperature is 393.15 K (120 °C) everywhere, and no heat flows (the
  flows are round-off).
- The von Mises stress is 2.4 × 10⁸ Pa everywhere. With $\sigma_{yy} = 0$
  and no shear it equals $|\sigma_{xx}|$: 240 MPa, in compression.
- A reaction is the force the support exerts on the bar: the left wall
  pushes in $+x$ and the right one in $-x$, 1.2 × 10⁷ N per metre of depth
  each, $E\alpha\Delta T H$. The floor carries no load.
- The displacement is vertical only: the top rises by 78 µm and the centre
  line by half of it.

## 4. Read the results

```text
examples/multiphysics/thermal_stress_bar/results/thermal_stress_bar/
├── steady_heat.xdmf, steady_heat.h5                  # temperature
├── steady_solid.xdmf, steady_solid.h5                # displacement
├── steady_solid_von_mises_stress.xdmf, ....h5        # von Mises stress (Pa)
├── steady_solid.bp, steady_solid_von_mises_stress.bp # the P2 fields at full order (ADIOS2)
├── steady_heat_probes.csv, steady_solid_probes.csv
└── manifest.json
```

The solid's probe file:

```text
time [s],probe,index,x [m],y [m],displacement[0] [m],displacement[1] [m]
0.0,middle,0,0.5,0.025,2.573304387049266e-18,3.8999999999997994e-05
0.0,top_end,0,1.0,0.05,7.741867322856508e-35,7.799999999999914e-05
```

and the forces on the walls in `manifest.json`:

```json
{"name": "reaction_force_x", "boundary": "left", "unit": "N/m", "value": 11999999.99999939},
{"name": "reaction_force_x", "boundary": "right", "unit": "N/m", "value": -11999999.99999952}
```

## 5. Open it in ParaView

1. *File → Open*, choose `steady_solid.xdmf` with the *Xdmf3 Reader S* (not
   the plain *XDMF Reader*, which crashes on these files). *Apply*.
2. *Filters → Warp By Vector* with `displacement` and a scale factor of 100:
   the bar gets taller, its length does not change.
3. Open `steady_solid_von_mises_stress.xdmf`: one colour, 240 MPa. A uniform
   stress is what makes this problem a good first check.

## 6. How it is verified

| Quantity | Closed form | Computed |
| --- | --- | --- |
| $\sigma_{xx}$ (von Mises $= \lvert\sigma_{xx}\rvert$) | $-E\alpha\Delta T$ = −240 MPa | 240 MPa, minimum and maximum |
| Push of each wall | $E\alpha\Delta T H$ = 1.2 × 10⁷ N/m | 11999999.9999994 N/m |
| Rise of the top face | $(1+\nu)\alpha\Delta T H$ = 78 µm | 77.99999999999914 µm |

The displacement is linear in $x$ and $y$, which P2 (and even P1) elements
represent exactly, so the difference is round-off. The test
`modules/multiphysics/tests/integration/test_thermal_stress_bar_example.py`
runs this example and checks these numbers. The module's other tests
(`modules/multiphysics/tests/integration/test_thermal_expansion.py`) cover a
free and a clamped bar, Timoshenko's thick cylinder with a radial temperature
([`examples/multiphysics/thermal_stress_pipe`](https://github.com/janioanselmo/Omphys/tree/main/examples/multiphysics/thermal_stress_pipe))
and a transient heating with a quasi-static solid.

## 7. Take one wall away: free expansion

Copy the model, and keep only the left wall:

```yaml
      - {type: prescribed_displacement, boundaries: left, displacement_x: 0 m}
```

Run the copy. Now nothing holds the bar back:

```text
    solid.displacement: 0 to 0.0012 m
    solid.von_mises_stress: -2.8795e-05 to 0.000187406 Pa
    solid.reaction_force_x through left: -3.9948e-06 N/m
    ...
    solid.displacement at probe middle: x 0.0006, y 3e-05 m
    solid.displacement at probe top_end: x 0.0012, y 6e-05 m
```

The right end moves by $\alpha\Delta T L$ = 12 × 10⁻⁶ × 100 × 1 m = 1.2 mm,
the top rises by $\alpha\Delta T H$ = 60 µm (no $\nu$ term without stress), and
the stress and the reactions are round-off: a body free to expand under a
uniform temperature has no thermal stress. (The von Mises field is projected
on the mesh for output, so round-off can show as a tiny negative value.)

## Try next

- Hold the left end at 120 °C and the right end at 20 °C, both walls in
  place (two `temperature` conditions). The temperature is now linear, with a
  mean rise of 50 K, and the walls push with $E\alpha \cdot 50\ \text{K} \cdot H$:
  the run gives `reaction_force_x` ±6e+06 N/m, half the uniform case. The hot
  half pushes the cool half to the right (the centre moves by 0.15 mm), and
  the von Mises stress is no longer uniform: 113 to 127 MPa, because the
  height grows more at the hot end and the bar shears.
- For a thick pipe with a radial temperature, against Timoshenko and
  Goodier's closed form, run `examples/multiphysics/thermal_stress_pipe`; the
  steps of a thermal stress model are summarised in
  [Compute thermal stress](../how-to/compute-thermal-stress.md).
