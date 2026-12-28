# Model a waveguide and its S-parameters

```{note}
`omphys-rf` **is not on PyPI yet, nor in the installer.** It is in the repository only, and its options may
still change. To follow this guide, install Omphys from a checkout:
[Use Omphys on Windows](use-on-windows.md) has the steps, and `scripts/setup-wsl.sh` installs every
module, this one too. `omphys modules` must list `rf`.
```

This guide goes from a model of a rectangular waveguide to its S-parameters, then adds the losses of
the metal, an open end and the heating of a load, and shows how to check the result. The equations,
the limits and the meaning of every result are in
[Electromagnetic waves](../theory/electromagnetic-waves.md). If this is your first waveguide, start with the
tutorial [A window in a waveguide](../tutorials/waveguide-window.md).

## Write the model

A WR-90 guide (22.86 mm x 10.16 mm) with a block of 6 mm of a material with losses across it. The
wave comes in at `inlet`, 15 mm before the block, and goes out at `outlet`, 20 mm after it:

```yaml
schema_version: 1
name: load
geometry:
  space: 3d
  regions: [before, load, after]
  boundaries: [inlet, outlet, walls]
  source:
    shapes:                         # x along the guide, y across it, z its height
      a: {primitive: box, size: [15 mm, 22.86 mm, 10.16 mm]}
      b: {primitive: box, size: [6 mm, 22.86 mm, 10.16 mm], origin: [15 mm, 0 mm, 0 mm]}
      c: {primitive: box, size: [20 mm, 22.86 mm, 10.16 mm], origin: [21 mm, 0 mm, 0 mm]}
    regions: {before: a, load: b, after: c}
    boundaries:
      inlet: a.xmin
      outlet: c.xmax
      walls: [a.ymin, a.ymax, a.zmin, a.zmax, b.ymin, b.ymax, b.zmin, b.zmax,
              c.ymin, c.ymax, c.zmin, c.zmax]
mesh: {max_size: 3 mm}
materials:
  air: {regions: [before, after], properties: {relative_permittivity: 1}}
  load: {regions: load, properties: {relative_permittivity: 4, dielectric_loss: 0.4}}
physics:
  waves:
    type: electromagnetic_waves
    parameters: {frequency: 10 GHz}
    boundary_conditions:
      - {type: perfect_electric_conductor, boundaries: walls}
      - {type: port, boundaries: inlet, number: 1, incident_power: 20 W}
      - {type: port, boundaries: outlet, number: 2}
studies:
  main: {steps: [{type: stationary}]}
```

- **Every outer boundary needs a condition.** `omphys validate` names those without one.
- **A port** is the whole section of the guide, with metal on its four sides and no losses at the
  face. Only the first mode, TE10, comes in and goes out. Leave at least half the width of the guide,
  here 11 mm, between a port and whatever disturbs the wave.
- **One port has the `incident_power`.** It scales the fields and the heat, not the S-parameters.
- `dielectric_loss` is $\varepsilon''$, a positive number: here $\varepsilon = 4 - 0.4j$.

```bash
omphys validate load.yaml
omphys run load.yaml -o results/load
```

## Read the S-parameters

The run prints them, and `manifest.json` has them under `region_quantities`:

```text
waves.s_11_modulus in total: 0.537737 1
waves.s_11_phase in total: -2.18602 rad
waves.port_1_other_modes in total: 7.41456e-06 1
waves.s_21_modulus in total: 0.722006 1
waves.s_21_phase in total: -1.46661 rad
note: physics waves: 3.42 cells per wavelength in region load (0.015 m in its material), elements of degree 2
note: physics waves: port inlet (1): TE10 in 22.86 mm x 10.16 mm, cut-off 6.55714 GHz, beta 158.238 rad/m, ...
```

The first digit is the port where the wave goes out, the second the one where it came in. For S12 and
S22, move `incident_power` to port 2 and run again.

`port_<i>_other_modes` is the power that a port took in other modes, which it does not treat
exactly. Above 5e-3 the run warns: move the port away.

### Phase and reference planes

The phase is that at the **faces of the ports**, with the time factor $e^{+j \omega t}$, so it falls as
the wave advances. To move the reference planes to the faces of the block, take away the lengths of
empty guide, with the `beta` of the notes:

```python
import cmath, json, math

with open("results/load/manifest.json", encoding="utf-8") as file:
    quantities = {
        q["name"]: q["value"] for q in json.load(file)["region_quantities"] if q["region"] is None
    }
s11 = complex(quantities["s_11_real"], quantities["s_11_imag"])
s21 = complex(quantities["s_21_real"], quantities["s_21_imag"])
beta, before, after = 158.238, 0.015, 0.020  # rad/m, m, m
s11 *= cmath.exp(2j * beta * before)  # there and back
s21 *= cmath.exp(1j * beta * (before + after))
print([round(math.degrees(cmath.phase(s)), 1) for s in (s11, s21)])  # [146.7, -126.7]
```

The exact phases at the faces, from transmission line theory, are 146.7° and -126.8°.

If two programs agree in modulus and not in phase, compare the reference planes, the sign of
$j \omega t$ and the positive direction of the field at each port (the notes give it), in this order.

### Over a band

Turn the frequency into a parameter (`parameters: {frequency: 10 GHz}` at the top of the file,
`frequency: $frequency` in the physics), and add:

```yaml
sweep:
  parameters: {frequency: [9 GHz, 10 GHz, 11 GHz]}
  results: [total.waves.s_11_modulus, total.waves.s_21_modulus, total.waves.s_21_phase]
```

`omphys sweep` writes one line per frequency to `sweep.csv` ([Run a parameter sweep](run-a-parameter-sweep.md)):

| Frequency | S11, modulus | exact | S21, modulus | exact |
| --- | --- | --- | --- | --- |
| 9 GHz | 0.6624 | 0.6620 | 0.6464 | 0.6467 |
| 10 GHz | 0.5377 | 0.5370 | 0.7220 | 0.7223 |
| 11 GHz | 0.3834 | 0.3822 | 0.7790 | 0.7792 |

Choose the mesh for the **highest** frequency. Below the cut-off of TE10 the run is refused.

## Give the metal its losses

Replace the perfect conductor by a `surface_impedance`. The metal stays outside the geometry:

```yaml
- {type: surface_impedance, boundaries: walls, electrical_conductivity: 5.8e7 S/m}
```

With copper the walls take 0.0187 W of the 20 W (`wall_dissipated_power`, under
`boundary_quantities`), and the modulus of S21 falls from 0.7220 to 0.7216. In a guide this short the
change is smaller than the error of the mesh; it matters in long guides and near a resonance.

The wall is taken as flat, smooth and many skin depths thick (0.66 µm here). Do not use it for a thin
film, nor for a poor conductor: draw those as regions.

## Leave an end open

`absorbing` lets a wave out without a port:

```yaml
- {type: absorbing, boundaries: outlet}
```

**It is exact only for a wave that arrives at a right angle, and the wave of a guide does not.** TE10
is two plane waves that zigzag between the narrow walls, here at 41° from the axis. With `outlet`
absorbing, the modulus of S11 becomes 0.487 instead of 0.538: 14 % of the amplitude comes back from the
end, passes the block again and mixes with its reflection. A finer mesh does not change that. The run says so:

```text
note: physics waves: absorbing boundary outlet: the wave arrives at about 41 degrees from the normal (an
estimate, as for one plane wave), where a first-order boundary sends back 2 % of the power; turn it to
face the wave, or move it away
```

A **matched layer** absorbs the wave whatever its angle. It is a region of its own, drawn beyond the end,
with the material of the region beside it. Here `layer` is a box of 12 mm after `after`, `walls` also has its four
sides, and `outlet` is its far face:

```yaml
physics:
  waves:
    type: electromagnetic_waves
    boundary_conditions:
      - {type: perfect_electric_conductor, boundaries: [walls, outlet]}   # outlet: behind the layer
      - {type: port, boundaries: inlet, number: 1, incident_power: 20 W}
    sources:
      - {type: matched_layer, regions: layer}
```

The modulus of S11 is then 0.538 again, as with the port, and `outgoing_power` of `layer` is the power that leaves.
At 41° a layer of 12 mm sends back 1.1e-3 of the amplitude, against 0.14 with `absorbing`. The thickness, the mesh
that it needs and what it refuses are in [Matched layers](../theory/electromagnetic-waves.md#matched-layers).

| The wave leaves by | Use |
| --- | --- |
| the section of a rectangular guide, TE10 | `port`, the only one that gives S21 |
| a boundary that it meets close to a right angle | `absorbing`, which needs no more cells: at 20° it sends back 3 % of the amplitude, at 35° 10 % |
| a boundary that it meets at an angle | `matched_layer`; moving an `absorbing` end of a guide away does not help, since the angle stays the same |
| a boundary around a source, in open space | `matched_layer` on every open side, with its edges and corners |

## Heat the load

The coupling `electromagnetic_heating` of `omphys-multiphysics` gives the losses to a temperature.
The wave is solved first, then the heat. Here the walls are of copper, and those of the block are cooled:

```yaml
schema_version: 1
name: heated_load
geometry:
  space: 3d
  regions: [before, load, after]
  boundaries: [inlet, outlet, walls, load_walls]
  source:
    shapes:
      a: {primitive: box, size: [15 mm, 22.86 mm, 10.16 mm]}
      b: {primitive: box, size: [6 mm, 22.86 mm, 10.16 mm], origin: [15 mm, 0 mm, 0 mm]}
      c: {primitive: box, size: [20 mm, 22.86 mm, 10.16 mm], origin: [21 mm, 0 mm, 0 mm]}
    regions: {before: a, load: b, after: c}
    boundaries:
      inlet: a.xmin
      outlet: c.xmax
      walls: [a.ymin, a.ymax, a.zmin, a.zmax, c.ymin, c.ymax, c.zmin, c.zmax]
      load_walls: [b.ymin, b.ymax, b.zmin, b.zmax]
mesh: {max_size: 3 mm}
materials:
  air: {regions: [before, after], properties: {relative_permittivity: 1}}
  load:
    regions: load
    properties:
      relative_permittivity: 4
      dielectric_loss: 0.4
      thermal_conductivity: 1 W/(m*K)
      density: 2000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
physics:
  waves:
    type: electromagnetic_waves
    parameters: {frequency: 10 GHz}
    boundary_conditions:
      - {type: surface_impedance, boundaries: [walls, load_walls], electrical_conductivity: 5.8e7 S/m}
      - {type: port, boundaries: inlet, number: 1, incident_power: 20 W}
      - {type: port, boundaries: outlet, number: 2}
  heat:
    type: heat_transfer
    regions: load
    discretization: {degree: 2}
    initial: {temperature: 20 degC}
    boundary_conditions:
      - {type: convection, boundaries: load_walls, heat_transfer_coefficient: 500 W/(m^2*K),
         external_temperature: 20 degC}
couplings:
  microwave:
    type: electromagnetic_heating
    physics: {electric: waves, heat: heat}
    duty_factor: 0.5
studies:
  main:
    steps:
      - {type: stationary, physics: waves}
      - {type: transient, physics: heat, span: {end: 60 s, step: 2 s}}
probes:
  middle: {point: [18 mm, 11.43 mm, 5.08 mm]}
```

`duty_factor: 0.5` is a source that is on half of the time. The run prints:

```text
waves.dissipated_power in load: 3.78915 W
heat.temperature at probe middle: 327.831 K at t = 60 s (main, step 2)
microwave.electromagnetic_wall_power (total): 0.0017425 W
microwave.electromagnetic_power (total): 1.89457 W
note: coupling microwave: of the 0.01526 W that the wall walls takes from the wave, 0.01526 W are not given
to the temperature: that part of the wall is beside no region of the coupling
```

- `dissipated_power` is that of the wave while it is on; `electromagnetic_power` is what the heat
  receives, with the `duty_factor`.
- **The heat of a wall enters the region beside it**: the block receives that of `load_walls`. The heat of
  `walls` is left out here, because the temperature is not solved in the air, and the note says how much it is.
- **The heat has a mesh and a time step of its own to check.** The elements of `heat` are of degree 2
  here. With degree 1 the probe gave 325.6 K, and 327.1 K with cells of 2 mm. With degree 2 it gave
  327.8 K and 327.9 K, and 328.1 K with steps of 0.5 s.

### Losses that change as the load warms

Give the property as a table or an expression of the temperature, and solve both physics in the same step:

```yaml
      dielectric_loss: {table: {temperature: [20 degC, 60 degC, 100 degC], value: [0.4, 0.6, 1.0]}}
studies:
  main:
    steps:
      - {type: transient, span: {end: 60 s, step: 2 s}}
```

The wave is solved again at every instant, a few times in each, so the run takes much longer. The ports need a constant
material beside them: here the air.

**If a stationary step does not converge**, the material may have more than one state, or none: with losses that
grow with the temperature, above some power the load heats without end (thermal runaway). In this order:

1. Solve a transient step. It shows where the temperature goes: to a limit, which is the stable state, or away.
2. If there is a limit, start the stationary step near it, with `initial` in the heat physics.
3. If the sweeps swing around it, use `coupling: {relaxation: 0.5}`, or `acceleration: aitken`.
4. If the temperature runs away, no setting helps: lower the power, or cool more.

## Choose the mesh

**Count cells per wavelength in the material**, not in air: in the block the wavelength is 15 mm, half that of
air. The notes give the count in the region where it is lowest. The cells come out longer than
`max_size`, about 1.5 times here, so ask for less than the wavelength over the count that you want.

The model of this guide against the exact solution; the error is $|S - S_{exact}|$, of the complex value:

| `max_size` | Cells | Cells per wavelength | Error of S11 | Error of S21 | Memory |
| --- | --- | --- | --- | --- | --- |
| 6 mm | 518 | 2.1 | 8.0e-3 | 1.0e-2 | 0.3 GB |
| 4 mm | 1059 | 2.4 | 1.8e-2 | 1.6e-2 | 0.3 GB |
| 3 mm | 2332 | 3.4 | 8.3e-4 | 9.6e-4 | 0.5 GB |
| 2 mm | 6879 | 5.0 | 2.8e-4 | 3.0e-4 | 1.0 GB |
| 1.5 mm | 15 061 | 6.3 | 1.2e-4 | 1.4e-4 | 2.1 GB |

- With degree 2, the default, start at **5 cells per wavelength**. The run warns below 3.3. Degree 1 needs
  about 22: do not use it to save memory.
- **Below 3.3 cells the error does not follow the mesh:** 4 mm is worse than 6 mm. Do not judge the
  convergence with meshes that coarse.
- **Memory limits the size**, since the solver is direct. Halving `max_size` makes about eight
  times as many cells. The memory in the table is the peak of the whole process, on one processor.
- If only one material has a short wavelength, refine only its region with `mesh.refinements`.

**Metal edges need cells of their own.** Where metal has a sharp edge inside the guide (an iris, a post,
a step), the field is singular there. Refine the boundaries that meet at the edge, not the whole guide:

```yaml
mesh:
  max_size: 3 mm
  refinements:
    edges: {boundaries: slot_sides, size: 0.2 mm}
```

In an inductive iris at 12 GHz (`benchmarks/validation/waveguide_iris_reference`), with 3 mm in the guide,
the error of S11 was 3.8e-3, 1.8e-3 and 1.0e-3 with 0.4, 0.2 and 0.1 mm at the edges. 0.2 mm at the edges took 18 148 cells.

## Check the result

1. **Refine the edges and the guide, both.** In that iris, going from 3 mm to 1.5 mm in the guide
   took the error with 0.2 mm at the edges from 1.8e-3 to 1.4e-3. Refining only one of the two may show a
   result that no longer changes and still has the error of the other.
2. **Do not take an extrapolated limit as exact when there are sharp edges.** In that
   iris the extrapolation put the error of the finest mesh at 1.4e-3, and it was 1.8e-3. At a
   right-angled metal edge the error falls with the power 4/3 of the size of the cells, whatever the
   degree of the elements, and coarse meshes seem to converge faster than that. Keep a margin.
3. **Do not use the balance of power to check the mesh.** $|S_{11}|^2 + |S_{21}|^2$, the losses over the
   incident power and the other modes add up to 1 by construction. In the 4 mm mesh above, wrong by 1.8e-2,
   they do so within 1e-7. The balance tells other things: where the power goes, and whether you forgot
   a wall, an open end or a region when you added the parts.
4. **Move a port** away from the device. After moving the reference planes back, the S-parameters must
   stay the same but for the error of the mesh. With `inlet` 5 mm further from the block they changed by 2e-4.
5. **Compare with a case that has a formula**, such as the block of this guide, before a case that has none.

## When something else is needed

- A device much smaller than the wavelength: use `electric_currents` or `electrostatics`, of
  `omphys-electric`. Under a ten-thousandth of the wavelength (10 cm at 300 kHz, in air) the run warns: soon after,
  [rounding errors](../theory/electromagnetic-waves.md#a-model-much-smaller-than-the-wavelength) spoil the field.
- The resonances of a closed cavity: the physics `cavity_modes`, also of `omphys-rf`, finds their frequencies and
  fields, without losses; see [Cavity modes](../theory/electromagnetic-waves.md#cavity-modes). With a source at one
  frequency, a cavity without losses has no solution at its resonances, and large errors near them: give the
  materials and the walls their losses.
- Other modes and coaxial or circular ports: not available yet.
