# ADR 0062: The mesh is refined where a hierarchical estimate of the error is large

- **Status:** Accepted (Jânio, 2026-12-23; the two decisions below are his, the rest is under
  his standing pre-approval)
- **Date:** 2026-12-23
- **Ticket:** `ADAPTIVE_MESH_REFINEMENT`
- **Relates to:** ADR 0003 (geometry and mesh), ADR 0013 (formulations), ADR 0017
  (element degree), ADR 0020 (interfaces)

## Context

`mesh.refinements` puts small cells where the user knows they are needed. At a
re-entrant corner, or where four materials meet, the gradient of the solution is
unbounded, uniform meshes converge slowly whatever the degree of the elements, and
nothing in a run says how large the error is. Adaptive refinement answers both: solve,
estimate the error, split the cells that hold most of it, repeat.

dolfinx 0.11 refines meshes (`dolfinx.mesh.refine`) but has no error estimator, and its
marking is by the maximum only (`mark_maximum`). The formulation of a physics gives the
backend a weak form, not a flux, so the estimator has to work from the weak form.

## Decisions of the author

Jânio, 2026-12-23:

1. The target is the relative error **in the energy norm**, a measure of the whole field,
   not the error of one chosen result. The key `target_energy_error` and the manifest say so.
2. A run that meets a limit before its target ends **as valid, with a clear warning** in the
   terminal, the progress events and the report, and `target_reached: false` in the manifest.

## Decision

### Estimator: hierarchical

The residual of the solution is tested with functions one degree higher. For each edge,
face and cell of the mesh, a small problem with the degrees of freedom inside it gives a
local correction, and the energies of these corrections, summed, estimate the squared
error (Bank and Smith 1993; Ainsworth and Oden 2000, chapter 5). It is one assembly and
many small dense solves, with no global system.

It needs only the residual of the weak form and its derivative, which every physics
already gives. Sources, coefficients, fluxes, convection and nonlinear terms are included
with no code in the modules.

The error is in the **energy norm** of the linearised equation. The relative error divides
it by the energy norm of the solution minus its mean, so that it does not depend on the
zero of the temperature scale.

### Marking: Dörfler

The fewest cells that hold a fraction of the squared error (`marking`, 0.5 by default)
are marked (Dörfler 1996). Cells tied with the last one are marked too, so that symmetric
problems keep symmetric meshes.

### Refinement, regions and boundaries

`dolfinx.mesh.refine` bisects edges (Plaza and Carey 2000), with no hanging nodes. From
its source and from measurements:

- A child takes the region of its parent, and a facet that lies on a facet of the parent
  takes its boundary or interface. We copy the tags ourselves, because
  `dolfinx.mesh.transfer_meshtag` refuses meshes with ghost cells, which interfaces need
  under MPI.
- The parents that `refine` returns are in the order in which the children were made, not
  in the numbering of the new mesh: `original_cell_index` links the two. Read directly,
  only 17 % of the cells of a square had the right parent; through that index, all of
  them, in 2D and 3D, on one and two processes.
- The size of every region, boundary and interface is compared with that of the first
  mesh, to 1e-9. A difference stops the run.

### In the model file

```yaml
mesh:
  max_size: 5 mm
  adaptive:
    target_energy_error: 0.02     # required; relative, in the energy norm
    max_cells: 200000             # a finer mesh is not solved
    max_rounds: 20                # refinements
    marking: 0.5
```

Without `adaptive` nothing changes. The run stops at the first of: the target reached,
the next mesh above `max_cells`, or `max_rounds` refinements. When a limit stops it, the
run is still valid, with a warning that gives the error reached and the target.
`manifest.json` has the cells, unknowns and estimated error of each round
(`engine.adaptive`; a relative error that is not finite is `null`), and its `mesh` is the
last one. The files are those of the last round.

### Refused

(The notes of 2026-12-24 and 2026-12-27 lift some of these, and ADR 0071 proposes transient
steps.) With a message, when the model is validated where possible: a physics whose estimate has not
been verified (below), 1D, curved cells and quadrilaterals or hexahedra, contacts,
periodic conditions, state variables, more than one physics, fields that are not a single scalar, a physics on part of the regions, anything
but one stationary step, co-simulation and non-local terms (radiation between surfaces).

An equation whose linearised form is not positive on some cell is refused too, because it
has no energy norm.

### Which physics

The estimator is generic, but a physics takes it only after a check against an exact
solution: its interface then says `adaptive_mesh=True`. Verified in
`core/tests/integration/test_adaptive_physics.py`: `heat_transfer`, `electric_currents`,
`electrostatics`, `species_transport` and `pde`, with a jump of the coefficient between
regions, and `bioheat`, `species_transport` and `pde` with a reaction and, in the last two,
a velocity. Any other physics is refused.

## Measurements

`benchmarks/verification/adaptive_mesh/run_study.py` repeats them.

Energy-norm error against the number of unknowns N, `error ~ N^-rate`, over the second
half of the rounds. "Efficiency" is the estimated error over the true one; 1 is exact.

| Case | Best rate, p/d | Rate, adaptive | Rate, uniform | Efficiency | Last mesh: smallest SICN, gamma |
| --- | --- | --- | --- | --- | --- |
| corner, P1 | 0.50 | 0.52 | 0.34 | 0.83 to 1.01 | 0.60, 0.46 |
| corner, P2 | 1.00 | 1.03 | 0.34 | 0.80 to 0.99 | 0.60, 0.46 |
| corner, P3 | 1.50 | 1.73 | 0.34 | 0.81 to 0.97 | 0.60, 0.46 |
| quadrants, P1 | 0.50 | 0.52 | 0.26 | 0.73 to 0.94 | 0.62, 0.49 |
| quadrants, P2 | 1.00 | 1.04 | 0.25 | 0.69 to 0.90 | not kept |
| smooth, P1 | 0.50 | 0.51 | 0.52 | 0.79 to 0.95 | 0.60, 0.46 |
| smooth, P2 | 1.00 | 1.07 | 1.02 | 0.60 to 0.93 | 0.60, 0.46 |
| edge, 3D, P1 | 0.33 | 0.34 | 0.29 | 0.71 to 0.78 | 0.28, 0.09 |
| edge, 3D, P2 | 0.67 | 0.61 | not measured | 0.64 to 0.73 | 0.31, 0.12 |

On `smooth`, against uniform meshes with as many unknowns, the error is the same for P1 and
about a quarter larger for P2: the rate is kept, not the constant. The 3D meshes are small
(at most 14000 cells), so their rates are not yet the final ones.

**It is an estimate, not a guaranteed bound.** It is usually below the true error: in the
cases above it is 60 % to 101 % of it in 2D, and 64 % to 78 % in 3D. A run that reached
`target_energy_error: 0.02` in 3D may have an error of 0.03.

`corner` is the L-shaped plate with `r^(2/3)`; `quadrants` has four quadrants of
conductivities 5.8 and 1, with `r^(1/2)`; `smooth` is `sin(pi x) exp(y)`; `edge` is the
corner extruded.

### Against recovery of the gradient

Measured with a prototype, with the gradient projected on continuous functions of the same
degree, region by region (Zienkiewicz and Zhu 1987):

| Case | Rate, recovery | Efficiency, recovery |
| --- | --- | --- |
| corner, P1 | 0.51 | 0.97 to 0.98 |
| corner, P2 | 1.07 | 0.79 to 0.85 |
| smooth, P1 | 0.50 | 0.98 to 0.99 |
| smooth, P2 | 1.00 | 0.61 to 0.63 |

## Alternatives considered

- **Recovery of the gradient.** Just as good for marking, and slightly closer for P1, but
  at P2 on a smooth solution it reports about 60 % of the error, and a target needs the
  value. It also needs the flux of each physics, to weigh it by the conductivity.
- **Explicit residual estimator** (cell residuals and jumps of the flux). It has an
  unknown constant, so it marks but does not measure, and it needs the strong form of
  each physics. Not measured.
- **Goal-oriented estimate** (the error of one chosen result). More useful to engineers,
  but it needs an adjoint solve and a way to name the goal. It can come later: the marking
  and the refinement would be the same.
- **Maximum marking** (dolfinx). Its threshold follows one cell, so the work per round is
  unpredictable next to a singularity.
- **Meshing again with Gmsh** from a map of sizes. It would coarsen too, and follow curved
  boundaries, but it does not work for imported meshes, and each round would mesh all over.

## Consequences

- (Changed by the note of 2026-12-27.) A curved boundary stays the polygon of the first mesh: refinement adds nodes on its
  straight sides. The estimate does not see that error. Give such a boundary a small
  enough `max_size` or `refinements`. A run on a geometry with curved sides has a note that
  says so, from the curvature Gmsh gives. An STL surface or a mesh file has only flat
  facets, with nothing about the shape they stand for, so those runs have no note.
- The energy norm is a global measure. The error at a point, or of the largest flux, may
  be larger or smaller. At a re-entrant corner the largest flux is infinite, and refining
  makes it grow.
- The values prescribed on a boundary are interpolated, and the error of that is not in
  the estimate.
- Cells are only split, never merged. The quality of the cells falls a little in the
  first rounds and then stays (see the table).
- Under MPI the cells stay on the process of their parent, so a refined corner loads one
  process more than the others. The result is right; the speed-up is not the best.
- Later, one PR each: vector fields and physics on part of the regions (done, see the note
  of 2026-12-24), several physics (done, see the second note of 2026-12-27), and transient steps, which need the fields to be carried from mesh to mesh.

## Note (2026-12-24): part of the regions, and vector fields

Ticket `ADAPTIVE_MESH_EXTRAS`. Two of the refusals above are lifted, for stationary steps.

**A physics on part of the regions** (ADR 0025) is estimated on the sub-mesh of its regions,
and the share of each cell is given to its parent cell. The mesh that is refined is always
the whole one. Cells outside the regions are never marked, but some are split so that no node
hangs. `max_cells` counts every cell, with the physics or without. Measured with
`heat_transfer` (below), `electric_currents`, `electrostatics`, `species_transport` and `pde`;
`bioheat` takes it too, from the same code, but was not run on part of the regions.

**A vector field.** The local problem of an edge, face or cell has every component of the
functions inside it. A roller holds one component and leaves the others free, so the
formulation now says which components each essential condition holds (`LinearForms.held`). They
cannot be told from the degrees of freedom of the solution: on a side with a single P1 facet,
the conditions of the two sides next to it hold both of its nodes. A vector field whose
conditions are not all declared is refused. The relative error is over the energy norm of the
displacement itself, not minus its mean: a translation has no strain energy, except along `r`
in an axisymmetric solid, where it is not arbitrary.

**Which solids.** `solid_mechanics` and `solid_mechanics_plane_stress` with `linear_elastic`
and the displacement form. The hyperelastic models and `formulation: mixed` are refused
(`PhysicsOption.not_adaptive`): they were not verified. A Poisson's ratio above 0.45 is
refused at the solve, except in plane stress. The estimate splits the error into local parts, and as the material
becomes incompressible that split misses more of it. On `corner`, plane strain:

| Poisson's ratio | Efficiency, P1 | Efficiency, P2 |
| --- | --- | --- |
| 0.3 | 0.87 to 0.92 | 0.86 to 0.91 |
| 0.45 | 0.84 to 0.92 | 0.74 to 0.81 |
| 0.49 | 0.83 to 1.05 | 0.51 to 0.57 |
| 0.499 | 0.34 to 1.22 | not measured |

In plane stress it is 0.86 to 0.91 at 0.499 too, since the thickness is free to change. The
other cases at 0.45 give 1.11 to 1.18 (`smooth`), 0.73 to 1.00 (`corner` in 3D) and 1.19 to
1.25 (`smooth` in 3D, two meshes).

**Measured** by `run_study.py`, as in the table above. `filled` is `corner` with a region
without the physics in the notch, and `cut` the same with an insulated notch. The elastic
cases are in `elastic_cases.py`: `corner` has its re-entrant sides free, where the
displacement goes with `r^0.544`; `smooth` has rollers, shear tractions and a body force;
`column` has two materials, one ten times stiffer; `tube` is axisymmetric.

| Case | Best rate, p/d | Rate, adaptive | Rate, uniform | Efficiency |
| --- | --- | --- | --- | --- |
| heat, filled, P1 | 0.50 | 0.51 | 0.33 | 0.79 to 1.00 |
| heat, filled, P2 | 1.00 | 1.06 | 0.34 | 0.75 to 0.96 |
| heat, cut, P1 | 0.50 | 0.51 | 0.33 | 0.80 to 1.00 |
| heat, cut, P2 | 1.00 | 1.05 | 0.34 | 0.76 to 0.97 |
| heat, filled, 3D, P1 | 0.33 | 0.32 | not measured | 0.78 to 0.84 |
| elastic, corner, P1 | 0.50 | 0.50 | 0.28 | 0.87 to 0.92 |
| elastic, corner, P2 | 1.00 | 0.94 | 0.29 | 0.86 to 0.91 |
| elastic, filled, P1 | 0.50 | 0.50 | 0.28 | 0.86 to 0.90 |
| elastic, smooth, P1 | 0.50 | 0.50 | 0.52 | 1.01 to 1.08 |
| elastic, smooth, P2 | 1.00 | 0.95 | 1.02 | 0.99 to 1.03 |
| elastic, column, P1 | 0.50 | 0.51 | 0.52 | 1.06 to 1.11 |
| elastic, tube, P1 | 0.50 | 0.51 | 0.52 | 1.04 to 1.13 |
| elastic, tube, P2 | 1.00 | 1.01 | 1.02 | 1.01 to 1.12 |
| elastic, smooth, 3D, P1 | 0.33 | 0.35 | 0.36 | 0.98 to 1.10 |
| elastic, corner, 3D, P1 | 0.33 | 0.26 | not measured | 0.81 to 0.88 |
| elastic, corner, 3D, P2 | 0.54 | 0.38 | not measured | 0.81 to 0.84 |

The 3D runs have three or four meshes, too few for a rate to be final. Cells of one shape
along an edge limit the rate to the exponent of its singularity, hence 0.54 for P2. The estimate may now
be above the true error, by up to 13 % at a Poisson's ratio of 0.3 and 25 % at 0.45, as well as below it.

## Note (2026-12-27): curved sides

Ticket `ADAPTIVE_MESH_EXTRAS`. The polygon of the first mesh was the largest error left: on a
ring, P2 stopped at 8 % of the solution however many cells were added, with an estimate 30
times smaller than the error.

**Decision.** A node that a refinement puts in the middle of the chord of a curved side is moved
to the closest point of that side. When the first mesh is made, each facet gets the curve (2D)
or surface (3D) of the Gmsh geometry it lies on, between regions too, and its children inherit
it. A node on the facets of two surfaces is on the edge they share, so the rim of a cylinder
stays round and its end flat. Gmsh keeps one geometry per process and closes it after meshing,
so process 0 builds the geometry again for the run; if it is not the same (the file changed),
the run stops. The rest is as before: same marking, same estimator, same keys.

- **No folded cells.** A move is not made if it would turn a cell inside out, take its SICN
  below 0.1 while lowering it, or be longer than half of the cell's longest edge. The node stays
  on the chord and is tried again after the next refinement. It happens where a tetrahedron has
  its four corners on the same surface, or in a wall thinner than the sagitta of its cells.
  Interior nodes never move.
- **Sizes.** Regions with curved sides change size, so the check that names were kept compares
  the mesh before and after each split, before the nodes move.
- **What is reported.** `engine.adaptive.curved_sides` has `nodes_moved`, `nodes_left` and
  `largest_gap_m`, the largest distance found between the last mesh and the curved sides.
  `geometry.interfaces` still gives the facets and areas of the first mesh.
- **What is not followed.** STL surfaces and mesh files, whose facets say nothing about the
  shape they stand for. Geometries with flat sides only give the same numbers as before, to the
  last digit.

**Measured** by `run_study.py` (`curved_cases.py`): heat conduction between two circles (`ring`),
the same with two materials that meet on a circle (`layers`), between cylinders with flat ends
(`pipe`) and between spheres (`shell`). "Chords" leaves the nodes where the split puts them.

| Case | Best rate, p/d | Rate, adaptive | Rate, uniform | Rate, chords | Efficiency | Efficiency on the last mesh, chords |
| --- | --- | --- | --- | --- | --- | --- |
| ring, P1 | 0.50 | 0.52 | 0.51 | 0.16 | 0.84 to 1.01 | 0.36 |
| ring, P2 | 1.00 | 1.11 | 0.77 | 0.01 | 0.47 to 0.79 | 0.03 |
| layers, P1 | 0.50 | 0.51 | 0.52 | 0.11 | 0.75 to 1.00 | 0.29 |
| layers, P2 | 1.00 | 1.06 | 0.79 | 0.01 | 0.61 to 0.72 | 0.03 |
| pipe, 3D, P1 | 0.33 | 0.37 | 0.38 | 0.18 | 0.77 to 0.87 | 0.60 |
| pipe, 3D, P2 | 0.67 | 0.68 | not measured | 0.09 | 0.59 to 0.67 | 0.32 |
| shell, 3D, P1 | 0.33 | 0.35 | 0.34 | 0.15 | 0.75 to 0.86 | 0.47 |
| shell, 3D, P2 | 0.67 | 0.60 | not measured | 0.08 | 0.52 to 0.62 | 0.25 |

The 3D runs have three or four meshes, too few for a rate to be final. In `shell`, P1, 12 nodes
of 731 stayed on the chord. The cells next to a coarse arc are flattened: the smallest SICN fell
to 0.10 (`shell`) and 0.14 (`ring`), against 0.60 on flat sides.

**The estimate still does not see the sliver** between a straight cell and the curve. Its share
of the error falls with `h^1.5`: faster than P1, slower than P2. Uniform P2 meshes therefore lose
half an order (0.77 instead of 1), and the P2 efficiency is lower than on flat sides, down to 0.47.
Curved cells remove it: see the note "curved cells" below.

**Alternatives left out.**

- **Meshing again with Gmsh from a map of sizes.** It follows the curves, coarsens too and keeps
  better cells. But each round would mesh and partition everything on one process, mesh files
  would need the present path anyway, and models with flat sides would change their results.
- **Curved (second-order) cells.** (Done since, by the note "curved cells".) dolfinx 0.11 does not
  refine them.
- **Exact moves by a formula per primitive.** No second geometry to build, but nothing for CAD.
- **Moving the interior nodes as well** (smoothing). It would leave fewer nodes behind and better
  cells. (Measured since, by the note "optimised meshes".)
- **Adding the sliver to the estimate.** It needs the flux of each physics on the boundary, which
  the weak form does not give.

## Note (2026-12-27): several physics

Ticket `ADAPTIVE_MESH_EXTRAS`. A stationary step may have several physics, in a chain (electric
currents, heat, deformation) or coupled both ways, segregated or monolithic.

**Decision.** After the coupled solution, each physics is estimated as if it were alone: its own
residual, with the coupling terms, and its own derivative, with the other fields held.

- **Marking.** The energies have different units, so the shares of each physics are divided by
  the squared energy norm of its own solution, then summed. A physics that has reached the
  target stays in the sum, because the ones that read it inherit its error.
- **Target.** Every physics has to reach it.
- **Manifest.** Only additions. With several physics each round has `physics`, with the unknowns,
  energy error and relative error of each; `estimated_relative_energy_error` is the largest and
  `unknowns` the sum; `estimated_energy_error` is left out, since the sum has no meaning. With
  one physics nothing changes, and the results are the same to the last digit.
- **Couplings.** A coupling takes it only after a check, like a physics
  (`CouplingInterface.adaptive_mesh`): `joule_heating` and `thermal_expansion`. `reactions` is
  refused.
- **Uniform fields.** A scalar field whose error is below 1e-12 of its value is uniform, and its
  error counts as zero. Before, round-off was divided by round-off and no mesh was enough. A
  displacement has no such scale, so a solid loaded only by round-off still runs to a limit.
- **Poisson's ratio.** One that follows a field has to be a table, so that the limit of 0.45 can
  be checked before the solve.

**The inherited error is not in the estimate.** The heat equation takes the computed potential as
exact, so its estimate cannot see that the Joule source is wrong. The true errors below include
it. With the same degree in both, the inherited part is small: with a potential computed much
better (P3) on the same uniform meshes, the error of the temperature falls by 4 % or less (P1)
and, on `corner` with P2, by 25 %; on `smooth` it does not change. With richer elements than
those of the field that is read, it is the larger part and does not go away with refinement:

| Case | Elements | Efficiency of the last physics |
| --- | --- | --- |
| V to T, smooth | P1, P2 | 0.58 to 0.71 |
| V to T, smooth | P1, P3 | 0.31 falling to 0.05 |
| V to T, corner | P1, P2 | 0.23 to 0.50 |
| V to T to u, smooth | P1, P1, P2 | 0.70 to 0.82 |

In these runs the field that is read has the larger relative error, so it is the one that
decides when to stop, and in the P1, P3 case the true relative error of the temperature was less
than a tenth of the estimated one of the potential. The run has a note when a physics reads a
field of lower degree.

**Measured** by `run_study.py` (`chain_cases.py`), as in the first table, with `marking` 0.5 and 1
for the uniform meshes. `joule` has the potential of `corner`, whose singularity the temperature
does not share; `expansion` is smooth, in plane strain; `parts` has the potential in four regions
and the temperature in three; `both ways` has `sigma = k/(L T)`, with `sigma` varying by 24 %
over the plate. `filled-decay` is `bioheat` with perfusion on part of the regions.

| Case | Field | Best rate, p/d | Rate, adaptive | Rate, uniform | Efficiency, adaptive |
| --- | --- | --- | --- | --- | --- |
| joule, P1 | V | 0.50 | 0.53 | 0.34 | 0.83 to 1.01 |
| | T | 0.50 | 0.51 | 0.51 | 0.72 to 0.85 |
| joule, P2 | V | 1.00 | 1.04 | 0.34 | 0.80 to 0.97 |
| | T | 1.00 | 1.05 | 0.67 | 0.83 to 0.94 |
| joule, parts, P1 | V | 0.50 | 0.50 | 0.51 | 0.96 to 1.04 |
| | T | 0.50 | 0.51 | 0.52 | 0.93 to 1.03 |
| expansion, P1 | V | 0.50 | 0.52 | 0.52 | 0.81 to 1.01 |
| | T | 0.50 | 0.52 | 0.52 | 0.77 to 0.98 |
| | u | 0.50 | 0.53 | 0.52 | 0.95 to 1.05 |
| expansion, P2 | V | 1.00 | 1.00 | 1.03 | 0.95 to 1.02 |
| | T | 1.00 | 0.99 | 1.02 | 0.87 to 0.99 |
| | u | 1.00 | 0.99 | 1.02 | 0.99 to 1.06 |
| both ways, P1 | V | 0.50 | 0.53 | 0.34 | 0.83 to 1.02 |
| | T | 0.50 | 0.52 | 0.52 | 0.71 to 0.85 |
| both ways, P2 | V | 1.00 | 1.04 | 0.34 | 0.80 to 0.97 |
| | T | 1.00 | 1.05 | 0.67 | 0.83 to 0.93 |
| bioheat, filled-decay, P1 | T | 0.50 | 0.51 | 0.51 | 0.65 to 0.88 |
| bioheat, filled-decay, P2 | T | 1.00 | 1.04 | 1.01 | 0.55 to 0.84 |

With `sigma` 1e7 times larger, `k` 100 times smaller and 1000 V instead of 1 V, the energies change
by 13 and 28 orders of magnitude, and the meshes and relative errors are the same.

**In 3D and axisymmetric models** the same code was measured in the same way, and nothing had to be
refused. `point` has the potential of a small electrode outside the body, `V = d/R`, in a cube or,
axisymmetric, in a cylinder with its axis; `edge` is `corner` extruded.

| Case | Field | Best rate, p/d | Rate, adaptive | Rate, uniform | Efficiency, adaptive |
| --- | --- | --- | --- | --- | --- |
| axisymmetric point, P1 | V | 0.50 | 0.51 | 0.51 | 0.86 to 0.99 |
| | T | 0.50 | 0.51 | 0.51 | 0.86 to 0.98 |
| | u | 0.50 | 0.52 | 0.51 | 0.77 to 1.04 |
| axisymmetric point, P2 | V | 1.00 | 1.00 | 1.01 | 0.76 to 1.01 |
| | T | 1.00 | 1.00 | 1.00 | 0.79 to 0.99 |
| | u | 1.00 | 1.02 | 0.98 | 0.89 to 1.01 |
| axisymmetric point, both ways, P1 | V | 0.50 | 0.52 | 0.51 | 0.86 to 0.99 |
| | T | 0.50 | 0.52 | 0.51 | 0.86 to 0.98 |
| 3D point, P1 | V | 0.33 | 0.36 | 0.38 | 0.61 to 0.87 |
| | T | 0.33 | 0.39 | 0.38 | 0.46 to 0.86 |
| | u | 0.33 | 0.36 | 0.38 | 0.77 to 0.92 |
| 3D point, P2 | V | 0.67 | 0.71 | 0.66 | 0.60 to 0.84 |
| | T | 0.67 | 0.74 | 0.64 | 0.51 to 0.81 |
| | u | 0.67 | 0.70 | 0.66 | 0.79 to 0.90 |
| 3D point, both ways, P1 | V | 0.33 | 0.35 | 0.38 | 0.63 to 0.85 |
| | T | 0.33 | 0.37 | 0.38 | 0.46 to 0.83 |
| joule, 3D edge, P1 | V | 0.33 | 0.32 | 0.29 | 0.70 to 0.79 |
| | T | 0.33 | 0.33 | 0.36 | 0.69 to 0.86 |
| joule, 3D edge, P2 | V | 0.67 | 0.64 | 0.29 | 0.64 to 0.75 |
| | T | 0.67 | 0.19 | 0.48 | 0.74 to 0.89 |

In 3D the same marked cells give different meshes on one and two processes (363 and 376 cells
after the first refinement of `point`), because dolfinx chooses between edges of equal length by
their number; the errors and efficiencies differ accordingly. The lowest efficiency is always that of the first mesh, two cells wide in `point`. The
meshes have at most 100000 cells and three to six rounds, too few for a rate to be final. In the
last case the temperature stalls because its relative error is already a third of that of the
potential, so the cells go to the edge, which only the potential needs; it is marked again when
it becomes the larger one.

**Close to a thermal runaway.** With each physics estimated on its own, nothing sees how much the
coupling amplifies the errors. `runaway` is a bar between two electrodes, with
`sigma = sigma0 exp(b (T - 300 K))`, whose temperature has no bound at a certain voltage.
"Fraction" is the squared voltage over that one. The errors are those of the temperature
gradient, relative to the exact one, with P1, uniform meshes of 0.1, 0.05 and 0.025 of the length
of the bar (half of that at 0.95), solved monolithically:

| Fraction | Largest rise, `b` = 0.01/K | True error | Estimated | Efficiency |
| --- | --- | --- | --- | --- |
| 0.5 | 69 K | 9.7 %, 4.8 %, 2.4 % | 9.8 %, 5.0 %, 2.5 % | 0.96, 0.98, 0.99 |
| 0.8 | 161 K | 21 %, 6.9 %, 3.2 % | 15 %, 7.5 %, 3.8 % | 0.65, 0.89, 0.96 |
| 0.9 | 230 K | 260 %, 25 %, 5.3 % | 15 %, 19 %, 7.1 % | 0.13, 0.41, 0.76 |
| 0.95 | 300 K | 460 %, 27 %, 4.6 % | none | 0.06, 0.29, 0.61 |

The efficiency compares energies; the estimated relative error also has another denominator, the
energy of the solution less what the growth of the source takes from it. At 0.95 that energy is
negative, there is no relative error, and the run goes on to a limit; its warning now says why.
At 0.9 the potential is estimated at 31 % on the first mesh, so a target of 35 % would stop there,
with a temperature wrong by more than its own size. The inherited error is of higher order, so refining brings the estimate back: with P2 at
0.9 the efficiency goes from 0.44 to 0.83 in one refinement. With `segregated`, the
loop did not converge at 0.7 and 0.9. In these runs `sigma` stops growing 30 K above the largest
exact temperature; without that Newton's method did not converge at 0.9 on a coarse mesh.

**Alternatives left out.**

- **One energy for the whole system** (the derivative of all the equations). It would see the
  inherited error, but the matrix is not symmetric, has no energy, and mixes units.
- **The largest share instead of the sum.** Similar, and a cell with a moderate error in every
  physics would be left behind.
- **One more linear solve for the inherited part.** The local problems do not see it, so it needs
  a global system per physics and round, and a rebuilt field as the better source. The note and
  equal degrees cover the case at no cost.
- **Refusing groups coupled both ways, or a coefficient that grows with the field.** Far from the
  instability the estimate is right, and nothing tells the two apart before the run.
- **A mesh or a target per physics.** More keys, and fields carried between meshes. It can come
  later without changing these.

## References

- J. Alberty, C. Carstensen, S. A. Funken, R. Klose, "Matlab implementation of the finite
  element method in elasticity", *Computing* 69 (2002) 239-263.
- M. Ainsworth, J. T. Oden, *A Posteriori Error Estimation in Finite Element Analysis*,
  Wiley, 2000.
- R. E. Bank, R. K. Smith, "A posteriori error estimates based on hierarchical bases",
  *SIAM J. Numer. Anal.* 30 (1993) 921-935.
- W. Dörfler, "A convergent adaptive algorithm for Poisson's equation", *SIAM J. Numer.
  Anal.* 33 (1996) 1106-1124.
- R. B. Kellogg, "On the Poisson equation with intersecting interfaces", *Applicable
  Analysis* 4 (1974) 101-129.
- A. Plaza, G. F. Carey, "Local refinement of simplicial grids based on the skeleton",
  *Appl. Numer. Math.* 32 (2000) 195-218.
- O. C. Zienkiewicz, J. Z. Zhu, "A simple error estimator and adaptive procedure for
  practical engineering analysis", *Int. J. Numer. Meth. Eng.* 24 (1987) 337-357.

## Note (2026-12-27): curved cells

Ticket `ADAPTIVE_MESH_EXTRAS`. `mesh.geometric_order: 2` was refused together with `adaptive`.

**Decision.** They are accepted together. The mesh that is refined stays straight. Each round is
solved on a copy with the same topology and tags, whose edges have a node in the middle, on the
curve or surface of the geometry when the edge is on a curved side. The estimator, the marking and
the refinement do not change, and without `geometric_order: 2` nothing does.

- **No folded cells.** The Jacobian determinant of such a cell is a polynomial, and its smallest
  Bernstein coefficient bounds it in the whole cell. Where the bound is under 0.1 of the straight
  cell, the middles of the curved edges go half of the way, a quarter, down to 1/16, or stay.
  `engine.adaptive.curved_sides.cells_held_back` counts these cells, and a note says so.
- **A note suggests the option** when the cells are straight, a side is curved and a physics has
  elements of degree 2 or more.
- **Still refused:** mesh files with second-order cells, which dolfinx cannot refine, and radiation
  between surfaces.

**Measured** by `run_study.py` (the cases `-followed`), P2, marking 0.5, to compare with the table of
the note "curved sides":

| Case | Best rate, p/d | Rate, adaptive | Rate, uniform | Efficiency | Efficiency, straight cells |
| --- | --- | --- | --- | --- | --- |
| ring | 1.00 | 1.02 | 1.00 | 0.97 to 1.05 | 0.47 to 0.79 |
| layers | 1.00 | 0.98 | 1.01 | 0.94 to 1.03 | 0.61 to 0.72 |
| pipe, 3D | 0.67 | 0.62 | not measured | 0.92 to 0.95 | 0.59 to 0.67 |
| shell, 3D | 0.67 | 0.56 | not measured | 0.77 to 0.93 | 0.52 to 0.62 |

The efficiencies are of both markings. The 3D runs have two or three meshes, too few for a rate to
be final. With about as many unknowns the true error was 2.4 (`ring`), 3.3 (`layers`), 3.7 (`pipe`)
and 2.6 (`shell`) times smaller. In `shell`, 25 cells of 8956 were held back on the last mesh, and
they are why its efficiency falls to 0.77: with those edges left straight it was 0.59. P1 gains
almost nothing. A tube under pressure in P2 (`solid_mechanics`) had an efficiency of 0.97 to
1.01, and Joule heating between circles 0.95 to 1.07, one way and both ways.

**Alternatives left out.** Estimating the sliver needs the flux of each physics on the boundary, and
would report the error without removing it. Curving the edges inside the body too would hold fewer
cells back, but needs a smoothing of the whole mesh.

## Note (2026-12-27): optimised meshes

Ticket `ADAPTIVE_MESH_EXTRAS`. Refinement only splits cells, and a flat tetrahedron leaves flatter
children: the smallest SICN fell to 0.10 in `shell`. `mesh.optimize` acted on the first mesh only.

**Decision.** With `mesh.optimize: true`, each refined 3D mesh goes through the Netgen optimiser of
Gmsh, after its new nodes are on the curved sides and before the cells are curved. dolfinx cannot
reconnect a mesh, so process 0 gathers it, optimises it and distributes it again with its tags.
Without the option nothing changes.

- **Fixed surfaces.** The outside, the facets between regions and every facet with a tag stay, node
  by node; the cells are optimised in the volumes that these facets separate. The size of each
  region, boundary and interface is compared before and after.
- **Only for the better.** A volume keeps its old cells if its worst cell would get worse or one of
  its fixed facets were missing. The mesh is left as it was if it would have more than `max_cells`.
- **One decision.** Process 0 decides and tells the others, and a failure of Gmsh there stops
  every process with its message.
- **Transient steps** (ADR 0071) need nothing else: each round marches the step from its start, so
  no field goes from one mesh to the next.
- **Manifest.** `engine.adaptive.optimized_meshes`: the refined meshes that changed.

**Measured** by `run_optimize.py`, marking 0.5, to the same estimated error, on one process. The last
true errors differ, so "for the same error" interpolates both runs at the larger of the two.

| Case | Unknowns, without and with | True error | Unknowns for the same error | Efficiency | SICN (min) | Time, s (optimising) |
| --- | --- | --- | --- | --- | --- | --- |
| shell, P1 | 38322, 20976 | 0.185, 0.175 | 38322, 17778 | 0.86, 0.99 | 0.10, 0.50 | 9.4, 19.5 (14.7) |
| shell, P2, curved cells | 40908, 19867 | 0.045, 0.028 | 40908, 10429 | 0.63, 0.98 | 0.11, 0.50 | 6.0, 4.9 (2.1) |
| pipe, P1 | 31121, 8012 | 0.060, 0.080 | 13585, 8012 | 0.88, 0.99 | 0.19, 0.20 | 6.7, 6.2 (4.4) |
| pipe, P2, curved cells | 31611, 13389 | 0.0061, 0.0089 | 17471, 13389 | 0.94, 0.95 | 0.28, 0.28 | 3.9, 2.1 (0.6) |
| edge, P1 | 9744, 7264 | 0.054, 0.049 | 9744, 5516 | 0.80, 0.92 | 0.22, 0.47 | 2.5, 7.8 (5.5) |
| edge, P2 | 5123, 7963 | 0.036, 0.024 | 5123, 3399 | 0.70, 0.76 | 0.31, 0.55 | 0.7, 2.2 (1.0) |
| edge, four regions, P1 | 6594, 4349 | 0.061, 0.060 | 6594, 4165 | 0.81, 0.87 | 0.25, 0.50 | 2.0, 5.6 (3.9) |
| elastic, corner, P1 | 12552, 11370 | 0.62, 0.57 | 12552, 8493 | 0.83, 0.93 | 0.22, 0.49 | 2.8, 5.5 (2.7) |

The same error takes 23 to 75 % fewer unknowns, and the estimate is closer to it. The time is
another matter: in P1 the optimiser took longer than the smaller systems saved, except in `pipe`. The
times are of a computer in use by others, good to compare only roughly. A larger or nonlinear
model, or P2, has more to gain; so does the memory of the solver, but process 0 must hold the mesh.

**Smoothing the interior nodes, left out.** A prototype on one process moved each interior node
towards the mean of its neighbours when that improved the worst cell around it. Over `N^(-p/d)`, the
error fell by 7 % (P1) and 6 % (P2, curved cells) on `ring`; on `shell` it changed by -2 % (P1) and
+0.3 % (P2, curved cells), or -4 % when only the cells under a SICN of 0.4 were smoothed. That is
little for the code it needs between processes, and it cannot reconnect the flat cells.
