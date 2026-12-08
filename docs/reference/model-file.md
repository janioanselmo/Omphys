# Model file (`schema_version: 1`)

A model is a YAML file. Check it with `omphys validate model.yaml`; get the JSON
Schema for editor autocompletion with `omphys schema -o omphys.schema.json`.

Physical values are text with a unit (`"5 mm"`, `"25 W/(m^2*K)"`, `"37 degC"`);
a bare number is dimensionless. A lone `degC` is an absolute temperature.
Where a list of names is expected, a single name may be written without brackets.

```yaml
schema_version: 1                 # required
name: copper_slab                 # letters, digits, _ - . ; starts with a letter
description: Free text.

geometry:
  space: 3d                       # 1d | 2d | 2d_axisymmetric (x = r, y = z) | 3d
  source: {...}                   # how to build it; see "Geometry source" below
  regions: [slab]                 # at least one
  boundaries: [hot_face, cold_face]

mesh:                             # optional
  max_size: 5 mm
  min_size: 1 mm
  geometric_order: 1              # 1 | 2
  cell_shape: simplex             # simplex | hypercube

materials:
  copper:                         # assignment label
    library: metals/copper        # from the material library, or omit and give properties
    regions: slab
    properties:                   # inline values, or overrides of the library material
      thermal_conductivity: 390 W/(m*K)          # short form; cites "model" by default
      heat_capacity: {value: 385 J/(kg*K), reference: book}
      density:
        table: {temperature: [300 K, 400 K], value: [8933 kg/m^3, 8900 kg/m^3]}
        extrapolation: constant   # constant | error (the FEniCSx backend needs constant)
        valid_for: {temperature: [250 K, 450 K]}
    # Heat: thermal_conductivity may be a table in temperature (solved with Newton);
    # density and heat_capacity must be constant for now.
    references:
      book: {citation: "Author, Title, Publisher, Year.", doi: 10.xxxx/yyyy}

physics:
  heat:                           # setup label
    type: heat_transfer           # a physics published by an installed module
    regions: [slab]               # optional; default: every region
    boundary_conditions:
      - {type: temperature, boundaries: hot_face, temperature: 100 degC}
      - type: convection
        boundaries: [cold_face]
        heat_transfer_coefficient: 25 W/(m^2*K)
        external_temperature: 20 degC
    sources:
      - {type: heat_source, regions: slab, power_density: 1 MW/m^3}
    initial: {temperature: 20 degC}

studies:
  main:                           # study name
    coupling_strategy: monolithic # monolithic | segregated
    steps:
      - type: stationary
        physics: [heat]           # optional; default: all
      - type: transient
        span: {start: 0 s, end: 10 min, step: 5 s}
        scheme: backward_euler    # backward_euler | crank_nicolson (starts with 4 BE half-steps)
        output_every: 12
        solver: {linear_solver: direct, relative_tolerance: 1e-8, max_iterations: 25}
```

The boundary-condition key is `boundaries`, not `on`: YAML 1.1 reads `on` as `true`.

## Geometry source

`geometry.source` tells `omphys run` how to build the geometry; `omphys
validate` does not read it. Today it describes one Gmsh primitive, which is
the model's single region:

```yaml
geometry:
  space: 3d
  regions: [slab]
  boundaries: [hot_face, cold_face, walls]
  source:
    primitive: box                # interval (1d) | rectangle (2d, 2d_axisymmetric) | box (3d)
    size: [10 cm, 10 cm, 1 cm]    # one length per axis
    origin: [0 m, 0 m, 0 m]       # optional; default: the origin
    sides:                        # every declared boundary, one or more sides each
      hot_face: zmin
      cold_face: zmax
      walls: [xmin, xmax, ymin, ymax]
```

Sides are `xmin`, `xmax`, `ymin`, `ymax`, `zmin` and `zmax` (those that exist
on the primitive). A side belongs to at most one boundary; sides not named get
the physics' natural condition (insulated, for heat). `mesh.max_size` caps the
element size: values larger than Gmsh's default (about a tenth of the domain)
do not coarsen the mesh. Only simplex cells and `geometric_order: 1` are
supported for now.

On `2d_axisymmetric` models the rectangle is a half-section of the solid of
revolution: `x` is the radius r (it must be at r ≥ 0) and `y` the axial
coordinate z. Integrals are weighed by 2πr, so fluxes, sources and results are
those of the full 3D body. A side on the axis (r = 0) needs no condition: the
symmetry makes it insulated. See `examples/thermal/pipe_insulation`.

### CAD file

`cad` names a STEP (`.step`, `.stp`), IGES (`.iges`, `.igs`) or BREP (`.brep`)
file, relative to the model file. Regions are made of CAD solids; boundaries of
CAD faces (ADR 0014). Only `space: 3d` for now.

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
  face: faces between two solids cannot carry a condition yet. Faces not
  selected get the physics' natural condition (insulated, for heat).
- **Conforming mesh.** Touching solids are fragmented so that they share
  faces and the mesh is continuous across them; overlapping solids are an error.
- **Report.** `omphys run` prints, and `manifest.json` records under
  `geometry`, the file's SHA-256 and, for each region and boundary, its
  selector, the CAD names, the number of solids or faces and the volume or
  area (RF-31).

### Gmsh mesh file

`mesh` names a ready-made Gmsh mesh (`.msh`, format 2 or 4), relative to the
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
```

- `omphys cad FILE.msh` lists the file's physical groups (dimension, tag,
  name, number of elements).
- Every cell must be in a region; boundary groups must lie on the outer
  surface (conditions on faces between cells come later).
- Only first-order simplices (lines, triangles, tetrahedra) for now.
- The mesh is used as it is: `mesh.max_size` and `mesh.min_size` do not apply.
- `omphys run` prints, and `manifest.json` records under `geometry`, the
  file's SHA-256, its unit and, for each region and boundary, its groups and
  number of cells or facets.

STL meshes and FreeCAD files come later (ADR 0009).

## What `omphys validate` checks

- Shape: required fields, allowed values, no unknown keys, no repeated keys.
- Units and bounds of every parameter, against the physics interface.
- Names: regions and boundaries exist; each region has at most one material;
  every region where a physics applies has the material properties it needs.
- Studies: steps name existing physics; a transient step has initial values
  unless an earlier step solves that physics.

Problems inside one part (a condition, a material) are reported with file,
line and field. Cross-reference problems are reported once every part is valid.

## Material library files

One file per material, at `<library folder>/<id>.yaml` (e.g.
`data/materials/metals/copper.yaml`). Every property must cite a reference and
give `valid_for` (RNF-04). See `data/materials/_template.yaml`. Folders searched:
those given with `--materials`, then `materials/` and `data/materials/` next to
the model file and in the current folder.
