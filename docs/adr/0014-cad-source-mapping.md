# ADR 0014: CAD sources map solids by name and faces by position, with a mapping report

- **Status:** Accepted (Jânio, 2026-12-08), as proposed
- **Date:** 2026-12-08

## Context

RF-02 and RF-31 ask for STEP, IGES and BREP import that keeps CAD names as
regions and boundaries, with a report of the mapping. ADR 0009 chose Gmsh with
OpenCASCADE and warned that name preservation is the hard part. Testing with
Gmsh 4.15 and OpenCASCADE 8.0 (2026-12-08) showed:

- Solid names survive: Gmsh labels each solid of a STEP file with its product
  path (`Shapes/<assembly>/<n>/<part>`), whose last part is the part name the
  CAD program wrote.
- Face names do not: names written on `ADVANCED_FACE` entities are not
  imported, and most CAD programs do not export face names to STEP anyway.
- `Geometry.OCCTargetUnit = "M"` converts coordinates from the file's unit to
  metres; the setting persists in the OpenCASCADE session of the process, so it
  must be set before every import and export.
- Fragmenting touching solids keeps their names and makes shared faces, which
  a conforming mesh across materials needs.

## Decision

1. `geometry.source.cad` names the file; a CAD mesher (`GmshCadMesher`) builds
   it, chosen by a dispatching `GmshMesher` (primitives stay as they are).
2. **Regions** select solids by CAD name (last label part, or the full label),
   a list of names, or a `box`. Default: the region's own name; a single region
   takes every solid. Every solid must belong to exactly one region.
3. **Boundaries** select outer faces by `plane` or `box` (or by name, for files
   that have face names). Faces between solids are rejected until the physics
   support interior conditions. Unselected faces get the natural condition.
4. Coordinates are converted to metres on import (STEP, IGES: from the file;
   BREP: `unit` is required). Only 3D for now.
5. Touching solids are fragmented; overlapping solids are an error.
6. The **mapping report** (file SHA-256; per region and boundary: selector,
   CAD names, count, volume or area; unselected outer faces) goes into
   `MeshedGeometry.report`, then into the run manifest under `geometry`, and
   `omphys run` prints it. `omphys cad FILE` lists solids and faces (names,
   sizes, bounding boxes) to help write the selectors.
7. Errors found while building on rank 0 are broadcast, so that every MPI
   process fails with the same message instead of waiting forever.

## Notes

- 2026-12-08 (Gmsh mesh files): `geometry.source.mesh` reads a ready-made
  `.msh` file (`GmshMeshFileReader`), the route mentioned under "Alternatives"
  for RF-02's mesh import. There the physical groups carry names, so regions
  and boundaries are selected by group name (default: the region's own name),
  with an optional `unit`. The same rules hold: every cell in a region,
  boundaries on the outer surface (checked on the distributed mesh), errors
  shared by every MPI process, mapping report in the manifest. It works in 1D,
  2D, 2D axisymmetric and 3D.
- 2026-12-08 (2D sections): in `2d` and `2d_axisymmetric` the CAD file holds
  planar faces in z = 0. Named faces (or a `box` with two coordinates per
  corner) make the regions, and outer edges make the boundaries, selected with
  `line` (axes `x`/`y`, or `r`/`z` when axisymmetric) or `box`. Faces off
  z = 0, solids in a 2D model, a file of faces in a 3D model and r < 0 are
  errors; the other rules are those of 3D (fragmenting, no overlap, every face
  in one region, only outer edges as boundaries, errors on all ranks). The
  report gives `faces`/`area_m2`, `edges`/`length_m` and
  `unselected_outer_edges`.
- 2026-12-08 (STL files): `geometry.source.cad` also takes STL files (`.stl`,
  ASCII or binary, one or a list), recognised by the suffix; `unit` is
  required (STL carries none) and only `space: 3d` is accepted. Omphys reads
  the facets itself, merges vertices and checks each solid before Gmsh sees it:
  closed, manifold, orientable, not crossing itself or another solid, not
  inside another (cavities are not supported); errors are shared by every MPI
  process. Each closed shell is a solid named after its ASCII `solid` block
  (else the file stem); touching solids must share identical facets, which
  become their common face. Gmsh groups the facets into faces by
  `feature_angle` (default 40 deg), builds a parametrisation and meshes a
  volume per shell; `mesh.max_size` applies. Regions select solids by name or
  `box`, boundaries select outer faces by `plane` or `box` (STL faces have no
  names). The geometry is faceted: planar faces are exact.

## Alternatives considered

- **Face names only:** most STEP files would be unusable.
- **Entity tags (`faces: [3, 7]`):** tags change whenever the CAD model
  changes; the position of a face changes less often and reads better.
- **Physical groups made in Gmsh's GUI and saved as `.msh`:** useful, and the
  natural route for RF-02's mesh import, but it moves the mapping out of the
  model file.
- **FreeCAD as the reader:** keeps more names (labels, groups) but is heavy
  and optional (ADR 0009); it stays the planned `.FCStd` adapter.

## Consequences

- A model is tied to the CAD file's coordinates: moving the part in CAD may
  break `plane` and `box` selectors; the report and the clear errors (no face
  matched, face shared by two boundaries, solid without region) make that
  visible.
- `geometry.source` now has two shapes (`primitive` or `cad`); `omphys
  validate` still does not read it (the mesher checks it when running).
- Interior boundaries (contact resistance, thin layers) need a later decision
  on interior-facet integrals.
