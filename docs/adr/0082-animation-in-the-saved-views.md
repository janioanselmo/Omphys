# ADR 0082: A saved view also keeps how fast it plays

- **Status:** Accepted (by the author, 2026-12-31)
- **Date:** 2026-12-30
- **Ticket:** `STABLE_RELEASE` (1.7: cuts and animation in the saved views)
- **Relates to:** ADR 0076 (saved views), ADR 0056 (versions of the schema)

## Context

For 1.7 the saved views are to keep the cut and the animation. ADR 0076 already keeps the whole cut: its type, its
normal and its position, as a fraction of the geometry. Of the animation it keeps *Same colours at all steps* in a
picture, but not the speed, which went back to that of the moment.

A line plot plays too, and keeps `same_colours` as a picture does (ADR 0076).

## Decision

- `picture` and `line` take an optional `pictures_per_second`, from 1 to 30. Without it the speed is 10, that of a window
  just opened, and nothing is written.
- A view opens **still**, at its instant. It does not start to play by itself.

```yaml
views:
  The wall warms up: {type: picture, field: temperature, same_colours: true, pictures_per_second: 20}
```

The block stays an addition to `schema_version: 1`, out of the fingerprint of the model (ADR 0076).

## Alternatives considered

- **Leave the speed out.** Nothing new in the file, but the user sets it again each time.
- **Keep the speed on the computer**, as the units. It would not go with the model, and a slow and a fast view could not
  be in the same one.
- **Start to play when the view is chosen.** A large model reads all its steps first, and one goes through the list of
  views to look at them. *Play* is a click away.
- **Keep the settings of the video too** (format, size, steps). They are of a file to save, not of what is shown.

## Consequences

- Views of older files open as before; choosing one sets the speed to 10.
- A version whose schema does not have this key (1.6.0) refuses a model that uses it, as with any key it does not know. It is
  written only when it is not the default, so most views stay readable there. Taking the key out is enough.
