# Model file: physics and conditions

The `physics` block (regions, fields, degree, options, parameters, bodies) and the conditions that
join surfaces: interfaces between regions, radiation from surface to surface and periodic sides.
The conditions and sources of each physics are in the schema (`omphys schema --modules`).
The other keys are in the [overview of the model file](model-file.md).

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
([Couplings between physics](model-couplings.md#couplings-between-physics)): A then B for
`A → B`, a coupled group for a reversible reaction. Example:
`examples/species/consecutive_reactions`; theory in
[Species transport](../theory/species-transport.md#several-species).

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
  straight unless you ask for [curved cells](model-mesh.md#curved-cells).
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
| `solid_mechanics`, `solid_mechanics_plane_stress` | `pressure_direction` | `automatic` (default: `follows_surface`, with a note), `fixed`, `follows_surface`: what a `pressure` does as the surface turns, in [buckling steps](model-studies.md#buckling-steps) and prestressed modes of `linear_elastic` (ADR 0081). On a hyperelastic solid it always follows the surface |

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
an expression or a table (see [Values that vary](model-materials.md#values-that-vary-expressions-and-tables)).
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

## Temperature of the materials

`material_temperature` is the temperature at which a physics reads the material tables, in a model that does not
calculate the temperature: 20 °C if it is left out. See
[Tables in the temperature without a thermal physics](model-materials.md#tables-in-the-temperature-without-a-thermal-physics).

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

## Totals on a boundary

Where the total is known, and not the value per unit area, give the total. Omphys divides it by the
area of the boundaries, which it measures on the mesh (ADR 0092):

| Physics | Condition | Parameters | Instead of |
| --- | --- | --- | --- |
| `heat_transfer`, `bioheat` | `total_power` | `power` (W), positive into the body | `heat_flux` |
| `electric_currents` | `total_current` | `current` (A), positive into the body | `normal_current_density` |
| `solid_mechanics`, `solid_mechanics_plane_stress` | `total_force` | `force_x`, `force_y`, `force_z`, `force_r` (N), at least one | `traction` |

```yaml
boundary_conditions:
  - {type: total_force, boundaries: [pad_left, pad_right], force_z: -100 N}
```

- **Several boundaries share one total**, by area: above, 100 N over the two pads together, not
  100 N on each. For a total on each, write one condition per boundary.
- **It is spread evenly**: the same flux, current density or traction at every point. For a load that
  varies along the face, use the condition per unit area with an expression.
- **The area is the one modelled.** In `2d_axisymmetric` it is that of the whole circle. With a
  symmetry plane, give the part of the total that enters the half or quarter that is modelled.
- **In plane `2d` the total is per metre of depth**, as the totals in the results: for 100 N on a plate
  5 mm thick, write `force_y: 20 kN`, or `$(100[N] * 1[m] / thickness)` with a model parameter. In `1d` it
  is per square metre of section.
- It may vary in time (`{expression: "10[W/s] * t"}`), but not in space nor with a field.
- `total_current` is not an electrode at one potential: the current density is uniform and the
  potential may vary over the face. Near a good conductor that is fed there the two differ. For an
  electrode, prescribe `electric_potential` and read its `current` in the results.
- `total_force` is over the area before the body deforms and keeps its direction, as a
  `traction` does, also with large displacements. `force_r` is the outward push added up around the
  axis, not a net force, as the `reaction_force_r` of the results.
- A boundary cannot have the total and the value per unit area at once; a boundary on the axis of
  revolution has no area, and the run refuses it.

The run's notes say the area used. To read the total that crosses a boundary, no condition is needed:
see [Boundary quantities](../how-to/run-a-model.md#boundary-quantities).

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
  step. A [`joule_heating` coupling](model-couplings.md#couplings-between-physics) puts it into the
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
[probe](model-results.md#probes) on the conductor's surface at every instant. `omphys validate` refuses, at the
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
  (`angle`, with a unit, counter-clockwise about the axis, or `{expression: 2*pi/n}`, of the
  parameters, in rad; `center`, lengths;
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
- [Curved cells](model-mesh.md#curved-cells) need the same nodes on the two sides: sides that would be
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
- **Coupled physics** ([`coupling_strategy: segregated`](model-couplings.md#couplings-between-physics)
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
