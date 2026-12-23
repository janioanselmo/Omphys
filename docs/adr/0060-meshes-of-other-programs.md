# ADR 0060: Meshes of other programs are read by small readers of our own, not by meshio, and go through Gmsh

- **Status:** Proposed (the ticket names meshio; waiting for the author's answer)
- **Date:** 2026-12-23
- **Ticket:** `MESH_IMPORT_MESHIO`
- **Relates to:** ADR 0050 (third-party tools), ADR 0003 (geometry and mesh), ADR 0014
  (names of a CAD file), ADR 0005 (units)

## Context

Omphys reads ready-made meshes in Gmsh's own format, with the physical groups as regions
and boundaries. People also have meshes in the formats of other programs: Abaqus input
files (`.inp`), Nastran bulk data (`.bdf`, `.nas`), VTK (`.vtk`, `.vtu`) and ANSYS (`.msh`,
`.cdb`). The plan was to read them with [meshio](https://github.com/nschloe/meshio) (MIT).

A wrong region is worse than no reader: the model runs, with the wrong material in some
cells. So the test for a reader is that it never misreads in silence.

### meshio, checked on 2026-12-23

| Item | Found |
| --- | --- |
| Licence | MIT ([LICENSE](https://github.com/nschloe/meshio/blob/main/LICENSE.txt)): class 1 |
| Last release | 5.3.5, 2024-01-31 ([PyPI](https://pypi.org/project/meshio/)), almost three years ago; the last commit on the main branch is of the same day |
| Forks | we found none that has taken over its maintenance |

It does not meet rule 7 of ADR 0050 (a release in the last 12 months). It also misreads in
silence. Measured with 5.3.5:

| File | What meshio returns, with no message |
| --- | --- |
| `.inp`: element 1 in no set, 2 in `left`, 3 and 4 in two blocks with `ELSET=right`, then `*ELSET, ELSET=left` with element 1 | `left` = {1}, `right` = {2, 3}: element 2 changed set, 4 has none |
| `.inp`: a `*SURFACE` of element faces, the usual way to name a boundary | the surface is not there |
| `.bdf`: a tetrahedron in large fields (`CTETRA*`) | the tetrahedron is not there |

From its source, it has no reader of `.cdb`, and the one of ANSYS Fluent's `.msh` does not
return the names of the zones.

### Gmsh, which is already in the stack

Measured with 4.15.2, opening each file with `gmsh.open`:

| Format | Result |
| --- | --- |
| `.inp` | written, not read: `syntax error` |
| `.vtk` | nodes and cells of orders 1 and 2 are right, but the arrays of the cells are lost with no message: a file with materials 1 and 2 gives one entity |
| `.vtu` | `syntax error` |
| `.bdf` | free, small and large fields, orders 1 and 2 and exponents such as `1.5-1` are right, and each entity has the number of the property (PID). Lost with no message: `CTRIAR` and `CPLSTN3` elements, and `INCLUDE`. A grid point in another coordinate system (`CP`) is taken as if it were in the basic one |
| ANSYS Fluent `.msh` | `syntax error` |

## Decision

1. **meshio is not used.**
2. **Our own small readers** for Abaqus and VTK, in `infrastructure/io/meshes/`. They return
   points, simplices and named groups. `infrastructure/gmsh/imported.py` puts them into a
   Gmsh model with physical groups, and everything after that is what a `.msh` file has:
   names, checks, quality, preview, orders 1 and 2, folded cells, MPI.
3. **A declared part of each format.** What a reader does not know and could change the mesh or
   its groups is refused with its line. What says nothing of the mesh is skipped, and listed
   in the run's report. The nodes and elements read are counted against those in the file,
   by a count apart from the reader.
4. **The unit is required** (`geometry.source.unit`) for these files, since none says it.

| Format | Regions | Boundaries | Refused |
| --- | --- | --- | --- |
| Abaqus `.inp` | element sets (`ELSET`) | element sets of facets; `*SURFACE` with `S1` to `S4`, `SPOS` or `SNEG` | elements that are not simplices of order 1 or 2; several parts or instances, or one that is moved; data in other files; any keyword not in the list of the reader |
| VTK `.vtk`, `.vtu` | values of an integer cell array | values of the same array on cells one dimension lower | other cells; grids that are not unstructured; files with several integer arrays, until `cell_data` names one |

A node set does not say which facets it means (the facet across a corner may have all its
nodes in the set), so it is not taken as a boundary; the error says so. A boundary must be made
of facets of the cells. Nodes at the same place are not merged, since they may be a crack;
the report has a note with how many there are.

VTK reads its own files: it is BSD-3-Clause (class 1), is maintained, and is already in the
engine's environment with PyVista. Without it, a message says to install it. No dependency
is added.

**Nastran** comes next, through Gmsh's reader, which keeps the properties, with a check of ours
that refuses the cards it loses and coordinate systems other than the basic one.
**ANSYS** files are refused: we have no reader that we could check. The message says to save
the mesh in one of the formats above.

## Verification

- The same mesh of two solids written by Gmsh to `.msh`, `.inp`, `.vtk` and (through VTK)
  `.vtu`: the same cells, regions and boundaries, node by node, for orders 1 and 2.
- Heat conduction and elasticity on it, with two materials: the same solution as with the
  `.msh` to 1e-10 and 1e-8, serial and in parallel.
- One file per format written by hand (`core/tests/data/meshes`), the `.inp` with a part, an
  instance, internal sets, surfaces and a step; its sets go
  over several blocks of elements, the case that meshio misreads.

## Alternatives considered

- **meshio with checks around it:** the checks would have to read the file again, which is the
  reader itself.
- **A separate path to dolfinx, without Gmsh:** would repeat the names, checks, quality and
  preview of the mesh files.
- **Skip unknown keywords with a warning:** a warning is easily missed, and the mesh would be
  wrong.

## Consequences

- The readers are ours to maintain: about 350 lines for Abaqus and 150 for VTK.
- Files with a keyword we did not foresee are refused until it is added to the list; the
  message says which keyword, and that it can be taken out if it does not change the mesh.
- `IMAGE_BASED_MESHES` can use the same way in.
