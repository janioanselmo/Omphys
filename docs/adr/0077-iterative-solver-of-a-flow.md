# ADR 0077: `linear_solver: iterative` solves a flow by GMRES with a pressure convection-diffusion preconditioner

- **Status:** Accepted (2026-12-29, under the author's standing pre-approval; see "Choices to confirm")
- **Date:** 2026-12-29
- **Ticket:** `FLOW_ITERATIVE_SOLVER`
- **Relates to:** ADR 0033 (the flow module, section 6), ADR 0018 (groups and `fieldsplit`)

## Context

ADR 0033 solves the velocity and the pressure of a flow by a direct factorisation (MUMPS) and left
the iterative solver for later. In 3D the factors grow much faster than the mesh. Measured on
29/12/2026 with one process limited to 6 GB (developed flow in a square duct, table below), the
direct solver takes DIRECTSMALL and no longer fits at DIRECTFAIL unknowns: a mesh of 12 cells across
the duct. The matrix itself is a small part of that.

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

29/12/2026, dolfinx 0.11, PETSc 3.25, one machine shared with other work (times are indicative: the
same run varied by up to a factor of two), at most 6 GB of address space per process, P2-P1 on
tetrahedra. Time of the whole run without the compilation of the forms, and largest memory of the
process (sum of the processes).

MEASURETABLES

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
- For small meshes the direct solver stays faster and more robust: keep it below about THRESHOLD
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
