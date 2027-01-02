# Model file: results and checks

What a run writes (probes, views, files) and what is checked before it (`omphys validate`) or
with a known solution (`omphys verify`).
The other keys are in the [overview of the model file](model-file.md).

## Probes

`probes` names points and lines where every field solved in every study step
is sampled, at each instant written to the XDMF file. A probe is either

- `point: [x, y, z]`, or
- `line: {from: [...], to: [...], points: N}`, `N` equally spaced points (2 to 1 000 000),
  both ends included.

Coordinates are lengths with a unit (a bare number is refused), one per
coordinate of the space: `[x]` in 1d, `[x, y]` in 2d, `[r, z]` in
`2d_axisymmetric` (with `r >= 0`) and `[x, y, z]` in 3d. Names follow the
rules of other names and are unique. A point outside the box around a
primitive or shapes is reported by `omphys validate`; any other point outside the mesh, when the
run starts, before solving; a point
outside the regions of a physics on part of them is left empty for that
physics. The
values go to `<study>_<physics>_probes.csv` and `manifest.json`; see
[Sample fields with probes](../how-to/sample-fields-with-probes.md).

## Views

`views` keeps, by name, what to look at in the results (ADR 0076). The interface writes them
(*Save view...*) and draws them again after each run; the engine checks their shape and
does not use them. They change no result, and a sweep does not compute its points again because of them.

```yaml
views:
  Hot corner:                     # any text
    type: picture                 # picture | line | probes | table
    field: temperature
    physics: heat                 # optional, as study and step: the first that has the field
    time: 60 s                    # default: the last instant; mode: 2 in an eigenvalue step
    cut: {type: slice, normal: y, position: 0.3}
  Through the wall: {type: line, field: temperature, along: x}
  Sensors: {type: probes, field: temperature}
  Flows: {type: table, table: boundary_quantities}
```

| Type | Keys |
| --- | --- |
| all but `table` | `field`; optional `physics`, `study`, `step` (from 1), `component` (`x`, `y`, `z`; default: the magnitude), and `time` or `mode` |
| `picture` | `cut` (`type: clip` or `slice`, `normal`, `position` from 0 to 1 along it), `deformed` (the scale of the displacement), `arrows`, `streamlines`, `equal_values` (how many, 1 to 50), `same_colours` (one range of colours for all the instants), `pictures_per_second` (how fast they play at most, 1 to 30; default 10), `camera` (`position`, `target`, `up`, from the centre of the geometry, in lengths of its diagonal) |
| `line` | `along: x` (through the middle), or `from` and `to`; `points` (201), `as_table`, `same_colours` (one range of values for all the instants), `pictures_per_second` |
| `probes` | `probe`, a line probe; without it, the point probes over time; `as_table` |
| `table` | `table`: `boundary_quantities`, `region_quantities`, `modes`, `modal_masses` or `probes` |

A name that the results do not have is not an error of the model: the interface says it when the view is
opened. Omphys 1.5.0 and older refuse a file with `views`; take the block out for them. 1.6 refuses
`pictures_per_second`.

## Output

In `manifest.json`, each entry of `fields` is one field of one study step: `study`, `step`
(from 1), `physics`, `name`, `unit`, its range `min` and `max` (at `time`, the last instant, in a
transient step) and `files`, those to open to see it (`.xdmf`, `.bp`, `.pvd`; empty with
`formats: []`). There are several with several formats, and with XDMF for a field that jumps on a
contact interface, one for each side. The mode shapes of an eigenvalue step are under `modes`,
with their `study`, `step` and `file`. Manifests of Omphys 1.0.1 and earlier have no `study`,
`step` and `files` in `fields`; there, the entries of a field follow the order of the steps.
The velocity and the acceleration of a step with inertia have no entry: their files are the
displacement's with `_velocity` and `_acceleration` added to the name.

`model.space` is the space of the geometry, as the model writes it: `1d`, `2d`, `2d_axisymmetric` or
`3d`. Runs of Omphys 1.6 and before do not have it.

With `vtk` among the formats, `names` says where the named parts are: the numbers of the `regions`, the `boundaries` and, if
there are any, the `interfaces`, and the `file` with their mesh nodes, `<model>_names.npz` (read it with `numpy.load`).
`points` has the coordinates in m (n x 3). `boundary_nodes` and `boundary_tags` are pairs: a row of `points` and the number of
a boundary or interface that has it; `region_nodes` and `region_tags` are the same for the regions, and are empty with a
single region. A node where two parts meet is in two pairs. The mesh is that of the results, refined if `mesh.adaptive`
refined it. Runs of Omphys 1.6 and before do not have it.

`output.formats` chooses the file formats every solved field is written in,
at the same instants (each transient output and the end; the instant of a
stationary step):

```yaml
output:
  formats: [xdmf, vtk]            # or a single one: formats: vtk; none: formats: []
  acceleration: true              # optional: also the acceleration of dynamic fields
  region_aggregates: [temperature, electric_field_norm]   # optional, or: all
  boundary_series: true           # optional: flows and forces at every output instant
```

| Format | Files, per study step and physics | Read by |
|---|---|---|
| `xdmf` (default) | `<stem>.xdmf` + `<stem>.h5` | ParaView, most viewers |
| `vtk` | `<stem>.pvd`, listing per instant `k` a `<stem>{k:06d}.pvtu` with one piece `<stem>_p<rank>_{k:06d}.vtu` per MPI process | ParaView, FreeCAD FEM (ADR 0021) |

`<stem>` is `<study>_<physics>` (`<study>_step<n>_<physics>` in a study with
more than one step). Both formats hold the field at the degree of the mesh
geometry (P1 on a linear mesh), named as the field (`temperature`), with times
in s; a field of a higher degree also gets its lossless `.bp` folder when
`xdmf` is among the formats (see [Discretization](model-physics.md#discretization-element-degree)). The VTK
files are ASCII and grow with each instant: they suit FreeCAD and modest
models; XDMF is more compact. Without `output`, a model writes XDMF alone;
every file written is listed under `files` in `manifest.json`. A repeated
format or an unknown name is reported at `output.formats`.

`formats: []` writes no field files at all (no XDMF, VTX or VTK), for long runs
whose fields would fill the disk and whose results are read from samples: probes
(`<stem>_probes.csv`), region series (`<stem>_regions.csv`), boundary series
(`<stem>_boundaries.csv`), region and boundary integrals,
region aggregates, events and the rest of `manifest.json` are written as usual,
at the same instants. An eigenvalue step then records no `file` for its modes.

A physics may also write *derived fields*, computed from its solution after the
solve, each to `<stem>_<name>` in the same formats, with its range in the run
report and `manifest.json`: solid mechanics writes `von_mises_stress` (Pa) next
to the displacement, and a hyperelastic solid also the Cauchy stress components
`cauchy_stress_<ij>` (Pa); electric currents write `current_density` (A/m², the
vector −σ∇V), `electric_field` (V/m, −∇V) and `electric_field_norm` (V/m, |∇V|).
The von Mises stress is computed from the components of the stress where it is read (at a node, a
probe, the points of a mean), so it is never negative ([theory](../theory/solid-mechanics.md#von-mises-stress)).
In a transient step they are written once, at the end. Derived fields are also
sampled on the probes, to `<stem>_<name>_probes.csv` and `manifest.json`. A
discontinuous derived field (the current density) keeps its jumps: XDMF holds it
as cell values (and, above degree 0, also in the lossless `.bp` folder), VTK as a
discontinuous field, each cell with its own nodal values.

None of the formats takes a field of edge or face elements (Nédélec, Raviart-Thomas), of
which only the tangential or the normal component is continuous. Such a field is written as
a discontinuous one of its own degree, so its jumps between materials stay:

| File | What it holds of such a field, on a mesh of straight cells |
|---|---|
| `.xdmf` | its value at the middle of each cell |
| `.bp` (VTX, with `xdmf`) | the whole field, exactly |
| `.pvd` (VTK) | its values at the vertices of each cell: exact for degree 1; a higher degree loses what it adds between them |

On [curved cells](model-mesh.md#curved-cells) the field is not a polynomial and is interpolated in each
cell, with a note in the run. Probes and integrals read the field itself in every case.

`output.region_aggregates` (ADR 0040) lists scalar fields, solved or derived, or
`all` for every one: for each, the run records in `manifest.json`
(`region_quantities`) and prints `<field>_min`, `<field>_max` and `<field>_mean`
over each region of its physics and over all of them (`region: null`), at the end
of each study step. The extremes are over the field's nodes in the region (exact
for P1 and DG0); the mean is ∫f dx / ∫dx, weighted by 2πr on axisymmetric models.
A vector field is skipped (ask for its norm, e.g. `electric_field_norm`).
The aggregates of a solved field are evaluated at every instant it is written
(the output instants of a transient step, the end of a stationary one) and go,
every instant, to `<stem>_regions.csv`; the manifest keeps the last (ADR 0041).
Derived fields are evaluated once, at the end.

`output.region_integrals` (ADR 0041) integrates expressions over regions at the
same instants:

```yaml
output:
  region_integrals:
    dissipated: {expression: "sigma_value*norm(grad(electric_potential))^2"}
    mean_rise: {expression: "temperature - 300[K]", operation: mean, regions: [chamber]}
    hot_and_strong:
      expression: "if(norm(grad(electric_potential)) > 1[kV/cm], temperature, 0[K])"
      physics: heat
```

- `expression` reads coordinates, `t`, the field of every physics and its
  gradient (`grad`, `diff`, `norm`); it must be a scalar. Of a vector field take a component
  or the size, `displacement_x` or `norm(displacement)`, not `displacement`: the mean of
  `velocity_x` over a channel times its section is the flow rate, and `diff(velocity_x, y)` the
  shear rate of a flow along x.
- `operation: integral` (default) gives ∫f dx in the unit of f times m³ (3D and
  axisymmetric, weighted by 2πr), m² (plane 2D, per metre of depth) or m (1D);
  `mean` gives ∫f dx / ∫dx in the unit of f; `max` and `min` give the largest and
  the smallest value of f, in the unit of f, at the interpolation points of a
  discontinuous Lagrange element of degree `points_degree` in every cell of the
  region (default: the degree of the physics' field; 0 is the centroid, 1 the
  vertices, 2 the vertices and the edge midpoints). Only the cells of the region
  count, so a gradient that jumps at an interface is taken on the region's side:
  `{expression: "norm(grad(electric_potential))*0.2[um]", operation: max, regions: wall}`
  is the largest |∇V|·d in the wall, its inner face included.
- `regions` (default: those of the physics) are reported one by one and in total
  (`region: null`).
- `physics` is the physics at whose output instants it is evaluated, with the
  fields it sees (its own, those solved before it in the step or study, and those
  solved with it); it may be left out when the expression reads the fields of one
  physics only. Not evaluated yet for a field broken on contact interfaces (the run
  notes it).

`<stem>_regions.csv` has one row per instant, quantity and region:
`time [s],quantity,region,unit,value` (an empty region is the total; values in
SI). The values of the last instant go to `manifest.json` under
`region_quantities`, with the physics, unit and time.

`output.boundary_integrals` (ADR 0093) does the same on boundaries: the mean temperature of a face, its
hottest point, the field at an electrode.

```yaml
output:
  boundary_integrals:
    mean_temperature: {expression: temperature, boundaries: cooled_face, operation: mean}
    hottest: {expression: temperature, boundaries: [cooled_face, top], operation: max}
    field_in_glass:
      expression: "norm(grad(electric_potential))"
      boundaries: joint        # an interface between two regions
      side: glass
      operation: max
```

- `expression`, `operation` and `physics` are as in a region integral.
- `boundaries` (required) are outer boundaries and interfaces, reported one by one and together (`boundary: null`).
- `operation: integral` (default) gives ∫f ds in the unit of f times m² (3D and axisymmetric, weighted by
  2πr), m (plane 2D, per metre of depth) or 1 (1D, where a boundary is a point); `mean` gives ∫f ds / ∫ds. A
  boundary on the axis of revolution has no area: a mean there is refused.
- `max` and `min` are the largest and the smallest value **at points of each face of the mesh**, those of a
  Lagrange element of degree `points_degree` on it: 0 is the middle of the face, 1 its vertices, 2 its vertices
  and the middles of its edges. By default it is the degree of the physics' field, whose nodes on the boundary
  those points then are. The true extreme may lie between them: refine the mesh, or raise `points_degree`.
- `side` is the region whose cells give the values. It is required on an interface between two regions of the
  physics, where a gradient has a value on each side (and a field that a contact breaks has two as well); nothing
  is averaged over the two sides. On an outer boundary it keeps only the part that belongs to that region. An
  interface with only one region in the physics needs no `side`.
- A boundary that lies only partly on the regions of the physics is refused, as in a condition, unless `side` is
  given.
- Not evaluated yet for a physics solved on its own whose field jumps on a contact: the model is refused.
- No name may be that of a region integral too, nor of what the physics already reports on its boundaries
  (`heat_flow`, `current`).

`<stem>_boundary_integrals.csv` has one row per instant, quantity and boundary:
`time [s],quantity,boundary,unit,value` (an empty boundary is the total). The values of the last instant go to
`manifest.json` under `boundary_quantities`.

The flow through a boundary and the force on it are not integrals to write by hand: each physics reports them
(`heat_flow`, `current`, `reaction_force_x`), and more exactly than the gradient integrated on the face.

`output.boundary_series: true` gives the boundary quantities of transient steps
(flows, reaction forces, interface quantities; otherwise only their value at the
end of the step is kept) at every output instant, in `<stem>_boundaries.csv` and
under `boundary_series` in `manifest.json`. One row per instant, quantity and
boundary: `time [s],output [s],interval [s],quantity,boundary,from,to,unit,value`,
values in SI, `from` and `to` only on an interface.

- `output` is the output instant, that of the fields. A flow belongs to a time
  step, not to an instant: `interval` is the length Δt of the step that ends at
  `output`, and `time` the instant the value approximates. With `backward_euler`
  that is `output`; with `crank_nicolson` it is **the middle of the step**, and
  the value is the mean flow over it. Plot the values against `time`.
- Value × `interval` is what crossed the boundary in that step, in the balance of
  the time scheme. With `output_every: 1` and `backward_euler`, their sum over the
  rows is what crossed it in the whole step of the study. The first two steps of
  `crank_nicolson` and every adaptive step are solved as two halves, and the row
  is the second half: integrate the series over `time` there.
- With inertia (a solid with `dynamics: dynamic`, a `pde` with `mass`) the reaction forces and
  flows include the inertia and the damping: they are what the step balanced, at `time` =
  `output` − α_f Δt with α_f = ρ∞ / (1 + ρ∞) (the middle of the step for `spectral_radius: 1`,
  0.44 Δt before its end for the default 0.8). At that instant they add up to the rate of
  momentum minus the body forces, to round-off. `interval` is empty.
- `interval` is empty, and `time` equals `output`, for a quasi-static physics, steps of `bdf2`,
  and quantities integrated from the solution (net radiation,
  electrostatic forces).
- The start of the step has no row, since no time step ends there; only a
  quasi-static physics, solved at that instant too, has one.
- An event at the instant changes the flow only from the next step on. A state
  variable with `coupling: explicit` (the default) enters the step as a prediction,
  corrected once the step is solved. The value at the end of the step in
  `boundary_quantities` is evaluated after both. With an event at the end of the
  step, or coefficients that read such a state variable whose rate depends on the
  solved fields, it therefore differs from the last row, and **the row is the flow
  that balances the step**; otherwise the two are identical.
- It costs one evaluation per output instant: measured on a 3D heat model with 747
  to 72 000 cells, about 0.7 of a linear time step and 2 % to 6 % of a nonlinear
  one. Hence off by default; `output_every` spaces the instants out.

A physics may also report small *matrices* computed with its forms, each to
`<stem>_<name>.csv` (first column `row`, the row label; then one column per
label, `<label> [<unit>]`, values in SI) and to `manifest.json` under
`engine.matrices` (study, step, physics, `name`, `unit`, `rows`, `columns`,
`values`, the physics' own extra keys and `file`). Electrostatics writes the
Maxwell capacitance matrix of the terminals named on its conditions
(`terminal: <name>`, ADR 0049; see
[Electrostatics](../theory/electrostatics.md#capacitance-matrix)) to
`<stem>_capacitance_matrix.csv`, in F (F/m on plane 2D models, F/m² in 1D).

## What `omphys validate` checks

- Shape: required fields, allowed values, no unknown keys, no repeated keys.
- Parameters and the sweep: names, references (`$name`, `$(...)`), units, overrides
  of the same dimension, swept parameters declared, ranges; the summary prints the
  parameters and the sweep's size.
- Units and bounds of every parameter, against the physics interface.
- The element degree (`discretization.degree`), against the degrees the physics offers;
  the other keys of `discretization` are blocks of the physics' own settings
  (`surface_to_surface` in heat transfer), each checked by the physics at its own key.
- Rules of each physics that involve several conditions or the space, such as
  [surface-to-surface radiation](model-physics.md#surface-to-surface-radiation): never also
  `radiation` on the same boundary, not in 1D; its enclosures are listed in the summary.
- Expressions and tables: syntax, units, variables (coordinates of the model's
  space, fields of the physics, time), what each parameter may depend on, table
  points and coverage; warnings for absolute `[degC]` literals added to
  temperatures.
- Names: regions and boundaries exist; each region has at most one material;
  every region where a physics applies has the material properties it needs.
- Interfaces: `between` names two different declared regions; names are unique
  among regions, boundaries and interfaces; `geometry.source.interfaces` names
  declared interfaces; a condition goes where its type allows: an outer
  boundary or an interface with one side in the physics' regions takes types
  for outer boundaries, an interface with both sides in them takes types for
  interfaces, and an interface with no side in them takes no condition of that
  physics (see [Physics on part of the regions](model-physics.md#physics-on-part-of-the-regions)).
- Fields read across physics: a material table, an expression, a coefficient of
  an `equation` block (`pde`) or a coupling that reads the field of another
  physics lies inside the regions of that physics, and one of the two is on every region or
  both are on the same ones. A density tabulated in temperature is accepted in a solid whose
  steps are all stationary and that has no gravity, even if no physics solves the temperature.
- A physics that solves several fields together (`laminar_flow`: velocity and pressure) is not
  solved in an eigenvalue step, with `linear_solver` other than `direct`, with a `scheme`
  other than `backward_euler` or `bdf2`, with events or state variables, with an
  `antiperiodic` constraint, with any periodic constraint in a `monolithic` group, in a
  co-simulation, in a `monolithic` group where another physics reads the pressure, or with a `couplings` entry that writes into it; each message says what to do.
- In a transient step with such a physics, the others solved together with it have no inertia
  (`dynamics: dynamic`) and no state variable with `coupling: implicit` or a `maximum`; with
  `bdf2`, no state variable, no condition that breaks a field on an interface
  (`thermal_contact`) and no `adaptive` steps either.
- A `cavity_modes` physics with an outer boundary without a condition, in a model that is not 3D, in a step that is not
  `eigenfrequency`, with `normalization: max`, a `damping` or periodic sides, or with a property that depends on anything but
  the coordinates. Losses of its materials give a warning.
- An `electromagnetic_waves` physics with an outer boundary without a condition (the message names
  it), in a model that is not 3D, in a step that is not stationary, with periodic sides, or with a
  property that depends on anything but the coordinates; one with no `current_density` and no `port`
  with an `incident_power`, or with more than one of these; ports with the same number; a boundary with two conditions; a
  `surface_impedance` that is not a good conductor or is thinner than three skin depths. The run also
  refuses a `port` that is not the section of a rectangular guide above its cut-off
  ([ports](../theory/electromagnetic-waves.md#ports-and-s-parameters)).
- A `laminar_flow` whose sources or viscosity read its own fields or a global variable, or whose
  `density` depends on anything but the coordinates.
- A solid with `formulation: mixed` is not solved in a monolithic group with inertia, with a flow
  or with a `linear_solver` other than `direct`, nor periodic or co-simulated; with `incompressible_neo_hookean` a `buckling` step takes no `normalization: stiffness`.
- A `buckling` step solves only physics that offer a geometric stiffness (the solids, and a
  `pde` whose equation or conditions read its field).
- An `eigenfrequency` or `buckling` step of a `pde` takes no `convection` that
  `conservative_convection` does not equal: the operator would not be symmetric. Where a
  coefficient reads the field, or both are different expressions, only the run knows.
- A warning for a `buckling` step of `neo_hookean` in the displacement form with
  `poissons_ratio` of 0.33 or more, or of `saint_venant_kirchhoff` with 0.40 or more
  ([buckling steps](model-studies.md#buckling-steps)).
- A transient step of a `pde` with `mass` needs it on every region of the physics, and takes no
  `storage`; it takes neither `dynamics: quasi_static` nor co-simulation.
- Physics of an eigenvalue step that read a field of another physics are on the same regions
  as it.
- State variables (also the immobile concentration of an `immobile_exchange`) read by another
  physics solved in the same step: both are on the same regions, and in a stationary step the
  equation does not read a value known only after the solve. A later step reads either.
- The rate or the `maximum` of a state variable reads fields solved on the regions of its physics:
  a field of a physics on other regions is refused in a transient step.
- The physics of a co-simulation is one, solved in the step on its own: no coupling into it,
  and no field read from or by another physics of the step.
- `pressure_point` is not given with an `outlet` or a `pressure`, which fix the pressure
  already, nor next to a boundary without a condition (periodic sides are not such), which does
  too. Only the run knows it in an axisymmetric model (the axis takes no condition), of an outer boundary when the flow is on part
  of the regions, and of faces without a name. A fluid in separate parts takes one
  `pressure_point`, in a part whose boundaries all prescribe the velocity; the other such parts
  get a pressure with zero mean.
- Field names given by `field:`: allowed by the physics, a valid expression variable.
- Studies: steps name existing physics; a transient step has initial values
  unless an earlier step solves that physics; an eigenvalue step matches the time
  order of its physics (`eigenfrequency` or `eigenvalue`) and solves each on its own;
  a warning for `coupling:` settings in a step solved by the monolithic strategy,
  which ignores them.
- Couplings and fields read from other physics: see
  [Couplings between physics](model-couplings.md#couplings-between-physics).
- Periodic constraints: see [Periodic conditions](model-physics.md#periodic-conditions).
- Probes: either `point` or `line`; coordinates are lengths, as many as the
  space has, `r >= 0` on axisymmetric models; a line has 2 to 1 000 000 points and
  distinct ends. With a primitive or shapes, a probe outside the box around the
  geometry is refused; whether a point is inside the mesh is checked by `omphys run`.
- Places in a CAD, STL, FreeCAD or mesh file (`plane`, `line`, `box`): coordinates are
  lengths with a unit, and two regions or two boundaries never take the same name or place.
  A name that is nowhere in a STEP file is refused; in other files the run finds it.
- Warnings for values that are probably in the wrong unit: a `mesh.max_size` that asks a single
  primitive for more than about 100 million cells, and a transient step with more than
  10 million instants.
- A warning for a pattern of `sweep.results` that no result of the model can match.

Problems inside one part (a condition, a material) are reported with file,
line and field. Cross-reference problems are reported once every part is valid.

Two more checks need the mesh or the result, so the run makes them (ADR 0086):

- A stationary step of heat, bioheat, electric currents, species or `pde` is refused where nothing
  fixes the value of the field in a connected part of the domain: give a value, a convection, a
  reaction or a contact with a part that has one. So is a transient step of a physics that stores
  nothing in time (electric currents, a `pde` without a time derivative), unless a condition there
  may be turned on later, by the time or by an event. For the others, a transient step is a way out
  too.
- The notes of the run say when a result is out of its model: below absolute zero, out of the range
  of its data, a Reynolds number above 2300 in an internal flow, a flow that its mesh does not
  resolve, fluid that comes back in through an outlet, large displacements or strains in a linear solid, elements of degree 1 in a solid.

## Verification block (`omphys verify`)

A model may carry a manufactured solution for `omphys verify` (ADR 0026);
`omphys run` ignores the block, `omphys validate` checks it.

```yaml
verification:
  solution: "1[mol/m^3] + 0.5[mol/m^3]*sin(pi*y/1[m])*(x/1[m] + sin(2*x/1[m]))"
  physics: drug        # optional when the model has one physics
  field: concentration # optional when the physics solves one field
  levels: 3            # meshes, the mesh sizes halved at each one; 3 to 6
```

`solution` is an expression (or `{expression: ...}`) in the field's unit that
varies only in space. `mesh.max_size` is required. See
[Verify your own equation](../how-to/verify-your-own-equation.md).
