# Model file: mesh

The `mesh` block: the size of the cells, smaller cells in some zones, refinement by the
estimated error, the quality and the shape of the cells. Degrees of the fields are in
[Discretization](model-physics.md#discretization-element-degree).
The other keys are in the [overview of the model file](model-file.md).

## Mesh size

Give the size of the cells in one of two ways: a level, or sizes by hand.

(mesh-level)=
### Automatic levels

```yaml
mesh:
  level: normal                   # coarse | normal | fine | very_fine
```

Omphys measures the geometry and chooses the sizes (ADR 0075): larger cells in the bulk, smaller
ones in thin parts, around holes and other curved sides, on short edges and on narrow faces.

| Level | Largest cell, as a part of the body's diagonal (1D, 2D, 3D) | Cells across a thin part (1D, 2D, 3D) | Cells around a full circle (2D, 3D) | Most cells (2D, 3D) |
| --- | --- | --- | --- | --- |
| `coarse` | 1/20, 1/15, 1/10 | 5, 2, 1 | 12, 8 | 20 000, 30 000 |
| `normal` | 1/50, 1/30, 1/18 | 10, 4, 2 | 24, 14 | 50 000, 100 000 |
| `fine` | 1/100, 1/60, 1/30 | 20, 6, 3 | 48, 22 | 150 000, 300 000 |
| `very_fine` | 1/200, 1/120, 1/48 | 40, 10, 4 | 96, 32 | 400 000, 800 000 |

**A level is a starting point, not a promise of accuracy.** It sees the shape of the body, not
what happens in it. It does not see a boundary layer of a flow, a front that moves, a wave shorter
than the cells, or a corner where the field has no limit. Run the next level and compare the number
you need: if it changes too much, the mesh is not fine enough. [ADR 0075](../adr/0075-automatic-mesh-levels.md)
has the errors measured on examples with a known solution.

- **Bending and thin layers need elements of degree 2**, the default of a solid
  (`discretization: {degree: 2}` in the others). With degree 1 the deflection of a slender beam was 11 % too small at `normal`, against
  0.1 % with degree 2.
- `level` replaces `max_size` and `min_size`: a file with both is refused. Without `level` the mesh
  is the same as before.
- `refinements` work with it, and the smallest size applies. Use them for what a level cannot see.
  A refinement larger than the level's largest size would do nothing, and is refused.
- The first mesh of `adaptive` can come from a level.
- The number of cells is estimated before meshing. Where the details ask for more cells than the
  limit of the level, they get larger ones, and `omphys run` warns. It happens in large thin sheets
  and in parts with many small holes. The limit is near, not exact, and does not count
  `refinements`.
- A curved side keeps at least 5 cells around it. Where that alone goes far above the limit, as for a
  wire thousands of times longer than its radius, the run stops before meshing and says so.
- The sharp tip of a cone often makes Gmsh fail, with a level as with a size by hand. End it in a small flat.
- The mesh follows the geometry: a sweep that changes a thickness gets the cells of each thickness.
- A mesh file (`source.mesh`) is used as it is, and refuses a level. `omphys verify` needs
  `max_size`, because it halves it.
- The geometry preview shows the shape with a few cells of its own, not those of the level.
- `manifest.json` has the level under `geometry.level`: the largest and the smallest size (m), the
  estimated cells and, if the details were left coarser, what they asked for (`limited`).

### Sizes by hand

`mesh.max_size` and `mesh.min_size` apply when Omphys meshes the geometry with
Gmsh (a primitive or a CAD file, see [Geometry source](model-geometry.md#geometry-source)):

- `max_size` is the target element size everywhere: a larger value gives a
  coarser mesh, a smaller one a finer mesh. Gmsh aims at the size; in 3D the
  longest edge of a tetrahedron may reach about twice it.
- Above about 1,000,000 estimated cells, `omphys run` prints a warning before meshing and goes on.
  The estimate is rough and usually low.
- Without `max_size`, Gmsh's default applies: about a tenth of the diagonal of
  the geometry's bounding box.
- `min_size` (not larger than `max_size`) raises any size below it: without
  `max_size`, it coarsens a mesh whose default size is smaller. With `max_size`
  set it changes nothing, since a refinement (below) may not ask for less.
- A ready-made mesh file (`geometry.source.mesh`) is used as it is: both
  settings are ignored, and `omphys run` and `manifest.json` (`geometry.note`) say so.

### Local refinement

`mesh.refinements` asks for smaller cells in part of the geometry, each zone
under a name of your choice:

```yaml
mesh:
  max_size: 5 mm
  refinements:
    in_the_coating:               # a region
      regions: coating
      size: 0.5 mm
    at_the_electrode:             # a boundary: from it, the size grows into the domain
      boundaries: electrode
      size: 0.2 mm
    near_the_joint:               # a distance to a boundary, here an interface
      boundaries: joint
      distance: 1 mm              # the size holds up to here
      size: 0.2 mm
      transition: 4 mm            # then grows to max_size over this length
    hot_spot:                     # a box: two opposite corners
      box: [[0 mm, 0 mm], [2 mm, 1 mm]]
      size: 0.1 mm
```

| Key | Meaning |
| --- | --- |
| `size` | Cell size in the zone; required, from `min_size` to `max_size`. |
| `regions`, `boundaries`, `box` | The zone: exactly one of them. `boundaries` takes outer boundaries and interfaces. A corner of the `box` has one length per coordinate (`r`, `z` in `2d_axisymmetric`). |
| `distance` | Only with `boundaries`: the size holds up to this distance from them (default 0). |
| `transition` | Length, outside the zone, over which the size grows linearly to `max_size`. By default twice the difference between the two sizes, so that the size grows by half the distance travelled. |

- Where zones overlap or their transitions meet, the smallest size applies.
- Sizes are targets, as `max_size` is. A zone much smaller than the cells
  around it needs its transition for Gmsh to notice it: do not shorten it below
  the size of those cells.
- With refinements, sizes come only from these zones and `max_size` (without it,
  a tenth of the diagonal). Without them the mesh is the same as before.
- Primitives, shapes, CAD and STL files take refinements, and so do the
  preview and the runs under `mpirun`. A mesh file (`source.mesh`) is refused:
  refine it where it was made.
- `omphys verify` halves `size` at each level, as it does `max_size` and
  `min_size`; `box`, `distance` and `transition` say where the zone is and stay,
  so the cells are halved everywhere.
- The two sides of a [periodic condition](model-physics.md#periodic-conditions) share one mesh:
  zones must reach both alike (name both boundaries, or let a box span them),
  otherwise the run stops with the two sizes found.
- `manifest.json` records each zone under `geometry.refinements`: the sizes and
  lengths in m, and the number of faces, edges or solids it took.

`examples/thermal/reentrant_corner` refines the corner of an L-shaped plate,
where the temperature gradient is unbounded.

### Adaptive refinement

`mesh.adaptive` refines the mesh where the error of the solution is: the model is
solved, its error estimated, the cells with most of it split, and so on (ADR 0062).

```yaml
mesh:
  max_size: 5 mm                  # the first mesh
  adaptive:
    target_energy_error: 0.02
    max_cells: 50000
```

| Key | Meaning |
| --- | --- |
| `target_energy_error` | Estimated relative error at which to stop, between 0 and 1; required. |
| `max_cells` | A mesh with more cells than this is not solved (default 200000). |
| `max_rounds` | Most times the mesh is refined (default 20). |
| `marking` | Fraction of the squared error held by the cells split in each round (default 0.5). Less gives more rounds. |

- The error is in the energy norm, a measure of the whole field: for heat conduction,
  the error of the temperature gradient weighted by the conductivity; for a solid, that of
  the strain weighted by the stiffness. It is relative to the solution, minus its mean for a
  scalar field. The error at one point may be larger.
- It is an estimate, not a bound. The true error was up to 1.7 times larger in the cases
  measured on flat sides, and for solids sometimes smaller, so leave a margin in the target.
- `manifest.json` lists the cells, unknowns and estimated error of each round under
  `engine.adaptive`. The results, and `mesh`, are those of the last mesh. If a limit
  stops the run before the target, the run is valid, with a warning, and the manifest has
  `target_reached: false`.
- It works with `heat_transfer`, `bioheat`, `electric_currents`,
  `electrostatics`, `species_transport`, `pde` with one field, `solid_mechanics` and
  `solid_mechanics_plane_stress`, alone or together, on every region or on part of them, in stationary
  and transient steps (below), in 2D (`2d_axisymmetric` too) and 3D, linear or not, and
  under `mpirun`. Mesh files with curved cells,
  contacts, periodic conditions, state variables, co-simulation and radiation between
  surfaces are refused.
- Solids: `linear_elastic` only, without `formulation: mixed`, and with a Poisson's ratio of at
  most 0.45 except in plane stress; a ratio that follows a temperature must be a table. Closer to 0.5 the estimate falls well below the error.
- **Several physics**, one after the other or coupled both ways, through `joule_heating`,
  `thermal_expansion`, or data that read another field. Each one is measured against its own
  solution and has to reach the target; `engine.adaptive` lists them under `physics` in each
  round, and the target is compared with the worst. The coupling `reactions` is refused.
- The estimate of a physics leaves out what it inherits from the errors of the fields it reads.
  With elements of the same degree that is the smaller part. With richer elements than those of
  the field it reads (a P2 temperature heated by a P1 potential) it may be most of the error,
  and the run has a note: give both the same `degree`.
- With physics coupled both ways, the estimate does not see how much the coupling amplifies the
  errors. Far from an instability that is little. Close to a thermal runaway (a conductivity
  that grows with the temperature, at a fixed voltage) a coarse mesh may report 30 % when the
  temperature is wrong by more than its own rise: refine more and compare the temperatures.
- A solid whose load is only round-off (thermal expansion at the reference temperature
  everywhere) has no error to compare with, and the run goes on to a limit.
- With a physics on part of the regions, only cells with the physics are marked, but
  `max_cells` counts the whole mesh.
- Regions, boundaries and interfaces keep their names, and flat ones their sizes.
- **Curved sides** (primitives, `shapes`, CAD files and FreeCAD documents): a node added on a
  curved boundary, or on a curved face between two regions, is moved onto it, so the mesh gets
  closer to the geometry as it is refined. With straight cells the estimate does not
  see the sliver left between them and the curve: with elements of `degree: 2` or more the true
  error was up to 2.1 times the estimate. Add `geometric_order: 2` there: each round is
  solved on [curved cells](#curved-cells), and on a ring in P2 the estimate was then within 5 % of
  the true error, itself 2.4 times smaller with as many unknowns. A cell that would fold over
  follows its side only part of the way (`cells_held_back`, with a note). The manifest has the size of that sliver, the nodes
  moved, and those left on the chord because the move would fold or flatten a cell
  (`engine.adaptive.curved_sides`: `largest_gap_m`, `nodes_moved`, `nodes_left`). A few cells
  along each curve in the first mesh are enough; far fewer leave more nodes behind.
- An STL surface or a mesh file has only flat facets, with nothing about the shape they stand
  for, so its curved sides keep the facets of the first mesh.
- With `refinements`, the first mesh has them. A mesh file can be refined too, if its
  cells are straight.
- `omphys verify` ignores it.

**With several study steps**, one mesh serves them all, and every round solves all of them again.
Each physics has to reach the target in each step. The manifest gives, in each round, the errors
of each step under `steps`.

**In a transient step** (ADR 0071), one mesh serves the whole step. The model is solved from the
start of the step to its end, the squared error of the mesh is summed over the time, the cells
with most of it are split, and the step is solved again from its start.

- It works with `heat_transfer`, `bioheat`, `species_transport`, `pde`, `electric_currents`,
  `electrostatics` and the quasi-static linear solids, alone or together, also coupled by
  `joule_heating` and `thermal_expansion`; with both schemes and with fixed or adaptive time
  steps. Each physics has its own error and has to reach the target.
- Refused: inertia (`dynamics: dynamic`, `mass`), `formulation: electroquasistatic` and
  `immobile_exchange`.
- With `perfusion_damage` in `bioheat`, the target is still the error of the temperature. The
  error that the accumulated damage carries, and passes on to the perfusion, is not in the
  estimate, and a note says so: compare the lesion with that of a smaller target.
- `target_energy_error` is the error **of the mesh**, integrated over the time and relative to
  the solution integrated in the same way. **The error of the time steps is not estimated**:
  `omphys validate`, the end of the run and the manifest (`time_error: not estimated`) say so.
  Compare with a run with a shorter `span.step`, or a smaller `tolerance`.
- `estimated_energy_error` is then the square root of an energy times a time.
- Version 1.4.0 left the solution of a quasi-static physics (a potential, a displacement) at the
  start of the span out of the estimate. Its errors differ a little from those of later versions,
  and a state that is on only at the start, such as the first pair of switched electrodes, got no
  small cells there.
- It pays when what needs small cells stays in one place: a layer under a wall, a source that
  does not move, a corner. When it moves, every cell on its way stays small during the whole step
  and there is little or no gain over a uniform mesh.
- When something is switched during the step, by an [event](model-couplings.md#global-variables-and-events) or by an
  expression of time, the mesh serves every state. Each one weighs by its energy and by how long
  it lasts: what is on for a short time takes small cells only with a small target. An event that
  reads the solution, as a thermostat does, may switch at another instant on each mesh; the mesh
  only gets finer, so the rounds end all the same. A study step for each state gives
  each one its own target.
- The estimate is made after every time step, on every mesh, and takes most of the time of a
  round. Against a uniform mesh with the same error, small 2D models ran 2 to 2.5 times faster
  with elements of `degree: 1`, and no faster with `degree: 2`.
  Joule heating over a re-entrant corner ran about twice as fast for an error of 2 % or less,
  and slower for 3 %.
- With an `advection` source that dominates over conduction in a cell, the estimate is larger
  than the error (3.3 times in the coarsest case measured), and the mesh finer than needed.
- Make the first mesh fine enough to see the initial field and the sources: what falls between
  its nodes is not in the estimate either.

`examples/thermal/oscillating_wall` refines the layer under a wall whose temperature oscillates.

### Mesh optimisation

`mesh.optimize: true` improves the worst tetrahedra once the mesh is made (default `false`).
It moves and reconnects the nodes inside each region, with the Netgen optimiser that comes in
Gmsh. The surface mesh is kept: boundaries, interfaces and periodic sides have the same nodes
and facets with it and without it. Try it when `omphys run` warns of a `poor mesh`.

Measured on the examples (Gmsh 4.15.2, straight cells; SICN is 1 for the best cell, see
[mesh quality](../how-to/run-a-model.md); `p1` is the value below which 1 % of the cells lie):

| Example | Cells | SICN min | SICN p1 | CPU to mesh |
| --- | --- | --- | --- | --- |
| `thermal/layered_plate` | 2090 → 2555 | 0.04 → 0.38 | 0.44 → 0.52 | 0.3 s → 1.3 s |
| `thermal/hollow_sphere` | 18164 → 16632 | 0.30 → 0.35 | 0.37 → 0.65 | 1.8 s → 5.9 s |
| `thermal/steel_wall` | 2624 → 2785 | 0.30 → 0.53 | 0.38 → 0.64 | 0.2 s → 1.0 s |
| `thermal/circuit_board`, 1.5 mm | 8919 → 10021 | 0.35 → 0.47 | 0.64 → 0.62 | 1.7 s → 5.6 s |
| `electric/busbar_joint` | 2045 → 2598 | 0.30 → 0.48 | 0.49 → 0.65 | 0.3 s → 1.5 s |
| `bio/electroporation_needles` | 10952 → 11259 | 0.30 → 0.44 | 0.37 → 0.59 | 2.2 s → 8.4 s |
| `solid/cantilever_modes` | 834 → 1475 | 0.34 → 0.51 | 0.45 → 0.64 | 0.3 s → 1.1 s |

- It is off by default: meshing takes 3 to 6 times longer, and the number of cells changes
  (often a few more; 77 % more in the coarsest of these meshes).
- It works on primitives, shapes, CAD, STL and FreeCAD files, keeps the sizes of `refinements`
  close to what they were, and gives the same mesh every time.
- With `geometric_order: 2` the straight cells are improved first and then curved. Next to a
  curved side the worst cell may gain nothing: what limits it there is the bulge of the side.
- With `adaptive`, every refined mesh is optimised too, between the same surfaces and before
  `geometric_order: 2` curves it. A region keeps the cells it had if its worst cell would get
  worse, and the whole mesh does if it would exceed `max_cells`;
  `engine.adaptive.optimized_meshes` counts the refined meshes that changed. The same true error
  took 23 to 75 % fewer unknowns, and the estimate got closer to it. Process 0 does this
  alone and holds the whole mesh: with first-order elements it took longer than it saved in most
  of the cases measured, with up to 40 000 unknowns ([ADR 0062](../adr/0062-adaptive-mesh-refinement.md)).
- Refused, with a message: 1D and 2D models, which have no tetrahedra, and a ready-made mesh
  (`geometry.source.mesh`), which is used as it is.

### Curved cells

`mesh.geometric_order: 2` gives the cells curved edges and faces that follow the
geometry (each edge gets a node on the curve or surface it belongs to). With the
default, 1, a circle is a polygon, and that error, proportional to the square of
the cell size, limits every field on it, whatever its degree:

| Disc and ball, P2 | order 1 | order 2 |
| --- | --- | --- |
| Area, volume, length of a circle | h² | h⁴ |
| Field, L2 error | h² | h³ |
| Gradient, H1 error | h^1.5 | h² |

Use it with `discretization.degree: 2` or more: a field of degree 1 gains little,
and on curved cells it no longer reproduces a linear field exactly. The number of
cells and of unknowns is that of order 1; the integrals cost more, since the
degree of their quadrature grows. A `quadrature_degree` you fix is used as
given: allow about 2 more than on straight cells. A geometry without curves gains nothing.

- Primitives, shapes and CAD files take it, with interfaces, refinements,
  physics on part of the regions and `mpirun`. A mesh file brings the order of its
  own cells (see [Gmsh mesh file](model-geometry.md#gmsh-mesh-file)).
- With [`adaptive`](#adaptive-refinement), the refined mesh stays straight and the
  cells are curved for each solution.
- Between two curved sides close to each other (a coating thinner than the
  cells), a curved cell may fold over itself. Omphys has Gmsh repair such cells
  (`geometry.repaired_cells` in `manifest.json`) and, if some remain, stops with
  their place: use smaller cells there.
- Probes find the cell from its curved shape. A probe on a curved boundary may
  fall just outside the mesh: the nearest cell takes it, up to 1 µm or 5 % of
  the cell's height away, whichever is less. Farther than that it is an error.
- The files hold second-order cells (`Triangle_6`, `Tetrahedron_10`): XDMF and VTK
  then keep a P2 field without loss, and only higher degrees need the `.bp` folder.
- The preview is drawn with straight cells in both cases.
- [Periodic conditions](model-physics.md#periodic-conditions) take them when the two sides have the same nodes.
- `surface_to_surface` radiation takes the view factors of the curved facets, and a concave one
  sees itself too (see the [theory page](../theory/heat-transfer.md)).
- Refused, with a message: STL files (their surface is flat triangles).
