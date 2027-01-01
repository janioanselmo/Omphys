# omphys-battery (preview)

Application module of [Omphys](https://github.com/janioanselmo/Omphys)
(`ModuleKind.APPLICATION`, ADR 0065): lithium-ion cells heat regions of a
heat transfer model. Each cell takes the mean temperature of its regions and gives its heat, at
every time step; conduction, heat capacity and cooling are those of the thermal model.

**This is a preview:** what is below is verified, but options and defaults may still change between
minor versions.

The electrochemistry is solved by [PyBaMM](https://pybamm.org) (BSD-3-Clause), which this
package does not install by itself. It brings CasADi and SuiteSparse's KLU, which are LGPL:

```bash
pip install "omphys-battery[pybamm]"
```

`omphys validate` works without PyBaMM; `omphys run` says what to install. PyBaMM can send usage
data to its developers: this module turns that off before importing it.

```yaml
physics:
  heat:
    type: heat_transfer
    sources:
      - {type: heat_source, regions: jelly_roll, power_density: {expression: q_cell}}
co_simulation:
  type: battery_cell
  study: discharge
  exchange: implicit            # optional; explicit is the default
  at_limit: stop                # optional: a voltage limit ends the run normally, not in error
  interfaces:                   # one or more cells
    cell:
      regions: jelly_roll
      physics: heat
      read: {q_cell: W/m^3}       # the name the source reads
      model: SPMe                 # SPM, SPMe or DFN
      parameters: ORegan2022      # a published parameter set, by name
      current: 5 A                # positive on discharge; or a table in time
      initial_soc: 1.0            # optional; 1 is full
```

A time window is a step of the study. The cells have no electrical connection. `2d_axisymmetric`
or `3d` with the whole cell in the model, and `scheme: backward_euler` (the default). Every key and
result: [reference](https://janioanselmo.github.io/Omphys/reference/model-couplings.html#battery-cell). Step by step:
[Heat a model with a battery cell](https://janioanselmo.github.io/Omphys/how-to/heat-a-model-with-a-battery-cell.html).
Equations and verification: [Battery cells](https://janioanselmo.github.io/Omphys/theory/battery-cells.html). A whole model:
[`examples/multiphysics/battery_discharge`](https://github.com/janioanselmo/Omphys/tree/main/examples/multiphysics/battery_discharge).

`omphys run` also needs the FEM engine (FEniCSx): on Linux from conda-forge, on Windows in WSL or
Docker ([Getting started](https://janioanselmo.github.io/Omphys/tutorials/getting-started.html)). The engine image and the
installers of the same version hold this module, without PyBaMM.

## Layout (ADR 0008)

| Item | Where |
| --- | --- |
| Manifest | `src/omphys_battery/manifest.py` |
| Settings and checks (domain) | `src/omphys_battery/domain/` |
| The cell solved by PyBaMM | `src/omphys_battery/infrastructure/electrochemistry.py` |
| Time-window participant (FEniCSx) | `src/omphys_battery/infrastructure/fenicsx/` |
| Tests | `tests/` (unit), `tests/integration/` (marker `battery`: with PyBaMM) |
| Comparison with measured discharges | `benchmarks/lgm50_discharge/` (data CC BY 4.0) |
| Entry points | `pyproject.toml`: `omphys.modules`, `omphys.cosimulation`, `omphys.fenicsx.cosimulation` |

There is no weak form here: the equation is that of `omphys-heat`, and the exchange with a
region is the core's. The manufactured solution of that exchange is in
`core/tests/integration/test_cosimulation_regions.py`.
