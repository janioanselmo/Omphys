# Run the performance study

The performance series (ADR 0055) times each phase of a run (setup, mesh, forms,
assembly, solve, output, post-processing) and its peak memory against the unknowns, for
Omphys and for the same problem written in plain FEniCSx. The scripts are in
`benchmarks/performance/`.

## Before the final series

The numbers depend on the machine more than on anything else, so:

- nothing else running (no other simulation, no agent, no build, no browser playing
  video); the driver records the load average before each run;
- a notebook on mains power, with the high-performance power plan if there is one
  (`powercfg /list`). Many Windows 11 notebooks only have *Balanced*: choose then *Settings →
  System → Power & battery → Power mode → Best performance*. `machine.json` records both, as
  `windows_power_plan` and `windows_power_mode` (empty if the mode was never changed);
- the computer set not to sleep on mains power, and the lid open;
- the FEM environment created from the lock (`bash scripts/setup-wsl.sh` on WSL), with
  the checkout at a clean commit (the driver records the commit and whether the tree was
  dirty);
- on WSL, check the CPUs and memory it sees (`nproc`, `free -g`); the series uses at most
  4 processes;
- on WSL, run from a clone in the Linux file system (`~/Omphys`), not from `/mnt/c` or
  `/mnt/f`: Python imports across the Windows file system take several seconds per run
  (they show in `process_s`, not in the phases). The code measured must be that of the clone:
  `run_night.sh` (below) points `PYTHONPATH` to its `src` folders; without it, do the same or
  install the clone (`pip install -e` of `core` and the modules).

An environment in daily use drifts from the lock. One of its own, for the study, leaves it alone:

```bash
MM=~/.local/bin/micromamba
$MM create -y -n omphys-performance -f ~/Omphys/conda-lock.yml
cd ~/Omphys && $MM run -n omphys-performance pip install \
  -e core -e modules/heat -e modules/electric -e modules/solid -e modules/multiphysics
```

`preflight.py` checks all this without changing anything, and says what is wrong:

```bash
bash run_night.sh --out results/2026-12-XX-i7-8565U --check
```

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

## Run the final series over one or more nights

The `final` series has about 3000 runs, more than one night on a notebook. `run_night.sh` runs
it in blocks, the most important first, until a deadline:

```bash
bash run_night.sh --out results/2026-12-XX-i7-8565U --list             # runs of each block, done and to do
bash run_night.sh --out results/2026-12-XX-i7-8565U --deadline 08:00
```

| Block | Cases |
| --- | --- |
| `2d-p1-direct`, `3d-p1-direct` | P1, direct solver, all physics, all sizes but the finest |
| `2d-p1-direct-fine`, `3d-p1-direct-fine` | The same on the finest mesh, more than half of the time |
| `weak` | The `weak` series, written to `<out>-weak` |
| `3d-p1-iterative`, `2d-p1-iterative` | P1, CG + GAMG |
| `2d-p2`, `3d-p2` | P2, both solvers |

- It starts the FEM environment itself (`omphys`, or the one of `--env`), makes the checks above (`--accept load` lets one fail)
  and stops if one fails; the load has 15 minutes to come down (`--wait`).
- After the deadline it starts no run; the one running is left to finish. It never turns the
  machine off nor changes its settings.
- `--blocks "2d-p1-direct weak"` chooses the blocks and their order. The same command, another
  night, goes on where it stopped; the clone must then be at the same commit, since the records
  of two versions do not mix (the check refuses).
- Compiled forms go to a cache of the study's own (`<out>/work/cache`), so that no other program
  shares it. By hand, a run stopped while it compiled can make the later ones fail with
  `TimeoutError`: delete the `.c` files without a `.c.cached` in `~/.cache/fenics`, and the
  failed records.
- On WSL keep the terminal open: Windows may stop the distribution when its last window closes.
- The progress is in `<out>/night.log`, which ends with what remains.

## Run a series by hand

```bash
python run_series.py --series final --out results/2026-12-XX-i7-8565U --dry-run   # lists the runs
python run_series.py --series final --out results/2026-12-XX-i7-8565U
python plot_series.py results/2026-12-XX-i7-8565U
python run_series.py --series weak --out results/2026-12-XX-i7-8565U-weak
python plot_series.py --weak results/2026-12-XX-i7-8565U-weak
```

- Each run is a fresh `mpirun -n {1,2,4}` with a time limit (`timeout_s` in
  `series.yaml`); a run that fails or passes the limit is recorded as failed and the
  series goes on.
- The series resumes: a run whose record is already in `records/` is not run again. To
  redo one, delete its JSON.
- `--only heat-3d '2d-p1-*-direct'` runs only the cases whose key contains one of the
  patterns, to split the series over several sessions, and `--deadline '2026-12-25 08:00'`
  starts no run after that time. The CSV files always hold every run recorded so far;
  `--log-view` keeps PETSc's `-log_view` of every run.
- The first repetition of each point is a warm-up (fills the JIT cache) and is left out
  of `summary.csv`.

## What comes out

| File | Content |
| --- | --- |
| `machine.json` | CPU, cores, memory, power plan and battery (`windows_on_battery` is Windows' `BatteryStatus`: 2 means on mains power), versions, lock hash, git commit (`git_dirty` is empty when git cannot read the checkout from WSL); `omphys_checkout_version` is the version that ran when `omphys_from_checkout` is true (`versions.omphys` is the installed package's) |
| `records/*.json` | One record per run: every phase, memory, mesh, unknowns, linear iterations, field extremes |
| `series.csv` | One row per run |
| `summary.csv` | Per tool, case and process count: median, minimum and maximum of each time; median peak memory; `overhead_ratio` (Omphys / plain FEniCSx, median wall time) |
| `plots/*.png` | Phases against unknowns, overhead, memory, strong scaling, direct against iterative; weak scaling with `--weak` |

The series of 2026-12-24 is on the page [Performance](../explanation/performance.md); `plot_page.py` draws
its two figures.

Keep `machine.json`, `summary.csv` and the plots in git under
`benchmarks/performance/results/<date>-<machine>/`; the raw records (`records/`,
`series.csv`) go to Zenodo. Git ignores them, and the `work/` folder (field files). Public numbers compare Omphys with plain FEniCSx only.

## Read the numbers with care

- `solve` is PETSc's `PCSetUp` and `KSPSolve`: the factorization of a direct solver and the setup
  of multigrid are inside it.
- `other` collects what no phase names (function spaces, boundary conditions, boundary
  quantities, probes, the manifest); if a record lists `skipped_wrappers`, a renamed
  library function left its time in `other`.
- With a turbo CPU the single-process time is optimistic against 4 processes.
