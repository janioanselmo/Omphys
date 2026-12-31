# ADR 0078: The interface checks the mesh by running the model again on a finer one

- **Status:** Accepted (2026-12-30, by the author)
- **Date:** 2026-12-29
- **Ticket:** `GUI_MESH_CHECK`
- **Relates to:** ADR 0075 (mesh levels), ADR 0036 (interface), ADR 0062 (adaptive mesh)

## Context

A level of the mesh is a starting point, not a promise of accuracy (ADR 0075), and the guide told the
user to run again with a finer mesh and compare. Few do it: the model has to be changed, the first
results are written over, and the numbers compared by hand. The author asked for a button that does
it and says, in plain words, how much each number that matters changed.

The danger is false comfort. Two meshes that agree do not show that a result is right.

## Decision

A button, *Check mesh...*, in the results of a run. The interface writes a copy of the model with a finer mesh, runs it with the
engine as any other model, and compares the two manifests. Neither the engine nor the model file changes.

**The model** is the one the manifest keeps (`model.content`, with its parameters resolved), so an edit
made after the run does not matter. The copy is beside the user's file, where its relative paths are
valid, and is removed once the mesh is made.

**The second mesh:**

| How the mesh is given | The second one |
| --- | --- |
| a level | the next level, and the zones refined by hand by the same factor |
| `very_fine` | `fine`, one below: there is none above, and a coarser mesh shows the same dependence |
| sizes | all divided by 2, or by 1.6 in 3D (4 times the cells, not 8) |
| nothing | the level `normal` |
| `adaptive` | half the target error |
| ready from a file | none: the interface says what to do |

**Proof that it is finer.** The cells of the two meshes are counted: the size must have changed by at least
1.2 times. If not, the run stops before solving, and the check says that it says nothing.

**What is compared:** the ends of each field, probes, boundary and region quantities, and frequencies.
A change is a part of the value itself, except that:

- a temperature is measured against the range of temperatures of the model, not from 0 K;
- each end of a field is measured against the one farther from zero (the smallest stress of a bracket went from 1.2 to 0.09 MPa,
  93 % of itself and 1.4 % of the largest);
- under 1 % of the largest of its kind, a value is *almost zero* and is measured against that largest.

**What it means:** up to 1 % the numbers *hardly changed*, up to 5 % they *changed*, above it they *still depend on
the mesh*. With elements of the first order and half the size, the error left on the finer mesh is as
large as the change; 1 % is below what the data of materials are usually known to.

**Peaks.** An extreme value that grows by more than 5 % comes with a note on sharp corners. One comparison
cannot tell a peak that converges slowly from one that has no limit; two can. The second folder keeps the changes, and a
check that starts from it says that a peak *does not settle* if it grew by at least 0.7 of the time before.

**The words** never say that a result is right. The best answer is that the mesh is *probably not the main source of error*,
and every answer ends with what was not checked; for a transient, also the time step.

## Measured

Engine in WSL, one process, 2026-12-29:

| Case | Cells | Largest change | Says |
| --- | --- | --- | --- |
| wall with heat, degree 1, mean known | 10 → 20 → 40 | 0.75 %, then 0.19 % | hardly changed; falls 4 times, the second order |
| re-entrant corner, gradient at the tip | about × 4, twice | some 26 % each time ($2^{1/3}$) | grew; then *does not settle* |
| heated plate | 1208 → 4638 | 0.006 % | hardly changed |
| hollow sphere, from *coarse* | 473 → 2482 → 11 601 | 3.6 %, then 1.5 % | changed |
| plate with a hole | 2000 → 7759 | 0.6 % at the hole | hardly changed at the probes |
| cantilever, stress at the support | 834 → 3202 → 11 952 → 47 578 | 9.7 %, 14.6 %, 16.7 % | grew; then *does not settle* (displacement: 0.01 % or less) |
| modes of a cantilever | 834 → 4011 | 0.13 % | hardly changed |
| circuit board, degree 1, from *normal* | 46 458 → 146 949 | 3.2 % at one probe, 0.07 % in the rest | changed |

The last case is the limit of the method. ADR 0075 measured an error of 8.5 % there with degree 1 on all levels: the plate has one
cell across its thickness, and the levels do not change that. The change of the mesh is smaller than the error.

## Alternatives considered

- **An error estimate from one run.** It exists for some physics (ADR 0062) and gives the energy error, not that of
  the number the user reads.
- **Three meshes and Richardson extrapolation.** It gives an estimate of the error with its order, but costs a mesh 16 times larger
  (2D), and the order is not regular on free meshes. *Check again, finer* gives the third mesh to who wants it.
- **Half the size in 3D.** Eight times the cells and some sixteen times the memory of the direct solver.
- **Raising the degree instead.** It would show the case of the circuit board, but not every physics has a higher degree, and
  the word *mesh* would no longer say what is done. It is worth a later look.
- **A command of the engine** (`omphys check-mesh`). Useful, and possible later with the same rules. The interface needs the
  numbers, the words and the estimate before the run, which are its own.

## Consequences

- The user sees the dependence on the mesh with two clicks, at the cost of a run on some 4 times the cells.
- The results folder may have a second folder, `<model>_finer_mesh` (and `_2`, `_3` after *Check again, finer*). Only folders with the mark of this check are ever removed.
- The time and the memory shown are estimates from the first run; the memory is on the high side on purpose
  (0.3 to 0.9 GB said, 0.23 to 0.83 GB used in the cases above).
- Results of versions that did not keep the model cannot be checked until the model runs again.
