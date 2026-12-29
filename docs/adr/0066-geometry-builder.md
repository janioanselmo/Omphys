# ADR 0066: Geometry is built in the graphical interface as a list of operations kept in the model file

- **Status:** Accepted (Jânio, 2026-12-24): stages 1 to 3 now, 4 and 5 decided after using them
- **Date:** 2026-12-24
- **Ticket:** `GUI_GEOMETRY_BUILDER`
- **Amends:** ADR 0036 ("Out of scope: drawing CAD, a parametric geometry kernel") and
  ADR 0009 ("Building our own CAD or GUI is out of scope")
- **Relates to:** ADR 0046 (shapes and booleans), ADR 0014 (CAD files), ADR 0020 (interfaces),
  ADR 0015 (expressions), ADR 0056 (versions of the schema)

## Context

Jânio, 2026-12-24: the interface needs a place to create the geometry (circles, lines, union,
intersection and the other parts).

What exists, read in the code on 2026-12-24:

| | Model file | Interface |
| --- | --- | --- |
| One primitive: interval, rectangle, disk, annulus, box, cylinder, sphere | yes | yes, *Geometry → Primitive* |
| CAD files, STL, meshes | yes | yes |
| Union, difference, intersection of shapes, nested (ADR 0046) | yes | no: written in the YAML tab |
| Picking a face of such a geometry to name it | – | no: the interface says that the faces "are named there" |
| Move, rotate, mirror, repeat | position of each shape only | no |
| Polygon, line, arc, curve | no | no |
| Extrusion, revolution | no | no |
| Fillet, chamfer | no | no |

So the first gap is in the interface and the second in the core. ADR 0036 left drawing to other
programs for cost. That still holds for a constrained sketcher, but not for the parts most models
are made of: a plate with holes, layers, a tube, an axisymmetric section.

ADR 0046 names a boundary by the *side of a shape* it lies on (`hole.outer`), tested on the
geometry, not on the history of the booleans. This is what makes a builder possible without the
usual problem of names that change when the model changes, and every new shape must keep it.

## Decision

1. **The model file stays the only source.** The builder writes `geometry.source.shapes`,
   `regions` and `boundaries`. No project format of the interface, no hidden history: what is
   built can be read, compared, swept and run without the interface.

2. **A list of operations.** The outline shows the shapes and the operations in order; each has a
   form (generated from the schema, ADR 0036) and can be edited, renamed, disabled in the view and
   removed. Lengths accept parameters, so a sweep changes the geometry. The 3D view follows
   through the geometry-only preview that exists.

3. **Names by picking.** A click on a face of the result gives the side it lies on
   (`plate.xmax`), and the interface adds it to a boundary. The core gives this, since it knows the
   shapes: the preview lists, for each outer face, the sides that hold it.

4. **Transformations** as fields of a shape in the core: `move`, `rotate` (axis, angle, centre), `mirror`
   and `repeat` (in a line, a grid or around an axis). Sides are tested in the shape's own axes, by
   the inverse transformation, so the names stay: `hole.outer` takes every copy, and
   `hole[2].outer` one of them.

5. **Profiles** as a new shape in 2D: `polygon` (points) and `profile` (segments, each a line or an
   arc, with an optional name). Each segment is a side. `extrude` and `revolve` make a 3D shape from
   a profile: its sides are those of the segments plus `start` and `end`.

6. **The kernel stays OpenCASCADE through Gmsh.** No other geometry library and no kernel of our own.

7. **Not here:** a sketcher with constraints (tangent, parallel, driving dimensions),
   assemblies, free surfaces. FreeCAD does them, and its geometry is read today (STEP, and the
   add-on of ADR 0021).

### Stages

Each is useful alone, and the first three need no decision about the later ones.

| Stage | Core | Interface |
| --- | --- | --- |
| 1. Shapes and booleans | preview gives the sides of each outer face | list of shapes and regions, union, difference, intersection from the selection, naming by click |
| 2. Transformations | `move`, `rotate`, `mirror`, `repeat` | forms; the copies in the view |
| 3. Profiles | `polygon`, `profile`, `extrude`, `revolve` | table of points with a live drawing |
| 4. Drawing with the mouse | none expected | lines, circles, arcs and rectangles on a plane, snapping to the grid and to points; writes stage 3's shapes |
| 5. Finishing | cone, torus, helix; `fillet` and `chamfer` | forms; edges chosen by picking |

Stage 5 has the open problem: a fillet makes faces that lie on no side of a shape, and it is applied
to edges, which have no name today. It needs its own design, so it comes last.

### In the file (stages 2 and 3; the keys are settled in their PRs)

```yaml
geometry:
  space: 3d
  regions: [plate]
  boundaries: [holes, base]
  source:
    shapes:
      block: {primitive: box, size: [L, 5 cm, 1 cm]}
      hole:
        primitive: cylinder
        radius: 3 mm
        height: 1 cm
        origin: [1 cm, 2.5 cm, 0 cm]
        repeat: {count: 4, step: [2 cm, 0 cm, 0 cm]}
    regions:
      plate: {difference: [block, hole]}
    boundaries:
      holes: hole.outer
      base: block.zmin
parameters: {L: 10 cm}
```

The keys of stage 2, as settled in its PR (see the notes from the implementation):

```yaml
hole:
  primitive: cylinder
  radius: 3 mm
  height: 1 cm
  rotate: {angle: 90 deg, axis: x, center: [0 m, 0 m, 0 m]}   # 2D: no axis
  mirror: {normal: z, point: [0 m, 0 m, 0 m]}                  # normal: x, y, z or [1, 1, 0]
  move: [1 cm, 2.5 cm, 0 cm]
  repeat: {count: 4, step: [2 cm, 0 cm, 0 cm]}                 # or {count, angle, axis, center}
```

The keys are additions to `schema_version: 1`: no existing file changes its meaning (ADR 0056).

### Verification

1. **Round trip:** a geometry built in the interface and the same written by hand give the same
   file; opening and saving one that was not edited gives it back byte by byte, as today.
2. **Exact sizes:** areas and volumes from OpenCASCADE against formulas: plate with four holes,
   solid of revolution against Pappus's theorem, mirrored and rotated bodies.
3. **Names:** each side of each shape after every operation, in 2D, axisymmetric and 3D; with aligned
   and coplanar sides; the outer faces listed by the preview add up to the outer surface. A listed
   side that takes no face is an error, never silence.
4. **A solution:** heat conduction in a body built with a rotation and with a profile, equal to the
   same body without them.
5. **Interface:** offscreen tests as the others (ADR 0036): build, pick, rename, undo, and the time
   from an edit to the new view.

### Effort

Assumed, to be revised after stage 1: stages 1 and 2, two PRs each; stage 3, three; stage 4, three;
stage 5, a design note and two or three. The interface is the larger part of 1 and 4.

## Alternatives considered

- **Leave it to FreeCAD** (today's rule). No work and a complete CAD, but another program to install
  and learn for a plate with a hole, and the parameters of the geometry are then outside the model.
- **A complete CAD in the interface,** with a constrained sketcher. Years of work, for something that
  exists and is free.
- **Embed FreeCAD's sketcher.** It is not a package that can be installed with `pip`, brings its own
  Qt, and would make the interface depend on FreeCAD (ADR 0009 keeps it optional).
- **Another library over OpenCASCADE** (CadQuery, build123d). Good languages for scripts, but a second
  copy of the kernel next to Gmsh's, with its own version, and names by selectors, not by sides. The
  result can already come in as STEP.
- **A file of the interface's own** with the history. The model would no longer be one file that
  runs anywhere.

## Consequences

- Common parts are made without leaving Omphys, and their dimensions can be swept.
- The core's shapes grow, with tests of names for each one: that is where the cost is.
- The interface has a second way to edit the same text; the form, the YAML tab and the view must
  always say the same.
- Users will ask for constraints. The answer stays FreeCAD, and the documentation says so.
- Defects of the boolean shapes reach more people. One was reported on 2026-12-24 (listed sides that
  may be lost, without a warning, when a union joins aligned ones) and must be closed before stage 1.

## Open questions (for the author)

**Decision (Jânio, 2026-12-24: "aprovo a ADR 0066 com a sua sugestão"):** the suggestions below are
accepted. Stages 4 and 5 come back to the author after stages 1 to 3 are in use.

1. **How far to go now?** Suggestion: approve stages 1 to 3, and decide 4 and 5 after using them.
2. **Which comes first, 2D or 3D?** Suggestion: both in stages 1 and 2, since the core treats them
   alike; in stage 3, 2D and axisymmetric profiles before extrusion and revolution.
3. **How are lengths typed in the drawing of stage 4:** snapping to a grid, or a box for the exact
   value after each click? Suggestion: both; the value typed wins.
4. **Undo:** the interface undoes edits of the text. Suggestion: each operation is one edit, so the
   same undo serves.

## Not confirmed

- That the preview is fast enough to follow a drag in stage 4. Measured so far: 0.1 to 1.4 s per
  example to build the preview (ADR 0036's record), good for forms and not for dragging, which would
  have to draw the shape itself and rebuild at the end.
- That OpenCASCADE through Gmsh gives reliable fillets on the results of booleans.
- That the helix of stage 5 meshes well.

## Notes from the implementation

- **2026-12-24, stage 1, core.** `GeometryPreview.faces` lists every outer face (2D: edge; 1D:
  point) and every face between two regions (`interface`), each with its regions, its size and the
  sides that hold it. A face that a union made of aligned sides has none of its own: `partial` lists
  the sides that hold part of it, and `joint` says that together they hold it all. Only
  `geometry.source.shapes` fills the list. It is found by the test that gives the boundaries their
  faces (`sides.py`, addendum of ADR 0046), and took 0.02 to 0.3 s in the five examples with
  shapes. The schema of a shape says which primitives take each field (`x-omphys-primitives`), for
  its form.
- **2026-12-24, stage 1, interface.** `omphys_gui.model.builder` has the edits (no Qt) and
  `omphys_gui.qt.builder` the panel above the geometry's form. Choices the text above leaves open:
  - The first shape is also a region, so that there is something to see. The next ones are a
    warning until a region uses them (`not used by any region`), shown at the shape; the view draws
    them translucent and proposes no boundary on them.
  - An operation replaces the regions it takes, except those a difference takes away (inclusions).
    What named a region taken names the result.
  - Of the sides that hold a face, the one that takes the fewest other faces is written; aligned
    sides that hold it only together are written together.
  - Removing a shape removes it from the expressions; a region or boundary left with nothing goes
    too, and what refers to it is left for the check to mark.
  - Not done: disabling a shape in the view (point 2 of the decision).
- **2026-12-24, a shape in no region.** It is a warning at `geometry.source.shapes.<name>`, no
  longer an error (see the author's answers below). A run goes on without it and lists it in the
  report (`unused_shapes`). The preview builds it in a Gmsh model of its own, so the regions, their
  mesh and `faces` are the same with and without it; its cells come with no region, in entities of
  their own, and `GeometryPreview.unused` says which are whose. A boundary that lists one of its
  sides is still an error.

- **2026-12-24, stage 2, core.** The keys of a shape, each optional, applied in this order
  whatever the order they are written in: `rotate: {angle, center, axis}`, `mirror: {normal,
  point}`, `move: [lengths]`, `repeat: {count, step}` or `{count, angle, center, axis}`. Chosen
  here, the ADR having left them to the PR, and still to be confirmed by the author:
  1. *One fixed order* (rotate, mirror, move, repeat) and one of each, since they are fields of
     a shape and not a list: the form and the file say the same whatever the order of the keys.
  2. *Angles carry their unit* (`30 deg`, `0.5 rad`, `0.25 turn`); a bare number is refused. In
     2D a positive angle is counter-clockwise and there is no `axis`; in 3D `axis` is `x`, `y`,
     `z` (the default, as for a cylinder) or a vector of plain numbers, right-hand rule. `center`
     and `point` default to the origin. In 1D there is no `rotate`.
  3. *`mirror` replaces the shape by its image*; it makes no copy. `normal` is an axis or a
     vector, and is always given.
  4. *`count` includes the shape itself* (`count: 4` is four holes); `step` and `angle` are from
     one copy to the next. Copies that would coincide are refused: a zero step or angle, or
     copies around an axis that go round a full turn.
  5. *A grid is a list of two repeats* (three in 3D at most): `repeat: [{count: 4, step: ...},
     {count: 3, step: ...}]`. No key of its own.
  6. *Copies are numbered from 1*, one number per repeat: `hole[2].outer`, `hole[2,3].outer`;
     `hole[1]` is the shape itself. `hole.outer` is that side of every copy, and is an error only
     if no copy has a face on it; a copy named alone must have one. A region expression names the
     shape, which is then all its copies; one copy cannot be used alone in a region. In YAML the
     brackets need quotes inside a `[...]` list (`["hole[2].outer"]`), not when written alone.
  7. *The preview lists the copy* (`hole[2].outer`) in `GeometryPreview.faces`, not `hole.outer`:
     the interface can drop the `[2]` to name them all.
  8. *2d_axisymmetric:* what counts is where each copy ends: all of it at r >= 0. A disk centred
     on the axis (its half) may only move along the axis or be mirrored across a line normal to
     it. The error is at the last transformation written, or at `repeat` for a copy.
  9. *No scaling:* the ADR does not list it, and the sides are tested with one tolerance in metres.

  How it is made: a copy is its shape and a rigid motion (a matrix and an offset, in metres), and
  a side is tested in the shape's own axes by the inverse motion, so `plate.xmax` is still the side
  that was at the highest x. Gmsh receives only a turn and a translation. A reflection through
  Gmsh turned the planes and the cylinder of a body into splines (measured, Gmsh 4.15: the volume
  of a drilled block came out 5e-4 off), so a mirrored shape is built as the turned one that
  occupies the same place, every primitive being its own mirror image; its volume is exact, its
  faces stay planes and cylinders, and its cells are not inverted. Stage 3's profiles have no such
  symmetry and will mirror their points instead. A model with no transformation goes through the
  code of before.

- **2026-12-25, stage 2, interface.** The core did not change. `omphys_gui.model.transforms` has
  the starting values and the edits of `repeat` (no Qt). Choices made here, to be confirmed by the
  author:
  1. *Rotate, mirror and repeat are groups with a box to turn them on*, at the end of the shape's
     form, in the order they are applied; *move* is a line. Off means that the key is not in the
     file. A rotation starts at 0 deg, a mirror at the origin across x (2d_axisymmetric: y, the
     axis) and a repeat with two copies 10 cm apart.
  2. *Repeat has two lists that are no key of the file:* how the copies are placed (along a line,
     around an axis) and the number of directions (up to one per dimension of the space), which writes one map or a list. From a line to
     a ring, the angle starts at a full turn divided by the count.
  3. *A click gives the side of the copy,* `hole[2].outer`. Faces taken together that are all the
     copies with a face on the outside are written `hole.outer`, which is also in the menu of sides.
     A click on a copy of a boundary that holds `hole.outer` takes it out and names the others.
  4. *Hiding a shape hides the faces that are its own*: those that lie on its sides and on no side of
     a shape shown (a side that holds only part of a face another holds whole does not count), its
     cells when no region uses it and, in 2D, a region with no other face around it. The geometry is not built again
     without it: hiding a hole takes its wall away and does not fill it. Hidden faces are not picked,
     by click or rectangle, and hide nothing. The state is the view's: not saved, not undone, kept
     when the shape is renamed.
  5. *A change of the number of directions, or a repeat taken out, leaves the names of copies already
     written*, for the check to mark, as when a region is removed.

  Measured (Windows 11, 4 cores, other work running): 1.7 to 3.2 s to build the view of a plate with a
  2 x 2 grid of holes, after the 0.8 s the interface waits for the next key.

- **2026-12-25, stage 3, core.** Four kinds of shape, made from an outline. The keys, chosen here
  and to be confirmed by the author:

  ```yaml
  ell: {primitive: polygon, points: [[0 cm, 0 cm], [4 cm, 0 cm], [0 cm, 3 cm]]}
  eye:
    primitive: profile
    start: [0 cm, 0 cm]
    segments:
      - {to: [4 cm, 0 cm], name: base}
      - {to: [0 cm, 0 cm], through: [2 cm, 1 cm]}
  beam: {primitive: extrude, points: [...], height: 2 m}        # or start and segments
  vase: {primitive: revolve, points: [...], angle: 90 deg}      # angle: a full turn if absent
  ```

  1. *An arc is given by a point it passes through* (`through`), which leaves no doubt of the
     centre, the direction or which of two arcs it is. No centre, radius or bulge.
  2. *A polygon closes by itself; a profile has to come back to `start`,* and is refused if it does
     not, so that a forgotten segment is not made up.
  3. *The sides are the segments:* the `name` given, or `side1`, `side2`... by place. `start` and
     `end` are the flat sides of a solid and cannot name a segment; nor can `side3` name the
     second one.
  4. *`extrude` and `revolve` have the outline in their own keys,* not the name of a 2D shape: every
     shape of a 3D model is then 3D, and stands alone.
  5. *`extrude` takes the xy plane along +z; `revolve` takes (r, z) about z,* the same numbers as the
     2d_axisymmetric section of the body. Other places are `rotate` and `move`; there is no `axis`.
  6. *A segment on the axis of a `revolve` is no side,* since it makes no face; naming it is an error
     that says so. In 2d_axisymmetric it is an edge, so there it is a side.
  7. *An outline that touches the axis of a `revolve` at one point only is refused:* the solid would
     meet itself there.
  8. *Only in `shapes`:* `geometry.source.primitive` does not take the four kinds.

  How it is made: the outline is checked without Gmsh (`omphys.domain.geometry.contour`): crossing,
  touching and overlapping segments, lines and arcs, each error at the point or segment. Two points
  closer than 1e-7 m, the fixed precision of OpenCASCADE, are one. A mirrored copy is made from the
  mirrored points and then turned and moved: areas and volumes stay exact to rounding (1e-12
  relative for a mirrored L, 1e-9 for a mirrored quarter of a cone), and the cells are not inverted.
  The face of a revolved line almost square to the axis may come out a plane or a cone, so
  `SideShape.is_flat` may now say that it does not know.

  Measured (Windows 11, 4 cores, other work running): the preview of an outline of 50 points took
  2 s, of 100 points 5 s in 2D and 14 s extruded; nearly all of it goes to comparing each face with
  its neighbours' sides. A cone with Gmsh's default mesh size fails with overlapping facets at its
  tip, the kernel's own cone too; with a size of a third of its radius it does not.

- **2026-12-25, stage 3, interface.** A shape made from an outline has one table in its form, for
  `points` and for `start` with `segments`: a row is a corner and the segment that leaves it. A
  drawing under it follows the typing, read by the same code as a run
  (`omphys.interfaces.outlines`), without Gmsh. Choices for the author to confirm:

  1. **The boundaries follow the sides.** `side1`, `side2`... count from the first corner, so a
     corner added or removed would leave a boundary on another face. Each edit of the table changes
     the boundaries with it: a side split in two is both in its boundary, two sides that become one
     are that one, and a side given a name is changed there. A hand edit of the file does not do
     this.
  2. **An arc or a name turns a `polygon` into a `profile`**, in the same step to undo. The
     comments inside `points` do not survive that change; all others do.
  3. **A new corner is in the middle of the side**, written in the unit of the corner before it, as
     a number even when that corner uses a parameter. An arc is split into two arcs of the same
     circle.
  4. **These shapes are only in *Add shape***, not in *Geometry → Primitive*, as in the file.

  Measured on a notebook with other work running: 0.2 s for the first drawing, then 0.04 s, 0.14 s
  and 0.3 s per key typed with 10, 50 and 100 corners, most of it reading the units.

- **2026-12-29, the tools above the view.** Asked by Jânio on 2026-12-29 ("more tools to rotate, make,
  create and edit the geometry", keeping it simple). Nothing new is written in the model: a bar above
  the view, in the step *Geometry*, brings what was in menus and at the end of forms
  (`omphys_gui.model.geometry_tools`, no Qt, says what each tool acts on or what is missing).
  Choices made here, to be confirmed by the author:
  1. *The buttons left the panel of the list,* which keeps *Rename* and *Remove*: one place for each
     action.
  2. *A shape selected alone, in no region yet, is combined with the only region* of the model:
     what was just created is cut without selecting two rows.
  3. *Only a new region asks for its name.* The result of combining a region keeps the name of that
     region.
  4. *A transformation is turned on with its starting value, and the keyboard goes to its first
     number;* `move` starts at zero, in the unit of the shape.
  5. *A geometry that is one primitive becomes a shape at the first tool used,* now with the comments of
     its fields, which were lost before.

  A plate with a hole moved and repeated took 11 clicks, and scrolling the form, and takes 7; the values typed are not counted.

- **2026-12-29, handles to move and turn a shape.** The shape selected has an arrow for each axis and an arc
  in the view (`omphys_gui.model.placing`, no Qt nor VTK; `omphys_gui.view3d.handles`), and a row above
  the view has the same values, to be typed. The core did not change. This answers the first point of
  *Not confirmed*: while dragging, the view moves an outline taken from the preview it already has, and Gmsh
  runs once, after the button is released. Choices made here, to be confirmed by the author:
  1. *The arrows write `move`, along the axes of the model,* since it comes after `rotate` and `mirror`; the arc
     writes `rotate`, and in a mirrored shape its sign is reversed so that the shape turns with the mouse.
  2. *A shape not turned yet turns about its middle:* `center` is written, as a number, read from the mesh and
     rounded. If its sizes are then swept, the centre stays where it was.
  3. *One arc, about the axis the shape has* (z when new; x for a cylinder or a revolved shape along z,
     where z would change nothing). Another axis is chosen in the form.
  4. *Steps of 1, 2 or 5 times a power of ten,* of some four pixels, and 5 deg for angles; the value itself is
     rounded, not only the change.
  5. *A parameter is never written over:* its handle is grey, with the reason. An arc whose place depends on a
     parameter is not drawn, and the angle can still be typed.
  6. *The zoom stays* when the new geometry has the same outer size as the one before.

  Checked against the motions that a run uses (`read_motions`): the outline ends where the run puts the
  shape, with rotation, mirror and move together, to 1e-12 m.

- **2026-12-29, stage 4, drawing with the mouse.** *Draw*, in the tools above the view, shows a squared
  sheet in the place of the view (`omphys_gui.model.drawing`, no Qt; `omphys_gui.qt.drawing`). It writes
  `points` of a `polygon`, `extrude` or `revolve`: neither the core nor the model file changed. The sheet draws the
  lines itself, over the edges of the last preview, and Gmsh runs once, when the outline is closed; so nothing
  waits for it, and it works where there is no OpenGL. Choices made here, to be confirmed by the author:
  1. *How lengths are typed (open question 3).* No box after each click: one field over the sheet has the
     keyboard all the time. One number is the length of the next line, the way the pointer is, in
     steps of 15 degrees (exact when the pointer is on a corner); two are the place of the point.
     What was understood is drawn before Enter, and a value typed wins over a click.
  2. *`2,5` is 2.5,* as in the row of the handles; two values need a space or a semicolon (`2, 5`, `2 5`, `2; 5`). What is only
     shown on the sheet has a point and is written as it can be typed, `(2.5, 1)`, like the fields, the
     tables and the model file (first it had the decimal sign of the system; changed on the same day).
  3. *The pointer goes* to a corner within 10 pixels, else in line with one within 6, else to the grid, whose
     lines are 1, 2 or 5 times a power of ten and 16 pixels apart or more. There is no way to turn it off:
     a closer view has a finer grid, and any value can be typed.
  4. *A line that crosses or touches another is refused when it is drawn,* not at the end. Closing asks the
     same reader as a run.
  5. *Straight lines only.* Arcs need a second way to click; a side becomes an arc in the table of stage 3.
     Moving a point with the mouse after the outline is closed is not done either: the table does it.
  6. *3D draws on the base plane,* z = 0, seen from above, for `extrude`, and on (r, z) for `revolve`; `move` and
     `rotate` take the solid elsewhere. Under a `revolve` the sheet is blank.
  7. *Values are written as numbers,* in the unit of the drawing: that of the first length of the geometry,
     or cm. A parameter goes in the table afterwards.

  An L-shaped plate takes 8 clicks and nothing typed. Before, it took 6 clicks and 8 values typed in the table.

### Answers of the author on stage 1 (2026-12-24)

Jânio, 2026-12-24: "aceito as seis sugestões da etapa 1 da interface":

1. The first shape added is also the first region.
2. A shape in no region yet is a warning, and the preview shows it.
3. A region taken away by a difference stays (an inclusion).
4. Removing a shape also removes the regions and boundaries it leaves empty.
5. The rest stays as made: the panel does not work on CAD sources, and of the sides that hold a face
   it writes the one that takes the fewest other faces.
6. Disabling a shape in the view comes with stage 2.

### Answers of the author on stage 2 (2026-12-24)

Jânio, 2026-12-24: "aceito as três escolhas das transformações de formas": the order is always
rotate, mirror, move, repeat; `mirror` replaces the shape, without a copy; there is no scaling.
The other choices listed above under stage 2 were not put to the author one by one.

### Answers of the author on the interface of stage 2 (2026-12-25)

Jânio, 2026-12-25: "aceito as cinco escolhas da etapa 2 da GUI": the five choices of the note of
2026-12-25 above stay as made.

### Answers of the author on stage 3 (2026-12-25)

Jânio, 2026-12-25: "aceito as oito escolhas da geometria e as sete das baterias": the choices of the
two notes of stage 3 above, core and interface, stay as made.
