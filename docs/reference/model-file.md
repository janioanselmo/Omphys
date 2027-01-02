# Model file (`schema_version: 2`)

A model is one YAML file. This page has the rules for all of it and an example with its keys; each
block is explained in a page of its own:

| Keys of the file | Page |
| --- | --- |
| `geometry.source` | [Geometry](model-geometry.md) |
| `mesh` | [Mesh](model-mesh.md) |
| `materials`, `parameters`, `sweep`, and any `expression` or `table` | [Materials, values and parameters](model-materials.md) |
| `physics`, `geometry.interfaces`, `constraints` | [Physics and conditions](model-physics.md) |
| `studies` | [Studies and solvers](model-studies.md) |
| `couplings`, `state_variables`, `global_variables`, `events`, `co_simulation` | [Couplings, states and co-simulation](model-couplings.md) |
| `probes`, `views`, `output`, `verification`; what `omphys validate` checks | [Results and checks](model-results.md) |

To find one key or one subject, see [Every section](#every-section).

```{toctree}
:hidden:

Geometry <model-geometry>
Mesh <model-mesh>
Materials, values and parameters <model-materials>
Physics and conditions <model-physics>
Studies and solvers <model-studies>
Couplings, states and co-simulation <model-couplings>
Results and checks <model-results>
```

## Values, units and version

Physical values are text with a unit (`"5 mm"`, `"25 W/(m^2*K)"`, `"37 degC"`);
a bare number is dimensionless. A lone `degC` is an absolute temperature.
Where a list of names is expected, a single name may be written without brackets.
Parameters of boundary conditions and sources, and initial values, may also vary
in space, time or the solved field: see [Values that vary](model-materials.md#values-that-vary-expressions-and-tables).
Any value may refer to a model parameter as `$name` or `$(expression)`: see
[Parameters and sweeps](model-materials.md#parameters-and-sweeps).

`schema_version` is the version of this format, an integer; 2 is the present one. A file
of an older version is read with a warning and `omphys migrate` rewrites it; one of a newer
version is refused: see [Update files of an older schema
version](../how-to/update-older-model-files.md).

## The keys of a file

```yaml
schema_version: 2                 # required
schemas: {}                       # optional; {<module>: <version>} where schema_version does not say it
name: copper_slab                 # letters, digits, _ - . ; starts with a letter
description: Free text.

parameters:                       # optional; named constants, see "Parameters and sweeps"
  L: 10 cm
sweep:                            # optional; run by omphys sweep, ignored by omphys run
  parameters: {L: [5 cm, 10 cm]}

geometry:
  space: 3d                       # 1d | 2d | 2d_axisymmetric (x = r, y = z) | 3d
  source:                         # how to build it; see "Geometry source" below
    primitive: box
    size: [$L, $L, 1 cm]
    sides: {hot_face: xmin, cold_face: xmax}
  regions: [slab]                 # at least one
  boundaries: [hot_face, cold_face]
  interfaces: {}                  # optional; faces between two regions, see "Interfaces"

mesh:                             # optional
  # level: normal                 # sizes from the geometry, in place of the next two; see "Mesh size"
  max_size: 5 mm
  min_size: 1 mm
  geometric_order: 1              # 1 | 2; 2: curved cells, see "Curved cells"
  cell_shape: simplex             # simplex | hypercube
  refinements: {}                 # optional; smaller cells in some zones, see "Mesh size"
  # adaptive: {target_energy_error: 0.02}   # see "Adaptive refinement"
  # optimize: true                # 3d; improves the worst cells, see "Mesh optimisation"

constraints: {}                   # optional; periodic sides, see "Periodic conditions"

materials:
  copper:                         # assignment label
    library: metals/copper        # from the material library, or omit and give properties
    regions: slab
    properties:                   # inline values, or overrides of the library material
      thermal_conductivity: 390 W/(m*K)          # short form; cites "model" by default
      heat_capacity: {value: 385 J/(kg*K), reference: book}
      density:
        table: {temperature: [300 K, 400 K], value: [8933 kg/m^3, 8900 kg/m^3]}
        extrapolation: constant   # constant; error is refused where a step reads the table
        valid_for: {temperature: [250 K, 450 K]}
      # electrical_conductivity: {expression: "0.5[S/m]*(1 + x/1[m])"}   # ADR 0045
    # Heat: thermal_conductivity may be a table in temperature (solved with Newton);
    # density and heat_capacity may be tables in temperature too (ADR 0024).
    # A property may be an expression: see "Material properties as expressions".
    references:
      book: {citation: "Author, Title, Publisher, Year.", doi: 10.1000/xyz123}

physics:
  heat:                           # setup label
    type: heat_transfer           # a physics published by an installed module
    regions: [slab]               # optional; default: every region
    discretization: {degree: 2}   # optional; Lagrange elements of degree 1 (default; 2 for solids, laminar_flow, electromagnetic_waves and cavity_modes), 2, 3
    # options: {material_model: neo_hookean}   # choices a physics offers (ADR 0034); see below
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
    coupling_strategy: segregated # segregated (default) | monolithic
    steps:
      - type: stationary
        physics: [heat]           # optional; default: all
      - type: transient
        span: {start: 0 s, end: 10 min, step: 5 s}
        scheme: backward_euler    # backward_euler | crank_nicolson (starts with 4 BE half-steps)
                                  # | bdf2 (laminar_flow and its group)
        spectral_radius: 0.8      # rho_inf of generalized-alpha, for second-order fields only
        output_every: 12
        solver: {linear_solver: direct, relative_tolerance: 1e-8, max_iterations: 25}
      - type: transient           # adaptive: span.step is the output interval (ADR 0023)
        span: {end: 1 h, step: 1 min}
        scheme: crank_nicolson
        adaptive: {tolerance: 1e-4, initial_step: 0.1 s, min_step: 1 us, max_step: 30 s}
  # decay:                        # not with the table of density above: it needs constants
  #   steps:
  #     - type: eigenvalue        # decay rates (1/s) of first-order physics; see "Eigenvalue steps"
  #       modes: 4                # default 6
  #       around: 0 1/s           # shift; default 0 (the slowest modes)
  #       normalization: mass     # mass (default) | max

probes:                           # optional; every solved field is sampled on each (ADR 0019)
  copper_centre: {point: [10 mm, 10 mm, 5 mm]}
  centre_line: {line: {from: [0 mm, 25 mm, 5 mm], to: [100 mm, 25 mm, 5 mm], points: 101}}

output:                           # optional; file formats of the fields, see "Output"
  formats: [xdmf, vtk]            # xdmf (default) | vtk; one, both or none ([])

views:                            # optional; what to look at in the results, see "Views"
  Hot corner: {type: picture, field: temperature, cut: {type: clip, normal: y}}
```

The boundary-condition key is `boundaries`, not `on`: YAML 1.1 reads `on` as `true`.

Limits of a file: UTF-8 text, at most 100 lists or maps inside one another, at most 100 000 values
repeated by aliases, units of at most 200 characters, and no power of a power in a unit.

## Check and schema

A model is a YAML file. Check it with `omphys validate model.yaml`; get the JSON
Schema for editor autocompletion with `omphys schema -o omphys.schema.json`.
`omphys schema --modules` completes it with what the installed modules declare
(ADR 0036): the boundary conditions, sources, options, degrees and parameters of each
physics, the couplings' roles, the keys of each type of co-simulation, the material properties
each physics reads and the shapes of
`geometry.source`, so an editor also completes and checks those keys. Omphys keywords
(`x-omphys-unit`, `x-omphys-dimension`, `x-omphys-varies-in`, `x-omphys-picks`, `x-omphys-advanced`,
`x-omphys-title`, `x-omphys-titles`, `x-omphys-areas`, `x-omphys-synonyms`,
`x-omphys-placement`, `x-omphys-symbol`, `x-omphys-needed-by`, `x-omphys-primitives`,
`x-omphys-boundary-flows`, `x-omphys-read-flags`, `x-omphys-flux-forms`, bounds) carry what JSON
Schema cannot; they are
generated from the modules (`omphys.application.dto.complete_schema`). `x-omphys-symbol`, on a boundary
condition, is the symbol a drawing of the model shows where it is (`fixed`, `force`, `temperature`...);
without it, the symbol is that of `x-omphys-kind`.

## Every section

| Section | Key | Page |
| --- | --- | --- |
| <span id="geometry-source"></span>[Geometry source](model-geometry.md#geometry-source) | `geometry.source` | Geometry |
| <span id="round-primitives"></span>[Round primitives](model-geometry.md#round-primitives) | `geometry.source.primitive` | Geometry |
| <span id="shapes-and-booleans"></span>[Shapes and booleans](model-geometry.md#shapes-and-booleans) | `geometry.source.shapes` | Geometry |
| <span id="cad-file"></span>[CAD file](model-geometry.md#cad-file) | `geometry.source.cad` | Geometry |
| <span id="d-sections-from-cad"></span><span id="2d-sections-from-cad"></span>[2D sections from CAD](model-geometry.md#2d-sections-from-cad) | `geometry.source.cad` | Geometry |
| <span id="gmsh-mesh-file"></span>[Gmsh mesh file](model-geometry.md#gmsh-mesh-file) | `geometry.source.mesh` | Geometry |
| <span id="boundaries-by-place"></span>[Boundaries by place](model-geometry.md#boundaries-by-place) | `geometry.source.boundaries` | Geometry |
| <span id="mesh-file-of-another-program"></span>[Mesh file of another program](model-geometry.md#mesh-file-of-another-program) | `geometry.source.mesh` | Geometry |
| <span id="stl-file"></span>[STL file](model-geometry.md#stl-file) | `geometry.source.cad` | Geometry |
| <span id="freecad-document"></span>[FreeCAD document](model-geometry.md#freecad-document) | `geometry.source.freecad` | Geometry |
| <span id="geometry-preview-omphys-mesh-preview"></span><span id="geometry-preview-omphys-mesh---preview"></span>[Geometry preview (`omphys mesh --preview`)](model-geometry.md#geometry-preview-omphys-mesh---preview) |  | Geometry |
| <span id="mesh-size"></span>[Mesh size](model-mesh.md#mesh-size) | `mesh` | Mesh |
| <span id="automatic-levels"></span><span id="mesh-level"></span>[Automatic levels](model-mesh.md#automatic-levels) | `mesh.level` | Mesh |
| <span id="sizes-by-hand"></span>[Sizes by hand](model-mesh.md#sizes-by-hand) | `mesh.max_size`, `mesh.min_size` | Mesh |
| <span id="local-refinement"></span>[Local refinement](model-mesh.md#local-refinement) | `mesh.refinements` | Mesh |
| <span id="adaptive-refinement"></span>[Adaptive refinement](model-mesh.md#adaptive-refinement) | `mesh.adaptive` | Mesh |
| <span id="mesh-optimisation"></span>[Mesh optimisation](model-mesh.md#mesh-optimisation) | `mesh.optimize` | Mesh |
| <span id="curved-cells"></span>[Curved cells](model-mesh.md#curved-cells) | `mesh.geometric_order` | Mesh |
| <span id="material-library-files"></span>[Material library files](model-materials.md#material-library-files) | `materials.<label>.library` | Materials, values and parameters |
| <span id="material-properties-as-expressions"></span>[Material properties as expressions](model-materials.md#material-properties-as-expressions) | `materials.<label>.properties` | Materials, values and parameters |
| <span id="a-law-by-name-model"></span>[A law by name: `model`](model-materials.md#a-law-by-name-model) | `model` of a property | Materials, values and parameters |
| <span id="anisotropic-material-properties"></span>[Anisotropic material properties](model-materials.md#anisotropic-material-properties) | `tensor`, `principal` of a property | Materials, values and parameters |
| <span id="values-that-vary-expressions-and-tables"></span>[Values that vary: expressions and tables](model-materials.md#values-that-vary-expressions-and-tables) | `expression`, `table` of a value | Materials, values and parameters |
| <span id="the-expression-language"></span>[The expression language](model-materials.md#the-expression-language) | `expression` | Materials, values and parameters |
| <span id="tables"></span>[Tables](model-materials.md#tables) | `table`, `interpolation`, `extrapolation` | Materials, values and parameters |
| <span id="what-each-parameter-accepts"></span>[What each parameter accepts](model-materials.md#what-each-parameter-accepts) |  | Materials, values and parameters |
| <span id="errors"></span>[Errors](model-materials.md#errors) |  | Materials, values and parameters |
| <span id="parameters-and-sweeps"></span>[Parameters and sweeps](model-materials.md#parameters-and-sweeps) | `parameters`, `sweep` | Materials, values and parameters |
| <span id="physics-on-part-of-the-regions"></span>[Physics on part of the regions](model-physics.md#physics-on-part-of-the-regions) | `physics.<label>.regions` | Physics and conditions |
| <span id="several-setups-of-one-physics-several-species"></span>[Several setups of one physics (several species)](model-physics.md#several-setups-of-one-physics-several-species) | `physics.<label>.field` | Physics and conditions |
| <span id="discretization-element-degree"></span>[Discretization (element degree)](model-physics.md#discretization-element-degree) | `physics.<label>.discretization` | Physics and conditions |
| <span id="physics-options"></span>[Physics options](model-physics.md#physics-options) | `physics.<label>.options` | Physics and conditions |
| <span id="physics-parameters"></span>[Physics parameters](model-physics.md#physics-parameters) | `physics.<label>.parameters` | Physics and conditions |
| <span id="bodies"></span>[Bodies](model-physics.md#bodies) | `physics.<label>.bodies` | Physics and conditions |
| <span id="interfaces-between-regions"></span>[Interfaces between regions](model-physics.md#interfaces-between-regions) | `geometry.interfaces` | Physics and conditions |
| <span id="contact-resistance"></span>[Contact resistance](model-physics.md#contact-resistance) | `type: thermal_contact` | Physics and conditions |
| <span id="electrical-contact-resistance"></span>[Electrical contact resistance](model-physics.md#electrical-contact-resistance) | `type: electrical_contact`, `thin_resistive_layer` | Physics and conditions |
| <span id="thin-dielectric-layer"></span>[Thin dielectric layer](model-physics.md#thin-dielectric-layer) | `type: thin_dielectric_layer` | Physics and conditions |
| <span id="floating-conductor"></span>[Floating conductor](model-physics.md#floating-conductor) | `type: floating_potential` | Physics and conditions |
| <span id="elastic-interface"></span>[Elastic interface](model-physics.md#elastic-interface) | `type: elastic_interface` | Physics and conditions |
| <span id="surface-to-surface-radiation"></span>[Surface-to-surface radiation](model-physics.md#surface-to-surface-radiation) | `type: surface_to_surface`, `discretization.surface_to_surface` | Physics and conditions |
| <span id="periodic-conditions"></span>[Periodic conditions](model-physics.md#periodic-conditions) | `constraints` | Physics and conditions |
| <span id="time-stepping"></span>[Time stepping](model-studies.md#time-stepping) | `span`, `scheme`, `spectral_radius`, `adaptive` of a step | Studies and solvers |
| <span id="solver-settings"></span>[Solver settings](model-studies.md#solver-settings) | `solver` of a step | Studies and solvers |
| <span id="iterative-solver-of-a-flow"></span>[Iterative solver of a flow](model-studies.md#iterative-solver-of-a-flow) | `solver.linear_solver: iterative` | Studies and solvers |
| <span id="field-split-preconditioner"></span>[Field-split preconditioner](model-studies.md#field-split-preconditioner) | `solver.linear_solver: fieldsplit`, `solver.fieldsplit` | Studies and solvers |
| <span id="eigenvalue-steps"></span>[Eigenvalue steps](model-studies.md#eigenvalue-steps) | `type: eigenvalue`, `eigenfrequency` | Studies and solvers |
| <span id="modes-of-a-field-carried-by-a-flow"></span>[Modes of a field carried by a flow](model-studies.md#modes-of-a-field-carried-by-a-flow) | `type: eigenvalue` | Studies and solvers |
| <span id="buckling-steps"></span>[Buckling steps](model-studies.md#buckling-steps) | `type: buckling` | Studies and solvers |
| <span id="prestressed-modes"></span>[Prestressed modes](model-studies.md#prestressed-modes) | `prestress: previous` | Studies and solvers |
| <span id="eigensolver-settings-and-the-eigenvalue-table"></span>[Eigensolver settings and the eigenvalue table](model-studies.md#eigensolver-settings-and-the-eigenvalue-table) | `solver` of an eigenvalue step | Studies and solvers |
| <span id="participation-factors-and-effective-modal-mass"></span>[Participation factors and effective modal mass](model-studies.md#participation-factors-and-effective-modal-mass) | `type: eigenfrequency` | Studies and solvers |
| <span id="couplings-between-physics"></span>[Couplings between physics](model-couplings.md#couplings-between-physics) | `couplings`, `coupling_strategy` of a study | Couplings, states and co-simulation |
| <span id="state-variables-odes-per-point"></span>[State variables (ODEs per point)](model-couplings.md#state-variables-odes-per-point) | `state_variables` | Couplings, states and co-simulation |
| <span id="global-variables-and-events"></span>[Global variables and events](model-couplings.md#global-variables-and-events) | `global_variables`, `events` | Couplings, states and co-simulation |
| <span id="co-simulation-with-another-program"></span>[Co-simulation with another program](model-couplings.md#co-simulation-with-another-program) | `co_simulation` | Couplings, states and co-simulation |
| <span id="battery-cell"></span>[Battery cell](model-couplings.md#battery-cell) | `co_simulation.type: battery_cell` | Couplings, states and co-simulation |
| <span id="probes"></span>[Probes](model-results.md#probes) | `probes` | Results and checks |
| <span id="views"></span>[Views](model-results.md#views) | `views` | Results and checks |
| <span id="output"></span>[Output](model-results.md#output) | `output` | Results and checks |
| <span id="what-omphys-validate-checks"></span>[What `omphys validate` checks](model-results.md#what-omphys-validate-checks) |  | Results and checks |
| <span id="verification-block-omphys-verify"></span>[Verification block (`omphys verify`)](model-results.md#verification-block-omphys-verify) | `verification` | Results and checks |
