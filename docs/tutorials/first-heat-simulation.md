# Your first heat conduction simulation

In this tutorial you solve steady heat conduction through a stainless steel
wall: one face at 200 °C, the other cooled by air at 20 °C. You will read the
model file line by line, check it, run it, open the result in ParaView and
compare it with the analytical solution. At the end you turn a similar model
into a transient one.

The model is `examples/thermal/steel_wall/model.yaml` in the repository; its
`README.md` holds the hand calculation. The theory behind every term is in the
[heat transfer theory page](../theory/heat-transfer.md).

## What you need

- Omphys and the FEM engine (FEniCSx, Gmsh, MPI), installed as in
  [Getting started](getting-started.md): on Linux and macOS through conda or
  Docker; on Windows with the one-step installer (inside the Omphys WSL
  distribution) or the developer setup in WSL2.
- The repository's `examples/` folder (a clone of the repository).
  `omphys validate` also runs natively on Windows, from a clone with `uv sync`
  done (`uv run omphys validate ...`).
- [ParaView](https://www.paraview.org/) to look at the result.

Run every command from the repository root.

## 1. Read the model

A model is a YAML file in five parts: geometry, mesh, materials, physics and
studies. Physical values are text with a unit; Omphys converts them to SI.

```yaml
schema_version: 2
name: steel_wall
description: Stainless steel wall at 200 degC on one face, cooled by air at 20 degC on the other.
```

`schema_version` is required and is `2` today. `name` names the model and,
by default, its results folder. `description` is free text.

```yaml
geometry:
  space: 3d
  regions: [wall]
  boundaries: [hot_face, cooled_face]
  # The thickness (10 cm) is along x; the other four sides are insulated.
  source:
    primitive: box
    size: [10 cm, 20 cm, 20 cm]
    sides: {hot_face: xmin, cooled_face: xmax}
```

- `space: 3d`: a solid. Others are `1d`, `2d` and `2d_axisymmetric`.
- `regions` and `boundaries` declare the names the rest of the file uses. Here
  one region, the wall, and two named boundaries.
- `source` says how to build the geometry: a Gmsh `box` of 10 × 20 × 20 cm
  with a corner at the origin. `sides` attaches each declared boundary to
  sides of the box: the face at the smallest x is `hot_face`, the one at the
  largest x is `cooled_face`. The four sides not named get no condition, which
  for heat means insulated.

```yaml
mesh:
  max_size: 2 cm
```

Largest element size. Gmsh builds a tetrahedral mesh (linear elements).

```yaml
materials:
  steel:
    regions: wall
    properties:
      thermal_conductivity: {value: 14.9 W/(m*K), reference: incropera}
    references:
      incropera:
        citation: >-
          F. P. Incropera, D. P. DeWitt, T. L. Bergman, A. S. Lavine, Fundamentals of
          Heat and Mass Transfer, 6th ed., Wiley, 2007, Table A.1 (AISI 304, 300 K).
```

`steel` is a label for this material assignment, placed on the region `wall`.
A steady heat problem needs only the thermal conductivity. Each property can
cite a reference, declared under `references`; the short form
`thermal_conductivity: 14.9 W/(m*K)` also works. Materials can come from a
library instead (`library: metals/copper`, see the
[model file reference](../reference/model-materials.md#material-library-files)).

```yaml
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot_face, temperature: 200 degC}
      - type: convection
        boundaries: cooled_face
        heat_transfer_coefficient: 50 W/(m^2*K)
        external_temperature: 20 degC
```

`heat` is the label of this physics; `type: heat_transfer` is the physics
published by the heat module. Two boundary conditions:

- `temperature`: the hot face is held at 200 °C (a Dirichlet condition).
- `convection`: the cooled face loses heat to air at 20 °C with a heat
  transfer coefficient of 50 W/(m²·K), $q = h (T_\infty - T)$.

The key is `boundaries`, not `on` (YAML 1.1 reads `on` as `true`). The heat
module also offers `heat_flux` (inward positive) and `radiation`, and
volumetric sources under `sources`; see the
[theory page](../theory/heat-transfer.md#boundary-conditions).

```yaml
studies:
  steady:
    steps:
      - type: stationary
```

One study, `steady`, with one stationary step. The study name prefixes the
result files.

## 2. Check the model

```bash
omphys validate examples/thermal/steel_wall/model.yaml
```

```text
ok  examples/thermal/steel_wall/model.yaml: model steel_wall with 1 region(s), 1 physics, 1 study(ies)
```

`omphys validate` runs anywhere, also natively on Windows (`uv run omphys
validate ...`). It checks the shape of the file, every unit and bound, the
names and the materials, and lists every problem with file, line and field.
Try it: change `50 W/(m^2*K)` to `50 W/m^2` and validate again:

```text
ERR examples/thermal/steel_wall/model.yaml: 1 problem(s)
  examples/thermal/steel_wall/model.yaml:40: physics.heat.boundary_conditions[1].heat_transfer_coefficient: convection: heat_transfer_coefficient must have the dimension of 'W/(m**2*K)', got 50 W/m^2
```

The problem gives the line of the parameter, the field and the unit expected. Undo the change before going on.

## 3. Run it

In the environment with the FEM engine (in WSL2 on Windows: `wsl -d Omphys-<version>` after the one-step installer):

```bash
omphys run examples/thermal/steel_wall/model.yaml
```

```text
ok  examples/thermal/steel_wall/model.yaml: 2624 cells, 705 vertices
    heat.temperature: 427.924 to 473.15 K
    results in examples/thermal/steel_wall/results/steel_wall
```

`omphys run` validates the model again, builds and meshes the box, solves and
writes the results. The temperature goes from 427.924 K (154.774 °C, on the
cooled face) to 473.15 K (200 °C, the hot face). Use `-o DIR` to write the
results elsewhere; more options are in [Run a model](../how-to/run-a-model.md).

## 4. What was written

```text
examples/thermal/steel_wall/results/steel_wall/
├── steady_heat.xdmf    # mesh and temperature field; open this one
├── steady_heat.h5      # the data the .xdmf file points to
└── manifest.json       # how the run was made
```

Result files are named `<study>_<physics>`. `manifest.json` records what you
need to reproduce and trust the run (abridged):

```json
{
  "omphys_version": "1.0.0",
  "model": {
    "name": "steel_wall",
    "file": "examples/thermal/steel_wall/model.yaml",
    "sha256": "52e7a21f..."
  },
  "elapsed_s": 3.768,
  "mesh": {"cells": 2624, "vertices": 705},
  "engine": {
    "engine": "fenicsx",
    "dolfinx": "0.11.0",
    "petsc": "3.25.6",
    "processes": 1,
    "unknowns": 705,
    "solve_s": 0.801
  },
  "fields": [
    {"study": "steady", "step": 1, "physics": "heat", "name": "temperature", "unit": "K",
     "min": 427.92386934673306, "max": 473.15,
     "files": ["examples/thermal/steel_wall/results/steel_wall/steady_heat.xdmf"]}
  ],
  "files": ["examples/thermal/steel_wall/results/steel_wall/steady_heat.xdmf", "..."]
}
```

The `sha256` identifies the model content (it ignores comments and key order),
so two runs with the same hash solved the same problem. The manifest also holds
start and end times, the Python version and the platform. Your times and
versions will differ.

## 5. Open it in ParaView

1. *File → Open*, choose `steady_heat.xdmf`. If ParaView asks for a reader,
   choose *Xdmf3 Reader S*, not the plain *XDMF Reader* (the old Xdmf2 reader
   crashes on these files). Click *Apply*.
2. Colour by `temperature`. The colour changes only along x: the four lateral
   sides are insulated, so the problem is one-dimensional.
3. *Filters → Plot Over Line* from (0, 0.1, 0.1) to (0.1, 0.1, 0.1) m, then
   *Apply*: the temperature falls linearly from 473.15 K to 427.92 K.

From Windows, results written inside WSL2 under `/mnt/<drive>/...` are in the
same folder on that drive.

## 6. Compare with the analytical solution

With no heat source and insulated lateral sides, the wall conducts heat in x
only. The conduction and convection resistances per unit area are in series
(see the example's `README.md`):

$$
R = \frac{L}{k} + \frac{1}{h} = \frac{0.1}{14.9} + \frac{1}{50}
= 0.0267114 \ \text{m}^2\text{K/W},
\qquad
q = \frac{T_0 - T_\infty}{R} = 6738.69 \ \text{W/m}^2,
$$

$$
T(x) = T_0 - \frac{q x}{k},
\qquad
T(L) = T_\infty + \frac{q}{h} = 154.774\ ^\circ\text{C} = 427.924 \ \text{K}.
$$

The computed minimum, 427.92386934673306 K, agrees to about 12 significant
digits. That is not luck: the exact solution is linear in x, and linear (P1)
elements represent it exactly, so only the solver round-off remains, on any
mesh. Change `max_size` to `1 cm` and run again: the mesh is finer, the
minimum is the same up to round-off.

## 7. Make it transient

`examples/thermal/copper_slab/model.yaml` is a transient model with the same
kind of conditions: a copper slab, 1 cm thick along z, starting at 20 °C, with
the bottom face suddenly held at 100 °C and the top face cooled by air. Three
changes turn a steady model into a transient one.

The material needs density and heat capacity, because the equation now has the
term $\rho c_p \, \partial T / \partial t$:

```yaml
materials:
  copper:
    regions: slab
    properties:
      thermal_conductivity: {value: 401 W/(m*K), reference: incropera}
      density: {value: 8933 kg/m^3, reference: incropera}
      heat_capacity: {value: 385 J/(kg*K), reference: incropera}
```

The physics needs an initial temperature:

```yaml
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot_face, temperature: 100 degC}
      - type: convection
        boundaries: cold_face
        heat_transfer_coefficient: 25 W/(m^2*K)
        external_temperature: 20 degC
    initial: {temperature: 20 degC}
```

The study step becomes `transient`, with a time span:

```yaml
studies:
  warm_up:
    steps:
      - type: transient
        span: {end: 10 min, step: 5 s}
        output_every: 12
```

`span` goes from `start` (0 s by default) to `end` with a fixed `step`.
`scheme` is `backward_euler` by default; `crank_nicolson` is second order (see
the [theory page](../theory/heat-transfer.md#time-integration-the-θ-scheme) for
when to prefer each). `output_every: 12` writes the field every 12 steps, that
is every minute, plus the initial and final instants. `omphys validate` reports
a transient model without `density`, `heat_capacity` or `initial`.

```bash
omphys run examples/thermal/copper_slab/model.yaml
```

```text
ok  examples/thermal/copper_slab/model.yaml: 4550 cells, 1341 vertices
    heat.temperature: 373.1 to 373.15 K at t = 600 s
    results in examples/thermal/copper_slab/results/copper_slab
```

The results folder now holds `warm_up_heat.xdmf`, a time series: open it in
ParaView and use the time controls to step through it. The manifest gives the
final time of each field (`"time": 600.0`) and the number of time steps
(`"time_steps": 120` under `engine`).

At 600 s the slab is already at its steady state: the cooled face is at
373.10 K (99.95 °C), which the same series-resistance formula as in step 6
gives. Copper conducts so well that heat crosses 1 cm in about
$L^2/\alpha \approx 0.9$ s, with $\alpha = k / (\rho c_p) \approx 1.2 \times 10^{-4}$
m²/s. To see the warm-up itself, shorten the span and the step:

```yaml
        span: {end: 2 s, step: 20 ms}
        output_every: 5
```

At 2 s the cooled face is at about 372.77 K, still below its steady value, and
the time series shows the temperature front crossing the slab.

## Where to go next

- [Run a model](../how-to/run-a-model.md): options, parallel runs, what runs in 1.0.
- [Model file reference](../reference/model-file.md): every key.
- [Heat transfer theory](../theory/heat-transfer.md): equations, assumptions and verification.
