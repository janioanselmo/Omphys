# Run a sensitivity study

Which uncertain input decides the result, and which does not matter? A sensitivity study
solves a model for many random values of its uncertain parameters and measures the effect
of each one on the results (ADR 0058). It works for any model that has
[parameters](run-a-parameter-sweep.md), whatever its physics.

It needs SALib, an optional dependency:

```bash
pip install "omphys[uq]"
```

The engine image and the installers hold it from 1.1.0 on.

## 1. Write the study file

The model stays as it is. A second file names it and gives a distribution to each
uncertain parameter (at least two, all declared under the model's `parameters`). For
the wall of `examples/thermal/wall_sweep`, save this as `uq.yaml` next to its `model.yaml`:

```yaml
uq_version: 1
model: model.yaml            # relative to this file; its sweep block is ignored
method: sobol
samples: 64                  # 64 x (2 parameters + 2) = 256 runs
seed: 1
parameters:
  k: {type: uniform, min: 10 W/(m*K), max: 20 W/(m*K)}
  h: {type: uniform, min: 20 W/(m^2*K), max: 80 W/(m^2*K)}
results: ["probe.*", "boundary.heat.heat_flow.*"]
```

| Distribution | Values |
| --- | --- |
| `{type: uniform, min: ..., max: ...}` | equally likely between the ends |
| `{type: log_uniform, min: ..., max: ...}` | the logarithm is uniform: for a value known within a factor |
| `{type: normal, mean: ..., std: ...}` | normal; `std` is a difference (`5 K`); optional `min` and `max` truncate it |

The parameters are taken as independent. A normal distribution has no ends: give a `min` to a
quantity that must stay positive, or the study is refused when a sample is not valid.
Values may refer to the model's own, e.g. `{type: normal, mean: $k, std: $(0.1*k)}`.

`results` takes the patterns of a sweep ([the names](run-a-parameter-sweep.md#choose-the-results));
every scalar result is analysed without it.

## 2. Choose the method

| | `morris` | `sobol` |
| --- | --- | --- |
| Answers | which parameters can be ignored | how much of the variance each one explains |
| Runs, for `k` parameters | `samples x (k + 1)` | `samples x (k + 2)`; `x (2k + 2)` with `second_order: true` |
| Usual `samples` | 10 to 50 | 64 to 1024, a power of 2 |

With many parameters or slow runs, start with `morris`, fix those that do not matter, and use
`sobol` for the rest. A study has at most 10 000 runs.

## 3. Run it

```bash
omphys uq uq.yaml            # one sample after another
omphys uq uq.yaml --jobs 4   # four at once
```

The samples are the points of a sweep: `results/uq/` gets one folder per sample, `sweep.csv` and
`sweep.json`, and the indices in `uq.csv` and `uq.json`. An interrupted study goes on where it
stopped when the command is repeated; doubling `samples` of a `sobol` study solves only the new ones
(up to 1000 runs, where the folder names get another digit).

## 4. Read the indices

`sobol`:

- `S1`: share of the variance of the result due to the parameter alone;
- `ST`: the same with all its interactions. `ST` near 0: the parameter can be fixed. `ST`
  clearly above `S1`: it acts together with others;
- `S2` (with `second_order: true`): share of the interaction of two parameters.

`morris`, in the unit of the result, for a change of the parameter over its whole range:

- `mu_star`: mean size of the effect, to rank the parameters;
- `mu`: mean effect with its sign;
- `sigma`: spread of the effect; large next to `mu_star`: nonlinear, or interacting.

`half_width` is half the confidence interval (95 % unless `confidence` says otherwise). When it is as
large as the differences you want to see, increase `samples`. Small negative values of `S1` or `S2` are
sampling error of an index near zero.

A result that does not vary (a fixed temperature) is marked `constant` in `uq.json` and has no indices.

## When samples fail

By default there are no indices while a sample is missing: repeat the command to try the failed ones again.
`failed_samples: drop` leaves out the blocks of samples they belong to and says how many. Use it with
care: if the runs fail in one corner of the ranges, the indices no longer describe that corner.

## From Python

```python
from omphys.interfaces.uq import sensitivity

report = sensitivity("uq.yaml", jobs=2)
for result, indices in report.indices.items():
    for index in indices:
        print(result, index.name, index.parameter, index.value, index.half_width)
```

The same study file and seed give the same indices.

`check_study` checks the file and its values against the model's parameters without running anything;
it needs neither the FEM engine nor SALib. `check_study_text` does the same for texts not saved yet:

```python
from omphys.interfaces.uq import check_study

check = check_study("uq.yaml")
print(check.runs if check.ok else check.problems)
```
