# A parametric sweep: a cooling fin

In this tutorial you solve one model for several values of one of its data,
with `omphys sweep`, and read all the answers from one table. The model is a
straight aluminium fin; you vary the heat transfer coefficient $h$ of the air
from still air to a strong fan, and compare the tip temperature and the heat
the fin takes from its base with the fin formula of the textbooks.

The model is `examples/thermal/fin_sweep/model.yaml` in the repository. It
needs only `omphys-heat`. The sweep is described in ADR 0031 and in
[Run a parameter sweep](../how-to/run-a-parameter-sweep.md); read the
[heat tutorial](first-heat-simulation.md) first if you have not.

## What you need

- Omphys with `omphys-heat` and the FEM engine
  ([Getting started](getting-started.md)).
- Python with its standard library to read the table; matplotlib if you want
  the plot.

Run every command from the repository root.

## What you will build

A fin 100 mm long and 2 mm thick, long in the third direction (a plane 2D
model, per metre of depth), of an aluminium alloy with $k$ = 200 W/(m·K). Its
base is held at 100 °C; air at 20 °C cools both faces and the tip, with $h$ =
5, 10, 25, 50 and 100 W/(m²·K).

The fin is thin, so its temperature hardly varies across the thickness, and
the excess temperature $\theta = T - T_\text{air}$ follows the fin equation
$\theta'' = m^2 \theta$ with $m = \sqrt{hP/(kA)} = \sqrt{2h/(kd)}$ (perimeter
2 and section $d$ per metre of depth). With a convective tip (Incropera,
*Fundamentals of Heat and Mass Transfer*, table 3.4, case A):

$$
\frac{\theta(L)}{\theta_b} = \frac{1}{\cosh mL + \frac{h}{mk}\sinh mL},
\qquad
q_b = k d\, m\, \theta_b\,
\frac{\sinh mL + \frac{h}{mk}\cosh mL}{\cosh mL + \frac{h}{mk}\sinh mL} .
$$

$mL$ goes from 0.5 to 2.24 over the sweep: from a fin that is almost at its
base temperature to one whose tip is close to the air.

## 1. Turn the data into parameters

```yaml
schema_version: 1
name: fin_sweep
description: Aluminium fin 100 mm long and 2 mm thick, base at 100 degC, air at 20 degC, five h.

# Named constants; values below refer to them as $name or $(expression).
parameters:
  k: 200 W/(m*K)             # aluminium alloy, round value
  L: 100 mm                  # length of the fin
  d: 2 mm                    # thickness (t is the time)
  h: 25 W/(m^2*K)            # heat transfer coefficient on the faces and the tip
  T_base: 100 degC
  T_air: 20 degC
```

`parameters` gives names to the values, with their units. Below, `$h` stands
for the value of `h`, and `$(d/4)` for a value computed from the parameters.
A name may not be one the expressions already use: `t` is the time, so the
thickness is `d`; `omphys validate` says so if you try.

## 2. Say what varies: the sweep block

```yaml
sweep:
  parameters:
    h: [5 W/(m^2*K), 10 W/(m^2*K), 25 W/(m^2*K), 50 W/(m^2*K), 100 W/(m^2*K)]
  results: ["probe.tip.*", "boundary.heat.heat_flow.base"]
```

- `parameters` lists the values of each swept parameter; it must be declared
  above, and its values must have the same dimension. A range also works:
  `{start: 5 W/(m^2*K), stop: 100 W/(m^2*K), num: 5}`, or with
  `scale: log` for a geometric series.
- With several swept parameters, `combine: product` (the default) solves
  every combination and `combine: zip` pairs the i-th values.
- `results` chooses the columns of the table: here the probe at the tip and
  the heat flow through the base. Without it, every scalar result goes in.

The rest of the model uses the parameters:

```yaml
geometry:
  space: 2d                  # a section of a long fin, per metre of depth
  regions: [fin]
  boundaries: [base, tip, faces]
  source:
    primitive: rectangle
    size: [$L, $d]
    sides: {base: xmin, tip: xmax, faces: [ymin, ymax]}

mesh:
  max_size: $(d/4)           # four elements across the thickness

materials:
  aluminium:
    regions: fin
    properties:
      thermal_conductivity: $k

physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: base, temperature: $T_base}
      - type: convection
        boundaries: [faces, tip]
        heat_transfer_coefficient: $h
        external_temperature: $T_air

studies:
  steady:
    steps:
      - type: stationary

probes:
  tip: {point: [$L, $(d/2)]}   # the middle of the tip
```

`faces: [ymin, ymax]` groups the two long sides under one name. Because the
geometry, the mesh and the probe read `$L` and `$d`, sweeping the length or the
thickness instead would mesh each point again, with the probe still at the tip.

## 3. Check the model

```bash
omphys validate examples/thermal/fin_sweep/model.yaml
```

```text
ok  examples/thermal/fin_sweep/model.yaml: model fin_sweep with 1 region(s), 1 physics, 1 study(ies)
    parameters: k = 200 W/(m*K), L = 0.1 m, d = 0.002 m, h = 25 W/(m^2*K), T_base = 373.15 K, T_air = 293.15 K
    sweep: 5 point(s): h (5 values), product
```

The parameters, in SI units where a conversion is needed, and the size of the
sweep. `omphys run` on this file solves the model once, with the values under
`parameters` (h = 25); `--set` changes a value for one run:

```bash
omphys run examples/thermal/fin_sweep/model.yaml --set 'h=30 W/(m^2*K)' -o results/h30
```

## 4. Run the sweep

```bash
omphys sweep examples/thermal/fin_sweep/model.yaml
```

```text
ok  point_000 (h = 5 W/(m^2*K)): done
ok  point_001 (h = 10 W/(m^2*K)): done
ok  point_002 (h = 25 W/(m^2*K)): done
ok  point_003 (h = 50 W/(m^2*K)): done
ok  point_004 (h = 100 W/(m^2*K)): done
ok  examples/thermal/fin_sweep/model.yaml: 5 point(s): 5 solved, 0 finished earlier, 0 failed
    summary in examples/thermal/fin_sweep/results/fin_sweep: sweep.csv, sweep.json
```

Each point is a full run in its own folder, `point_000` to `point_004`, with
its fields, probes and `manifest.json` (which records the values used). Run
the command again and nothing is solved: every point is already finished.
`--jobs 2` would solve two points at a time.

## 5. Read the table

`examples/thermal/fin_sweep/results/fin_sweep/sweep.csv`, one row per point,
SI units, full precision:

```text
point,folder,status,h [W/(m^2*K)],probe.tip.heat.temperature [K],boundary.heat.heat_flow.base [W/m]
0,point_000,done,5.0,363.93234856148644,-74.56595300398496
1,point_001,done,10.0,356.3409835017883,-138.76995699323328
2,point_002,done,25.0,339.98614158405906,-290.0550905764487
3,point_003,done,50.0,324.28253720545575,-466.07733355303884
4,point_004,done,100.0,309.69987849733207,-700.02298482256
```

A boundary heat flow is positive where the heat leaves; it enters the fin at
the base, so it is negative here. The same table, with the units and the
status of every point, is in `sweep.json`.

## 6. Compare with the fin formula

A few lines of Python read the table and put the formula beside it:

```python
import csv
import math

k, L, d, T_base, T_air = 200.0, 0.1, 0.002, 373.15, 293.15
theta_b = T_base - T_air

print(f"{'h':>6} {'T_tip':>9} {'formula':>9} {'q_base':>8} {'formula':>8}")
with open("examples/thermal/fin_sweep/results/fin_sweep/sweep.csv", newline="") as f:
    for row in csv.DictReader(f):
        h = float(row["h [W/(m^2*K)]"])
        tip = float(row["probe.tip.heat.temperature [K]"])
        q = -float(row["boundary.heat.heat_flow.base [W/m]"])  # enters the fin
        m = math.sqrt(2 * h / (k * d))  # perimeter 2 and section d, per metre of depth
        b = h / (m * k)
        c, s = math.cosh(m * L), math.sinh(m * L)
        tip_exact = T_air + theta_b / (c + b * s)
        q_exact = k * d * m * theta_b * (s + b * c) / (c + b * s)
        print(f"{h:6.0f} {tip:9.3f} {tip_exact:9.3f} {q:8.2f} {q_exact:8.2f}")
```

```text
     h     T_tip   formula   q_base  formula
     5   363.932   363.932    74.57    74.57
    10   356.341   356.340   138.77   138.77
    25   339.986   339.984   290.06   290.06
    50   324.283   324.279   466.08   466.10
   100   309.700   309.696   700.02   700.08
```

The largest differences are 4.2 mK at the tip and 8 × 10⁻⁵ in the heat flow,
both at $h$ = 100. They grow with $h$ because the formula is one-dimensional:
it ignores the temperature drop across the thickness, which the 2D model
keeps. That drop is measured by the Biot number $h d / (2k)$, 5 × 10⁻⁴ at
$h$ = 100.

To see the trend, plot the same columns (matplotlib is not a dependency of
Omphys; install it if you want the figure):

```python
import csv

import matplotlib.pyplot as plt

hs, tips = [], []
with open("examples/thermal/fin_sweep/results/fin_sweep/sweep.csv", newline="") as f:
    for row in csv.DictReader(f):
        hs.append(float(row["h [W/(m^2*K)]"]))
        tips.append(float(row["probe.tip.heat.temperature [K]"]) - 273.15)
plt.plot(hs, tips, "o-")
plt.xlabel("h [W/(m²·K)]")
plt.ylabel("tip temperature [°C]")
plt.savefig("fin_sweep.png")
```

The tip falls from 90.8 °C in still air to 36.5 °C under the strongest fan,
while the heat taken from the base grows from 75 to 700 W per metre of depth:
a stronger $h$ makes the fin work harder, but less of its length stays hot.

## How it is verified

The test `modules/heat/tests/integration/test_heat_fin_example.py` runs this
sweep and checks every point against the formula (tip within 0.01 K, heat
flow within 2 × 10⁻⁴). The sweep machinery itself is tested in
`modules/heat/tests/integration/test_heat_sweep.py`, serial and with
`mpirun -n 2`, on a wall and a plate whose closed forms are exact; that wall,
swept over three conductivities and four thicknesses, is the example
`examples/thermal/wall_sweep`.

## Try next

- Sweep the length too: add `L: {start: 25 mm, stop: 100 mm, num: 4}` under
  `sweep.parameters`. `combine: product` makes it 20 points, each meshed
  again; past $mL \approx 2$ a longer fin hardly takes more heat.
- Read the table from Python without the CSV: `omphys.interfaces.api.sweep`
  returns the same rows ([Run a parameter sweep](../how-to/run-a-parameter-sweep.md#from-python)).
