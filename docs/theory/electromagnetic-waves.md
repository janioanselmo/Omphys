# Electromagnetic waves

Module `omphys-rf` (ADR 0072), in three dimensions: `electromagnetic_waves`, the electric field of a
source at one frequency, and `cavity_modes`, the [fields that a closed cavity holds](#cavity-modes) without any source.
The module is in development: it is in the repository and in no release yet. To write a model, see
[Model a waveguide and its S-parameters](../how-to/model-a-waveguide.md). This page follows the code:

- declarative interfaces: `modules/rf/src/omphys_rf/domain/electromagnetic_waves.py` and `cavity_modes.py`;
- weak forms (FEniCSx): `modules/rf/src/omphys_rf/infrastructure/fenicsx/formulation.py` and `cavity.py`;
- real and imaginary parts as two real fields:
  `core/src/omphys/infrastructure/fenicsx/complex_forms.py` and `symmetric.py`.

## Strong form

Every field varies in time as $e^{+j\omega t}$, $\omega = 2 \pi f$, and is given by its complex
**peak** value: $\mathbf{E}(t) = \mathrm{Re}(\mathbf{E}\, e^{j \omega t})
= \mathbf{E}_r \cos \omega t - \mathbf{E}_i \sin \omega t$. With $k_0 = \omega / c$,

$$
\nabla \times \left( \mu_r^{-1} \nabla \times \mathbf{E} \right)
- k_0^2 \left( \varepsilon' - j \varepsilon'' - \frac{j \sigma}{\omega \varepsilon_0} \right)
  \mathbf{E} = -j \omega \mu_0 \mathbf{J} .
$$

| Symbol | Meaning | SI unit | Model file name |
| --- | --- | --- | --- |
| $\mathbf{E}_r$, $\mathbf{E}_i$ | real and imaginary parts of the electric field | V/m | fields `electric_field_real`, `electric_field_imag` |
| $f$ | frequency | Hz | `frequency` (parameter of the physics, required, $> 0$) |
| $\varepsilon'$ | relative permittivity | 1 | `relative_permittivity` (material, $> 0$) |
| $\varepsilon''$ | dielectric loss | 1 | `dielectric_loss` (material, optional, 0) |
| $\sigma$ | conductivity | S/m | `electrical_conductivity` (material, optional, 0) |
| $\mu_r$ | relative permeability, real | 1 | `relative_permeability` (material, optional, 1) |
| $\mathbf{J}$ | impressed current density, peak value | A/m² | source `current_density` (`current_density_real_x`, ..., `current_density_imag_z`) |

The properties may vary in space, not with the time or a field. If a table of $\varepsilon''$ already
includes the conduction, as most measured ones do, leave $\sigma$ out: the two add up.

The run also writes `electric_field_norm`, $\sqrt{|\mathbf{E}_r|^2 + |\mathbf{E}_i|^2}$ (V/m): $\sqrt 2$
times the effective value of the field. It is the peak in time only where $\mathbf{E}_r$ and
$\mathbf{E}_i$ are parallel; elsewhere the field turns along an ellipse and its peak is lower.

## Boundary conditions

| Type | Condition | Use |
| --- | --- | --- |
| `perfect_electric_conductor` | $\mathbf{n} \times \mathbf{E} = 0$ | metal without losses; symmetry plane that the field crosses at a right angle |
| `perfect_magnetic_conductor` | $\mathbf{n} \times \mathbf{H} = 0$ | symmetry plane that the field is parallel to |
| `port` | the TE10 mode comes in and goes out | the section of a rectangular guide; see [Ports](#ports-and-s-parameters) |
| `absorbing` | $\mathbf{n} \times \mu_r^{-1} \nabla \times \mathbf{E} = j k \mu_r^{-1} \mathbf{E}_t$ | an open end that the wave reaches at a right angle; see [below](#absorbing-boundaries) |
| `surface_impedance` | $\mathbf{n} \times \mu_r^{-1} \nabla \times \mathbf{E} = j \omega \mu_0 Z_s^{-1} \mathbf{E}_t$ | a metal wall with its losses; see [below](#walls-of-a-real-metal) |

The magnetic conductor is the natural condition of the weak form, so a boundary left without a
condition would be one without the model saying so. **Every outer boundary needs a condition:**
`omphys validate` refuses the model and names the boundaries without one. For a physics on part of
the regions, the interfaces with the other regions are outer boundaries. The run also refuses outer
faces that no boundary or interface of the model names.

A model without a `current_density` and without a port with an `incident_power` is refused: nothing
makes a field.

## Absorbing boundaries

```yaml
- {type: absorbing, boundaries: open}
```

The boundary has the impedance of the medium behind it, $\sqrt{\mu / \varepsilon}$, with its losses if it has any. It is
of first order: **only a wave at a right angle leaves whole.** Of a plane wave at the angle $\theta$ from the
normal it sends back, in either polarisation,

$$
|R| = \frac{1 - \cos \theta}{1 + \cos \theta}
$$

| $\theta$ | 0° | 20° | 35° | 45° | 60° | 75° |
| --- | --- | --- | --- | --- | --- | --- |
| amplitude sent back, $|R|$ | 0 | 0.03 | 0.10 | 0.17 | 0.33 | 0.59 |
| power sent back, $|R|^2$ | 0 | 0.1 % | 1.0 % | 2.9 % | 11 % | 35 % |

The run estimates the angle and notes it when more than 1 % of the power comes back:

$$
\sin^2 \theta \approx
\frac{\int |\mathbf{E}_n|^2 + |k^{-1} (\nabla \times \mathbf{E})_n|^2 \, ds}{\int |\mathbf{E}_t|^2 \, ds} .
$$

It counts the wave that the boundary itself reflects. Call $e$ and $h = \eta H$ the parts of the total field along the
boundary; the condition is $h = e$.

- Electric field across the plane of incidence: $\mathbf{E}$ is all tangential, $e = E_i (1 + R)$, and the normal part of
  $\eta \mathbf{H}$ is $\sin \theta \, E_i (1 + R) = \sin \theta \, e$.
- Magnetic field across it: $h = H_i (1 + R)$ and the normal part of $\mathbf{E}$ is $\sin \theta \, H_i (1 + R) = \sin \theta \, h =
  \sin \theta \, e$. The tangential field is $e = \cos \theta \, H_i (1 - R)$, so **without** the reflected wave the ratio
  would be $\tan^2 \theta$.

This is exact for one plane wave without losses. With several waves it is a mean, and close to a source, to an
edge or in a guide below its cut-off it is not an angle at all; where the ratio exceeds 1 the note says so and gives none.

`boundary_quantities` of `manifest.json` has `outgoing_power` (W) for each absorbing boundary, the mean flux
of $\tfrac12 \mathrm{Re} (\mathbf{E} \times \mathbf{H}^*)$.

## Matched layers

Around an open space the wave arrives at every angle. A **matched layer** (a perfectly matched layer, or PML) is a region added
outside the others in which the wave dies without coming back, whatever its angle:

```yaml
geometry:
  regions: [air, around]
physics:
  waves:
    type: electromagnetic_waves
    boundary_conditions:
      - {type: perfect_electric_conductor, boundaries: far}   # behind the layer
    sources:
      - {type: matched_layer, regions: around}                # reflection: 1e-6 by default
```

It stands under `sources` because that list holds what a physics does in some of its regions; it makes no field. In a layer that
begins at $x = x_0$ and is $L$ thick the coordinate is stretched,

$$
s_x = 1 - j \kappa \left( \frac{x - x_0}{L} \right)^2, \qquad \kappa = \frac{3 \ln (1 / R)}{2 k L},
$$

which is a medium with the tensors $\varepsilon \Lambda$ and $\mu \Lambda$, $\Lambda = \mathrm{diag}(s_y s_z / s_x, \, s_z s_x / s_y, \,
s_x s_y / s_z)$. At the angle $\theta$ from the normal it sends back $R^{\cos \theta}$ of the amplitude, $R$ being the
`reflection`, and what the mesh adds.

- **Directions and thickness are read from the mesh.** A layer lies beyond a face of the box, with its faces along the axes, that
  holds the other regions; where it is beyond two or three faces it is an edge or a corner. A layer that is not all beyond the box
  is refused, and so are layers of different thickness beyond the same face. The run notes give the thickness and the cells across.
- **Its material is that of the region beside it.** A medium that changes along the direction in which the layer absorbs is
  refused; it may change across it, as a slab that goes on into the layer.
- **Behind it** goes a `perfect_electric_conductor` (or an `absorbing`). A `port`, a `surface_impedance` or a `current_density` on a
  layer is refused.
- Give it at least two cells, counted by their longest edge as in the run notes, which warn below that: 12 mm with a `max_size` of
  3 mm has 2.5.
- **The fields in it are not physical**, and it is left out of `dissipated_power` and of the heat. `region_quantities` has the power
  that it takes from the wave, `outgoing_power` (W), per region and in total.

Amplitude sent back in a guide, with elements of degree 2, a `max_size` of 3 mm and a layer of 12 mm:

| Mode | $\theta$ | `absorbing` | `matched_layer` | $R^{\cos \theta}$ |
| --- | --- | --- | --- | --- |
| TE10 | 69.5° | 0.48 | 8.1e-3 | 7.9e-3 |
| TE10 | 55.0° | 0.27 | 1.0e-3 | 3.7e-4 |
| TE10 | 41.0° | 0.14 | 1.1e-3 | 3.0e-5 |
| TE10 | 30.3° | 0.073 | 1.6e-3 | 6.6e-6 |
| TM11 | 45.0° | 0.17 | 7.8e-4 | 5.7e-5 |

Down to about 1e-3 the mesh decides, not the `reflection`.

## Walls of a real metal

```yaml
- {type: surface_impedance, boundaries: walls, electrical_conductivity: 5.8e7 S/m}
```

The metal is outside the regions. The wave enters it by the skin depth $\delta$, and sees

$$
\delta = \sqrt{\frac{2}{\omega \mu \sigma}}, \qquad
Z_s = (1 + j) R_s, \qquad R_s = \sqrt{\frac{\omega \mu}{2 \sigma}} = \frac{1}{\sigma \delta} .
$$

Copper at 10 GHz has $\delta$ = 0.66 µm and $R_s$ = 0.026 Ω. The parameters are `electrical_conductivity`,
`relative_permeability` (1 by default) and `thickness`, which is optional and only checked.
`boundary_quantities` has `wall_dissipated_power` (W), $\int |\mathbf{E}_t|^2 / (4 R_s) \, ds$, for each wall.

The impedance is that of a flat, thick wall of a good conductor, so:

- a conductivity below $100 \, \omega \varepsilon_0$ is refused;
- a `thickness` below $3 \delta$ is refused; at $3 \delta$ the impedance of a wall with nothing behind is within 0.5 % of $Z_s$;
- **the radius of curvature** must be many skin depths. The run does not measure it. It notes $\delta$, and warns
  when $\delta$ is more than 1/20 of the smallest cell at the wall, because a mesh does not follow a radius much smaller than
  its cells. Roughness is not modelled: a rough wall loses more.

**Around a port** these walls are accepted, but the mode of the port is that of a guide without losses. The port
then reflects up to $\alpha / (\sqrt 2 \beta)$ of the amplitude, with the attenuation $\alpha$ of the guide; the run says so
above 2e-3. In 30 mm of WR-90 at 10 GHz with a port at each end:

| Walls | Bound for each port | $|S_{11}|$ (0 is exact) | Error of $|S_{21}|$ |
| --- | --- | --- | --- |
| copper, 5.8e7 S/m | 6e-5 | 9e-5, that of the mesh | 1e-5 |
| a poor metal, 1e4 S/m | 4e-3 | 1.5e-3 | 2e-4 |

## Ports and S-parameters

```yaml
boundary_conditions:
  - {type: port, boundaries: inlet, number: 1, incident_power: 1 W}
  - {type: port, boundaries: outlet, number: 2}
```

A port is the whole section of a rectangular guide with metal on its four sides (`perfect_electric_conductor` or `surface_impedance`). Its width $a$ (the longer
side), its height $b$ and its normal are read from the mesh, and the material must be the same over the face and
without losses. The mode is TE10:

$$
\mathbf{e} = \sqrt{\tfrac{2}{ab}} \, \sin \frac{\pi \xi}{a} \, \hat{\mathbf{v}}, \qquad
\beta = \sqrt{k_0^2 \varepsilon' \mu_r - (\pi / a)^2}, \qquad
P = \frac{\beta}{2 \omega \mu_0 \mu_r} |A|^2 .
$$

With the incident amplitude $A$, zero without `incident_power`, a port adds to the weak form

$$
\frac{j \beta}{\mu_r} \int \mathbf{E}_t \cdot \mathbf{v}_t \, ds
= \frac{2 j \beta}{\mu_r} A \int \mathbf{e} \cdot \mathbf{v} \, ds .
$$

The run reports, under `region_quantities` of `manifest.json` (`region: null`), with $j$ the port with
`incident_power`:

| Name | Meaning |
| --- | --- |
| `s_<i><j>_real`, `_imag`, `_modulus`, `_db`, `_phase` (rad) | wave going out of port $i$ over the wave coming in at port $j$ |
| `port_<i>_other_modes` | power that port $i$ absorbs in modes other than TE10, over the incident one |

- **One run gives one column of the matrix.** The whole one takes a run for each port, with the
  `incident_power` on another port each time; in a sweep the names are `total.<physics>.s_21_modulus`, and so on.
- The amplitudes have the power as their square, so the matrix of a reciprocal device is symmetric even
  between unequal guides. The value of `incident_power` changes the fields, not the S-parameters.
- **Reference planes:** the faces of the ports. A length $l$ of guide before the device turns $S_{11}$ by
  $e^{-2 j \beta l}$. A wave that moves forward has a phase that falls ($e^{+j \omega t}$).
- **Sign:** $\hat{\mathbf{v}}$, the direction of the field across the shorter side, points to the positive side of
  its largest component; of equal ones the first in the order x, y, z counts. The run notes give it. So turning
  a model may change the sign of $S_{ij}$ between ports that are not parallel, and nothing else.
- **Below the cut-off** of TE10 the run is refused. Where a second mode propagates, a note says from which
  frequency.
- **Other modes.** The port is exact for TE10 only. Near a discontinuity, or with a second mode that propagates,
  it reflects part of the others. With an iris in a WR-90 guide at 10 GHz, S11 and S21 were wrong by 0.6 to 0.8 of
  the power in other modes: 5e-4 with the ports at 0.44 $a$ from the iris (part 8e-4), 4e-3 at 0.31 $a$ (7e-3)
  and 0.05 at 0.15 $a$ (0.07). The run warns above 5e-3. **Leave half a width of straight guide before each
  port.**
- $\sum_i |S_{ij}|^2$, the losses in the regions and in the walls, the power that leaves by absorbing boundaries (all over
  the incident power) and the power in other modes add up to 1 **by construction**, on any mesh: the
  sum is not a check of the mesh. Compare with a finer one.

Refused, with the reason: a face that is not flat or not one rectangle, a square section (two modes with the
same cut-off), a section cut by a symmetry plane, losses or two materials at the face, two ports with
`incident_power`, and a `current_density` together with one.

## Losses and heat

A medium absorbs, as a mean over a period and with $\mathbf{E}$ a peak value,

$$
Q = \tfrac{1}{2} \left( \omega \varepsilon_0 \varepsilon'' + \sigma \right) |\mathbf{E}|^2
\qquad \text{in W/m³.}
$$

If some material has losses the run writes $Q$ as the derived field `dissipated_power_density` and its
integral as `dissipated_power` (W), per region and in total, under `region_quantities`.

The coupling `electromagnetic_heating` of `omphys-multiphysics` puts $Q$ into a temperature:

```yaml
couplings:
  microwave:
    type: electromagnetic_heating
    physics: {electric: waves, heat: heat}
    regions: [load]          # optional; default: where both physics apply
    duty_factor: 0.3         # optional, 1 by default; may be an expression in x and t
studies:
  main:
    steps:
      - {type: stationary, physics: waves}
      - {type: transient, physics: heat, span: {end: 1 min, step: 1 s}}
```

- **One way, with constant properties.** The wave is solved first, in an earlier step or in the same stationary one, and
  the heat reads its field. A `heat` step without the wave before it is refused: the heat is never zero in silence.
- **Both ways**, when a property of the wave reads the temperature: see [below](#properties-that-follow-the-temperature).
- The heat may apply to every region and the wave to part of them, or the other way round. Two parts that
  only overlap are refused.
- **Two powers.** The coupling reports `electromagnetic_power` (`engine.coupling` in `manifest.json`), the heat
  given to the temperature, **with** the `duty_factor`; `dissipated_power` is that of the wave, **without** it.
- A coupling whose regions all have no losses is refused; if only some have none, a run note names them.
- **Between the ports** the integral of $Q$ is what does not leave: the incident power times
  $1 - \sum_i |S_{ij}|^2$ less the power in other modes. It is so **by construction** on any mesh (to rounding in
  the tests), so it does not check the mesh.

**The walls heat too.** The power that a `surface_impedance` takes, $q_w = |\mathbf{E}_t|^2 / (4 R_s)$ in W/m², stays within
a skin depth, so it enters the temperature as a heat of the surface, times the `duty_factor`:

- on an outer boundary of the model, into the region that it bounds;
- on an interface with a metal in which **only the heat** is solved, into the metal. With a `thermal_contact` on the same
  interface the side matters: the heat is born on that of the metal.

The coupling reports it as `electromagnetic_wall_power` (W), per wall and in total, beside `electromagnetic_power`. The two
together are the `duty_factor` times `wall_dissipated_power` and `dissipated_power` of the wave.

- **The heat of a metal enters once.** A metal that is a region of the wave has its own $Q$, and its face is then no outer
  boundary of the wave: a `surface_impedance` there is refused.
- With `regions` in the coupling, the walls beside other regions give no heat. The same happens where the heat is
  solved in part of the regions of the wave. A run note gives the power that is left out, in W.
- The heat must also be solved in the regions of the wave beside the metal: two physics that share no region
  cannot be coupled.

### Properties that follow the temperature

`relative_permittivity`, `dielectric_loss` and `electrical_conductivity` may be tables or expressions of a scalar field of
another physics, the temperature above all. The warm material then takes the wave differently, and the wave heats
it differently:

```yaml
materials:
  load:
    properties:
      relative_permittivity: {expression: "5 + 0.02[1/K] * (temperature - 300[K])"}
      dielectric_loss: {table: {temperature: [300 K, 400 K, 700 K], value: [0.4, 1.2, 1.8]}}
studies:
  main:
    steps:
      - {type: transient, span: {end: 1 min, step: 1 s}}      # waves and heat; or stationary
```

- **One group.** Solve the wave and the heat in the same step. The segregated loop solves the wave with the last temperature, then the heat
  with the new field, until neither changes. Its [settings](../how-to/choose-a-coupling-strategy.md) are `coupling` of the step.
  In the slab of the [table below](#verification) it took 35 sweeps to a tolerance of 1e-9, and 17 with `acceleration: anderson`.
  `coupling_strategy: monolithic` is refused.
- **In time** the wave is solved again at every instant, the start included: a period of the wave, about 1e-10 s, is nothing to a
  temperature. The scheme `crank_nicolson` is refused. So is a transient step in which no property of the wave reads a field solved
  in that step: the wave would be the same at every instant.
- **The mesh** must resolve the wavelength of the warm material. The note with the cells per wavelength comes after the solve, with the
  temperature at the end of the step.
- **Constant all the same:** `relative_permeability` (it may vary in space), the material of a
  [matched layer](#matched-layers), the material beside a [port](#ports-and-s-parameters) and those of `cavity_modes`. Leave some
  guide with a constant material before each port.
- **Thermal runaway.** Where the losses grow with the temperature faster than the cooling, a small change of power takes the material to
  another, much hotter state, or to none. The loop finds a stable state or says that it did not converge; it does not follow
  the branch of unstable ones. See [Heat the load](../how-to/model-a-waveguide.md#heat-the-load).

## Weak form

Find $\mathbf{E}$, with $\mathbf{n} \times \mathbf{E} = 0$ on the electric conductors, such that for
every $\mathbf{v}$ of the same space, without the terms of ports, absorbing boundaries and walls,

$$
\int_\Omega \mu_r^{-1} \nabla \times \mathbf{E} \cdot \nabla \times \mathbf{v} \, dx
- k_0^2 \int_\Omega \varepsilon' \mathbf{E} \cdot \mathbf{v} \, dx
+ j \int_\Omega \left( k_0^2 \varepsilon'' + \omega \mu_0 \sigma \right)
  \mathbf{E} \cdot \mathbf{v} \, dx
= -j \omega \mu_0 \int_\Omega \mathbf{J} \cdot \mathbf{v} \, dx .
$$

The elements are Nédélec's of the first kind, of degree 2 (the default) or 1. They keep the tangential
field continuous and let the normal one jump, as it does between two permittivities. Continuous
elements would not, and give wrong solutions at sharp edges. The results hold each part as
discontinuous Lagrange elements, for viewers and probes.

No factor is conjugated, so the matrix is symmetric. It is solved in real numbers,

$$
\begin{bmatrix} A_r & -A_i \\ -A_i & -A_r \end{bmatrix}
\begin{bmatrix} \mathbf{E}_r \\ \mathbf{E}_i \end{bmatrix}
= \begin{bmatrix} b_r \\ -b_i \end{bmatrix} ,
$$

by a direct $LDL^T$ factorisation (MUMPS). Without losses the two parts do not depend on each other.

## Cavity modes

A closed cavity without losses holds an electric field at its natural frequencies $\omega / 2 \pi$:

$$
\nabla \times \left( \mu_r^{-1} \nabla \times \mathbf{E} \right)
= \left( \frac{\omega}{c} \right)^2 \varepsilon_r \mathbf{E}, \qquad
\nabla \cdot (\varepsilon_r \mathbf{E}) = 0 .
$$

```yaml
physics:
  box:
    type: cavity_modes
    boundary_conditions:
      - {type: perfect_electric_conductor, boundaries: walls}
studies:
  main:
    steps:
      - {type: eigenfrequency, modes: 6}      # around: 2.45 GHz gives the closest ones
```

The field is `electric_field`; `modes` of `manifest.json` has the `frequency` (Hz) of each. The materials give `relative_permittivity` and, if
it is not 1, `relative_permeability`.

- **Every outer boundary needs** a `perfect_electric_conductor`, a `surface_impedance` (the same, with losses) or a `perfect_magnetic_conductor`. With a symmetry plane only the modes of
  that symmetry are found: solve again with the other condition for the rest.
- **Losses change neither the frequency nor the field:** they give the [quality factor](#quality-factor).
- **Scale:** $\int \varepsilon |\mathbf{E}|^2 = 1$ J, half a joule in the mode. `normalization: max` is refused: the unknowns
  of these elements are not values of the field.
- **0 Hz, flag `static`:** the electrostatic field between separate conductors, $n - 1$ of them for $n$ conductors in one cavity. Ask for
  as many more `modes`.
- **Mesh:** each mode has `cells_per_wavelength`, in the region where they are fewest. A note says from which frequency up they are below
  the [limits below](#cells-per-wavelength).

Without the second equation every gradient of a potential is a field with $\omega = 0$, as many as the mesh has nodes inside, and the
eigensolver finds them in place of the modes. So the weak form has one more unknown $p$, in Lagrange elements of the
same degree, zero on the electric conductors:

$$
\int_\Omega \frac{1}{\mu_0 \mu_r} \nabla \times \mathbf{E} \cdot \nabla \times \mathbf{v} \, dx
+ \int_\Omega \frac{\varepsilon_r}{\mu_0} \left( \nabla p \cdot \mathbf{v} + \mathbf{E} \cdot \nabla q \right) dx
= \omega^2 \int_\Omega \varepsilon_0 \varepsilon_r \mathbf{E} \cdot \mathbf{v} \, dx .
$$

$p$ is zero in every mode, so it changes none of them.

### Quality factor

With losses in a material (`dielectric_loss`, `electrical_conductivity`) or in a wall (`surface_impedance`), each mode has a `quality_factor`,
found from the field without losses:

$$
Q = \frac{\omega W}{P}, \qquad W = \frac{1}{2} \int \varepsilon |\mathbf E|^2, \qquad
P = \frac{1}{2} \int (\omega \varepsilon_0 \varepsilon'' + \sigma) |\mathbf E|^2 + \sum_{walls} \frac{R_s}{2} \int |\mathbf H_t|^2 .
$$

`wall_quality_factor` and `dielectric_quality_factor` have one kind of loss each, and their inverses add up. A sweep reads them as
`mode.box.1.quality_factor`.

- **What counts:** the walls with a `surface_impedance` and the `dielectric_loss` and conductivity of the materials. Nothing else does: a `perfect_electric_conductor`
  has no losses.
- **When there is no number:** a mode at 0 Hz, and a cavity without any of these losses, whose $Q$ would be infinite. The key is then missing, and so is the one of the kind of loss that is not there.
- **Small losses only.** A wall also lowers the frequency, by about $1 / (2 Q)$ of itself, which is not in the result. Below $Q$ = 100 (0.5 %) a note
  says so. Notes also give the skin depth in each wall, and say when a wall is not a good conductor or is thinner than three skin depths.
- **Modes at one frequency** (TE and TM of a box, a cube, a cylinder): any combination of them is a mode, each with its own $Q$. Only the mean of $1 / Q$ over all of them is
  that of the cavity. A note says where two modes found are within 0.1 %; it cannot say it of one that was not asked for, so ask for a few more.
- **Nothing leaves:** what a port or an opening takes is not in $Q$.
- **Symmetry:** a `perfect_magnetic_conductor` has no losses, and half of a cavity has the $Q$ of the whole.

Box of 1 × 0.6 × 0.8 m in copper, first three modes against the closed $Q$: within 7.0e-4 at degree 2 with `max_size: 0.1 m` and 4.7e-3 at degree 1 with 0.05 m.

## Limits

- The waves: 3D, one frequency, direct solver, stationary steps (transient ones only with
  [properties that follow the temperature](#properties-that-follow-the-temperature)). A frequency response is a
  [sweep](../how-to/run-a-parameter-sweep.md) of `frequency`.
- **Without losses the problem has no solution at the resonances** of a closed cavity, and near one the
  field is very large and very sensitive to the mesh. Give the materials their losses, or look for the
  resonances themselves with [`cavity_modes`](#cavity-modes).
- The mesh must resolve the wavelength **in the material**, $\lambda = 2 \pi / \mathrm{Re}\, k$,
  $k = k_0 \sqrt{\mu_r \varepsilon_c}$; see [below](#cells-per-wavelength).
- In a good conductor the field decays in the skin depth $\sqrt{2 / (\omega \mu \sigma)}$, 1.3 µm for
  copper at 2.45 GHz: leave metals out of the regions and use `surface_impedance`, or `perfect_electric_conductor`.
- At low frequency, when the model is much smaller than the wavelength, rounding errors take over: the
  run [warns](#a-model-much-smaller-than-the-wavelength), and the physics of `omphys-electric` are the ones to use.
- Ports: TE10 of a rectangular guide only. Not yet: other modes and sections, the far
  field, periodic sides, anisotropic materials.

## Cells per wavelength

The run notes (printed, and `engine.notes` in `manifest.json`) give the cells per wavelength of the region
where they are fewest, and say when the mesh is too coarse. The length of a cell is its longest edge,
averaged over the region by volume; in Gmsh meshes it was up to 1.65 times `mesh.max_size`.

The limits, **3.3 cells for degree 2 and 22 for degree 1**, are those that gave a plane wave to 5 % ($L^2$
error of the field) in unstructured tetrahedra, over one to three wavelengths:

| Degree | Cells per wavelength | Error of the field | Phase error per wavelength |
| --- | --- | --- | --- |
| 2 | 2.1 | 11.7 % | 0.41° |
| 2 | 2.9 | 6.7 % | 0.26° |
| 2 | 3.3 | 3.9 % | 0.03° |
| 2 | 5.0 | 1.6 % | 0.01° |
| 1 | 6.2 | 19.8 % | 1.90° |
| 1 | 12.5 | 8.6 % | 0.37° |
| 1 | 21.7 | 5.1 % | 0.12° |

With a loss tangent of 1, 3.5 cells of degree 2 gave 3.8 %; in a good conductor, where $\lambda$ is $2 \pi$
skin depths, 3.4 gave 4.5 %. The limit is about the wave only: a sharp edge or a field near a resonance
asks for more, so compare with a finer mesh.

## A model much smaller than the wavelength

A field that is a gradient has no curl, and only the term $k^2 \mathbf{E}$ holds it. As the frequency
falls, $k^2$ vanishes against the curl, and the rounding errors of the solver come into the field
divided by it. They grow as $(\lambda / L)^2$, $L$ being the diagonal of the box around the model. The table
has the largest of 19 cases: two currents with a closed field, degrees 1 and 2, several meshes, one of them graded, models
of 1 mm to 10 m, thin layers of air on a conductor.

| $L / \lambda$ | Rounding error over the field, at most | A model of 10 cm in air |
| --- | --- | --- |
| 1e-4 | 4e-5 | 300 kHz |
| 1e-5 | 5e-3 | 30 kHz |
| 3e-6 | 4e-2 | 9 kHz |
| 1e-6 | 2 | 3 kHz |

The solver does not fail there: it returns a wrong field. So under **1e-4** the run leaves a note with the size of the model and the
wavelength, that of the region where it is longest. A thin region counts as the whole model: the error in 1 mm of
air was that of the 10 cm around it. In a model that is all conductor the wavelength is $2 \pi$ skin
depths, much shorter, and the field stays right: within 1.5 % at 1 Hz in a box of 7 cm with 1 S/m, the error of the mesh.
The note is of the run, not of the validation, which does not know the size of a geometry before it is meshed.

## Verification

Run by the test suite on one and two processes (`modules/rf/tests/integration`), through the
formulation or `omphys run`:

| Case | Result |
| --- | --- |
| Manufactured solution in a cube, every property varying in space, one magnetic conductor; rates of $\mathbf{E}$ and of $\nabla \times \mathbf{E}$ in $L^2$ | degree 1: 1.05 and 1.09; degree 2: 2.17 and 2.23 |
| Closed box with $J_x = J_0 \sin(\pi y / b) \sin(\pi z / d)$, off resonance, with and without losses: $E_x = -j \omega \mu_0 J_x / (k_m^2 - k_0^2 \varepsilon_c)$, $k_m^2 = (\pi/b)^2 + (\pi/d)^2$ | within 1.1 % of the amplitude at two probes, on 394 cells |
| Plane wave between plates, from a current in air into a lossy magnetic block | within 0.5 % of the largest value at nine probes |
| Straight guide WR-90 at 10 GHz, 30 mm, from each end | $S_{21}$ within 1e-3 of $e^{-j \beta L}$, $|S_{11}|$ 2e-4 |
| Slab with $\varepsilon_r$ = 4 and 4 − 0.4j that fills the guide, against the transmission line; 3 mm cells | S11 and S21 within 1.2e-3 |
| Iris (slot of 12 mm, wall of 2 mm) against mode matching with 60 modes in the slot | within 2.5e-2 with 3 mm cells, 9e-3 with 1 mm in the slot, 6.7e-3 with 0.7 mm: the field is singular at the edges |
| The same slab, 4 − 0.4j: `dissipated_power` against $1 - |S_{11}|^2 - |S_{21}|^2$ less the other modes | 1e-6, by construction |
| Straight guide in a sweep of `frequency`, at 9 and 11 GHz | $S_{21}$ within 3e-3 of $e^{-j \beta L}$ |
| Uniform field in a box, half of it with losses, `duty_factor` 0.25; the temperature jumps at a contact | powers and temperatures to 1e-7 |
| The same field in an earlier step, then a transient temperature with a `duty_factor` in $t$ | to 1e-7 of the sum of backward Euler |
| Load (4 − 1j, 10 mm) against a short circuit in a WR-90 guide, 1 W; the heat also in the air and in a wall behind the short, where there is no wave: a product of closed functions; 2.5 mm cells | power absorbed 0.6794 W, exact 0.6806 W; temperature within 0.2 % of its largest value at ten points |
| WR-90 guide with an `absorbing` end, TE10 at 69.5°, 55.0°, 41.0° and 30.3° from the normal; 3 mm cells | $S_{11}$ within 1.1e-4 of $-(1 - \cos \theta) / (1 + \cos \theta) \, e^{-2 j \beta L}$; the note gives the angle to 1° |
| Square guide with an `absorbing` end, TM11 (the other polarisation) | at 45°, 0.1719 of the amplitude comes back, exact 0.1712; the note gives 46° with 3 mm cells and 48° with 5 mm |
| Plane wave at a right angle into an `absorbing` boundary of a medium with losses (3 − 1j) | `outgoing_power` within 2e-4 of the exact value; the flux from $\nabla \times \mathbf{E}$ within 7e-3 |
| The same guides with a `matched_layer` of 12 mm in place of the end | at most 1.1e-3 above $R^{\cos \theta}$ for TE10 at 69.5°, 55.0° and 41.0°, 1.6e-3 at 30.3°; 7.8e-4 for TM11 |
| A layer of `reflection` 0.1 with an `absorbing` end behind it, TE10 at 41° | sends back 0.0246, the product of the two 0.0245; the powers add up to 1e-6 |
| Current $e^{-r^2 / w^2}$ in open space, an eighth of it, layers on three sides and in their corners | power radiated within 0.15 % of $\eta k^2 N^2 / 12 \pi$ |
| `absorbing` where the permittivity varies along the boundary, a field made for it | power out within 2e-5; field within 5e-4 at two points |
| Walls of $\mu_r$ = 100, 4e7 S/m | power lost within 1e-3 |
| Sweep at 8 and 13 GHz with copper walls and an `absorbing` end | each row within 4e-4 of its own reflection |
| Plane wave in air against a block of 1e4 S/m in which only the heat is solved, `duty_factor` 0.25, with and without a `thermal_contact` at the face | heat of the wall within 5e-5 of the exact one; temperature of the block and of the air within 1e-4 of that of this heat |
| Plane wave between plates into a slab whose permittivity, losses and conductivity follow the temperature, against the wave and the heat integrated on their own in one dimension; the wave gives 2.5 times the heat of the cold slab; 1.5 mm cells | power within 2e-5, temperature rise within 6.4e-4 at three points; with 1 mm, 4e-6 and 2.9e-4 |
| The same with losses in $1 / T$, a table left behind at 320 K, and the heat solved in the slab only; 2 mm cells | 1.5e-4 and 8.1e-4 |
| The same with a `matched_layer` behind the source, a rise of 168 K; 1.5 mm cells | 4e-5 and 1.6e-4 |
| Uniform field in an insulated box whose losses follow the temperature, transient, backward Euler and BDF2 | every step within 1e-7 of the scalar equation of the same scheme |
| Heat of the load and of the walls of a WR-90 guide, `duty_factor` 0.5 | leaves by the ends at 300 K to 1e-6 |
| WR-90 guide of copper and of a metal of 1e4 S/m, 30 mm, against $\alpha = R_s (2 b \pi^2 + a^3 k^2) / (a^3 b \beta k \eta)$ | power lost in the walls within 4e-4 and 8e-3 |
| Powers with walls, an absorbing end, losses in the regions and a port | add up to 1 within 1e-5, by construction |
| Ports with different media, a guide turned by 45°, a bend turned by 90°, $S_{12} = S_{21}$ | as above; reciprocity to rounding |
| Ten lowest modes of a box of 1 × 0.6 × 0.8 m, two of them double, `max_size` 0.1 m | none missing, none extra; $\omega^2$ within 2.8e-4 for degree 2 (rate 4.5) and 1.7e-2 for degree 1 (2.3) |
| The same with $\varepsilon_r$ = 4 in half of the height, against the transcendental equations of TE and TM | within 7.2e-4 (rate 3.8) and 3.1e-2 (2.3) |
| $\mu_r$ = 3 and $\varepsilon_r$ = 2 in half of the height | within 7.6e-4 |
| Magnetic walls all around; metal ends and magnetic sides, with a static field | the frequencies of the closed solutions; one mode at 0 Hz, uniform; $\int \varepsilon |\mathbf{E}|^2$ = 1 J |
