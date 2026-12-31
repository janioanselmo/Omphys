# ADR 0084: `linear_solver: iterative` with a matrix that is not symmetric

- **Status:** Accepted (2026-12-31, by the author)
- **Date:** 2026-12-30
- **Ticket:** `ITERATIVE_NONSYMMETRIC`
- **Relates to:** ADR 0077 (iterative solver of a flow), ADR 0070 (partition), ADR 0040 (advection),
  ADR 0018 (coupled groups)

## Context

For a physics with one field `iterative` is conjugate gradients (CG) with algebraic multigrid (GAMG).
CG needs a symmetric matrix. These give one that is not:

- an advection in `omphys-heat` or `omphys-species`, with or without its stabilisation;
- a partition between two materials with a coefficient other than one;
- `convection`, `conservative_convection` or a diffusion tensor that is not symmetric in a `pde`, and
  most weak forms;
- Newton's method with a coefficient that depends on the unknown: a conductivity $k(T)$ adds
  $k'(T)\, \delta T\, \nabla T \cdot \nabla v$ to the Jacobian; a pressure that follows a surface;
- any of these with periodic sides, in time, or in a segregated group.

What it did, on a square with 1 900 to 7 600 unknowns, relative to the direct solver:

| Case | CG |
| --- | --- |
| Heat, advection, cell Péclet number 0.01 and 0.06 | right, 10⁻⁸ |
| Heat, advection, cell Péclet number from 0.13 to 125 | "did not converge" after 10 000 iterations |
| Partition, $K$ = 0.2 | "did not converge" |
| Partition, 13 values of $K$ from 10⁻³ to 10⁴ | up to 2·10⁻⁵ |
| $k(T)$, $D(c)$ growing up to 20 times | right: Newton's method checks its own residual |
| $D(c) \propto e^{10 c}$ | "Newton's method did not converge" |

No case was found where CG ended with a field that is plainly wrong. It computes the residual it stops
by in a way that does not depend on the symmetry, so what is lost is the convergence, and with luck
nothing.

## Decision

**The symmetry is measured**, on the assembled matrix, before the solves that use it (`krylov.py`):
with $D$ the size of its diagonal and a random $z$, $\max_i |D^{-1/2}(A - A^T)D^{-1/2} z|_i \le 10^{-10}$.
It costs two products with the matrix. No physics declares anything, and the core knows none.

**A symmetric matrix keeps CG**, with the same iterates and the same results.

**Any other** is solved by flexible GMRES, in the same `linear_solver: iterative`:

- on $D^{-1} A x = D^{-1} b$: the row of a prescribed value has the size one among others of 10⁻⁹ (a
  diffusivity in SI units), whose residual it would hide;
- preconditioned from the right by GAMG with the smoothers of the velocity in ADR 0077 (three
  iterations of GMRES with an incomplete factorisation in each process), with one more level of fill,
  ILU(1); if that gives up, by overlapping ILU(1) alone, from there on;
- in rounds: the first to the `relative_tolerance`, the next ones by 10⁻⁴ each, until one changes the
  solution by at most 10⁻⁶ of its largest value.

**A system that is given up** (300 iterations with each preconditioner, or a solution that does not settle in four)
stops the run, and the message says to use `linear_solver: direct`. The same advice now comes with CG,
which also gives up where the matrix is symmetric but not positive (a Helmholtz equation).

The manifest has a note with the number of systems solved so.

## Why the rounds

GMRES with the preconditioner of CG, the obvious change, is worse than the error it replaces: for a
partition with $K$ = 0.2 it reported success with a field **2.7 % wrong**. The two sides joined by the
partition have a field, $c_a = K c_b$, that the matrix almost annihilates and that multigrid, made for
constants, does not see: an error of that shape changes the residual by about 10⁻⁹ of its size. A
round that starts from the solution and reduces what is left finds it. The rounds cost about half as many
iterations more.

## Verification

Largest difference from the direct solver at 120 points, one process:

| Case | Iterations | Difference |
| --- | --- | --- |
| Heat, advection, cell Péclet number 1.25 (P1) | 3 | 1·10⁻¹⁵ |
| The same, 125 (P2) | 19 | 5·10⁻¹³ |
| The same, rotating velocity | 8 | 2·10⁻¹² |
| The same, in time | 5 per step | 3·10⁻¹⁴ |
| Species, advection, cell Péclet number 12 500 | 607, with both preconditioners | 3·10⁻¹¹ |
| Species, $D(c) \propto e^{10 c}$ | 9 per system | below 10⁻¹⁵ |
| Partition, 14 values of $K$ from 10⁻³ to 10⁴ | 13 to 16 | 2·10⁻¹² to 4·10⁻¹⁰ |
| `pde`, convection in both forms | 5, 4 | 2·10⁻¹³, 8·10⁻¹³ |
| `pde`, convection, periodic sides | 8 | 6·10⁻¹⁵ |
| `pde`, two equations, segregated | 6 | 1·10⁻¹² |
| Neo-Hookean solid, pressure that follows it | 13 per system | 2·10⁻¹⁴ |

On a mesh of 46 691 unknowns the rotating velocity took 11 iterations. Six symmetric cases (heat P1 and
P2, a species, a `pde`, a partition with $K$ = 1, periodic sides) gave the iterations and the
differences they had before.

In 3D, heat carried across a cube with 51 919 unknowns (cell Péclet number 1.2): 450 MB against 758 MB
with the direct solver, the whole run in 97 s against 76 s (a busy machine, an indication only), and
the temperature compared in the middle equal to ten digits.

Tests: `test_nonsymmetric_solver.py` (core), `test_species_iterative.py`, `test_pde_iterative.py`, with
one and two processes.

## Alternatives considered

- **Each physics declares** whether its form is symmetric. It would have to know the values too (a
  partition of one, a velocity of zero, a coefficient that reads its own field), a user's weak form
  cannot declare anything, and a wrong declaration is silent.
- **Comparing the form with its adjoint** in UFL: symbolic, but it does not see values, and equal forms
  written differently compare as different.
- **Refuse.** The direct solver solves these cases, but in 3D its memory runs out, which is why
  `iterative` exists.
- **GMRES always.** Symmetric cases would take more memory and time, and change.
- **Other preconditioners**, on the same matrices with the rows scaled: GAMG as for CG gave up at a cell
  Péclet number of 125 and at a partition; ILU(0) in the smoothers took 47 iterations instead of 15 at a
  partition with two processes, and gave up at a Péclet number of 20 without stabilisation; ILU(1) alone
  takes more iterations as the mesh is refined. BoomerAMG, tried without the scaling of the rows, broke
  down at 125 and at a partition.

## Consequences

- Advection, partition and equations of one's own can use the iterative solver.
- A cell Péclet number in the thousands may take hundreds of iterations, or give up, with the message, in
  finer meshes: 46 691 unknowns at 2 800 was only tried with the first preconditioner, which gave up.
- GMRES keeps two vectors for each iteration, up to 100.
- Not changed: the block system of a monolithic group without a flow, which takes GMRES with one
  multigrid over all the fields ([strategies](../how-to/choose-a-coupling-strategy.md)); its Newton's
  method checks the residual of every physics.

## Choices to confirm

1. **The same word** `iterative`, with GMRES chosen by the matrix. Suggested.
2. **Settled at 10⁻⁶** of the largest value, not a key of the model file. Suggested.
