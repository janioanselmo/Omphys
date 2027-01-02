# Update files of an older schema version

Every model and material file says the version of the format it was written for
(`schema_version`). The version rises only when a change would break existing files
([ADR 0056](../adr/0056-model-schema-versions-and-migration.md)). Model files are at version 2, since
Omphys 2.0; material files are still at version 1.

Older files keep working, **with the same results**: they are read as the present version, in
memory, and `omphys validate` and `omphys run` warn, say what was read and name the command that
updates them. `omphys run --strict` refuses them instead, so that a run never depends on a migration;
`manifest.json` records the version read and the one used (`model.schema_version`).

## What changed in version 2

| In a file | Version 1 (Omphys 1.x) | Version 2 | What `omphys migrate` writes |
| --- | --- | --- | --- |
| A solid without `discretization.degree` | degree 1, too stiff where it bends | degree 2 | `discretization: {degree: 1}` |
| An angle without a unit (`orientation`, and `rotation` of periodic sides) | read in radians | refused | `45 rad` for `45` |
| The same, from the parameters: `$tilt`, `$(2*pi/n)` | read in radians | refused | `{expression: tilt}`, `{expression: 2*pi/n}` |
| A `feature_angle` of an STL file without a unit | read in degrees | refused | `40 deg` for `40`, `{expression: n*(pi/180)}` for `$n` |

The migration writes what the file meant, not what it may have wanted to say. After it, look at two things:

- `45 rad` where you meant `45 deg`: the result was wrong before too. Correct the unit.
- `discretization: {degree: 1}` in a body that bends: take it out, or write 2, for a better result, and expect
  other numbers.

Do not change `schema_version` by hand: that gives an old file the new defaults. A file written for
version 2 is not read by Omphys 1.x.

The window brings an older model to the present version when it opens it, and a line over the model
says so; what was written is in the log. The file changes only when you save, or run, and is then kept as it was
in `model.yaml.bak` (`model.yaml.2.bak` if that one holds another text).

If the model has a physics or a coupling of a module that is not installed beside the window, the
window leaves it in version 1 and says which module type is missing: what version 2 changes there is
known only by that module. Install it and open the model again.

A text of version 1 that you paste in the YAML tab, or put right there, is brought to version 2 as soon as it
has no errors. Undo takes back the edit and the update together.

The `ExtraYaml` of the solver object of a FreeCAD document is not migrated: the add-on writes version 2,
and the text goes into it as it is. A solid that `ExtraYaml` adds without `discretization.degree`
had degree 1 in Omphys 1.x and has degree 2 now, so its results change. *Prepare* warns of it: write
`discretization: {degree: 1}` in that solid for the results of before. An angle there without a unit is refused.

## Update the files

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
