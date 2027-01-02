# Run a model

`omphys run` validates a model file, builds and meshes its geometry, solves its
studies and writes the fields and a record of the run. It needs the FEM engine
(FEniCSx, Gmsh, MPI): use the conda environment (`environment.yml`), the Docker
image or, on Windows, WSL2 ([Use Omphys on Windows](use-on-windows.md)).
Without the engine, `omphys run` stops with a message saying what is missing.

## 1. Check the model first

```bash
omphys validate examples/thermal/steel_wall/model.yaml
```

This runs anywhere (also natively on Windows) and reports every problem with
file, line and field. `omphys run` repeats the same checks before meshing.

A misspelt key, at any level, gets the close valid ones; a block with few
keys lists them all:

```text
model.yaml:23: materails: Extra inputs are not permitted; did you mean materials?
model.yaml:21: mesh.max_sise: Extra inputs are not permitted; did you mean max_size, min_size? Valid keys: level, max_size, min_size, geometric_order, cell_shape, refinements, adaptive, optimize
model.yaml:44: physics.heat.boundary_conditions[1].external_temprature: convection: unknown parameters external_temprature; accepted: heat_transfer_coefficient, external_temperature; did you mean external_temperature?
```

A name far from every valid one gets no guess. A misspelt required key is one
problem, at the key written, ending in `Required key missing: regions`; a key that
is really absent is reported on its own as `Field required`.

Problems found later, when the geometry is built and meshed (by `omphys run`,
`omphys verify`, `omphys mesh` and the geometry preview), name the key and the line
too. An error that no single key causes, such as a failure inside Gmsh, starts with the
step it happened in (`meshing: ...`):

```text
model.yaml:14: geometry.source.sides.hot: side top does not exist on a rectangle; use xmin, xmax, ymin, ymax
```

## 2. Run it

```bash
omphys run examples/thermal/steel_wall/model.yaml
```

```text
ok  examples/thermal/steel_wall/model.yaml: 2624 cells, 705 vertices
    heat.temperature: 427.924 to 473.15 K
    heat.heat_flow through hot_face: -269.548 W
    heat.heat_flow through cooled_face: 269.548 W
    heat.temperature at probe cooled_centre: 427.924 K
    heat.temperature at probe across: 427.924 to 473.15 K (11 points)
    results in examples/thermal/steel_wall/results/steel_wall
```

The `heat_flow` lines are the heat crossing each named boundary (6738.7 W/m²
times the 0.04 m² face): see [Boundary quantities](#boundary-quantities). The
`probe` lines are the temperature at the probes the model declares (see
[Sample fields with probes](sample-fields-with-probes.md)).

Options:

| Option | Meaning |
| --- | --- |
| `-o DIR`, `--output DIR` | Results folder. Default: `results/<model name>` next to the model file. |
| `-m DIR`, `--materials DIR` | Material library folder, searched first; repeat for more. |

In parallel, start it with MPI; only the first process prints:

```bash
mpirun -n 4 omphys run examples/thermal/steel_wall/model.yaml
```

## 3. Look at the results

The results folder holds, for every study and physics, `<study>_<physics>.xdmf`
with its data in `<study>_<physics>.h5`, and `manifest.json`. When a study has
more than one step, the names carry the step number: `<study>_step<n>_<physics>`.
A transient step writes a time series: the start, every `output_every` steps
(with adaptive steps, every `output_every` output intervals) and the end; ParaView's time controls step through it. A model with `probes`
also gets `<study>_<physics>_probes.csv`, the fields at given points and lines
at the same instants (see [Sample fields with probes](sample-fields-with-probes.md)).

XDMF stores fields at the degree of the mesh geometry (P1 on a linear mesh).
A physics solved with higher-order elements is interpolated to the mesh nodes
before it is written, so ParaView shows a piecewise-linear field; the minimum
and maximum in `manifest.json` come from the full solution and can be slightly
more extreme than what ParaView shows. Open the
`.xdmf` file in ParaView (choose the *Xdmf3 Reader S* if asked; never the plain *XDMF
Reader*, the old Xdmf2 reader, which crashes on the XDMF files dolfinx writes). From Windows,
files written under `/mnt/<drive>/...` in WSL are in the same folder on the
drive.

A run writes over the results in its folder. When the solution begins, the `manifest.json` of
the run before becomes `manifest_old.json`; it is removed when the new one is written, at the
end. So a folder with `manifest_old.json` and no `manifest.json` has the fields of a run that
failed or was stopped, perhaps mixed with older ones: run the model again before you use them.

### VTK files (`.pvd`)

Add `output: {formats: [xdmf, vtk]}` to the model (or `formats: vtk` for VTK
alone) and each field is also written as `<study>_<physics>.pvd`: a ParaView
collection that lists, per instant, a `.pvtu` file with one `.vtu` piece per
MPI process, holding the same P1 field as the XDMF file at the same instants.
Open the `.pvd` in ParaView or in FreeCAD's FEM workbench, which cannot read
XDMF (ADR 0021). The files are ASCII: prefer XDMF alone for large transient
runs. See [Output](../reference/model-results.md#output).

### No field files (`formats: []`)

A long transient run may write gigabytes of fields that nobody opens when the
results are read from probes and region series. `output: {formats: []}` writes
no field file (no `.xdmf`, `.bp` or `.pvd`); probes, `<stem>_regions.csv`,
region integrals and aggregates, events and `manifest.json` are written as
usual, at the same instants.

### What produced the run (`provenance`)

`manifest.json` records, besides `omphys_version`, Python, the platform and the
engine's versions, the packages the run used under `provenance` (RNF-02):

```json
"provenance": {
  "core": {"distribution": "omphys", "version": "1.0.1",
           "commit": "3f9c...e21", "dirty": false, "source": "checkout"},
  "modules": [
    {"distribution": "omphys-heat", "version": "1.0.1",
     "commit": "3f9c...e21", "dirty": false, "source": "checkout",
     "provides": ["heat_transfer"]}
  ]
}
```

`modules` lists only the installed packages that provide a physics or a
coupling of the model, with the types they provide. `version` is the installed
version (`importlib.metadata`). `commit` is there only when it is known:

- `"source": "checkout"`: the package was imported from a git work tree (an
  editable install, or `PYTHONPATH`); `commit` is its `HEAD` and `dirty` tells
  whether tracked files differed from it, so the code that ran may not be that
  commit;
- `"source": "vcs"`: installed with `pip install git+https://...`; `commit` is
  the one pip recorded.

A wheel or conda package has no commit: its version names it. Without git, or
outside a work tree, the entry carries the version only and the run goes on.
`omphys report` prints the same as a `Packages:` line.

`library_materials` says, for each material of the model taken from a library, its id and the
file it was read from (yours, or the one that comes with Omphys), with the hash of the file:

```json
"library_materials": {
  "tissue": {"library": "bio/liver",
             "file": "/home/me/model/materials/bio/liver.yaml",
             "sha256": "9b1c04d7..."}
}
```

### Check the quality of the mesh

Every run measures the cells of the mesh with Gmsh, before it is split among
the MPI processes, and records the result in `manifest.json` under
`mesh.quality` (RF-04). Two measures, per cell:

- **SICN**, the signed inverse condition number of the cell's Jacobian: 1 for
  an equilateral triangle or tetrahedron, near 0 for a flat one, negative for
  an inverted one;
- **gamma**, the ratio of the inscribed to the circumscribed radius, scaled to
  1 for the equilateral cell; near 0 for flat and needle-like cells.

For each, `min`, `mean` and the percentiles `p1`, `p5` and `p50` (the median),
over the whole mesh and per region (`regions`); `below_threshold` counts the
cells with SICN below `threshold`, `inverted` those with SICN <= 0, and
`worst` lists the five cells of lowest SICN with their Gmsh tag, region and
centroid (m). A 1D mesh gets no entry: segments are always ideal.

**Warning threshold: SICN 0.1.** Below it a cell is close to degenerate: its
gradients and the stiffness matrix are badly conditioned, which costs accuracy
and solver iterations. `omphys run` then prints (and sends as a `warning`
progress event) `poor mesh: n of N cell(s) with SICN below 0.1`, with the worst
cell's region and position. It is a warning, not an error: the run goes on.
Set [`mesh.optimize: true`](../reference/model-mesh.md#mesh-optimisation) (3D), refine
there (`mesh.refinements`, or `mesh.max_size` everywhere), or repair the geometry (sliver faces and very
short edges of a CAD file are the usual cause). For comparison, Gmsh meshes of clean
geometries give a minimum SICN of about 0.3 in 3D (`examples/thermal/steel_wall`:
0.30, median 0.84) and above 0.5 in 2D.

To see the quality without solving (Gmsh only, no FEM engine):

```bash
omphys mesh examples/thermal/steel_wall/model.yaml --quality
```

prints the summary, the statistics per region and the worst cells; with
`--preview out.vtu` it also writes the preview. `omphys report` shows the same
lines in its mesh section. From Python: `omphys.interfaces.api.mesh_quality(path)`.

### Choose the element degree

A physics is solved with linear (P1) elements unless its model asks for more.
Add `discretization` to the physics to use quadratic (P2) or cubic (P3)
elements on the same mesh (ADR 0017):

```yaml
physics:
  heat:
    type: heat_transfer
    discretization: {degree: 2}
```

`omphys run` then prints `heat: Lagrange P2 elements`, and `manifest.json`
records `"physics": {"heat": {"type": "heat_transfer", "discretization":
{"degree": 2}}}`. The family of the elements is the choice of the physics, not of the model:
the line names the ones that were solved, such as `flow: Lagrange P2 elements (velocity),
Lagrange P1 elements (pressure)`, and `manifest.json` has them under `engine.elements`. A
physics in plain P1 gets no line. For smooth fields a higher degree usually beats a finer
mesh: in `examples/thermal/pipe_insulation` (5 mm mesh) the outer surface
temperature is off by 0.017 K with P1 (172 unknowns), 1.4e-4 K with P2 (633)
and 7e-6 K with P3 (1384). It pays less where the solution has kinks or
singularities (re-entrant corners, jumps of material), where refining the mesh
there helps more. `omphys validate` rejects a degree the physics does not
offer (heat: 1, 2, 3).

### High-order fields without loss (`.bp`)

When a field has a higher degree than the mesh geometry (for example P2 on a
linear mesh), the run also writes `<study>_<physics>.bp`: a **folder** in the
VTX format (ADIOS2) with the field at its own degree, at the same instants as
the XDMF file, when XDMF is among the output formats (VTK alone writes no
`.bp`). It is listed under `files` in `manifest.json`. Fields of the
geometry degree (P1 models, the default, and P2 on curved cells) get no `.bp` folder: the XDMF file
already holds them exactly.

To open it in ParaView (5.12 or later), choose *File → Open*, select the
`.bp` folder itself and pick the *ADIOS2VTXReader* if asked. ParaView then
shows the field with its quadratic variation inside each cell; raise
*Nonlinear Subdivision Level* in the display properties to see it curved.

The `.bp` folder needs a dolfinx built with ADIOS2 (the conda-forge one is).
Without it, the run writes only the XDMF file, `omphys run` prints a note and
`manifest.json` records it under `engine.notes`.

The JSON files are standard JSON. A number that is not finite, such as the relative error
of an adaptive mesh whose solution has no energy yet, is `null` there. A sweep's table
leaves that value out.

`manifest.json` records how the run was made (RNF-02): Omphys, Python, dolfinx
and PETSc versions, platform, number of processes, the SHA-256 of the model
content (independent of comments and key order), that content (`model.content`: the model as it was
run, with the values of its parameters and without its `views`), mesh size, unknowns, timings,
the range of each field (at the final time, given as `time` in s, for a
transient step), the boundary quantities and the files written. When a
solved field leaves a material table or the `valid_for` range of a material
property, or a property given by an expression goes past the least or the greatest value it may have, it also lists
`warnings`, and `omphys run` prints them; the run still succeeds (see [material tables](../reference/model-materials.md#values-that-vary-expressions-and-tables)).

### Boundary quantities

A physics may report quantities integrated over each named boundary; they are
listed under `boundary_quantities` in `manifest.json` (study, step, physics,
name, boundary, unit, value and, for a transient step, the `time` in s the
value refers to) and printed by `omphys run`. Values are summed over all MPI
processes. With `output.boundary_series: true` a transient step also gives
them at every output instant, in `<stem>_boundaries.csv` (see
[Output](../reference/model-results.md#output)). On an interface between regions (ADR 0020) there are two entries,
one per side, each with `from` (the region the heat leaves) and `to`; with a
`surface_heat_source` on the interface the two add up to minus the heat
deposited there; with a `thermal_contact` they are opposite, `∫ (T_from - T_to)/R_c`
(in a transient step, at the same time as the other flows). Keep
`contact_resistance` above about `1e-6 h/k` (`h` the element size at the
interface, `k` the larger conductivity): below it the matrix is too
ill-conditioned for the direct solver (MUMPS) to keep the temperatures exact,
and the contact is perfect anyway, so leave the condition out (see "Small
`R_c`" in the [model file reference](../reference/model-physics.md#contact-resistance)).

Heat reports `heat_flow`, the heat crossing the boundary,
∫ -k ∇T·n ds with the outward normal n:

- **Sign:** positive when heat leaves the domain through the boundary,
  negative when it enters.
- **Unit:** W in 3D and `2d_axisymmetric` (the whole solid of revolution);
  W/m, per metre of depth, in plane 2D; W/m² in 1D.
- **How it is computed:** from the residual of the weak form (the
  *consistent* or *reaction* flow, as structural codes compute reaction
  forces), not from the gradient of the temperature. See
  [Heat flow through a boundary](../theory/heat-transfer.md#heat-flow-through-a-boundary).
- **Energy balance:** the values over all named boundaries add up to the power
  of the sources minus the heat stored, to round-off (to the solver tolerance
  with radiation, k(T) or the iterative solver), on any mesh. Outer faces that
  belong to no named boundary are insulated.
- **Accuracy:** through a convection, heat-flux or radiation boundary the value
  is the integral of the prescribed flow, e.g. ∫ h (T - T∞) ds with the solved
  T. Through a fixed-temperature boundary it converges about twice as fast as
  the temperature's gradient: with P1 the error falls as h² (h the cell size),
  with P2 as h⁴. In a pipe wall P1 with 0.5 mm cells is within 4e-6 of the
  exact value (the gradient was 0.4 % off).
- **Shared edges and corners:** prescribed flows are counted on the facets of
  each boundary. The reaction of a node shared by two fixed-temperature
  boundaries is split equally between them; the total does not depend on this
  split. Compare two fixed boundaries that meet at a corner at different
  temperatures by their sum.
  The split is a convention, so the value of each of the two boundaries is off
  by the corner's share, about `h/4 · (q_a − q_b)` per shared node (`h` the cell
  size there, `q_a` and `q_b` the flux densities through the two faces): first
  order in `h`, even when the temperature is continuous at the corner. It
  matters when both faces carry flux, as on an anisotropic material whose
  fixed face has a temperature varying along it (the cross term `K_yx ∂T/∂x`
  crosses it): a 2 m × 1 m rotated slab held at `T0 + G x` on all four faces
  had each face's flow 6 % to 12 % off on 0.25 m cells (half that on
  0.125 m cells), while the four flows added up to zero to 1e-12. To measure
  the flow through one face, prescribe the flux on its neighbours, refine the
  mesh at the corners, or compare sums.
- **Transient steps:** with backward Euler (the default) the value is the flow
  at the final time. With Crank–Nicolson it is the mean flow over the last
  time step, and its `time` is the middle of that step. Either way the stored
  heat of that step plus the flows equals the source.

```json
"boundary_quantities": [
  {"study": "steady", "step": 1, "physics": "heat", "name": "heat_flow",
   "boundary": "hot_face", "unit": "W", "value": -269.5477386934654},
  {"study": "steady", "step": 1, "physics": "heat", "name": "heat_flow",
   "boundary": "cooled_face", "unit": "W", "value": 269.5477386934684}
]
```

The means, extremes and integrals that you ask for on a boundary
([`output.boundary_integrals`](../reference/model-results.md#output)) are in the same list, with `boundary: null`
for all the boundaries of one together.

A physics may also report quantities integrated over its regions, under
`region_quantities` (study, step, physics, name, region, unit, value, and the
`time` in s at the end of the transient step); `region` is `null` for the total.
`bioheat` with `thermal_damage: arrhenius` reports `lesion_volume`, the volume
where the damage reached 1 (m³; m² per metre of depth in plane 2D, m in 1D):

```json
"region_quantities": [
  {"study": "main", "step": 1, "physics": "tissue", "name": "lesion_volume",
   "region": "liver", "unit": "m^3", "value": 2.1e-06, "time": 600.0},
  {"study": "main", "step": 1, "physics": "tissue", "name": "lesion_volume",
   "region": null, "unit": "m^3", "value": 2.1e-06, "time": 600.0}
]
```

## From Python

```python
from omphys.interfaces.api import run

report = run("examples/thermal/steel_wall/model.yaml", output_dir="out")
if report.ok:
    for field in report.result.fields:
        print(field.name, field.minimum, field.maximum, field.unit)
else:
    for problem in report.problems:
        print(problem)
```

## What runs in 1.0

Stationary, transient and eigenvalue studies (natural frequencies of solids,
decay rates of heat), of one physics or of several coupled ones
([Choose a coupling strategy](choose-a-coupling-strategy.md)), each physics on
every region or on part of them, on a Gmsh
primitive (also `2d_axisymmetric`), a CAD file (STEP, IGES, BREP: solids in
3D, a section of planar faces in `2d` and `2d_axisymmetric`), STL surface
meshes (closed shells as solids, 3D; see
[Mesh an STL geometry](mesh-an-stl-file.md)), a FreeCAD document (3D; see
[Use a FreeCAD document](use-a-freecad-document.md)) or a
mesh file (Gmsh `.msh`, Abaqus `.inp`, Nastran `.bdf` and `.nas`, VTK `.vtk` and `.vtu`, XDMF `.xdmf`; see `geometry.source` in the
[model file reference](../reference/model-geometry.md#geometry-source)),
with material properties constant or tabulated in the fields (a thermal
conductivity in temperature, an electrical conductivity in temperature, a
diffusivity in concentration; solved with Newton's method when a physics reads
its own field). Heat fluxes, convection, radiation
and sources may be expressions or tables in space, time and temperature, fixed
temperatures in space and time, and initial temperatures in space (see below).
Each step
of a study starts from the fields of the previous steps; a transient step whose
physics was not solved before starts from `initial`. A transient heat study
needs `density` and `heat_capacity` in every material.

Time steps are fixed unless the step has an `adaptive` key. `crank_nicolson` is second order: its first two steps
are each taken as two backward Euler half-steps (Rannacher start-up), so an
initial value that disagrees with a fixed boundary value (a body at 20 °C with
a face held at 100 °C) neither oscillates nor spoils its accuracy; outputs are
still written at the same times. `backward_euler`, the default, is first order
and needs much smaller steps for the same accuracy.

`mesh.adaptive` refines one mesh for a whole transient step of heat transfer, but it does not
look at the error of the time steps; see
[Adaptive refinement](../reference/model-mesh.md#adaptive-refinement).

### Let Omphys choose the time step

When the solution changes fast at first and slowly later (a sudden change of
boundary temperature, a hot part cooling by radiation), a fixed step is either
too small for the end or too large for the start. Add `adaptive` to the step
and give the output interval as `span.step`:

```yaml
- type: transient
  span: {end: 10 min, step: 30 s}    # results every 30 s, exactly
  scheme: crank_nicolson
  adaptive: {tolerance: 1e-4}
```

The results are written at 0 s, 30 s, ..., 10 min, as with a fixed step of
30 s; between them the steps grow and shrink with the error estimate (step
doubling, ADR 0023). A smaller `tolerance` costs more steps: dividing it by
100 makes the error at the end about 20 times smaller with Crank-Nicolson and
10 times with backward Euler. `manifest.json` reports the accepted, rejected
and failed steps and the smallest and largest step (`time_step_min_s`,
`time_step_max_s`). If a Newton step fails, the step is retried smaller; if
the step falls below `min_step` (1e-10 of the span if you leave it out), the run
stops and says at which time and why. All
keys are in the [model file reference](../reference/model-studies.md#time-stepping).

### Follow a pulse, or a table in time

A step only sees its data at its ends, so a pulse shorter than the step can be lost, or counted
several times. With `adaptive`, the steps also end where the data of the step bend or jump in time:
the points of a table, and the instants of `if`, `abs`, `min` and `max` in an expression of `t`. Of a
table with many points, such as a measurement, they take the ones that change it most, 200 at the
most. A smooth pulse written as a formula, such as `exp(-((t - 14[s])/1[s])^2)`, has no such instant:
set `max_step` to a fraction of its width.

A fixed step does not move. `omphys validate` and `omphys run` then warn, with the name of the value,
the stretch and the step:

```text
physics heat, boundary condition heat_flux: heat_flux: the time step of 10 s is too long for what
the table does between 14 s and 15.1 s, and the run does not see it; use a shorter step (a tenth of
that stretch or less), or adaptive, whose steps end where the table bends
```

The time of each transient step starts at `span.start`, 0 s if left out, and not at the end of the
step before it. When two transient steps in a row read the same table, the second reads it from the
start again, and a note says so. To go on, give the second one `span: {start: 10 s, end: 20 s, ...}`.

The tolerance is relative to the largest value of the field, so a field that
is zero, or crosses zero (a voltage between pulses, a displacement that
oscillates), leaves the controller nothing to be relative to: the steps
shrink until they hit `min_step` or the run crawls (picoseconds for a voltage
of microvolts). Add `absolute_tolerance` in the unit of the field: a step
passes when its error is at most `absolute_tolerance + tolerance * max|field|`,
so near zero the absolute part sets the step:

```yaml
  adaptive: {tolerance: 1e-4, absolute_tolerance: 1 mV}
```

Nonlinear problems, such as heat with surface radiation, are solved with
Newton's method (PETSc SNES with line search), in stationary and transient
steps. `solver.relative_tolerance`, `solver.absolute_tolerance` and
`solver.max_iterations` of a step control it (no absolute tolerance by
default: the tests are relative, see the
[solver settings](../reference/model-studies.md#solver-settings)); `manifest.json` records the
total number of Newton iterations. Newton starts from the previous step's
result, else from `initial`, else from a value the physics chooses (for heat,
the highest temperature in the boundary conditions, taking an expression in
space or time by its mean over its boundaries). If Newton's method fails, the
solve restarts from the same value with pseudo-transient continuation (a march
towards the solution in a pseudo-time) and the manifest says so
(`newton_strategy: line_search+pseudo_transient`). If that fails too, try a
smaller time step or a closer initial value, or, when the message names the
line search, `solver: {line_search: basic}`.

### Give a total in N, W or A

When you know the total that goes through a face, and not the value per unit area, write the
total. There is no area to work out:

```yaml
- {type: total_force, boundaries: tip, force_y: -100 N}        # solid
- {type: total_power, boundaries: heater, power: 60 W}         # heat
- {type: total_current, boundaries: terminal, current: 250 A}  # electric currents
```

The total is spread evenly, and several boundaries in one condition share it by area. A note of the run
says the area: `physics solid: total_force on tip: spread evenly over 0.0008 m^2`. In plane 2D the total is per
metre of depth. See [Totals on a boundary](../reference/model-physics.md#totals-on-a-boundary).

The results give the totals back without asking: `reaction_force_*`, `heat_flow` and `current` on every named
boundary ([Boundary quantities](#boundary-quantities)).

### Values that vary in space, time or temperature

Natural conditions and sources accept expressions and tables (see
[Values that vary](../reference/model-materials.md#values-that-vary-expressions-and-tables)).
The example `examples/thermal/heated_plate` heats a plate from below with a heat
flux that varies along it:

```yaml
- type: heat_flux
  boundaries: heated_face
  heat_flux: {expression: "20[kW/m^2] + 10[kW/m^2] * cos(pi * x / 10[cm])"}
```

```bash
omphys run examples/thermal/heated_plate/model.yaml
```

Its README gives the closed-form solution (322.013 K at the hottest corner;
the run gives 322.011 K). A ramp in time, held after 10 minutes, and a
convection coefficient that grows with the surface temperature are written the
same way:

```yaml
- type: heat_flux
  boundaries: top
  heat_flux: {expression: "min(5[W/(m^2*s)] * t, 3[kW/m^2])"}
- type: convection
  boundaries: side
  heat_transfer_coefficient:
    expression: "5[W/(m^2*K)] + 0.05[W/(m^2*K^2)] * abs(temperature - 20[degC])"
  external_temperature: 20 degC
```

Fixed temperatures may vary in space and time, and initial temperatures in
space. The example `examples/thermal/ramped_wall` heats the front face of a wall
at 5 K/min from a uniform 20 °C:

```yaml
boundary_conditions:
  - type: temperature
    boundaries: front_face
    temperature: {expression: "20[degC] + 5[K/min]*t"}
initial: {temperature: 20 degC}     # or e.g. {expression: "20[degC] + 100[K/m]*x"}
```

The face temperature is interpolated again at every time step; a stationary
step after the transient one uses its value at the end of that step. Its README
compares the run with the series solution.

Values in space and time keep the problem linear (one factorisation per
transient step size; the loads are evaluated at each step). A value that
depends on the temperature, or a convection coefficient that depends on time,
is solved with Newton's method, and `manifest.json` records the iterations.

While solving, `omphys run` limits BLAS and OpenMP to one thread (with
`threadpoolctl`, part of `environment.yml`): parallelism comes from MPI
processes, and solver threads made each factorisation much slower. Set
`OMP_NUM_THREADS` (or `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS`) to choose
otherwise. With several processes SCOTCH splits the mesh, also with one thread, and the same
model gets the same split at every run; `SCOTCH_PTHREAD_NUMBER` changes that.

The first run on a machine writes the table of units, already parsed, to the user's
cache folder (`~/.cache/omphys` on Linux), and the next ones start faster. The
folder may be deleted at any time; `OMPHYS_UNIT_CACHE` sets another one, or `off`.

Coupled physics are in [Choose a coupling strategy](choose-a-coupling-strategy.md)
and the [Joule heating tutorial](../tutorials/joule-heating-wire.md); dynamic
solids in [Vibrations of steel parts](../tutorials/solid-vibrations.md); running
from FreeCAD in [Use Omphys in FreeCAD](use-omphys-in-freecad.md).
