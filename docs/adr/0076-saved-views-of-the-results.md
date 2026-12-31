# ADR 0076: Named views of the results are kept in the model file, in an optional block `views`

- **Status:** Accepted (author, 2026-12-29: the views stay in the model file)
- **Date:** 2026-12-29
- **Ticket:** `GUI_SAVED_PLOTS`
- **Relates to:** ADR 0004 (model file), ADR 0036 (interface, §7: results), ADR 0056 (versions of
  the schema), ADR 0031 (sweeps, which reuse finished points)

## Context

The interface shows one thing of the results at a time: a coloured field, a cut, a plot over a line,
the probes or a table. Choosing another loses the first one, and after each run the choices are made
again. The author asked, for 1.6.0, for several views with a name, listed in the step *Results* and
drawn again after every run, simplicity first (Jânio, 2026-12-29). The report (`GUI_REPORT`) is to
use the same views.

What a view is: *what to look at and how* (field, instant, cut, line, point of view), never
the values. So it can be drawn from any results of the model.

The question is where it is kept.

## Decision

In the **model file**, in an optional block at the top level, from name to view:

```yaml
views:
  Hot corner: {type: picture, field: temperature, cut: {type: clip, normal: y}}
  Through the wall: {type: line, field: temperature, along: x}
```

There are four types: `picture`, `line`, `probes` and `table`.

- The block is an addition to `schema_version: 1` (ADR 0056): files without it are as before, and there
  is no migration.
- The **engine checks its shape and otherwise ignores it**. It does not check that a field or a
  probe exists: the results tell, and the interface says what is missing.
- It is **left out of the fingerprint** of the model. A view changes no number, so saving one does
  not make the finished points of a sweep or of a study stale.
- Only what differs from the default is written: without `time` it is the last instant, without `mode`
  the first one, without `component` the magnitude. `study` and `step` are written only when
  two steps have the same field.
- The point of view is kept in lengths of the geometry's diagonal, from its centre, and only when it was moved.
- Renaming a physics, a study or a probe in the interface renames it in the views.

In the interface the views are entries of the model tree, in the step *Results*: the tree already
renames, removes, moves and undoes. One button, *Save view...*, is new beside the results. A view
that these results cannot show stays in the list and says what is missing.

- A `picture` may also have `streamlines` and `equal_values` (how many): both are optional, so
  a view without them is as before.
- Note of 2026-12-30: ADR 0082 (proposed) adds the speed of the animation.

## Alternatives considered

- **A file beside the model** (`model.views.yaml`). The model file would not change, and older
  versions would still read it. But a second file is lost when the model is sent by mail, copied or
  renamed; renaming a physics or undoing would have to keep two files in step; and the beginner
  has to know that it exists.
- **The results folder.** The next run writes there again, and a view has to outlive the run.
- **The settings of the user.** They do not go with the model to another person or machine, and
  the report could not read them on a server.

## Consequences

What the choice costs:

- **Omphys 1.5.0 and older refuse a file with `views`**, as they refuse any key they do not know. The
  same happens when the interface is newer than the engine it uses. Taking the block out is enough.
- Saving a view changes the model file: it asks to be saved, and appears in the history of a repository.
- A mistake typed by hand in `views` stops a run, like a mistake in any other block.
- The names in a view (field, physics, study, probe) are not checked by `omphys validate`.

What it gives: one file has everything; undo, comments, renaming and the YAML tab work as for the
rest of the model; and a program without a window (`omphys report`) can read the views.
