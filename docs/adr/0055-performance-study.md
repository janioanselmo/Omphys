# ADR 0055: A reproducible performance series, Omphys against plain FEniCSx, from scripts in `benchmarks/performance/`

- **Status:** Accepted (pre-approved, 2026-12-13)
- **Date:** 2026-12-13
- **Ticket:** `PERFORMANCE_STUDY` (RNF-07, reworded by the author on 2026-12-13)

## Context

RNF-07 asks for a reproducible performance series: wall time by phase (mesh, assembly,
solve, output) and peak memory against the number of unknowns, in 2D and 3D, P1 and P2,
up to a few hundred thousand cells, with 1, 2 and 4 MPI processes; what Omphys costs on
top of plain FEniCSx for the same problem; direct against iterative solvers where the
model allows. It was never measured. The numbers are for the documentation and for a
software paper, so they must be reproducible by anyone from the repository.

What exists: the run manifest records the total `elapsed_s` and the engine's `solve_s`
and `unknowns`, not the phases; PETSc can print `-log_view`; `omphys bench` (ADR 0047)
checks that a module's benchmarks are right, not how fast they run.

## Decision

### 1. Cases

Five physics on the unit square (2D) or cube (3D), meshed by Gmsh (`mesh.max_size = h`,
the path every model takes): steady heat (temperature on one side, convection on the
opposite one), electric currents (potential and ground), linear elasticity (fixed side,
traction on the opposite one; plane stress in 2D), Joule heating (electric currents and
heat with a conductivity tabulated in temperature, a two-way coupled group solved to a
fixed point) and transient heat (backward Euler, 10 steps). Each in P1 and P2, with the
direct (LU, MUMPS) and the iterative (CG + GAMG) linear solver. A case is a key
`<physics>-<dim>d-p<degree>-h<size>-<solver>`; `cases.py` writes its model file, and the
constants are shared with the plain script.

The series are named in `benchmarks/performance/series.yaml`: `pilot` (the scripts'
check), `weak` (weak scaling, added on 2026-12-24: steady heat, P1, CG + GAMG, one 2D and one
3D case, about 32 500 and 12 700 unknowns per process with 1, 2 and 4 processes) and `final` (2D down to h = 0.003, about 260 000 triangles; 3D P1 down to
h = 0.025, about 350 000 tetrahedra; 3D P2 direct up to the size that fits the memory),
each with 1, 2 and 4 processes.

### 2. The plain FEniCSx equivalent

`run_fenicsx.py` is the script a FEniCSx user would write for the same case: the same
Gmsh geometry and options, the same partition (SCOTCH, one thread per process, ghosts across
shared facets), the same weak form, the same PETSc options, one XDMF file of
the field (P2 interpolated to the mesh nodes, as Omphys does). With the iterative solver,
elasticity gives GAMG the same rigid-body near-null space (question 3). Transient heat assembles
and factorizes the matrix once and the right-hand side at every step, the usual way.
The Joule case has no plain equivalent (writing the fixed-point loop by hand would be
measuring a second implementation of Omphys's coupling, not FEniCSx). Each pair is
checked to solve the same problem: same unknowns, same field maximum (relative
1e-6) and, with the iterative solver, the same iterations (at most one more or less per
linear solve), or the series says so and fails.

### 3. Metrics and how they are measured

Both runs go through the same profiler (`profiling.py`), so they are measured the same way:

- **phases**: `setup` (Omphys: reading, validating, units), `mesh` (Gmsh and
  distribution), `forms` (form compilation, JIT included), `assembly` (matrices and
  vectors), `solve` (the PETSc `PCSetUp` and
  `KSPSolve` events, the former since 2026-12-24 because PETSc factorizes, or sets multigrid up,
  before `KSPSolve` starts: every linear solve, Newton's included,
  the direct factorization inside it), `output` (XDMF/VTX/VTK writes), `postprocess`
  (Omphys's derived fields) and `other` (what remains: function spaces, boundary
  conditions, boundary and region quantities, probes, manifest). Phases a script marks
  are timed by a `with` block; the library ones by wrapping the dolfinx (and, for the
  Omphys run, Omphys) functions that do them, with exclusive times (nested timed calls
  and linear solves taken out), so that the phases add up to the wall time. Times are
  rank 0's after a barrier.
- **peak memory**: the high-water mark of the resident set of each process
  (`ru_maxrss`), the maximum and the sum over the processes;
- **unknowns** (global), cells, vertices, time steps, linear solves and their iterations
  (those called from Python; the projections of Omphys's derived fields and the solves inside
  PETSc's Newton method are not counted);
- **wall time of the process** (`process_s`, with the Python start-up and the imports),
  measured by the driver;
- optionally PETSc's `-log_view` per run (`--log-view`), for a deeper look; it is kept
  next to the records, not parsed.

The manifest's `elapsed_s` is not used: it starts after the validation and has no
phases. `omphys bench` stays the correctness check; the performance series does not
replace it.

### 4. Repetitions and dispersion

Each run is a fresh `mpirun` (no state carried from one to the next), under a time
limit. The first repetition of each tool, case and process count is a warm-up (fills the
JIT cache) and is left out; the others (5 in `final`) give the median, the minimum and
the maximum of every time, and the median peak memory. The tools alternate inside each
repetition, so that a slow drift of the machine touches both. The one-minute load
average before each run is recorded, to spot a run disturbed by another program.
`OMP_NUM_THREADS=1` (and the BLAS ones): one process, one core, as the engine already
does inside its solves.

### 5. Machine

The final series runs on the author's PC (decision of the author, 2026-12-13): Intel Core
i7-8565U (4 cores, 8 threads, a notebook with turbo), 31.8 GB of RAM, WSL2 with 8 CPUs
and 15 GB visible, with nothing else running, on mains power and the high-performance
plan. `run_series.py` writes `machine.json`: CPU, logical CPUs, memory, WSL or not, the
Linux CPU governor, the Windows power plan, power mode (Windows 11 sets it apart from the
plan) and battery state when it can read them, `mpirun`, the versions of dolfinx, basix, UFL, FFCx, PETSc, mpi4py, Gmsh, NumPy and
Omphys, the SHA-256 of `conda-lock.yml` and the git commit (and whether the tree was
dirty). A notebook's turbo makes the single-process times optimistic against 4
processes; the report says so rather than hiding it.

### 6. Results and publication

- A series writes `records/` (one JSON per run), `series.csv` (one row per run),
  `summary.csv` (medians and ratios) and `machine.json`; `plot_series.py` draws the
  phases, the overhead ratio, the memory, the strong scaling and direct against
  iterative from `summary.csv`.
- The results of the final series go to `benchmarks/performance/results/<date>-<machine>/`
  in git (the summary, the machine and the plots; the raw records go to Zenodo, question 4), and a documentation page shows the
  plots and the machine with the median and the range.
- **Public numbers compare Omphys with plain FEniCSx only.** A commercial reference code
  may be timed internally (results in `.claude/local/`), never published (rule 9 of
  `CLAUDE.md`).
- The pilot on the shared WSL only checks the scripts: its numbers are not results and
  go nowhere.

## Alternatives considered

- **Phase times inside Omphys (written to the manifest).** The useful long-term answer,
  but it changes the manifest's format and the engine, which other work is changing now,
  and it would not time the plain script. Left as an open question.
- **PETSc `-log_view` stages only.** It times PETSc's work well, but the element loops of
  dolfinx's assembly, the JIT and the output are not PETSc events, so the phases asked
  for would be missing.
- **`dolfinx.common.list_timings`.** dolfinx times some internal steps (topology,
  sparsity) but not the assembly calls nor the output, and not the same way in each
  version.
- **Structured meshes (`create_box`) for the plain script.** Faster to mesh, but then the
  mesh phase and the mesh itself would differ from Omphys's: the comparison is with the
  same Gmsh path.
- **A cluster node or a cloud runner.** Possible later (same scripts); the author chose
  his PC for the first series.

## Consequences

- Anyone can rerun the series (`docs/how-to/run-the-performance-study.md`) and compare
  with the published one, with the machine and versions side by side.
- The wrapping depends on the names of a few dolfinx and Omphys functions; a name that
  disappears is listed under `skipped_wrappers` in each record (its time then falls into
  `other`), so a silent change shows.
- The overhead of Omphys includes work plain FEniCSx does not do (validation, units,
  derived fields such as the von Mises stress, the lossless VTX file of a P2 field,
  boundary quantities, the manifest); the phases show where it goes.

## Open questions

1. Should the engine record its own phase times in the manifest (ADR on the manifest),
   so that every run, not only the series, reports them?
   **Answered (author, 2026-12-24): yes**, in a small change of its own.
2. Weak scaling (unknowns per process fixed) is not in the series: add it to `final`, or
   leave it for a cluster run?
   **Answered (author, 2026-12-24): a small series of its own**, `weak`. It uses the iterative
   solver only: the work of a direct one grows faster than the unknowns, so its time cannot stay
   constant. Gmsh meshes on one process, so the plot shows the assembly and the linear solves,
   not the wall time.
3. Should the elasticity iterative solver get the rigid-body near-null space for GAMG
   (the plain script uses the same options as Omphys, so both miss it today)?
   **Answered (2026-12-23): yes.** A formulation may give its near-null space, and solid mechanics
   gives the translations and rotations; it is attached in stationary and transient steps, linear and
   with Newton's method, and to the members of a coupled group (ticket
   `GAMG_NEAR_NULLSPACE`). Only runs with `linear_solver: iterative` change, in iterations and
   not in results. The plain script attaches the same modes since 2026-12-24: the two then take
   the same iterations. No case of the series couples the solid to another physics (Joule
   heating has no solid, nor a plain equivalent).
4. Should the results of the final series live in git (a few hundred kB) or only in the
   Zenodo record of the paper, with the documentation page linking there?
   **Answered (author, 2026-12-24):** the summary in git (`summary.csv`, `machine.json`, plots),
   the raw records (`records/`, `series.csv`) in the Zenodo record.
