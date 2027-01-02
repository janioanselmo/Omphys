# ADR 0091: Version 2 of the model files: solids of degree 2, and angles with their unit

- **Status:** Accepted (by the author, 2027-01-01)
- **Date:** 2027-01-01
- **Tickets:** `V2_SCHEMA_DECISION`, `SOLID_DEGREE_IN_FILES`, `ANGLE_BARE_NUMBER`
- **Applies:** ADR 0056 (versions and migrators), for the first time
- **Amends:** ADR 0056, sections 4 and 5; ADR 0017 (the default degree); ADR 0048 and ADR 0052 (angles)

## Context

Two defaults of the model file gave wrong numbers that nobody asked for (ADR 0086):

- a solid without `discretization.degree` had elements of degree 1. In a beam at the mesh level `normal`
  the deflection was off by 11 %, and in those of ADR 0086 by 37 % to 76 %;
- `angle: 45` was read as 45 rad, which is 2578 degrees.

Version 1.7 only tells of them. Decisions of the author: on 2026-12-31, that in 2.0 the solid has degree 2
and an angle without a unit is an error; on 2027-01-01, that 2.0 raises `schema_version` and the migration
writes the old value in the file, so that no number changes in silence. On the same day he accepted the three
suggestions that the first draft of this text left as questions (Jânio, 2027-01-01: "sim nas três decisões do
formato 2"): `feature_angle` needs its unit too; a new analysis in the FreeCAD add-on starts with degree 2; and the
window updates a model without asking, and says so where it is seen.

## Decision

### Which version rises

ADR 0056 has one version for the core, one for the material files and one for each module, and a version
rises with what its owner reads.

| Scope | Version | Why |
| --- | --- | --- |
| Model files (core) | 1 → 2 | The core reads `orientation` and `rotation`, and now refuses files that were valid |
| Module `solid` | 1 → 2 | The default degree is of its two physics; the core knows no physics (rule 2 of `CLAUDE.md`) |
| Material files | stays at 1 | Their only angle would be an `orientation`, which a library never takes (ADR 0048): nothing changed in them |

### The version of a file implies that of a module

By ADR 0056, section 5, a module that `schemas` does not name is at version 1. Then a new file that
says `schema_version: 2` and nothing else would have solids of degree 1, and everybody would have to write
`schemas: {solid: 2}`.

So a step of a module may say with which version of the core it was released: `Migrator(..., core=2)`.
A file of that version, or a later one, that does not name the module is already past the step. The core
only compares numbers, and still knows no module. What `schemas` names wins. A step without `core` is as
before, which is what a module of a third party, with releases of its own, needs.

### What the migration writes

| Version 1 | Written | Why the value is the same to the last bit |
| --- | --- | --- |
| `45`, `"45"`, `0.7854` | `45 rad`, `0.7854 rad` | The number is written with the digits that read back as itself, and the factor of `rad` is 1 |
| `$tilt`, `$(2*pi/n)`, with a value without a unit | `{expression: tilt}`, `{expression: 2*pi/n}` | It is the same expression, folded by the same code |
| `$turn`, with `turn: 30 deg`; `45 deg`; `pi/4`; `{expression: ...}` | nothing | Their meaning did not change |
| `feature_angle: 40` | `40 deg` | The value is now read straight in radians, which for a whole or decimal number of degrees is `number*(pi/180)`, as before |
| `feature_angle: $n`, `$(2*n)`, with a number in degrees | `{expression: n*(pi/180)}`, `{expression: (2*n)*(pi/180)}` | It is the same product |
| `feature_angle: $(pi/4)` | nothing | It was refused, as a number in radians where degrees were read, and still is |
| A solid without a degree | `discretization: {degree: 1}`, after its `type` | It is the degree that it had |

A parameter stays a parameter, so a sweep goes on. `$(2*pi/n*1[rad])` would not do: a factor pi cancels the angle in
the calculations of the parameters. The rotation of periodic sides therefore takes an expression too, which must
be a constant.

A note says each value that was written. For an angle it has the degrees, so that `45 rad (2578.31 deg)` is
seen for what it is.

### What an angle is now

A number alone is refused, zero and the result of a `$(...)` included. An expression is a number in radians
by definition, as the result of `atan2`, and stays. The `feature_angle` of
an STL file follows the same rule (Jânio, 2027-01-01): a number alone, which was in degrees there and in radians
elsewhere, is refused.

A `feature_angle` that had its unit, `12 deg`, went to degrees and back; it is now read in radians at once. In
about one number in twenty the last bit of the limit differs. It is only compared with the angle between facets.

### The window

Section 4 of ADR 0056 had a dialog on opening an old file. There is nothing to choose: the forms show the
defaults of the present version, and would say degree 2 of a solid that has 1. So the window brings the model
to the present format when it opens it, without asking, and leaves the file alone until the model is saved (Jânio,
2027-01-01). A line over the model, which does not stop the person, says that it was updated, where saving keeps the
file as it was, and that Omphys 1.x does not open the saved one. It goes when the model is saved, or is closed
by its button. The log has each value written. The copy is `<name>.bak`, or `<name>.2.bak` and so on if
that name holds another text, so that what the line says is always true.

### The FreeCAD add-on

It writes version 2, with the degree of a solid always written: its `ElementDegree`. That of a new
solver object is 2, for every physics, and a saved document keeps its own (Jânio, 2027-01-01); one from before that
property has 1, as it had. An Omphys 1.x refuses those files and asks to be updated; the add-on and the
engine already have to be of the same version.

## Alternatives considered

- **Only the version of the core.** Its migrator would have to know the names of the physics of a module.
- **Only that of the module, and a warning for the angles.** An incompatible change without a version is
  what ADR 0056 is against.
- **The migration writes degree 2.** Better results, and other numbers in files that nobody touched.
- **To raise the material files too**, for one number everywhere: every library of a user would warn
  at each reading, about nothing.
- **To refuse the angles only where they look like degrees**, as the warning of 1.7 did: `1.5` was not seen.

## Consequences

- Every file of 1.x warns until `omphys migrate` updates it, also one without solids or angles.
- Omphys 1.x does not read a file of version 2.
- A solid of a new file costs more: about 4 times the unknowns in 2D and 7 in 3D, on the same mesh.
- `ExtraYaml` of the FreeCAD add-on is of version 2: a solid *added* there without a degree has 2.
- Python code that builds a `PhysicsSetup` without a `Discretization` still gets degree 1: the
  default is of the files.
- A migration changes what the manifest says of the model, so a sweep begun by 1.x is not resumed, but solved again.
