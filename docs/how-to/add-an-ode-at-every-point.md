# Add an ODE at every point (state variables)

Some quantities do not diffuse: a degree of cure, a damage or fatigue counter, a pore
density, a bound concentration. Each point obeys its own ordinary differential equation,
`dy/dt = rate`, driven by the fields solved there. Write it in the model file under
`state_variables` (ADR 0042); no module and no code are needed.

## A minimal model

A resin slab 1 cm thick is held at 150 °C on one face; the degree of cure `cure` (0 to 1)
follows an Arrhenius rate of the local temperature:

```yaml
schema_version: 2
name: curing_slab
description: A resin slab heated on one face; the degree of cure follows an Arrhenius rate.

geometry:
  space: 1d
  regions: [resin]
  boundaries: [heated, cooled]
  source:
    primitive: interval
    size: [1 cm]
    sides: {heated: xmin, cooled: xmax}

mesh:
  max_size: 0.25 mm

materials:
  resin:
    regions: resin
    properties:                       # illustrative values
      thermal_conductivity: 0.2 W/(m*K)
      density: 1200 kg/m^3
      heat_capacity: 1500 J/(kg*K)

parameters: {A: 2e5 1/s, Ea: 60 kJ/mol, R_gas: 8.314 J/(mol*K)}

physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: heated, temperature: 150 degC}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient: 10 W/(m^2*K)
        external_temperature: 20 degC
    initial: {temperature: 20 degC}

state_variables:
  cure:                               # degree of cure, 0 to 1
    physics: heat                     # integrated after every accepted step of heat
    unit: "1"
    initial: 0
    rate: "A*exp(-Ea/(R_gas*temperature))*(1 - cure)"   # in 1/s; affine in cure

studies:
  oven:
    steps:
      - type: transient
        span: {end: 30 min, step: 10 s}
        output_every: 18              # one output every 3 min

probes:
  middle: {point: [5 mm]}

output:
  region_aggregates: [cure]
  region_integrals:
    cured_fraction: {expression: "if(cure > 0.9, 1, 0)", operation: mean, physics: heat}
```

```bash
omphys validate curing_slab.yaml   # checks names, units and the dimension of the rate
omphys run curing_slab.yaml
```

`omphys validate` refuses a rate whose dimension is not the variable's unit per second
(`the rate has the dimension of dimensionless, not that of 1 per second`).

## What to write

- `physics` is the *carrier*: the variable lives on its mesh, is integrated after each of
  its accepted transient steps (quasi-static steps too) and sees the fields it sees. A
  stationary step keeps the values.
- `regions` (optional) restricts the variable; it is zero elsewhere. Default: the
  carrier's regions.
- `unit` (default `"1"`) and `initial`: a quantity of that unit's dimension
  (`initial: 1.5e9 1/m^2`; a bare number only for a dimensionless variable, as above), or
  `{expression: ...}` of the coordinates.
- `rate`: an expression in the unit per second. It may read the variable itself, the
  fields (`temperature`, another physics' field) and their gradients
  (`norm(grad(electric_potential))`), the other state variables, `x`, `y`, `z`, `t` and
  the parameters.
- `scheme`: `exponential` for a rate affine in the variable (`a - b*y`, as above: exact
  for frozen coefficients, stable however stiff), `explicit` (Heun) or `implicit`
  (trapezoid, Newton at every point), all second order. Left out: `exponential` when the
  rate allows it, `implicit` otherwise.
- `degree` (optional): degree of the discontinuous elements that hold the values; default:
  the carrier's.

Every other expression reads the variable by name, as a field of the carrier: a source, a
boundary condition, a `pde` coefficient, a region integral or another rate. In the
carrier's own equations it enters through an explicit predictor over the step, which keeps
the time scheme's order. Its gradient is not available.

## A variable that rises by orders of magnitude within a cell

The values are integrated at the nodes and interpolated between them. If the variable is very steep in
space (an Arrhenius dose, `exp(-Ea/(R_gas*temperature))`) and its elements are of degree 2, the
interpolant passes below zero between the nodes, and an equation that reads `exp(-dose)`,
`sqrt(dose)` or a power gets a value that no point ever had. Measured in a slab of
10 mm on four cells, with heat removed in proportion to `exp(-dose)`:

| Variable | Largest error of the temperature |
| --- | --- |
| left as it is, degree 2 as its carrier | 43 K |
| `max(dose, 0)` in the equation | 3.3 K |
| `degree: 1` | 0.85 K |
| `degree: 0` | 0.18 K |
| `coupling: implicit` | 0.13 K |

The run warns of it. If Newton's method fails instead, its error names the variable and says what to do.

So give such a variable `coupling: implicit`, or `degree: 0` or `1`, and compare two meshes. The
thermal damage of `bioheat` needs none of this ([theory](../theory/bioheat.md)).

The run says so, in its output and in the manifest's notes:

```text
WARNING: state variable dose (physics heat): it is positive at the nodes of its elements but negative
between them, down to -17.6 at t = 60 s, when its largest value was 3e+04 (first at t = 5 s). ...
```

It comes when an expression of the model reads the variable between the nodes, the variable was never
negative at a node, and the value is below zero by more than 0.1 % of the largest one or, for a variable
without a unit, by more than 0.01. For a variable with a unit whose values cover many orders of magnitude, a
smaller dip may matter and is not noted. The warning is about the sign only: without it, still compare two
meshes. A `maximum` is not looked at.

## Keep the highest value instead: `maximum`

Some properties remember the worst a point has seen: the highest temperature of a cycle, the
highest electric field of a pulse. Write `maximum` in place of `rate` (ADR 0068):

```yaml
state_variables:
  hottest:
    physics: heat
    unit: K
    maximum: "temperature"
```

After every accepted step the variable is raised to the value of the expression where that is
higher; it never falls. It is 0 at the start unless `initial` says otherwise. The physics that
carries it, and those solved with it, read the highest value with that of the instant being
solved included. Only computed instants count: a peak between two steps is missed.

## When the field and the state drive each other fast: `coupling: implicit`

The explicit predictor lets the field lag the state by one step. When the state changes a
lot within a step *and* feeds back into the field (a conductivity that rises as pores open
during a pulse, a relaxation whose rate `k` makes `k·Δt` larger than about 1), the lag
needs small steps: in a relaxation `dp/dt = -k·u` with `u = p`, the explicit coupling at
`k·Δt = 2` gives `p = -1` where the solution is `0.018`. Ask for the implicit coupling:

```yaml
state_variables:
  cure:
    physics: heat
    rate: "A*exp(-Ea/(R_gas*temperature))*(1 - cure)"
    initial: 0
    coupling: implicit          # solve the field and the state together in each step
```

What it does depends on the physics that carries the variable:

- **With a time derivative** (heat, a species, a transient `pde`): the variable takes the
  time scheme of the step and is solved inside the field's equations, in one solve per step.
  Use it for every fast *exchange*, where the field's equation gives what the state takes
  (binding, trapping, a phase that stores): nothing is lost, however large the rate constant
  times the step. With the default `explicit` the two amounts differ, and above about 1 the
  field stops changing; the run warns when the difference passes 5 %. The variable's own
  `scheme` is not used, so with backward Euler it is first order: where nothing is exchanged
  and the state varies little over a step, `explicit` is more accurate.
- **Quasi-static** (no time derivative): each step is solved again, with the state the
  field's own solution gives, until the state at the end of the step changes by less than
  `coupling_tolerance` (1e-8 by default) times its size. Second order; 3 to 4 solves per step
  in the tests, up to 8 with a strong coupling at a large step (the count is in the
  `engine.notes` of `manifest.json`). A looser tolerance (1e-6) saves solves when the
  tolerance of the rest of the model is no tighter.

Keep the default (`explicit`) when the state varies little over a step and exchanges nothing
with the field: there it is as accurate and cheaper.

## What the run writes

With the model above (stem `oven_heat`):

| File | Content |
|---|---|
| `oven_heat.xdmf`, `oven_heat_probes.csv` | the temperature, as without the block |
| `oven_heat_cure.xdmf` | the degree of cure at the output instants |
| `oven_heat_cure.bp` | the same, lossless, in its discontinuous elements (a folder, see [Run a model](run-a-model.md)) |
| `oven_heat_cure_probes.csv` | `cure` at the probe `middle` |
| `oven_heat_cure_regions.csv` | `cure_min`, `cure_max`, `cure_mean` per region and instant |
| `oven_heat_regions.csv` | `cured_fraction`: share of the slab with `cure > 0.9` |

The full description of the block is in the
[model file reference](../reference/model-couplings.md#state-variables-odes-per-point). To set
a scalar at given instants (a sampled sensor, a reset between pulses), see
[Set a value at given instants (events)](set-a-value-with-events.md).
