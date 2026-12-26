# ADR 0060: Meshes of other programs are read by small readers of our own, not by meshio, and go through Gmsh

- **Status:** Accepted (Jânio, 2026-12-23: meshes of other programs without meshio)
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
| `.bdf` | free, small and large fields are right in the common cases, and each entity has the number of the property (PID); wrong with no message in the cases below |
| ANSYS Fluent `.msh` | `syntax error` |

Nastran files that Gmsh 4.15.2 reads wrongly with no message (all measured):

| In the file | What Gmsh gives |
| --- | --- |
| a second-order tetrahedron in large fields (`CTETRA*`) | a first-order one |
| a second-order tetrahedron without some of its middle nodes | a first-order one |
| a blank PID in small fields, in a `CTRIA3` that has the angle after its nodes | the PID is the first node, and the angle is the last node |
| the real number `+1.5` | 0 |
| a grid point in another coordinate system (`CP`, or `GRDSET`) | its coordinates as if they were in the basic one |
| `CTRIAR`, `CPLSTN3`, `CTRAX3`, `CTRIAX6`, `CTUBE`, `CONROD` | nothing: the elements are lost |
| `CBEAM3`, a line of three nodes | a line of two |
| `INCLUDE`; cards in lower case; fields separated by tabs | nothing: the data is lost |
| the same grid point twice | the last one |
| cards after `ENDDATA` | they are read |

## Decision

1. **meshio is not used.**
2. **Our own small readers** for Abaqus, Nastran and VTK, in `infrastructure/io/meshes/`. They return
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
| Nastran `.bdf`, `.nas` | property numbers (PID) of the cells | property numbers of elements one dimension lower | elements that are not simplices of order 1 or 2; grid points in a coordinate system other than the basic one; rigid elements; `INCLUDE`; replicated cards; any other card not in the list of the reader |
| VTK `.vtk`, `.vtu` | values of an integer cell array | values of the same array on cells one dimension lower | other cells; grids that are not unstructured; files with several integer arrays, until `cell_data` names one |

A node set does not say which facets it means (the facet across a corner may have all its
nodes in the set), so it is not taken as a boundary; the error says so. A boundary must be made
of facets of the cells. Nodes at the same place are not merged, since they may be a crack;
the report has a note with how many there are.

VTK reads its own files: it is BSD-3-Clause (class 1), is maintained, and is already in the
engine's environment with PyVista. Without it, a message says to install it. No dependency
is added.

**Nastran groups are numbers.** The format has no names for the properties. Some pre-processors
write them in comments, each in its own way, and we have no published convention to follow, so
the comments are not read and the group is the PID, as with VTK. A property of
bars (2D) or of shell elements (3D) on the facets of the cells is the way to name a boundary. An element
without a PID has its own number as PID, which is the default of the format.

Gmsh's reader was the first plan for Nastran, with a check of ours for the cards it loses. The
cases above change nodes, coordinates and properties, not only counts, so the check would have
had to read every field: it would have been the reader. Gmsh is the independent comparison in the
tests, on the files it reads right.

**ANSYS** files are refused: we have no reader that we could check. The message says to save
the mesh in one of the formats above.

### Conservative choices that can change

They are part of the implementation, were not put to the author one by one, and can change
without a new ADR:

1. a node set is not a boundary;
2. of an Abaqus file, one part with one instance that is not moved is read;
3. nodes at the same place are not merged, only counted in a note.

## Added on 2026-12-26: XDMF

RF-02 also asks for `.xdmf`. A small reader of ours (`xdmf_grid.py`) takes the same way in, with
the groups named as in VTK files: the values of an integer cell array, which `cell_data` names.

| Format | Regions | Boundaries | Refused |
| --- | --- | --- | --- |
| XDMF 3 `.xdmf`, data in HDF5 or as text | values of an integer cell array: an attribute of the mesh, or a grid that shares its geometry (the `MeshTags` of dolfinx) | the same, on cells one dimension lower | other cells; several meshes; collections in space; binary data and data computed from other data; XML entities; HDF5 data outside the folder of the file, or linked from another file |

- **Not through VTK.** VTK 9.7.2 has a reader of XDMF, but for a dataset that is
  not there it ends the process; for a size larger than that of the file it gives zeros, and for a
  smaller one, part of the data, both without an error (measured). dolfinx also writes no type for
  the values of its tags, so only the HDF5 file says that they are integers.
- **h5py** reads the HDF5 data: BSD-3-Clause (class 1 of ADR 0050), 3.16.0 of 2026-03-06. It is
  optional, imported when a file needs it, and a message says to install it. Since
  2026-12-26 it is in `environment.yml` and in the lock, and so in the engine image and the Linux
  installer, in the conda-forge build that shares the HDF5 of dolfinx.
- **Two files.** The XML has only the sizes, so the report also has the SHA-256 of the HDF5 file.

Checked with files that dolfinx 0.11 wrote (one or two processes, orders 1 and 2) and one that
meshio 5.3.5 wrote, against the `.msh` of the same mesh and a wall of two layers in closed form.

## Added on 2026-12-26: boundaries by place

A mesh made from a segmented image has regions and no boundaries. A boundary or an interface of any
ready-made mesh, `.msh` included, may now be selected by `plane`, `line` or `box`, written as for a
CAD file (ADR 0014). The models and checks of the selectors moved to `application/dto/selectors.py`,
so that `omphys validate` can use them; the selection is in `infrastructure/gmsh/facets.py`, in Gmsh and
before the mesh is distributed, so it is one for all formats, for orders 1 and 2 and for MPI.

A CAD selector takes whole faces, and a mesh has only facets, so the rules had to be said again:

| Case | CAD file | Mesh |
| --- | --- | --- |
| What a boundary takes | outer faces whose bounding box is in the place | outer facets with all their nodes in the place |
| Tolerance | 1e-6 of the diagonal, plus 1 um for the padding of OpenCASCADE | 1e-6 of the diagonal |
| Between two regions, in a plane, a line or a flat box | error: declare an interface | the same |
| Between two regions, in a box with depth | error, if the whole face is in the box | left out and counted in the report; error if nothing else is there |
| Inside one region | there is no face there, unless it has several solids: error | ignored |
| In two boundaries; nothing selected | error | error |
| Name of a boundary that is also a name in the file | the selector is used | error |

- **Why a box with depth differs.** It is the way to take a stepped surface, and it always
  holds small pieces of the interfaces that reach that surface. In a CAD file such an interface is one face,
  which goes on beyond the box and so is not in it.
- **A plane that takes only part of a side.** Facets along the plane, not within the tolerance but within
  1e-4 of the diagonal, are counted in a note. It is not an error, since a thin layer has its other
  side that near.
- **No facet is moved or cut**: the edge of a boundary made by a box follows the edges of the cells.

No new version of the schema: files that were valid mean the same (ADR 0056).

Verified: in every format, orders 1 and 2, 2D and 3D, the facets by place are those of the groups of the
file, node by node; heat conduction through two layers with a source on the joint, all named by place, is
the analytic solution, and that of the `.msh` with groups, serial and with two processes.

## Verification

- The same mesh of two solids written by Gmsh to `.msh`, `.inp`, `.bdf` (large fields),
  `.vtk` and (through VTK) `.vtu`: the same cells, regions and boundaries, node by node, for
  orders 1 and 2.
- Heat conduction and elasticity on it, with two materials: the same solution as with the
  `.msh` to 1e-10 and 1e-8 (Nastran, which Gmsh writes with 10 digits: 1e-8 and
  1e-7), serial and in parallel.
- Nastran files in free, small and large fields: the same nodes, elements and properties as Gmsh's
  reader gives, label by label (not in large fields for order 2, which Gmsh misreads).
- One file per format written by hand (`core/tests/data/meshes`), the `.inp` with a part, an
  instance, internal sets, surfaces and a step; its sets go over several blocks of elements, the case that meshio misreads.

## Alternatives considered

- **meshio with checks around it:** the checks would have to read the file again, which is the
  reader itself.
- **A separate path to dolfinx, without Gmsh:** would repeat the names, checks, quality and
  preview of the mesh files.
- **Skip unknown keywords with a warning:** a warning is easily missed, and the mesh would be
  wrong.

## Consequences

- The readers are ours to maintain: about 350 lines for Abaqus, 190 for
  Nastran and 150 for VTK.
- Files with a keyword we did not foresee are refused until it is added to the list; the
  message says which keyword, and that it can be taken out if it does not change the mesh.
- `IMAGE_BASED_MESHES` can use the same way in.

## Answers of the author on XDMF (2026-12-26)

Jânio, 2026-12-26: "aceito as escolhas do .xdmf, do omphys migrate e do FreeCAD". The choices
of #454 stay as made: h5py is optional, and goes into the environment and the installers later; the
groups are numbers; boundaries come from the same file as the mesh; the field files that Omphys
writes are refused, because they have no regions.
