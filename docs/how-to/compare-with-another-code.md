# Compare a result with another code

This page says how to set up a cross-comparison between Omphys and another
finite-element code (COMSOL Multiphysics, ANSYS, Abaqus…), so that a difference
between the two means something. The first case planned is a heat-transfer model
from COMSOL (phase 1, task 11).

A comparison is only fair when both codes solve **the same problem** (geometry,
materials, conditions, time span) **to a known accuracy**. Most disagreements
between codes are differences in the problem or discretisation error, not bugs; the
steps below remove both before the numbers are compared.

## 1. What to bring from the other code

Keep the original files untouched in `benchmarks/validation/<case>/reference/`.

| Item | Why | Example (COMSOL) |
| --- | --- | --- |
| The model file and a full report | Every setting, including defaults one forgets | the `.mph` file and a report (*Report* node, "complete" level) as PDF or HTML |
| Geometry | The same shape, to the micrometre | STEP export of the geometry, if the licence has a CAD export; otherwise the dimensions written down |
| Material data with units | Constant or tabulated values as entered | the material nodes in the report |
| Boundary conditions and sources | Kind, value, unit, on which faces | the physics nodes in the report, with a picture naming each face |
| Discretisation | The element degree changes the answer | element order of the temperature (for COMSOL heat transfer this is a setting of the physics, *Discretization*) and mesh statistics (number of elements, minimum and maximum size) |
| Solver and time stepping | Tolerances and the time scheme | relative tolerance; for transient studies the time-stepping method and the output times |
| Results to compare | Numbers, not pictures | see section 3 |

Write the case down in `README.md` of the case folder (template in
`benchmarks/validation/README.md`).

## 2. Build the same problem in Omphys

1. Geometry: import the STEP file (`geometry.source.cad`) and check the report of
   regions and boundaries (`omphys cad FILE`) against the other code's selections; or
   build it from primitives when it is simple.
2. Materials and conditions: one entry for each, with the units as given; time or
   space variations as expressions or tables.
3. Discretisation: use the same element degree as the other code.
4. Run `omphys validate`, then `omphys run`.

## 3. What to compare

Compare quantities that both codes compute the same way:

- **Point values**: the field at a few named points (centre, a corner, a sensor).
- **Cut lines**: the field along a straight line, as a table of (position, value).
- **Integrals**: the heat flow through each boundary and the energy balance. Omphys
  writes them in `manifest.json` (`boundary_quantities`).
- **Extremes**: minimum and maximum of the field, and where they occur.
- **Transient studies**: the same quantities at the same output times.

From the other code, export these as text tables (CSV or plain text with a header),
with units in the header.

## 4. Separate discretisation error from real differences

1. Refine the mesh in **both** codes (at least three meshes, each about twice as fine
   as the previous one) and check that each quantity converges.
2. Compare the converged values, or the values on meshes of similar size with the same
   element degree.
3. For transient studies, also reduce the time step (or tolerance) in both codes; the
   time schemes differ (Omphys uses the θ scheme with a fixed step; other codes often
   use variable-order, variable-step methods).

Accept the comparison when the difference is smaller than the discretisation error
estimated from the refinement, and record the tolerance and the evidence in the case's
`README.md`.

## 5. Record the case

A finished case is a folder `benchmarks/validation/<case>/` with `model.yaml`,
`reference/` (the other code's files and tables), `README.md` (origin, settings,
tolerance, result) and the comparison script, so that the comparison can be run again
after each release.
