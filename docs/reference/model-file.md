# Model file (`schema_version: 1`)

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

Physical values are text with a unit (`"5 mm"`, `"25 W/(m^2*K)"`, `"37 degC"`);
a bare number is dimensionless. A lone `degC` is an absolute temperature.
Where a list of names is expected, a single name may be written without brackets.
Parameters of boundary conditions and sources, and initial values, may also vary
in space, time or the solved field: see [Values that vary](#values-that-vary-expressions-and-tables).
Any value may refer to a model parameter as `$name` or `$(expression)`: see
[Parameters and sweeps](#parameters-and-sweeps).

`schema_version` is the version of this format, an integer; 1 is the only one so far. A file
of an older version is read with a warning and `omphys migrate` rewrites it; one of a newer
version is refused: see [Update files of an older schema
version](../how-to/update-older-model-files.md).

```yaml
schema_version: 1                 # required
schemas: {}                       # optional; {<module>: <version>} for modules not at version 1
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
    discretization: {degree: 2}   # optional; Lagrange elements of degree 1 (default; 2 for laminar_flow, electromagnetic_waves and cavity_modes), 2, 3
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

## Physics on part of the regions

`physics.<label>.regions` lists the regions where the physics' equation,
unknowns and conditions exist (ADR 0025). Without it, or with every region
listed, the physics covers the whole geometry. With part of the regions, it is
solved on a sub-mesh of them: a heat physics in the electrodes and the medium
of a dish whose plastic it leaves out, an electric physics in the conductors
only.

```yaml
geometry:
  regions: [medium, anode, dish]
  boundaries: [anode_top, dish_outer]
  interfaces:
    wet_wall: {between: [medium, dish]}   # optional: only to name the cut
physics:
  electric:
    type: electric_currents
    regions: [medium, anode]              # active only here
    boundary_conditions:
      - {type: electric_potential, boundaries: anode_top, electric_potential: 5 V}
      - {type: ground, boundaries: wet_wall}   # an outer face for this physics
```

The boundary of the physics is made of three kinds of faces:

- **Outer boundaries** of the model that touch its regions. A condition may name
  one only if all of it touches them (checked by `omphys run`, after meshing:
  a boundary under both an active and an inactive region is an error with the
  fraction found; restrict it with a selector or split it).
- **One-sided interfaces**: interfaces with one side in the regions. They are
  outer faces *for this physics*: they take the conditions meant for outer
  boundaries (convection, a fixed potential, a flux) and not those meant for
  interfaces; the normal points out of the physics' regions.
- **Cut faces**: faces between the physics' regions and the others, not in any
  declared interface. They get the natural condition of the physics (zero normal
  flux: thermal or electric insulation); `omphys run` reports their area. To put
  a condition there, declare the interface.

An interface with both sides in the regions is an internal face of the physics
(see [Interfaces between regions](#interfaces-between-regions)); one with no
side in them takes no condition of that physics. Sources must lie in the
physics' regions, and materials need the physics' properties only there. A
field is read only where it is solved: a material table, an expression or a
coupling that reads the field of another physics must lie inside the regions of
that physics.

`omphys validate` lists, when some physics is on part of the regions, the
regions of every physics and its one-sided interfaces with the side in it.

`omphys run` solves such a physics on a sub-mesh of its regions (also under
MPI) and prints one line for it, with its cells and the cut area (m², m per
metre of depth in 2D, a face count with unit `faces` in 1D). Its output files
hold only the sub-mesh; a probe point outside it gets an empty cell in the CSV file, with one note per
probe and physics. `manifest.json` records each such physics under
`engine.subdomains`: regions, cells, unknowns, `cut_area` and `area_unit`, and
the one-sided interfaces with their side and area. Boundary quantities (heat
flow, current, reactions) are reported on its outer boundaries and one-sided
interfaces.

Physics on the *same* regions share one sub-mesh and couple as on the whole
mesh. A physics on part of the regions may be coupled with, or read the field
of, a physics on every region (Joule heating with the current in the
electrodes and heat everywhere; ADR 0025 PR 3), with either coupling strategy;
contact resistance works inside a physics on part of the regions. Two physics
on two different parts of the regions, neither on every region, cannot read
each other's field yet: `omphys validate` refuses it, at the value that reads the field; put
one of them on every region. See
[Solve a physics on part of the regions](../how-to/solve-a-physics-on-part-of-the-regions.md).

## Several setups of one physics (several species)

A model may hold several setups of the same physics under different labels. Their
fields then share the physics' name, so no expression can read one of them (the
name is ambiguous). A physics that allows it (`species_transport`) takes `field:`, the name of the field this setup
solves (ADR 0035): each species gets its own concentration, written in the
outputs, probes and manifest under that name, and read by the expressions of the
others.

```yaml
physics:
  a:
    type: species_transport
    field: c_a                        # the concentration of A
    boundary_conditions:
      - {type: concentration, boundaries: surface, concentration: 2 mol/m^3}
    sources:
      - {type: reaction, rate_constant: 4e-3 1/s}          # A -> B consumes A
  b:
    type: species_transport
    field: c_b
    initial: {c_b: 0 mol/m^3}         # initial values use the setup's name
    sources:
      - {type: diffusion, diffusivity: 5e-10 m^2/s}        # B's own diffusivity
      - {type: species_source, production_rate: {expression: "4e-3[1/s]*c_a"}}   # ...into B
```

The name follows the rules of an expression variable: letters, digits and `_`,
not starting with a digit, and none of `x`, `y`, `z`, `r`, `t`, `time`, `pi`,
`diff` or a function name. Conditions and parameters keep their names (the
`concentration` condition of `b` still has the parameter `concentration`). A
physics that does not allow it (`heat_transfer`, `electric_currents`, the solids)
refuses `field:`; a `pde` names its field in its `equation` block. The setups
are ordered and coupled like any physics that read each other's fields
([Couplings between physics](#couplings-between-physics)): A then B for
`A → B`, a coupled group for a reversible reaction. Example:
`examples/species/consecutive_reactions`; theory in
[Species transport](../theory/species-transport.md#several-species).

## Interfaces between regions

`geometry.interfaces` names internal faces: the faces two regions share
(ADR 0020). `boundaries` keeps meaning **outer** faces.

```yaml
geometry:
  space: 3d
  regions: [plate, block]
  boundaries: [cold, top]
  interfaces:
    joint:
      between: [block, plate]     # order = orientation: normal from block into plate
  source:
    cad: plate.step
    boundaries: {cold: {plane: {x: 100 mm}}, top: {plane: {z: 10 mm}}}
    interfaces:                   # optional: restrict to some of the shared faces
      joint: {box: [[0 mm, 0 mm, 0 mm], [20 mm, 20 mm, 10 mm]]}

physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: cold, temperature: 20 degC}
      - {type: surface_heat_source, boundaries: joint, heat_flux: 500 W/m^2}
```

- **`between: [first, second]`** names two different declared regions. The
  order is the orientation: the normal points from `first` into `second`, and
  flows through the interface are counted from `first` into `second`.
- **Faces.** By default an interface takes every face shared by a cell of
  `first` and a cell of `second`, found on the mesh (the same for every
  source). `geometry.source.interfaces` may restrict it, with the selectors of
  boundaries: CAD names, `plane` or `box` (2D: `line` or `box`) for CAD and STL
  files (STL: `plane` or `box`), labels of binders, `plane` or `box` for a FreeCAD
  document, group names, `plane` or `box` (2D: `line` or `box`) for a mesh file. A
  selector takes only faces between the two regions; one that takes none, or
  a mesh group with facets elsewhere, is an error. Two interfaces between the
  same two regions need a selector each, or they would take the same faces.
  `omphys cad FILE` marks each face shared by two solids with their names.
- **Names.** Regions, boundaries and interfaces share one namespace. Conditions
  refer to interfaces in `boundaries:`, as to outer boundaries.
- **Conditions.** Each condition type says where it goes: most only on outer
  boundaries, some only on interfaces (`surface_heat_source` for heat, a power
  per unit area deposited on the interface; `thermal_contact`, a contact
  resistance; `electrical_contact` and `thin_resistive_layer` for electric
  currents; `thin_dielectric_layer` for electrostatics; `elastic_interface` for solid
  mechanics). An interface with no condition is perfect contact: the field and
  its flux are continuous.
- **Report.** The mapping report (`manifest.json`, under `geometry`) has
  `interfaces`: for each, `between`, the `selector` if any, the number of
  `facets` and the `area_m2` (`length_m` in 2D).
- **Solved.** An interface without condition (perfect contact), a
  `surface_heat_source` and a fixed `temperature` on an interface are solved
  by `omphys run`. The heat flow leaving each side of an interface is in the
  manifest, with `from` and `to` (ADR 0020, PR 4).

### Contact resistance

A `thermal_contact` condition breaks the temperature along an interface: the
heat flux is continuous and equals `(T_first - T_second) / R_c`, from the first
region of `between` into the second.

```yaml
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: thermal_contact, boundaries: joint, contact_resistance: 2e-4 m^2*K/W}
```

- **`contact_resistance`** `R_c`, in m²·K/W (or any unit of that dimension,
  such as `K*cm^2/W`), greater than 0; it may vary in space and time (an
  expression or a table), not with the temperature. Perfect contact is no
  condition. A thermal interface material datasheet gives `R_c`; the
  equivalent contact conductance is `h_c = 1/R_c`.
- **Rules.** One contact condition per interface, without a fixed
  `temperature` or a `surface_heat_source` on the same interface (mesh the
  layer to put a source between two resistances). The two regions must not
  touch anywhere else through faces without contact: a `joint` restricted by
  a selector to part of their shared faces, or a path around it through a
  third region with perfect contact, leaves the temperature continuous there
  and is an error when running (the message names the regions joined).
- **How it is solved** (ADR 0020, J2). The regions are grouped into continuity
  groups (joined through faces without contact); each group gets its own
  temperature on its part of the mesh, and the groups are coupled through the
  contact interfaces in one system. Stationary and transient steps (backward
  Euler, Crank-Nicolson and `adaptive`), with radiation, data that depend on
  the temperature (k(T), q(T), ...) and a tabulated heat capacity: Newton's
  method and the time scheme work on the coupled system with the same
  `solver` settings and the same continuation as without contact. A
  `contact_resistance` that varies in time is also solved by Newton's method
  in a transient step (the linear scheme reuses one matrix).
- **Not yet.** `omphys validate` refuses, for every contact condition of this section, an
  eigenvalue step, the co-simulated step, a `monolithic` group (use `segregated`), and
  reading the field of a physics solved before: in an earlier step, or a flow solved first in
  the same stationary step. Solved in the same step, segregated, the physics reads the others
  and they read it; a later step may read its field too. `events` are refused too, and so are
  state variables of the physics, `surface_to_surface` radiation of a temperature that jumps
  and the `thermal_damage` of `bioheat` in a transient step. A coupling of another package
  that does not declare whether it takes such a field is refused by the run only.
- **Small `R_c`.** The contact adds `1/R_c` to the matrix next to `k/h` (`h`
  the element size), so the matrix gets ill-conditioned when `R_c` is much
  smaller than `h/k`. Measured on a 1D copper/steel wall (`k/h = 6400
  W/(m²·K)` in the steel): with the direct solver the temperatures stay within
  3e-8 K of the exact solution at `R_c = 1e-10 m²·K/W` (1e-6 K at 1e-12, 1e-4 K
  at 1e-14); with `iterative` (CG and GAMG) within the solver's tolerance (a few
  1e-6 K) down to 1e-12. **Practical limit:** keep `R_c` above about
  `1e-6 h/k`, with `h` the element size at the interface and `k` the larger
  conductivity of the two sides (4e-10 m²·K/W on that wall, for 1e-7 K with
  MUMPS, the default direct solver). Below it the contact is perfect for any
  practical purpose: leave the condition out (ADR 0020, section 5).
- **Output.** With `xdmf`, one file per continuity group,
  `<study>_<physics>_<group>.xdmf`, named after the group's first region (and
  a `.bp` per group for P2/P3); open them together to see the jump. With
  `vtk`, one `<study>_<physics>.pvd` on the whole mesh, discontinuous at the
  contact interfaces. In a transient step every output instant is written, as
  without contact. Probes and the field's minimum and maximum see the jump
  too (a probe exactly on a contact interface takes either side).
- **Flows.** `heat_flow` through a contact interface is `∫ (T_first -
  T_second)/R_c`, for each side (`from`/`to`, opposite values); the outer flows
  are as without contact. In a transient step, like the outer flows, it refers
  to the last time step (`t_n + θ Δt`).
- **Thin layer.** A resistive layer of thickness `d` and conductivity `k` is
  `R_c = d/k`; modelling it as a meshed region instead converges to the
  contact solution as `d` goes to 0 (at order 2).

### Electrical contact resistance

For `electric_currents`, `electrical_contact` breaks the potential along an
interface: the normal current density is continuous and equals
`(V_first - V_second) / R_c`, from the first region of `between` into the second.
`thin_resistive_layer` is the same for an unmeshed layer of thickness `d` and
conductivity `sigma_l`, `R_c = d / sigma_l`.

```yaml
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electrical_contact, boundaries: joint, contact_resistance: 1e-9 ohm*m^2}
      # or: {type: thin_resistive_layer, boundaries: joint, thickness: 10 um,
      #      electrical_conductivity: 1 S/m}
```

- **`contact_resistance`** `R_c`, in Ω·m² (`ohm*m^2`, or `ohm*cm^2`, ...),
  greater than 0; a joint of area `A` has the resistance `R_c / A`.
  **`thickness`** (m) and **`electrical_conductivity`** (S/m) of a
  `thin_resistive_layer`, each greater than 0. All may vary in space and time,
  not with the potential.
- **Rules, solution, output.** As for `thermal_contact` above: one contact
  condition per interface, without a fixed potential on it; continuity groups,
  one potential per group, one XDMF file per group and one VTK file with the
  jump; a conductivity tabulated in the potential works (Newton's method). The
  same practical lower bound, `R_c` above about `1e-6 h / sigma`.
- **Transient steps.** `electric_currents` is quasi-static: the problem is solved at each
  instant of the span, the first included, with the potentials and the resistance of that
  instant. The time scheme and `adaptive` do not apply.
- **Current and power.** `current` through a contact interface is
  `∫ (V_first - V_second) / R_c`, for each side (`from`/`to`, opposite values).
  `contact_power` on the interface is the Joule power dissipated in the contact,
  `∫ (V_first - V_second)² / R_c` (W in 3D and axisymmetric, W/m in plane 2D,
  W/m² in 1D). With `output.boundary_series`, both at every output instant of a transient
  step. A [`joule_heating` coupling](#couplings-between-physics) puts it into the
  heat physics, half on each side of the interface.

### Thin dielectric layer

For `electrostatics`, `thin_dielectric_layer` is an unmeshed layer of thickness `d` and
relative permittivity `eps_l` on an interface: the normal displacement is continuous and
equals `eps_0 eps_l (V_first - V_second) / d`, and the potential jumps.

```yaml
      - {type: thin_dielectric_layer, boundaries: film, thickness: 100 nm,
         relative_permittivity: 3.9}
```

`charge` through the interface is reported for each side, and `layer_energy` is the energy
stored in the layer (J; J/m in plane 2D, J/m² in 1D), which `electric_energy` does not
include. Rules and output as for the contacts above; in a transient step the layer is solved
at each instant with the `thickness` and `relative_permittivity` of that instant. It goes with
`floating_potential` and with `terminal`; both use one matrix per step, so a layer that varies in
time is refused with them in a transient step. Theory:
[Electrostatics](../theory/electrostatics.md#thin-dielectric-layers).

- **Not yet:** what [contact resistance](#contact-resistance) lists.

Example: `examples/electric/busbar_joint`. Theory:
[electric currents](../theory/electric-currents.md#contact-resistance).

### Floating conductor

For `electrostatics`, the boundaries of a `floating_potential` are one conductor at an unknown
potential, with a given total `charge` (C; C/m in plane 2D, C/m² in 1D; 0 when omitted):

```yaml
      - {type: floating_potential, boundaries: [face_1, face_2],
         charge: {expression: "2[nC]*sin(2*pi*50[Hz]*t)"}}
```

`charge` may be an expression or a table of the time. In a transient step the potential is solved
at each instant, the first included; the run's notes give it at the start and at the end, and a
[probe](#probes) on the conductor's surface at every instant. `omphys validate` refuses, at the
value: a permittivity that reads the potential, the time, a state or a global variable; a space
charge that reads the potential or, in a transient step, a state variable of the physics; a value
that reads a field solved in the same step; a `thin_dielectric_layer` that varies in time in a
transient step; and periodic sides. Theory:
[Electrostatics](../theory/electrostatics.md#floating-conductors).

### Elastic interface

For `solid_mechanics` and `solid_mechanics_plane_stress`, `elastic_interface` joins two regions
by linear springs: the displacement jumps, and the traction is `normal_stiffness` times the
normal jump plus `tangential_stiffness` times the tangential one.

```yaml
physics:
  solid:
    type: solid_mechanics
    boundary_conditions:
      - {type: elastic_interface, boundaries: joint,
         normal_stiffness: 1e12 N/m^3, tangential_stiffness: 4e11 N/m^3}
```

It is a **bonded** joint (an adhesive, a thin layer): it resists tension exactly as it resists
compression, never opens and never slips. Contact that opens and closes, or with friction, is
not modelled.

- **`normal_stiffness`** (greater than 0) and **`tangential_stiffness`** (0 or more), both
  required, in N/m³ (or any unit of that dimension, such as `MPa/mm`). A layer of thickness `d`
  has about `E/d` and `G/d`. Zero tangential stiffness lets the sides slide freely; each part
  then needs its own supports against sliding, or the run stops and names the part that moves
  ([supports](../theory/solid-mechanics.md#supports-and-rigid-motions)). Both may vary in space and time (`t` is the
  time of the step), not with the displacement.
- **Steps.** Stationary, and transient without inertia (`dynamics: quasi_static`, the default):
  the solid is then in equilibrium at every instant, the first included, under the loads,
  stiffnesses and temperature of that instant.
- **Rules and output.** As for `thermal_contact` above: one contact condition per interface,
  without a fixed displacement on it; one displacement per continuity group, one XDMF file per
  group and one VTK file with the jump. `von_mises_stress` is one field that jumps at the
  interface; XDMF holds it cell by cell, with the nodal values in the VTX (`.bp`) and VTK files.
- **Forces.** `reaction_force_<axis>` through the interface is given for each side: the entry
  `from: a, to: b` is the force that `b` exerts on `a`.
- **Large stiffness.** The solution goes to that of perfect contact as `1/k`: in a cantilever of
  steel and aluminium blocks the displacements differ by 1.1 % at `1e13 N/m^3` and by 1.1e-5 at
  `1e16`. As with a small `R_c`, the matrix gets ill-conditioned when `k` is much larger than
  `E/h` (`h` the element size): two bars in series lose 1e-10 of the displacement at
  `k = 1e6 E/h`, 1e-8 at `1e8 E/h` and 1e-4 at `1e12 E/h`. Keep `k` below about `1e6 E/h`, and leave the
  condition out for perfect contact.
- **Thermal stress.** The solid takes the coupling `thermal_expansion`, with the heat physics in
  the same step, stationary or transient, or in an earlier one. With a `thermal_contact` on the same interface the
  temperature jumps too, and each side expands with its own.
- **Not yet** (refused by `omphys validate`): inertia (`dynamics: dynamic`),
  eigenvalue and buckling steps, `linear_solver: iterative`, hyperelastic models,
  `formulation: mixed`, other couplings, another physics that reads the displacement,
  state variables, co-simulation, periodic constraints and `mesh.adaptive`.
  Region integrals are left out with a note, as for the other contacts.

Theory: [solid mechanics](../theory/solid-mechanics.md#elastic-interfaces).

## Surface-to-surface radiation

```{note}
`omphys run` solves every kind of patch (`facets`, the default; `{size: ...}`;
`boundaries`) in stationary and transient steps (ADR 0022 PRs 4 to 7; in a
transient step only with `irradiation: exact`). `omphys validate` refuses it with a contact
resistance, and for a temperature solved in a coupled group: together with other physics, with a
coupling that writes into it, or reading a field solved on other regions.
How-to: [Model radiation between surfaces](../how-to/model-radiation-between-surfaces.md). Radiation to the surroundings only (`type: radiation`) is
solved as before.
```

A `surface_to_surface` condition makes its boundaries grey, diffuse, opaque
surfaces that exchange radiation with the other surfaces of their
**enclosure** they see (view factors, net-radiation method; ADR 0022), and, if
the condition gives `ambient_temperature`, with a black ambient at that
temperature through the part of the hemisphere they do not see.

```yaml
physics:
  heat:
    type: heat_transfer
    discretization:
      degree: 2
      surface_to_surface:             # optional; these are the defaults
        view_factors: auto            # auto | unobstructed | hybrid
        rays: 16                      # per facet pair, for the visibility
        patches: facets               # facets | boundaries | {size: 5 mm}
        max_patches: 20000            # per enclosure; the run stops above it
        closure_tolerance: 0.02       # a closed surface must see at least 98 %
        cache: true                   # true | false | {directory: ../view-factor-cache}
        irradiation: exact            # exact | lagged
    boundary_conditions:
      - type: surface_to_surface
        boundaries: [heater]
        emissivity: 0.9
        enclosure: oven               # optional; default: one enclosure per physics
      - type: surface_to_surface
        boundaries: [walls, load]
        emissivity: 0.6
        enclosure: oven
      - type: surface_to_surface
        boundaries: [door]
        emissivity: 0.1
        enclosure: oven
        ambient_temperature: 20 degC  # this surface also sees the outside
      - {type: temperature, boundaries: heater, temperature: 800 degC}   # allowed
      - {type: convection, boundaries: [walls], heat_transfer_coefficient: 5 W/(m^2*K),
         external_temperature: 20 degC}                                  # allowed
```

- **`emissivity`**, dimensionless, from 0 to 1; a constant for now.
- **`ambient_temperature`** (optional), a temperature (constant). With it the
  surface is **open**: what it does not see of the enclosure goes to the
  ambient. Without it the surface is **closed**: its view factors are rescaled
  to sum to one, and `omphys run` stops if they sum to less than
  `1 - closure_tolerance` (98 % by default), naming the surface and how much
  of the outside it sees. Closing an open enclosure silently gives plausible
  wrong answers, so the choice is explicit.
- **`enclosure`** (optional), a name (letters, digits, `_ - .`, starting with a
  letter), not a value: surfaces see each other only inside their enclosure,
  and pairs across enclosures are never computed. Conditions without it share
  the enclosure `default`.
- **Rules** (`omphys validate`). A boundary is in at most one
  `surface_to_surface` condition, and never also in `radiation` (that would
  count its radiation twice; give `ambient_temperature` instead). A fixed
  `temperature`, `convection` and `heat_flux` may share the boundary (a
  surface at a fixed temperature still radiates to the others). Outer
  boundaries only (the gap between two surfaces must not be meshed). Refused
  in 1D models, and with a contact that breaks the temperature on an interface
  ([contact resistance](#contact-resistance)). An enclosure with a single surface (a concave surface that
  sees itself) is allowed, with a warning. `discretization.surface_to_surface`
  without any such condition is ignored, with a warning.
- **Summary.** `omphys validate` lists each enclosure with its surfaces, closed
  or open, and the settings:

  ```text
  ok  oven.yaml: model oven with 1 region(s), 1 physics, 1 study(ies)
      physics heat: enclosure oven, 4 surfaces: closed: heater, walls, load; open to the ambient: door
      physics heat: surface_to_surface: one patch per facet (at most 20000 per enclosure), view factors auto with 16 rays, closed surfaces checked to 98%, cache next to the results
  ```

- **`patches`.** `facets` (default): one radiating patch per boundary facet of
  the mesh; the irradiation varies along a surface as the mesh resolves it,
  but the view factors cost `N²` (8 bytes each: 20 000 patches take 3.2 GB).
  Above `max_patches` per enclosure the run stops with the memory estimate and
  points to `patches: {size: ...}`, which groups the facets into patches of
  about that size (a positive length): within each named boundary, facets are
  split in two along their longest extent until a group spans at most `size`
  in every direction and its normals stay within 30° of their mean (a patch on
  a curved surface stays nearly flat); the grouping depends on the geometry
  only, not on the numbering or the processes. The view factors are still
  computed facet to facet and summed, so `{size}` saves the radiosity and
  Jacobian work, not the view factor time. `boundaries`: one patch per named
  boundary, the lumped enclosure of textbooks (exact when each surface is
  isothermal). Emission stays local in every case; only the irradiation is
  averaged on a patch. The manifest gives the patches of each surface
  (`patches`), their number (`patch_count`) and the view factors between the
  named boundaries (area-weighted sums of the patch factors).
- **`view_factors`.** `auto` (default): closed form and quadrature, times a
  visibility fraction from `rays` deterministic rays where something can block
  the view (no rays on a convex enclosure). More `rays` bring what an obstacle hides
  closer to the exact view, and take longer. `unobstructed`: no occlusion test
  (wrong where something blocks the view); `hybrid`: rays for every pair (a
  check of `auto`). `hemicube` is planned, not available.
- **`cache`.** View factors are stored next to the results
  (`results/<name>/cache/`) and reused when the radiating geometry and the
  settings are the same; `{directory: path}` shares one cache between runs
  and models (a relative path is taken from the model file's folder);
  `false` turns it off.
- **`irradiation`.** How the non-local part enters Newton's method. `exact`
  (default): the irradiation of every patch is recomputed from the current
  temperature before every residual evaluation, so the residual is exact, and
  the Jacobian is exact too: besides the local term `4 ε σ T³` it carries the
  coupling between the patches through the radiosity balance (a low-rank
  correction, one rank per patch, applied without assembling it). Newton's
  method converges quadratically within `solver.max_iterations`; each linear
  solve is GMRES preconditioned by the local Jacobian (with the direct solver,
  its LU factorisation: at most one GMRES iteration per patch, plus one, and
  far fewer in practice). The radiosity balance is inverted once (dense) for up
  to 4 000 patches per enclosure and solved by GMRES above (manifest:
  `radiosity`).
  `lagged`: the irradiation is held during each Newton solve, then updated,
  until it changes by less than the study's relative tolerance (a fixed point;
  a fallback when `exact` struggles).
- **Results.** `omphys run` reports `net_radiation` on each radiating boundary:
  the net radiation leaving it, `∫ ε (σ T⁴ − G) ds`, in W (W/m on plane 2D
  models). `heat_flow` stays what it is on every boundary: the flow
  *conducted* out of the solid through it. On a radiating boundary whose
  temperature is solved, the two are equal (to Newton's tolerance). On a
  radiating boundary at a fixed `temperature`, they are different quantities:
  `heat_flow` is the conducted flow the fixed temperature takes or supplies
  (zero on an isothermal body, as in the example below), `net_radiation` the
  radiation it exchanges; read the radiation there from `net_radiation`. One
  line per enclosure summarises it, and `manifest.json` has
  `engine.nonlocal`: per surface its area, view factors, ambient factor,
  irradiation and net radiation; the view factor method, facets, time, cache key
  and hit, the reciprocity and summation corrections and the row sums before
  them; and the radiosity solves. Two isothermal strips (fixed temperatures)
  open to a 0 K ambient, which takes the 2.88 kW/m the sum leaves:

  ```text
      heat.heat_flow through face1: 0 W/m
      heat.heat_flow through face2: -4.18368e-11 W/m
      heat.net_radiation through face1: 11378.3 W/m
      heat.net_radiation through face2: -8496.6 W/m
      heat: enclosure default, 2 surfaces (open, one patch per boundary): view factors auto with 16 rays over 40 facets in 0.007 s (cache miss); corrections reciprocity 0, summation 0; 6 radiosity solves; net radiation sums to 2.88e+03
  ```

  The view factors are computed with the radiating facets gathered on every
  process and their rows shared among the processes, and give the same numbers on
  any number of processes.

## Mesh size

Give the size of the cells in one of two ways: a level, or sizes by hand.

(mesh-level)=
### Automatic levels

```yaml
mesh:
  level: normal                   # coarse | normal | fine | very_fine
```

Omphys measures the geometry and chooses the sizes (ADR 0075): larger cells in the bulk, smaller
ones in thin parts, around holes and other curved sides, on short edges and on narrow faces.

| Level | Largest cell, as a part of the body's diagonal (1D, 2D, 3D) | Cells across a thin part (1D, 2D, 3D) | Cells around a full circle (2D, 3D) | Most cells (2D, 3D) |
| --- | --- | --- | --- | --- |
| `coarse` | 1/20, 1/15, 1/10 | 5, 2, 1 | 12, 8 | 20 000, 30 000 |
| `normal` | 1/50, 1/30, 1/18 | 10, 4, 2 | 24, 14 | 50 000, 100 000 |
| `fine` | 1/100, 1/60, 1/30 | 20, 6, 3 | 48, 22 | 150 000, 300 000 |
| `very_fine` | 1/200, 1/120, 1/48 | 40, 10, 4 | 96, 32 | 400 000, 800 000 |

**A level is a starting point, not a promise of accuracy.** It sees the shape of the body, not
what happens in it. It does not see a boundary layer of a flow, a front that moves, a wave shorter
than the cells, or a corner where the field has no limit. Run the next level and compare the number
you need: if it changes too much, the mesh is not fine enough. [ADR 0075](../adr/0075-automatic-mesh-levels.md)
has the errors measured on examples with a known solution.

- **Bending and thin layers need elements of degree 2** (`discretization: {degree: 2}` in the physics). With
  degree 1, which is what a solid has without it, the deflection of a slender beam was 11 % too small at `normal`, against
  0.1 % with degree 2.
- `level` replaces `max_size` and `min_size`: a file with both is refused. Without `level` the mesh
  is the same as before.
- `refinements` work with it, and the smallest size applies. Use them for what a level cannot see.
  A refinement larger than the level's largest size would do nothing, and is refused.
- The first mesh of `adaptive` can come from a level.
- The number of cells is estimated before meshing. Where the details ask for more cells than the
  limit of the level, they get larger ones, and `omphys run` warns. It happens in large thin sheets
  and in parts with many small holes. The limit is near, not exact, and does not count
  `refinements`.
- A curved side keeps at least 5 cells around it. Where that alone goes far above the limit, as for a
  wire thousands of times longer than its radius, the run stops before meshing and says so.
- The sharp tip of a cone often makes Gmsh fail, with a level as with a size by hand. End it in a small flat.
- The mesh follows the geometry: a sweep that changes a thickness gets the cells of each thickness.
- A mesh file (`source.mesh`) is used as it is, and refuses a level. `omphys verify` needs
  `max_size`, because it halves it.
- The geometry preview shows the shape with a few cells of its own, not those of the level.
- `manifest.json` has the level under `geometry.level`: the largest and the smallest size (m), the
  estimated cells and, if the details were left coarser, what they asked for (`limited`).

### Sizes by hand

`mesh.max_size` and `mesh.min_size` apply when Omphys meshes the geometry with
Gmsh (a primitive or a CAD file, see [Geometry source](#geometry-source)):

- `max_size` is the target element size everywhere: a larger value gives a
  coarser mesh, a smaller one a finer mesh. Gmsh aims at the size; in 3D the
  longest edge of a tetrahedron may reach about twice it.
- Above about 1,000,000 estimated cells, `omphys run` prints a warning before meshing and goes on.
  The estimate is rough and usually low.
- Without `max_size`, Gmsh's default applies: about a tenth of the diagonal of
  the geometry's bounding box.
- `min_size` (not larger than `max_size`) raises any size below it: without
  `max_size`, it coarsens a mesh whose default size is smaller. With `max_size`
  set it changes nothing, since a refinement (below) may not ask for less.
- A ready-made mesh file (`geometry.source.mesh`) is used as it is: both
  settings are ignored, and `omphys run` and `manifest.json` (`geometry.note`) say so.

### Local refinement

`mesh.refinements` asks for smaller cells in part of the geometry, each zone
under a name of your choice:

```yaml
mesh:
  max_size: 5 mm
  refinements:
    in_the_coating:               # a region
      regions: coating
      size: 0.5 mm
    at_the_electrode:             # a boundary: from it, the size grows into the domain
      boundaries: electrode
      size: 0.2 mm
    near_the_joint:               # a distance to a boundary, here an interface
      boundaries: joint
      distance: 1 mm              # the size holds up to here
      size: 0.2 mm
      transition: 4 mm            # then grows to max_size over this length
    hot_spot:                     # a box: two opposite corners
      box: [[0 mm, 0 mm], [2 mm, 1 mm]]
      size: 0.1 mm
```

| Key | Meaning |
| --- | --- |
| `size` | Cell size in the zone; required, from `min_size` to `max_size`. |
| `regions`, `boundaries`, `box` | The zone: exactly one of them. `boundaries` takes outer boundaries and interfaces. A corner of the `box` has one length per coordinate (`r`, `z` in `2d_axisymmetric`). |
| `distance` | Only with `boundaries`: the size holds up to this distance from them (default 0). |
| `transition` | Length, outside the zone, over which the size grows linearly to `max_size`. By default twice the difference between the two sizes, so that the size grows by half the distance travelled. |

- Where zones overlap or their transitions meet, the smallest size applies.
- Sizes are targets, as `max_size` is. A zone much smaller than the cells
  around it needs its transition for Gmsh to notice it: do not shorten it below
  the size of those cells.
- With refinements, sizes come only from these zones and `max_size` (without it,
  a tenth of the diagonal). Without them the mesh is the same as before.
- Primitives, shapes, CAD and STL files take refinements, and so do the
  preview and the runs under `mpirun`. A mesh file (`source.mesh`) is refused:
  refine it where it was made.
- `omphys verify` halves `size` at each level, as it does `max_size` and
  `min_size`; `box`, `distance` and `transition` say where the zone is and stay,
  so the cells are halved everywhere.
- The two sides of a [periodic condition](#periodic-conditions) share one mesh:
  zones must reach both alike (name both boundaries, or let a box span them),
  otherwise the run stops with the two sizes found.
- `manifest.json` records each zone under `geometry.refinements`: the sizes and
  lengths in m, and the number of faces, edges or solids it took.

`examples/thermal/reentrant_corner` refines the corner of an L-shaped plate,
where the temperature gradient is unbounded.

### Adaptive refinement

`mesh.adaptive` refines the mesh where the error of the solution is: the model is
solved, its error estimated, the cells with most of it split, and so on (ADR 0062).

```yaml
mesh:
  max_size: 5 mm                  # the first mesh
  adaptive:
    target_energy_error: 0.02
    max_cells: 50000
```

| Key | Meaning |
| --- | --- |
| `target_energy_error` | Estimated relative error at which to stop, between 0 and 1; required. |
| `max_cells` | A mesh with more cells than this is not solved (default 200000). |
| `max_rounds` | Most times the mesh is refined (default 20). |
| `marking` | Fraction of the squared error held by the cells split in each round (default 0.5). Less gives more rounds. |

- The error is in the energy norm, a measure of the whole field: for heat conduction,
  the error of the temperature gradient weighted by the conductivity; for a solid, that of
  the strain weighted by the stiffness. It is relative to the solution, minus its mean for a
  scalar field. The error at one point may be larger.
- It is an estimate, not a bound. The true error was up to 1.7 times larger in the cases
  measured on flat sides, and for solids sometimes smaller, so leave a margin in the target.
- `manifest.json` lists the cells, unknowns and estimated error of each round under
  `engine.adaptive`. The results, and `mesh`, are those of the last mesh. If a limit
  stops the run before the target, the run is valid, with a warning, and the manifest has
  `target_reached: false`.
- It works with `heat_transfer`, `bioheat`, `electric_currents`,
  `electrostatics`, `species_transport`, `pde` with one field, `solid_mechanics` and
  `solid_mechanics_plane_stress`, alone or together, on every region or on part of them, in stationary
  and transient steps (below), in 2D (`2d_axisymmetric` too) and 3D, linear or not, and
  under `mpirun`. Mesh files with curved cells,
  contacts, periodic conditions, state variables, co-simulation and radiation between
  surfaces are refused.
- Solids: `linear_elastic` only, without `formulation: mixed`, and with a Poisson's ratio of at
  most 0.45 except in plane stress; a ratio that follows a temperature must be a table. Closer to 0.5 the estimate falls well below the error.
- **Several physics**, one after the other or coupled both ways, through `joule_heating`,
  `thermal_expansion`, or data that read another field. Each one is measured against its own
  solution and has to reach the target; `engine.adaptive` lists them under `physics` in each
  round, and the target is compared with the worst. The coupling `reactions` is refused.
- The estimate of a physics leaves out what it inherits from the errors of the fields it reads.
  With elements of the same degree that is the smaller part. With richer elements than those of
  the field it reads (a P2 temperature heated by a P1 potential) it may be most of the error,
  and the run has a note: give both the same `degree`.
- With physics coupled both ways, the estimate does not see how much the coupling amplifies the
  errors. Far from an instability that is little. Close to a thermal runaway (a conductivity
  that grows with the temperature, at a fixed voltage) a coarse mesh may report 30 % when the
  temperature is wrong by more than its own rise: refine more and compare the temperatures.
- A solid whose load is only round-off (thermal expansion at the reference temperature
  everywhere) has no error to compare with, and the run goes on to a limit.
- With a physics on part of the regions, only cells with the physics are marked, but
  `max_cells` counts the whole mesh.
- Regions, boundaries and interfaces keep their names, and flat ones their sizes.
- **Curved sides** (primitives, `shapes`, CAD files and FreeCAD documents): a node added on a
  curved boundary, or on a curved face between two regions, is moved onto it, so the mesh gets
  closer to the geometry as it is refined. With straight cells the estimate does not
  see the sliver left between them and the curve: with elements of `degree: 2` or more the true
  error was up to 2.1 times the estimate. Add `geometric_order: 2` there: each round is
  solved on [curved cells](#curved-cells), and on a ring in P2 the estimate was then within 5 % of
  the true error, itself 2.4 times smaller with as many unknowns. A cell that would fold over
  follows its side only part of the way (`cells_held_back`, with a note). The manifest has the size of that sliver, the nodes
  moved, and those left on the chord because the move would fold or flatten a cell
  (`engine.adaptive.curved_sides`: `largest_gap_m`, `nodes_moved`, `nodes_left`). A few cells
  along each curve in the first mesh are enough; far fewer leave more nodes behind.
- An STL surface or a mesh file has only flat facets, with nothing about the shape they stand
  for, so its curved sides keep the facets of the first mesh.
- With `refinements`, the first mesh has them. A mesh file can be refined too, if its
  cells are straight.
- `omphys verify` ignores it.

**With several study steps**, one mesh serves them all, and every round solves all of them again.
Each physics has to reach the target in each step. The manifest gives, in each round, the errors
of each step under `steps`.

**In a transient step** (ADR 0071), one mesh serves the whole step. The model is solved from the
start of the step to its end, the squared error of the mesh is summed over the time, the cells
with most of it are split, and the step is solved again from its start.

- It works with `heat_transfer`, `bioheat`, `species_transport`, `pde`, `electric_currents`,
  `electrostatics` and the quasi-static linear solids, alone or together, also coupled by
  `joule_heating` and `thermal_expansion`; with both schemes and with fixed or adaptive time
  steps. Each physics has its own error and has to reach the target.
- Refused: inertia (`dynamics: dynamic`, `mass`), `formulation: electroquasistatic` and
  `immobile_exchange`.
- With `perfusion_damage` in `bioheat`, the target is still the error of the temperature. The
  error that the accumulated damage carries, and passes on to the perfusion, is not in the
  estimate, and a note says so: compare the lesion with that of a smaller target.
- `target_energy_error` is the error **of the mesh**, integrated over the time and relative to
  the solution integrated in the same way. **The error of the time steps is not estimated**:
  `omphys validate`, the end of the run and the manifest (`time_error: not estimated`) say so.
  Compare with a run with a shorter `span.step`, or a smaller `tolerance`.
- `estimated_energy_error` is then the square root of an energy times a time.
- Version 1.4.0 left the solution of a quasi-static physics (a potential, a displacement) at the
  start of the span out of the estimate. Its errors differ a little from those of later versions,
  and a state that is on only at the start, such as the first pair of switched electrodes, got no
  small cells there.
- It pays when what needs small cells stays in one place: a layer under a wall, a source that
  does not move, a corner. When it moves, every cell on its way stays small during the whole step
  and there is little or no gain over a uniform mesh.
- When something is switched during the step, by an [event](#global-variables-and-events) or by an
  expression of time, the mesh serves every state. Each one weighs by its energy and by how long
  it lasts: what is on for a short time takes small cells only with a small target. An event that
  reads the solution, as a thermostat does, may switch at another instant on each mesh; the mesh
  only gets finer, so the rounds end all the same. A study step for each state gives
  each one its own target.
- The estimate is made after every time step, on every mesh, and takes most of the time of a
  round. Against a uniform mesh with the same error, small 2D models ran 2 to 2.5 times faster
  with elements of `degree: 1`, and no faster with `degree: 2`.
  Joule heating over a re-entrant corner ran about twice as fast for an error of 2 % or less,
  and slower for 3 %.
- With an `advection` source that dominates over conduction in a cell, the estimate is larger
  than the error (3.3 times in the coarsest case measured), and the mesh finer than needed.
- Make the first mesh fine enough to see the initial field and the sources: what falls between
  its nodes is not in the estimate either.

`examples/thermal/oscillating_wall` refines the layer under a wall whose temperature oscillates.

### Mesh optimisation

`mesh.optimize: true` improves the worst tetrahedra once the mesh is made (default `false`).
It moves and reconnects the nodes inside each region, with the Netgen optimiser that comes in
Gmsh. The surface mesh is kept: boundaries, interfaces and periodic sides have the same nodes
and facets with it and without it. Try it when `omphys run` warns of a `poor mesh`.

Measured on the examples (Gmsh 4.15.2, straight cells; SICN is 1 for the best cell, see
[mesh quality](../how-to/run-a-model.md); `p1` is the value below which 1 % of the cells lie):

| Example | Cells | SICN min | SICN p1 | CPU to mesh |
| --- | --- | --- | --- | --- |
| `thermal/layered_plate` | 2090 → 2555 | 0.04 → 0.38 | 0.44 → 0.52 | 0.3 s → 1.3 s |
| `thermal/hollow_sphere` | 18164 → 16632 | 0.30 → 0.35 | 0.37 → 0.65 | 1.8 s → 5.9 s |
| `thermal/steel_wall` | 2624 → 2785 | 0.30 → 0.53 | 0.38 → 0.64 | 0.2 s → 1.0 s |
| `thermal/circuit_board`, 1.5 mm | 8919 → 10021 | 0.35 → 0.47 | 0.64 → 0.62 | 1.7 s → 5.6 s |
| `electric/busbar_joint` | 2045 → 2598 | 0.30 → 0.48 | 0.49 → 0.65 | 0.3 s → 1.5 s |
| `bio/electroporation_needles` | 10952 → 11259 | 0.30 → 0.44 | 0.37 → 0.59 | 2.2 s → 8.4 s |
| `solid/cantilever_modes` | 834 → 1475 | 0.34 → 0.51 | 0.45 → 0.64 | 0.3 s → 1.1 s |

- It is off by default: meshing takes 3 to 6 times longer, and the number of cells changes
  (often a few more; 77 % more in the coarsest of these meshes).
- It works on primitives, shapes, CAD, STL and FreeCAD files, keeps the sizes of `refinements`
  close to what they were, and gives the same mesh every time.
- With `geometric_order: 2` the straight cells are improved first and then curved. Next to a
  curved side the worst cell may gain nothing: what limits it there is the bulge of the side.
- With `adaptive`, every refined mesh is optimised too, between the same surfaces and before
  `geometric_order: 2` curves it. A region keeps the cells it had if its worst cell would get
  worse, and the whole mesh does if it would exceed `max_cells`;
  `engine.adaptive.optimized_meshes` counts the refined meshes that changed. The same true error
  took 23 to 75 % fewer unknowns, and the estimate got closer to it. Process 0 does this
  alone and holds the whole mesh: with first-order elements it took longer than it saved in most
  of the cases measured, with up to 40 000 unknowns ([ADR 0062](../adr/0062-adaptive-mesh-refinement.md)).
- Refused, with a message: 1D and 2D models, which have no tetrahedra, and a ready-made mesh
  (`geometry.source.mesh`), which is used as it is.

### Curved cells

`mesh.geometric_order: 2` gives the cells curved edges and faces that follow the
geometry (each edge gets a node on the curve or surface it belongs to). With the
default, 1, a circle is a polygon, and that error, proportional to the square of
the cell size, limits every field on it, whatever its degree:

| Disc and ball, P2 | order 1 | order 2 |
| --- | --- | --- |
| Area, volume, length of a circle | h² | h⁴ |
| Field, L2 error | h² | h³ |
| Gradient, H1 error | h^1.5 | h² |

Use it with `discretization.degree: 2` or more: a field of degree 1 gains little,
and on curved cells it no longer reproduces a linear field exactly. The number of
cells and of unknowns is that of order 1; the integrals cost more, since the
degree of their quadrature grows. A `quadrature_degree` you fix is used as
given: allow about 2 more than on straight cells. A geometry without curves gains nothing.

- Primitives, shapes and CAD files take it, with interfaces, refinements,
  physics on part of the regions and `mpirun`. A mesh file brings the order of its
  own cells (see [Gmsh mesh file](#gmsh-mesh-file)).
- With [`adaptive`](#adaptive-refinement), the refined mesh stays straight and the
  cells are curved for each solution.
- Between two curved sides close to each other (a coating thinner than the
  cells), a curved cell may fold over itself. Omphys has Gmsh repair such cells
  (`geometry.repaired_cells` in `manifest.json`) and, if some remain, stops with
  their place: use smaller cells there.
- Probes find the cell from its curved shape. A probe exactly on a curved
  boundary may still fall just outside the mesh; put it slightly inside.
- The files hold second-order cells (`Triangle_6`, `Tetrahedron_10`): XDMF and VTK
  then keep a P2 field without loss, and only higher degrees need the `.bp` folder.
- The preview is drawn with straight cells in both cases.
- [Periodic conditions](#periodic-conditions) take them when the two sides have the same nodes.
- `surface_to_surface` radiation takes the view factors of the curved facets, and a concave one
  sees itself too (see the [theory page](../theory/heat-transfer.md)).
- Refused, with a message: STL files (their surface is flat triangles).

## Periodic conditions

A periodic condition ties the field on some outer boundaries (the *target*) to
the field on others (the *source*): a representative cell of a periodic
medium, a strip of a long device, one sector of a part with rotational
symmetry (ADR 0052). It is declared once for the model, next to the geometry,
and applies to every physics on both sides:

```yaml
constraints:
  cell_x:
    type: periodic
    source: [left]                # independent side
    target: [right]               # follows the source
    translation: [1 cm, 0 cm]     # x_target = x_source + translation
    # physics: [heat]             # optional; default: every physics
    # antiperiodic: false         # true: u(target) = -u(source)
  sector:
    type: periodic
    source: [cut_a]
    target: [cut_b]
    rotation: {angle: 30 deg, center: [0 m, 0 m, 0 m], axis: [0, 0, 1]}
```

- Give exactly one of `translation` (lengths, one per coordinate) or `rotation`
  (`angle`, with a unit, counter-clockwise about the axis; a number without one is in rad, with
  the same warning as in `orientation`; `center`, lengths;
  `axis`, three numbers, only in 3D, where it is required; a 2D rotation is about
  the out-of-plane axis). A 1D model takes only a translation; a
  `2d_axisymmetric` model only a translation along the axis (`[0 m, h]`).
- `source` and `target` are outer boundaries, not interfaces; a boundary is in
  at most one side of a constraint and the target of at most one constraint in each
  physics. A cell periodic in x and y has two constraints. Two physics may have
  different ones on the same sides (with `physics:`): a potential `antiperiodic`
  where the temperature is periodic.
- A physics the constraint applies to takes no boundary condition on a source or
  target boundary: the constraint already sets the field there. Fixed values on
  other boundaries that touch the periodic sides (the corners of a strip) win
  over the constraint.
- A physics solved by a stationary step, or a quasi-static one in a transient step, needs
  at least one `dirichlet`-type or
  `robin`-type condition (a fixed value, convection) outside the periodic sides:
  with only natural conditions its field would be known up to a constant.
  An `antiperiodic` constraint already excludes a constant, so it needs none
  (except a displacement tied by a half-turn, which leaves translations free).
  Nor does a `pde` physics with an `absorption`, which fixes the level by itself: a cell with all
  its sides periodic is solved with a very small one
  ([example](../how-to/solve-on-a-segmented-image.md)).
- A rotation also turns a vector field (a displacement): `u(target) = R u(source)`,
  or `-R u(source)` when antiperiodic. The model must allow it: the loads, the
  axes of an anisotropic material and the prescribed values have to turn with the
  sector. Where a boundary with prescribed values touches a target, prescribe
  every component that the rotation mixes; a condition on only some of them is
  refused at the solve (one on the component along the axis is fine).
- `antiperiodic` reverses the sign of the field itself, not of its deviation from
  a mean: solve for a temperature that oscillates about 300 K as a difference
  to 300 K. The equation has to allow the change of sign too: a linear one does; a
  conductivity that depends on the temperature must be even in it, and a hyperelastic
  solid does not.
- For a full circle, a periodic sector has an angle of 360 degrees / n; an
  antiperiodic one needs an even n. Omphys does not check it.
- When Omphys meshes the geometry (primitives, shapes, CAD files and FreeCAD documents), the
  target sides get a copy of the source mesh, so their nodes pair one to one. A side may have
  several boundaries and any number of faces, flat or curved, cut by the interfaces between
  regions or with holes. Each target face copies the source face that the map sends onto it.
- The two sides must be the image of each other. If they are not, the meshing stops and
  names a face without a counterpart: `the translation does not map left onto right; largest gap
  0.3 m: face #14 of right, centred at (1, 0.5, 0.5) m, has no counterpart on left`. Give the
  translation to seven digits or more.
- Sides of the same outline that are divided differently, such as an inclusion that touches only one
  of them, are meshed each on its own, as in a mesh file (see "Accuracy" below). `manifest.json`
  says so under `geometry.periodic`: the faces (2D: edges) of each target, and how many of them
  are `matching`.
- STL and mesh files keep their own facets on the two sides.
- [Curved cells](#curved-cells) need the same nodes on the two sides: sides that would be
  interpolated are refused. With a field of degree 3 or more, so is a side with an edge that
  bulges out of the geometry; when only one side does, make it the target.

`omphys validate` checks the block without the solver package. Solving needs
`dolfinx_mpc` (in the conda environment, the Docker image and the conda-forge
package on Linux and macOS: `conda install -c conda-forge dolfinx_mpc`); without it
`omphys run` stops at the start of the solve with that install hint. conda-forge
has no Windows (`win-64`) build of `dolfinx_mpc`: on Windows, run Omphys inside WSL
or the Docker image.

How the solve imposes it: the degrees of freedom of the target are eliminated
in favour of those of the source, `u(x_t) = u(g⁻¹(x_t))`, by a multipoint
constraint built by the FEniCSx backend after the physics has built its space
and Dirichlet conditions; the constrained system is assembled directly, the
target values are set back from the source after every linear solve and every
Newton iterate, and the field written, probed and read by other physics is an
ordinary field of the physics' space. The formulations do not change.

- **Available now:** stationary and transient steps of a physics on its own
  or of a member of a coupled group solved `segregated` (below),
  linear or nonlinear (Newton's method, with its pseudo-transient
  continuation): the θ schemes (backward Euler, Crank-Nicolson, adaptive
  steps, quasi-static physics) and generalized-alpha (elastodynamics, linear
  or with Newton's method); scalar fields and vector fields (a displacement);
  translations and rotations, periodic and antiperiodic; several constraints on
  one physics (a cell periodic in x and y, a sector periodic along its axis: a
  target edge or corner follows the one source edge or corner; their targets
  must be planar); eigenvalue steps (`eigenfrequency`, with `prestress: previous` too,
  `eigenvalue` and `buckling`), whose modes are those that satisfy the constraint: a
  cell or a sector does not give the modes of the whole body that vary from one
  cell to the next in another way; serial and MPI.
- **Coupled physics** ([`coupling_strategy: segregated`](#couplings-between-physics)
  and one-way chains, stationary and transient, fixed or adaptive steps, with inertia,
  on part of the regions): each member takes the constraints that apply to it, all of
  them or only some. The others read its complete field, and the convergence test, the
  relaxation and both accelerations work on it too, target values included. A member with
  a constraint assembles its matrix again at each solve (the others keep it when nothing in
  it changed). A `monolithic` group with a constrained member is refused by
  `omphys validate`.
- **`antiperiodic: true` with `prestress: previous` or `buckling`** is refused: the
  stress of the previous step changes sign from one side to the other, so the
  prestressed body does not repeat itself; model the whole period.
- **On the rotation axis** a node is its own image: a scalar is free there
  (zero when antiperiodic), and a displacement can only be along the axis (zero in
  2D).
- **Prescribed values that contradict the constraint**, where a boundary with a
  fixed value touches a target, are kept, and the run reports them in a note
  (also in `manifest.json`, `engine.notes`): the largest difference from the
  value the source gives, or the number of target nodes whose source node is
  free. The values are those at the start of the step, compared where the meshes
  of the two sides match.
- **Target nodes that follow a source node with a prescribed value** receive its
  share as a known value, also when it changes with time. It happens next to a
  corner with a fixed value when the meshes of the two sides do not match there, or
  when a condition touches only the source.
- **Accuracy on sides that do not match:** interpolating the source's values does not
  balance the flux through the two sides facet by facet. Where a flux crosses
  them this adds an error of a lower order than quadratic elements have (measured
  on a sector: L² rate about 1.5 instead of 3, H¹ about 0.9 instead of 2; linear
  elements keep theirs). Mesh the two sides alike when that matters. There, the
  consistent flow through a fixed boundary also leaves out the share of the target nodes
  that follow its corner: measured on an electrode, 1.8 % of the current with 12 cm cells,
  halved with the cell size.
- **A flow** (`laminar_flow`, stationary or transient, on its own or in a segregated group):
  the velocity and the pressure
  are both periodic, so the mean pressure gradient is not in the pressure; give it as a
  `body_force` ([periodic flow](../theory/laminar-flow.md#periodic-flow)). Refused: `antiperiodic`
  and sides that do not have the same nodes.
- **Refused with a message, for now:** coupled groups solved `monolithic`,
  mixed formulations, physics with non-local terms, fields
  broken on contact interfaces, and sources, fluxes or coupling terms on an interface inside
  the constrained physics (the heat of an electrical contact, for one): `dolfinx_mpc` does
  not assemble them. The other members of a segregated group may have contacts and
  sources on interfaces.
- Meshes read from a file are used as given: when the two sides do not match,
  each target node follows an interpolation of the source field (several
  masters, with their weights). Before solving, the backend checks that the map
  sends the midpoint of every target facet onto the source, within 5 % of the
  largest target facet, and stops with the largest gap otherwise ("constraint
  `cell_x`: the translation does not map right onto left; largest gap ..."). It checks the
  source against the target too, unless the physics is on part of the regions: there, a side
  may face a region where the physics is not solved.
- `manifest.json` records, under `engine.constraints`, one entry per physics and
  step: `study`, `step`, `physics`, the `constraints` (name, sides,
  `antiperiodic`, `translation_m` or `rotation`, `largest_gap_m`), `slave_dofs`
  (target degrees of freedom eliminated) and `masters`: `matching` (one source
  node per target node) or `interpolated`.
- The consistent (reaction) boundary flows are not reported on source or target
  boundaries: their degrees of freedom are eliminated. Flows computed from the
  gradient are.

Verification (serial and `mpirun -n 2`). Stationary heat: a manufactured solution periodic
in x with a nonzero normal derivative on the periodic sides converges at L² rate
2.18 (P1) and 3.13 (P2) and H¹ rate 1.09 and 2.05, with a constant or a
temperature-dependent conductivity; in 3D, periodic in x and y, P2 gives 3.12
and 1.98; a periodic strip heated by `q₀ (1 + cos αx)` or `q₀ (1 + sin αx)`
matches the closed-form solution to 4e-3 K on a P2 mesh of 6 cm cells (wave
amplitude 12.7 K); on a mesh file with 8 and 11 facets on the two sides the
error is 2.5e-3 K and falls to 5.4e-4 K when both are halved. Transient (heat): with a
solution periodic in x that P3 holds exactly, the time rates are 0.98 (backward
Euler) and 2.07 (Crank-Nicolson), also with k(T); the L² space rates of a
transient MMS are 2.18 (P1) and 3.13 (P2); a decaying mode of a periodic strip
matches its closed form to 1.5e-3 K. Vector (linear elasticity, plane strain,
periodic in x): L² rates 2.13 (P1) and 3.19 (P2), H¹ 1.09 and 2.08, both sides
equal to round-off; generalized-alpha time rate 1.99; a neo-Hookean strip with
`spectral_radius: 1` keeps `kinetic + strain` to 5e-13. Coupled (Joule heating with
σ(T), both fields periodic and with a flux through the sides): L² rates 2.17 (P1) and
3.13 (P2), H¹ 1.08 and 2.05, the same with the constraint on only one of the two; on sides
that do not match, P1 gives 2.10 and 1.05; time rates 0.97 and 2.08. A 60° sector with an
antiperiodic potential and a periodic temperature gives the solution of the full circle to
5e-15 V and 2e-12 K; a heated solid with inertia in a 120° sector, to 1e-14 of its
displacement.

## Time stepping

A transient step marches from `span.start` (0 s by default) to `span.end`
with the θ scheme: `backward_euler` (first order, the default) or
`crank_nicolson` (second order; it starts with backward Euler steps, which damp
the oscillations of rough initial data).

`laminar_flow` solves the velocity with a pressure that has no time derivative, and takes
`backward_euler` or `bdf2` (second order), not `crank_nicolson`; the other physics take
`bdf2` only when solved together with a flow (they read it, or it reads them). See [transient flow](../theory/laminar-flow.md#transient-steps).

A *quasi-static* physics has no time derivative (`electric_currents`, ADR
0018): a transient step solves it as a stationary problem at each of its
instants, the first included, with the data of that instant. It needs no
`initial` value, and the scheme and `adaptive` do not apply to it.

A field with a second time derivative (the displacement of `solid_mechanics`,
ADR 0028) is integrated by **generalized-alpha** (Chung–Hulbert), second order,
whatever `scheme` says (`scheme` is for the first-order fields;
`scheme: generalized_alpha` is accepted only on steps without them).
`spectral_radius` (ρ∞ in [0, 1], default 0.8) sets its numerical dissipation:
1 conserves the energy (Newmark's average acceleration), smaller values damp the
high, mesh-dependent frequencies and hardly the low ones. Displacement and
velocity start at zero (rest) unless a previous step solves the field or an
`initial` value gives them. With `adaptive` (same keys as below) the
local error of each step is the Zienkiewicz–Xie estimate `Δt² |β − 1/6| max|a_{n+1} −
a_n|` relative to the largest displacement (`absolute_tolerance` in metres for a
displacement); one solve per attempt (the estimate is of the order of the true local
error, 0.5–1 times it). The estimate leaves out
the prescribed values, which have no error. In a
coupled group (thermal stress through
`thermal_expansion`, ADR 0018) the dynamic member is solved with the others at each
instant, its residual and coupling terms weighted `1 − α_f` at the new level and `α_f` at
the old one, with fixed or adaptive steps.

Initial values of a second-order field are given whole or by component, as constants or
expressions in space; the field's rate (`velocity` for a displacement) is an initial-only
value in the field's unit per second. Components left out start at zero:

```yaml
physics:
  solid:
    type: solid_mechanics_plane_stress
    dynamics: dynamic
    initial:
      displacement_y: {expression: "1[mm] * sin(pi * x / 2[m])"}   # or displacement: 0 m (every component)
      velocity_x: 0.1 m/s                                           # velocity, velocity_<axis>
```

A component must be one of the model's coordinates (`x`, `y`, `z`; `r`, `z` when
axisymmetric); a value for the whole vector and one of its components may not both be given.

A physics with such a field may say how transient steps treat its inertia with
`dynamics: quasi_static` (no inertia: solved as a stationary problem at each
instant, e.g. thermal stress) or `dynamics: dynamic` (generalized-alpha with the
mass of the density). Without the key, the physics' own default applies: the solid
mechanics interfaces are quasi-static by default (thermal stress follows the
temperature), so elastodynamics needs `dynamics: dynamic`.

Rayleigh damping of such a physics, `C = a_M M + b_K K` (modal ratio
`ζ(ω) = a_M/(2ω) + b_K ω/2`), is a physics setting, by coefficients or by two
(frequency, ratio) pairs:

```yaml
physics:
  solid:
    type: solid_mechanics
    dynamics: dynamic
    damping: {rayleigh: {mass: 1.2 1/s, stiffness: 2e-5 s}}   # either a coefficient may be left out
    # damping: {rayleigh: {ratios: [{frequency: 10 Hz, ratio: 0.02}, {frequency: 100 Hz, ratio: 0.02}]}}
```

A dynamic step writes the velocity next to the field (`<study>_<step>_<physics>_velocity.*`),
and the acceleration (`..._acceleration.*`) when `output: {acceleration: true}`, and lists
in `manifest.json` (`engine.dynamics`) per physics the scheme, ρ∞, the Rayleigh
coefficients and, at each output instant, the kinetic and strain energies, the work done on
the body since the start of the step and the energy the Rayleigh damping took out (`kinetic_J`,
`strain_J`, `work_J`, `dissipated_J`; J, J/m in plane 2D). They close the balance
`kinetic + strain + dissipated = kinetic₀ + strain₀ + work`, to round-off with ρ∞ = 1;
below 1 the difference is the scheme's numerical dissipation. A `pde` with `mass` lists them as
`kinetic`, `strain` (`½ a(u, u)`, of its spatial terms), `work` and `dissipated` (its `damping`
too), in the `energy_unit` of the entry: its `source_unit` times its `unit` times a volume;
with a coefficient that reads the field, the general or the weak form, `strain` counts from the
start of the step. The work counts the loads (tractions, pressures, body forces; a pressure
that follows a hyperelastic surface too) and the reactions of prescribed values that move;
`prescribed_work_J` (`prescribed_work`) is that last part, and `work_of` lists what the work
counts. Until version 1.3.0 it left out the reactions and the follower pressure. With ρ∞
below 1 the forces are those of an instant after the middle of the step, and the work is of
first order in the step. In a coupled group the couplings count as loads, except the thermal
strain of a linear solid, whose energy is part of `strain_J`. A later dynamic step of the
same physics starts from both the displacement and the velocity; any other step in between
starts it at rest.

**Fixed step** (no `adaptive` key): every step is `span.step`, the last one
shorter if needed to end at `span.end`. Results are written at the start, every
`output_every` steps and at the end.

**Adaptive step** (`adaptive` key, ADR 0023): `span.step` becomes the *output
interval*. The instants `start, start + step, ..., end` are reached exactly and
written as with a fixed step (the start, every `output_every`-th instant and
the end); between them the step size is chosen to keep the local error of each
step below the tolerance.

| Key | Default | Meaning |
|---|---|---|
| `tolerance` | `1e-4` | Relative local error allowed per step, in (0, 1): the largest nodal change between the estimate and the step, divided by the largest absolute nodal value of the field |
| `absolute_tolerance` | none | Absolute local error allowed per step, in the unit of the field (e.g. `10 mK`); a step passes when its error is at most `absolute_tolerance + tolerance * max abs(field)`; with fields of several units it bounds those of its unit only |
| `initial_step` | 1 % of `span.step` | First step tried |
| `min_step` | 1e-10 of the span | Smallest step: the run stops if the controller needs a smaller one. Never below 8 units in the last digit of the time (about 1e-9 s at 1e6 s), whatever is given |
| `max_step` | none | Largest step; steps never cross an output instant anyway |

`initial_step` and `min_step` may not exceed `span.step`, and `min_step <=
initial_step <= max_step`. `adaptive: {}` uses every default. In a step that
couples physics (ADR 0018), either strategy, each attempt solves the whole
coupled group; every field's error is measured on its own scale and the
largest decides (see [Coupled physics](../theory/multiphysics.md)); the
manifest's `coupling` entry lists the accepted steps (`adaptive.steps_s`).
Not yet for coupled physics with inertia.

How it works. Each attempt takes one step of size `h` and, from the same
start, two of `h/2` (step doubling); their difference estimates the error of
the two half-steps, which are kept if it is within the tolerance. The next step
is predicted from the ratio of tolerance and error (it grows at most three
times per step); a rejected step, or one whose Newton or linear solve fails, is
retried smaller. With Newton's method a failed solve does not fall back to the
pseudo-transient continuation: the step is retried smaller, and only at
`min_step` is the continuation tried once, as a last resort. Each attempt
costs three solves. With this "error per step"
control the error at the end scales as `tolerance^(1/2)` with backward Euler
and `tolerance^(2/3)` with Crank-Nicolson: dividing the tolerance by 100
divides the error by about 10 and 20. The tolerance is relative to the largest
value of the field: for a temperature in kelvin, `1e-4` allows about 0.03 K per
step at 300 K and 0.1 K at 1000 K. To bound the error in kelvin whatever the
level, add `absolute_tolerance` (both apply: `absolute + tolerance * max`).

`manifest.json` reports, under `engine`, `time_steps` (accepted steps),
`time_steps_rejected`, `time_steps_failed` and the smallest and largest
accepted steps, `time_step_min_s` and `time_step_max_s`.

Without a `min_step` a run may go on for hours with steps that hardly move. It says so, once in
each step of the study, when at least a third of the last 200 attempts were rejected or failed and,
at their pace, the rest of the span would take more than 100 000 attempts. The run goes on: stop it
and look for data or a rate that change abruptly at that time, or give a larger tolerance or a
`min_step`.

Steps also end where the data of the step bend or jump in time: the points of a table, and the
instants of `if`, `abs`, `min` and `max` in an expression of `t`. At most 200 are taken for each value,
the ones that change it most first; the validation warns if more than 5 % of its range is left out. A
smooth pulse, such as `exp(-((t - 14[s])/1[s])^2)`, has no such instant: set `max_step`. A fixed step
does not move, and the validation warns when it is too long for the data. The time of each transient
step starts at `span.start` (0 s if left out), not at the end of the step before; a note says so when
both read the same value.

## Solver settings

Each step may set `solver:`; omitted keys keep their defaults.

| Key | Default | Meaning |
|---|---|---|
| `linear_solver` | `direct` | `direct` (MUMPS LU), `iterative` (CG with GAMG, which gets the rigid-body motions of a solid's displacement as near-null space, or flexible GMRES where the matrix is not symmetric, ADR 0084; GMRES for the block system of a monolithic group; for a flow, [see below](#iterative-solver-of-a-flow)) or `fieldsplit` (the block system of a monolithic group by flexible GMRES with one preconditioner block per physics; see below) |
| `fieldsplit` | | With `linear_solver: fieldsplit` only: `type` and `blocks`, below |
| `relative_tolerance` | `1e-8` | Newton stops when the residual norm has fallen by this factor, relative to the smaller of its value at the start and its value for the zero field; also `ksp_rtol` of the iterative solver |
| `absolute_tolerance` | none | Newton also stops when the residual norm is below this value, in the residual's own units (they follow the physics' data); also `ksp_atol` of the iterative solver where the matrix is symmetric, and the floor of each physics' check in a coupled group; none of them has one when it is not given (until 1.6.0 it was `1e-10`, which left small fields unsolved) |
| `max_iterations` | `25` | Newton iterations per solve (per time step in a transient step) |
| `picard_iterations` | `0` | Most Picard iterations before Newton's method, in a stationary step of a flow solved on its own: the velocity that carries the momentum is that of the last one. For a Reynolds number at which the run is slow or does not converge; 100 is a good value. Refused where no flow would take them (ADR 0033) |
| `line_search` | `backtracking` | `backtracking` shortens each Newton step until the residual falls (PETSc `bt`); `basic` always takes the full step |

`direct` asks for the memory that MUMPS estimates before it factorises, plus 20 %. Where the terms
of the equations differ by many orders of magnitude, as in a wide domain with a fluid of low
viscosity, the factors outgrow it. In a system with several fields, such as velocity and pressure,
the factorisation is then repeated with each field scaled to the same size, which removes the
cause; the solution, its residual and the tolerances are those of the system as given. Otherwise,
or if that is not enough, it is repeated with twice the memory, at most three times.
A factorisation that fits but puts off many pivots (4 % of the rows or more) may give poor solutions,
on which Newton's method may stall: it is tried once with the fields so scaled too, and they stay so
if that leaves at least a quarter fewer.
`engine.notes` says which; the pivoting and the tolerances do not change. This is
so in stationary and time steps, linear or not. Only the memory is raised in eigenvalue steps, in
the blocks of `fieldsplit` solved with `lu` and in the superposition and force solves of
electrostatics.

`line_search: basic` is for a run that stops with "the backtracking line search
found no step that lowers the residual", or that runs out of iterations with
the residual hardly falling, as with fast reactions close to equilibrium. It has no protection against a step that makes things worse, so
some problems that converge by default fail with it (surface radiation from a
bad start). It applies to every Newton solve of the step: one physics, coupled
groups (`segregated` and `monolithic`) and the continuation. The manifest
records it in `engine.newton_line_search`.

Without `absolute_tolerance`, Newton's method has no absolute test (ADR 0029):
it stops when the residual has fallen by `relative_tolerance` or when its step
is below 1e-8 of the solution (PETSc `stol`), two tests that do not depend on
the units or the size of the data. An absolute value suits one scale only:
1e-10 is round-off for a heat residual of order 1e3 W and loose for a species
slab with `D = 1e-9 m^2/s`, whose residual starts near 1e-11 mol/s and which
it accepted without iterating (until 09/12/2026 the default was `1e-10`). Set
it only knowing the residual's scale; if Newton stops by it after iterating
while the residual fell by less than 1e-4, the run warns (`RuntimeWarning`)
that it is loose for the problem. The iterative linear solver and the checks of a
coupled group follow the same rule; a physics whose residual is at the round-off
of its own terms is accepted.

A step below 1e-8 of the solution usually means that the residual is at round-off. Where it is not, the
run warns, once in each step of a study, that *Newton's method stopped too soon*: the field hardly changes
any more, but fluxes and balances may be wrong. Look for a source, a property or a rate that changes almost
at once within a very narrow range of the field, and make it more gradual.

A solve in which no step lowers the residual, so that the field stays where it was, has failed: with
`adaptive` the time step is retried smaller; otherwise the run tries the continuation and, if that fails
too, stops and says at which time. Try a smaller time step, a closer initial value or a finer mesh, and
look for a source, a property or a rate that takes huge values. Until 1.6 the run went on with the field of
the previous instant.

### Iterative solver of a flow

The direct solver is the default and the right choice for every 2D flow and for small 3D ones. In
3D its memory grows fast; `iterative` then solves the same equations in much less (ADR 0077):

```yaml
studies:
  steady:
    steps:
      - type: stationary
        physics: [flow]
        solver: {linear_solver: iterative}
```

- It takes a `laminar_flow` on its own, stationary or transient, or in one coupled group with
  `coupling_strategy: monolithic` (ADR 0080), as in natural convection. The other physics of the
  group have one scalar field each, such as the temperature or a concentration. The segregated loop
  and periodic sides are refused: use `direct`. Heat or species that the flow only carries go in a
  later step, with a solver of their own.
- Each linear system is solved to `relative_tolerance`, and the answer is that of the direct solver
  to about that. It never returns a field that did not reach it: the run stops and says what to do.
- It is made for low and moderate Reynolds numbers, and in natural convection for Rayleigh numbers
  up to about 10⁵ in a steady step. A mesh too coarse for the convection, or a steady flow far from
  the Stokes flow it starts from, makes it stop; there is no continuation as with `direct`. March to
  the steady state with a transient step, which it solves in few iterations, or refine the mesh.
- The notes of the run say how many iterations the linear systems took. Tens are normal.
- A 3D flow with 40 000 unknowns or more that ran with `direct`, and that `iterative` takes, gets a
  note that says so, with the number of unknowns. `omphys validate` cannot say it before: the
  number comes from the mesh, which it does not make.
- A 3D monolithic group with a flow gets the same note from 80 000 unknowns (ADR 0080).

The [theory of the flow](../theory/laminar-flow.md#iterative-solver) explains the method and has
the measured times, memory and limits.

### Field-split preconditioner

`linear_solver: fieldsplit` solves the linear systems of a monolithic coupled
group (ADR 0018) by flexible GMRES (`ksp_rtol` = `relative_tolerance`)
preconditioned by PETSc's `PCFIELDSPLIT`, one block per physics of the group,
in solve order:

```yaml
studies:
  steady:
    coupling_strategy: monolithic
    steps:
      - type: stationary
        solver:
          linear_solver: fieldsplit
          relative_tolerance: 1e-10
          fieldsplit: {type: multiplicative, blocks: {solid: gamg}}
```

| Key | Default | Meaning |
|---|---|---|
| `fieldsplit.type` | `multiplicative` | `multiplicative` (block Gauss-Seidel), `additive` (block Jacobi) or `schur` (full block factorisation, Schur complement preconditioned with the first block's diagonal, `selfp`; groups of two physics only) |
| `fieldsplit.blocks` | `amg` for every physics | Solver of a physics' block, by label: `amg` (BoomerAMG for a scalar field; GAMG with the rigid-body modes as near-null space for a vector field), `hypre`, `gamg` or `lu` (MUMPS) |

`omphys validate` refuses it, at the line that sets it, in a step solved
`segregated`, in a step without a coupled group, with a block that names no
physics of a coupled group, and with `schur` for a group of more than two
physics; `fieldsplit:` with another `linear_solver` is refused too. A physics
of the step solved on its own uses the `iterative` solver. The manifest's
`engine.coupling[].linear_solver` records, for every monolithic step, the
solver (`type`, and `krylov`, `fieldsplit_type` and each block's
preconditioner in `blocks`), `newton_iterations`, `linear_iterations` and
`linear_iterations_per_newton`; `omphys run` prints the last two for an
iterative or field-split solver.

## Eigenvalue steps

Two step types solve `K φ = λ M φ` with the stiffness of the stationary problem
and the formulation's mass (ADR 0028), instead of marching:

- `eigenfrequency`, for physics whose field has a second time derivative (the
  displacement of `solid_mechanics`, a `pde` with `mass`, the electric field of `cavity_modes`): `λ = ω²`, reported as natural frequencies
  `f = ω / (2π)` in Hz; `around` is a frequency (default 0 Hz).
- `eigenvalue`, for physics with a first time derivative (`heat_transfer`, `bioheat`,
  `species_transport`, a `pde` with `damping`): the
  field decays as `φ e^(−λt)`; `λ` is a decay rate in 1/s, reported with the time
  constant `1/λ`; `around` is a rate (default 0 1/s).

**Damped modes.** With damping, the free motion is `u e^(λt)`, `λ = −ζω₀ ± iω₀√(1 − ζ²)`:

- *Rayleigh damping* (`damping: {rayleigh: …}` of the physics, e.g. a solid) is used in an
  `eigenfrequency` step only if the step has `damped: true` (default `false`: the undamped
  modes, and the run says that the damping is not used):

  ```yaml
  steps:
    - {type: eigenfrequency, modes: 6, damped: true}
  ```

  The modes, their shapes, `frequency`, `eigenvalue` (`ω₀²`) and modal masses stay those
  without damping, a free body included, and each gets `eigenvalue_real` and
  `eigenvalue_imaginary` (`λ`, 1/s), `damped_frequency` (Hz) and `damping_ratio`,
  `ζ = a_M/(2ω₀) + b_K ω₀/2`. With `ζ ≥ 1` the mode has the flag `overdamped` and `λ` is the
  slower of its two rates (the other is `eigenvalue / λ`). A rigid motion is reported with
  `λ = 0`; with `a_M` its speed also decays, at the rate `a_M`. Not taken
  yet: `b_K` with `formulation: mixed`.

  With `prestress: previous`, `b_K` multiplies the stiffness of the *unloaded* body, as in
  transient steps, so with it (`a_M` alone changes nothing of the above) the modes are those of
  a quadratic problem: the outputs and the limits are then those of the next item (no periodic
  constraint, which `omphys validate` says), and the modes have no modal mass.
- *A `pde` with both `mass` and `damping`* always gives its damped modes, with no key:
  `(λ² M + λ C + K) u = 0`, those of smallest `|λ|` or, with `around: f`, those closest to
  `i 2π f`, a conjugate pair counted as one
  (`problem: quadratic` in `engine.eigensolver`). See [`pde`](pde.md) for the outputs and for what
  is not taken (periodic constraints).

A step of the wrong type for a physics is refused by `omphys validate`, naming
the other type. Both find the `modes` eigenvalues closest to `around` (SLEPc,
Krylov–Schur, shift-and-invert, MUMPS LU; only the direct solver). The problem is homogeneous:
loads, sources and the values of fixed conditions are ignored; Robin terms
(convection) stay. The operator of an `eigenfrequency` step must be symmetric. A zero eigenvalue (a rigid-body motion of an unsupported
body, the uniform temperature of an insulated one) is reported as 0 and
flagged (`rigid` for frequencies, `static` for the electrostatic field of `cavity_modes`,
`time_constant: null` for rates).

The modes are written to `<study>_<physics>` (or `<study>_step<n>_<physics>`),
one instant per mode whose *time value is the mode number* (1, 2, …), and listed
in `manifest.json` under `modes` (eigenvalue in SI, frequency or decay rate,
relative residual). `normalization: mass` (the default) scales each mode so that
`φᵀ M φ = 1` (a displacement mode is then in 1/√kg); `max` makes its largest
nodal value 1. The sign makes the largest value positive. Modes of repeated
eigenvalues (symmetric parts) are any basis of their eigenspace; every copy counts as one
of the `modes` asked for.

### Modes of a field carried by a flow

With an `advection` source (or `convection` in a `pde`) the problem of an `eigenvalue` step
is not symmetric (ADR 0051), and nothing else has to be asked: `engine.eigensolver` in the
manifest says `problem: non_symmetric`. The velocity must be constant in time; one that
another physics solved in an earlier step of the study may be used.

- **Complex pairs.** A mode may oscillate while it decays. The pair `λ = s ± iω` is two
  modes in a row, `+ω` and then `−ω`, with the shapes `a` and `b` of
  `φ = a + i b`: the field is `e^(−st) (a cos ωt + b sin ωt)`, and `b` is the mode a quarter
  of a period after `a`. The flag is `oscillating`. A pair is never split, so a run may give
  one mode more than `modes`. `max` makes the largest `|φ|` 1, `mass` makes
  `aᵀ M a + bᵀ M b = 1`.
- **What is reported**, besides the entries of the other modes: `eigenvalue_imaginary` (ω, in
  1/s), `oscillation_frequency` (`|ω|/(2π)`, in Hz) and `eigenvalue_error`, an estimate of
  what rounding and the solver's tolerance may move the eigenvalue (1/s; not the error of the
  mesh). `eigenvalue` and `decay_rate` are the real part `s`.
- **Too much transport.** The error grows as `e^(vL/2D)`, `vL/D` the Péclet number of the
  whole length: about 1e-8 of the rate at 20, 1e-4 at 40, and at 80 the rates are wrong on
  any mesh. A mode whose estimate is above 1e-3 of its size has the flag `sensitive`, and the
  run notes it: do not use it.
- **Cells too large for the velocity.** Above a cell Péclet number (`v h/2D`) of 1 the rates may be far off, with or without
  stabilisation, and modes may oscillate that should not: with P1 elements in 1D, 16 to 25 % at 2. The run notes it; the flag does not see
  it. Refine the mesh until the rates stop changing.

### Buckling steps

A `buckling` step (ADR 0051) gives the linear buckling load factors of a
physics that offers a geometric stiffness (`solid_mechanics`,
`solid_mechanics_plane_stress`, linear elastic): `K φ = −λ K_σ φ`, where `K`
is the stiffness of the stationary problem and `K_σ` the geometric
(initial-stress) stiffness of the stress of the physics' solution in an
earlier step of the study, the *reference load*:

```yaml
studies:
  column:
    steps:
      - type: stationary                 # the reference load
      - type: buckling
        modes: 4                         # default 4
        normalization: max               # max (default) or stiffness (φᵀKφ = 1)
```

The reference loads times `λ` buckle the body; the manifest and the table give
`λ` (`load_factor`, dimensionless), never a load. The `modes` smallest positive
factors are reported in ascending order, then the negative ones found whose
magnitude does not exceed the largest of them, flagged `reversed` (buckling
under the reversed loads; a body in tension has only those). The step needs an
earlier step that solves the physics (`omphys validate` says so otherwise) and
a body supported against rigid motion. SLEPc solves `K_σ φ = μ K φ`,
`μ = −1/λ` (`K` positive definite, factorised once by MUMPS; the largest `|μ|`).

**What a `pressure` does as the surface turns** is a choice of the physics (ADR 0081), here and in modes with
`prestress: previous`:

```yaml
physics:
  solid:
    type: solid_mechanics
    options: {pressure_direction: fixed}
```

- `follows_surface` (the default): it turns with the surface, as the pressure of a fluid.
- `fixed`: it keeps its direction, as a dead load. The factor and the frequencies may be too high for a wall under a
  fluid: a long thin pipe pressed from outside buckles, and its first frequency reaches zero, at `3 E' I / R³`, and
  `fixed` gives `4 E' I / R³`. `omphys validate` and the run warn of it. Versions up to 1.6.2 had only this one.

Without the option (`automatic`) the pressure follows the surface, and the validation and the run say so in a note.

`follows_surface` needs a uniform pressure on a closed surface, or on one whose edges are held or on planes of symmetry.
Otherwise the run stops and says so: put the pressure on the whole surface that is under it, or choose `fixed`. For a
force at the free end of a column use `traction`. In the other steps of `linear_elastic` the two are the same.

A hyperelastic solid (`material_model` other than `linear_elastic`) has no
separate `K_σ`: its buckling step takes `K` as the tangent of the unloaded body
and `K_σ` as the change of the tangent up to the reference load. Refused for
now, with a message: physics without a geometric stiffness (or nonlinear
terms) and a tangent that is not symmetric (a pressure on a surface with a free edge). `formulation: mixed` is
solved, with `linear_elastic` and with `incompressible_neo_hookean`; the latter takes no
`normalization: stiffness` and no body enclosed by its prescribed displacements at
`ν = 0.5`, and leaves out complex factors, with a note.

With a hyperelastic model the factor is exact when it is 1, and an estimate otherwise: raise
the reference load until the factor is close to 1 when the strains are not small. Near
`ν = 0.5` use `incompressible_neo_hookean`: at finite strains the displacement form of
`neo_hookean` gives spurious negative factors. `omphys validate` warns of it from `ν = 0.33`,
where they came first in the measurements of ADR 0051; a finer mesh brings them out at a lower
`ν` (0.30 with 100 cells across), so compare a negative first factor with the mixed form.
`saint_venant_kirchhoff` does the same from `ν = 0.40`; it has no mixed form, so compare two
meshes: a false factor comes nearer to zero on the finer one, the physical one stays.

### Prestressed modes

An `eigenfrequency` step with `prestress: previous` (ADR 0051) gives the natural
frequencies about the solution of an earlier step of the study, the *prestress
state*: `(K + K_σ) φ = ω² M φ` with the geometric stiffness of its stress, or,
for a hyperelastic solid, `K_T(u₀) φ = ω² M φ` with the tangent at that
solution (the Jacobian of Newton's method). Tension raises the frequencies,
compression lowers them; at a buckling load `ω → 0`.

```yaml
studies:
  tuned:
    steps:
      - type: stationary                 # the prestress state
      - type: eigenfrequency
        modes: 6
        prestress: previous              # none (default) or previous
```

The step needs an earlier step that solves the physics (`omphys validate` says
so otherwise). Beyond a buckling load a mode has a negative `ω²`: it is
reported with `frequency: null` and the flag `unstable` (and a note), not as an
error. Without `prestress` (`none`, the default) a hyperelastic solid is
refused in an `eigenfrequency` step, with a message pointing to
`prestress: previous`.

### Eigensolver settings and the eigenvalue table

The eigensolver is set under the step's `solver` (ADR 0051, section 5):

```yaml
      - type: eigenfrequency
        modes: 8
        solver:
          tolerance: 1e-10          # relative tolerance of each pair (SLEPc eps_tol); default 1e-10
          max_iterations: 1000      # iteration limit of the eigensolver; default 1000
          options: {eps_ncv: 40}    # raw SLEPc/PETSc options, without the leading dash
```

`options` is an escape hatch: each name is set under the step's own prefix
(`omphys_<study>[_step<n>]_<physics>_`) before the solve, so it reaches the
eigensolver, its spectral transformation and their linear solver
(`st_pc_factor_mat_solver_type: mumps`, `eps_ncv: 40`); the values may be
words, numbers or `true`/`false`. Only names that start with `eps_`, `pep_` or `st_` are taken, and
none that writes or loads a file, as `eps_view`. The settings used (problem, tolerance,
iteration limit, options, converged pairs) are copied to `manifest.json` under
`engine.eigensolver`, one entry per physics and step, so the run can be
repeated. In an eigenvalue step `max_iterations` is the eigensolver's, not
Newton's.

Every run with eigenvalue steps also writes **`<name>_eigenvalues.csv`** (the
model's `name`), one row per mode of every eigenvalue step, with the columns
`study, step, physics, field, kind, mode, eigenvalue, eigenvalue_unit,
frequency_Hz, decay_rate_1_s, time_constant_s, load_factor, residual, flag`
and those of the modal mass, below; a run with modes of a field carried by a flow has
`eigenvalue_imaginary_1_s, oscillation_frequency_Hz, eigenvalue_error_1_s` at the end (values in SI; empty cells where a column does not apply; `flag` is `rigid`
for a zero natural frequency, `reversed` for a negative load factor, `oscillating` or
`sensitive` as above). Each mode
in the manifest also has `flag`, and a buckling mode `load_factor`.

A physics may report more of its modes (ADR 0051): `cavity_modes` gives `cells_per_wavelength` and, with losses, `quality_factor`, `wall_quality_factor` and `dielectric_quality_factor`. In the manifest each is a key of
the mode, with `<name>_unit` if it has a unit, and `quantities` lists their names; in the table they are the last columns. A mode
that does not have one has no key, and an empty cell.

### Participation factors and effective modal mass

Every mode of an `eigenfrequency` step of a displacement (`solid_mechanics`,
`solid_mechanics_plane_stress`), prestressed or not, also has its participation
factors and effective masses (ADR 0051), in the manifest's `modes` entries and
in the last columns of the table:

| Name | Unit | Meaning |
| --- | --- | --- |
| `participation_factor_<d>` | `participation_unit`: `kg^0.5` or `(kg/m)^0.5` | `Γ_d = φᵀ M r_d`, with `φᵀ M φ = 1` and `r_d` the unit rigid translation along `d` |
| `effective_mass_<d>` | `mass_unit`: `kg`, or `kg/m` of depth on plane 2D models | `Γ_d²` |
| `free_mass_<d>` | `mass_unit` | `r_dᵀ M r_d`, the mass the supports leave free to move along `d` |
| `total_mass` | `mass_unit` | the mass of the physics' regions |

`<d>` is `x`, `y`, `z` as the model has them; a `2d_axisymmetric` model has only `z`
(a uniform radial displacement is not a rigid motion) and its masses are those of
the full revolution. The columns are empty for `eigenvalue` and `buckling` steps.

- Over **all** the modes of the mesh the effective masses along `d` sum to
  `free_mass_<d>`, not to `total_mass`: the difference is the mass that the finite
  element mass matrix assigns to the constrained degrees of freedom, and it vanishes
  as the mesh is refined. The share `effective_mass_<d> / total_mass`, added over the
  modes computed, tells how much of the body they represent; `omphys report` gives
  that cumulative share.
- The values do not depend on `normalization`. The sign of a participation factor
  follows the sign of the mode as written, which is arbitrary.
- Modes of **repeated** (or nearly equal) frequencies are any basis of their
  eigenspace, so only the *sum* of their effective masses has a meaning.
- The summary of `omphys run` gives each mode's share `effective_mass_<d> / total_mass`
  and their sum, one line per direction; a sweep's table has the masses as
  `mode.<physics>.<n>.effective_mass_<d>`.
- With a periodic constraint that is a plain translation the masses are those of the
  cell modelled. With a rotation or `antiperiodic: true` the columns are empty, and a note says
  so: a rigid translation does not satisfy such a constraint, and what the whole body
  answers to it does not follow from its sector. The masses are then **not available**,
  which is not zero: each mode in the manifest has the reason in `modal_mass_note`, the
  run summary and the report say so, and a sweep says so in the `notes` of `sweep.json`.
- An unsupported body has all its mass in the rigid modes (add them up) and none
  in the elastic ones.

The pure eigenproblem of an operator, `−∇·(c∇u) = λu`, is an `eigenvalue`
step of a [`pde`](pde.md) with `damping: 1 s/m^2` (and the source unit
`1/m^2` of a dimensionless field): its decay rate in 1/s is numerically `λ`.

Rules for now: each physics of the step is solved on its own (no coupled groups
and no physics reading the field of another physics of the same step; fields of
earlier steps are read at their result), linear (nonlinear terms, radiation and
tabulated heat capacities are refused), without contact interfaces. Material
properties are those transient steps need (`density`, `heat_capacity`). A mode
is not a state: the next step starts from the step before the eigenvalue step.
Probes are not sampled in eigenvalue steps. On `2d_axisymmetric` models the modes
are axisymmetric; vector fields on plane 2D models have in-plane modes only.

## Probes

`probes` names points and lines where every field solved in every study step
is sampled, at each instant written to the XDMF file. A probe is either

- `point: [x, y, z]`, or
- `line: {from: [...], to: [...], points: N}`, `N` equally spaced points (2 to 1 000 000),
  both ends included.

Coordinates are lengths with a unit (a bare number is refused), one per
coordinate of the space: `[x]` in 1d, `[x, y]` in 2d, `[r, z]` in
`2d_axisymmetric` (with `r >= 0`) and `[x, y, z]` in 3d. Names follow the
rules of other names and are unique. A point outside the box around a
primitive or shapes is reported by `omphys validate`; any other point outside the mesh, when the
run starts, before solving; a point
outside the regions of a physics on part of them is left empty for that
physics. The
values go to `<study>_<physics>_probes.csv` and `manifest.json`; see
[Sample fields with probes](../how-to/sample-fields-with-probes.md).

## Views

`views` keeps, by name, what to look at in the results (ADR 0076). The interface writes them
(*Save view...*) and draws them again after each run; the engine checks their shape and
does not use them. They change no result, and a sweep does not compute its points again because of them.

```yaml
views:
  Hot corner:                     # any text
    type: picture                 # picture | line | probes | table
    field: temperature
    physics: heat                 # optional, as study and step: the first that has the field
    time: 60 s                    # default: the last instant; mode: 2 in an eigenvalue step
    cut: {type: slice, normal: y, position: 0.3}
  Through the wall: {type: line, field: temperature, along: x}
  Sensors: {type: probes, field: temperature}
  Flows: {type: table, table: boundary_quantities}
```

| Type | Keys |
| --- | --- |
| all but `table` | `field`; optional `physics`, `study`, `step` (from 1), `component` (`x`, `y`, `z`; default: the magnitude), and `time` or `mode` |
| `picture` | `cut` (`type: clip` or `slice`, `normal`, `position` from 0 to 1 along it), `deformed` (the scale of the displacement), `arrows`, `streamlines`, `equal_values` (how many, 1 to 50), `same_colours` (one range of colours for all the instants), `pictures_per_second` (how fast they play at most, 1 to 30; default 10), `camera` (`position`, `target`, `up`, from the centre of the geometry, in lengths of its diagonal) |
| `line` | `along: x` (through the middle), or `from` and `to`; `points` (201), `as_table`, `same_colours` (one range of values for all the instants), `pictures_per_second` |
| `probes` | `probe`, a line probe; without it, the point probes over time; `as_table` |
| `table` | `table`: `boundary_quantities`, `region_quantities`, `modes`, `modal_masses` or `probes` |

A name that the results do not have is not an error of the model: the interface says it when the view is
opened. Omphys 1.5.0 and older refuse a file with `views`; take the block out for them. 1.6 refuses
`pictures_per_second`.

## Output

In `manifest.json`, each entry of `fields` is one field of one study step: `study`, `step`
(from 1), `physics`, `name`, `unit`, its range `min` and `max` (at `time`, the last instant, in a
transient step) and `files`, those to open to see it (`.xdmf`, `.bp`, `.pvd`; empty with
`formats: []`). There are several with several formats, and with XDMF for a field that jumps on a
contact interface, one for each side. The mode shapes of an eigenvalue step are under `modes`,
with their `study`, `step` and `file`. Manifests of Omphys 1.0.1 and earlier have no `study`,
`step` and `files` in `fields`; there, the entries of a field follow the order of the steps.
The velocity and the acceleration of a step with inertia have no entry: their files are the
displacement's with `_velocity` and `_acceleration` added to the name.

`model.space` is the space of the geometry, as the model writes it: `1d`, `2d`, `2d_axisymmetric` or
`3d`. Runs of Omphys 1.6 and before do not have it.

With `vtk` among the formats, `names` says where the named parts are: the numbers of the `regions`, the `boundaries` and, if
there are any, the `interfaces`, and the `file` with their mesh nodes, `<model>_names.npz` (read it with `numpy.load`).
`points` has the coordinates in m (n x 3). `boundary_nodes` and `boundary_tags` are pairs: a row of `points` and the number of
a boundary or interface that has it; `region_nodes` and `region_tags` are the same for the regions, and are empty with a
single region. A node where two parts meet is in two pairs. The mesh is that of the results, refined if `mesh.adaptive`
refined it. Runs of Omphys 1.6 and before do not have it.

`output.formats` chooses the file formats every solved field is written in,
at the same instants (each transient output and the end; the instant of a
stationary step):

```yaml
output:
  formats: [xdmf, vtk]            # or a single one: formats: vtk; none: formats: []
  acceleration: true              # optional: also the acceleration of dynamic fields
  region_aggregates: [temperature, electric_field_norm]   # optional, or: all
  boundary_series: true           # optional: flows and forces at every output instant
```

| Format | Files, per study step and physics | Read by |
|---|---|---|
| `xdmf` (default) | `<stem>.xdmf` + `<stem>.h5` | ParaView, most viewers |
| `vtk` | `<stem>.pvd`, listing per instant `k` a `<stem>{k:06d}.pvtu` with one piece `<stem>_p<rank>_{k:06d}.vtu` per MPI process | ParaView, FreeCAD FEM (ADR 0021) |

`<stem>` is `<study>_<physics>` (`<study>_step<n>_<physics>` in a study with
more than one step). Both formats hold the field at the degree of the mesh
geometry (P1 on a linear mesh), named as the field (`temperature`), with times
in s; a field of a higher degree also gets its lossless `.bp` folder when
`xdmf` is among the formats (see [Discretization](#discretization-element-degree)). The VTK
files are ASCII and grow with each instant: they suit FreeCAD and modest
models; XDMF is more compact. Without `output`, a model writes XDMF alone;
every file written is listed under `files` in `manifest.json`. A repeated
format or an unknown name is reported at `output.formats`.

`formats: []` writes no field files at all (no XDMF, VTX or VTK), for long runs
whose fields would fill the disk and whose results are read from samples: probes
(`<stem>_probes.csv`), region series (`<stem>_regions.csv`), boundary series
(`<stem>_boundaries.csv`), region integrals,
region aggregates, events and the rest of `manifest.json` are written as usual,
at the same instants. An eigenvalue step then records no `file` for its modes.

A physics may also write *derived fields*, computed from its solution after the
solve, each to `<stem>_<name>` in the same formats, with its range in the run
report and `manifest.json`: solid mechanics writes `von_mises_stress` (Pa) next
to the displacement, and a hyperelastic solid also the Cauchy stress components
`cauchy_stress_<ij>` (Pa); electric currents write `current_density` (A/m², the
vector −σ∇V), `electric_field` (V/m, −∇V) and `electric_field_norm` (V/m, |∇V|).
The von Mises stress is computed from the components of the stress where it is read (at a node, a
probe, the points of a mean), so it is never negative ([theory](../theory/solid-mechanics.md#von-mises-stress)).
In a transient step they are written once, at the end. Derived fields are also
sampled on the probes, to `<stem>_<name>_probes.csv` and `manifest.json`. A
discontinuous derived field (the current density) keeps its jumps: XDMF holds it
as cell values (and, above degree 0, also in the lossless `.bp` folder), VTK as a
discontinuous field, each cell with its own nodal values.

None of the formats takes a field of edge or face elements (Nédélec, Raviart-Thomas), of
which only the tangential or the normal component is continuous. Such a field is written as
a discontinuous one of its own degree, so its jumps between materials stay:

| File | What it holds of such a field, on a mesh of straight cells |
|---|---|
| `.xdmf` | its value at the middle of each cell |
| `.bp` (VTX, with `xdmf`) | the whole field, exactly |
| `.pvd` (VTK) | its values at the vertices of each cell: exact for degree 1; a higher degree loses what it adds between them |

On [curved cells](#curved-cells) the field is not a polynomial and is interpolated in each
cell, with a note in the run. Probes and integrals read the field itself in every case.

`output.region_aggregates` (ADR 0040) lists scalar fields, solved or derived, or
`all` for every one: for each, the run records in `manifest.json`
(`region_quantities`) and prints `<field>_min`, `<field>_max` and `<field>_mean`
over each region of its physics and over all of them (`region: null`), at the end
of each study step. The extremes are over the field's nodes in the region (exact
for P1 and DG0); the mean is ∫f dx / ∫dx, weighted by 2πr on axisymmetric models.
A vector field is skipped (ask for its norm, e.g. `electric_field_norm`).
The aggregates of a solved field are evaluated at every instant it is written
(the output instants of a transient step, the end of a stationary one) and go,
every instant, to `<stem>_regions.csv`; the manifest keeps the last (ADR 0041).
Derived fields are evaluated once, at the end.

`output.region_integrals` (ADR 0041) integrates expressions over regions at the
same instants:

```yaml
output:
  region_integrals:
    dissipated: {expression: "sigma_value*norm(grad(electric_potential))^2"}
    mean_rise: {expression: "temperature - 300[K]", operation: mean, regions: [chamber]}
    hot_and_strong:
      expression: "if(norm(grad(electric_potential)) > 1[kV/cm], temperature, 0[K])"
      physics: heat
```

- `expression` reads coordinates, `t`, the field of every physics and its
  gradient (`grad`, `diff`, `norm`); it must be a scalar. Of a vector field take a component
  or the size, `displacement_x` or `norm(displacement)`, not `displacement`: the mean of
  `velocity_x` over a channel times its section is the flow rate, and `diff(velocity_x, y)` the
  shear rate of a flow along x.
- `operation: integral` (default) gives ∫f dx in the unit of f times m³ (3D and
  axisymmetric, weighted by 2πr), m² (plane 2D, per metre of depth) or m (1D);
  `mean` gives ∫f dx / ∫dx in the unit of f; `max` and `min` give the largest and
  the smallest value of f, in the unit of f, at the interpolation points of a
  discontinuous Lagrange element of degree `points_degree` in every cell of the
  region (default: the degree of the physics' field; 0 is the centroid, 1 the
  vertices, 2 the vertices and the edge midpoints). Only the cells of the region
  count, so a gradient that jumps at an interface is taken on the region's side:
  `{expression: "norm(grad(electric_potential))*0.2[um]", operation: max, regions: wall}`
  is the largest |∇V|·d in the wall, its inner face included.
- `regions` (default: those of the physics) are reported one by one and in total
  (`region: null`).
- `physics` is the physics at whose output instants it is evaluated, with the
  fields it sees (its own, those solved before it in the step or study, and those
  solved with it); it may be left out when the expression reads the fields of one
  physics only. Not evaluated yet for a field broken on contact interfaces (the run
  notes it).

`<stem>_regions.csv` has one row per instant, quantity and region:
`time [s],quantity,region,unit,value` (an empty region is the total; values in
SI). The values of the last instant go to `manifest.json` under
`region_quantities`, with the physics, unit and time.

`output.boundary_series: true` gives the boundary quantities of transient steps
(flows, reaction forces, interface quantities; otherwise only their value at the
end of the step is kept) at every output instant, in `<stem>_boundaries.csv` and
under `boundary_series` in `manifest.json`. One row per instant, quantity and
boundary: `time [s],output [s],interval [s],quantity,boundary,from,to,unit,value`,
values in SI, `from` and `to` only on an interface.

- `output` is the output instant, that of the fields. A flow belongs to a time
  step, not to an instant: `interval` is the length Δt of the step that ends at
  `output`, and `time` the instant the value approximates. With `backward_euler`
  that is `output`; with `crank_nicolson` it is **the middle of the step**, and
  the value is the mean flow over it. Plot the values against `time`.
- Value × `interval` is what crossed the boundary in that step, in the balance of
  the time scheme. With `output_every: 1` and `backward_euler`, their sum over the
  rows is what crossed it in the whole step of the study. The first two steps of
  `crank_nicolson` and every adaptive step are solved as two halves, and the row
  is the second half: integrate the series over `time` there.
- With inertia (a solid with `dynamics: dynamic`, a `pde` with `mass`) the reaction forces and
  flows include the inertia and the damping: they are what the step balanced, at `time` =
  `output` − α_f Δt with α_f = ρ∞ / (1 + ρ∞) (the middle of the step for `spectral_radius: 1`,
  0.44 Δt before its end for the default 0.8). At that instant they add up to the rate of
  momentum minus the body forces, to round-off. `interval` is empty.
- `interval` is empty, and `time` equals `output`, for a quasi-static physics, steps of `bdf2`,
  and quantities integrated from the solution (net radiation,
  electrostatic forces).
- The start of the step has no row, since no time step ends there; only a
  quasi-static physics, solved at that instant too, has one.
- An event at the instant changes the flow only from the next step on. A state
  variable with `coupling: explicit` (the default) enters the step as a prediction,
  corrected once the step is solved. The value at the end of the step in
  `boundary_quantities` is evaluated after both. With an event at the end of the
  step, or coefficients that read such a state variable whose rate depends on the
  solved fields, it therefore differs from the last row, and **the row is the flow
  that balances the step**; otherwise the two are identical.
- It costs one evaluation per output instant: measured on a 3D heat model with 747
  to 72 000 cells, about 0.7 of a linear time step and 2 % to 6 % of a nonlinear
  one. Hence off by default; `output_every` spaces the instants out.

A physics may also report small *matrices* computed with its forms, each to
`<stem>_<name>.csv` (first column `row`, the row label; then one column per
label, `<label> [<unit>]`, values in SI) and to `manifest.json` under
`engine.matrices` (study, step, physics, `name`, `unit`, `rows`, `columns`,
`values`, the physics' own extra keys and `file`). Electrostatics writes the
Maxwell capacitance matrix of the terminals named on its conditions
(`terminal: <name>`, ADR 0049; see
[Electrostatics](../theory/electrostatics.md#capacitance-matrix)) to
`<stem>_capacitance_matrix.csv`, in F (F/m on plane 2D models, F/m² in 1D).

## State variables (ODEs per point)

`state_variables` (ADR 0042) declares fields that obey an ordinary differential
equation at every point, `dy/dt = rate`, integrated after every accepted step of
the transient steps of a physics (the *carrier*):

```yaml
parameters: {a: 1e9 1/(m^2*s), Vep: 0.17 V, d: 5 nm, N_eq: 1.5e9 1/m^2, q: 2.46}
state_variables:
  pores:
    physics: potential          # the carrier: its mesh, its steps, the fields it sees
    regions: [membrane]         # default: the carrier's regions; zero elsewhere
    unit: 1/m^2                 # "1" or "" if dimensionless
    initial: 1.5e9 1/m^2        # or {expression: ...} in the coordinates
    rate: "a*exp((norm(grad(V))*d/Vep)^2)*(1 - pores/N_eq*exp(-q*(norm(grad(V))*d/Vep)^2))"
    scheme: exponential         # exponential | explicit | implicit; see below
    degree: 2                   # discontinuous elements of the values; default: the carrier's
    coupling: explicit          # explicit (default) | implicit; see below
    coupling_tolerance: 1e-8    # implicit on a quasi-static carrier: where a step stops
```

- `rate` is an expression in the unit of the variable per second. It may read
  the variable itself, the fields the carrier sees (its own and the other
  physics') and their gradients (`norm(grad(V))`), the other state variables,
  the coordinates and `t`; parameters by their names.
- Every other expression of the model (conditions, sources, `pde` coefficients,
  `output.region_integrals`, other rates) reads the variable by its name, as a
  field of the carrier: a physics that reads it is solved after the carrier or
  with it. In the carrier's own forms (and those of a physics marched with it)
  it is the explicit predictor over the step (ADR 0042), or with
  `coupling: implicit` the value solved with the field (below); later steps read
  the values at the end of the step. Its gradient is not available.
- `coupling` (ADR 0042, addendum of 12/12/2026 and decision of 23/12/2026): how the carrier's forms see
  the variable within a step.
  - `explicit` (default): a predictor built at the start of the step (exponential
    or forward Euler). One solve per step; the field lags the state by a step,
    which is harmless when the state changes little over a step and costly when
    the field and the state drive each other fast (a relaxation `k·Δt` above 1,
    pores opening within a pulse's rise).
  - `implicit`: the field and the variable are solved together at the end of the step, with
    no lag. How depends on the carrier:
    - **with a time derivative** (decision of 23/12/2026 in ADR 0042): the variable takes the
      `scheme` of the *step* and is solved at every point inside the field's Newton's
      method, for any rate. An exchange with the field is conserved however stiff (see
      below). One solve of the field per step, by Newton's method also when the physics is
      linear. The variable's own `scheme` and `coupling_tolerance` are not used (a `scheme`
      that is given is noted in `engine.notes`): backward Euler is order 1 also for the
      variable; Crank-Nicolson is order 2, and oscillates, conserving, where the rate
      constant times the step is much larger than 1.
    - **quasi-static** (no time derivative): the step is solved again until the variable
      agrees with the field: the field is solved with the line from `yⁿ` to an estimate of
      `yⁿ⁺¹`, the ODE is integrated with that solution by the variable's `scheme`, and the
      field is solved again, relaxed by Aitken's factor, until the end value changes by less
      than `coupling_tolerance` (relative to the variable's largest value; default 1e-8).
      Order 2. Costs 2 to 8 solves of the field per step, recorded in `manifest.json` under
      `engine.notes` (`implicit coupling of the state variables ...: N steps, M solves`); if
      a step does not settle in 50 solves the run stops.

    Both apply in every transient step of the carrier, adaptive steps and coupled groups
    included (an adaptive step that fails is retried smaller).

  :::{warning}
  **With `coupling: explicit` an exchange between a field that stores and a variable is not
  conserved.** When the field's equation gives what the variable takes
  (`source: "kb*y - kf*u"`, `rate: "kf*u - kb*y"`), the field counts the rate by the step's
  scheme and the variable by its own. With backward Euler the difference grows with
  `kb·Δt`: small when it is well below 1, and above it the field stops changing at all (a
  flow of zero where there is one). The run measures the difference and notes
  `WARNING: state variable ... the exchange was not conserved` when it passes 5 % of the
  variable's largest value. Use `coupling: implicit`, on the physics that has the time
  derivative.

  With `coupling: implicit` the exchange is conserved to the solver's tolerance when it is
  written in the sources of `heat_transfer` and `species_transport` or in `source` and
  `absorption` of a `pde`: these terms are integrated at the nodes that keep the variable
  (ADR 0061, item 6). That needs a variable with the field's `degree` or more, defined in all the
  regions of the source that reads it, and an exchange written whole: a part of the rate that
  depends on space or time alone goes in the same source as the rest. It does not hold for degree 2 on tetrahedra nor for a
  `weak` contribution. There the equation reads the variable between its nodes, and what the
  field gives and the variable keeps differ by the interpolation's error in every step, which
  adds up over a long run, also at a steady state, and falls with the mesh and not with the
  step. The run measures it and notes the same warning above 1 % of the variable. For a species
  held in traps or sorption sites the source `immobile_exchange` writes the rate once.
  In version 1.1.0 every exchange with a rate not linear in the field had this error.
  Until version 1.0.1 `implicit` did not conserve an exchange: results of such models change
  (table in ADR 0042).
  :::

  With a degree of 2 or more, a steep variable that is positive at its nodes may be negative between
  them, and an expression such as `exp(-y)` is then wrong. The run notes it as
  `WARNING: state variable ... negative between them`; give the variable `degree: 1` or `0`, or refine
  the mesh ([how-to](../how-to/add-an-ode-at-every-point.md)).
- `scheme`: `exponential` for a rate affine in the variable (`a - b*y`, with `a`
  and `b` free of it; checked on the expression): exact for constant
  coefficients, second order otherwise and stable however stiff; `explicit`
  (Heun, second order) and `implicit` (trapezoid, solved by Newton's method at
  every point, second order) for any rate. Default: `exponential` when the rate
  allows it, `implicit` otherwise.
- `maximum` (ADR 0068), in place of `rate`: the variable keeps the highest value an
  expression has had at every point, in the unit of the variable:

  ```yaml
  state_variables:
    peak_field:
      physics: potential
      unit: V/m
      maximum: "norm(grad(electric_potential))"
  ```

  It reads what a rate may, except state variables. `initial` is 0 by default (in the SI
  unit: 0 K for a temperature); give a lower one for an expression that may stay negative.
  `scheme`, `coupling` and `coupling_tolerance` do not apply and are refused. The variable is
  raised at the start of the transient step and after every accepted time step, so **a peak
  between two computed instants is missed**: choose the steps, or the span's instants, to
  fall on it. In a transient step every equation reads `max(y, expression)` of the field
  being solved, so a conductivity that depends on the highest field has no lag.
- Stationary steps keep the values; a later step starts from the values the
  previous one left. Not available with inertia or on a field broken on contact
  interfaces.
- Output: `<stem>_<name>` at the output instants, its range among the field
  summaries, the probes (`<stem>_<name>_probes.csv`) and, when
  `output.region_aggregates` lists it, its minimum, maximum and mean per region at
  every output instant (`<stem>_<name>_regions.csv`).

A worked example: [Add an ODE at every point](../how-to/add-an-ode-at-every-point.md).

A source may bring a state variable of its own (`immobile_exchange` of `species_transport`,
ADR 0061). It is written, probed and read by name like those of this block, and a stationary
step gives it its steady value instead of keeping the old one.

## Material properties as expressions

A material property may be given as an `expression` (ADR 0045) instead of a
`value` or a `table`, region by region as any property (through the material of
each region):

```yaml
parameters: {sigma0: 1e-7 S/m, c: 2e-18 S*m, d: 5 nm, Vep: 0.258 V}
# N: the pore density (1/m^2), a state variable (ADR 0042) declared under state_variables
materials:
  membrane:
    regions: membrane
    properties:
      electrical_conductivity:
        expression: "sigma0 + N*c*exp(-(norm(grad(electric_potential))*d/Vep)^2)"
```

- The expression may read the coordinates, `t`, the parameters (by name), the
  global variables (ADR 0043), the state variables (ADR 0042), the fields of
  every physics and the gradients of the solved fields (`grad`, `dot`, `inner`,
  `norm`), the physics' own field included. Its result must have the dimension
  the physics expects of the property (`omphys validate` checks it, like the
  dimension of every other expression); its values are not checked against the
  property's bounds.
- **Where it goes.** A property that reads the physics' own field or its
  gradient makes the problem nonlinear: the formulation puts the term in
  Newton's residual and UFL derives the exact Jacobian (as for a table in the
  field, ADR 0024), with the line search and the pseudo-transient fallback. One
  that reads `t`, a state variable (its explicit predictor over the step) or a
  global variable goes to the residual too, because the backend assembles the
  bilinear form once; a term linear in the field converges in one Newton
  iteration. One that reads only the coordinates, parameters or another
  physics' field stays in the bilinear form.
- **Where it is evaluated.** In the regions of its material only: `1 / temperature` is allowed
  where the temperature is solved, even if other regions of the physics do not have it.
- `norm(v)` has the subgradient 0 where `v = 0`, so Newton can start from a
  uniform field; near `v = 0` its derivative is large, and a model that needs a
  smooth one writes `sqrt(dot(v, v) + e^2)`.
- **Which properties.** `electrical_conductivity` (`electric_currents`),
  `relative_permittivity` (`electrostatics`, ADR 0049),
  `thermal_conductivity` (`heat_transfer`) and `diffusivity` (species) take any
  expression. Every other property of every physics takes an expression of the
  coordinates and parameters only (it may then vary in space in any form);
  one that reads a field, a variable or `t` is refused with a message, until
  its formulation places it in the residual. Not with the enthalpy form of a
  tabulated `density`/`heat_capacity` (ADR 0024), nor as the reference
  conductivity of streamline stabilisation when it reads the temperature, `t`
  or a variable.

### A law by name: `model`

A module may publish laws for a property (ADR 0068). The property names the law and gives its
values, and it becomes an expression as above before anything is checked:

```yaml
electrical_conductivity:
  model: electroporation_sigmoid     # from omphys-bio
  initial: 0.1 S/m                   # intact tissue
  permeabilized: 0.4 S/m             # all of it electroporated
  center: 600 V/cm                   # field at half of the rise
  width: 30 V/cm                     # of the transition
  field: peak_field                  # default: norm(grad(electric_potential))
```

(The numbers only show the form; they are of no tissue.) Both laws of `omphys-bio` give
`electrical_conductivity` as `initial + (permeabilized - initial)*s`:

| `model` | `s` | Its own values |
| --- | --- | --- |
| `electroporation_sigmoid` | `1/(1 + exp(-(field - center)/width))` | `center`, `width` |
| `electroporation_linear` | 0 below `reversible`, 1 above `irreversible`, linear between | `reversible`, `irreversible` |

- `field` is an expression; for tissue that stays permeabilized, give the name of a state
  variable with `maximum` ([state variables](#state-variables-odes-per-point)).
- `temperature_coefficient` and `reference_temperature`, given together, multiply the
  conductivity by `1 + temperature_coefficient*(temperature - reference_temperature)`;
  `temperature` (default: the field of that name) may be another expression.
- The literature often writes the sigmoid as `1/(1 + D*exp(-(E - A)/B))`: the same curve with
  `center = A + B*ln(D)` and `width = B`.
- A guide with a whole model: [Model the electroporation of a tissue](../how-to/model-electroporation.md).
- `manifest.json` records the law, the values given and the expression under
  `property_models`. A material library file takes no `model` yet.

## Anisotropic material properties

Where the physics allows it, a property may be a symmetric tensor (ADR 0048,
RF-08): `thermal_conductivity` (`heat_transfer`, `bioheat`),
`electrical_conductivity` (`electric_currents`, `joule_heating`),
`relative_permittivity` (`electric_currents` electroquasistatic, `electrostatics`)
and `diffusivity` (species). Any other property refuses a tensor, naming the
material, the property and the physics. Two forms, beside `value`, `table` and
`expression`:

```yaml
materials:
  crystal:                       # full tensor, in the model's axes (constants)
    regions: sample
    properties:
      thermal_conductivity:
        tensor:
          - ["12 W/(m*K)", "3 W/(m*K)", "0 W/(m*K)"]
          - ["3 W/(m*K)", "8 W/(m*K)", "0 W/(m*K)"]
          - ["0 W/(m*K)", "0 W/(m*K)", "5 W/(m*K)"]

  ply_45:                        # principal values along local axes, then placed
    regions: ply_2
    orientation: {angle: 45 deg} # 2D: axis 1 from x (or r) towards y (or z)
    properties:
      thermal_conductivity: {principal: ["5 W/(m*K)", "0.5 W/(m*K)"]}

  muscle:                        # 3D, axes that vary in space
    regions: muscle
    orientation:
      axes: {e1: ["cos(atan2(y, x))", "sin(atan2(y, x))", 0], e2: [0, 0, 1]}
    properties:
      electrical_conductivity:
        principal:
          - {table: {temperature: ["300 K", "320 K"], value: ["0.50 S/m", "0.55 S/m"]}}
          - "0.08 S/m"
          - "0.08 S/m"
```

- **`tensor`**: a square matrix of quantities, 2 x 2 in plane 2D, 3 x 3 in 3D;
  symmetric within `1e-12 max|K|` (else refused naming the entry); its
  eigenvalues meet the scalar bounds (positive definite where the scalar must be
  `> 0`, semi-definite where it may be 0). Constants only.
- **`principal`**: 2 (2D) or 3 (3D) values along the local axes 1, 2(, 3), each a
  quantity or `{value | table | expression}`, checked as a scalar would be; a
  value that reads the own field goes to Newton's residual, as for a scalar.
- **`orientation`**, on the material entry (all its `principal` properties) or
  on one property (which then overrides the entry's): `{angle: ...}` in 2D and
  axisymmetric models; `{axes: {e1: [...], e2: [...]}}` (recommended; normalised,
  `e3 = e1 x e2`; constant axes must be orthogonal within 1e-8 rad) or
  `{angles: [alpha, beta, gamma]}` (intrinsic rotations about z, then the new y,
  then the new x: Z-Y'-X'') in 3D. Angles in any pint unit (a bare number is in
  rad; one above 2π, or a whole number other than zero, gets a warning: write `45 deg`). Components and angles may be expressions of the coordinates and
  parameters only (no field, variable or `t`); varying axes are normalised by the
  solver and keeping them orthogonal is the model's responsibility (a run note
  says so). Without `orientation` the local axes are the model's axes.
- **1D** models refuse a tensor. **Axisymmetric** models take a 2 x 2 tensor in
  (r, z), or 3 x 3 in (r, z, theta) with `K_r_theta = K_z_theta = 0` (helical
  anisotropy is refused; `K_theta_theta` does not enter the solution), or 2 or 3
  principal values with an `angle` from r towards z.
- A **library** file may give `principal` values (in the material's own axes),
  never `tensor` nor `orientation`: the model places the material, so two plies
  of one library material are two `materials:` entries with different
  `orientation`.
- **Physics.** The weak forms use `K grad(u)`; a prescribed normal flux is
  `-n . K grad(u)` and an insulated face is `n . K grad(u) = 0`, which with
  off-diagonal terms is not `du/dn = 0`. Derived fields use the tensor
  (`current_density = -sigma grad V`, `electric_displacement`, the energy
  density `E . D / 2`); Joule heating is `E . sigma E`; SUPG uses the value along
  the velocity, `u . K u / |u|^2`. Consistent boundary flows are unchanged; a
  fixed face along which the field varies carries the cross flow, so where two
  fixed faces meet, the split of the corner's reaction between them shows (see
  "Shared edges and corners" in [Run a model](../how-to/run-a-model.md)).
- The run manifest lists, under `anisotropic_materials`, each tensor property by
  material entry with its regions, as given (matrix, or principal values and
  orientation) and, for constant principal values, the global matrix in SI
  (`matrix_si`).

A worked example: [Model an anisotropic material](../how-to/model-an-anisotropic-material.md);
theory: [Anisotropic material properties](../theory/anisotropy.md).

## Global variables and events

`global_variables` (ADR 0043) declares scalars of the whole model, each with a
`unit` (default `"1"`) and an `initial` value; every expression (coefficients,
rates of the state variables, region integrals, events) reads them by name.
`events` set them at given instants of a physics' transient steps:

```yaml
global_variables:
  peak: {unit: V, initial: 0 V}
events:
  sample:
    physics: electric          # its transient steps land on the instants
    at: {start: 1 us, period: 10 us, end: 1 ms}   # or: at: {times: [1 us, 5 us]}
    set: peak
    value: "V"                 # fields, gradients, state variables, globals, t
    probe: centre              # a point probe ...
    # region: membrane         # ... or a region, with aggregate: max | min | mean
```

The stepper ends a step at every event instant (fixed steps split there, the
adaptive controller lands there); the output instants do not change. At an
instant, after the step is accepted and the state variables advanced, each event
due evaluates `value` with the solution there and sets its variable; forms and
rates read the new value from the next step on. Several events at one instant run
in model order. The changes go to the run manifest under `engine.events`,
with the other engine records. Events are not
yet available for physics solved together with others, with inertia, or with a field broken
on contact interfaces.
A worked example: [Set a value at given instants](../how-to/set-a-value-with-events.md).

## Discretization (element degree)

Each physics chooses the polynomial degree of its finite elements (ADR 0017):

```yaml
physics:
  heat:
    type: heat_transfer
    discretization:
      degree: 2                   # 1 (P1, the default) | 2 (P2) | 3 (P3) for heat
```

- The elements are continuous Lagrange elements, except for `electromagnetic_waves` and `cavity_modes` (below);
  `degree: 1` is P1 (linear in
  each cell), `2` is P2 (quadratic), `3` is P3 (cubic). Without
  `discretization` a physics uses P1, or the lowest degree it offers where it
  does not offer 1: `laminar_flow` uses degree 2 for the velocity.
- `electromagnetic_waves` and `cavity_modes` use Nédélec elements of the first kind, of degree 2 (its default) or 1.
- `manifest.json` records, under `engine.elements`, the elements that each physics was solved with, read
  from its spaces: `family`, `degree` and the `fields` they hold. A flow has two entries (velocity and
  pressure), and so has a solid with `formulation: mixed`: the elements of its pressure have
  `auxiliary: true` and no field.
- Each physics lists the degrees it offers; `omphys validate` reports any other
  at `physics.<label>.discretization.degree`, with the degrees available.
  Heat transfer offers 1, 2 and 3.
- Besides `degree`, a physics may take blocks of numerical settings of its own
  methods here, such as `surface_to_surface` in heat transfer (see
  [Surface-to-surface radiation](#surface-to-surface-radiation)); any other key
  is reported with the ones available.
- `quadrature_degree` (optional, a whole number of at least 1) fixes the degree of
  the quadrature of every integral of the physics. Without it the degree is
  estimated from each integrand: exact for polynomial ones, but every nested
  non-polynomial function (`exp`, a power of a gradient) raises the estimate, and
  a conductivity written as an expression of `norm(grad(...))` with several
  exponentials can reach a thousand quadrature points per cell. Fixing it (for
  instance `2 * degree`, or one more on axisymmetric models, whose weight `r`
  adds one) bounds that cost; check the result against a higher value.
  The estimate counts a quotient by the unknown, such as `c / (K + c)`, as a
  polynomial. In the cases measured, with `K` down to a fiftieth of the largest `c`, this
  changed the solution by at most 17 % of its discretisation error; for a smaller `K`,
  compare with a `quadrature_degree` of 12 or more.
  `manifest.json` records it next to the degree.
- On the same mesh, a higher degree is more accurate for smooth solutions and
  costs more unknowns: about 4 times those of P1 for P2 and 9 times for P3 in
  2D (8 and 27 in 3D). A temperature that is a polynomial of the degree, or
  lower, is reproduced exactly on straight cells.
- The degree is not the geometry order (`mesh.geometric_order`): the cells stay
  straight unless you ask for [curved cells](#curved-cells).
- Results: the XDMF file holds the field at the mesh nodes; a field of degree 2
  or more is also written without loss to a `.bp` folder (see
  [Run a model](../how-to/run-a-model.md)). `manifest.json` records the degree
  under `physics.<label>.discretization`.

## Physics options

A physics may offer choices among named alternatives, made once per setup under
`options` (ADR 0034). Each option has a default, used when the key is left out;
`omphys validate` reports an unknown option or choice at
`physics.<label>.options.<key>`, with the ones available.

| Physics | Option | Choices (default first) |
| --- | --- | --- |
| `electrostatics` | `maxwell_force` | `none`, `conductors` (reports the electrostatic force on every boundary with a fixed or floating potential, `maxwell_force_x`, `_y`, `_z`; the permittivity may vary in space, in time and with the fields of other physics, but may not read the potential, a state variable or the gradient of a field, nor use an `if` decided by a coordinate or a field); see the [electrostatics theory page](../theory/electrostatics.md#force-on-conductors) |
| `laminar_flow` | `inertia` | `true` (Navier-Stokes), `false` (Stokes flow), with or without quotes; see the [theory page](../theory/laminar-flow.md) |
| `solid_mechanics` | `material_model` | `linear_elastic`, `saint_venant_kirchhoff`, `neo_hookean` (hyperelastic, large deformations), `incompressible_neo_hookean` (uncoupled, for rubber; needs `formulation: mixed`); see the [solid mechanics theory page](../theory/solid-mechanics.md) |
| `solid_mechanics` | `formulation` | `displacement`, `mixed` (displacement and pressure, Taylor-Hood P2-P1, for nearly incompressible and incompressible materials: `poissons_ratio` up to 0.5; with `linear_elastic` or `incompressible_neo_hookean`, `discretization: {degree: 2}`, ADR 0037) |
| `solid_mechanics_plane_stress` | `material_model` | `linear_elastic`, `saint_venant_kirchhoff`, `neo_hookean` (thin plate, out-of-plane stretch from $S_{33} = 0$) |
| `solid_mechanics`, `solid_mechanics_plane_stress` | `stress_field` | `continuous` (stresses projected onto continuous Lagrange elements of the displacement's degree), `discontinuous` (discontinuous Lagrange of one degree less, cell by cell: keeps the stress jump between materials) |
| `solid_mechanics`, `solid_mechanics_plane_stress` | `pressure_direction` | `automatic` (default: `follows_surface`, with a note), `fixed`, `follows_surface`: what a `pressure` does as the surface turns, in [buckling steps](#buckling-steps) and prestressed modes of `linear_elastic` (ADR 0081). On a hyperelastic solid it always follows the surface |

```yaml
physics:
  solid:
    type: solid_mechanics
    options: {material_model: neo_hookean}
```

and, for an incompressible rubber (`poissons_ratio: 0.5`):

```yaml
physics:
  solid:
    type: solid_mechanics
    options: {material_model: incompressible_neo_hookean, formulation: mixed}
    discretization: {degree: 2}
```

`formulation: mixed` writes the pressure (Pa, minus the mean normal stress) as the
derived field `pressure`, next to `von_mises_stress`. A body with `poissons_ratio: 0.5` and
the displacement prescribed on its whole boundary has its pressure given with zero mean,
with a note; displacements that change its volume are refused (see the
[theory page](../theory/solid-mechanics.md#nearly-incompressible-and-incompressible-solids-mixed-form)).
Eigenvalue steps take it too
(ADR 0051): the pressure has no inertia, and the mode files hold the displacement only.
It takes `thermal_expansion`, also at `poissons_ratio: 0.5`, and is solved with other physics in segregated and monolithic groups. With `dynamics: dynamic` it takes
`spectral_radius` below 1 (the default is 0.8), and 1 only for `linear_elastic` alone, with
prescribed displacements that do not change in time; no stiffness-proportional damping
([theory](../theory/solid-mechanics.md#the-mixed-form-with-inertia)). With a support that moves or
a coupling, a warning says that the pressure and the reaction forces of the first steps may be wrong. It is refused, for now,
in a monolithic group with inertia, with a flow or with a `linear_solver` other than `direct`, with periodic constraints and with contact interfaces.

## Physics parameters

A physics may declare parameters that belong to it as a whole rather than to a
condition, a source or a material (ADR 0027 section 2): they are written once
under the physics' `parameters` block, by name, as a value with a unit (any
unit of the right dimension; converted to SI) or, where the physics allows it,
an expression or a table (see [Values that vary](#values-that-vary-expressions-and-tables)).
Model parameters (`$name`) may be used in them.

```yaml
physics:
  tissue:
    type: bioheat
    parameters:
      blood_density: 1050 kg/m^3
      blood_heat_capacity: 3617 J/(kg*K)
      arterial_temperature: 37 degC
```

`omphys validate` reports each problem at `physics.<label>.parameters.<name>`:
an unknown name (with the parameters the physics has), a wrong dimension, a
value out of bounds, an expression where only constants are allowed. A required
parameter left out is reported at the block (or at the physics when there is
no block). An optional parameter left out takes the physics' default, if it
has one. `manifest.json` records every parameter used, in SI (defaults
included), under `physics.<label>.parameters`: `{"value": 310.15, "unit": "K"}`,
or `{"expression": "..."}` for an expression.

| Physics | Parameter | Unit | Notes |
| --- | --- | --- | --- |
| `bioheat` | `blood_density` | kg/m³ | required, > 0 (`bio/blood`) |
| `bioheat` | `blood_heat_capacity` | J/(kg·K) | required, > 0 (`bio/blood`) |
| `bioheat` | `arterial_temperature` | K | required; may vary in space and time |
| `electromagnetic_waves` | `frequency` | Hz | required, > 0 |

See the [bioheat](../theory/bioheat.md) and [electromagnetic waves](../theory/electromagnetic-waves.md)
theory pages.

## Bodies

A physics may report a result for a body as a whole, a named group of its regions
(ADR 0049). The groups are written under the physics' `bodies` block, each with one region or
a list:

```yaml
physics:
  es:
    type: electrostatics
    bodies: {particle: [core, coat], rod: rod}
```

| Physics | Reported for each body |
| --- | --- |
| `electrostatics` | `maxwell_force_x`, `_y`, `_z`: the electrostatic force on it (N; N/m on plane 2D models, N/m² in 1D; only `_z` on axisymmetric models), whatever the option `maxwell_force`; see the [theory page](../theory/electrostatics.md#force-on-dielectric-bodies) |

The results are in `region_quantities` of `manifest.json`, at the end of the step, with the
name of the body as the `region` and no total. Bodies may share regions (a particle, and its
core alone). A component that is not defined, across the contact with an electrode, is left out
and a line of the run's notes says why; so is every component of a body that reaches an outer
boundary with a surface charge.

`omphys validate` reports at `physics.<label>.bodies.<name>` an unknown region, an empty or
repeated list, and a body with the name of a region that is not that region alone. It also
refuses regions outside the physics' `regions`, and the block in a physics that reports nothing
per body. For `electrostatics`, the permittivity follows the rules of `maxwell_force` in
[Physics options](#physics-options).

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
from `mesh.max_size` (see [Mesh size](#mesh-size)). Only simplex cells are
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
  [Interfaces](#interfaces-between-regions)). Faces not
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
  [interface](#interfaces-between-regions).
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
  to an interface, not a boundary (see [Interfaces](#interfaces-between-regions)).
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

## Values that vary: expressions and tables

A parameter of a boundary condition or source, and an initial value, is written
in one of three forms (ADR 0015):

```yaml
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      # 1. A constant, as everywhere else.
      - {type: convection, boundaries: back, heat_transfer_coefficient: 10 W/(m^2*K),
         external_temperature: 20 degC}

      # 2. An expression in time: a ramp from 20 °C at 5 K/min, held at 80 °C.
      - type: temperature
        boundaries: hot_face
        temperature: {expression: "min(20[degC] + 5[K/min]*t, 80[degC])"}

      # 2. An expression in space: a Gaussian spot of 2 MW/m^2 on the top face.
      - type: heat_flux
        boundaries: top
        heat_flux: {expression: "2[MW/m^2] * exp(-((x - 5[cm])^2 + (y - 5[cm])^2) / (1[cm])^2)"}

      # 2. An expression in the solved field: h(T) for natural convection.
      - type: convection
        boundaries: side
        heat_transfer_coefficient:
          expression: "1.32[W/(m^1.75*K^1.25)] * (abs(temperature - 20[degC]) / 0.1[m])^0.25"
        external_temperature: 20 degC

    sources:
      # 3. A table: measured power, linearly interpolated in time.
      - type: heat_source
        regions: coil
        power_density:
          table: {time: [0 s, 30 s, 60 s, 10 min], value: [0 W/m^3, 1 MW/m^3, 1 MW/m^3, 0 W/m^3]}
          interpolation: linear        # linear | previous (piecewise constant)
          extrapolation: constant      # constant | error

    initial:
      temperature: {expression: "20[degC] + 10[K/m]*z"}   # stratified start
```

A plain string is always a constant: `"20 degC + 5 K"` is an error, not an
expression. Write `{expression: "..."}` to mean an expression.

`omphys validate` checks every expression and table, and `omphys run` solves
them wherever the physics accepts them: in natural conditions and sources, in
fixed (Dirichlet) values and in initial values.

**How they are solved.** A value in space or time keeps the problem linear: in
a transient step the matrix is factorised once and the right-hand side is
evaluated at each step, at the times the scheme needs (both ends of the step
for Crank-Nicolson). A value that depends on the solved field (h(T), q(T),
ε(T)) makes the problem nonlinear, and Newton's method solves it; so does, for
heat, a convection coefficient that depends on time, because h multiplies the
temperature. A fixed value (heat: `temperature`) that varies is interpolated
into the finite element space of the field: once if it varies only in space, and
again at every new time level if it varies in time (so a θ step uses the value
at its end, and each Crank-Nicolson start-up half-step at its own end). One that reads the
field of another physics (species: `concentration`) is interpolated before each solve. An
initial value in space is interpolated once, at the start of the step. In a
stationary step `t` is the end of the previous step of the study, or 0 s, for
fixed values too. Long tables, in time too, take longer to compile, the first time only: about
12 s for 500 points and 1 min for 2000.
`extrapolation: error` works only for tables in time, whose range `omphys
validate` checks; a table in a coordinate or a field must hold its end values
(`constant`), or `omphys validate` refuses it.

**When the field leaves a material table.** Outside its first and last points
a material table in the solved field holds its end values. After each step,
`omphys run` compares the range of the field over the regions of each
material (its nodal values; in a transient step the initial value and every
accepted time step) with the tables the physics used, and with their
`valid_for` range in that field, constant properties included. A field that
goes outside gives a warning, printed by `omphys run` and listed in
`manifest.json` under `warnings`; the run still succeeds:

```json
{"study": "main", "step": 1, "physics": "heat", "material": "model/m",
 "property": "heat_capacity", "regions": ["wall"], "field": "temperature",
 "unit": "K", "kind": "extrapolated", "range_of_table": [250.0, 400.0],
 "range_of_field": [300.0, 500.0]}
```

`kind` is `extrapolated` (with `range_of_table`, the first and last points) or
`outside_valid_for` (with `valid_for`, its bounds: the same number twice for a value given at one
temperature, as many in the material library are); values are in SI units. A
table that a coupling reads, such as the rate constants of `reactions` or the
coefficient of `thermal_expansion`, gives the same entry with `coupling`, its label, in place of `material`; so does a constant or an expression
of `thermal_expansion` used outside its `valid_for`. A material property used by a physics that does not
solve the field (a conductivity or a Young's modulus, a table or a constant with `valid_for`, where another
physics solves the temperature) gives it with `physics`, the one that uses the property, and `field`, the
other's field, once per property: `extrapolated` if both ranges are left. A constant in a model that
solves no temperature gives no warning, because the temperature is not known.

**When a property falls below its least value.** A constant or a table that is negative where the
equations need a positive value, such as a conductivity, is an error of `omphys validate`. What an
expression gives is known only with the solution. So `omphys run` evaluates it in the solved fields, at
the nodes of each cell and after each time step, and warns if it is below the least value of the
property (ADR 0090). With a conductivity `1[W/(m*K)]*(temperature - 200[K])/100[K]`, for example, there
may be two solutions, one of them below 200 K, and the initial temperature chooses between them.
The run still succeeds, and the entry in `warnings` has the `kind` `below_minimum`:

```json
{"study": "main", "step": 1, "physics": "heat", "material": "model/m",
 "property": "thermal_conductivity", "regions": ["wall"], "unit": "W/(m*K)",
 "kind": "below_minimum", "least_allowed": 0.0, "lowest": -1.18322,
 "at_m": {"x": 0.0}}
```

`lowest` is the lowest value and `at_m` is where it is. A transient step also gives `time_s`, when that was, and
`since_s`, the first instant below. A diffusion coefficient given by a source has `source` in place
of `material`. A principal value is named by its number, `thermal_conductivity[2]`. Ahead of a steep front
a field may be slightly below zero at some nodes, and the property with it: that gives no warning. To be rid of
a warning, give an expression that holds over every value of the field, such as
`max(..., 0.01[W/(m*K)])`, or start from values near the solution you want.

### The expression language

**Numbers and units.** A number is dimensionless (`2`, `1.5e-3`, `.5`). A number
followed by a unit in square brackets is one value: `5[K/min]`, `20[degC]`,
`1[cm]`, `2[MW/m^2]`. The text in brackets is any unit a constant accepts. So
`t/30[s]` is `t / (30 s)`. A unit cannot follow anything else: write `1[m]*x`,
not `x[m]`.

**Variables.**

| Name | Meaning | Unit |
| --- | --- | --- |
| `x`, `y`, `z` | coordinates of the model's `space` (`1d`: `x`; `2d`: `x`, `y`; `3d`: `x`, `y`, `z`) | m |
| `r`, `z` | coordinates of a `2d_axisymmetric` model (mesh x and y) | m |
| `t` | time; in a stationary step, the end of the previous step of the study, or 0 s | s |
| field names | the fields the physics solves, by their full name (`temperature`) | SI unit of the field |
| `pi` | the constant π | dimensionless |

A coordinate the space does not have (`z` in a `2d` model) and a field of another
physics are errors.

**Operators**, from the loosest to the tightest binding:

| Operators | Notes |
| --- | --- |
| `or` | conditions only |
| `and` | conditions only |
| `not` | conditions only |
| `<`, `<=`, `>`, `>=` | compare two values of the same dimension; cannot be chained (`a < b < c`): join with `and` |
| `+`, `-` | same dimension on both sides |
| `*`, `/` | dimensions multiply and divide |
| unary `-` | `-2^2` is `-(2^2)` |
| `^` | power, right-associative: `2^3^2` is `2^(3^2)`; `2*x^2` is `2*(x^2)` |

There is no `**` (use `^`), no equality test, no implicit product (`2x` is an
error) and no attribute access.

**Functions.** Only these exist; there are no user-defined functions.

| Function | Arguments and result |
| --- | --- |
| `if(condition, a, b)` | `a` where the condition holds, `b` elsewhere; `a` and `b` of the same dimension |
| `min(a, b, ...)`, `max(a, b, ...)` | two or more values of the same dimension |
| `abs(a)` | same dimension as `a` |
| `sqrt(a)` | halves the exponents of the dimension: `sqrt(1[m^2])` is in m |
| `exp`, `log`, `sin`, `cos`, `tan`, `tanh` | dimensionless argument and result (`log` is the natural logarithm) |
| `atan2(y, x)` | two values of the same dimension; dimensionless result (radians) |
| `diff(u, x)` | partial derivative of the solved field `u` along a coordinate of the space, in [u]/m; only in the coefficients of a [`pde` physics](pde.md), of its own field or of another physics' field (ADR 0026), and in `output.region_integrals` |
| `grad(a)`, `dot(a, b)`, `inner(a, b)` | the gradient (a vector, dimension of `a` per metre) and the products of two vectors (`inner` also of two scalars); where `diff` is allowed and in the [weak form of a `pde` physics](pde.md#the-weak-form) (ADR 0026, ADR 0041); the whole expression must be a scalar |
| `norm(a)` | the Euclidean norm of a vector, `norm(grad(V))` = \|∇V\|, or the absolute value of a scalar; dimension of `a` (ADR 0041). Its derivative is infinite where the vector vanishes: a coefficient solved by Newton's method should use `sqrt(inner(grad(u), grad(u)) + e^2)` |
| `test(u)` | the test function of `u` (dimension of `u`); only in the weak form of a `pde` physics, which must be linear in it (ADR 0026) |

**Unit rules.** Every expression is checked before anything is solved:

- `+`, `-`, comparisons, `min`, `max`, `atan2` and the two values of `if` need
  the same dimension;
- `exp`, `log` and the trigonometric functions take dimensionless arguments,
  so a time constant is written inside: `exp(-t/30[s])`;
- in `a^b`, `b` is dimensionless; if `a` has a dimension, `b` must be a constant
  number, which multiplies its exponents (`(1[m^2])^0.5` is in m, `x^(t/1[s])` is
  an error);
- the result must have the dimension of the parameter (a temperature in K, a
  heat flux in W/m², and so on).

**Temperatures.** As for constants, a lone `[degC]` or `[degF]` is an absolute
temperature: `20[degC]` is 293.15 K. Inside a compound unit (`5[degC/min]`) the
degree is a difference, and `[delta_degC]` writes a difference explicitly. So
`20[degC] + 5[K/min]*t` and `temperature - 20[degC]` read as intended, but
`temperature + 5[degC]` adds 278.15 K. `omphys validate` warns when a lone
`[degC]` or `[degF]` is added to another absolute temperature or subtracted from
a temperature difference, and suggests `5[K]` or `5[delta_degC]`; the model is
still valid.

**Limits.** At most 500 000 characters, 50 nested parentheses, calls or prefix
operators, and a tree 200 operations deep. Line breaks and tabs count as spaces,
so long expressions may use YAML block scalars. A chain of more than 32 operands
of one level (`a + b - c + ...`, `a*b/c*...`, `p or q or ...`), such as a train
of pulses written as a sum of one term per pulse, is read as a balanced tree with
the same value, so its depth grows only as the logarithm of its length (ADR 0041).

### Tables

A table gives the value at points of one variable, like a material table:

```yaml
heat_flux:
  table: {time: [0 s, 1 min, 5 min], value: [0 W/m^2, 500 W/m^2, 500 W/m^2]}
  interpolation: previous    # linear (default) | previous: the value of the last point reached
  extrapolation: error       # constant (default): hold the end values | error
```

- The variable is `time`, a coordinate (`x`, `y`, `z` or `r`) or a solved field
  (`temperature`), and its points must have its dimension, in strictly increasing
  order; at least two points, as many values as points.
- The values must have the parameter's dimension and are checked against its
  bounds (an emissivity table above 1 is an error). Expressions are not
  bound-checked.
- A table in `time` with `extrapolation: error` must cover every time at which
  its physics is solved: the span of each transient step, and the time of each
  stationary step (the end of the previous step, or 0 s).

Reading tables from a CSV file comes later.

### What each parameter accepts

A physics states, per parameter, what its value may depend on; anything else is
reported. A parameter that accepts nothing takes constants only. For heat transfer:

| Parameter | space | time | field |
| --- | --- | --- | --- |
| `temperature` (Dirichlet) | yes | yes | no |
| `heat_flux`, `power_density` | yes | yes | yes |
| `heat_transfer_coefficient`, `external_temperature` | yes | yes | yes |
| `emissivity`, `ambient_temperature` (`radiation`) | yes | yes | yes |
| `emissivity`, `ambient_temperature` (`surface_to_surface`) | no | no | no |
| `initial.temperature` | yes | no | no |

`enclosure` (`surface_to_surface`) is a name, not a value.

A value that depends on time in a physics that no transient step solves is
reported too.

For solid mechanics (`solid_mechanics`, `solid_mechanics_plane_stress`), the
components of `prescribed_displacement`, `traction` and the sources, and
`pressure`, may vary in space; nothing in time or in the field. So may the initial
`displacement` and `velocity` (whole or by component) of a dynamic step. Vector values are given by component, named after the
model's coordinates (`traction_x`, `displacement_r`, ...); see the
[theory page](../theory/solid-mechanics.md). A `traction` or a `pressure` may
share a boundary with a `prescribed_displacement` (a loaded roller): the load acts
on the free components, and its part along the fixed ones goes to the reaction.

For laminar flow (`laminar_flow`), the velocities, the pressures and the sources may
vary in space and time, and the sources (`body_force`, `gravity`) also in the fields of other
physics, such as the `temperature` (buoyancy); the coordinates and the pressure of
`pressure_point` are constants. The material `dynamic_viscosity` may be a table or an expression
in space and in the fields of other physics; the `density` may vary in space only. Neither may
read the flow's own fields. Other physics read its velocity by component (`velocity_x`, or
`velocity_r` and `velocity_z` in axisymmetric models). See the
[theory page](../theory/laminar-flow.md) and
[how to couple a flow with the temperature](../how-to/couple-a-flow-with-the-temperature.md).

For species transport (`species_transport`), the boundary values, the
coefficients of a `partition` (not in the species' own concentration), the
rate constants and the production may vary in space and time; the velocity and a fixed
`concentration` also in the fields of other physics, not in the species' own concentration; a
`molar_flux` in both (recombination at a surface, `-K*concentration^2`); the diffusivity of the
`diffusion` source may vary in space and in solved fields (the `concentration`, which
makes the problem nonlinear, or a field of another physics such as `temperature`), not
in time. The material `diffusivity` is a constant, a table in one of those fields or an expression (ADR 0045).
The `temperature` of Arrhenius' law (sources `power_law_reaction` and
`michaelis_menten`) may vary in space, time and solved fields, such as the
`temperature` of a heat transfer physics; the reaction `order`,
`reference_concentration`, `michaelis_constant`, `activation_energy` and
`reference_temperature` are constants. The `capacity`, `capture_constant` and
`release_constant` of an `immobile_exchange` may vary in space, time and solved fields; its
`initial_concentration` in space
([Hold a species in traps or sorption sites](../how-to/hold-a-species-in-traps-or-sorption-sites.md)).
See the
[theory page](../theory/species-transport.md).

### Errors

Problems inside an expression give the file, line and field, then the column,
with the expression and a caret under the problem:

```text
model.yaml:24: physics.heat.boundary_conditions[1].temperature: column 10: cannot add K and K/s
    20[degC] + 5[K/min]
             ^
```

## Couplings between physics

Physics are coupled in two ways (ADR 0018; theory in
[Coupled physics: Joule heating and thermal stress](../theory/multiphysics.md)):

- **By the data.** A material table or an expression of one physics may be
  written in a field another physics solves (`electrical_conductivity`
  tabulated in `temperature`). Nothing else is needed.
- **By a coupling entry**, from a `COUPLING` module (`omphys modules` lists
  them, with each role and the fields its physics must solve), which adds
  terms to some physics:

```yaml
couplings:
  joule:                                   # label
    type: joule_heating                    # module omphys-multiphysics
    physics: {electric: electric, heat: heat}   # role: physics label
    regions: [wire]                        # optional; default: regions shared by the physics
```

A role may take several physics, each under a name that the coupling knows
(`species: {E: c_e, P: c_p}`), may be optional, and a coupling may read a data file beside the
model file; `omphys modules` says which.

| Coupling | Roles (field) | Reads | Writes | Reports |
| --- | --- | --- | --- | --- |
| `joule_heating` | `electric` (`electric_potential`; property `electrical_conductivity`), `heat` (`temperature`) | the potential | D σ\|∇V\|² into `heat` (W/m³) | `joule_power` per region and total, at every output instant of a transient step |
| `electromagnetic_heating` | `electric` (`electric_field_real` and `electric_field_imag`; properties `dielectric_loss`, `electrical_conductivity`), `heat` (`temperature`) | the field of the wave | D (ωε₀ε″ + σ)\|E\|²/2 into `heat` (W/m³), and D times the power of each `surface_impedance` into its surface (W/m²) | `electromagnetic_power` per region and total and `electromagnetic_wall_power` per wall and total, with D, at every output instant of a transient step |
| `thermal_expansion` | `heat` (`temperature`), `solid` (`displacement`; property `thermal_expansion_coefficient`, 1/K) | the temperature | thermal strain α(T − T_ref)**I** into `solid` (thermal stress) | (the solid's reactions and von Mises stress include it) |
| `reactions` | `species` (several, each under the name of a species of the file; a concentration of any name), `heat` (`temperature`; optional), `temperature` (`temperature`; optional) | the concentrations and the temperature | Σ ν r into each species (mol/(m³·s)), −Σ Δh r into `heat` (W/m³) | `reaction_rate_1`, … (one per reaction, with its equation) and `reaction_heat`, per region and total, at every output instant of a transient step |

`joule_heating` takes the optional `duty_factor` D (dimensionless, in [0, 1], 1 by
default; ADR 0040): the source is the mean over a pulse cycle, D σ|∇V|², with V the
potential during a pulse. Write it as a fraction, as the pulse width times the
repetition rate (`duty_factor: 100 us * 1 kHz`), or as an expression in x and t.

`electromagnetic_heating` (ADR 0072) takes the same `duty_factor`. **Its role `electric` needs a physics that
solves `electric_field_real` and `electric_field_imag`: only `electromagnetic_waves`, of the module
`omphys-rf`, which is in development and in no release yet.** The wave is solved first, in the same
stationary step or in an earlier one, with properties that do not depend on the temperature; see
[Losses and heat](../theory/electromagnetic-waves.md#losses-and-heat).

Where the electric physics has an `electrical_contact` or a `thin_resistive_layer`,
`joule_heating` also deposits the power of the contact, D (V_first − V_second)²/R_c
(W/m²), on the interface: half on each side. The partition matters only with a
`thermal_contact` on the same interface; otherwise the temperature is continuous. A
side left out of the coupling's `regions` gets nothing; the heat physics must apply on
both sides. That power is reported as the electric physics' `contact_power` (without D),
not in `joule_power`. Such a model is solved with `coupling_strategy: segregated` (the
default).

`thermal_expansion` takes the parameter `reference_temperature` (K or °C, required):
the temperature at which the body is free of thermal strain.

```yaml
couplings:
  expansion:
    type: thermal_expansion
    physics: {heat: heat, solid: solid}
    reference_temperature: 20 degC
```

α is the material's `thermal_expansion_coefficient` (secant, about
`reference_temperature`): a constant, a table in `temperature`, or an expression of the temperature,
the coordinates and the fields of other physics. In every form it multiplies T − T_ref and is not
integrated; a tangent coefficient [has to be converted](../how-to/compute-thermal-stress.md). The solid
physics (`solid_mechanics`, `solid_mechanics_plane_stress`) is quasi-static: in a
transient step of the heat physics it is solved at every instant with that
instant's temperature.

Either field may jump on an interface: the temperature across a `thermal_contact`, in any step,
and the displacement across an `elastic_interface`, in stationary steps and in transient ones
without inertia ([elastic interface](#elastic-interface)). Each side expands with its own temperature.

`reactions` (module `omphys-chemistry`, ADR 0064) needs `file`, the reaction file that
`python -m omphys_chemistry ... --reactions` writes, relative to the model file. Every species of the
file is bound to one physics, and no other. The temperature of the rates comes from one place: the
physics of the role `heat`, which also receives the heat of reaction; that of the role
`temperature`, which receives nothing; or the parameter `temperature` (K or °C, a value or an
expression in x and t). The run does not need Cantera, and the manifest records the file, its
SHA-256 and the reactions (`coupling_data`). Rate constants that depend on the pressure are
in the file at one pressure and one carrier gas, some as tables in the temperature; the manifest then
reports the volume where the temperature was outside them (`outside_rate_tables`).

```yaml
couplings:
  kinetics:
    type: reactions
    file: reactions.yml
    physics:
      species: {E: c_e, P: c_p, "NO": c_no}   # quotes: YAML reads a bare NO as false
      heat: heat
```

See [Use a reaction mechanism](../how-to/use-a-reaction-mechanism.md) and, for the equations,
[Reaction kinetics](../theory/reaction-kinetics.md).

Each step solves its physics by **coupled groups** (physics that read each
other, directly or through a chain); `omphys validate` prints the order and
what each physics reads. A step or a study chooses the strategy and its
settings:

```yaml
studies:
  main:
    coupling_strategy: segregated          # segregated (default) | monolithic
    steps:
      - type: stationary
        coupling_strategy: segregated      # optional; overrides the study's
        coupling: {tolerance: 1e-6, max_iterations: 30, relaxation: 1.0}   # the defaults
```

| `coupling_strategy` | How a coupled group is solved |
| --- | --- |
| `segregated` (default) | fixed point: each physics in turn with Newton's method, the others held, until they agree; settings in `coupling:` |
| `monolithic` | one Newton's method on the block system of all the group's fields, with the full Jacobian (cross terms derived by UFL); settings in the step's `solver:` (`relative_tolerance`, `absolute_tolerance`, `max_iterations`), `coupling:` does not apply; each physics' rows must also converge on their own scale (with a flow in the group, the change of each field too) |

The settings of the segregated loop, `coupling:`:

| Key | Meaning |
| --- | --- |
| `tolerance` | relative change (L2) and relative residual of every member, in (0, 1) |
| `max_iterations` | fixed-point iterations per solve (per instant in a transient step), at least 1 |
| `relaxation` | under-relaxation ω in (0, 1] of each update; with an `acceleration`, Aitken's first factor or Anderson's mixing factor |
| `acceleration` | `none` (default), `aitken` (Δ² dynamic relaxation) or `anderson` (Anderson mixing over the last sweeps) |
| `history` | sweeps Anderson's mixing combines, at least 1 (default 5) |

`coupling:` given in a step solved by `monolithic` (set by the step or by its
study) is not an error, but `omphys validate` and `omphys run` print a warning
at its line, since the settings are ignored:

```text
  warning: model.yaml:31: studies.steady.steps[0].coupling: coupling settings (tolerance, relaxation) are those of the segregated loop; the monolithic strategy (set by the study) ignores them: its Newton's method follows the step's solver settings
```

Monolithic converges quadratically and survives strong coupling (a property that
changes fast with another field) where the fixed point needs relaxation or
fails; it solves a larger linear system. Both give the same answer to the
tolerances. See [Coupled physics](../theory/multiphysics.md) and
[Choose a coupling strategy](../how-to/choose-a-coupling-strategy.md).

Checked by `omphys validate`: the coupling type exists; every role is bound
to exactly one physics (or to one per name, for a role of several; an optional role may be left
out), which solves the role's fields with the right units;
a physics takes at most one role; the regions exist and lie in every bound
physics; the materials there have the properties a role reads; the same
coupling, with the same data file, is not given twice between the same physics; what the coupling
itself checks (`reactions`: every species of its file has a physics); a field read from
another physics is solved by exactly one physics, in the step or in an
earlier one (then held at that result); an adaptive `absolute_tolerance` must
have the unit of at least one field of the step (it bounds the fields of its
unit, the others are measured relative to their size). A warning, not an error: `coupling:` settings in a step solved
by `monolithic`, which ignores them.

A vector field of another physics is read by component, `<field>_<coordinate>`:
`velocity_x`, `displacement_r`. A field, a state variable or a global variable with that very name
comes first. The whole vector where a number is needed is refused. Conditions, sources, parameters
and material properties read the components of the fields of *other* physics; state variables,
events and region integrals also those of the physics they are evaluated with. In material
properties, state variables, events and region integrals `diff(velocity_x, y)` is a derivative of a
component. It is taken inside each cell and jumps from one to the next: with elements of degree 1
it is one number per cell, so what a probe or a point of a state variable reads depends on the cell
it falls in. A mean over a region, or a finer mesh, is a better measure. When a stationary step has a flow and physics that read it, the flow is solved
first, or together with them if it reads their fields too (a coupled group); a
transient step does the same at every instant. Give every component of an
`advection`: one left out is zero, and `omphys validate` warns about it. With a flow of
degree k, use a temperature or concentration of degree up to k - 1 (the defaults do): above
it, the energy balance or a uniform concentration holds only to the discretisation error;
`omphys validate` warns about it and the run says so in a note. A
`monolithic` group with a flow needs the `direct` solver, and no other physics of the group may
read the pressure: `omphys validate` refuses it.

## Co-simulation with another program

`co_simulation` solves one transient step together with another program, which exchanges
data with this one at the end of each time window (ADR 0053); see
[how to do it](../how-to/co-simulate-with-precice.md). The type `precice` comes
from the package `omphys-cosim` and uses the [preCICE](https://precice.org) library, which
is not installed with Omphys:

```bash
micromamba install -n omphys -c conda-forge "precice=3.4" "pyprecice=3.4"
```

`omphys validate` reads the block without it.

```yaml
co_simulation:
  type: precice
  study: cooling
  step: 1                         # optional; which step of the study, from 1
  participant: Solid              # this model's name in the preCICE configuration
  configuration: precice-config.xml   # relative to this file
  interfaces:
    wall:                         # any name; without `boundaries`, that of a boundary
      physics: heat
      boundaries: [wall]          # optional; one or more outer boundaries
      mesh: Solid-Mesh            # name of the mesh in the preCICE configuration
      read:                       # by the name of the data in the preCICE configuration
        Fluid-Temperature: {name: T_fluid, unit: K}
      write:
        Heat-Flux: {flux: heat_flow, density: true}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: wall, temperature: {expression: T_fluid}}
```

- **Read.** Each entry declares an *external field*: a name and a unit. An expression of a
  boundary condition on the interface reads it like any other field, and the units are
  checked. For a Robin exchange, with the other side's temperature and flux:
  `external_temperature: {expression: "T_fluid + q_fluid/(500[W/(m^2*K)])"}` in a
  `convection` whose coefficient is 500 W/(m²·K).
- **Write.** `field: <name>` gives the values of the solved field at its nodes;
  `flux: <boundary quantity>` gives a flow the physics reports for its boundaries
  (`heat_flow`), positive outwards, with either `density: true` (per unit of area, for a
  *consistent* mapping) or `nodal: true` (what leaves through each node, for a
  *conservative* one). The flow is the one that closes the balance of the discrete
  equations. With `scheme: crank_nicolson` it is the mean of the step and not that of its end.
- **Vectors.** `vector: true` in an entry of `read` declares one field per coordinate:
  `{name: t, unit: Pa, vector: true}` gives `t_x`, `t_y` (and `t_z`), for the components of
  a `traction` or a `prescribed_displacement`. Writing `field: displacement` gives the whole
  vector, and `flux: reaction_force` the force of a solid's `reaction_force_x`,
  `reaction_force_y`...: what the surroundings do to this body. The force on the other side
  is the opposite, `traction_x: {expression: "-t_x"}`.
- **Interfaces of regions** (ADR 0065). For a program without space, such as a battery cell or
  a circuit, an interface names `regions` in place of `boundaries` and exchanges one number per
  quantity:

  ```yaml
  interfaces:
    cell:
      regions: [jelly_roll]
      physics: heat
      read:
        heat: {name: q_cell, unit: W/m^3}
  ```

  Only there, an entry of `read` may be short, the name for the sources and its unit:
  `read: {q_cell: W/m^3}`. What it reads is the same in all its regions, and only the sources of its physics there may
  read it (`power_density: {expression: q_cell}`). A total is divided by the volume of the
  regions in the mesh; on a plane 2D model it is per metre of depth. A region belongs to one
  interface only, `vector: true` is refused, and `2d_axisymmetric` models are accepted. The
  type `precice` refuses `regions`; [`battery_cell`](#battery-cell) uses them.
- **Data per node.** `nodal: true` in an entry of `read` takes a force in N (or a flow in W)
  per node, from a *conservative* mapping, and gives it to the condition as a density;
  `unit` is that of the density.
- **SI only.** preCICE has no units: values are exchanged in SI.
- **Same time.** `max-time` of the preCICE configuration is the length of the step. The
  steps end at the ends of the windows; shorter steps are allowed. An implicit coupling
  scheme solves each window until the exchanged data converge, and only the accepted
  solution is written to the results. preCICE accepts a window after `max-iterations` even
  if it did not converge: the run then ends with a warning that counts those windows. With
  several steps per window the quasi-Newton acceleration may diverge; a constant or Aitken
  relaxation is safer there.
- **Inside a step** an external field is the line between its values at the two ends, so a load
  read from outside is of second order in the step (Crank-Nicolson, or a solid with
  inertia; backward Euler takes only the end).
- **Meshes.** A 2D or 3D model uses a preCICE mesh of its own dimension, a 1D model one of
  dimension 2 (`y = 0`). The nodes are those of the field, so elements of degree 2 also
  give the middle of the edges. Edges and faces are not given to preCICE yet: a
  `nearest-projection` mapping works as `nearest-neighbor`.
  With several processes, preCICE takes only *read-consistent* and *write-conservative*
  mappings.
- **Solids with inertia** (`dynamics: dynamic`). `reaction_force` is then the force of the end
  of the step, inertia and damping included; with another Omphys on the other side,
  `spectral_radius: 1` in both agrees best with a single model. Start from rest with no
  load on the interface, or from a state in balance: a prescribed displacement starts with
  zero acceleration. An adaptive step that starts from zero displacement needs an
  `absolute_tolerance`, with or without co-simulation: there is no displacement yet to
  measure the relative error by. A displacement read as one line per window changes its
  velocity at every window, and an adaptive step gets short there: prefer fixed steps.
- **Limits.** One physics solved on its own in that step, no contact interfaces, no mixed
  displacement-pressure form, no axisymmetric model with interfaces of boundaries, no events with an implicit scheme, no
  sweep.
- The manifest records the version of preCICE, the SHA-256 of its configuration, the
  meshes, the data and the number of windows and iterations.

### Battery cell

The type `battery_cell` of `co_simulation` heats regions of a `heat_transfer` physics with
lithium-ion cells whose electrochemistry is solved with the temperature of those regions
(ADR 0065). It comes from the package `omphys-battery`, and `omphys run` needs
[PyBaMM](https://pybamm.org), which its extra installs:
`pip install "omphys-battery[pybamm]"`. `omphys validate` works without it.
How-to: [Heat a model with a battery cell](../how-to/heat-a-model-with-a-battery-cell.md); theory:
[Battery cells](../theory/battery-cells.md).

```yaml
physics:
  heat:
    type: heat_transfer
    sources:
      - {type: heat_source, regions: jelly_roll, power_density: {expression: q_cell}}
co_simulation:
  type: battery_cell
  study: discharge
  step: 1                       # optional; which step of the study, from 1
  exchange: implicit            # optional; explicit (the default) or implicit
  at_limit: stop                # optional; error (the default) or stop
  interfaces:                   # one or more cells
    cell:                       # any name
      regions: jelly_roll       # one or more regions, all with the source above
      physics: heat
      read: {q_cell: W/m^3}     # the name the source reads
      model: SPMe               # SPM, SPMe or DFN
      parameters: ORegan2022    # a published parameter set, by its name in PyBaMM
      current: 5 A              # positive on discharge; a constant or a table in time
      initial_soc: 1.0          # optional, from 0 (empty) to 1 (full, the default)
```

- **The exchange.** A window is a step of the study's span. The cell is solved over it at the
  mean temperature of its regions, and the heat equation takes the cell's mean heat over the
  window, in W, divided by the volume of the regions in the mesh. The energy is conserved
  whatever the exchange. With `adaptive`, the shorter steps inside a window read the same heat.
  - `explicit`: the temperature is that of the start of the window. One solution of the cell
    per window.
  - `implicit`: that of its end. The window is solved again until the temperature the cells were
    solved at and the one it ends with differ by less than a tolerance; only the last solution
    is written. The result is that of a model whose equations hold the heat of the cell, solved
    with backward Euler. The long form sets when to stop:
    `exchange: {scheme: implicit, tolerance: 1 mK, max_iterations: 20}` (these are the defaults).
    A window that does not settle ends the run with an error: shorten the step.

  Both are of first order in the step: halve it to see its effect. The implicit exchange solves
  the cells a few times per window and is not the more accurate one by itself: against a lumped
  cell (`Chen2020`, 5 A, windows of 30 s) it was 0.14 K off and the explicit one 0.10 K, in a rise of
  16 K.
- **The current.** A constant, or a table in time as [any other](#tables), with the same
  `interpolation` and `extrapolation`:
  `current: {table: {time: [0 s, 10 min, 20 min], value: [5 A, 0 A, -2 A]}, interpolation: previous}`.
  The time is that of the study. The cell is solved from point to point of the table, so no jump
  or bend is lost inside a window. When the table does not cover the step its end values are
  held, with a note, unless `extrapolation: error`.
- **Several cells.** One interface each, with its own regions, name of the heat, model, parameters,
  current and state of charge. They have no electrical connection: they see each other
  only through the temperature, and all heat the same physics.
- **One source per region.** Every region of a cell must have a source that reads its heat, and
  only one: `omphys validate` refuses a region where no source reads it, whose heat would be lost,
  and one where two do, whose heat would enter twice.
- **What is whose.** Conductivity, heat capacity, contacts and cooling are those of the thermal
  model; the thermal parameters of the set are not used. The heat is that of a whole cell, so
  the whole cell must be in the model: with a symmetric half it would be twice too dense. A note of
  the run gives the volume of the regions and that of the cell of the parameter set.
- **State of charge.** 1 and 0 are the states whose open-circuit voltages are the limits of the
  parameter set, at the initial mean temperature.
- **Models.** `SPM` (single particle), `SPMe` (with the electrolyte) and `DFN`
  (Doyle-Fuller-Newman, the most complete and the slowest). The heat has the ohmic, irreversible,
  reversible and mixing terms.
- **Parameter sets.** With PyBaMM 26.12.1 these run with `SPMe` and `DFN`: `Ai2020`, `Chen2020`,
  `Ecker2015`, `Marquis2019`, `Mohtat2020`, `NCA_Kim2011`, `OKane2022`, `ORegan2022` and
  `Ramadass2004`. Its other sets are for half-cells, composite electrodes or other kinds of
  model, or lack a parameter, and the run refuses them. Each has a paper of its own to cite.
- **The end of a cell.** A voltage limit of the parameter set may be reached before the end of the
  step. With `at_limit: error` (the default) that ends the run with an error that gives the time
  and the voltage. The fields and the tables until the last whole window stay in the output folder;
  there is no `manifest.json`, as in any run that fails.
  With `at_limit: stop` the step ends at the limit and the run finishes as any other: a discharge
  to the cut-off. The window is cut there for every cell and for the heat equation, the last
  fields, series and rows are of that instant, and the manifest gives the cell, the limit, the
  time and the voltage under `stopped`, with a note. It must be the last step of its study. A
  cell beyond its limit at the start of the step is an error in both.
- **Results.** `<study>_<cell>.csv` for each cell, one row at the start and one per window:
  `time [s],current [A],voltage [V],state_of_charge,heat [W],mean_temperature [K]`. The heat is the
  mean of the window that ends at `time`, and the instantaneous value in the first row; the current
  is that just before `time`. The manifest has, under `co_simulation`, the exchange, with its
  windows and iterations, the heat given in J by all the cells (`heat_given_J`) and, under `cells`,
  by name, the settings, the version of the solver, the capacity, the volumes, the heat given and
  the last state (`final`) of each one.
- **One temperature per cell.** `largest_temperature_difference`, for each cell in the manifest, is the
  hottest node of its regions minus the coldest, the largest over the ends of the windows, with
  its instant (`value_K`, `time_s`). From 1 K on the notes of the run give it too: the heat was
  solved at the mean.
- **Usage data.** PyBaMM can send usage data to its developers; Omphys turns that off before
  loading it, whatever the user chose elsewhere.
- **Limits.** No circuit between the cells; `2d_axisymmetric` or `3d`; `scheme: backward_euler` (the
  default), since `crank_nicolson` would mix the heat of two windows; and those of any
  co-simulation, above.

## Parameters and sweeps

Named constants of the model and the values a sweep gives them (RF-22, ADR 0031);
how-to: [Run a parameter sweep](../how-to/run-a-parameter-sweep.md).

```yaml
parameters:
  k: 14.9 W/(m*K)              # a value with its unit, or a bare number
  L: 10 cm
  h: $(L/10)                   # from earlier parameters
  n: 21                        # dimensionless; whole numbers stay whole (counts)

sweep:
  parameters:                  # each declared above, values of the same dimension
    k: [14.9 W/(m*K), 50 W/(m*K), $(4*k)]        # a list ($ refers to the declared values)
    L: {start: 5 cm, stop: 20 cm, num: 4}        # num values, both ends
    T0: {start: 100 degC, stop: 200 degC, step: 50 K}   # by a step (a difference)
    h_air: {start: 1 W/(m^2*K), stop: 1000 W/(m^2*K), num: 4, scale: log}
  combine: product             # product (default) | zip (the i-th values together)
  results: ["probe.*"]         # patterns of the results tabulated; all when omitted
```

**References.** A value written `$name` is the parameter's value, `$(expression)`
a constant expression of parameters (the [expression language](#the-expression-language)
without `x`, `y`, `z`, `r`, `t` or fields), each as the **whole** value. They work
anywhere in the file except inside `parameters` (only earlier parameters) and `sweep`
(the declared values): `geometry.source` included. They are replaced by
`"<SI value> <SI unit>"`, or a number when dimensionless. Inside an expression
(`{expression: ...}`, `verification.solution`) parameters are bare names:
`"T0 + 5[K/min]*t"`; an error in such an expression shows it with the values
substituted.

A frequency is in Hz: an angular one (rad/s, rpm) is refused there, also as a `$(...)`;
write `$(w/(2*pi))`.

An angle keeps its unit in a calculation: with `a: 30 deg`, `$(2*a)` is an angle, `$(sin(a))` is 0.5 and
`$(a/(1[deg]))` is the number 30. Never convert it (`a*pi/180` is refused), and give a unit to what is
added to it: `$(a + 30[deg])`.

**Names.** `[A-Za-z_][A-Za-z0-9_]*`, at most 64 characters; not `x`, `y`, `z`, `r`,
`t`, `time`, `pi`, a function (`exp`, `if`, `diff`, ...), `and`, `or`, `not`, nor
the name of a field the model solves.

**Overrides.** `omphys validate|run --set 'L=12 cm'` (repeatable; `parameters=` in
the API) gives a parameter another value of the same dimension; parameters built
from it are computed again. `manifest.json` records every parameter used under
`parameters` (`value` in SI, `unit`) and `model.source_sha256`, the SHA-256 of the
model without its `sweep` block.

**Sweeps.** At most 10 000 points. `omphys sweep` validates every point, then solves
each in `<output>/point_<i>/` and writes `sweep.csv` and `sweep.json`; points already
solved for the same model, values and content of the files the model names (geometry,
library materials, data of the couplings) are skipped (`--restart` solves them again);
`--jobs N` runs N points at once, each a serial process. Result names:
`probe.<probe>.<physics>.<field>` (`.x`... for vectors; `.min`, `.max` for lines),
`boundary.<physics>.<quantity>.<boundary>`, `region.<physics>.<quantity>.<region>`,
`total.<physics>.<quantity>` (a region quantity without a region), `field.<physics>.<field>.min|max`,
`mode.<physics>.<n>.frequency|decay_rate|oscillation_frequency|load_factor|effective_mass_<d>|<name>` (`<name>` is what the physics reports of a mode, `<d>` is `x`, `y`
or `z`), `mesh.cells|vertices`. `@<study>.<step>` ends the names of the modes when more than one step gives modes, of the region quantities likewise, of the probes and
boundary quantities when more than one step gives any of them, and of a field when
more than one step solves it.

## What `omphys validate` checks

- Shape: required fields, allowed values, no unknown keys, no repeated keys.
- Parameters and the sweep: names, references (`$name`, `$(...)`), units, overrides
  of the same dimension, swept parameters declared, ranges; the summary prints the
  parameters and the sweep's size.
- Units and bounds of every parameter, against the physics interface.
- The element degree (`discretization.degree`), against the degrees the physics offers;
  the other keys of `discretization` are blocks of the physics' own settings
  (`surface_to_surface` in heat transfer), each checked by the physics at its own key.
- Rules of each physics that involve several conditions or the space, such as
  [surface-to-surface radiation](#surface-to-surface-radiation): never also
  `radiation` on the same boundary, not in 1D; its enclosures are listed in the summary.
- Expressions and tables: syntax, units, variables (coordinates of the model's
  space, fields of the physics, time), what each parameter may depend on, table
  points and coverage; warnings for absolute `[degC]` literals added to
  temperatures.
- Names: regions and boundaries exist; each region has at most one material;
  every region where a physics applies has the material properties it needs.
- Interfaces: `between` names two different declared regions; names are unique
  among regions, boundaries and interfaces; `geometry.source.interfaces` names
  declared interfaces; a condition goes where its type allows: an outer
  boundary or an interface with one side in the physics' regions takes types
  for outer boundaries, an interface with both sides in them takes types for
  interfaces, and an interface with no side in them takes no condition of that
  physics (see [Physics on part of the regions](#physics-on-part-of-the-regions)).
- Fields read across physics: a material table, an expression, a coefficient of
  an `equation` block (`pde`) or a coupling that reads the field of another
  physics lies inside the regions of that physics, and one of the two is on every region or
  both are on the same ones. A density tabulated in temperature is accepted in a solid whose
  steps are all stationary and that has no gravity, even if no physics solves the temperature.
- A physics that solves several fields together (`laminar_flow`: velocity and pressure) is not
  solved in an eigenvalue step, with `linear_solver` other than `direct`, with a `scheme`
  other than `backward_euler` or `bdf2`, with events or state variables, with an
  `antiperiodic` constraint, with any periodic constraint in a `monolithic` group, in a
  co-simulation, in a `monolithic` group where another physics reads the pressure, or with a `couplings` entry that writes into it; each message says what to do.
- In a transient step with such a physics, the others solved together with it have no inertia
  (`dynamics: dynamic`) and no state variable with `coupling: implicit` or a `maximum`; with
  `bdf2`, no state variable, no condition that breaks a field on an interface
  (`thermal_contact`) and no `adaptive` steps either.
- A `cavity_modes` physics with an outer boundary without a condition, in a model that is not 3D, in a step that is not
  `eigenfrequency`, with `normalization: max`, a `damping` or periodic sides, or with a property that depends on anything but
  the coordinates. Losses of its materials give a warning.
- An `electromagnetic_waves` physics with an outer boundary without a condition (the message names
  it), in a model that is not 3D, in a step that is not stationary, with periodic sides, or with a
  property that depends on anything but the coordinates; one with no `current_density` and no `port`
  with an `incident_power`, or with more than one of these; ports with the same number; a boundary with two conditions; a
  `surface_impedance` that is not a good conductor or is thinner than three skin depths. The run also
  refuses a `port` that is not the section of a rectangular guide above its cut-off
  ([ports](../theory/electromagnetic-waves.md#ports-and-s-parameters)).
- A `laminar_flow` whose sources or viscosity read its own fields or a global variable, or whose
  `density` depends on anything but the coordinates.
- A solid with `formulation: mixed` is not solved in a monolithic group with inertia, with a flow
  or with a `linear_solver` other than `direct`, nor periodic or co-simulated; with `incompressible_neo_hookean` a `buckling` step takes no `normalization: stiffness`.
- A `buckling` step solves only physics that offer a geometric stiffness (the solids, and a
  `pde` whose equation or conditions read its field).
- An `eigenfrequency` or `buckling` step of a `pde` takes no `convection` that
  `conservative_convection` does not equal: the operator would not be symmetric. Where a
  coefficient reads the field, or both are different expressions, only the run knows.
- A warning for a `buckling` step of `neo_hookean` in the displacement form with
  `poissons_ratio` of 0.33 or more, or of `saint_venant_kirchhoff` with 0.40 or more
  ([buckling steps](#buckling-steps)).
- A transient step of a `pde` with `mass` needs it on every region of the physics, and takes no
  `storage`; it takes neither `dynamics: quasi_static` nor co-simulation.
- Physics of an eigenvalue step that read a field of another physics are on the same regions
  as it.
- State variables (also the immobile concentration of an `immobile_exchange`) read by another
  physics solved in the same step: both are on the same regions, and in a stationary step the
  equation does not read a value known only after the solve. A later step reads either.
- The rate or the `maximum` of a state variable reads fields solved on the regions of its physics:
  a field of a physics on other regions is refused in a transient step.
- The physics of a co-simulation is one, solved in the step on its own: no coupling into it,
  and no field read from or by another physics of the step.
- `pressure_point` is not given with an `outlet` or a `pressure`, which fix the pressure
  already, nor next to a boundary without a condition (periodic sides are not such), which does
  too. Only the run knows it in an axisymmetric model (the axis takes no condition), of an outer boundary when the flow is on part
  of the regions, and of faces without a name. A fluid in separate parts takes one
  `pressure_point`, in a part whose boundaries all prescribe the velocity; the other such parts
  get a pressure with zero mean.
- Field names given by `field:`: allowed by the physics, a valid expression variable.
- Studies: steps name existing physics; a transient step has initial values
  unless an earlier step solves that physics; an eigenvalue step matches the time
  order of its physics (`eigenfrequency` or `eigenvalue`) and solves each on its own;
  a warning for `coupling:` settings in a step solved by the monolithic strategy,
  which ignores them.
- Couplings and fields read from other physics: see
  [Couplings between physics](#couplings-between-physics).
- Periodic constraints: see [Periodic conditions](#periodic-conditions).
- Probes: either `point` or `line`; coordinates are lengths, as many as the
  space has, `r >= 0` on axisymmetric models; a line has 2 to 1 000 000 points and
  distinct ends. With a primitive or shapes, a probe outside the box around the
  geometry is refused; whether a point is inside the mesh is checked by `omphys run`.
- Places in a CAD, STL, FreeCAD or mesh file (`plane`, `line`, `box`): coordinates are
  lengths with a unit, and two regions or two boundaries never take the same name or place.
  A name that is nowhere in a STEP file is refused; in other files the run finds it.
- Warnings for values that are probably in the wrong unit: a `mesh.max_size` that asks a single
  primitive for more than about 100 million cells, and a transient step with more than
  10 million instants.
- A warning for a pattern of `sweep.results` that no result of the model can match.

Problems inside one part (a condition, a material) are reported with file,
line and field. Cross-reference problems are reported once every part is valid.

Two more checks need the mesh or the result, so the run makes them (ADR 0086):

- A stationary step of heat, bioheat, electric currents, species or `pde` is refused where nothing
  fixes the value of the field in a connected part of the domain: give a value, a convection, a
  reaction or a contact with a part that has one. So is a transient step of a physics that stores
  nothing in time (electric currents, a `pde` without a time derivative), unless a condition there
  may be turned on later, by the time or by an event. For the others, a transient step is a way out
  too.
- The notes of the run say when a result is out of its model: below absolute zero, out of the range
  of its data, a Reynolds number above 2300 in an internal flow, large displacements or strains in
  a linear solid, elements of degree 1 in a solid.

## Verification block (`omphys verify`)

A model may carry a manufactured solution for `omphys verify` (ADR 0026);
`omphys run` ignores the block, `omphys validate` checks it.

```yaml
verification:
  solution: "1[mol/m^3] + 0.5[mol/m^3]*sin(pi*y/1[m])*(x/1[m] + sin(2*x/1[m]))"
  physics: drug        # optional when the model has one physics
  field: concentration # optional when the physics solves one field
  levels: 3            # meshes, the mesh sizes halved at each one; 3 to 6
```

`solution` is an expression (or `{expression: ...}`) in the field's unit that
varies only in space. `mesh.max_size` is required. See
[Verify your own equation](../how-to/verify-your-own-equation.md).

## Material library files

One file per material, at `<library folder>/<id>.yaml` (e.g.
`data/materials/metals/copper.yaml`). Every property must cite a reference and
give `valid_for` (RNF-04). See `data/materials/_template.yaml`; `omphys fluid` writes the
file of a real fluid ([how-to](../how-to/use-real-fluid-properties.md)). Folders searched:
those given with `--materials`, then `materials/` and `data/materials/` next to
the model file and in the current folder, and last the library that comes with Omphys
([its materials](materials.md)). The first file found wins: to change a shipped material, put
a file with the same id in `materials/`, beside the model. The run's `manifest.json` says under
`library_materials` which file each one came from, with its SHA-256.
