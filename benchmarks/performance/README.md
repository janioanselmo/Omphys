# Performance series

Wall time by phase and peak memory against the unknowns, for Omphys and for the
equivalent plain FEniCSx script (ADR 0055, RNF-07). How to run it:
`docs/how-to/run-the-performance-study.md`.

| File | What it does |
| --- | --- |
| `cases.py` | The cases (heat, electric, solid, Joule, transient heat; 2D/3D, P1/P2, direct/iterative) and their Omphys model files |
| `series.yaml` | The series: `pilot` (checks the scripts), `final` (the study) and `weak` (weak scaling) |
| `profiling.py` | Times the phases (setup, mesh, forms, assembly, solve, output, postprocess, other) and the peak memory of one run |
| `run_omphys.py` | One case with Omphys, under MPI, to a JSON record |
| `run_fenicsx.py` | The same case in plain FEniCSx, to a JSON record |
| `run_series.py` | Runs a series (`mpirun` per run, repetitions, warm-up, resume), writes `machine.json`, `series.csv`, `summary.csv` |
| `preflight.py` | Checks that the machine is ready: clean commit, environment of the lock, mains power, load, no other simulation |
| `run_night.sh` | One night of the study: the checks, then the blocks in order until a deadline |
| `plot_series.py` | Plots from `summary.csv` |
| `plot_page.py` | The two figures of `docs/explanation/performance.md` |

Results of a final series go in `results/<date>-<machine>/` (`summary.csv`, `machine.json` and the
plots in git; the raw records on Zenodo). Pilot
runs are not results and are not kept.
