# Electric currents in a copper busbar

In this tutorial you compute the current through a copper busbar with 10 mV
between its ends. You will read the model file block by block, check it, run
it, read the current from the manifest and the potential from a probe line,
look at the field in ParaView, and compare everything with Ohm's law.

The model is `examples/electric/busbar/model.yaml` in the repository. The
physics comes from the module `omphys-electric`; its theory is in
[Electric currents](../theory/electric-currents.md).

## What you need

- Omphys with the `omphys-electric` module and the FEM engine
  ([Getting started](getting-started.md)); `omphys modules` lists
  `electric_currents`.
- [ParaView](https://www.paraview.org/) to look at the result.

Run every command from the repository root.

## What you will build

A bar 100 mm long with a 10 mm × 5 mm cross-section. One end, `terminal`, is
held at 10 mV; the other, `ground_end`, at 0 V. The four lateral faces are
insulated, so the current density is uniform and the potential falls linearly
along the bar. The expected current is

$$
R = \frac{L}{\sigma A} = \frac{0.1}{5.96\times10^{7} \times 5\times10^{-5}}
= 33.56\ \mu\Omega,
\qquad
I = \frac{U}{R} = 298.0\ \text{A}.
$$

## 1. Read the model

```yaml
schema_version: 1
name: busbar
description: Copper busbar, 100 mm x 10 mm x 5 mm, with 10 mV between its ends.
```

The header: the schema version (always `1` today), the model name (it also
names the results folder) and free text.

```yaml
geometry:
  space: 3d
  regions: [bar]
  boundaries: [terminal, ground_end]
  # The length (100 mm) is along x; the other four sides are insulated.
  source:
    primitive: box
    size: [100 mm, 10 mm, 5 mm]
    sides: {terminal: xmin, ground_end: xmax}
```

A 3D box with one region, `bar`, and two named boundaries: the face at the
smallest x is `terminal`, the one at the largest x is `ground_end`. Lengths can
be written in any unit; Omphys converts them to metres.

```yaml
mesh:
  max_size: 2.5 mm
```

Largest element size for Gmsh (linear tetrahedra by default).

```yaml
materials:
  copper:
    regions: bar
    properties:
      electrical_conductivity: {value: 5.96e7 S/m, reference: crc}
    references:
      crc:
        citation: >-
          W. M. Haynes (ed.), CRC Handbook of Chemistry and Physics, 97th ed., CRC Press,
          2016, "Electrical resistivity of pure metals" (copper, 293 K: 1.68e-8 ohm m).
```

Electric currents need one property, the electrical conductivity σ in S/m, here
with its source. It may also be a table (in the potential, or, with the
[Joule heating tutorial](joule-heating-wire.md), in the temperature).

```yaml
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: terminal, electric_potential: 10 mV}
      - {type: ground, boundaries: ground_end}
```

The physics `electric_currents` solves $\nabla\cdot(\sigma\nabla V) = 0$ for the
potential $V$. `electric_potential` fixes $V$ on a boundary; `ground` is the
same with $V = 0$. Boundaries with no condition are insulated (no current
crosses them). The module also offers `normal_current_density` (A/m²) on
boundaries and a `current_source` (A/m³) in regions.

```yaml
studies:
  steady:
    steps:
      - type: stationary
```

One stationary step. In a transient study the electric physics is
quasi-static: solved at each instant with no time derivative.

```yaml
probes:
  along: {line: {from: [0 mm, 5 mm, 2.5 mm], to: [100 mm, 5 mm, 2.5 mm], points: 11}}
```

A probe line along the axis of the bar, 11 equally spaced points: every field
is sampled there (see [Sample fields with probes](../how-to/sample-fields-with-probes.md)).

## 2. Check the model

```bash
omphys validate examples/electric/busbar/model.yaml
```

```text
ok  examples/electric/busbar/model.yaml: model busbar with 1 region(s), 1 physics, 1 study(ies)
```

`omphys validate` needs no FEM engine (on Windows, `uv run omphys validate ...`
works natively). Change `5.96e7 S/m` to `5.96e7 S` and validate again:

```text
ERR examples/electric/busbar/model.yaml: 1 problem(s)
  examples/electric/busbar/model.yaml:23: materials.copper: physics electric: material model/copper in region bar: electrical_conductivity must have the dimension of 'S/m', got 5.96e+07 S
```

It gives the line, the material, the physics that needs the property and the
unit expected. Undo the change before going on.

## 3. Run it

```bash
omphys run examples/electric/busbar/model.yaml
```

```text
ok  examples/electric/busbar/model.yaml: 1985 cells, 678 vertices
    electric.electric_potential: 0 to 0.01 V
    electric.current_density: -2.46067e-07 to 5.96e+06 A/m^2
    electric.current through terminal: -298 A
    electric.current through ground_end: 298 A
    electric.electric_potential at probe along: 2.08689e-18 to 0.01 V (11 points)
    results in examples/electric/busbar/results/busbar
```

The current is positive where it leaves the bar: 298 A leaves through
`ground_end` and 298 A enters through `terminal`. Use `-o DIR` to write the
results elsewhere.

## 4. Read the results

```text
examples/electric/busbar/results/busbar/
├── steady_electric.xdmf          # mesh and potential; open this one
├── steady_electric.h5            # the data the .xdmf file points to
├── steady_electric_current_density.xdmf   # J = -σ∇V (A/m²), one vector per cell
├── steady_electric_current_density.h5
├── steady_electric_probes.csv    # the potential on the probe line
└── manifest.json                 # how the run was made, and what it found
```

The current density's range, from about 0 (the components across the bar,
round-off) to 5.96 MA/m² (along it), is that of all three components
([Current density field](../theory/electric-currents.md#current-density-field)).

`manifest.json` holds the boundary currents with every digit (abridged):

```json
"boundary_quantities": [
  {"study": "steady", "step": 1, "physics": "electric", "name": "current",
   "boundary": "terminal", "unit": "A", "value": -297.9999999999885},
  {"study": "steady", "step": 1, "physics": "electric", "name": "current",
   "boundary": "ground_end", "unit": "A", "value": 298.00000000000256}
]
```

These are *consistent* currents, computed from the residual of the discrete
equations rather than from the gradient of the potential, so they balance
exactly: what enters through `terminal` leaves through `ground_end`, to
round-off. The theory page explains why
([Boundary current](../theory/electric-currents.md#boundary-current)).

The probe file has one row per point:

```text
time [s],probe,index,x [m],y [m],z [m],electric_potential [V]
0.0,along,0,0.0,0.005,0.0025,0.010000000000000002
0.0,along,1,0.01,0.005,0.0025,0.009000000000000032
0.0,along,2,0.02,0.005,0.0025,0.00800000000000006
...
0.0,along,10,0.1,0.005,0.0025,2.0868889573495996e-18
```

The potential falls by 1 mV every 10 mm: linear, as expected.

## 5. Open it in ParaView

1. *File → Open*, choose `steady_electric.xdmf`, and pick the *Xdmf3 Reader S*
   (not the plain *XDMF Reader*, which crashes on these files). *Apply*.
2. Colour by `electric_potential`: it changes only along x.
3. Open `steady_electric_current_density.xdmf` the same way and colour by
   `current_density` (*Magnitude*, or *X*): 5.96 MA/m² in every cell, and
   5.96 MA/m² × 50 mm² = 298 A. It is the field $-\sigma \nabla V$ itself, one
   vector per cell (P1 potential), not smoothed.

## 6. How it is verified

The field is linear, and linear (P1) elements represent it exactly, so the
current matches Ohm's law to round-off on any mesh: 298.0000000000026 A against
298 A. The module's integration tests
(`modules/electric/tests/integration/`) check more than this example:

- `test_electric_analytic.py`: a bar of resistance $L/(\sigma A)$ in 1D, 2D and
  3D (relative error below 1e-14), a bar fed with a current density, two layers
  in series, a uniform source between grounded ends, coaxial cylinders in an
  axisymmetric model, and a conductivity tabulated in the potential.
- `test_electric_mms.py`: the method of manufactured solutions, with L2
  convergence rates 2.00 (P1), 3.02 (P2) and 3.99 (P3) in plane 2D, and the
  expected rates in 3D and axisymmetric models.
- `test_electric_quasi_static.py`: a terminal ramped in time is followed
  exactly at every instant.

All run serial and with `mpirun -n 2`. The full table is in
[Electric currents: verification](../theory/electric-currents.md#verification).

## Try next

Drive the bar with a current instead of a voltage: replace the fixed potential
by a current density over the terminal face (298 A over 50 mm² is 5.96 MA/m²):

```yaml
      - {type: normal_current_density, boundaries: terminal, current_density: 5.96e6 A/m^2}
```

The terminal potential comes out at 10 mV. Then let the current heat the bar:
[Joule heating of a wire](joule-heating-wire.md).
