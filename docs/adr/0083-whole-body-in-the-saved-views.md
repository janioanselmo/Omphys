# ADR 0083: A saved view of an axisymmetric result may show the whole body

- **Status:** Accepted (by the author, 2026-12-31)
- **Date:** 2026-12-30
- **Ticket:** `STABLE_RELEASE` (1.7: results)
- **Relates to:** ADR 0076 (saved views), ADR 0082 (animation in the saved views), ADR 0056 (versions of the schema)

## Context

An axisymmetric model solves half a section. The results can now be shown as that section, as the section with its mirror
image, and as the whole body: the section turned about its axis by 270 degrees, with a quarter left out to see inside.
Nothing new is computed, so readings, saved files and the report stay on the section.

A saved view (ADR 0076) has no place for this choice. Today, *Save view...* on a whole body keeps the section, with the
rest of the view, and without its point of view, which would fit nothing.

## Decision (proposed)

A `picture` takes an optional `body`: `mirrored` or `turned`. Without it the view is of the section, as now.

```yaml
views:
  The cup after 12 minutes: {type: picture, field: temperature, time: 12 min, body: turned}
```

- Only in a model whose geometry has `space: 2d_axisymmetric`; elsewhere the check of the model says that there is
  nothing to turn.
- Not together with `cut`: the window offers one or the other.
- The `camera` is measured from the centre of the body shown, in its diagonals.
- The report draws the view as it is saved.

The block stays an addition to `schema_version: 1`, out of the fingerprint of the model.

## Alternatives considered

- **Two more types of `cut`** (`cut: {type: turned}`). It is one list in the window, but a cut in the file is a plane, with a
  normal and a position, and these two have neither.
- **Always open an axisymmetric result as the whole body.** The section shows every value at once and with its exact place;
  a body hides part of itself.
- **The angle as a number** (`body: 270`). A quarter left out shows both the inside and the outside. A number can come later.

## Consequences

- Views of older files open as before.
- A version whose schema does not have this key refuses a model that uses it, as any key it does not know.
- Until this is accepted, a view keeps the section and the user chooses the body again.
