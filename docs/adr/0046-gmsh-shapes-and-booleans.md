# ADR 0046: Round primitives and shapes combined by booleans (CSG), with names kept

- **Status:** Accepted (pre-approved, 2026-12-09)
- **Date:** 2026-12-11
- **Ticket:** `GEOMETRY_PRIMITIVES_CSG` (RF-01, mandatory for v1.0)

## Context

RF-01 asks for Gmsh primitives (box, cylinder, sphere) and for union and subtraction, in
1D, 2D, 2D axisymmetric and 3D. Until now `geometry.source.primitive` built one interval,
rectangle or box (ADR 0003), the interval also as layers (ADR 0020, answer 6). Anything
round or combined needed a CAD file or a ready-made `.msh` (the cell-scale benchmark of
the thesis builds its layered sphere with a Gmsh script).

The hard part is not the booleans (OpenCASCADE does them) but the **names**: after a
union, a difference or a fragmentation, Gmsh renumbers the entities, and the history it
returns covers only the operands (volumes in 3D), not their faces. A user must still be
able to say "this boundary is the inside of the hole", and to know what each name took.

## Decision

1. **Round primitives** in the single-primitive form (`geometry.source.primitive`):
   `disk` and `annulus` (2d, 2d_axisymmetric), `cylinder` and `sphere` (3d). Fields:
   `radius` and `center` (disk, sphere); `inner_radius` and `outer_radius` (annulus);
   `radius`, `height`, `axis` (`x`, `y`, `z`; default `z`) and `origin`, the centre of
   the bottom face (cylinder). `inner_radius` makes a disk, sphere or cylinder hollow.
   Sides: `outer`, `inner` (hollow shapes), `bottom` and `top` (cylinder), `axis`
   (2d_axisymmetric, below). `layers` (as for the interval) also works on a disk and a
   sphere: concentric shells, one per declared region, in the order of
   `geometry.regions` from the centre (or from `inner_radius`) outward; the interfaces
   between them are found on the mesh (ADR 0020).

2. **Shapes and booleans** (`geometry.source.shapes`, a new kind of source):

   ```yaml
   source:
     shapes:                                  # named primitives (any kind above + interval,
       ball: {primitive: sphere, radius: 2 cm}  #   rectangle, box), lengths with units
       hole: {primitive: sphere, radius: 1 cm}
     regions:                                 # every declared region: an expression
       shell: {difference: [ball, hole]}      #   union | difference | intersection, nested
     boundaries:                              # every declared outer boundary:
       inside: hole.outer                     #   one or more shape.side
       outside: [ball.outer]
   ```

   An expression is a shape's name or `{union | difference | intersection: [e1, e2, …]}`
   (two or more operands; `difference` takes the first without the others). Each name in
   an expression builds a fresh copy of the shape, so a shape may appear in several
   regions. Shape names have letters, digits, `_` and `-` (no dots); every shape must be
   used by a region.

3. **Regions after the booleans.** Each region's expression is built on its own; then all
   regions are fragmented together (as CAD solids are, ADR 0014), so the mesh is
   conforming across them. A piece claimed by two regions is an error (regions must not
   overlap: subtract one from the other); an expression that gives nothing is an error.

4. **Boundaries after the booleans: by geometry, not by history.** A boundary
   `shape.side` takes the **outer** faces (2D: edges; 1D: points) of the result that lie
   on that side of that shape, tested analytically: a few points inside each face (found
   in its parameter space and checked with `isInside`, so trimmed faces work) must all lie
   on the side's surface (plane within the side's extent, sphere, cylinder within its
   height, circle, axis segment), to a tolerance of 1e-6 of the model's diagonal. So
   `hole.outer` is the cavity of a `difference: [ball, hole]`, and a face of a box with
   a hole drilled in it is still `box.zmax`. Faces that lie between two regions are
   interfaces, not boundaries: they are skipped (and counted in the report); a boundary
   left with no outer face is an error that says so. A face on sides of two different
   boundaries is an error. Faces not named get the physics' natural condition.
   Interfaces between regions are declared in `geometry.interfaces` as usual (all shared
   facets); `geometry.source.interfaces` is refused, as for primitives.

5. **Report (RF-31).** The run manifest's `geometry` gets `source` (`csg` or
   `primitive`), the kind of each shape, each region's expression, number of entities and
   exact OpenCASCADE size (`volume_m3`, `area_m2` or `length_m`), each boundary's sides,
   number of faces and size, and `unselected_outer_faces` (edges, points). In
   2d_axisymmetric the revolved sizes are added by Pappus' theorem
   (`revolved_volume_m3`, `revolved_area_m2`).

6. **2d_axisymmetric conventions.** x is the radius r and y the axial coordinate z
   (ADR 0003). A disk or annulus **centred on the axis** (r = 0) is its half at r ≥ 0
   (a sphere or spherical shell once revolved) and gains the side `axis`, the segment on
   r = 0 (which needs no condition: symmetry). One centred at r ≥ its radius is a full
   disk (a torus once revolved). One whose centre is off the axis but closer than its
   radius would cross the axis: refused. Rectangles must lie at r ≥ 0, as before.

7. **Errors** are raised before Gmsh where possible (unknown or unused shapes, malformed
   expressions, missing or undeclared regions and boundaries, sides a shape does not
   have, fields that do not apply to a kind, lengths without a length unit or not
   positive, inner radius not below the outer one, a shape of the wrong dimension for the
   space, an axisymmetric shape crossing the axis) and by the build otherwise (overlap,
   empty region, boundary with no outer face, face in two boundaries). All of them name the
   field (`geometry.source.regions.shell.union[1]`) or the entity.

## Alternatives considered

- **Follow the boolean history** (`outDimTagsMap`) to carry names: Gmsh returns it for
  the operands only (volumes in 3D), not their faces, and fragmenting renumbers again;
  surface names would need a second bookkeeping pass per operation. The geometric test
  needs only the shapes' parameters and works after any number of operations.
- **Geometric selectors only** (`plane`, `box`, as for CAD files): enough for flat
  faces, clumsy for spheres and cylinders, and it repeats numbers the shapes already
  carry.
- **Overlapping regions with a priority** (later wins): convenient for inclusions, but a
  silent precedence; an explicit `difference` is clearer and costs one line.
- **Interval booleans only through layers**: kept (layers stay), but intervals are also
  shapes, so 1D unions and differences work like the others.

## Consequences

- Spheres, shells, tubes, bores, lenses, tori (axisymmetric) and layered spheres are
  written in the model file, without CAD or `.msh`; the GUI gets the shape from the
  complete schema (`CsgSource`, `CsgExpression`).
- The meshes approximate curved surfaces with straight facets (`geometric_order: 1`),
  so areas and volumes on the mesh converge as h²; the report gives the exact values.
- Name resolution depends on tolerances: faces that lie on a shape's surface by accident
  (two shapes sharing a plane) match both shapes' sides; this is the intended reading.

## Open questions

1. Curved (order 2) geometry, which would make the mesh volumes exact to O(h³)?
   Answered: `mesh.geometric_order: 2` makes them exact to O(h⁴) on circles and spheres
   (see "Curved cells" in the model file reference); the default stays 1.
2. More shapes (cone, torus in 3D, ellipse, polygon, extrusion and revolution of a 2D
   section) and transformations (translate, rotate, copy arrays)?
3. Should a mesh size per shape or per boundary (`mesh.local_size`) come with it?
4. A face on sides of two boundaries is refused (a rod's end flush with a block's face
   lies on `bar.top` and `cube.zmax`): the user leaves one side out. Is a filter by
   region (`{sides: [cube.zmax], region: block}`) or an explicit precedence wanted?

## Addendum (2026-12-24): aligned sides of a union

OpenCASCADE merges the aligned faces (2D: edges) that a union leaves side by side. The merged
face lies on the side of neither shape, so point 4 gave it to no boundary: the boundary kept
its other faces and the lost ones got the natural condition without a word (or, if it had no
other, the error "no part of them is left"). With short sides on one face, the few points of
the test could also give a face to a side that covered only part of it. From now on:

- Each outer face is compared with each listed side both ways (points of the face on the side,
  points of the side on the face), so a partial overlap is found.
- If the sides of **one** boundary cover the merged face together, it takes the face, which
  stays merged. If not (two boundaries, or only one of the aligned sides listed), the geometry
  is built again without merging (`Geometry.OCCUnionUnify = 0`), and each piece takes its own
  name. The report then has `aligned_faces_kept_apart` (edges). Pieces of one region share
  nodes and are not an interface.
- A listed side with no face at all is an error that names it, also when the other sides of the
  boundary have theirs. A side that lies only between two regions is still skipped and counted,
  as in point 4, if the boundary has an outer face.
- An outer face that a listed side covers only in part, and that no side of the same boundary
  covers, is an error that names the side.

Models without such a partial overlap are built once, as before, and get the same mesh.

Limits: a side that covers less than about 1 % of an edge, or a twentieth of the extent of a
face, may go unnoticed; a side of a shape that another shape cut away still counts if it lies
along an outer face (it is a test by geometry).

## Addendum (2026-12-24): a shape in no region is a warning

Points 2 and 7 made an unused shape an error. With the geometry builder (ADR 0066) shapes are
added one at a time, so a shape that no region uses is now a warning of the validation. The run
leaves it out (`unused_shapes` in the report) and the preview shows it without a region. A boundary
that lists one of its sides is an error.
