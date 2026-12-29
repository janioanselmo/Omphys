# ADR 0047: `omphys report` writes a run's report from its manifest; `omphys bench` runs the benchmarks a module declares in a YAML file of its package

- **Status:** Accepted (pre-approved, 2026-12-09)
- **Date:** 2026-12-11
- **Ticket:** `CLI_REPORT_BENCH` (RF-28, mandatory for v1.0; RF-11; RF-27)
- **Amended:** 2026-12-29 (`GUI_REPORT`): HTML in one file, the model kept in the manifest, and
  a report written from the interface; see [the amendment](#amendment-of-2026-12-29-the-report-of-the-interface)

## Context

RF-28 asks for a CLI with `validate`, `run`, `report` and `bench`. On 2026-12-11 the CLI
has `modules`, `validate`, `run`, `sweep`, `verify`, `cad`, `mesh`, `schema` and
`engine-file`, but neither `report` nor `bench`. RF-11 says each module declares its
benchmarks (besides its variables, parameters, conditions and couplings), and RF-27
(desirable, phase 3) asks for plots and an automatic report per run.

What exists:

- `omphys run` writes `manifest.json` (RNF-02): model file and fingerprint, parameters,
  versions, times, mesh and the geometry mapping (ADR 0014, 0020), each physics with its
  degree, options and parameters (ADR 0017, 0027, 0034), the engine's statistics (unknowns,
  time steps, Newton, coupled solves, events), field ranges, modes, boundary and region
  quantities, probes, range warnings, notes and the files written. The probes write
  `<stem>_probes.csv` (ADR 0019), the region series `<stem>_regions.csv` (ADR 0041), both
  in a long format, one row per instant.
- `omphys verify` (ADR 0026) runs a model's `verification:` block (MMS on halved meshes)
  and decides the L2/H1 rates against `p + 1` and `p` within `RATE_TOLERANCE` (0.25).
  Only formulations with a `manufactured` method can do it (`pde` today).
- Module verification lives in each module's `tests/integration` (MMS, analytical
  solutions); cross-comparisons with an independent reference solution live in
  `benchmarks/validation/<case>/`, each with a model, a README with the tolerance and the
  differences, and a `compare.py`.
  Some need data that is not in the repository (a mesh made by a script, the author's
  unpublished values kept in `*.local.yaml`).
- A module publishes a `ModuleManifest` through the `omphys.modules` entry point (ADR 0008).
- matplotlib is not a dependency of the core (it is in the FEM environment, through
  PyVista).

## Decision

### 1. `omphys report <results folder | manifest.json>`

The report is built from the manifest and the CSV series next to it; **nothing is solved
again**. Sections: run (model, fingerprints, versions, platform, processes, times),
parameters, mesh and geometry mapping, physics (type, degree, options, parameters,
configured equation), solver (statistics, coupled solves and their quantities, sub-domains,
second-order steps, events, non-local summaries), results (field ranges, modes, boundary
and region quantities, probes), plots, warnings and notes, files.

- **Format:** Markdown by default (`report.md` next to the manifest), HTML with `--html` or
  an `--output` ending in `.html`; one self-contained file plus a `<stem>_plots/` folder of
  PNGs linked by relative paths, so the results folder can be moved or zipped as it is.
- **Plots:** point probes against time (all points of a file in one plot), each line probe
  along its length (at most five instants, evenly chosen, the last included), each region
  series quantity against time (one curve per region and the total). Series with one
  instant get no plot (their values are in the tables). **matplotlib is optional**: imported
  inside the writer with the `Agg` backend; without it the report is written all the same,
  with a note that the plots were skipped. `--no-plots` skips them on purpose.
- **Layers:** the use case `report_run` (application) builds a `ReportDocument` (sections of
  text lines, captioned tables and plots as plain data, `application/ports/report.py`) and
  hands it to a `ReportWriter` port; `ReportFileWriter` (infrastructure/io) renders it and
  draws the plots; the CSV files are read through a `TableReader` port (`CsvTableReader`).
  Series files are looked for by name in the results folder first (the manifest records the
  paths of the machine that ran, e.g. a WSL path), then by the recorded path.
- `omphys run --report` writes the report right after the run (RF-27).

### 2. How a module declares its benchmarks (RF-11)

A module names a **declaration file of its package** in its manifest:

```python
MANIFEST = ModuleManifest(..., benchmarks="omphys_heat:benchmarks/benchmarks.yaml")
```

The file, and the model files it lists, ship in the wheel (package data); they are found
with `importlib.resources` (the package must be installed as files, which regular and
editable installs are). The file:

```yaml
benchmarks: 1                          # format version
cases:
  steel_wall:
    description: 3D wall, convection, linear 1D solution (P1 exact)
    model: steel_wall.yaml             # relative to this file
    quick: true                        # part of `omphys bench --quick`
    checks:
      cooled_face_temperature:
        probes: {probe: cooled_centre, field: temperature}   # selects one manifest entry
        key: value                     # default
        expected: 427.9238693 K
        tolerance: 1e-6 K              # absolute, read as a difference
        relative_tolerance: 1e-9       # optional; passes if |m - e| <= abs + rel |e|
  manufactured:
    kind: convergence                  # omphys verify on the model's verification block
    model: manufactured.yaml
    rate_tolerance: 0.25               # default RATE_TOLERANCE
  private_case:
    model: case/model.yaml
    requires: [case/mesh.msh]          # missing: skipped
    reference: case/reference.local.yaml   # name: quantity lines; missing: skipped
    checks:
      gap: {probes: {probe: gap}, expected_from: gap_potential, tolerance: 0.05 V}
```

- A **check** selects exactly one entry of a manifest list (`fields`, `probes`,
  `boundary_quantities`, `region_quantities`, `modes`) by keys and values (`region: null` is
  the total) and reads one number (`value`, `min`, `max`, `frequency`...). The entry's unit
  (`unit`, or `frequency_unit`) is converted with pint and must have the dimension of the
  reference; values are compared in SI. No entry, several entries (the message suggests
  adding `study`, `step`, `physics`), a non-number or another dimension fail the check.
- A **convergence** case reuses `omphys verify` unchanged: two checks, `L2 rate` and
  `H1 rate`, each at least the expected rate minus `rate_tolerance`.
- **Private data:** a case whose `requires` files or `reference` file are missing is
  **skipped, never failed**. The reference values of an unpublished comparison stay in a
  `*.local.yaml` (already ignored by git), so the declaration can be public while the
  numbers are not.
- **Repository folders** declare the same way: `benchmarks/validation/benchmarks.yaml`
  (cases outside any package), run with `omphys bench --file <file>`.
- **Domain:** `omphys.domain.benchmarks` (`BenchmarkCase`, `Check`, `Tolerance`,
  `CaseKind`), pure Python with `Quantity` for the reference values. The file's schema is a
  Pydantic DTO (`application/dto/benchmarks.py`) converted to the domain, with located
  problems (`cases.<name>.checks.<name>`).

### 3. `omphys bench [module ...]`

Runs every case of the named modules (all modules with a declaration when none is named;
only the files with `--file` and no module), each run in `<output>/<suite>/<case>`
(`--output`, default `./omphys-bench`). Prints, per case, `PASS`, `FAIL` or `SKIP` with the
wall time and, per check, the measured value, the reference, the accepted difference and
the actual difference; then the counts. Exits with 1 when a case fails or a declaration
cannot be read; skipped cases do not fail. `--quick` keeps the cases marked `quick`
(seconds each, for CI and for a user checking an installation); `--list` prints the cases
without running them. Under `mpirun` every case runs on all processes, rank 0 prints. The
use case `run_benchmarks` takes a `BenchmarkSource` (the modules' declarations,
`ModuleBenchmarkSource` over the entry points), a `CaseRunner` (the API's `run` and
`verify`) and a `MappingReader` (the reference files), all ports, so the pass/fail/skip
logic is tested with fakes.

### 4. First declarations

- `heat`: `steel_wall` (3D, P1, fixed temperature and convection, the 1D linear solution;
  face temperature, both face flows and the line's maximum) and `heated_slab` (2D, P2,
  uniform source, the parabola; two points and both end flows). Both are exact for their
  elements, so the tolerances are round-off (1e-6 K, relative 1e-8); both quick.
- `pde`: `manufactured`, the convergence study of `examples/pde/manufactured` (P2, every
  coefficient, a flux condition), quick.
- `benchmarks/validation/benchmarks.yaml`: `heat_plate_reference` (four points stationary, two
  at 300 s, both boundary flows, against the reference's finest mesh with tolerances about
  the reference's own mesh spread, from its README) and `petri_electrodes_reference`
  (requires `petri.msh` and
  the author's `reference.local.yaml`: skipped until they are there).

## Amendment of 2026-12-29: the report of the interface

The interface writes a report for a reader who does not have Omphys: a client, a class, a paper. It
uses the same `ReportDocument` and the same writer as `omphys report`, which stays the technical
record of a run. What changed:

- **HTML is one file.** The plots and pictures are inside it (`data:` URIs), so it can be sent by
  mail; `<stem>_plots/` is written for Markdown only. The page is always light, has rules for A4
  paper, escapes all it is given, and carries a policy that forbids it to load anything.
- **`ReportDocument` grew** pictures, paragraphs, parts of a section, warnings of a section and of
  the document, colours of a table's rows and a language. All are optional.
- **The manifest keeps the model as it was run**, under `model.content`: parameters replaced by
  their values, without `views`. Its fingerprint is `model.sha256`. A report can then tell what was
  solved after the model file has changed. For an older manifest the interface describes the model
  that is open only if its fingerprint is the one of the run; else the report says that it cannot.
- **The model's file is named without its folder**, in both reports.
- The interface's report has the pictures of the saved views (ADR 0076), in their order. It leaves
  out the folders, the machine, its system and the version of Python. Folders are taken out of each
  message and again out of the whole document, with more taken out than needed when in doubt: a
  path without quotes goes up to its last separator, and only the name of a known kind of file stays.
- `omphys report` takes the folders out in the same way, of the messages and of the whole document
  (`omphys.application.private`, which the interface uses through `omphys.interfaces.private`). It
  still tells the system and the version of Python, and `manifest.json` keeps the paths.
- It is drawn by another process, as the videos are: the window stays free, *Cancel* stops it, and
  the file appears only when it is complete.

**No PDF is written.** The browser prints the page to PDF. The text engine of Qt, already
installed with the interface, was tried: it leaves headings alone at the foot of a page and cuts
lines of text. Its web engine would add hundreds of megabytes to the installer.

## Alternatives considered

- **Benchmarks declared in Python** (a tuple of `BenchmarkCase` in the manifest): typed, but
  not editable by a user without code, and the private reference values would have to be
  read somehow anyway. The YAML file matches the model format (ADR 0004) and keeps data out of code.
- **A new entry-point group `omphys.benchmarks`**: a second registration to keep in sync
  with the module; a field of the manifest the module already publishes is enough.
- **Checks as a free expression over the manifest** (`manifest["probes"][3]["value"]`):
  fragile (list order) and unsafe; selecting by keys survives reordering and says what is
  compared.
- **Re-reading the XDMF fields for the report** (maps, cuts): needs the FEM stack and is
  heavy; the manifest and the CSV series are enough for a report, and ParaView/PyVista
  remain the tools for fields.
- **matplotlib as a dependency of the core**: a heavy dependency for an optional output; it
  is in the FEM environment already. An extra (`omphys[report]`) can be added later without
  changing this decision.
- **HTML only, or PDF**: Markdown is readable as text, renders on GitHub and in the docs;
  HTML is a few lines more; PDF needs a toolchain.

## Consequences

- RF-28 is complete (`report`, `bench`); RF-11 has its benchmark part; RF-27 has the report
  and the plots of the scalar series.
- A module author adds a benchmark by writing a model and a few lines of YAML; `omphys bench
  <module> --quick` is a smoke test of an installation (needs the FEM engine).
- The validation folders gain a machine-checked headline; the full comparisons stay in the
  `compare.py` scripts (lines, every instant, several meshes).
- The manifest's key names (`probe`, `boundary`, `value`...) become part of the declaration
  format: renaming them now breaks declarations, so they change only with a new format
  version (`benchmarks: 2`).
- The core's import-linter "only the shared kernel imports pint" contract covers the new
  `omphys.domain.benchmarks`.

## Open questions (for the author)

1. Should CI run `omphys bench --quick` (all modules) in the integration job, beside the
   tests? (Proposed: yes, it takes about 20 s.)
2. Should the heat MMS cases (today in `tests/integration/test_heat_mms.py`) become
   `convergence` cases? That needs a `manufactured` method in the heat formulation
   (ADR 0026, item 5), now only in `pde`.
3. Should `matplotlib` become an optional extra of `omphys` (`pip install omphys[report]`),
   and should the report also plot transient boundary quantities (only the last instant is
   in the manifest today)?
4. Which values of the private comparisons (Petri, PEF flow chamber) go to the
   `reference.local.yaml` files, and may any of them be published in the declaration?

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
