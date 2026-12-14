# Benchmarks

Module-level verification (MMS, analytical solutions) lives in each module: the cases
`omphys bench <module>` runs are declared in a `benchmarks.yaml` of the module's package
(ADR 0047), the rest in its integration tests. This folder holds cases that involve several modules or
external references:

| Folder | Question | Runs |
| --- | --- | --- |
| `verification/` | Does a coupled problem converge and match an analytical or manufactured solution? | CI |
| `performance/` | How long does a run take, phase by phase, and how much memory, against plain FEniCSx? (ADR 0055) | By hand, on a dedicated machine |
| `validation/` | Does the model reproduce published experiments or an independent reference solution? Cross-checks against an independent reference solution are run internally; the repository publishes only relative differences. | Weekly workflow and before each release |

Each case is a folder `<level>/<name>/` with:

- `model.yaml`: the omphys model;
- `reference/`: the reference solution or data (private reference solutions stay out of
  git, in `*.local.csv` / `*.local.yaml`);
- `README.md`: origin of the reference (citation), accepted tolerance and how it was obtained.

`validation/benchmarks.yaml` declares the headline numbers of the validation cases for
`omphys bench --file benchmarks/validation/benchmarks.yaml` (ADR 0047): each check selects
one value of the run manifest and compares it with the reference within the tolerance of
the case's README. Cases whose data is not in the repository are skipped.
