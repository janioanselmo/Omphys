# Write a run report and run the benchmarks

Two commands look at results without changing the model: `omphys report` turns a run's
manifest into a readable report, and `omphys bench` runs the benchmark cases the modules
declare and says which pass. The design is in ADR 0047.

## Write the report of a run

```bash
omphys run examples/thermal/steel_wall/model.yaml   # results/steel_wall next to the model
omphys report examples/thermal/steel_wall/results/steel_wall   # writes report.md there
```

`omphys report` reads `manifest.json` (or the file you give) and the probe and region series
next to it; it solves nothing. The report has the model and its fingerprint, the versions
and times, the parameters, the mesh and what became each region and boundary, each physics
(degree, options, parameters), the solver statistics (unknowns, time steps, Newton, coupled
solves, events), the field ranges, boundary and region quantities, probes, warnings and
notes, and the files written.

- `--html` writes `report.html` instead; `--output path/name.html` chooses the file (its
  suffix chooses the format). An HTML report is one file, with its plots inside.
- With matplotlib installed (it is in the FEM environment), point probes are plotted against
  time, line probes along their length and region series against time. A Markdown report has them
  as PNG files in `report_plots/` next to it. Without matplotlib the report is written all the same,
  with a note; `--no-plots` skips them on purpose.
- `omphys run model.yaml --report` writes the report right after the run.
- The report names files without their folders, so that your name and those of your clients do not
  go with it. A note that may still name a folder is left out and counted; `manifest.json` keeps
  every note as it was, folders included.
- From Python: `omphys.interfaces.api.report("examples/thermal/steel_wall/results/steel_wall")`.

This report is a technical record for who runs the model. For a report to give to someone else,
with pictures of the fields and the model in words, use the button *Report...* of the interface:
[Make a report](use-the-gui.md#guide-report).

## Run the benchmarks of a module

```bash
omphys bench --list              # what each installed module declares
omphys bench heat --quick        # the quick cases of omphys-heat (seconds)
omphys bench                     # every case of every module
omphys bench --file benchmarks/validation/benchmarks.yaml   # the comparisons with a reference code
```

Cross-checks against an independent reference solution are run internally; the
repository publishes only relative differences. The reference tables of the
`benchmarks/validation` cases are not distributed, so those cases print `SKIP` on a
fresh checkout.

Each case prints `PASS`, `FAIL` or `SKIP`, and each check its measured value, the
reference, the accepted difference and the actual one:

```text
PASS heat/steel_wall (4.7 s)
     ok  cooled_face_temperature: 427.9238693 K, reference 427.9238693 K +- 1e-06 K (difference 4.67e-08 K)
PASS pde/manufactured (10.1 s)
     ok  L2 rate: 3.256, expected 3 (at least 2.75)
SKIP validation/petri_electrodes_reference: missing petri_electrodes_reference/petri.msh, petri_electrodes_reference/model.local.yaml, petri_electrodes_reference/reference.local.yaml (data not distributed)
```

The command exits with 1 when a case fails; a skipped case (its data is not distributed)
never fails. The runs are kept in `./omphys-bench/<module>/<case>` (`--output` to change),
so `omphys report` works on them too.

## Declare the benchmarks of your module

Put a declaration file and its models in your package and name it in the manifest:

```python
MANIFEST = ModuleManifest(
    name="optics", ..., benchmarks="omphys_optics:benchmarks/benchmarks.yaml"
)
```

```yaml
# omphys_optics/benchmarks/benchmarks.yaml
benchmarks: 1
cases:
  slab:
    description: a slab with an exact solution
    model: slab.yaml                  # relative to this file, shipped in the package
    quick: true
    checks:
      centre:
        probes: {probe: centre, field: intensity}   # keys that select one manifest entry
        expected: 12.5 W/m^2
        tolerance: 1e-6 W/m^2         # absolute; and/or relative_tolerance: 1e-9
      outflow:
        boundary_quantities: {name: power, boundary: right}
        expected: 3.2 W
        relative_tolerance: 1e-8
  mms:
    kind: convergence                 # runs the model's verification: block (omphys verify)
    model: manufactured.yaml
```

- A check selects exactly one entry of `fields`, `probes`, `boundary_quantities`,
  `region_quantities` or `modes` in the run's `manifest.json`; add `study`, `step` or
  `physics` when a name repeats (`region: null` is the total). `key` (default `value`)
  picks the number: `min`, `max`, `frequency`...
- Temperatures: write the reference as you like (`154.774 degC`), the tolerance is read as
  a difference (`0.01 K`).
- Data you cannot publish: list the files in `requires:` and keep the reference values in a
  `reference: something.local.yaml` (lines `name: quantity`, read by `expected_from: name`).
  Without them the case is skipped.
- Prefer cases with closed-form solutions that the elements represent exactly (tolerances
  at round-off) or a manufactured solution; mark as `quick` those that take seconds.
