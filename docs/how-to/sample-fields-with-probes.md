# Sample fields with probes

A probe gives the value of the solved fields at a point, or along a line,
without opening the results in a viewer: for a comparison with another code,
a measurement or a plot. Probes are declared once, at the top level of the
model file, and every field solved in every study step is sampled on them
(ADR 0019).

## Declare the probes

```yaml
probes:
  copper_centre: {point: [10 mm, 10 mm, 5 mm]}
  centre_line:
    line: {from: [0 mm, 25 mm, 5 mm], to: [100 mm, 25 mm, 5 mm], points: 101}
```

- Coordinates are lengths with a unit, one per coordinate of the model's space:
  `[x]`, `[x, y]`, `[r, z]` (`2d_axisymmetric`, `r >= 0`) or `[x, y, z]`.
- A line has `points` equally spaced points, at least 2, both ends included.
- `omphys validate` checks the names, units and number of coordinates. Whether
  each point is inside the mesh is only known after meshing: `omphys run`
  checks it before solving and stops with the probe's name and coordinates
  if one is outside. Points on the outer boundary or on a face between cells
  are inside.

In the GUI, click the picture of the results to read a value and press *Keep as a probe*: the place is
added to `probes`, and the next run saves its values. On a curved or slanted side the point may be written
slightly inside the body, since a probe outside the mesh is an error.

## Read the values

`omphys run` prints each field on each probe at the last instant; for the
`steel_wall` example (`examples/thermal/steel_wall`, a point at the centre of
the cooled face and a line of 11 points across the wall):

```text
    heat.temperature at probe cooled_centre: 427.924 K
    heat.temperature at probe across: 427.924 to 473.15 K (11 points)
```

Each field gets a CSV file next to its XDMF file, `<study>_<physics>_probes.csv`
(`<study>_step<n>_<physics>_probes.csv` when the study has several steps), with
one row per probe point and instant:

```text
time [s],probe,index,x [m],y [m],z [m],temperature [K]
0.0,cooled_centre,0,0.1,0.1,0.1,427.9238693467338
0.0,across,0,0.0,0.1,0.1,473.1500000000001
0.0,across,1,0.01,0.1,0.1,468.62738693467344
...
```

- The instants are those of the XDMF file: in a transient step the start, every
  `output_every` steps and the end; in a stationary step one row per point,
  at the time of the step (0 s, or the end of the previous step of the study).
- `index` numbers the points of a line from 0 (0 for a point).
- Coordinates are in m and named after the space (`r [m],z [m]` on
  axisymmetric models); values are in SI units, with every digit.

With pandas, for example:

```python
import pandas as pd

data = pd.read_csv("results/steel_wall/steady_heat_probes.csv")
last = data[data["time [s]"] == data["time [s]"].max()]
line = last[last["probe"] == "across"]
```

`manifest.json` summarises each probe at the last instant, under `probes`:
a point gets its coordinates and `value`, a line its ends, number of points,
`min` and `max`; transient steps add `time`. A vector field (displacement)
has one CSV column per component (`displacement[0] [m]`, ...); its manifest
entry names them in `components` (`[x, y]`, `[r, z]` on axisymmetric models)
and gives `value`, `min` and `max` as lists, one item per component, and
`omphys run` prints every component:

```text
    solid.displacement at probe tip: x 1.2e-05, y -0.000431 m
```

```json
{"study": "steady", "step": 1, "physics": "heat", "field": "temperature",
 "probe": "cooled_centre", "kind": "point", "unit": "K",
 "point": [0.1, 0.1, 0.1], "value": 427.9238693467338,
 "file": ".../steady_heat_probes.csv"}
```

## How the values are computed

The field is evaluated at the point with its own finite element (P1, P2,
P3...), not interpolated from the XDMF nodes: the value is that of the
solution. The points are located once, on the mesh, with dolfinx's
bounding-box tree. In parallel (`mpirun -n 4`) each point is evaluated by one
process (the lowest rank that owns a cell containing it), so a point on the
boundary between two partitions appears once; only the first process writes
the file.

A probe samples every solved field, also where a physics does not apply
(physics restricted to some `regions`): read only the probes in the regions
of the physics.
