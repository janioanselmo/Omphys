# Update files of an older schema version

Every model and material file says the version of the format it was written for
(`schema_version`). The version rises only when a change would break existing files
([ADR 0056](../adr/0056-model-schema-versions-and-migration.md)). **Only version 1 exists
today**: every file is current and there is nothing to update.

When a new version comes, older files keep working: they are read as the new version, in
memory, and `omphys validate` and `omphys run` warn and name the command that updates them.
`omphys run --strict` refuses them instead, so that a run never depends on a migration;
`manifest.json` records the version read and the one used (`model.schema_version`).

To see what would change, and then to change it:

```bash
omphys migrate --diff model.yaml
omphys migrate model.yaml
```

- Comments, key order, quotes, indentation, line ends (LF or CRLF) and the encoding stay. A list
  folded over several lines is joined into one. A comment that belonged to a removed key is
  printed as `comment not kept`.
- The file is written only if the result validates; add `-m <folder>` if the model uses a
  material library that is not beside it.
- The original stays as `model.yaml.bak`. If that file exists, nothing is written: move it
  away, or give `--no-backup` when the file is under version control. `-o new.yaml` writes a new
  file, replacing one of that name, and leaves the original.
- Several files go in one command: `omphys migrate models/*.yaml data/materials/*/*.yaml`.

In the CI of a repository of models, `omphys migrate --check models/*.yaml` writes nothing and
exits with 1 while a file needs updating.

A file written by a newer Omphys, or a newer module, is refused with a message that says which one
to upgrade; there is no way back to an older version.
