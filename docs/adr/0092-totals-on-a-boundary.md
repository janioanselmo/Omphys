# ADR 0092: A total force, power or current on a boundary

- **Status:** Accepted (Jânio, 2027-01-01)
- **Date:** 2027-01-01
- **Ticket:** `FACE_TOTALS`
- **Relates to:** ADR 0020 (faces between regions), ADR 0025 (physics on part of the regions), ADR 0073 (texts)

## Context

People know a load as 100 N, a heater as 60 W and a cable as 250 A. The conditions took them per unit area only, so
the area had to be worked out by hand: easy to get wrong on a curved face, on several faces together and on an
axisymmetric model. The results already give the totals back, on every named boundary.

## Decision

**Three new conditions take the total: `total_force` (N, by component), `total_power` (W) and `total_current` (A).**
The core measures the area of the boundaries of the condition, together, and the formulation applies the total divided
by it as the traction, the heat flux or the current density that it already had.

- **The distribution is uniform**, and the texts say so. `total_current` is not an electrode at one unknown
  potential: that is another problem, with another unknown.
- **The area is that of the integral of the load**: on the mesh, with the revolution, over every process and, where a
  contact breaks the field, over both sides. On curved cells it is integrated at the points of the load's own form,
  so that the total is kept although the area itself is not exact. With a convection on the same face the reported
  flow is integrated at more points, and the two agree to about 1e-6 on a very coarse mesh.
- **In plane 2D the value is per metre of depth, in 1D per square metre**, as the totals of the results and the `charge`
  of a floating conductor are. A note of the run says the area and this.
  Accepted by the author on 2027-01-01: for 100 N on a plate 5 mm thick one writes 20 kN, and the help says so.
- **The total may vary in time only.** In space it has no meaning; with a field it would be a feedback on an average.
- **Large displacements:** the area before the body deforms, and a fixed direction, as `traction`.
- **Not with the value per unit area on the same boundary.** A type says of which other one it is the total
  (`total_of`), and the core refuses the two together. This stays generic: the core knows no force nor current.

This only adds to the model file, so its version does not change.

## Alternatives considered

- **A parameter `total` in the conditions that exist:** two parameters of which exactly one is required, which neither
  the schema nor the forms can say, and a search for "force" would still end at a pressure in Pa.
- **Divide when the file is read:** the area is known only on the mesh.
- **Refuse plane 2D, or ask for N/m there:** the unit of a parameter would depend on the space of the model. The other
  totals do not do that.
- **A terminal with a given current and an unknown, uniform potential:** electrostatics has one for a charge
  (ADR 0049), by superposition, which needs a linear problem. Electric currents have none. Left for later.

## Consequences

- A new module gets this with one line in its formulation (`context.spread`).
- On straight cells, a curved face has the area of its facets, and the total is still exact.
- A total on a face between two regions that are both solved (a heater film) is not offered yet:
  `surface_heat_source` takes it per unit area.
