# ADR 0019: Probes are declared at the top level of the model and sampled on every solved field

- **Status:** Accepted (Jânio, 2026-12-08), as proposed
- **Date:** 2026-12-08

## Context

Comparing Omphys with another code (task 11, the reference-solution benchmark) or with a
measurement needs the value of a field at given points and along lines, at
given instants. Until now this meant opening the XDMF or VTX files in a
viewer, or writing a script against dolfinx. Commercial multiphysics suites offer
probes and cut points/lines for this. Four questions: where the probes live in the
model file, which fields and instants they sample, how they are evaluated in
parallel, and in which files the values go.

## Decision

1. **Model file, top level:** an optional `probes` mapping, name to a `point`
   or a `line` (`from`, `to`, `points >= 2`), with length coordinates:

   ```yaml
   probes:
     copper_centre: {point: [10 mm, 10 mm, 5 mm]}
     centre_line: {line: {from: [0 mm, 25 mm, 5 mm], to: [100 mm, 25 mm, 5 mm], points: 101}}
   ```

   Still `schema_version: 1` (the key is optional). Probes are geometry-level
   entities, like boundaries, not part of a study: every field solved in every
   step is sampled on every probe.

2. **Domain:** `PointProbe` and `LineProbe` in `domain/results` (coordinates
   as `Quantity`, lengths, in m), a `probes` tuple on `SimulationModel`, which
   checks unique names, one coordinate per coordinate of the space and
   `r >= 0` on axisymmetric models, located at `probes.<name>.point|line`.
   `omphys validate` reports a coordinate that is not a length at its own index
   (`probes.<name>.point[1]`). Whether a point is in the mesh is checked by the
   backend, before solving.

3. **Instants:** the instants the field is written to XDMF (start, every
   `output_every` steps, end of a transient step; the time of a stationary
   step).

4. **Evaluation (FEniCSx backend):** the points are located once per run with
   `bb_tree` on the owned cells, `compute_collisions_points` and
   `compute_colliding_cells`; each point is assigned to the lowest rank that
   owns a cell containing it (`MPI_Allreduce` with `MIN`), so a point on a
   partition boundary is counted once. A point that no rank finds stops the
   run with the probe's name. Values come from `Function.eval` (the solution's
   own element, any degree) and are gathered on every process.

5. **Output:** one CSV file per field written, `<stem>_probes.csv` next to
   `<stem>.xdmf`, in long format (`time [s],probe,index,<coordinates> [m],<field>
   [unit]`), SI values with every digit, written by rank 0 only. The manifest
   gets a `probes` list with each field on each probe at the last instant (a
   point's `value`, a line's `min` and `max`) and the CLI prints it.

## Alternatives considered

- **Probes per study or per step:** more control (sample only some steps),
  but every case so far wants the same points for every step, and a step-level
  list would repeat them. A study-level filter can be added later without
  breaking this format.
- **One CSV per probe, or wide format (one column per point):** a CSV per
  field keeps the files next to the XDMF they belong to; the long format holds
  points and lines of any size in the same table and reads directly into
  pandas, and adding probes does not change the columns.
- **Interpolating from the XDMF nodes:** loses the higher-order part of P2/P3
  fields; `Function.eval` gives the value of the solution itself.
- **Evaluate on every rank and keep the first finite value:** the same result,
  but every rank would evaluate shared points; the ownership pass is cheap and
  done once.

## Consequences

- `compare.py` of the reference-solution benchmark reads the CSV instead of dolfinx files.
- Derived quantities at probes (gradients, fluxes) and probes restricted to some
  fields, steps or instants are not covered; they would extend this format.
- A probe samples every field, also outside the regions of a physics restricted
  to some regions, where the value has no meaning (documented).
- The points are located on the mesh once per run; adaptive meshing would
  have to locate them again.

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
