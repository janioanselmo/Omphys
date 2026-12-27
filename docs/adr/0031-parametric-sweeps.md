# ADR 0031: Parametric sweeps: model parameters referred to as `$name`, a `sweep` block, one run per point and a summary table

- **Status:** Accepted (pre-approved until the first version: Jânio, 2026-12-09), with the
  questions at the end open for the author
- **Date:** 2026-12-09

## Context

RF-22 (parametric sweep, priority S, phase 3) asks to solve one model for several
values of its data and compare the results. ADR 0015 left "model-level named
parameters (`parameters: {T0: 20 degC}` usable in expressions), which prepare
parametric sweeps" as a follow-up, and ADR 0009 plans FreeCAD spreadsheet parameters
for geometric sweeps (RF-33, phase 3). Today the only way to sweep is to copy the
model file and edit it by hand, once per value, and to collect the results from each
`manifest.json`.

A sweep must reach every kind of value the model has: material properties, boundary
condition and source parameters (constants and expressions), mesh sizes, probe
coordinates and the dimensions of the geometry (a box's size changes the mesh, so
each point is meshed again). It must stay generic: the core knows no physics, and
values inside `geometry.source` or a module's `equation` block are read by adapters
and modules, not by the core's schema.

## Decision

### 1. Model parameters

A model file may declare named constants:

```yaml
parameters:
  k: 14.9 W/(m*K)
  L: 10 cm
  h: $(L/8)            # from earlier parameters
  T_hot: 200 degC
```

- A name is a name of the expression language (`[A-Za-z_][A-Za-z0-9_]*`, at most 64
  characters) that the language does not already use: not `x`, `y`, `z`, `r`, `t`,
  `time`, `pi`, a function name or `and`/`or`/`not`. After conversion a parameter may
  not have the name of a field solved by the model either (it would hide it).
- A value is a constant with a unit (or a bare number), or `$name`/`$(expression)` of
  earlier parameters (in order, so no cycles).
- **Anywhere** in the file (except inside `parameters` and `sweep`), a value written
  `$name` or `$(expression)` is replaced by the value: `"0.1 m"` (SI, full precision)
  or a number when dimensionless (an `int` when whole, for counts such as `points`).
  `$(...)` takes the expression language of ADR 0015 restricted to constants:
  parameters, numbers with units, `pi`, functions; no coordinates, `t` or fields.
- Inside an expression (`{expression: "..."}`, and `verification.solution`), parameters
  are used by their **bare names** (`T_hot + G*x`), like variables.
- The replacement is done on the parsed document, before the schema
  (`omphys.application.dto.parameters.resolve_parameters`): the schema, the conversion,
  the geometry adapters and the modules see ordinary constants, so a parameter reaches
  `geometry.source`, a `pde` equation block or any future section without code in
  them. Nothing changes shape, so file lines and field paths of problems stay those
  of the file. In expressions, names are replaced by literals (`(0.1[m])`); an
  expression error then shows the substituted text, with its column.

### 2. The `sweep` block

```yaml
sweep:
  parameters:                      # each must be declared under parameters
    k: [10 W/(m*K), 20 W/(m*K), 40 W/(m*K)]            # a list
    L: {start: 5 cm, stop: 20 cm, num: 4}              # num values, both ends
    h: {start: 1 W/(m^2*K), stop: 1000 W/(m^2*K), num: 4, scale: log}
    T_hot: {start: 100 degC, stop: 200 degC, step: 50 K}  # stop included when on the grid
  combine: product                 # product (default, every combination) | zip
  results: ["probe.*", "boundary.heat.*"]   # patterns; every result when omitted
```

- `product` varies the last parameter fastest; `zip` needs lists of the same length.
- A `step` is a difference (`50 K`, or `50 delta_degC`; `50 degC` is read as a
  difference there too). The values must have the dimension of the declared
  parameter. A sweep has at most 10 000 points (more is a typo in a range).
- A point overrides the swept parameters; parameters defined from them (`$(L/8)`) are
  computed again with the point's values.

### 3. Running and output layout

`omphys sweep model.yaml [-o DIR] [--jobs N] [--restart]` (`api.sweep`):

1. validates the model, then **every point** (cheap: no FEM), and stops before
   solving anything if one fails, naming the point and its values;
2. solves each point as `omphys run` with the point's values, in
   `DIR/point_000/`, `point_001/`, ... (zero-padded to the size; default `DIR` is
   `results/<model name>/` next to the file); each point's `manifest.json` records
   `parameters` (SI value and unit of every parameter used) and
   `model.source_sha256`;
3. writes `DIR/sweep.json` (model, sweep definition, counts, the column units, and per
   point its folder, status `done`/`skipped`/`failed`, parameter values, results and
   problems) and `DIR/sweep.csv` (one row per point: `point, folder, status`, the
   swept parameters, the results, headers `name [unit]`, SI values at full precision).

**Scalar results** are read from each point's manifest: `probe.<probe>.<physics>.<field>`
(a point; `.x`, `.y` ... for vectors; `.min`/`.max` for a line),
`boundary.<physics>.<quantity>.<boundary>`, `field.<physics>.<field>.min|max`,
`mode.<physics>.<n>.frequency|decay_rate|load_factor|effective_mass_<d>`,
`mesh.cells|vertices`. `@<study>.<step>` ends the names of the modes when more than one step gives modes, of the probes and
boundary quantities when more than one step gives any of them, and of a field when
more than one step solves it (note of
2026-12-23). `results` patterns use `*` and `?`; a pattern
that matches nothing is reported (a typo would otherwise give an empty column).

`omphys run` ignores the `sweep` block; `omphys run --set 'k=20 W/(m*K)'` and
`omphys validate --set ...` (`parameters=` in the API) solve or check one point by hand.
`omphys validate` prints the parameters and the sweep's size.

### 4. Resuming

A point whose folder already holds a `manifest.json` with the same
`model.source_sha256` (the SHA-256 of the model **without its `sweep` block**) and the
same values of the swept parameters (relative 1e-12) is not solved again: an
interrupted sweep resumes where it stopped, and adding values to a list solves only
the new points. Any other change to the model solves every point again; `--restart`
forces it. A failed point writes no manifest, so it is tried again next time.

### 5. Parallelism

Points run **one after another, in the same process, by default**. `--jobs N` runs up
to N points at once, each a separate serial `python -m omphys run ... --set ...`
process (output in `point_*/run.log`), with `OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`
and `MKL_NUM_THREADS` set to 1 unless the user set them. Each process takes a core and
its own memory: N must stay below the free cores (the documentation warns about shared
machines). Under `mpirun -n P omphys sweep`, every point is solved by all P processes,
one point after another, and `--jobs` is refused.

### `schema_version` stays 1

`parameters` and `sweep` are new optional top-level blocks; `$` was not a meaningful
start of any value before (a quantity starts with a number; names start with a
letter). Every file valid before keeps its meaning, so the change is additive and the
version stays 1, as for the eigenvalue steps of ADR 0028 (ADR 0004, *Notes*: additions
only, no migration; a migration is needed only when an old file would be read
differently). A file that uses the blocks is refused by an older Omphys ("Extra
inputs are not permitted"), which is the right failure.

## Alternatives considered

- **Bare names everywhere (`max_size: L/8`, the style of commercial multiphysics suites):** reads well, but a bare
  word in a value is ambiguous with units (`L` is the litre, `h` the hour, `k`...),
  so every value would need a second parse. `$` marks the reference explicitly;
  inside expressions bare names are unambiguous (units are in brackets).
- **Templating the file text (Jinja, `${L}` string substitution):** reaches
  everything, but loses units and the lines of problems, and is unsafe in general.
- **Thread parameters through the conversion (a `constants` scope in the parser):**
  exact columns in expression errors, but every reader of values (geometry adapters,
  module equation blocks, the FreeCAD side) would have to learn about parameters.
  Substituting the document reaches them all with one function.
- **Several processes with `multiprocessing`/fork:** dolfinx, PETSc and MPI do not
  survive a fork reliably; separate `omphys run` processes start clean and keep a
  crash inside its point.
- **A folder named after the values (`k=10_L=0.05/`):** readable, but long, and
  values need escaping; `sweep.csv` maps `point_<i>` to its values.

## Consequences

- RF-22 is covered for every value of the model, geometry included; RF-33 (FreeCAD
  spreadsheet parameters) becomes the FreeCAD add-on writing `parameters:` and
  `sweep:` (no engine change).
- The `parameters` entry of the manifest makes every run self-describing, also with
  `--set`.
- New code: domain context `omphys.domain.sweep` (`ModelParameter`, `SweepAxis`,
  `Sweep`, `SweepPoint`, `Combination`, `substitute`, `evaluate`), the document pass
  `application/dto/parameters.py`, ports `PointRunner`, `ManifestReader`,
  `TableWriter`, the use case `sweep_model`, adapters `JsonManifestReader`,
  `CsvTableWriter`, `ProcessPointRunner`, the CLI `omphys sweep` and `--set`.
- Validation of every point before solving costs one `validate` per point (no FEM);
  10 000 points take minutes.
- Errors inside expressions that use parameters point at the substituted text.

## Questions for the author

1. **Sigil:** `$L` and `$(L/8)` outside expressions, bare names inside them. Keep, or
   prefer another form (`{param: L}`, `=L/8`)?
2. **Default `results`:** every scalar result (probes, boundary quantities, field ranges,
   modes, mesh size). Keep, or default to probes and boundary quantities only?
3. **Folder names:** `point_000` with the values in `sweep.csv`. Keep?
4. **Units in `sweep.csv`:** SI, as in the manifests and probe tables. Add the
   user's units as an option later?
5. **Sweeping several studies or a non-parameter setting** (element degree, scheme):
   left out; the degree could become a parameter if wanted.

## Author's answers

Jânio, 2026-12-11: *"sim, aceito tudo, pode seguir"*: every question above is answered with its recommendation.

Note (2026-12-23), names of several steps: as first written, `@<study>.<step>` was "appended
when the run has several steps", but the code did so only for probes and boundary
quantities. With two eigenvalue steps, or a field solved by two steps, the last one replaced
the others without a word. Now the suffix is there whenever more than one step gives the
result, by the rule above, looked at over all the points so that the columns are the same;
where one step gives it, the name stays as it was. A pattern without the step does not match
the longer names (as it always was for probes) and the sweep says which it leaves out. Load
factors, left out until now, are results too.

Note (2026-12-26), files that the model names: section 4 compared only what is written in the
model, so a point was skipped after its STEP file or a library material had changed under the
same name. Now the content counts: the SHA-256 of the geometry files, which the manifests
already had, of the data files of the couplings (ADR 0064) and of the files of the library
materials (`library_materials`, whose `sha256` is new). Files are compared by content and by the name
in the model, not by folder, so results moved with the model still hold. A manifest without
one of the hashes is not trusted: the point is solved again, and a warning and the `notes` of
`sweep.json` say why.

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
