# ADR 0077: `linear_solver: iterative` solves a flow by GMRES with a pressure convection-diffusion preconditioner

- **Status:** Accepted (2026-12-29, under the author's standing pre-approval; see "Choices to confirm")
- **Date:** 2026-12-29
- **Ticket:** `FLOW_ITERATIVE_SOLVER`
- **Relates to:** ADR 0033 (the flow module, section 6), ADR 0018 (groups and `fieldsplit`)

## Context

ADR 0033 solves the velocity and the pressure of a flow by a direct factorisation (MUMPS) and left
the iterative solver for later. In 3D the factors grow much faster than the mesh. Measured on
29/12/2026 with one process limited to 6 GB of address space (developed flow in a square duct, table
below), the direct solver takes 0.8 GB for 39 020 unknowns and 1.5 GB for 71 300, and no longer runs
at 118 660: a mesh of 12 cells across the duct.

The matrix is a saddle point, so the iterative solver of the other physics (conjugate gradients with
algebraic multigrid) does not apply. The literature agrees on the frame, a Krylov method
preconditioned by the blocks of velocity and pressure, and offers several approximations of the
Schur complement $S = -D F^{-1} G$ between them.

## Decision

**In the model file**, the word the other physics use: `solver: {linear_solver: iterative}`. There is
nothing else to choose. `direct` stays the default, and nothing changes for who does not ask.

**The method** (`core/.../fenicsx/saddle.py`): flexible GMRES, preconditioned from the right by the
upper block triangle.

- *Schur complement:* pressure convection-diffusion (PCD; Kay, Loghin and Wathen 2002) with the term
  of the time step of Cahouet and Chabard (1988). In Stokes flow it is the mass matrix of the
  pressure over the viscosity. The formulation of the flow gives its forms
  (`FieldForms.schur`), so the core knows no physics.
- *Pressure at an outlet:* the Laplacian of the preconditioner holds it at zero by a penalty and not
  in its unknowns. With the unknowns fixed, the short time steps did not converge at all: nothing
  corrected the continuity equation of those nodes. The number of iterations does not depend on the
  penalty between 1 and 30 times $1/h$ by more than a few.
- *Velocity block:* one cycle of smoothed-aggregation multigrid (GAMG), smoothed by GMRES with an
  incomplete factorisation.
- *Newton's method:* each linear system to 10⁻³, and the test of convergence on the residual of the
  whole equations, so the final accuracy is the study's `relative_tolerance`.

**Never a wrong answer in silence.** Momentum and continuity have different units; the continuity
rows are scaled so that the tolerance holds for both. The residual is computed again from the matrix
at the end. A system that does not reach its tolerance in 300 iterations stops the run, with what to
do. It does not go over to the direct solver by itself: on a mesh for which someone chose the
iterative solver, that would fill the memory of the machine.

**Refused by the validation**, with the way out: periodic sides, and other physics in the same step
that read the flow or that it reads.

**No continuation.** With the direct solver, Newton's method that fails from the Stokes flow goes on in
pseudo-time (ADR 0033). The terms that adds to the pressure are not in the preconditioner, so the
iterative solver goes without, and says to march with a transient step instead.

## Measurements

29/12/2026, dolfinx 0.11, P2-P1 on tetrahedra, at most 6 GB of address space per process. Time of
the whole run without the compilation of the forms, and largest memory of the processes together.
**The machine was shared with other work: the same run varied by a factor of three, so the times are
an indication only.** The memory and the iterations do not depend on that.

Developed Stokes flow in a square duct, 3 sides long, between two pressures. One linear system, to
10⁻⁸. The flow is 0.035143 m³/s on the finest mesh, 0.035144 exactly.

| Cells across | Unknowns | Direct | Iterative | Iterations |
| --- | --- | --- | --- | --- |
| 4 | 6 680 | 0.4 s, 0.28 GB | 1.0 s, 0.24 GB | 39 |
| 6 | 18 015 | 2.1 s, 0.45 GB | 3.9 s, 0.29 GB | 42 |
| 8 | 39 020 | 5.7 s, 0.83 GB | 6.6 s, 0.39 GB | 44 |
| 10 | 71 300 | 15 s, 1.54 GB | 13 s, 0.55 GB | 45 |
| 13 | 146 349 | does not fit | 34 s, 0.92 GB | 49 |
| 16 | 264 668 | does not fit | 63 s, 1.50 GB | 53 |
| 20 | about 500 000 | does not fit | does not fit | |

Closed cavity with a moving lid, Re 100, to 10⁻⁸ in 4 iterations of Newton's method (5 linear
systems with the Stokes flow it starts from).

| Cells per side | Unknowns | Direct | Iterative | Iterations per system |
| --- | --- | --- | --- | --- |
| 6 | 6 939 | 2.5 s, 0.29 GB | 5.6 s, 0.25 GB | 32 |
| 8 | 14 824 | 7.5 s, 0.41 GB | 14 s, 0.28 GB | 33 |
| 12 | 41 430 | 32 s, 0.97 GB | 32 s, 0.42 GB | 35 |
| 14 | 63 414 | 69 s, 1.56 GB | 56 s, 0.53 GB | 35 |
| 16 | 92 201 | does not fit | 164 s, 0.68 GB | 37 |
| 20 | 172 272 | does not fit | 400 s, 1.09 GB | 38 |
| 24 | 292 015 | does not fit | 352 s, 1.71 GB | 40 |

Channel with a uniform inlet, Re 100 on its side, 4 iterations of Newton's method.

| Cells across | Unknowns | Direct | Iterative | Iterations per system |
| --- | --- | --- | --- | --- |
| 6 | 18 015 | 10 s, 0.45 GB | 13 s, 0.30 GB | 23 |
| 8 | 39 020 | 28 s, 0.83 GB | 14 s, 0.39 GB | 23 |
| 12 | 118 660 | does not fit | 54 s, 0.78 GB | 22 |
| 16 | 264 668 | does not fit | 166 s, 1.51 GB | 25 |

**Reynolds number** (steady flow; average iterations per linear system, and the most):

| Re | Channel | Cavity, 16 cells |
| --- | --- | --- |
| 10 | 12 cells: 26 (46) | 26 (38) |
| 100 | 12 cells: 22 (46) | 37 (41) |
| 200 | not run | 46 (52) |
| 400 | 16 cells: 27 (49) | 128 (178) |
| 1000 | 12 cells: gave up | not run |

**Two processes** take the iterations of one, within two: duct, 13 cells, 50 (49 in one); cavity at
Re 100, 16 cells, 38 (37); channel at Re 100, 12 cells, 24 (22). The memory of the two together was
1.4, 1.7 and 2.0 GB, against 0.9, 0.7 and 0.8 GB. The gain in time was not measured: the machine was
too busy.

**Transient** (BDF2, five steps of 0.1 s from rest, side 1 m, 1 m/s):

| Flow | Unknowns | Direct | Iterative | Iterations per system |
| --- | --- | --- | --- | --- |
| Channel, Re 400, 8 cells across | 39 020 | 290 s, 0.83 GB | 254 s, 0.40 GB | 13 (25) |

The flow through the outlet and the force on the walls agree to 2·10⁻⁸ and 4·10⁻⁸. These two runs
were made while the machine was busiest. Larger meshes and Re 1000 in time were not measured.

## Alternatives considered

- **Mass matrix of the pressure only** (no convection-diffusion): the simplest, and enough for
  Stokes flow. In a channel at Re 100 with 8 cells across it took 71 and 93 iterations on two
  Newton steps, against 12 and 11 with PCD on a finer mesh (12 cells). In the closed cavity at Re 100
  it was as good (22 against 26 to 30).
- **Least-squares commutator** (LSC, built in PETSc): needs no forms of the pressure, but two solves
  with a Laplacian for each application, and its iterations grow with the mesh unless its boundary
  rows are corrected. Not tried here.
- **Augmented Lagrangian** (Benzi and Olshanskii 2006; Farrell, Mitchell and Wechsung 2019): robust
  to high Reynolds numbers, but its velocity block needs a geometric multigrid made for it, on
  nested meshes. Too much for laminar flow on any mesh.
- **PETSc's `PCFIELDSPLIT`**, which the monolithic groups use: it has the same block triangle. The
  preconditioner of its Schur complement would still have to be this code, and the scaling of the
  rows, the check at the end and the messages would stay outside it.
- **Other solvers of the velocity block**, measured: BoomerAMG with its default smoother is two to
  three times faster than GAMG in Stokes flow, and does not converge from Re 100 in a channel;
  polynomial smoothing of second-order elements down to first-order ones fails likewise; GMRES with an
  incomplete factorisation alone is as robust, and three to four times slower at 92 000 unknowns.
  An exact velocity block takes as many iterations at Re 400 in the cavity: there the limit is the
  approximation of the Schur complement.

## Consequences

- 3D flows several times larger fit the same computer.
- For small meshes the direct solver stays faster and more robust: keep it below about 40 000
  unknowns, and always in 2D.
- Not done: monolithic groups with a flow, where the velocity and the pressure of the flow would be
  blocks beside the temperature; it needs a preconditioner with the coupling between them, and the
  convergence test and the continuation of that group. A group where another physics reads the
  pressure has besides a matrix that is no saddle point. Segregated groups need less: a solver in
  each member. Periodic sides need the reduced matrices of the pressure.

## Choices to confirm

1. **The word** `iterative`, the same as in the other physics, and not a named preset
   (`solver: {preset: stokes_schur}`, ADR 0033 section 6). Taken: one word, nothing to learn.
2. **Stop, and never change to the direct solver alone.** Taken, for the reason above.
3. **No automatic choice of the solver by the size of the mesh.** Taken: `direct` is the default
   everywhere. An advice when a 3D flow is large could be added to `omphys validate` later.

## References

- D. Kay, D. Loghin, A. Wathen, "A preconditioner for the steady-state Navier-Stokes equations",
  *SIAM J. Sci. Comput.* 24, 237-256, 2002. <https://doi.org/10.1137/S106482759935808X>
- J. Cahouet, J.-P. Chabard, "Some fast 3D finite element solvers for the generalized Stokes
  problem", *Int. J. Numer. Meth. Fluids* 8, 869-895, 1988. <https://doi.org/10.1002/fld.1650080802>
- H. Elman, D. Silvester, A. Wathen, *Finite Elements and Fast Iterative Solvers*, 2nd ed., Oxford
  University Press, 2014, chapters 4 and 9.
- M. Benzi, M. A. Olshanskii, "An augmented Lagrangian-based approach to the Oseen problem", *SIAM
  J. Sci. Comput.* 28, 2095-2113, 2006. <https://doi.org/10.1137/050646421>
- P. E. Farrell, L. Mitchell, F. Wechsung, "An augmented Lagrangian preconditioner for the 3D
  stationary incompressible Navier-Stokes equations at high Reynolds number", *SIAM J. Sci. Comput.*
  41, A3073-A3096, 2019. <https://doi.org/10.1137/18M1219370>
- FENaPack, [mathematical background](https://fenapack.readthedocs.io/en/latest/math.html) of the
  convection-diffusion preconditioner and its boundary conditions; PETSc,
  [PCFIELDSPLIT](https://petsc.org/release/manualpages/PC/PCFIELDSPLIT/) and
  [PCLSC](https://petsc.org/release/manualpages/PC/PCLSC/). Read on 29/12/2026.

## Addendum (2026-12-30): the advice in a large 3D flow is a note of the run

Choice 3 left open an advice when a 3D flow is large. It is given by the run, not by
`omphys validate`: the validation makes no mesh, and what it has does not give the size of one. The
shape of the geometry is known only to the adapter that builds it (the domain has names of regions,
ADR 0009), most models combine shapes or read a CAD file, and refinements, curved edges, levels and
adaptive meshes change the cells. An estimate would hold for a single box with one cell size and be
silent, or wrong, for the others.

The run counts the unknowns once the spaces exist. From 40 000 in 3D with `direct`, if the same step
is accepted with `iterative`, a note gives the number and the way. In the tables above the direct
solver takes 0.8 to 1.0 GB there, about twice the iterative one. The defaults do not change.
