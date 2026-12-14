# Run the performance study

The performance series (ADR 0055) times each phase of a run (setup, mesh, forms,
assembly, solve, output, post-processing) and its peak memory against the unknowns, for
Omphys and for the same problem written in plain FEniCSx. The scripts are in
`benchmarks/performance/`.

## Before the final series

The numbers depend on the machine more than on anything else, so:

- nothing else running (no other simulation, no agent, no build, no browser playing
  video); the driver records the load average before each run;
- a notebook on mains power, with the high-performance power plan (Windows: *Settings →
  System → Power*; `powercfg /getactivescheme` should name it);
- the FEM environment created from the lock (`bash scripts/setup-wsl.sh` on WSL), with
  the checkout at a clean commit (the driver records the commit and whether the tree was
  dirty);
- on WSL, check the CPUs and memory it sees (`nproc`, `free -g`); the series uses at most
  4 processes;
- on WSL, run from a clone in the Linux file system (`~/Omphys`), not from `/mnt/c` or
  `/mnt/f`: Python imports across the Windows file system take several seconds per run
  (they show in `process_s`, not in the phases). The FEM environment must then have that
  clone installed (`pip install -e` of `core` and the modules, or `PYTHONPATH` pointing
  to their `src` folders).

## Check the scripts first

A short series, with small meshes, checks that everything runs and that Omphys and the
plain script solve the same problem (same unknowns, same field maximum):

```bash
cd benchmarks/performance
python run_series.py --series pilot --out results/pilot --max-processes 2
```

Run it inside the FEM environment (on WSL:
`~/.local/bin/micromamba run -n omphys python run_series.py ...`). It ends with
`N runs, 0 failed` and no `DIFFERENT PROBLEM` line. Its numbers are not results.

## Run the final series

```bash
python run_series.py --series final --out results/2026-12-XX-i7-8565U --dry-run   # lists the runs
python run_series.py --series final --out results/2026-12-XX-i7-8565U
python plot_series.py results/2026-12-XX-i7-8565U
```

- Each run is a fresh `mpirun -n {1,2,4}` with a time limit (`timeout_s` in
  `series.yaml`); a run that fails or passes the limit is recorded as failed and the
  series goes on.
- The series resumes: a run whose record is already in `records/` is not run again. To
  redo one, delete its JSON.
- `--only heat-3d` runs only the cases whose key contains the text, to split the series
  over several sessions; `--log-view` keeps PETSc's `-log_view` of every run.
- The first repetition of each point is a warm-up (fills the JIT cache) and is left out
  of `summary.csv`.

## What comes out

| File | Content |
| --- | --- |
| `machine.json` | CPU, cores, memory, power plan and battery (`windows_on_battery` is Windows' `BatteryStatus`: 2 means on mains power), versions, lock hash, git commit (`git_dirty` is empty when git cannot read the checkout from WSL) |
| `records/*.json` | One record per run: every phase, memory, mesh, unknowns, field extremes |
| `series.csv` | One row per run |
| `summary.csv` | Per tool, case and process count: median, minimum and maximum of each time; median peak memory; `overhead_ratio` (Omphys / plain FEniCSx, median wall time) |
| `plots/*.png` | Phases against unknowns, overhead, memory, strong scaling, direct against iterative |

Keep `machine.json`, the CSV files, the records and the plots in git under
`benchmarks/performance/results/<date>-<machine>/`; the `work/` folder (field files) is
ignored. Public numbers compare Omphys with plain FEniCSx only.

## Read the numbers with care

- `solve` is PETSc's `KSPSolve`: the factorization of a direct solver is inside it.
- `other` collects what no phase names (function spaces, boundary conditions, boundary
  quantities, probes, the manifest); if a record lists `skipped_wrappers`, a renamed
  library function left its time in `other`.
- With a turbo CPU the single-process time is optimistic against 4 processes.
