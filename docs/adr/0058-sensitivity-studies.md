# ADR 0058: Sensitivity studies: `omphys uq`, a study file next to the model, sampled as a sweep and analysed with SALib

- **Status:** Accepted (under the author's standing pre-approval, 2026-12-23), with the
  questions at the end open for the author
- **Date:** 2026-12-23
- **Ticket:** `UQ_SENSITIVITY`
- **Relates to:** ADR 0031 (sweeps), ADR 0036 (progress events), ADR 0050 (third-party
  tools), ADR 0056 (schema versions)

## Context

A model's data are uncertain: a film coefficient is known within a factor of two, a
conductivity within a few per cent. Which of them decides the result, and which can stay
as they are? Sensitivity analysis answers that from many runs of the same model, and
`omphys sweep` (ADR 0031) already does the runs for every physics: parameters by name, one
folder per point, resuming, a table of scalar results. What is missing is how the points
are drawn and what is computed from the table.

Two methods cover most needs: **Morris screening** (few runs; which parameters can be
ignored) and **Sobol indices** (many runs; which fraction of the variance of a result
each parameter explains, alone and with its interactions).

## Decision

### 1. A command and a file of its own

`omphys uq study.yaml` reads a **study file** that names the model:

```yaml
uq_version: 1
model: model.yaml               # relative to this file
method: sobol                   # or morris
samples: 64                     # sobol: base samples, a power of 2; morris: trajectories
seed: 1                         # default 1
second_order: false             # sobol only
levels: 4                       # morris only: levels of the grid, even
confidence: 0.95                # of the intervals
resamples: 1000                 # bootstrap resamples behind them
failed_samples: stop            # or drop
parameters:                     # at least two, declared under the model's parameters
  k: {type: uniform, min: 10 W/(m*K), max: 20 W/(m*K)}
  h: {type: log_uniform, min: 20 W/(m^2*K), max: 80 W/(m^2*K)}
  T_hot: {type: normal, mean: $T_hot, std: 5 K, min: 180 degC, max: 220 degC}
results: ["probe.*"]            # patterns, as in a sweep; every result when omitted
```

The model file does not change and its `schema_version` stays 1; its own `sweep` block, if
any, is ignored. Values may refer to the model's parameters (`$T_hot`, `$(0.1*k)`); a `std`
is a difference. The parameters are taken as independent.

### 2. The samples are a sweep

The design is drawn in the unit cube and mapped through the inverse distribution functions
to a `zip` sweep, solved by the use case of ADR 0031 (which takes the points as an argument
now). So validation of every point before solving, `--jobs`, MPI, `--restart`, resuming,
progress events, `sweep.csv`, `sweep.json` and the limit of 10 000 runs are the same. The
number of runs, for `k` parameters and `N` samples:

| Method | Runs |
| --- | --- |
| `sobol` | `N (k + 2)`; `N (2k + 2)` with `second_order` |
| `morris` | `N (k + 1)` |

The distributions belong to the domain (standard library only), not to SALib: units and
truncation are checked like the rest of the model, and another sampler can reuse them.
Morris samples the ends of every range, so it refuses a `normal` without `min` and `max`.

### 3. SALib, optional

Designs and estimators come from [SALib](https://github.com/SALib/SALib) 1.6.0 (2026-09-19;
**MIT**, checked in its repository, on PyPI and on conda-forge on 2026-12-23): class 1 of
ADR 0050. It is an extra, `pip install "omphys[uq]"`, imported late in
`omphys.infrastructure.uq` behind the port `SensitivityEngine`; without it `omphys uq` stops
before solving anything and says what to install. Nothing of it is copied. It brings SciPy,
pandas, Matplotlib and `multiprocess` with it. If the engine image or an installer
ships it, the licence inventory lists it from the package metadata (ADR 0050, rule 5).

### 4. Output

In the study's folder (default `results/<name of the study file>/`), next to the sweep's files:

- `uq.csv`: one row per index: `result, result_unit, index, parameter, with, value,
  half_width, samples_used`;
- `uq.json`, the manifest of the study: versions of Omphys and SALib, the study with its
  distributions in SI and its seed, the model's fingerprints, the counts of runs, the
  indices, warnings and problems. The `manifest.json` of each run is unchanged.

| Index | Method | Meaning | Unit |
| --- | --- | --- | --- |
| `S1`, `ST` | `sobol` | Share of the variance: alone; with every interaction | none |
| `S2` | `sobol`, `second_order` | Share of the interaction of two parameters | none |
| `mu_star`, `mu`, `sigma` | `morris` | Mean absolute, mean and standard deviation of the effect of the parameter over its whole range | that of the result |

`half_width` is that of the bootstrap confidence interval; SALib gives none for `mu` and
`sigma`. A result whose spread is below 1e-10 of its size is reported as `constant`, not
analysed: its indices would be those of round-off.

### 5. Samples that fail

The estimators need every run of a block (a base sample, or a trajectory).

- `failed_samples: stop` (default): with a failed sample there are no indices, the exit code
  is 1 and the finished runs stay; the same command tries the failed ones again. A result
  that a finished run lacks, or that is not finite, only loses its own indices.
- `failed_samples: drop`: the blocks with a missing value are left out, with a warning and
  the number used: failures are seldom spread evenly, so the indices may be biased.

### 6. Reproducible

The seed has a fixed default and drives the design and the bootstrap. The same study file,
model, and versions of SALib, SciPy and NumPy give the same points and indices; that
is also what makes resuming work. Doubling `samples` of a Sobol study keeps the points already
solved, as long as the number of digits of the folder names does not change (at 1000 and 10 000 runs).

### Polynomial chaos, later

Out of scope here. It would fit as a third `method`: chaospy (MIT, to confirm on the version
adopted) draws quadrature or regression nodes for the same distributions, the same sweep solves
them, and a second adapter returns the Sobol indices of the expansion with the mean and the
standard deviation. It needs far fewer runs for smooth results and few parameters. The port
would need weights besides the nodes; the study file only new options.

## Alternatives considered

- **A `study` type in the model file:** a study describes one solution in time or
  frequency; this one repeats the whole model, geometry and mesh included, as a sweep does.
- **An `uncertainty` block in the model file, like `sweep`:** one file, but it changes the schema of
  every model, allows one study per model, and an older Omphys would refuse the file.
- **Only command-line options:** distributions with units do not fit, and nothing would record them.
- **SALib's own scaling and distributions:** less code, but no units, and its Morris design
  gives infinite values for an unbounded normal distribution.
- **Writing the estimators here:** about 200 lines more to verify, for no gain.
- **SALib as a required dependency:** pandas and SciPy for everyone, against ADR 0050, rule 9.

## Consequences

- Every physics gets sensitivity analysis at once, for every scalar a sweep tabulates.
- Verified through the same pipeline without FEM on Ishigami's function and on a linear model (exact
  indices), and with FEM on a wall against its closed form.
- The cost is that of the runs: 5 parameters with 256 samples are 1792 runs. Morris first, then
  Sobol on the parameters that matter.
- New code: `domain/sweep/sampling.py`, `application/dto/uq.py`, the port `SensitivityEngine`, the use
  case `sensitivity_study`, `infrastructure/uq`, `interfaces/uq.py` and `interfaces/cli/uq.py`.
- CI installs the extra, so that its tests run.

## Questions for the author

1. **Name:** `omphys uq`, or `omphys sensitivity`? Suggestion: keep `uq`, polynomial chaos will fit under it.
2. **Default for failed samples:** `stop`. Suggestion: keep; dropping is a choice to make knowingly.
3. **More distributions** (lognormal, triangular, a table of measured values) and **correlated
   parameters:** left out. Suggestion: add the lognormal when a case needs it; correlation needs other estimators.
4. **SALib in the engine image and installers:** not added here. Suggestion: add it at the next
   lock refresh (`conda-forge` has 1.6.0). **Accepted by the author on 2026-12-24:** the engine
   image and the installers carry SALib, from `conda-lock.yml`.
5. **`sensitivity` in `omphys.interfaces.api`:** it lives in `omphys.interfaces.uq` for now, not to
   disturb work in progress on `api.py`. Suggestion: export it there afterwards.
