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
(`engine.adaptive`), and its `mesh` is the last one. The files are those of the last round.

### Refused

With a message, when the model is validated where possible: a physics whose estimate has not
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

- A curved boundary stays the polygon of the first mesh: refinement adds nodes on its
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
- Later, one PR each: vector fields, several physics, physics on part of the regions, and
  transient steps, which need the fields to be carried from mesh to mesh.

## References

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
