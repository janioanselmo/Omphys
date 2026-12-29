# ADR 0075: Automatic mesh levels: coarse, normal, fine and very fine

- **Status:** Accepted (standing pre-approval; the [choices to confirm](#choices-to-confirm) are the author's)
- **Date:** 2026-12-29
- **Ticket:** `GUI_MESH_LEVELS`
- **Relates to:** ADR 0014 and 0046 (geometry sources), 0052 (periodic sides), 0056 (versions of the
  model file), 0062 (adaptive refinement)

## Context

Whoever makes a model has to know a cell size before the first run. It depends on the size of the body
and on its thinnest part, and it is where a beginner stops. Without `mesh.max_size` the cells have a
tenth of the body's diagonal, everywhere: a small hole or a thin wall gets one flat cell.

## Decision

An optional key, `mesh.level: coarse | normal | fine | very_fine`, lets Omphys choose the sizes from the
geometry. It is in the model file, so that the command line, a sweep that changes the geometry and
another person get the same mesh. The manifest records the sizes used.

### What a level is

Counts, not lengths ({py:class}`~omphys.domain.geometry.LevelRule`): cells along the diagonal of the body,
across a thin part, around a full circle, on a short edge; the growth of the size away from a detail;
and a limit of cells. The [model file reference](#mesh-level) has the table.

### How the sizes are found

In two passes, with Gmsh and numpy only:

1. The geometry is meshed coarsely. From each facet around a region a ray goes to the opposite side.
   Where the two sides are nearly parallel, its length is the thickness of the region. The curvature of
   the sides, the width of the faces and the length of the edges come from the geometry.
2. Each of them asks for a size where it is. The sizes grow away from it at the rate of the level, and
   the coarse mesh, with a size at each node, is the size field of the final mesh.

In 1D every layer gets its own number of cells. The faces of an STL file have no curvature and Gmsh cuts
their edges where it likes, so there only the thickness counts.

### How it combines with the other keys

| Key | With `level` |
| --- | --- |
| `max_size`, `min_size` | Refused: a level chooses these sizes. The message says to keep one of the two. |
| `refinements` | Work. The smallest size applies. One larger than the level's largest size is refused, because it would do nothing. |
| `adaptive`, `optimize`, `geometric_order` | Work as with a size: the level makes the first mesh. |
| a mesh file (`source.mesh`) | Refused: the mesh is used as it is. |
| `omphys verify` | Needs `max_size`, because it halves it. |

A new optional key is a compatible change (ADR 0056): the schema version stays 1. A file without `level`
does not reach the new code and has the mesh it had.

### No huge mesh by accident

The cells are estimated on the coarse mesh, before the final one: the integral of one over the size to
the power of the dimension. Above the limit of the level the smallest sizes are raised until the estimate
fits. The run then warns with the size the details asked for and the one they got. On the
geometries below the estimate was within 30 % of the cells made, from `normal` up.

- A curved side keeps at least 5 cells around it: with fewer Gmsh cannot close a cylinder, and may
  never end. If the cells are then more than twice the limit, the run is refused before meshing.
- The first pass has an estimate and a limit of its own (150 000 cells). It was needed: an
  early version took the poles of `examples/thermal/hollow_sphere`, which are edges without length, for tiny
  details, and `coarse` took 20 GB of memory in the first pass. Edges without length are no longer details,
  and a test keeps it so.
- Gmsh does not fall back to its second algorithm for faces, which did not end on long wires and cones.

### In the interface

The mesh step has the four levels and *By hand* above the view, and *See the mesh*, which makes the mesh of a run in
a process of its own (`api.preview(..., full_mesh=True)`) and tells its cells and quality. Sizes given by
hand are estimated in the same way before any mesh: a preview of a size in the wrong unit is drawn
coarsely, and the interface asks before a mesh or a run of more than a million cells. A command
line run is not stopped, because the size was written on purpose.

## Measurements

Measured on 2026-12-29 with dolfinx 0.11 and Gmsh 4.15, in serial, one run at a time, on a PC with 8 cores that other
work kept between 6 and 100 % busy: the times are only an order of magnitude, the cells and errors do not depend on it.
Errors are relative (temperatures: of the rise) to an exact solution, except the ones marked: † published
values, ‡ the same model with much finer cells. *By hand* is the size in the example's file.

**Cells and error of each level**

| Case | By hand | `coarse` | `normal` | `fine` | `very_fine` |
| --- | --- | --- | --- | --- | --- |
| Insulated pipe, axisymmetric, degree 1: temperature | 290: 0.13 % | 164: 0.05 % | 588: 0.03 % | 2 320: 0.01 % | 9 214: 0.005 % |
| Thin fin, 2D, degree 1: temperature of the tip | 2 080: 0.004 % | 406: 0.004 % | 1 976: 0.004 % | 3 968: 0.004 % | 10 884: 0.004 % |
| Slender cantilever, 2D, degree 2: deflection | 834: 0.10 % | 166: 0.13 % | 618: 0.10 % | 1 254: 0.09 % | 3 394: 0.09 % |
| **The same, degree 1** | 834: 7.7 % | 166: **32 %** | 618: **11 %** | 1 254: **5.9 %** | 3 394: 2.2 % |
| Small hole in a plate, 2D, degree 2: peak stress | 932: 34 % | 281: **17 %** | 1 035: **5.5 %** | 3 896: 1.4 % | 15 122: 0.4 % |
| Plate capacitor, axisymmetric, degree 2: charge ‡ | 14 792: 0.23 % | 367: 0.97 % | 1 318: 0.29 % | 4 560: 0.16 % | 17 128: 0.07 % |
| Driven cavity, 2D, degree 2 and 1: velocity † | 3 696: 0.01 % | 274: 0.09 % | 1 096: 0.04 % | 4 206: 0.01 % | 16 702: 0.004 % |
| Re-entrant corner, 2D, degree 1: energy | 4 670: 0.05 % | 230: 1.2 % | 810: 0.5 % | 3 242: 0.2 % | 12 532: 0.08 % |
| **Boundary layer of a flow (`pde`), 2D, degree 1: value inside it** | 36 844: 0.2 % | 86: **36 %** | 328: **18 %** | 846: **7.0 %** | 3 360: 1.3 % |
| Hollow sphere, 3D, degree 2, flat facets: heat flow | 18 164: 0.7 % | 473: 5.8 % | 2 482: 2.5 % | 11 601: 1.0 % | 45 451: 0.4 % |
| The same with `geometric_order: 2` | | 473: 0.6 % | 2 482: 0.1 % | 11 601: 0.02 % | 45 451: 0.003 % |
| Small cavity in a block, 3D, degree 2: temperature rise | 7 126: 11 % | 2 964: 9.2 % | 9 989: 2.6 % | 34 090: 0.8 % | 113 582: 0.5 % |
| Circuit board, thin layers, 3D, degree 2: temperature ‡ | 52 253: 0.07 % | 7 997: 0.5 % | 46 458: 0.1 % | 146 949: 0.2 % | 302 946: 0.01 % |
| **The same, degree 1** | 52 253: 9.7 % | 7 997: **16 %** | 46 458: **8.5 %** | 146 949: **8.5 %** | 302 946: **7.0 %** |

In the small hole and the small cavity the size by hand was a plain fraction of the body, what a beginner would write.
The whole run took 3 to 20 s in most rows; the longest was the board at `very_fine`, 87 s.

**What a level does not solve:**

- **Bending and thin layers with elements of degree 1.** Two or three flat cells of degree 1 across a thin part are too
  stiff, or conduct badly between the layers. In the board a finer level hardly helps. Write
  `discretization: {degree: 2}`: without it a solid has degree 1.
- **What the solution does inside the body.** A boundary layer, a hot spot or a front is not in the shape. Use
  `refinements` or `adaptive`.
- **Curved sides in 3D.** The facets cut the volume; `geometric_order: 2` gains more than a finer level.
- **The peak at a small detail at `coarse`**, which is for trying a model out.

**Making the mesh** (Gmsh only)

| Geometry | `coarse` | `normal` | `fine` | `very_fine` |
| --- | --- | --- | --- | --- |
| Bracket with a hole, 2D | 222, 0.2 s, 0.80 | 774, 0.2 s, 0.78 | 2 775, 0.3 s, 0.78 | 10 455, 0.9 s, 0.72 |
| Copper trace on a board, 2D | 1 511, 0.2 s, 0.58 | 5 361, 0.3 s, 0.69 | 9 947, 0.5 s, 0.68 | 23 928, 1.5 s, 0.70 |
| Hollow sphere, 3D | 458, 1.1 s, 0.34 | 2 415, 0.9 s, 0.30 | 11 764, 1.2 s, 0.30 | 45 414, 2.3 s, 0.25 |
| Two needles in a block, 3D | 2 921, 0.7 s, 0.20 | 10 120, 1.0 s, 0.30 | 33 107, 1.5 s, 0.22 | 102 354, 5.4 s, 0.21 |
| Circuit board, 3D | 7 779, 1.1 s, 0.00 | 46 849, 2.8 s, 0.31 | 147 634, 9.4 s, 0.24 | 304 284, 22.4 s, 0.24 |
| Part from an STL file, 3D | 581, 0.6 s, 0.23 | 2 368, 0.6 s, 0.30 | 7 176, 0.8 s, 0.30 | 25 683, 1.9 s, 0.30 |
| Block with 36 holes, 3D | 46 857, 21.9 s, 0.28; limited | 114 746, 25.4 s, 0.28; limited | 330 834, 32.4 s, 0.18; limited | 888 675, 82.3 s, 0.26; limited |
| Heat sink with thin fins, 3D | 33 191, 8.2 s, 0.03; limited | 106 737, 13.4 s, 0.00; limited | 314 925, 31.1 s, 0.00; limited | 972 847, 75.3 s, 0.16; limited |
| Sheet, 1 m by 1 mm, 3D | 32 656, 5.3 s, 0.00; limited | 106 497, 17.8 s, 0.00; limited | 323 958, 76.0 s, 0.00; limited | not measured |

Each cell has the number of cells, the time and the quality of the worst one (SICN; 1 is ideal). *Limited*: the
details would need more cells than the level allows. The sheet at `very_fine` was stopped by the time limit of the
measurement, 200 s. The heat sink and the sheet have flat cells at some levels (10 to 307 of them): where a
part is that thin, one sharp cell in a corner is hard to avoid, and the run warns.

## Alternatives considered

- **Only in the interface, which would write a `max_size`:** a sweep that changes a thickness, or the
  file in the hands of another person, would keep the size of the first geometry.
- **One size for the whole body, from its diagonal or its volume:** it misses the thin parts and small
  holes, which are what a beginner does not see.
- **Gmsh's own size from curvature alone:** it does not see a flat thin wall, and makes the whole length of
  a hole fine without a limit.
- **Sizes at the nearest point of the boundary plus its distance** (tried first): the size jumps between
  two points, and Gmsh took minutes on the edges.
- **Refuse to mesh above the limit:** the user would be left without a mesh and without a size to write.
- **Always adaptive:** the best answer where it applies (ADR 0062), but it solves many times and does not
  take every physics.

## Consequences

- A model can be written without knowing a cell size. New models of the interface start at `normal`;
  the examples keep their sizes.
- The meshing takes two passes. The first adds from a tenth of a second to a few seconds.
- The numbers behind the levels may improve in a later version, and the mesh of the same file will then
  change a little. The manifest has the sizes used, for whoever needs the same mesh: write them as
  `max_size` and `refinements`.

## Choices to confirm

1. The four names, and `normal` for new models.
2. The limits of cells: 50 000 (2D) and 100 000 (3D) for `normal`, up to 400 000 and 800 000 for `very_fine`.
3. `level` with `max_size` is an error, not "the level with a ceiling".
4. `coarse` puts one cell across a thin part in 3D: fast, but with flat cells, and the run warns of them.
5. The numbers of the levels may change in a minor version.
6. Details too long and thin for the limit are refused, not meshed anyway.

## Known limits

- The sharp tip of a cone often makes Gmsh 4.15 fail, whatever the size. The run stops with Gmsh's message.
