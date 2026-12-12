# Validation cases (cross-comparison with other codes and experiments)

How to set up a comparison: `docs/how-to/compare-with-another-code.md`. The headline numbers
are checked by `omphys bench --file benchmarks/validation/benchmarks.yaml` (ADR 0047; cases
without their private data are skipped); the full comparisons are the `compare.py` scripts.

| Case | Reference | Question |
| --- | --- | --- |
| [`heat_plate_comsol`](heat_plate_comsol/README.md) | COMSOL 6.4 | Temperatures and boundary heat flows of a steel plate with a heated copper block, stationary and transient |
| [`heat_interface_comsol`](heat_interface_comsol/README.md) | COMSOL 6.4 | The same problem: heat flow through the copper/steel interface (ADR 0020), on both sides |
| [`heat_contact_comsol`](heat_contact_comsol/README.md) | COMSOL 6.4 | The same problem with a contact resistance on the interface (ADR 0020, class 2; COMSOL "Thermal Contact"): contact flow, jump and temperatures, stationary and transient |
| [`petri_electrodes_comsol`](petri_electrodes_comsol/README.md) | COMSOL 6.4 (author's unpublished model; values and results kept out of the repository) | Two electrodes in saline in a Petri dish, DC current, Joule heating, electric physics on part of the regions (ADR 0025); with taped edges (2026-12-12) the Joule power converges in both codes and agrees to 0.01 %, the temperature rise at 20 s to 0.1 % |
| [`pef_flow_chamber_comsol`](pef_flow_chamber_comsol/README.md) | COMSOL 6.4 (author's unpublished model; values and tables kept out of the repository) | Plane flow chamber between parallel-plate electrodes: uniform field, duty-averaged Joule heating, prescribed Poiseuille convection in the `pde` physics; outlet temperatures and energy balance over a sweep of voltages, flow rates and repetition rates |
| [`radiant_oven_comsol`](radiant_oven_comsol/README.md) | COMSOL 6.4 | Temperatures and heat flows of a closed radiant cavity (surface-to-surface radiation, ADR 0022 test 13), stationary |

Each case is a folder `<name>/` with `model.yaml`, `reference/` (original files and
exported tables, untouched), a comparison script and a `README.md` that follows this
template. A case whose reference is private (`petri_electrodes_comsol`,
`pef_flow_chamber_comsol`) keeps no values in git: a model template with every value as a
`$parameter`, a parameter template, and the values in a git-ignored `*.local.yaml`
(results in the README as relative differences only).

```markdown
# <Case name>

- **Reference:** <code and version, or publication>; files in `reference/`.
- **Question:** <what the comparison shows>.

## Problem
Geometry (with a picture naming regions and boundaries), materials (values, units,
source), conditions and sources, study (stationary or transient: span, output times).

## Settings in each code
| | Reference code | Omphys |
|---|---|---|
| Element degree | | |
| Meshes (elements, min/max size) | | |
| Solver tolerance | | |
| Time scheme and step | | |

## Quantities compared
Point values, cut lines, boundary integrals, extremes (with units).

## Result
Table of values on each mesh, converged values, difference, accepted tolerance and why.
```
