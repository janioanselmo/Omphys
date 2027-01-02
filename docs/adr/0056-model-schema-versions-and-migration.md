# ADR 0056: Model schema versions and chained migrators

- **Status:** Accepted (pre-approved, 2026-12-13)
- **Date:** 2026-12-13
- **Ticket:** `SCHEMA_MIGRATION` (RNF-10, Partial: `schema_version` exists, migration does not)
- **Amends:** ADR 0004 (it said schema changes "need a migration"; this says when and how)

## Context

Every model and material file starts with `schema_version: 1` (ADR 0004), and the
Pydantic schema accepts only `Literal[1]`. Since 1.0.0 the format has grown only by
additions (eigenvalue steps, `parameters`/`sweep`, `constraints`, see the notes of ADR
0004), so no file ever needed rewriting. RNF-10 asks for "SemVer; `schema_version` in
the YAML with automatic migration": the day a key is renamed, moved or given a new
meaning, files written by an older Omphys must keep working, and nothing says today how.

Two facts shape the answer:

- The format is not only the core's: the blocks under `physics:` and `couplings:` are
  read by modules, including third-party ones (`extra="allow"` in `PhysicsDoc`,
  `CouplingDoc`), so a module can change its own keys without the core changing.
- The GUI already rewrites model files keeping comments and order with `ruamel.yaml`
  in round-trip mode (`gui/src/omphys_gui/model/document.py`, ADR 0036); users edit
  these files by hand and their comments are part of the model.

## Decision

The schema version is an integer per *scope* (the core, and each module), raised only by
an incompatible change; files are upgraded by a chain of pure, one-step migrators,
in memory with a warning on every read, and on disk by `omphys migrate`.

### 1. When the version changes

- **Compatible change (same version):** a new optional key or block, a new value of an
  enumeration, a new step or physics type, a looser check. Every file that was valid
  keeps the same meaning. Recorded as a note in ADR 0004 (as done so far).
- **Incompatible change (version + 1):** a key renamed, moved or removed, a default that
  changes the result, a unit or meaning that changes, a check that refuses files that
  were valid. It always comes with a migrator from the previous version.
- **Link with SemVer (ADR 0016):** a new schema version is released in a **minor**
  version of the package, never in a patch, and the package keeps reading every older
  version through the migrators. Dropping the reading of an old version (section 6) is a
  **major** release. So a file valid for 1.x is accepted by every later 1.y.
- A file whose version is newer than the installed Omphys knows is refused with a
  message saying it was written by a newer Omphys (or a newer module) and to upgrade;
  there are no downgrade migrators.

### 2. Migrators: one step each, pure, in the application layer

- A migrator turns a document of version `n` into version `n + 1` and nothing else;
  reading a version-`k` file runs `k→k+1→…→current`. Each step stays small and is
  tested alone; no migrator ever knows about two versions ahead.
- It works on the parsed tree (maps, lists, scalars): it **mutates the mapping in place**
  and returns the notes it wants the user to see ("`mesh.size` moved to
  `mesh.default.size`"). Working in place is what lets the same function run on a plain
  `dict` (in memory) and on a `ruamel.yaml` `CommentedMap` (on disk, comments and order
  kept): replacing a key's value keeps its place, comments stay on the keys that remain.
- Migrators are pure Python and do no I/O, so they could live in the domain; they live
  in **`omphys.application.dto.migration`** because they are about the file format,
  next to the schema they serve (ADR 0004 keeps the format out of the domain). They
  import neither `yaml` nor `ruamel` nor Pydantic: they run *before* the shape check.
- The chain is checked when it is built: one migrator per step, no gap, none from the
  current version or beyond. The step that runs sets `schema_version` itself, so a
  migrator only touches the keys it is about.
- A migrator that cannot decide (a value with two possible meanings) does not guess: it
  leaves the value, adds a note, and the shape check then reports the field as usual.

### 3. Reading: migration in memory, with a warning

`validate`, `run`, `sweep`, `verify`, `preview`, the API and the GUI read through the same
use case: after parsing and before the Pydantic check, the document is migrated in
memory. Each migration adds a **warning** (not a problem) located at `schema_version`:
"written for schema version 1, read as version 2; run `omphys migrate <file>` to update
it", plus the migrator's notes. The run manifest records the version read and the
version used. Line numbers in later messages refer to the file as written: migrators
keep the line marks of the keys they move when the reader provides them.

### 4. Writing: `omphys migrate model.yaml`

- Reads the file with `ruamel.yaml` round-trip, runs the same chain on the
  `CommentedMap`, validates the result, and writes it back **only if it validates**,
  keeping comments, key order, quoting and blank lines where `ruamel.yaml` allows.
- Options: `--check` (exit 1 if a migration is needed, writes nothing; for CI of user
  repositories), `--diff` (prints a unified diff, writes nothing), `-o out.yaml` (writes
  elsewhere). Without `-o` the original is kept as `model.yaml.bak` by default;
  `--no-backup` skips it.
- Several files at once (`omphys migrate examples/**/*.yaml`); material files likewise
  (their `schema_version` follows the same rules with their own chain).
- `ruamel.yaml` becomes a dependency of the core (infrastructure layer only, imported
  inside the function, as for the other heavy libraries); it is pure Python and is
  already a dependency of the GUI. The application layer keeps reading through the
  `DocumentReader`/`DocumentParser` ports and never imports it.
- The GUI offers the same on opening an old file (one dialog, then the same function). *Changed by
  [ADR 0091](0091-schema-version-2.md) (the author, 2027-01-01): it updates the model without asking, and a line
  over the model says so.*

### 5. Module schema versions

- Each module has its own integer version for the blocks it reads (its physics and
  coupling types, its keys under `discretization`, `equation`, `options`), starting at
  1, raised under the rules of section 1 and released in a minor version of the module.
- The module's manifest declares it (`ModuleManifest.schema_version: int = 1`, a
  compatible addition) and the module publishes its migrators through an entry point
  group `omphys.migrations`, one entry per module name pointing to a tuple of
  migrators. The core builds one chain per module with the same registry and checks it
  (gap, duplicate) at `omphys modules`, like the rest of the manifest.
- A model records a module's version only when it is not 1: an optional top-level map
  `schemas: {<module>: <version>}` (absent means 1 for every module), added to the core
  schema as a compatible change when the first module reaches version 2. `omphys
  migrate` writes it. A module migrator receives the whole document but may only change
  the blocks whose `type` belongs to it; the core runs its own chain first, then each
  module's.
- A file that names a module version newer than the installed module is refused, naming
  the module and the version needed.

### 6. Tests

- Every migrator carries **examples**: pairs (before, after) of small documents. A
  shared test helper applies each migrator to a copy of each "before" and compares with
  "after"; the core and every module call it in their unit tests, so a migrator without
  examples fails review.
- One round-trip test per new version: a commented file at version `n` goes through
  `omphys migrate`, the result validates, every comment is still in the text and the key
  order of untouched blocks is the same.
- The example models in `examples/` and `docs/` are migrated in the same pull request
  that raises a version (the docs test already validates them), and one old file per
  past version is kept under `core/tests/` as a fixture that must still be read.

### 7. Deprecation

- A version stays readable for at least the whole major series in which it was
  superseded, and for at least 12 months; reading it warns (section 3).
- Removing the reading of an old version is a major release, announced in the
  CHANGELOG of the previous minor release ("Deprecated") with the command to update.
- Within one schema version a key may be marked deprecated (accepted, with a warning
  naming its replacement) before the version that removes it; that is a compatible
  change. The removal is then the incompatible change, with its migrator.

### 8. What exists now

Only version 1 exists, so there is no migrator. The registry and its checks (chain
building, newer-than-known refusal, the examples helper) are in
`omphys.application.dto.migration` with unit tests, ready for the first one. Wiring the
warning into `validate_model`, the `omphys migrate` command, the manifest field and the
module entry point group are added with the first migrator, when there is something to
test end to end.

**Changed on 2026-12-26 (Jânio):** the wiring was brought forward, before the first migrator.
There is still only version 1 and no migrator: the chains in production are empty, and the
tests run everything end to end with a version 2 that exists only in them. What is in place:

- Reading: `MigratingReader` wraps the YAML reader, so every use case (and the GUI, through the
  API) migrates in memory. A model's warnings are in its report; a library material has no report
  of its own, so it warns with a Python `UserWarning`.
- `omphys migrate` and `omphys run --strict`, which also refuses a material file of an older
  version. After the rewrite the file is parsed again and must have exactly the values of the
  migration in memory, or it is not written. An existing `.bak` stops the command.
- Manifest: `model.schema_version: {read, used}`, and `model.schemas` for modules that migrate.
- Modules: `ModuleManifest.schema_version`, the `omphys.migrations` group (checked by `omphys
  modules`) and the `schemas:` map, accepted from now on (section 5 had it wait for the first
  module at version 2) so that this release already explains a file that needs a newer module.
- Lines (section 3): migrators do not carry line marks. A key that a migrator moved is located at
  its closest parent in the file as written.
- `rename_key` renames a key in its place with its comment, which `pop` and set would lose.

Left for the first real version: the GUI's dialog on opening an old file (section 4). That version is the 2
of [ADR 0091](0091-schema-version-2.md), which has a line over the model in place of the dialog, and changes
section 5: a file of version 2 implies the version of a module that was released with it.

## Alternatives considered

- **No versions, only compatible changes forever:** the format would accumulate dead
  keys and ambiguous defaults; RNF-10 asks for migration.
- **One migrator from every old version straight to the current one:** n² functions as
  versions accumulate; the chain keeps each step small and tested once.
- **Migrate the Pydantic objects (`model_validator(mode="before")`):** ties migration to
  the current classes, loses the comments and cannot rewrite the file.
- **Migrators in the domain:** they are about the file format, which ADR 0004 keeps in
  the application layer; the domain does not know `schema_version`.
- **A single version for the core and all modules:** a third-party module could not
  change its blocks without a core release, and the core would have to know the modules'
  formats (forbidden by rule 2 of `CLAUDE.md`).
- **Rewrite files silently on read:** surprising, breaks files under version control and
  read-only installs; reading stays in memory and the rewrite is an explicit command.

## Consequences

- Changing the format is now a deliberate act with a fixed cost: decide compatible or
  not, and if not, write a migrator with examples and migrate the shipped examples.
- Old files keep working for at least a major series, with a warning that says how to
  update them; user comments survive the update.
- `ruamel.yaml` joins the core's dependencies when `omphys migrate` lands.
- Module authors get one more manifest field and one entry point group to know.

## Answers (Jânio, 2026-12-14: *"pode seguir com as quatro sugestões"*)

1. `omphys migrate` keeps `model.yaml.bak` by default; `--no-backup` writes in place
   without it.
2. Support window: an older schema version is read for the whole major series and for at
   least 12 months after it is superseded (section 7).
3. The top-level map of module versions is named `schemas:` (section 5).
4. `omphys run --strict` (optional) refuses a file that needs migration; without it, the
   file is migrated in memory with a warning (section 3).

## Answers of the author on the wiring (2026-12-26)

Jânio, 2026-12-26: "aceito as escolhas do .xdmf, do omphys migrate e do FreeCAD". The choices
of #453 stay as made; besides those of the note of 2026-12-26 above: `-o` replaces an existing
file; `--diff` alone exits with 0 and `--check` with 1; a comment that belonged to a removed key is
reported.
