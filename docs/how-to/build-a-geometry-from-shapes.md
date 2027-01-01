# Build a geometry from shapes

Spheres, cylinders, disks and their unions, differences and intersections can
be written in the model file, without a CAD program (ADR 0046). Field by field
reference: [Geometry source](../reference/model-geometry.md#geometry-source).

## One round shape

A round primitive is a single region, like a box:

```yaml
geometry:
  space: 3d
  regions: [pipe]
  boundaries: [bore, skin]
  source:
    primitive: cylinder
    radius: 2 cm
    inner_radius: 1.5 cm          # a tube
    height: 1 m
    axis: x                       # along x, from origin
    origin: [0 m, 0 m, 0 m]       # centre of the bottom face
    sides: {bore: inner, skin: outer}   # also bottom, top
```

## Concentric layers

`layers` on a disk or a sphere gives each declared region a thickness, from the
centre outward; the shells share their faces, so the mesh is conforming and the
interfaces between them are found on it:

```yaml
geometry:
  space: 3d
  regions: [core, coat]
  boundaries: [surface]
  interfaces:
    bond: {between: [core, coat]}
  source:
    primitive: sphere
    layers: {core: 1 cm, coat: 2 mm}
    sides: {surface: outer}
```

## In 2d_axisymmetric

The section lives in the (r, z) plane, x being r. A disk centred on the axis is
a half-disk (a sphere once revolved) with an extra side, `axis`; an annulus
centred on the axis is a spherical shell; a disk away from the axis is a torus.

```yaml
geometry:
  space: 2d_axisymmetric
  regions: [shell]
  boundaries: [cavity, surface]
  source:
    primitive: annulus
    inner_radius: 1 cm
    outer_radius: 2 cm
    center: [0 m, 0 m]            # on the axis
    sides: {cavity: inner, surface: outer}   # axis: insulated by symmetry
```

## Combine shapes

Name the shapes, then build every region from them; name the boundaries by the
shape and side they lie on:

```yaml
geometry:
  space: 2d
  regions: [plate]
  boundaries: [rim, holes]
  source:
    shapes:
      board: {primitive: rectangle, size: [10 cm, 6 cm]}
      left: {primitive: disk, radius: 1 cm, center: [3 cm, 3 cm]}
      right: {primitive: disk, radius: 1 cm, center: [7 cm, 3 cm]}
    regions:
      plate: {difference: [board, {union: [left, right]}]}
    boundaries:
      rim: [board.xmin, board.xmax, board.ymin, board.ymax]
      holes: [left.outer, right.outer]
```

Check what each name took in the run manifest (`manifest.json`, key
`geometry`): the expression and exact area or volume of each region, the sides,
number of faces and size of each boundary, and how many outer faces were left
unnamed (they get the natural condition: insulated, for heat).

### Aligned sides of a union

Two shapes side by side share a straight top. Each side keeps its own name, so the two
halves can have different conditions:

```yaml
shapes:
  a: {primitive: rectangle, size: [1 m, 1 m]}
  b: {primitive: rectangle, size: [1 m, 1 m], origin: [1 m, 0 m]}
regions: {plate: {union: [a, b]}}
boundaries: {hot: a.ymax, cold: b.ymax}
```

With `top: [a.ymax, b.ymax]` instead, one boundary takes the whole top.

## Turn, mirror, move and repeat a shape

Every shape also takes `rotate`, `mirror`, `move` and `repeat` (ADR 0066). They are applied in
this order, whatever the order they are written in, to the shape made by its other fields:

```yaml
geometry:
  space: 3d
  regions: [plate]
  boundaries: [holes, second, base]
  source:
    shapes:
      block: {primitive: box, size: [10 cm, 5 cm, 1 cm]}
      hole:
        primitive: cylinder
        radius: 3 mm
        height: 1 cm
        origin: [1 cm, 2.5 cm, 0 cm]
        repeat: {count: 4, step: [2 cm, 0 cm, 0 cm]}   # four holes, 2 cm apart
    regions:
      plate: {difference: [block, hole]}                # hole is the four of them
    boundaries:
      holes: ["hole[1].outer", "hole[3].outer", "hole[4].outer"]
      second: hole[2].outer                             # one copy, counted from 1
      base: block.zmin
```

- `rotate: {angle: 30 deg, center: [2 m, 1 m]}` turns the shape about `center` (default: the
  origin). The angle has its unit (`deg`, `rad`, `turn`). In 2D a positive angle is
  counter-clockwise. In 3D add `axis`: `x`, `y`, `z` (the default) or a vector such as
  `[1, 1, 0]`; the turn follows the right-hand rule.
- `mirror: {normal: x, point: [0 m, 0 m]}` replaces the shape by its image across the plane (2D:
  the line) through `point` (default: the origin) with that normal, an axis or a vector.
- `move: [1 cm, 0 cm]` displaces it, one length per axis.
- `repeat: {count: 4, step: [2 cm, 0 cm]}` makes four copies in a line, the shape being the
  first. `repeat: {count: 6, angle: 60 deg, center: [0 m, 0 m]}` puts them around a centre (3D:
  around `axis`). A list of two makes a grid: `repeat: [{count: 4, step: [2 cm, 0 cm]}, {count: 3,
  step: [0 cm, 2 cm]}]`, whose copies are `hole[1,1]` to `hole[4,3]`.

The sides go with the shape: `plate.xmax` of a plate turned a quarter of a turn is the side that
was at the highest x, now at the top. `hole.outer` of a repeated shape is that side of every
copy; `hole[2].outer` is that of the second. Inside a `[...]` list YAML needs it in quotes
(`["hole[2].outer"]`); alone or in a `- ` list it does not. A region is made of all the copies.

In the [graphical interface](use-the-gui.md#build-the-geometry-from-shapes) these are the last fields
of a shape's form, and a click on a copy gives its side.

In 2d_axisymmetric every copy must end at r >= 0. A disk centred on the axis is its half: it can
only move along the axis or be mirrored across a line normal to it.

## Draw an outline of lines and arcs

A section that no primitive gives is written by its points (ADR 0066). `polygon` joins them by
lines, the last one to the first. `profile` has a `start` and `segments`, each a line to its
next point or an arc `through` a point on the way, and comes back to `start`:

```yaml
geometry:
  space: 2d
  regions: [bracket, door]
  boundaries: [arch, floor, foot]
  source:
    shapes:
      ell:                                    # an L
        primitive: polygon
        points: [[0 cm, 0 cm], [6 cm, 0 cm], [6 cm, 1 cm], [1 cm, 1 cm], [1 cm, 5 cm], [0 cm, 5 cm]]
      arched:
        primitive: profile
        start: [10 cm, 0 cm]
        segments:
          - {to: [14 cm, 0 cm], name: sill}
          - {to: [14 cm, 3 cm]}
          - {to: [10 cm, 3 cm], through: [12 cm, 5 cm], name: arch}
          - {to: [10 cm, 0 cm]}
    regions: {bracket: ell, door: arched}
    boundaries:
      arch: arched.arch
      floor: arched.sill
      foot: ell.side1                         # from the first point to the second
```

Each segment is a side. It has the `name` you give it or, without one, `side1`, `side2`... by its
place in the list. Name the segments that boundaries use: a point added before a segment changes
its number, not its name. The points may go round either way. Lengths take
[parameters](run-a-parameter-sweep.md), so an outline can be swept: `{to: [$w, 0 cm]}`.

A circle is two arcs. In 2d_axisymmetric the points are (r, z), all at r >= 0.

### Solids: extrude and revolve

In 3D the same outline, by `points` or by `start` and `segments`, makes a solid:

```yaml
geometry:
  space: 3d
  regions: [beam, cup]
  boundaries: [wall_end, inside]
  source:
    shapes:
      ell:
        primitive: extrude                    # the outline is in the xy plane, from z = 0
        points: [[0 cm, 0 cm], [6 cm, 0 cm], [6 cm, 1 cm], [1 cm, 1 cm], [1 cm, 5 cm], [0 cm, 5 cm]]
        height: 20 cm
      bowl:
        primitive: revolve                    # the outline is (r, z), turned about the z axis
        start: [0 cm, 0 cm]
        segments:
          - {to: [3 cm, 0 cm], name: base}
          - {to: [3 cm, 6 cm], name: outer}
          - {to: [2.5 cm, 6 cm], name: lip}
          - {to: [2.5 cm, 1 cm], name: inner}
          - {to: [0 cm, 1 cm], name: bottom}
          - {to: [0 cm, 0 cm]}                # along the axis: no face
        move: [20 cm, 0 cm, 0 cm]
    regions: {beam: ell, cup: bowl}
    boundaries:
      wall_end: ell.start
      inside: [bowl.inner, bowl.bottom]
```

- `extrude` adds the sides `start` (z = 0) and `end` (z = `height`).
- `revolve` goes a full turn, or by `angle` (`angle: 90 deg`), from the side of positive x towards
  positive y; then it also has `start` and `end`, the two cuts. The points are those of the
  2d_axisymmetric section of the same body. A segment on the axis makes no face, so it is no side.
- `rotate` and `move` put the solid anywhere else: `rotate: {angle: 90 deg, axis: y}` lays the axis
  along x.

A sharp tip (a cone) needs a mesh finer than Gmsh's default size there: if the mesh fails with
*overlapping facets*, set another `mesh.max_size` or `mesh.level`. If no size works, end the tip in a
small flat.

## Make a periodic cell

The sides of a cell cut by its inclusions can be [periodic](../reference/model-physics.md#periodic-conditions).
Here a quarter of a disk is in each corner, so `left` has three edges (disk, matrix, disk), and so
has `right`:

```yaml
geometry:
  space: 2d
  regions: [matrix, fibres]
  boundaries: [left, right, bottom, top]
  source:
    shapes:
      cell: {primitive: rectangle, size: [1 mm, 1 mm]}
      disk:
        primitive: disk
        radius: 0.3 mm
        repeat:
          - {count: 2, step: [1 mm, 0 mm]}
          - {count: 2, step: [0 mm, 1 mm]}
    regions:
      matrix: {difference: [cell, disk]}
      fibres: {intersection: [cell, disk]}
    boundaries: {left: cell.xmin, right: cell.xmax, bottom: cell.ymin, top: cell.ymax}
constraints:
  cell_x: {type: periodic, source: left, target: right, translation: [1 mm, 0 mm]}
  cell_y: {type: periodic, source: bottom, target: top, translation: [0 mm, 1 mm]}
```

Each edge of `right` gets the mesh of its image on `left`. A `revolve` with an `angle` gives a
sector: its sides `start` and `end` are the two cuts, for a `rotation`. To solve for the
effective conductivity of a cell, see
[Solve on a segmented image](solve-on-a-segmented-image.md).

## Common errors

Common errors and their fix (in 2D the messages say *edge* where 3D says *face*):

- *regions a and b overlap*: subtract one from the other
  (`b: {difference: [big, small]}`).
- *boundary x: no outer face on s.outer; they lie only between two regions*:
  that surface is an interface; declare it under `geometry.interfaces`.
- *face #n lies on sides of both boundaries x and y*: two sides share the face
  (a flush end); leave one of them out.
- *boundary x: no part of s.xmax is left on the result*: the side is inside another
  shape or was cut away; take it out of the list.
- *boundary x: s.ymax covers only part of an outer face*: a boundary takes whole
  faces. Name the side that covers the whole face, or make the region from shapes that
  end where the condition ends.
- *boundary x: no part of s[4].outer is left on the result*: that copy lies outside the
  region or inside another shape; name the copies that do have a face, or `s.outer` for all of
  them.
- *a 2d_axisymmetric shape must lie at r >= 0; after rotate it reaches r = -2 m*: the turn, the
  mirror or a copy takes the section across the axis; change its centre or add a `move`.
- *constraint cell_x: the translation does not map left onto right; ... has no counterpart*: the
  two sides of a periodic cell must be the same after the map. Look for an inclusion cut at one
  side and absent at the other, a side left out of a boundary, or a translation with few digits.
- *geometry.source.boundaries.x: s.outer is a side of a shape that no region uses*: use the shape in a
  region, or take the side out of the boundary.

- *it crosses or touches another segment at (1, 1) m; the other is side1*: the outline meets itself
  there; check the order of the points. An arc that should be tangent to a line crosses it when
  its points are rounded too much: give them more digits, or compute them from parameters.
- *the outline does not close*: the last segment of a `profile` ends where `start` is; add the one
  that comes back.
- *the outline touches the axis of the revolve at one point*: the solid would meet itself there;
  leave a gap, or run a segment along the axis.

`omphys validate` gives all of these that can be known without Gmsh: sizes, outlines, names of shapes and
sides. What needs the solids themselves, such as two regions that overlap, comes from the preview and
the run.

A shape that no region uses is a warning, not an error: `omphys validate` says *not used by
any region* at the shape, and the run goes on without it. The preview shows it apart, without
a region, so it can be placed before it is combined with the others.

Example: `examples/thermal/hollow_sphere`.
