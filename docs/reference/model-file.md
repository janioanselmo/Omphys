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
  space: 3d                       # 1d | 2d | 2d_axisymmetric | 3d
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
        extrapolation: constant   # constant | error
        valid_for: {temperature: [250 K, 450 K]}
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
        scheme: backward_euler    # backward_euler | crank_nicolson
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
supported for now. CAD files (STEP, FreeCAD) come later (ADR 0009).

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
