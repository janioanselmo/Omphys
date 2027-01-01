# Set a value at given instants (events)

A pulsed or cyclic problem often needs a value that changes only at known instants: a
sensor read every 30 s, the peak reached in each pulse, a reference reset at the start of
every cycle. Declare it in `global_variables` and change it with `events` (ADR 0043).

## A minimal model

An aluminium plate is heated by 20 kW/m² on one face while a thermostat, which reads a
sensor on the other face every 30 s, sees less than 60 °C:

```yaml
schema_version: 1
name: sampled_thermostat
description: A plate heated by a flux that a thermostat switches, reading a probe every 30 s.

geometry:
  space: 1d
  regions: [plate]
  boundaries: [heated, cooled]
  source:
    primitive: interval
    size: [2 cm]
    sides: {heated: xmin, cooled: xmax}

mesh:
  max_size: 0.5 mm

materials:
  aluminium:
    regions: plate
    properties:                       # illustrative values
      thermal_conductivity: 200 W/(m*K)
      density: 2700 kg/m^3
      heat_capacity: 900 J/(kg*K)

global_variables:
  sensed: {unit: K, initial: 20 degC}

physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - type: heat_flux
        boundaries: heated
        heat_flux: {expression: "if(sensed < 60[degC], 20[kW/m^2], 0[W/m^2])"}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient: 50 W/(m^2*K)
        external_temperature: 20 degC
    initial: {temperature: 20 degC}

events:
  read_sensor:
    physics: heat
    at: {start: 30 s, period: 30 s}   # or: at: {times: [30 s, 90 s]}
    set: sensed
    value: "temperature"
    probe: sensor                     # or: region: plate, aggregate: max | min | mean

probes:
  sensor: {point: [2 cm]}

studies:
  heating:
    steps:
      - type: transient
        span: {end: 20 min, step: 20 s}
        output_every: 6               # one output every 2 min
```

```bash
omphys validate sampled_thermostat.yaml
omphys run sampled_thermostat.yaml
```

## What to write

- `global_variables.<name>`: `unit` (default `"1"`) and `initial`, the value every study
  starts from. Every expression reads it by name: coefficients, sources, boundary
  conditions, rates of [state variables](add-an-ode-at-every-point.md), region integrals
  and the values of other events.
- `events.<name>`:
  - `physics`: whose transient steps carry the event (first-order steps, quasi-static
    ones included).
  - `at`: `{start, period}` with an optional `end` (instants `start + k*period`), or
    `{times: [...]}`, strictly increasing.
  - `set`: the global variable to change.
  - `value`: an expression with the dimension of that variable; it reads the fields and
    their gradients, the state variables, the global variables and `t`.
  - where to evaluate it: `probe` (a point probe), or `region` with `aggregate: max`
    (default), `min` or `mean`.

`omphys validate` checks that `set` names a global variable, that the probe or region
exists and that `value` has the variable's dimension.

## How the instants are handled

- The stepper ends a step at every event instant: a fixed step that would cross one is
  split there, the adaptive controller lands on it. The output instants do not change; in
  the model above the step of 20 s is split at 30 s, 90 s, 150 s...
- At an instant, after the step is accepted (and the state variables advanced), each event
  due evaluates its `value` and sets its variable, in the order of the model file. The
  equations use the new value from the next step on.
- Every change (study, event, variable, time, value in SI) is listed under `engine.events` in the
  run's `manifest.json`, and `omphys report` shows them.
- Not yet available: physics solved together with others in a coupled group, physics with
  inertia, and events triggered by a condition (only given instants).

The full description is in the
[model file reference](../reference/model-couplings.md#global-variables-and-events).
