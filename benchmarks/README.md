# Benchmarks

Module-level verification (MMS, analytical solutions) lives in each module's
`benchmarks/` folder. This folder holds cases that involve several modules or
external references:

| Folder | Question | Runs |
| --- | --- | --- |
| `verification/` | Does a coupled problem converge and match an analytical or manufactured solution? | CI |
| `validation/` | Does the model reproduce published experiments or another software (cross-comparison with COMSOL)? | Weekly workflow and before each release |

Each case is a folder `<level>/<name>/` with:

- `model.yaml`: the omphys model;
- `reference/`: the reference solution or data;
- `README.md`: origin of the reference (citation), accepted tolerance and how it was obtained.
