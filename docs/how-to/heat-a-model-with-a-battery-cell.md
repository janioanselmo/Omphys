# Heat a model with a battery cell

The heat of a lithium-ion cell depends on its current, its charge, its temperature and what it did
before. The module `omphys-battery` solves the electrochemistry of the cell with the thermal model, step
by step: the cell gets the mean temperature of its regions and gives its heat. The equations and
their limits are in [Battery cells](../theory/battery-cells.md), every key in
[the reference](../reference/model-file.md#battery-cell), and a whole model, compared with
measurements, in `examples/multiphysics/battery_discharge`.

Is one temperature enough, and known? Then the cell's heat as a table in time in a `heat_source` does,
with no module.

## Install

The extra brings [PyBaMM](https://pybamm.org), which solves the cell:

```bash
pip install "omphys-battery[pybamm]"
```

The module is on PyPI from the first release after 1.2.0; before that, install it from a checkout:
`pip install -e core -e modules/heat -e "modules/battery[pybamm]"`.

`omphys validate` works without PyBaMM. Omphys turns off the usage data that PyBaMM can send.

## Draw the whole cell

The heat of a cell is in watts, for the whole of it. So the whole cell must be in the model: a cylinder
in `2d_axisymmetric`, or `3d`. Half a cell with a symmetry plane would get twice the density of heat.

A wound or stacked cell conducts far better along its foils than across them. Use one material with
principal values: in an axisymmetric model the first is across the layers of a roll and the second
along its axis.

```yaml
geometry:
  space: 2d_axisymmetric
  regions: [cell]
  boundaries: [side, bottom, top]
  source: {primitive: rectangle, size: [10.5 mm, 70 mm], sides: {side: xmax, bottom: ymin, top: ymax}}
materials:
  wound_cell:
    regions: cell
    properties:
      density: 2820 kg/m^3
      heat_capacity: 773 J/(kg*K)
      thermal_conductivity: {principal: [1.24 W/(m*K), 25.1 W/(m*K)]}
```

These properties are yours to give: those of the parameter set are not used. Check that density times
volume is the mass on a scale.

## Read the heat in a source

```yaml
physics:
  heat:
    type: heat_transfer
    sources:
      - {type: heat_source, regions: cell, power_density: {expression: q_cell}}
co_simulation:
  type: battery_cell
  study: discharge
  interfaces:
    my_cell:
      regions: cell
      physics: heat
      read: {q_cell: W/m^3}
      model: SPMe
      parameters: Chen2020
      current: 5 A
```

- **`q_cell`** is any name, the same in both places. Every region of the cell needs one source that
  reads it, and only one.
- **`model`**: start with `SPMe`; use `DFN` for high currents or to check it.
- **`parameters`**: a published set of PyBaMM, by name. Choose the one of your cell, or of the nearest in
  chemistry and capacity, and cite its paper. The current is that of the cell of the set, not
  scaled to yours.
- **`initial_soc`**: 1 is the upper voltage limit **of the set**, which may be above the voltage you charge
  to. `ORegan2022` goes to 4.4 V, and a cell charged to 4.2 V and rested starts there at 0.977.
- **`current`**: positive on discharge. For a profile give a table in time:
  `{table: {time: [0 s, 10 min, 20 min], value: [5 A, 0 A, -2 A]}, interpolation: previous}`.

For several cells write one interface each, with its own regions and its own name for the heat. They
see each other through the temperature only: there is no circuit between them.

## Discharge to the voltage limit

You seldom know when a discharge ends. Give a longer span and let the cell stop it:

```yaml
studies:
  discharge:
    steps:
      - {type: transient, span: {end: 75 min, step: 30 s}}
co_simulation:
  at_limit: stop
```

The run then finishes at the limit, and the manifest says when, under `stopped`. Without that line a
limit is an error, which is what you want when the cell should last to the end of the span.

## Read the results

`discharge_my_cell.csv` has the voltage, the state of charge, the heat and the mean temperature at
every step. In the manifest, under `co_simulation`, are the heat given and, for each cell, the largest
difference of temperature inside it.

## Check before you trust it

- **Is the step short enough?** Halve it and compare. The exchange is of first order; a step that moves
  less than about 1 % of the capacity was enough in the example (halving it moved the end by 0.03 K).
- **Is one temperature enough?** Look at `largest_temperature_difference`. When it is large against what
  changes the heat (a few kelvin), the heat is right on average only, and its place in the cell is
  not known.
- **Is the volume right?** A note gives the volume of the regions and that of the cell of the set. Far from
  1, one of them is another cell.
- **Is the cooling right?** The coefficient of the surface is rarely known. If you have a measured
  cooling at rest, fit it there and not on the discharge you want to predict, as the example does.
- **Do the parameters describe your cell?** In the
  [comparison](https://github.com/janioanselmo/Omphys/blob/main/modules/battery/benchmarks/lgm50_discharge/README.md)
  with measured discharges, a set made for the very type of cell gave the rise of temperature to 0.5 K
  of the measured ones, or within them, over three quarters of the discharge, and too much at its end.

## If something is wrong

- *needs PyBaMM, which is not installed*: install the extra in the environment that runs the model.
- *reached its minimum voltage at t = ...*: the discharge is longer than the cell; see `at_limit`
  above, or lower the current or raise `initial_soc`.
- *did not settle in 20 iterations*: with `exchange: implicit`, shorten the step.
- *could not be used with the model*: that set lacks something the model needs. The reference lists the
  sets that work.
