# Model file: geometry

How `geometry.source` builds the regions and names the boundaries: primitives, shapes, CAD and
mesh files, FreeCAD documents. Names of the faces between regions are in [Interfaces between
regions](model-physics.md#interfaces-between-regions), and the cells in [Mesh size](model-mesh.md#mesh-size).
The other keys are in the [overview of the model file](model-file.md).

## Geometry source

`geometry.source` tells `omphys run` how to build the geometry. `omphys
validate` checks what does not need the solids or the cells: names, sizes, sides,
units and file formats. It accepts a model without a source, with a note, and one whose
CAD or mesh file is not there yet (a script may write it), with a warning; the run refuses
both.
It is one Gmsh primitive (below), Gmsh shapes
combined by booleans ([Shapes and booleans](#shapes-and-booleans)), a CAD file,
STL files, a FreeCAD document or a Gmsh mesh file. A primitive is the model's single region
(layers aside):

```yaml
geometry:
  space: 3d
  regions: [slab]
  boundaries: [hot_face, cold_face, walls]
  source:
    primitive: box                # interval (1d) | rectangle, disk, annulus (2d, 2d_axisymmetric)
                                  # | box, cylinder, sphere (3d)
    size: [10 cm, 10 cm, 1 cm]    # one length per axis
    origin: [0 m, 0 m, 0 m]       # optional; default: the origin
    sides:                        # every declared boundary, one or more sides each
      hot_face: zmin
      cold_face: zmax
      walls: [xmin, xmax, ymin, ymax]
```

Sides are `xmin`, `xmax`, `ymin`, `ymax`, `zmin` and `zmax` (those that exist
on the primitive). A side belongs to at most one boundary; sides not named get
the physics' natural condition (insulated, for heat). The element size comes
from `mesh.max_size` (see [Mesh size](model-mesh.md#mesh-size)). Only simplex cells are
supported for now.

An `interval` may be a wall of several regions: `layers` replaces `size` and
gives each declared region its thickness, every region once, in the order of
`geometry.regions`, which is their order along x from the origin (ADR 0020,
answer 6):

```yaml
geometry:
  space: 1d
  regions: [copper, steel]
  boundaries: [left, right]
  interfaces:                     # optional; perfect contact needs none
    joint: {between: [copper, steel]}
  source:
    primitive: interval
    layers: {copper: 10 mm, steel: 20 mm}   # instead of size
    sides: {left: xmin, right: xmax}
```

Consecutive layers share their end point, so the mesh is conforming and the
temperature is continuous across them. An interface between consecutive
layers is that point; one between layers that do not touch is refused.
`geometry.source.interfaces` does not apply to primitives. Rectangles and
boxes are single regions.

On `2d_axisymmetric` models the rectangle is a half-section of the solid of
revolution: `x` is the radius r (it must be at r ≥ 0) and `y` the axial
coordinate z. Integrals are weighed by 2πr, so fluxes, sources and results are
those of the full 3D body. A side on the axis (r = 0) needs no condition: the
symmetry makes it insulated. See `examples/thermal/pipe_insulation`.

### Round primitives

`disk`, `annulus`, `cylinder` and `sphere` (ADR 0046) take these fields
(lengths with their unit) and have these sides:

| Primitive | Space | Fields | Sides |
| --- | --- | --- | --- |
| `disk` | 2d, 2d_axisymmetric | `radius` (or `layers`), `center`, `inner_radius` | `outer`, `inner`, `axis` |
| `annulus` | 2d, 2d_axisymmetric | `inner_radius`, `outer_radius`, `center` | `inner`, `outer`, `axis` |
| `cylinder` | 3d | `radius`, `height`, `axis` (`x`, `y`, `z`; default `z`), `origin` (centre of the bottom face), `inner_radius` | `bottom`, `top`, `outer`, `inner` |
| `sphere` | 3d | `radius` (or `layers`), `center`, `inner_radius` | `outer`, `inner` |

`center` and `origin` default to the origin; `inner_radius` makes the shape
hollow (side `inner`). On `2d_axisymmetric` models a disk or annulus centred on
the axis (r = 0) is its half at r ≥ 0, a sphere or spherical shell once
revolved, with the side `axis` (the segment on r = 0, insulated by symmetry);
one centred at r ≥ its radius is a full disk (a torus); one that would cross
the axis is refused.

`layers` on a disk or a sphere makes concentric shells, one per declared
region, in the order of `geometry.regions` from the centre (or from
`inner_radius`) outward; interfaces between consecutive shells are found on the
mesh:

```yaml
geometry:
  space: 2d_axisymmetric
  regions: [core, membrane, medium]
  boundaries: [surface]
  interfaces:
    inner_face: {between: [core, membrane]}
  source:
    primitive: disk               # centred on the axis: a layered sphere
    layers: {core: 1 cm, membrane: 1 mm, medium: 2 cm}
    sides: {surface: outer}
```

### Shapes and booleans

`shapes` names primitive shapes; `regions` builds each declared region from
them by `union`, `difference` (the first operand without the others) and
`intersection`, nested freely; `boundaries` names the outer faces of the result
by the side of the shape they lie on (ADR 0046):

```yaml
geometry:
  space: 3d
  regions: [block, rod]
  boundaries: [faces, rod_ends]
  interfaces:
    contact: {between: [block, rod]}
  source:
    shapes:                       # any primitive above, with its fields (no sides)
      cube: {primitive: box, size: [4 cm, 4 cm, 4 cm]}
      bar: {primitive: cylinder, radius: 5 mm, height: 4 cm, origin: [2 cm, 2 cm, 0 m]}
    regions:                      # every declared region, once
      block: {difference: [cube, bar]}
      rod: {intersection: [bar, cube]}
    boundaries:                   # every declared outer boundary: shape.side, one or a list
      faces: [cube.xmin, cube.xmax, cube.ymin, cube.ymax]
      rod_ends: [bar.bottom, bar.top]
```

- A boundary takes the outer faces (2D: edges; 1D: points) of the result
  that lie on any of its sides, wherever the booleans left them: `bar.outer`
  is the bore of `block` above. Faces between two regions are interfaces
  (declare them under `geometry.interfaces`), not boundaries; they are skipped.
- Aligned sides of a `union` keep their names: `hot: a.ymax` and `cold: b.ymax`
  split a common top. Every listed side must have a face on the result (or lie
  between two regions), and an outer face must be covered whole by the sides of
  one boundary; otherwise the model is refused with the side's name.
- A face may belong to one boundary only: above, the rod's ends lie on both
  `bar.bottom` and `cube.zmin`, so `faces` leaves out `cube.zmin` and
  `cube.zmax` (the block's ends, with their hole, stay unnamed: insulated).
- Regions are fragmented together, so the mesh is conforming; two regions
  must not overlap (subtract one from the other), and none may be empty.
- A shape may be used by several regions. One that no region uses is a warning: the run
  leaves it out (`unused_shapes` in the report), and the preview shows it without a region. A
  boundary that lists one of its sides is an error.
- Four kinds of shape are made from an outline (ADR 0066), only in `shapes`:

  | `primitive` | Space | Fields | Sides |
  | --- | --- | --- | --- |
  | `polygon` | 2d, 2d_axisymmetric | `points`: three or more, joined by lines; it closes by itself | one per segment |
  | `profile` | 2d, 2d_axisymmetric | `start` and `segments`; the last segment ends at `start` | one per segment |
  | `extrude` | 3d | an outline in the xy plane (`points`, or `start` and `segments`) and `height`, along +z | one per segment, `start`, `end` |
  | `revolve` | 3d | an outline in (r, z), r >= 0, and `angle` about z (default: a full turn) | one per segment off the axis; `start` and `end` unless it is a full turn |

  A segment is `{to: [x, y]}`, a line, or `{to: [x, y], through: [x, y]}`, an arc through that
  point; `name` names its side. Without a name the sides are `side1`, `side2`... by place. An
  outline that does not close, crosses or touches itself, or crosses the axis of a `revolve`, is
  refused at the point or segment.
- A shape also takes `rotate`, `mirror`, `move` and `repeat` (ADR 0066), applied in this
  order, whatever the order they are written in, to the shape made by its other fields:

  | Key | Fields |
  | --- | --- |
  | `rotate` | `angle` (with its unit: `30 deg`, `0.5 rad`, `0.25 turn`); `center` (default: the origin); in 3d `axis`: `x`, `y`, `z` (default) or a vector such as `[1, 1, 0]`. In 2d a positive angle is counter-clockwise and there is no `axis`; not in 1d. |
  | `mirror` | `normal`: an axis or a vector; `point` (default: the origin). The shape is replaced by its image across the plane (2d: line; 1d: point) through `point`. |
  | `move` | One length per axis. |
  | `repeat` | `count` (the shape itself is the first) and `step` (one length per axis, from one copy to the next), or `count`, `angle`, `center` and, in 3d, `axis` (copies around an axis). A list of two or three makes a grid. |

  The sides go with the shape: `plate.xmax` of a turned plate is the side that was at the
  highest x. A side of a repeated shape, `hole.outer`, is that side of every copy, and at
  least one copy must have a face on it; `hole[2].outer` is one copy, counted from 1
  (`hole[2,3].outer` in a grid), and must have a face. Inside a `[...]` list YAML needs the
  quotes: `["hole[2].outer"]`. A region expression names the shape, which is all its copies.
  In 2d_axisymmetric every copy must end at r >= 0, and a disk centred on the axis may only
  move along the axis or be mirrored across a line normal to it. Copies that would coincide
  (a zero step or angle, a full turn) are refused.
- The run manifest gives `copies` for a repeated shape.
- `geometry.source.interfaces` does not apply.
- The run manifest reports the mapping: each region's expression and exact
  size, each boundary's sides, faces and size, and the outer faces left
  unnamed; in 2d_axisymmetric also the revolved volumes and areas.

See [Build a geometry from shapes](../how-to/build-a-geometry-from-shapes.md)
and `examples/thermal/hollow_sphere`.

### CAD file

`cad` names a STEP (`.step`, `.stp`), IGES (`.iges`, `.igs`) or BREP (`.brep`)
file, relative to the model file. In `space: 3d`, regions are made of CAD
solids and boundaries of CAD faces; in `2d` and `2d_axisymmetric`, regions are
made of planar CAD faces and boundaries of their edges (ADR 0014; see
*2D sections from CAD* below).

```yaml
geometry:
  space: 3d
  regions: [plate, insulation]
  boundaries: [heated, cooled]
  source:
    cad: layers.step              # coordinates converted to metres from the file's unit
    unit: mm                      # only for BREP, which carries no unit
    regions:                      # optional
      plate: AluminiumPlate       # CAD solid name(s): one, or a list
      insulation: {box: [[0 m, 0 m, 5 mm], [100 mm, 100 mm, 25 mm]]}   # solids inside a box
    boundaries:
      heated: {plane: {z: 0 m}}   # faces lying in the plane z = 0
      cooled: {box: [[0 m, 0 m, 25 mm], [100 mm, 100 mm, 25 mm]]}      # faces inside a box
```

- **CAD names.** A solid's name is the last part of its label, which for STEP
  is the product name your CAD program writes (for example the part name); the
  full label also works. List them with `omphys cad FILE`.
- **Regions.** A region without an entry takes the solids named like the
  region. A model with a single region takes every solid. Every solid must
  belong to exactly one region.
- **Boundaries.** STEP files rarely carry face names, so faces are usually
  selected by position: `plane` (one of `x`, `y`, `z`) takes the faces lying
  in that plane; `box` (two opposite corners) takes the faces that lie inside
  it. A boundary without an entry takes the faces named like it, if the file
  has face names. A face belongs to at most one boundary, and must be an outer
  face: a face between two solids belongs to an interface (see
  [Interfaces](model-physics.md#interfaces-between-regions)). Faces not
  selected get the physics' natural condition (insulated, for heat).
- **Conforming mesh.** Touching solids are fragmented so that they share
  faces and the mesh is continuous across them; overlapping solids are an error.
- **Report.** `omphys run` prints, and `manifest.json` records under
  `geometry`, the file's SHA-256 and, for each region and boundary, its
  selector, the CAD names, the number of solids or faces and the volume or
  area (RF-31).

#### 2D sections from CAD

With `space: 2d` or `2d_axisymmetric` the file holds a section: planar faces
(surfaces, not solids) lying in the plane z = 0. The faces play the part of the
solids and their edges the part of the faces:

```yaml
geometry:
  space: 2d_axisymmetric          # x of the file is r, y is z
  regions: [pipe, insulation]
  boundaries: [inner, outer]
  source:
    cad: section.step
    regions:                      # optional, as in 3D: CAD face names or a box
      pipe: Steel
      insulation: {box: [[20 mm, 0 m], [30 mm, 10 mm]]}   # two coordinates per corner
    boundaries:
      inner: {line: {r: 10 mm}}   # edges lying on the line r = 10 mm
      outer: {box: [[30 mm, 0 m], [30 mm, 10 mm]]}         # edges inside a box
```

- **Plane.** Every face must lie in z = 0 (move or project the section there
  in the CAD program); a file with solids, or with faces elsewhere, is an
  error. A 3D model given a file of faces is an error too.
- **Selectors.** `line` (the 2D form of `plane`) names one axis of the model:
  `x` or `y` in `2d`, `r` or `z` in `2d_axisymmetric`; `plane` is refused in
  2D and `line` in 3D. `box` corners have two coordinates in 2D, three in 3D.
- **Axisymmetric.** The section must lie at r ≥ 0; sizes in the report are
  areas of the section (m²) and lengths of the edges (m), not volumes of
  revolution.
- **Same rules as in 3D:** touching faces fragmented (conforming mesh),
  overlapping faces, a face without a region, a selector that matches nothing,
  an edge in two boundaries and an edge between two faces are errors, on every
  MPI process. The report gives `faces` and `area_m2` per region, `edges` and
  `length_m` per boundary, and `unselected_outer_edges`; `omphys cad FILE`
  lists the faces and edges.

### Gmsh mesh file

`mesh` names a ready-made Gmsh mesh (`.msh`, format 2 to 4.1), relative to the
model file, for meshes made in Gmsh's GUI, by a script or by another tool. Its
physical groups give the regions (groups of the mesh dimension) and the
boundaries (one dimension lower). Works in every `space`.

```yaml
geometry:
  space: 2d
  regions: [wall]
  boundaries: [hot, cooled]
  source:
    mesh: wall.msh
    unit: mm                      # optional: the file's length unit (default m)
    regions:                      # optional; by default a region takes the physical
      wall: [Plate, Weld]         #   group named like it; here two groups
    boundaries:
      hot: Inner                  # physical group "Inner"
      cooled: {line: {x: 40 mm}}  # or by place: see "Boundaries by place" below
```

- `omphys cad FILE.msh` lists the file's physical groups (dimension, tag,
  name, number of elements).
- Gmsh 5 writes the format 4.2 by default, which the Gmsh 4 of Omphys does not read:
  `omphys validate` says so. Save the mesh again there with `Mesh.MshFileVersion = 4.1`.
- Every cell must be in a region; boundary groups must lie on the outer
  surface. Facets between two regions belong to an
  [interface](model-physics.md#interfaces-between-regions).
- Only simplices (lines, triangles, tetrahedra), all of first or all of second
  order. Second-order cells are used as they are, whatever `mesh.geometric_order`
  says (`geometry.geometric_order` in `manifest.json` records it); asking for
  order 2 with a file of first-order cells is an error.
- The mesh is used as it is: `mesh.max_size` and `mesh.min_size` do not apply,
  and `mesh.refinements` are refused.
- `omphys run` prints, and `manifest.json` records under `geometry`, the
  file's SHA-256, its unit and, for each region and boundary, its groups and
  number of cells or facets, with the area (`area_m2`; in 2D `length_m`) of each boundary.

#### Boundaries by place

A mesh often has names for its regions and none for its sides: a segmented image, for example,
says which material each cell is, and nothing about the faces of the block. Select those by
place (see also [Solve on a segmented image](../how-to/solve-on-a-segmented-image.md)), with the selectors of a [CAD file](#cad-file): `plane` or `box` in 3D, `line` or `box` in
2D. This works for every mesh file read here, `.msh` and those of other programs, of first
or second order.

```yaml
geometry:
  space: 3d
  regions: [pores, matrix]
  boundaries: [inlet, outlet, rough]
  interfaces: {wall: {between: [pores, matrix]}}   # every facet between the two regions
  source:
    mesh: segmented.vtu
    unit: um
    regions: {pores: "1", matrix: "2"}
    boundaries:
      inlet: {plane: {x: 0 um}}
      outlet: {plane: {x: 250 um}}
      rough: {box: [[0 um, 0 um, 90 um], [250 um, 250 um, 110 um]]}
```

- **What is taken.** The outer facets (those of one cell) with **all** their nodes in the plane,
  line or box; on second-order cells, also the nodes in the middle of the edges. The coordinates are
  compared in metres, after `unit`, with a tolerance of 1e-6 times the diagonal of the mesh.
- **Flat sides: `plane`.** This is the common case of an image, cut flat by the edges of
  its box. **A curved or stepped surface needs a `box`** with enough depth to hold it: a plane takes
  only the facets that are exactly in it. When more outer facets lie along the plane, up to
  1e-4 times the diagonal from it, the run says how many were left out (`note`).
- **A box may cut a side.** The facets that cross its edge are left out, so the boundary
  ends along the edges of the cells. Compare the area in the report with the one you expect.
- **Facets between regions** belong to an interface, as in a CAD file. A plane, a line or a flat
  box that holds some is an error. A box with depth also holds pieces of the
  interfaces that reach the surface: the boundary takes the outer facets, and the report says how
  many it left out (`between_regions_left_out`). Facets inside one region are ignored.
- **`interfaces`** take the same selectors, and then have the facets between their two regions there.
- **Groups and places together.** Each boundary uses one or the other. A facet in two boundaries, a
  selector that takes nothing, and a selector for a name that is also a group of facets of the file are
  errors. A message about an empty selection says where the mesh begins and ends.
- **Regions** are taken by group only.
- **Report.** Each boundary has its `selector`, `facets` and area, and
  `unselected_outer_facets` counts those left with the natural condition.
- `omphys validate` checks the selectors (form, axes, units, declared names, two boundaries at the same place)
  without opening the mesh. In `1d` name the ends in the file.

### Mesh file of another program

`mesh` also takes an Abaqus input file (`.inp`), Nastran bulk data (`.bdf`, `.nas`), a VTK
unstructured grid (`.vtk`, `.vtu`) and an XDMF 3 file (`.xdmf`), such as dolfinx and meshio
write. All of the section above holds for them, with these differences:

```yaml
geometry:
  space: 3d
  regions: [plate, weld]
  boundaries: [hot]
  source:
    mesh: bracket.inp
    unit: mm                      # required: these files do not say their unit
    regions: {plate: STEEL, weld: WELD}     # element sets
    boundaries: {hot: SURF-1}               # a surface, or an element set of facets
```

| Format | Regions | Boundaries |
| --- | --- | --- |
| `.inp` | element sets (`ELSET`) | surfaces of element faces (`*SURFACE` with `S1` to `S4`, `SPOS`, `SNEG`), or element sets of facets |
| `.bdf`, `.nas` | property numbers (PID), as `"3"` | property numbers of elements one dimension lower (bars in 2D, shells in 3D) |
| `.vtk`, `.vtu` | values of an integer cell array, as `"3"` | values of the same array on cells one dimension lower |
| `.xdmf` | values of an integer cell array, as `"3"`: an attribute of the mesh, or the cell `MeshTags` of dolfinx | values of an integer array on cells one dimension lower, in the same file: the same attribute, or the facet `MeshTags` |

- `cell_data: material` names the array of a VTK file; it is required when the file has more
  than one integer array on its cells. VTK is needed to read these files.
- `cell_data` also names the array of an XDMF file, and is required when there are several
  integer arrays on the cells, or several on the facets. A name that only the cells have leaves
  the single array of the facets in use, and the other way round.
- `omphys cad bracket.inp` lists the groups (`--cell-data` names the array of a VTK or XDMF
  file).
- A node set (`NSET`) is not a boundary: it does not say which facets it means. Make a surface
  in the program that wrote the file, or select the boundary
  [by place](#boundaries-by-place).
- Of an `.inp`, one part with one instance that is not moved is read, or a file without parts.
  Materials, sections, loads and steps are skipped, and the run lists them. A
  keyword that could change the mesh or its sets, such as `*TIE` or `*INCLUDE`, is an error
  with its line.
- Of a Nastran file, the names that some programs write in comments are not read. Grid points
  must be in the basic coordinate system. Loads, materials and properties are skipped, and the
  run lists them; any other card that is not read, such as `CHEXA`, `RBE2` or `INCLUDE`, is an
  error with its line.
- Of an `.xdmf`, one mesh is read: a uniform grid of simplices with its numbers in HDF5 or as
  text (XML). HDF5 needs h5py, which is in `environment.yml` and in the installers
  after 1.2.0 (`pip install h5py` elsewhere), and the `.h5` file must stay in the folder
  of the `.xdmf`, or below it. From dolfinx, write the mesh and both `MeshTags` to the same file
  (`write_mesh`, then `write_meshtags` twice). Time series and fields that are not integers
  on the cells are skipped, and the run lists them; so the field files that Omphys writes have
  no regions, and are refused. Collections in space, sets, binary data and data
  computed from other data are not read. `manifest.json` also records the SHA-256 of
  the `.h5` file.
- Nodes at the same place are not merged: the cells there are not connected. The run says
  how many there are.
- Other formats are refused; save the mesh in one of these from the program that made it.

### STL file

`cad` may also name an STL file (`.stl`, ASCII or binary) or a list of them,
for geometry that exists only as a triangulated surface (scans, 3D printing,
exports of other programs). Only `space: 3d`. Each closed surface becomes a
solid; Gmsh groups the facets into faces and meshes the volumes inside them
(see [Mesh an STL geometry](../how-to/mesh-an-stl-file.md)).

```yaml
geometry:
  space: 3d
  regions: [plate, insulation]
  boundaries: [heated, cooled]
  source:
    cad: [plate.stl, foam.stl]    # one file or a list; recognised by the .stl suffix
    unit: mm                      # required: STL carries no unit
    feature_angle: 40 deg         # optional (default 40 deg; a bare number is in degrees, and a calculated one in radians is refused)
    regions:                      # optional, as for CAD files: solid names or a box
      plate: Plate
      insulation: {box: [[0 m, 0 m, 1 mm], [10 mm, 10 mm, 3 mm]]}
    boundaries:                   # plane or box only: STL faces have no names
      heated: {plane: {z: 0 m}}
      cooled: {plane: {z: 3 mm}}
```

- **Solid names.** An ASCII file may hold several `solid <name>` ...
  `endsolid` blocks; each is a solid with that name. A block without a name,
  and a binary file, take the file's stem (`plate.stl`: `plate`). A block may
  hold several separate closed surfaces: each is a body of that solid.
- **Regions** work as for CAD files: by name (default: the region's name),
  `box`, or every solid for a single region; every solid in one region.
- **Faces.** Facets meeting at an angle above `feature_angle` start a new face
  (`classifySurfaces` in Gmsh); a face that is not a disk (the side of a
  cylinder) is split further, so the ends of a cylinder may come in several
  pieces. Select them with `plane` or `box`; a face between two solids belongs
  to an interface, not a boundary (see [Interfaces](model-physics.md#interfaces-between-regions)).
- **Checks** (before meshing, on every MPI process): each solid must be closed
  (every edge shared by exactly two of its facets) and orientable; solids
  must not cross themselves or each other (an edge through a facet) nor lie
  inside one another (cavities in a solid are not supported). Touching solids
  must share identical facets on their common face, which then makes the
  conforming interface; facets that only overlap there are not detected, and
  Gmsh may then fail or mesh the two solids apart.
- **Faceted geometry.** The mesh nodes on the surface lie on the facets, and
  a curved part stays a polyhedron (or less: mesh faces may cut across facet
  edges). Planar faces are exact. Use a fine STL for curved parts.
- **Mesh size.** `mesh.max_size` and `mesh.min_size` apply as for CAD files.
- **Report.** As for CAD files, with `format: stl`, the `unit`, the
  `feature_angle_deg`, `solids` (closed surfaces) and `volume_m3` per region,
  `faces` and `area_m2` per boundary (from the facets), and the file's
  `sha256` (`files`, a list of `file` and `sha256`, for several files).
  `omphys cad FILE.stl --unit mm` lists the solids and faces.

### FreeCAD document

`freecad` names a document of FreeCAD (`.FCStd`), relative to the model file. It is read from the
file (ADR 0067): FreeCAD has to be installed only to change its sizes, with `cells`. Only
`space: 3d` for now. See [Use a FreeCAD document](../how-to/use-a-freecad-document.md) for how to
name the faces and the cells.

```yaml
geometry:
  space: 3d
  regions: [plate, foam]
  boundaries: [heated, cooled]
  source:
    freecad: part.FCStd             # its lengths are in mm; no unit is given
    regions:                        # optional: label(s) of solids, bodies or groups
      plate: Plate
      foam: [Foam, Cover]
    boundaries:                     # optional: label(s) of SubShapeBinders, plane or box
      heated: Heated
      cooled: {plane: {x: 40 mm}}
    cells:                          # optional: values for cells of its Spreadsheets
      width: $width                 #   by alias, or Label.alias
      hole_radius: 2 mm
```

- **Labels** are those of FreeCAD's tree. A region or a boundary without an entry takes the
  object labelled like it. A label that is missing, or that two objects have, is an error, and
  the message lists the labels of the file.
- **Regions.** A label is a solid, a *Part Design* body, or a group (a plain one or an
  `App::Part` container), which stands for the solids in it, those of nested groups included.
  In a group, a hidden object that another solid is made of (the operand of a boolean) is
  left out; another hidden solid is an error. A solid that no region uses is not part of the
  model; the report lists them.
- **Boundaries and interfaces.** A label is a `SubShapeBinder` that refers to one or more faces.
  They must be on the solids of the model. `plane` and `box` work as for CAD files. A face
  between two solids belongs to an interface.
- **Positions** of the containers (`App::Part`, bodies) are applied, nested ones too.
- **Refused**, with a message: an object that FreeCAD could not compute, or that was changed and
  not recomputed, or that depends on one; links (`App::Link`) and references to other files; a
  binder that refers to a whole object (what FreeCAD leaves when the face no longer exists), with
  an offset, or that does not follow its faces; shapes saved in binary.
- **`omphys validate`** reads the document and finds these problems without Gmsh, except a
  binder that is not on the solids and solids that overlap.
- **Cells.** The key is the alias of a cell; if two Spreadsheets have it, `Label.alias`. The value is a
  constant or a parameter (`$name`), so `--set`, `sweep` and sensitivity studies change the part.
  The cell must hold a length, an angle or a number without a unit, and the value must be of the same
  kind. A cell with a formula is refused, as setting it would erase the formula; so is a cell of a
  Spreadsheet that no solid of the model depends on.
- **FreeCAD runs only if a value is not the one in the file.** `freecadcmd` then recomputes a
  temporary copy, once for each set of values of a sweep; the document is not written. An object
  that cannot be computed, a binder that loses its face, a cell that does not take its value, or an
  object of an add-on that is not installed is an error; in a sweep, only that point fails.
  `omphys validate` checks the cells without FreeCAD, and says if the run or the sweep needs it.
- **Environment variables.** `OMPHYS_FREECADCMD`: full path of `freecadcmd`; without it, that of
  `PATH`, then the newest in the installation folder of Windows, also from WSL.
  `OMPHYS_FREECAD_TIMEOUT`: time limit of one recomputation, in seconds (600).
- **Report.** As for CAD files, with `format: freecad`, `freecad_version` (the one that saved
  the file), `solids_not_used`, `cells` (each `value`, and the one `in_file`) and, if FreeCAD
  ran, `recomputed_with` (its version). `sha256` is that of the document, not of the copy.

Files of FreeCAD 1.1 were tried, and copies of them recomputed by 1.1 and 26.3.

### Geometry preview (`omphys mesh --preview`)

`omphys mesh model.yaml --preview preview.vtu` (Python: `omphys.interfaces.api.preview`)
builds the geometry from `geometry.source` with Gmsh alone, named exactly as in a run, and
writes a coarse tessellation without meshing for the solver and without dolfinx (ADR 0036
§6): in 3D the triangles of the geometry's faces, in 2D the triangles of the regions and the
segments of their edges, in 1D the segments and their end points. The same checks as a run
apply (a selector that takes nothing is an error), and the command lists how many cells
carry each name. The `.vtu` file (VTK XML; ParaView, `pyvista.read`) has the cell data

- `region`, `boundary`, `interface`: the tags the solver uses (0 for none). A face (3D) or
  edge (2D) carries the region it bounds (the one with the lower tag between two regions);
- `entity`: the Gmsh tag of the CAD face (2D: face or edge) the cell lies on, the face to
  pick; for a mesh file, the mesh entity of the boundary element (0 if there is none);
- `dimension`: the dimension of that entity;

and the field data `region_names` with `region_tags` (likewise for `boundary` and
`interface`) to turn tags into names. An interface without a selector takes, as in a run,
the faces between its two regions.

For shapes combined by booleans, the Python preview also has `faces` (ADR 0066): for every
outer face (2D: edge; 1D: point), named by a boundary or not, and every face between two
regions (`interface`), its `entity`, `regions`, `size` (m², m or 1) and the `sides` that hold
it, written as a boundary lists them (`plate.xmax`). Where a union merged aligned faces no
single side holds the result: `partial` lists the sides that hold part of it, and `joint` says
that a boundary listing them all takes it. The `.vtu` file does not have this list.

With `--geometry-only` (Python: `api.preview(..., geometry_only=True)`) only `parameters`,
`geometry` and `mesh` are checked: a model being written, without materials, physics or
studies, or with wrong ones, is previewed (`name` may be missing too). Periodic
`constraints` are not applied there.
