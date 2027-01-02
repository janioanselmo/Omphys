# ADR 0093: The mean, the extremes and the integral of a field on a boundary

- **Status:** Accepted (Jânio, 2027-01-01)
- **Date:** 2027-01-01
- **Ticket:** `FACE_TOTALS`
- **Relates to:** ADR 0020 (faces between regions), ADR 0025 (physics on part of the regions), ADR 0041 (region
  integrals), ADR 0092 (totals on a boundary)

## Context

The mean temperature of a face, its hottest point or the largest field at an electrode are common questions. The
results had them for regions only (`output.region_integrals`), and a probe samples points, not a face.

## Decision

**`output.boundary_integrals` is `output.region_integrals` for boundaries**, with the same keys (`expression`,
`operation`, `physics`, `points_degree`), units, instants and columns of the CSV file, and `boundaries` in the place of
`regions`.

- **Each boundary on its own, then all of them together** (`boundary: null`). They go to `boundary_quantities` of the
  manifest, so the tables, reports, sweeps and expected values that read it take them too, and every instant to
  `<stem>_boundary_integrals.csv`.
- **`boundaries` is required.** A region integral may leave its regions out, because "everywhere" is a common wish; the
  mean over the whole skin of a model seldom is.
- **Every face is read from one cell, and nothing is averaged.** On an interface between two regions of the physics
  `side` names the region whose cells give the values, and it is required there: a gradient has two values, and so does
  a field that a contact breaks. Asking for it always, also for a continuous temperature, keeps one rule that does not
  depend on the expression.
- **On an outer boundary `side` keeps only the part on that region**, so the surface of one body, inner faces included,
  is one integral.
- **`max` and `min` are at the points of a Lagrange element on each face of the mesh**: its vertices with
  `points_degree: 1`, and the middles of its edges too with 2; 0 is the middle of the face. The default is the degree of
  the field, whose nodes on the face they then are. The true extreme may lie between the points.
- **With the revolution** on axisymmetric models, as the other integrals. A mean on the axis is refused: it has no area.
- **An integral and a region integral do not share a name**, as the results tell them by it.
  Nor may it have the name of a quantity that the physics reports on its boundaries: in a sweep one would take
  the place of the other. Each physics declares those names, and a test compares them with its runs.
- **Refused:** a physics solved on its own whose field jumps on a contact. In a coupled group it works.

This only adds to the model file, so its version does not change.

## Alternatives considered

- **`boundaries` in a region integral:** a key that excludes another, which neither the schema nor the forms can say.
- **A mean of both sides on an interface**, or the first region by default: a number that looks right and is not what
  was asked for.
- **Require `side` only if the expression reads a gradient:** the mixed formulation and the contacts have fields that
  jump too, so the rule would depend on options elsewhere in the model.

## Consequences

- Only what an expression can read is available: a derived field, as the von Mises stress, is not, here or in a region.
- In large displacements the face is that of the body before it deforms.
