# Joule heating of a copper wire (multiphysics)

In this tutorial you couple two physics: the current through a copper wire
heats it, and the hotter copper conducts less. You will read the model block
by block, see how `omphys validate` reports the coupled group, run it, read the
fixed-point iterations, the Joule power and the temperature, and check them
against an energy balance you can do by hand.

The model is `examples/multiphysics/joule_wire/model.yaml` in the repository.
It needs the modules `omphys-electric`, `omphys-heat` and
`omphys-multiphysics`; the theory is in
[Coupled physics and Joule heating](../theory/multiphysics.md). Read the
[busbar tutorial](electric-busbar.md) and the
[heat tutorial](first-heat-simulation.md) first if you have not.

## What you need

- Omphys with the three modules and the FEM engine
  ([Getting started](getting-started.md)); `omphys modules` lists the
  coupling `joule_heating`.
- [ParaView](https://www.paraview.org/) to look at the result.

Run every command from the repository root.

## What you will build

A copper wire 2 mm in diameter and 10 cm long, with 10 mV between its ends,
cooled by still air at 293 K through its surface ($h$ = 20 W/(m²·K)); the ends
are thermally insulated, as in a long wire. Two links tie the physics together:

- the current heats the copper with the power density $\sigma |\nabla V|^2$
  (W/m³): electric → heat, through a **coupling** entry;
- the conductivity falls with the temperature, $\sigma(T)$: heat → electric,
  through a **material table** in `temperature`.

The two physics read each other, so they form one coupled group and are solved
together.

**Estimate.** The field is axial and uniform, $E = U/L$ = 0.1 V/m. The radial
temperature drop inside the wire is tiny ($q R^2 / (4k) \approx 0.35$ mK), so
the wire sits at the surface temperature, where the Joule heat per unit length
balances the convection:

$$
\sigma(T) E^2 \pi R^2 = h \, 2\pi R \, (T - T_\infty)
\quad\Rightarrow\quad
T = T_\infty + \frac{\sigma(T) E^2 R}{2 h} .
$$

With $\sigma(T)$ interpolated in the table below, the fixed point is
$\sigma \approx 5.65\times10^{7}$ S/m and $T \approx 307.1$ K: a rise of
14 K. Then $I = \sigma E \pi R^2 \approx 17.75$ A and $P = U I \approx 0.1775$ W.

## 1. Read the model

```yaml
schema_version: 1
name: joule_wire
description: Copper wire, 2 mm in diameter and 10 cm long, 10 mV between its ends.

geometry:
  space: 2d_axisymmetric
  regions: [wire]
  boundaries: [terminal, ground_end, surface]
  # r from the axis (xmin) to the surface (xmax); z along the wire.
  source:
    primitive: rectangle
    size: [1 mm, 10 cm]
    sides: {terminal: ymin, ground_end: ymax, surface: xmax}
```

The wire is a solid of revolution, so the model is `2d_axisymmetric`: a
rectangle in the (r, z) plane, r from 0 to the radius 1 mm and z along the
wire. The sides `xmin`/`xmax` of the rectangle are the axis and the outer
surface, `ymin`/`ymax` the two ends. The axis needs no condition. Every
integral is taken over the full revolution, so currents are in A and powers
in W (not per metre of depth).

```yaml
mesh:
  max_size: 0.25 mm
```

```yaml
materials:
  copper:
    regions: wire
    properties:
      thermal_conductivity: {value: 400 W/(m*K), reference: crc}
      # rho(T) = rho0 (1 + alpha (T - 293 K)), alpha = 3.93e-3 1/K: sigma = 1 / rho.
      electrical_conductivity:
        table:
          temperature: [293 K, 313 K, 333 K, 353 K]
          value: [5.96e7 S/m, 5.52e7 S/m, 5.14e7 S/m, 4.81e7 S/m]
        reference: crc
    references:
      crc:
        citation: >-
          ...
```

One material for both physics. The electrical conductivity is a **table in
temperature**, interpolated linearly between the points. Writing it in
`temperature`, a field that the heat physics solves, is all it takes for the
electric physics to read the temperature: no coupling entry is needed for this
direction.

```yaml
physics:
  electric:
    type: electric_currents
    discretization: {degree: 2}
    boundary_conditions:
      - {type: electric_potential, boundaries: terminal, electric_potential: 10 mV}
      - {type: ground, boundaries: ground_end}
  heat:
    type: heat_transfer
    discretization: {degree: 2}
    # The ends are insulated (a long wire); the surface loses heat to still air.
    boundary_conditions:
      - type: convection
        boundaries: surface
        heat_transfer_coefficient: 20 W/(m^2*K)
        external_temperature: 293 K
```

Two physics on the same region, each with its own conditions: for the electric
physics the surface is insulated (no condition), for the heat physics the ends
are. Both use quadratic (P2) elements.

```yaml
couplings:
  joule:
    type: joule_heating
    physics: {electric: electric, heat: heat}
```

The coupling `joule_heating`, from `omphys-multiphysics`, adds
$\sigma|\nabla V|^2$ to the heat equation. Its two **roles**, `electric` and
`heat`, are bound to the labels of the physics in this file (here the same
words). By default it acts on every region the two physics share; `regions:`
would restrict it.

```yaml
studies:
  steady:
    steps:
      - type: stationary
        coupling: {tolerance: 1e-8}
```

A stationary step. The coupled group is solved **segregated** by default: each
physics in turn, the other held, until both stop changing (a fixed point).
`coupling:` sets that loop: here a relative tolerance of 10⁻⁸ (the defaults are
`tolerance: 1e-6`, `max_iterations: 30`, `relaxation: 1.0`).
`coupling_strategy: monolithic` would solve both fields with one Newton's
method instead; see [Choose a coupling strategy](../how-to/choose-a-coupling-strategy.md).

```yaml
probes:
  axis: {point: [0 mm, 5 cm]}
  surface: {point: [1 mm, 5 cm]}
```

Two points at mid-length: on the axis and on the surface. Coordinates are
(r, z).

## 2. Check the model

```bash
omphys validate examples/multiphysics/joule_wire/model.yaml
```

```text
ok  examples/multiphysics/joule_wire/model.yaml: model joule_wire with 1 region(s), 2 physics, 1 study(ies)
    study steady, step 1: solves electric + heat; coupled: electric + heat, segregated (tolerance 1e-08, at most 30 iterations, relaxation 1)
      electric reads temperature from heat (material model/copper: electrical_conductivity)
      heat reads electric_potential from electric (coupling joule)
```

For coupled models `omphys validate` also prints the solve plan: which physics
each step solves, which of them form a coupled group, with what strategy and
settings, and what each physics reads from the others and why. Replace the
table by a constant, `electrical_conductivity: 5.96e7 S/m`, and validate
again: the loop is gone, and the plan becomes a one-way chain, each physics
solved once:

```text
    study steady, step 1: solves electric, then heat
      heat reads electric_potential from electric (coupling joule)
```

Undo the change before going on.

## 3. Run it

```bash
omphys run examples/multiphysics/joule_wire/model.yaml
```

```text
ok  examples/multiphysics/joule_wire/model.yaml: 4154 cells, 2482 vertices
    electric: Lagrange P2 elements
    heat: Lagrange P2 elements
    electric.electric_potential: 0 to 0.01 V
    electric.current_density: -1.38241e-05 to 5.64929e+06 A/m^2
    heat.temperature: 307.123 to 307.124 K
    electric.current through terminal: -17.7478 A
    electric.current through ground_end: 17.7478 A
    electric.current through surface: 0 A
    heat.heat_flow through terminal: 0 W
    heat.heat_flow through ground_end: 0 W
    heat.heat_flow through surface: 0.177478 W
    electric.electric_potential at probe axis: 0.005 V
    electric.electric_potential at probe surface: 0.005 V
    heat.temperature at probe axis: 307.124 K
    heat.temperature at probe surface: 307.123 K
    coupling (steady, step 1): electric + heat; segregated (tolerance 1e-08, at most 30 iterations, relaxation 1): 2 iteration(s) in 1 solve(s), at most 2 per solve; last residuals electric 3.42e-15, heat 1.78e-13
    joule.joule_power (region wire): 0.177478 W
    joule.joule_power (total): 0.177478 W
    results in examples/multiphysics/joule_wire/results/joule_wire
```

Read it from the bottom up:

- **The coupling line.** The group `electric + heat` converged in 2 fixed-point
  iterations. So few because the potential stays linear along the wire
  whatever σ is (σ is uniform over the cross-section), so only the temperature
  level moves, and the heat solve already accounts for the dependence of
  σ(T)|∇V|² on its own unknown. The last residuals are at round-off.
- **The Joule power**, 0.177478 W, equals the heat leaving through `surface`,
  0.177478 W, and the electric power $U I$ = 0.01 V × 17.7478 A. Nothing
  leaves through the insulated ends.
- **The temperature** is 307.123 K, 14.1 K above the air, with 0.35 mK between
  the axis and the surface.

## 4. Read the results

```text
examples/multiphysics/joule_wire/results/joule_wire/
├── steady_electric.xdmf, steady_electric.h5   # potential
├── steady_heat.xdmf, steady_heat.h5           # temperature
├── steady_electric.bp, steady_heat.bp         # the P2 fields at full order (ADIOS2)
├── steady_electric_current_density.xdmf, .h5, .bp   # J = -σ(T)∇V (A/m²): cell values, and DG1
├── steady_electric_probes.csv, steady_heat_probes.csv
└── manifest.json
```

The manifest has a `coupling` entry per step under `engine` (abridged):

```json
"coupling": [{
  "study": "steady", "step": 1,
  "groups": [["electric", "heat"]],
  "strategy": "segregated", "tolerance": 1e-08, "max_iterations": 30, "relaxation": 1.0,
  "solves": 1, "iterations": 2, "max_iterations_per_solve": 2,
  "residuals": {"electric": 3.415820340198856e-15, "heat": 1.7766528916770087e-13},
  "changes": {"electric": 6.182325875024593e-13, "heat": 0.0},
  "couplings": ["joule"],
  "quantities": [
    {"coupling": "joule", "name": "joule_power", "region": "wire", "unit": "W", "value": 0.17747753567600058},
    {"coupling": "joule", "name": "joule_power", "region": null, "unit": "W", "value": 0.17747753567600058}
  ]
}]
```

`region: null` is the total over all the coupling's regions. The boundary
quantities hold the currents (−17.74775356760034 A on `terminal`) and the heat
flows (0.1774775356757299 W on `surface`), and the temperature probe file

```text
time [s],probe,index,r [m],z [m],temperature [K]
0.0,axis,0,0.0,0.05,307.1235666254976
0.0,surface,0,0.001,0.05,307.1232135452805
```

## 5. Open it in ParaView

1. *File → Open*, choose `steady_heat.xdmf` with the *Xdmf3 Reader S* (not the
   plain *XDMF Reader*, which crashes on these files). *Apply*. The model is
   the (r, z) half-section: x is r, y is z.
2. Colour by `temperature` and rescale to the data range: the temperature
   varies only across the radius, by 0.35 mK, warmest on the axis.
3. Open `steady_electric.xdmf` and colour by `electric_potential`: it falls
   linearly along the wire, from 10 mV to 0.

## 6. How it is verified

Against the estimate of the beginning:

| Quantity | Estimate | Computed |
| --- | --- | --- |
| σ at the fixed point | 5.649 × 10⁷ S/m (table at 307.123 K) | (consistent) |
| Temperature | 293 + σE²R/(2h) = 307.123 K | 307.1232 K (surface) |
| Axis minus surface | qR²/(4k) = 0.353 mK | 0.353 mK |
| Current | σEπR² = 17.748 A | 17.7478 A |
| Joule power | U I = 0.17748 W | 0.177478 W = heat leaving |

The Joule power equals $U I$ and the heat flow through the surface to about
10 significant digits: the energy balance of the coupled solution closes.

The integration tests of the module (`modules/multiphysics/tests/integration/`,
serial and with `mpirun -n 2`):

- `test_joule_analytic.py`: the wire with constant σ against the parabolic
  profile $T(r) = T_s + \sigma (U/L)^2 (R^2 - r^2)/(4k)$, exact to 1e-9 K in
  2D axisymmetric (P2), and within 1.7e-3 on a 3D cylinder; the Kohlrausch
  relation for σ(T), in 1D and 3D.
- `test_joule_mms.py`: coupled manufactured solutions with σ(T) and Joule
  heating, both strategies: in space P1 rate 1.99 and P2 3.11; in time backward
  Euler 0.98 and Crank-Nicolson 2.08.
- `test_joule_energy.py`: in transient steps, stored heat plus losses equal
  the Joule input at every step, to 3e-13.
- `test_joule_monolithic.py`: the monolithic strategy against the segregated
  one, and a strongly coupled case where only the monolithic converges.

The full table is in
[Coupled physics: verification](../theory/multiphysics.md#verification).

## Try next

- Solve the same model with `coupling_strategy: monolithic` under `steady:`
  (and drop the step's `coupling:` line, which applies only to the segregated
  loop): the same temperature, current and Joule power, now from one Newton's
  method on both fields,

  ```text
  coupling (steady, step 1): electric + heat; monolithic (tolerance 1e-08, at most 25 iterations): 3 iteration(s) in 1 solve(s), at most 3 per solve; last residuals electric 3.47e-15, heat 8.93e-11
  ```
