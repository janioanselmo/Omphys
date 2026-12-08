# Validation cases (cross-comparison with other codes and experiments)

How to set up a comparison: `docs/how-to/compare-with-another-code.md`.

Each case is a folder `<name>/` with `model.yaml`, `reference/` (original files and
exported tables, untouched), a comparison script and a `README.md` that follows this
template:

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
