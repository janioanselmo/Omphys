# ADR 0090: A property given by an expression is checked against its least value in the solution

- **Status:** Accepted (pre-approved, 2027-01-01)
- **Date:** 2027-01-01
- **Ticket:** `NEGATIVE_PROPERTY`
- **Relates to:** ADR 0024 (expressions), ADR 0027 (what a module declares), ADR 0086 (checks of a solution)

## Context

`omphys validate` refuses a constant or a table below the `minimum` that a module declares for a property, such
as a negative conductivity. An expression passes, because its value depends on the solution. With
k = (T - 200 K)/100 K in W/(m K), 1 m of wall, 20 W/m² on one side and 300 K on the other, the equation has two
solutions. Newton's method takes the one on the side where it starts:

| Initial temperature | Result at the heated side | Conductivity there |
| --- | --- | --- |
| 300 K | 318.32 K (right) | 1.18 W/(m K) |
| 100 K | 81.68 K | -1.18 W/(m K) |

The second run ended "ok" too, with the heat flows balanced to ±20 W/m², so no other check could tell.

## Decision

**After each solution, and after each accepted time step, the expressions of the properties with a declared
`minimum` are evaluated in the solved fields**, at the nodes of each cell. One that falls below it gives a
warning in the terminal, the manifest, the report and the window, with the property, the material or the source,
the regions, the lowest value, where it is and, in time, when it was and since when.

- **The module declares, the core checks.** Nothing new is asked of a module. A property with no `minimum` (a
  Seebeck coefficient, a thermal expansion, a coefficient of `pde`) is never looked at, and Poisson's ratio has -1.
- **An anisotropic property** is looked at by its principal values: the tensor is positive definite if all are.
- **A coupled group** tells each property once, under the physics that declares it.

**It is a warning, not an error.** To stop a right run is worse than one warning too many (ADR 0086). A right
run may pass through a negative value at the start of a transient, or have it in a corner that does not matter, and no
measure here can tell those from a wrong one.

**A ripple is not told.** With D = D₀ c/c₀, the concentration is below zero at nodes ahead of the front, and D with
it. What matters is how far the *field* is from the values it should have, over its range:

| | One node | A whole cell |
| --- | --- | --- |
| Right: a step at the boundary, Fourier numbers from 1e-6 to 10, 1D to 3D, P1 and P2, two schemes | up to 0.37 | up to 0.073 |
| Wrong: a front that jumps from node to node (c = -0.93, which cannot be negative) | 0.47 and more | none |

So a property below its bound is worked out again with each field that it reads moved up and down by 0.1 of its range,
and told if some whole cell is still below; then by 0.42, and told if some node is. Round-off is 1e-3 of the largest
distance to the bound. An expression of the coordinates or the time has no ripple. Of 78 front runs with four laws
that converged, 53 have a node below by more than that 1e-3, and 2 of them are wrong.

**The values are worked out with numpy**, by walking the expression (`pointwise.py`). To compile an expression took
1 to 9 s each on a busy machine, 48 s in the electroporation of a tumour, as much as a form. The tests compare every function
of the language with the compiled value, on straight and curved cells, to 1e-10.

## Alternatives

- **An error:** see above. It can be added later for one case at a time, if it is proved.
- **To warn of any negative node:** it would have warned in most of the right fronts above (51 of 76).
- **To refuse in `omphys validate`** an expression that may be negative: the range of the field is not known before
  the solution, and a linear law is right over the values it was fitted to.
- **The quadrature points** in place of the nodes: they miss the end of a region, where the lowest value often is.

## Consequences

- No result changes. A model with constants and tables only does no extra work.
- A property that is below only where the field is within 0.1 of its range of a right value is not told.
- Not covered: the parameters of couplings other than the property itself; in an eigenvalue step, a property that reads the field of the modes.
- An expression that reads what the walk does not know is left out, with no warning: none of the language does today.

## Addendum (2027-01-02, `NEGATIVE_BOUNDARY_PARAMETER`)

The same check now also looks at:

- **the greatest value** (`maximum`): a Poisson's ratio above 0.5, an emissivity above 1. The distance to the bound
  takes the other sign, and the rest is the same. A value near the bound but on its right side says nothing;
- **the parameters of boundary conditions and sources** with a `minimum` or a `maximum`, such as a film coefficient,
  a contact resistance or a rate constant. As before, one with no bound (a heat flux, an external
  temperature) is never looked at.

A parameter of a condition counts only at the nodes of its faces: a film coefficient may be negative at the temperatures of
the inside. The ripples of the table above were measured over cells, so the test of the whole cell (0.1) takes the
cell next to the face, and that of one node (0.42) the nodes of the face.

The parameters of couplings (`duty_factor`, the temperature of `reactions`) stay out: they belong to no physics,
and the check follows one physics at a time.
