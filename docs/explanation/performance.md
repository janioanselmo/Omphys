# Performance

How long a run takes, where the time goes, and what Omphys adds to the same problem written
directly in FEniCSx. The study and its cases are described in
[ADR 0055](../adr/0055-performance-study.md); to repeat it, see
[Run the performance study](../how-to/run-the-performance-study.md).

**In short**, on a four-core notebook:

- A first-order run with 260 000 to 290 000 cells takes 14 to 29 s on one process, and most of
  that is usually Gmsh making the mesh. The exception is the 3D solid with a direct solver, about
  a minute. Second-order elements on the same meshes take 18 to 46 s.
- Above 50 000 unknowns, Omphys takes a median of 8 % more wall time than the plain FEniCSx
  script, and up to 34 % more in single cases. Small models take 0.1 to 0.3 s more. The peak memory
  is about 30 MiB higher.
- More MPI processes rarely shorten a whole run on this machine. The assembly and the linear
  solve gain at most 1.8 times with four processes, and only with the iterative solver.
- For one large stationary solve the iterative solver is faster than the direct one and needs less
  memory, most of all in 3D. With many time steps on the same matrix the direct one can win.

## What was measured

Five physics on a unit square and a unit cube: steady heat, electric currents, linear
elasticity, transient heat (10 steps) and Joule heating (two-way coupled). Each one with first and
second-order elements, a direct solver (MUMPS) and an iterative one (CG with algebraic multigrid),
on 1, 2 and 4 processes: 6048 runs, none failed.

- Every number is the **median of five runs**, each a new process. A sixth, first run fills the
  compilation cache and is left out: the first run of a new form takes a few seconds more.
- The plain FEniCSx script uses the same mesh, weak form and solver options. Both gave the same
  number of unknowns and the same field maximum (to 1e-6) in every pair. Joule heating has no
  plain counterpart.
- The times start after Python has loaded its libraries.
- 456 runs that shared the machine with other programs were set aside and repeated.

| | |
| --- | --- |
| Processor | Intel Core i7-8565U, 4 cores, 8 threads (notebook, with turbo) |
| Memory | 15.5 GiB visible to WSL2, of 31.8 GB |
| System | Windows 11, WSL2, on mains power, "best performance" mode |
| Versions | Omphys 1.2.0 (commit `2c0ee69a`), dolfinx 0.11.0, PETSc 3.25.6, Gmsh 4.15.2 |

**The times of a notebook vary.** Between the fastest and the slowest of the five runs there is
typically (median of all points) 28 % of the median time, and more than 55 % in one point out of ten.
Differences of a few per cent between two single cases mean nothing; the medians over many cases do.

## Where the time goes

![Share of the wall time by phase on the finest first-order meshes, direct solver, one process](images/performance-phases.png)

*Finest first-order meshes, direct solver, one process. The total time is at the end of each bar.*

Gmsh meshes on one process, and takes 67 to 90 % of these 2D runs. In 3D the direct solver
catches up: it takes two thirds of the time of the solid, which has three unknowns per node.

Second-order elements put four to eight times more unknowns on the same mesh, so the solver
weighs more. On the finest meshes, one process, iterative solver:

| Case, P2 | Unknowns | Wall time | Meshing | Linear solve |
| --- | --- | --- | --- | --- |
| Heat, 2D | 517 349 | 17.8 s | 75 % | 18 % |
| Solid, 2D | 1 034 698 | 26.9 s | 51 % | 39 % |
| Heat, 3D | 404 918 | 26.6 s | 45 % | 38 % |
| Transient heat, 3D, 10 steps | 404 918 | 46.1 s | 29 % | 55 % |

## What Omphys adds

![Ratio of the wall times of Omphys and plain FEniCSx against the unknowns](images/performance-overhead.png)

*One point per case (148), one process. Joule heating is not included.*

| Unknowns | Cases | Wall time ratio, median | Range | Extra time outside meshing, median |
| --- | --- | --- | --- | --- |
| Up to 10 000 | 46 | 1.39 | 1.06 to 1.97 | 0.15 s |
| 10 000 to 50 000 | 44 | 1.17 | 0.83 to 1.48 | 0.19 s |
| Above 50 000 | 58 | 1.08 | 0.90 to 1.34 | 0.38 s |

- The fixed part is reading and checking the model, and writing the manifest. The part that
  grows is work the plain script does not do, such as derived fields (the current density, the
  von Mises stress).
- **Ratios below 1 are noise, not a gain**, and part of the highest ones is noise too. Both tools call
  Gmsh in the same way, yet its time varies by a second or more between runs on the finest meshes.
- Peak memory is 21 to 86 MiB higher (median 31 MiB).

## Direct or iterative

Time of the linear solves and peak memory, Omphys, one process:

| Case | Unknowns | Direct | Iterative | Memory, direct | Memory, iterative |
| --- | --- | --- | --- | --- | --- |
| Heat, 2D, P1 | 129 672 | 1.19 s | 0.55 s | 591 MiB | 503 MiB |
| Solid, 2D, P1 | 259 344 | 2.67 s | 1.59 s | 992 MiB | 558 MiB |
| Heat, 2D, P2 | 517 349 | 7.86 s | 3.21 s | 1268 MiB | 885 MiB |
| Transient heat, 2D, P2, 10 steps | 517 349 | 10.49 s | 12.30 s | 1296 MiB | 901 MiB |
| Heat, 3D, P1 | 51 919 | 2.91 s | 0.52 s | 754 MiB | 428 MiB |
| Solid, 3D, P1 | 155 757 | 38.57 s | 5.81 s | 3446 MiB | 541 MiB |
| Joule heating, 3D, P1 | 103 838 | 10.81 s | 1.89 s | 1138 MiB | 492 MiB |

In the transient case the matrix does not change: the direct solver factorizes it once and reuses it
in the ten steps, while the iterative one starts again in each. In 2D with second-order elements that
is enough for the direct solver to win at every size measured.

These are well-behaved problems with uniform properties. With strong contrasts between
materials or badly shaped cells the iterative solver may need many more iterations; the direct
one does not depend on that.

## More processes

Speed-up of assembly and linear solve together, on the finest meshes, against one process (1.00 is
no gain):

| Solver | Cases | 2 processes | 4 processes |
| --- | --- | --- | --- |
| Direct | 15 | 0.81 to 1.26 | 0.70 to 1.04 |
| Iterative | 18 | 1.00 to 1.62 | 1.12 to 1.79 |

The whole run gets more than 5 % faster with four processes in only 4 of these 33 cases. The best is
the transient heat in 3D with second-order elements, from 46 to 34 s; the others gain nothing or
get slower, mainly because meshing does not run in parallel. The plain FEniCSx script behaves the
same way (1 of 27), so this is not a cost of Omphys. The likely reasons are the memory bandwidth,
shared by the four cores, and the turbo, which favours a single process; neither was measured
separately.

**Weak scaling** (steady heat, iterative, P1, about the same unknowns per process), time of
assembly and linear solve:

| | 1 process | 2 processes | 4 processes |
| --- | --- | --- | --- |
| 2D, about 32 500 unknowns each | 0.17 s | 0.25 s | 0.48 s |
| 3D, about 12 700 unknowns each | 0.18 s | 0.31 s | 0.57 s |

The iterations stay the same (11 in 2D, 12 to 13 in 3D), so the extra time is not the method's. A
machine with more memory channels may scale better; this study does not show it.

## What this does not say

- It is one machine, a notebook. Compare ratios, not seconds.
- The problems are linear (Joule heating apart) on simple shapes; contacts, radiation and large
  deformation cost more.
- The largest mesh has about 290 000 cells and the largest model about one million unknowns. In 3D
  with second-order elements, the direct solver, the solid and Joule heating stop at 37 000 cells.

## Data

`summary.csv` (every median, minimum and maximum), `machine.json` and the plots are in
[`benchmarks/performance/results/2026-12-24-i7-8565U`](https://github.com/janioanselmo/Omphys/tree/main/benchmarks/performance/results/2026-12-24-i7-8565U),
and those of the weak scaling in the folder with the ending `-weak`. The record of each run is not in the
repository; it is kept for the Zenodo deposit planned in ADR 0055.
