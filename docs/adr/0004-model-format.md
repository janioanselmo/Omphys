# ADR 0004: YAML model files validated by Pydantic v2

- **Status:** Accepted (author's decision, 2026-12-08)
- **Date:** 2026-12-06

## Context

Users describe problems without writing code. The file must be readable, allow
comments, give precise error messages and evolve without breaking old models.

## Decision

Models are YAML files with a mandatory `schema_version`. The schema is a set of
Pydantic v2 models in `omphys.application.dto`, converted into domain objects by
the use cases. A JSON Schema is generated for editor autocompletion.

## Alternatives considered

- JSON: no comments, noisy for humans.
- TOML: awkward for deep nesting (physics → boundaries → conditions).
- A custom DSL: maximum expressiveness, high maintenance and learning cost.

## Consequences

Errors point to file, line and field (RNF-11). Schema changes need a migration
from the previous `schema_version` (RNF-10). Pydantic stays out of the domain.

## Notes

- 2026-12-09 (ADR 0028 PR 2): steps of type `eigenfrequency` and `eigenvalue`
  (`modes`, `around`, `normalization`, `physics`, `solver`) are added to
  `schema_version: 1`; additions only, no migration.
- 2026-12-09 (ADR 0031): the optional top-level blocks `parameters` and `sweep`, and
  values written `$name` or `$(expression)`, are added to `schema_version: 1`;
  additions only, no migration.
- 2026-12-26: the material library of `library:` goes inside the `omphys` package, so an
  installation has it. The files stay once in the repository, in `data/materials`; a build hook
  (`core/hatch_build.py`) puts them in the source distribution and the wheel, as
  `omphys/data/materials`, and an editable install reads them from the checkout. They are
  searched last, after the folders given, those of the model and those of the current folder: a
  user's file wins. The manifest names the file of each one (`library_materials`).
- 2026-12-29 (ADR 0075): the optional key `mesh.level` is added to `schema_version: 1`; an
  addition only, no migration.
- 2026-12-29 (ADR 0076): the optional top-level block `views`, the named views of the results,
  is added to `schema_version: 1`; an addition only, no migration. The engine does not use it, and
  it is not part of the model's fingerprint.
