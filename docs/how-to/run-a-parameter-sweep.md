# Run a parameter sweep

A sweep solves one model for several values of its data (a conductivity, a
thickness, a boundary temperature) and gathers the results in one table
(RF-22, ADR 0031). The values become **parameters** of the model; a `sweep`
block says which ones vary and how; `omphys sweep` solves every point.

The example `examples/thermal/wall_sweep` sweeps a wall over three
conductivities and four thicknesses.

## 1. Turn the values into parameters

Declare named constants at the top of the model file, then refer to them where
the values were, as `$name`, or `$(expression)` for a value computed from them:

```yaml
parameters:
  k: 14.9 W/(m*K)
  L: 10 cm
  T_hot: 200 degC

geometry:
  space: 1d
  regions: [wall]
  boundaries: [hot_face, cooled_face]
  source: {primitive: interval, size: [$L], sides: {hot_face: xmin, cooled_face: xmax}}

mesh:
  max_size: $(L/10)              # ten elements whatever the thickness

materials:
  wall_material: {regions: wall, properties: {thermal_conductivity: $k}}

physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot_face, temperature: $T_hot}
      ...

probes:
  cooled: {point: [$L]}          # follows the thickness
```

- `$name` and `$(...)` work in **any** value of the file: material properties,
  boundary conditions and sources, initial values, mesh sizes, the dimensions
  of a Gmsh primitive (`size`, `origin`, `layers`), probe coordinates, study
  spans, the coefficients of a `pde` equation.
- Inside an expression, use the bare name:
  `temperature: {expression: "T_hot + 5[K/min]*t"}`.
- A parameter may be built from earlier ones: `A: $(W*H)`.
- Names: letters, digits and `_`, not starting with a digit; not `x`, `y`,
  `z`, `r`, `t`, `time`, `pi`, a function or a field the model solves.

Check it, and try a value by hand, without a sweep:

```bash
omphys validate model.yaml                    # prints the parameters
omphys run model.yaml --set 'L=12 cm' -o results/L12
```

`manifest.json` records the values used under `parameters`.

## 2. Add the sweep block

```yaml
sweep:
  parameters:
    k: [14.9 W/(m*K), 50 W/(m*K), 237 W/(m*K)]          # a list
    L: {start: 5 cm, stop: 20 cm, num: 4}               # 5, 10, 15, 20 cm
  combine: product                                      # every combination
  results: ["probe.*", "boundary.heat.heat_flow.*"]     # what goes in the table
```

Ranges:

| Form | Values |
| --- | --- |
| `{start: 5 cm, stop: 20 cm, num: 4}` | `num` values, both ends included |
| `{start: 1 W/(m^2*K), stop: 1 kW/(m^2*K), num: 4, scale: log}` | geometric: 1, 10, 100, 1000 |
| `{start: 100 degC, stop: 200 degC, step: 50 K}` | 100, 150, 200 °C; `stop` included when on the grid; the step is a difference |

`combine: product` (default) solves every combination, the last parameter
varying fastest; `combine: zip` takes the i-th value of every list together
(the lists must have the same length). A swept parameter must be declared
under `parameters`, with values of the same dimension.

`omphys validate` prints the size: `sweep: 12 point(s): k (3 values) x L (4
values), product`.

## 3. Run it

```bash
omphys sweep model.yaml                 # one point after another
omphys sweep model.yaml -o results/run2 # another folder
```

Every point is validated first; if one fails (a negative mesh size, say), nothing
is solved and the problem names the point and its values. Checks that need the
mesh (a probe outside it, say) come when the point is solved. Then each point is
solved as `omphys run` with its values:

```text
results/wall_sweep/
  point_000/   heat.xdmf, ..., manifest.json      k = 14.9 W/(m*K), L = 0.05 m
  point_001/   ...
  ...
  sweep.csv    one row per point
  sweep.json   the same, with units, statuses and problems
```

`sweep.csv` (SI units, full precision):

```text
point,folder,status,k [W/(m*K)],L [m],probe.cooled.heat.temperature [K],boundary.heat.heat_flow.hot_face [W/m^2],...
0,point_000,done,14.9,0.05,447.28793103448345,-7706.89655172368,...
```

## Choose the results

The table can hold every scalar result of a run; `results` keeps those that
match one of its patterns (`*` any text, `?` one character):

| Name | What |
| --- | --- |
| `probe.<probe>.<physics>.<field>` | a point probe (`.x`, `.y`, `.z` for a vector field) |
| `probe.<probe>.<physics>.<field>.min` / `.max` | a line probe |
| `boundary.<physics>.<quantity>.<boundary>` | a boundary quantity (flows, forces, currents) |
| `region.<physics>.<quantity>.<region>` | a region quantity (integrals, aggregates) of one region or body |
| `total.<physics>.<quantity>` | a region quantity of the whole physics (`region: null` in the manifest) |
| `field.<physics>.<field>.min` / `.max` | the range of a field |
| `mode.<physics>.<n>.frequency` / `.decay_rate` / `.oscillation_frequency` / `.load_factor` | eigenvalue and buckling steps |
| `mode.<physics>.<n>.effective_mass_<d>` | the effective mass of a natural mode of a displacement along `x`, `y` or `z` |
| `mode.<physics>.<n>.<name>` | what the physics itself reports of a mode, as `cells_per_wavelength` of `cavity_modes` |
| `mesh.cells`, `mesh.vertices` | the mesh of the point |

When several study steps give the same kind of result, `@<study>.<step>` (the
step's number, from 1) ends the names, so that no step replaces another:

- the modes, when more than one step gives modes: a stationary step and one
  eigenvalue step leave the names as above; frequencies without and with a
  prestress are, for instance, `mode.solid.1.frequency@modes.1` and
  `mode.solid.1.frequency@modes.3`;
- the probes and boundary quantities, when more than one step gives any of them;
- the region quantities, likewise;
- a field's range, when more than one step solves that field.

A pattern must match the whole name: `mode.*.frequency@*` takes every step's
frequencies, `mode.*.frequency@modes.3` one step's. One that leaves results out
because it does not say the step is reported, with their names.

Without `results`, every result goes in. A pattern that matches nothing is reported.

The effective masses add up to three columns per mode: leave them out with
`results` when you do not need them. Modes of equal frequency share their mass in
an arbitrary way, so add their columns. With a rotated or antiperiodic constraint
the masses are not available: the cells are empty, never zero, and `sweep.json`
and the command's output say why.

## Resume an interrupted sweep

Run the same command again: a point whose folder already holds the manifest of
the same model with the same values is not solved again (`skipped`). Adding
values to a list solves only the new points; changing anything else in the
model (outside `sweep`) solves every point again. `--restart` solves them all
in any case. A failed point is tried again on the next run.

The content of the files that the model names counts too, not only their names: the
geometry (CAD, STL, FreeCAD document or mesh, with the `.h5` of an `.xdmf`), the
library materials and the data file of a coupling (the reactions of
`omphys-chemistry`). When one of them changes, its points are solved again and the
command says why, also in `notes` of `sweep.json`:

```text
note: point(s) 0, 1, 2 solved again: the geometry file part.step has changed
```

- Saving a FreeCAD document changes the file even if the part is the same, and so does
  exporting a STEP file again (it has the date): the points are solved again.
- A comment changed in a material file counts as a change of the file.
- Points solved by an earlier version, which did not record the hash of the material files,
  are solved again once if the model uses a library material.

After an update of Omphys, or of a module that the model uses, the finished points are kept,
and the command says which came from another version (or from another commit, when installed
from a checkout):

```text
note: point(s) 0, 1 kept from omphys 1.1.0; this is omphys 1.2.0 (--restart solves them again)
```

## Run several points at once

```bash
omphys sweep model.yaml --jobs 4
```

Up to 4 points run at the same time, each as its own serial `omphys run`
process (its output in `point_*/run.log`), one thread each.

```{warning}
Each job takes a whole core and its own memory. Keep `--jobs` below the number
of **free** cores: on a shared machine, or with other simulations running,
more jobs make every point slower. A 3D point can take gigabytes of memory;
`--jobs` multiplies it.
```

Under MPI (`mpirun -n 4 omphys sweep model.yaml`) each point is solved by all
the processes, one point after another; `--jobs` is refused there. Use MPI
for large points, `--jobs` for many small ones.

## From Python

```python
from omphys.interfaces.api import run, sweep, validate

report = sweep("model.yaml", jobs=2)
for point in report.summary["points"]:
    print(point["parameters"]["L"]["value"], point["results"])

run("model.yaml", "results/one", parameters={"L": "12 cm"})  # one point by hand
```
