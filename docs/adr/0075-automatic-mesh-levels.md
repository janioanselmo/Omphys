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
geometries below the estimate was within 25 % of the cells made, from `normal` up.

- A curved side keeps at least 5 cells around it: with fewer Gmsh cannot close a cylinder, and may
  never end. If the cells are then more than twice the limit, the run is refused before meshing.
- The first pass has an estimate and a limit of its own (150 000 cells). It was needed: an
  early version took the poles of `examples/thermal/hollow_sphere`, which are edges without length, for tiny
  details, and `coarse` took 20 GB of memory in the first pass. Edges without length are no longer details,
  and a test keeps it so.
- Gmsh does not fall back to its second algorithm for faces, which did not end on long wires and cones.

## Measurements

@@TABLES@@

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
