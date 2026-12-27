# ADR 0020: Conditions and quantities on internal faces are declared as oriented interfaces between two regions; a jumping field comes later, on sub-meshes

- **Status:** Accepted (Jânio, 2026-12-08), with the answers to the questions below
- **Date:** 2026-12-08
- **Note (2026-12-24):** the partitioner is SCOTCH with one thread per process
  (`common.cell_partitioner`), still with `GhostMode.shared_facet`. With its default,
  ParMETIS, dolfinx 0.11 loses one MPI communicator per mesh, by sends it never completes
  (corrected in dolfinx 0.12, FEniCS/dolfinx#4328). A dolfinx built without SCOTCH keeps its
  default.

## Context

Every condition and every boundary quantity today lives on the **outer**
surface of the domain. Models with several regions (the layered plate, the
reference-solution benchmark with a copper block in a steel plate, the electrodes of the
Petri dish in ADR 0018) need things on the faces **between** regions:

- **Thermal contact resistance** between two solids pressed together: the
  heat flux is continuous but the temperature jumps,
  `-k∇T·n = h_c (T_a - T_b)` with `h_c = 1/R_c`.
- **Surface heat source on an interface**: a heater film, friction, a
  reaction at a membrane; the temperature is continuous and the flux jumps,
  `[-k∇T·n] = q_s`.
- **Heat flow through an interface**: how much of the 20 W of the reference
  benchmark goes from the copper into the steel; nothing changes in the
  equations, only a measurement.
- **Later:** electrical contact resistance (same jump, for the potential,
  with the Joule heat of the contact deposited on the interface, ADR 0018),
  thin layers (a resistive layer is a contact resistance `R_c = d/k`; a
  conductive foil or coating adds in-plane conduction along the interface),
  fixed values on an internal surface (a thermostat plate inside a block),
  conjugate heat transfer once a fluid exists.

What the code does today:

- `Boundary` (domain) already says it "may lie on the outer surface or
  between two regions", but carries only a name and a tag; nothing records
  which regions it separates.
- `BoundaryConditionKind` has Dirichlet, Neumann and Robin, and its docstring
  defers "contact between regions" to the physics that need it.
- The CAD mesher (`infrastructure/gmsh/cad.py`) refuses a boundary that takes
  a face shared by two solids; the `.msh` reader (`meshfile.py`,
  `_check_outer`) refuses a boundary group with facets between two cells
  (checked on the distributed mesh). Gmsh primitives are a single region, so
  they have no internal faces at all.
- `FenicsxContext` offers `dx(regions)` and `ds(boundaries)` (exterior-facet
  measure over the facet `MeshTags`), both weighted by `2πr` on axisymmetric
  models (`WeightedMeasure`). There is no interior-facet measure `dS`.
- `boundary_quantities` integrates module integrands with `context.ds`, and
  `BoundaryReaction` (`infrastructure/fenicsx/reaction.py`) computes the
  consistent outflow from the residual: prescribed flows by exterior facet,
  reactions at fixed DOFs. Both assume the boundary is outer.
- The mesh is distributed by `gmshio.model_to_mesh` with dolfinx's default
  partitioner, which does not ghost the cells across process boundaries.
- ADR 0014 (CAD) and ADR 0018 (coupling, "Out of scope") both postponed
  interior faces to "a later decision on interior-facet integrals". This is
  that decision.

The forces are the usual ones: the domain stays pure Python and validates
early (RNF-11, `omphys validate` without the FEM engine); same results on any
number of MPI processes (RF-24); the core stays physics-agnostic (rule 2);
every new term needs MMS and an analytical case (rule 6); the YAML stays
`schema_version: 1` (additions only).

### Two different problems

Conditions on internal faces split into two classes with very different cost:

1. **The field stays continuous** across the interface: surface sources,
   in-plane conduction of a thin conductive layer, a fixed value on an
   internal surface, and every measurement. The current continuous Lagrange
   space already represents these; they need only interior-facet integrals
   (`dS`), facet tags on interior facets and the right ghosting.
2. **The field jumps** across the interface: contact resistance (thermal,
   electrical), a thin resistive layer. A single continuous space cannot
   represent a jump, whatever the weak form: the space itself must be broken
   along the interface.

The decision handles the first class completely and fixes the model-file and
domain shape for the second, whose implementation needs a spike first.

## Options

### Y. How a model file declares an internal face

- **Y1. As a plain boundary; the mesher finds out it is internal.** No new
  key: `boundaries: [joint]` and a selector in `geometry.source`. Simple, but
  `omphys validate` cannot know the face is internal (it does not read the
  source, ADR 0014), so a contact condition on an outer face, or convection
  on an internal one, is found only when running; and there is no
  orientation (which side is "from").
- **Y2. A separate `interfaces` mapping in `geometry`, each `between` two
  regions** (recommended). The domain knows at validation time that the face
  is internal, which regions it separates and in which order; the order
  gives the orientation. The facets default to every facet shared by cells
  of the two regions, so most models need no selector at all; a selector in
  `geometry.source` may restrict them.
- **Y3. Interfaces with their own conditions section**
  (`interface_conditions:` next to `boundary_conditions:`). Explicit, but
  doubles the schema, the validation and the formulation loop for what is,
  to the user and in commercial multiphysics suites, a boundary condition on an interior boundary.

### D. Domain model

- **D1. `Boundary` gains optional `sides: tuple[Identifier, Identifier]`**
  (recommended). An interface is a boundary with sides; conditions keep
  referring to it in `boundaries:`; names stay one namespace (regions,
  boundaries and interfaces never share a name). `Boundary.is_interface`.
- **D2. A new `Interface` entity next to `Boundary`.** Cleaner types, but
  every place that takes "a boundary name" (conditions, quantities, the
  manifest, `ProblemPath`) would take a union.

### P. Which conditions may go where

- **P1. Every condition type declares where it may be applied**
  (recommended): `BoundaryConditionType.placement`, one of `outer`
  (default, so every existing type keeps its meaning), `interface` or
  `any`. Heat: `temperature` → `any`; `heat_flux`, `convection`,
  `radiation` → `outer`; new `surface_heat_source` and `thermal_contact` →
  `interface`.
- **P2. Let the formulation refuse at run time.** Late, and every module
  would repeat the check.

A new `BoundaryConditionKind.CONTACT` marks conditions that **break the
field** along the interface (flux continuous, proportional to the jump).
Surface sources are `NEUMANN` on an interface (they prescribe the jump of
the flux), a fixed value is `DIRICHLET`.

### F. Facet tags in FEniCSx

- **F1. Interface tags in the same facet `MeshTags` as the boundaries**
  (recommended). A facet is either exterior or interior, a tag is unique, so
  one `MeshTags` serves `ds` and `dS`; `ds(tag)` of an interior tag would
  integrate nothing, which validation rules out. The tag numbering continues
  after the boundaries (`MeshedGeometry.boundary_tags` holds both, or gains
  `interface_tags`: an implementation detail).
- **F2. A second `MeshTags` for interior facets.** No gain: two objects to
  keep consistent, two `subdomain_data`.

### O. Orientation (which side is `+`)

UFL's `'+'` and `'-'` restrictions are arbitrary per facet in dolfinx (they
follow the local cell order). A formulation must be able to say "the side of
the first region".

- **O1. Ordered integration entities** (recommended). The context builds the
  interior-facet integration data of each interface itself, as
  `(cell, local facet)` pairs with the cell of the **first** region first, and
  passes them as `subdomain_data` of the `dS` measure; then `'+'` is always
  the first region and `n('+')` points from the first region into the second.
  dolfinx supports explicit integration entities for interior facets; this
  must be confirmed on dolfinx 0.11 in the first PR.
- **O2. A DG0 side indicator.** `χ` = 1 on cells of the first region:
  `f_first = χ('+') f('+') + χ('-') f('-')`. Always works, but every
  formulation term gets longer and slower to compile. Kept as the fallback.

### G. MPI ghosting

An interior facet integral needs both cells of the facet on the process that
integrates it. With the default partitioner a facet on a process boundary
has one cell on each process, and its integral would be lost or wrong.

- **G1. Always partition with `GhostMode.shared_facet`** (recommended):
  `create_cell_partitioner(GhostMode.shared_facet)` passed to
  `model_to_mesh` for every model. One code path; the cost is one layer of
  ghost cells. Results do not change; manifest counts are global already.
- **G2. Only when the model has interfaces.** Saves the ghost layer on
  models without interfaces, at the price of two partitioning paths and of
  tests that cover only one of them per model.

### J. A field that jumps (contact resistance)

The interface term itself is simple and symmetric:
`∫_Γ h_c (T_a - T_b)(v_a - v_b) dS`. What differs is how to get a `T` with
two values on `Γ`.

- **J1. A thin meshed layer (no code).** Model the contact as a real region
  of thickness `d` with `k = d/R_c`. Works today; but thin layers need many
  elements or bad aspect ratios, the geometry changes with the resistance,
  and a CAD file rarely has the layer. Kept as a documented workaround and
  as the **cross-check** of the jump formulation (`d → 0`).
- **J2. Sub-meshes per side and a block system** (recommended, after a
  spike). The regions are grouped into *continuity groups* (regions
  connected without crossing a `CONTACT` interface); each group gets a
  sub-mesh (`dolfinx.mesh.create_submesh`) and its own Lagrange space; the
  interface term is an interior-facet integral of the parent mesh whose `'+'`
  and `'-'` coefficients live on different sub-meshes, assembled with
  `entity_maps` into a block system. No wasted DOFs, exact jump, any number
  of interfaces, the same degree per field, and the **same block machinery
  the monolithic coupling of ADR 0018 (option A, block system) needs**.
  Costs: dolfinx mixed-domain assembly (present in 0.10/0.11, but young:
  needs a spike), and the backend must handle a physics with several spaces
  (Dirichlet per block, θ scheme and Newton on blocks, outputs, reactions).
- **J3. Two fields on the whole parent mesh.** A mixed element `(T_a, T_b)`
  on every cell; `T_a` is used in region `a`, `T_b` in `b`, and the DOFs of
  each field outside its side are fixed to zero. Plain dolfinx, no
  sub-meshes, `dS` as in class 1. But it doubles the system (half of it
  identity rows), needs one field per continuity group (N fields for N
  groups), and the output must stitch the fields. A prototype or fallback,
  not a design.
- **J4. Discontinuous Galerkin everywhere** (symmetric interior penalty),
  with the contact term on `Γ` and the penalty on every other interior
  facet. The jump is natural and any interface works, but the system grows
  several times (P1 in 3D: about 5 to 6 times the DOFs), a penalty parameter
  appears, and Dirichlet conditions, reactions and outputs change for every
  model. Out of proportion for one interface.
- **J5. Nitsche or penalty on the existing continuous space.** Not an
  option on its own: Nitsche couples the sides of a space that is *already*
  broken; on a continuous space there is no jump to penalise. It matters
  inside J2–J4 for the limit `R_c → 0`, where the `h_c` term makes the matrix
  ill-conditioned; a Robin–Nitsche blend (Juntunen and Stenberg) is a later
  refinement. Until then, perfect contact is "no condition".
- **J6. Duplicated nodes and node-to-node coupling** (a crack in the mesh,
  e.g. Gmsh's `Crack` plugin, with pairs of facing nodes coupled by a
  lumped `h_c A_i`). One continuous space on a cut mesh, but the pairing is
  outside UFL (custom assembly), breaks for P2 and is awkward under MPI
  (pairs on different processes). No.

## Decision

Adopt **Y2 + D1 + P1 + F1 + O1 (fallback O2) + G1** now, and **J2** for
fields that jump, after a spike that confirms dolfinx 0.11 assembles
interior-facet integrals across sub-meshes (fallback J3).

### 1. The model file

```yaml
geometry:
  space: 3d
  regions: [plate, block]
  boundaries: [cold, top]
  interfaces:                        # internal faces, each between two regions
    joint:
      between: [block, plate]        # order = orientation: normal from block into plate
  source:
    cad: plate.step
    boundaries:
      cold: {plane: {x: 100 mm}}
      top: {plane: {z: 10 mm}}
    interfaces:                      # optional: restrict to some of the shared faces
      joint: {box: [[0 mm, 0 mm, 0 mm], [20 mm, 20 mm, 10 mm]]}

physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: cold, temperature: 20 degC}
      - {type: convection, boundaries: top, heat_transfer_coefficient: 25 W/(m^2*K),
         external_temperature: 20 degC}
      - {type: surface_heat_source, boundaries: joint, heat_flux: 500 W/m^2}       # class 1
      # - {type: thermal_contact, boundaries: joint,
      #    contact_resistance: 2e-4 m^2*K/W}                                         # class 2
```

- `interfaces` is a mapping, like `physics` and `studies`; each entry has
  `between: [first, second]`, two different declared regions. An interface
  with no condition is **perfect contact** (field and flux continuous) and is
  still measured: `heat_flow` through `joint`, from `block` into `plate`.
- Conditions refer to interfaces in `boundaries:`, as to outer boundaries;
  names are one namespace.
- **Selection of the facets.** By default, every facet shared by a cell of
  `first` and a cell of `second` (computed on the mesh, so the same for every
  geometry source). `geometry.source.interfaces` may restrict the set: CAD
  `plane`/`box` (as for boundaries), `.msh` physical group names. A selected
  facet must still lie between the two named regions.
- `boundaries` keeps meaning **outer** faces; a boundary selector that takes
  internal faces stays an error, whose message now says "declare it under
  `geometry.interfaces`".

### 2. Domain (pure Python)

- `Boundary.sides: tuple[Identifier, Identifier] | None` (`None`: outer
  boundary); `Boundary.is_interface`; `Geometry.interfaces` and
  `interface_names` for convenience. The DTO builds interfaces from
  `geometry.interfaces`.
- `BoundaryConditionType.placement: Placement = Placement.OUTER`
  (`OUTER`, `INTERFACE`, `ANY`), and `BoundaryConditionKind.CONTACT` with
  `breaks_field = True`.
- `PhysicsInterface` gains nothing else; the heat module declares
  `surface_heat_source` (`NEUMANN`, `INTERFACE`, `heat_flux` in W/m², the
  power deposited per unit area) and, in phase 2 below, `thermal_contact`
  (`CONTACT`, `INTERFACE`, `contact_resistance` in m²·K/W, > 0).

**Validation** (in `Geometry`, `PhysicsSetup` and `SimulationModel`, so
`omphys validate` reports it with file, line and field):

1. An interface's `between` names two different declared regions; two
   interfaces may not have the same pair unless the source restricts both
   (otherwise they would be the same facets).
2. Region, boundary and interface names are unique together.
3. A condition's placement matches its boundaries: `OUTER` types only on
   outer boundaries, `INTERFACE` types only on interfaces.
4. Per physics and interface: at most one `CONTACT` condition; a `CONTACT`
   condition excludes `DIRICHLET` and (until the author decides, question 4)
   `NEUMANN` on the same interface; the existing rules (one essential
   condition per face, a type once per face) hold as they are.
5. Both sides of an interface with a condition must be in the physics'
   regions (today every physics covers the whole domain, so this only
   matters once sub-domains exist: an interface with the physics on one side
   only is an outer boundary for it).
6. Expressions in interface parameters may use coordinates and `t`; a
   dependence on the field (e.g. `h_c(T)`) is refused until question 5 is
   answered (which `T`: one side, or the mean).
7. At run time, after distribution and on every process (as `_check_outer`
   does today): an interface has at least one facet; every facet lies
   between a cell of each of its regions; no facet is in two interfaces or in
   an interface and a boundary. Errors are raised on every rank.

### 3. Infrastructure (FEniCSx)

- **Meshers.** `common.to_dolfinx` partitions with `GhostMode.shared_facet`
  (G1). After distribution, a shared step computes, for each interface, the
  facets between its two regions from the cell tags (facet-to-cell
  connectivity), intersects them with the source's selection if any (CAD
  faces and `.msh` groups become facet tags first, as boundaries do) and
  rebuilds the facet `MeshTags` with boundaries and interfaces (F1). The
  mapping report gains `interfaces` (selector, regions, facet count, area).
  `omphys cad` already lists faces; it marks those between two solids with
  the names of both.
- **Context.** `dS(interfaces)`: interior-facet measure on the ordered
  integration entities of O1 (first region = `'+'`), weighted by `2πr` on
  axisymmetric models. `r` is continuous, so `r('+') = r('-')`; the weight is
  restricted explicitly to `'+'` to be safe with UFL's restriction rules.
  Also `interface_normal(name)` (= `n('+')`, from first into second),
  `interface_dofs(space, names)` (for a fixed value on an internal surface:
  `locate_dofs_topological` on the interface facets works as for outer
  ones), and `interface_sides(name)`.
- **Heat, class 1.** `surface_heat_source`: `-q_s v('+') dS` (`v` is
  continuous, so either side); `temperature` on an interface:
  `context.dirichlet` with interface facets.
- **Quantities.** Interfaces join `boundary_quantities`:
  - A `BoundaryIntegrand` on an interface is integrated with `dS` and must
    be restricted by the module (e.g. `-k('+') ∇T('+')·n('+')`, the
    gradient flow out of the first region; order p, not conservative).
  - A `BoundaryReaction` on an interface gives the **consistent flow from the
    first region into the second**: the residual restricted to the cells of
    the first region (its `dx` part plus its exterior-facet terms) tested
    with the discrete function equal to 1 at the DOFs of the interface and 0
    elsewhere, with the opposite sign (outflow). With a surface source,
    flow into the second region = flow out of the first + `∫ q_s`. This
    extends `reaction.py` (shared DOFs where an interface meets a fixed outer
    boundary follow the same attribution rules), keeps the energy balance
    exact and needs no orientation trick (cells are selected by region).
  - The manifest records the orientation: `{"interface": "joint", "from":
    "block", "to": "plate"}` next to the value.
- **Class 2 (J2), after the spike.** A physics whose setup has a `CONTACT`
  condition is solved on one sub-mesh per continuity group, one space per
  group, assembled as a block system (`entity_maps` from parent to
  sub-meshes); the contact term is
  `h_c (T_a('+') - T_b('-')) (v_a('+') - v_b('-')) dS` with `'+'` on the
  first region (O1). The formulation contract grows one method, roughly
  `spaces(context, setup)` returning the spaces per group, and
  `FenicsxContext` maps regions to groups; formulations that do not declare
  `CONTACT` types never see it. Output: one field per group written on the
  parent mesh as a DG-per-group (broken) Lagrange function, so XDMF/VTX show
  the jump; `FieldSummary` over all groups. The consistent interface flow is
  then simply `∫ h_c (T_a - T_b) dS`.

### 4. Relation to other decisions

- **ADR 0013:** `dS`, `interface_*` and the interface side of
  `boundary_quantities` are additions to the context and contract (notes in
  0013). The block spaces of J2 are a larger extension and get a note there
  too when they land.
- **ADR 0014:** the internal-face error stays for `boundaries` and gains a
  pointer to `interfaces`; `geometry.source.interfaces` is new.
- **ADR 0018:** an electrical contact resistance is `CONTACT` for the
  potential; its Joule heat `(V_a - V_b)²/ρ_c` is a surface source of the
  heat physics on the same interface (a coupling term with `dS`, which this
  ADR makes possible). The block system of J2 and the monolithic block
  system of ADR 0018 should be the same code (question 3).
- **Physics on sub-domains** (pending ADR, ADR 0018 question 4) reuses the
  sub-mesh machinery of J2 and the rule 5 above.

### 5. Notes from the implementation

- **PR 1, domain (2026-12-08).** Rule 1's "unless the source restricts both" needs
  the domain to know about the restriction without reading `geometry.source`
  (ADR 0014): `Boundary` carries `restricted: bool` (interfaces only), set by the
  DTO when `geometry.source.interfaces` names the interface. Rule 6 reads
  "dependence on the field" as any solved field (`Dependence.FIELD`). Until
  the meshers separate interfaces from outer boundaries (PR 2), `omphys run`
  refuses a model with interfaces before meshing.

- **PR 2, meshes (2026-12-08).** Every mesher distributes with
  `GhostMode.shared_facet` (all models, answer 8); `common.tag_interfaces` runs
  after distribution (and after the unit scaling of `.msh` files), finds the
  facets between the two regions from the cell tags, intersects them with the
  source's selection, applies rule 7 on every rank (an interface without
  facets, a selected facet not between the two regions, a facet in two
  interfaces, an interior facet with one local cell) and rebuilds the facet
  tags. Interface tags follow the outer-boundary tags and travel in
  `MeshedGeometry.interface_tags`, apart from `boundary_tags`, so the solver
  sees no interface until PR 3. Selectors: CAD `plane`/`box`/names, STL
  `plane`/`box`, `.msh` physical groups; a `.msh` entity in both a boundary
  and an interface group is refused (Gmsh keeps one tag per facet). The
  selection stays at CAD-face granularity: a box takes whole CAD faces.
  `omphys cad` marks faces between two solids with both names. Primitives are
  single regions, so they have no interface until `layers` (answer 6).

- **PR 2b, interval layers (2026-12-08).** `geometry.source.layers` on the
  `interval` primitive replaces `size` (exactly one of the two): every
  declared region once, in the order of `geometry.regions` (their order along
  x from the origin), each a positive length. The segments are OCC lines that
  share their end points, so the mesh is conforming without a fragment; one
  physical group per region, `xmin`/`xmax` as before, and the interfaces come
  from `common.tag_interfaces` (one facet, a point, per pair of consecutive
  layers, serial and MPI); layers that do not touch fail with its "share no
  facet" error. `geometry.source.interfaces` is refused for primitives (a
  primitive interface is always all the shared facets). The `sides` check now
  compares with the outer boundaries only, so a primitive model may declare
  interfaces. No mapping report for primitives: the interfaces entry from
  `tag_interfaces` is the only one.

- **PR 3, context and heat (2026-12-08).** `FenicsxContext.dS(interfaces)`
  builds one `subdomain_data` for every interface (UFL takes one per integral
  type in a form) from `compute_integration_domains`, with the pairs of each
  facet swapped so that the first region is `'+'` (O1); the axisymmetric weight
  is `2 pi r('+')`. `interface_normal`, `interface_sides`, `interface_tag` and
  `facet_tag` (outer boundary or interface) are new; `boundary_dofs` takes
  either, so `temperature` works on interfaces. `boundary_tag`/`ds` stay outer
  only, so a `ds` on an interface cannot integrate nothing in silence. Heat:
  `surface_heat_source` is `q_s v('+') dS` on the right-hand side.
  `omphys run` refuses only `CONTACT` conditions now. Measured: the axisymmetric
  weight on `dS` and a fixed value on an interface (both were "not measured"
  below). Still open for PR 4: interface quantities.
- **PR 4, interface flows (2026-12-08).** `reaction.interface_reactions`: for
  each side, `-R(u_h; chi phi)` over the cell and exterior-facet integrals,
  with `chi` the DG0 indicator of the region and `phi` 1 at the interface
  DOFs. Two manifest entries per interface (`from`, `to`), not one: with a
  surface source the sides differ by `∫ q_s`. Where the interface meets a face
  at fixed temperature, those nodes are left out of `phi` (their residual is
  that face's reaction; keeping them put an O(h) error of 33 % (P2) to 98 % (P1) of the
  sum in the 2D MMS), unless the whole interface is fixed. Measured: wall
  exact to 1e-9, MMS orders P1 1.95 and P2 4.2, MPI equal. Gradient-type
  `BoundaryIntegrand`s on interfaces are not evaluated (no module asks for
  one).
- **Reference-solution benchmark, copper → steel (2026-12-08).**
  `benchmarks/validation/heat_interface_reference` (the `heat_plate_reference` problem with
  `joint` between copper and steel). The reference value is the copper's energy balance
  (source − convective flow through its top face − storage), stationary and at 299.5 s,
  on the reference's finest mesh (its mesh spread 6.7e-5 and 1.0e-4 W). Omphys P2
  2 mm: +3.4e-5 and −3.9e-5 W, within that spread; P2 4 mm +1.3e-4 W; P1 converges
  (1.6e-3 → 2.4e-4 W); `mpirun -n 2` equal to 1e-11 W. The reference's own surface integral of
  the gradient flux on the two faces is 2.5 % high (copper side) and 1.1 % low (steel side)
  even on its finest mesh, as the gradient flow of Omphys here: the consistent flow is the
  one to publish.

- **Feasibility on dolfinx 0.11 (2026-12-08, standalone prototypes, WSL, P1/P2, 2D/3D,
  serial and 2–4 processes, one partition with every interface facet on a process
  boundary).** Interface facets from the cell tags: counts exact (612/612 in 3D),
  and a Gmsh physical group on an internal surface arrives as interior facet tags.
  O1 works: with ordered entities `∫ n('+')·e_x dS / area = 1.000` everywhere; without
  them the sign is arbitrary (measured −1, +1, −0.917, +0.25, 0), so O2 is not needed.
  **G1 is mandatory, not a choice:** without `shared_facet`, interface facets on a
  process boundary are dropped silently (L2 error 4e-2 to 1e-1 instead of 1e-16,
  interface flow −0.33 to −0.75 instead of −1); with it, results equal serial, at
  +4 % to +9 % cells per process. Rule 7 gains: refuse an interface facet with one
  local cell. Surface source on the 1D composite wall exact to round-off (P1, P2);
  MMS L2 rates p+1. Gradient flow converges at order p; the consistent (residual)
  flow at ≥ 2p (3D P2: 3.9e-5 → 1.4e-8): publish the consistent one. Reference
  benchmark, copper → steel: **19.333172 W** (P2, 2 mm, consistent), balance closed to
  1e-11 W serial and MPI; the gradient flow is off by 4–12 % (re-entrant edge); the
  reference side still needs the surface integral over the block faces. J2 spike
  (sub-meshes, `entity_maps`, block system) assembles and solves without
  workarounds: linear jump exact, MMS p+1, interface flow 2.6e-5 → 9.3e-9 (3D P2),
  MPI equal to serial; J2 confirmed, J3 dropped, so PR 5 reduces to this note. Not
  measured: axisymmetric weight on `dS`, fixed value on an internal surface, DOF
  attribution where an interface meets a fixed face, Newton/θ on blocks, R_c → 0.

- **PR 6, contact resistance, stationary linear (2026-12-09).** `thermal_contact`
  (`CONTACT`, `INTERFACE`, `contact_resistance` in m²·K/W, > 0 through the new
  `ParameterSpec.exclusive_minimum`, may vary in space and time). Continuity groups:
  `domain.geometry.continuity_groups` (connected components of the regions that share a
  face off the contact interfaces, union-find) and `check_contact_separates` (a contact
  whose regions are also joined, directly through faces a selector left out or around
  through a third region, is refused at run time, naming the group); the joined pairs come
  from the mesh (interior facets whose two cells have different regions and are not on a
  contact interface, gathered over the processes). No block machinery of ADR 0018 phase 3
  existed, so the generic part lives in core, `infrastructure/fenicsx/blocks.py`, written
  to be that machinery: `BrokenField` (one `create_submesh` per group, ghosts included;
  parent facet tags carried to each sub-mesh by local facet index; entity maps),
  `GroupContext` (the formulation's `stationary` runs once per group: `function_space` on
  the sub-mesh, `dx` over the group's regions, `ds` over its exterior facets with one
  explicit subdomain id per boundary and group, `boundary_dofs` on the sub-mesh),
  `split_blocks` (the coupling form split by zeroing the other arguments), and
  `contact_flows`. Every form is integrated on the **parent** mesh (dolfinx 0.11 compiles
  one integration domain per form, so the group terms could not stay on the sub-meshes);
  a measured trap: integrating over parent entities that are not in a sub-mesh does not
  skip them (a `ds` over a boundary crossing two groups returned 0.75 instead of 0.5), so
  each group needs its own entities. Contract (note in ADR 0013): `context.function_space`,
  `context.form`, and the optional `contact(context, setup, spaces)`; heat's term is
  `h_c (T_a('+') - T_b('-')) (v_a('+') - v_b('-')) dS`. Solve: `LinearProblem` with the
  blocks, `kind="mpi"` (one PETSc matrix, so MUMPS and CG/GAMG work unchanged); a transient
  step with contact is refused by `omphys run` (with the study), nonlinear terms by the
  backend (PR 7). **Output:** XDMF holds one continuous field per file, so with `xdmf`
  each group goes to `<stem>_<first region>.xdmf` on its sub-mesh (and `.bp` for P2/P3);
  with `vtk`, one `<stem>.pvd` on the whole mesh as discontinuous Lagrange of the geometry
  degree. Probes, the table monitor and the field summary use the field interpolated into
  DG of the same degree on the parent mesh (lossless). **Flows:** outer boundaries and the
  interfaces inside a group from each group's row of the residual (`reaction.py` now
  compiles through `context.form` and takes the context's `ds` data); a contact interface
  from the coupling term at the solution, tested with 1 on one side (`∫ h_c (T_a - T_b)`,
  opposite values for the two sides). **Measured** (`test_heat_contact.py`, serial and
  `mpirun -n 2` identical): 1D copper/steel wall, `R_c = 2 K·cm²/W`: temperatures to
  6e-13 K (P1) and 3e-12 K (P2), jump `q R_c` = 13.559322034 K to 2e-14 relative, flows
  (outer and both sides of the contact) to 3e-14, both orders of `between`; three layers
  with one contact and one perfect interface (groups `{a}`, `{b, c}`) exact to 1e-9; 2D MMS
  with a jump (k 1 and 3, `R_c = 0.5`): L2 P1 0.339, 0.0844 (h = 1/16, 1/32) rates 2.03,
  2.00; P2 rates 2.98, 3.11; flow through the contact P1 order 2.3-2.5, P2 3.9-4.5 (≥ 2p);
  thin layer (J1, `k = d/R_c`, d = 0.08 → 0.01, P2): probes 0.1 m from the joint converge
  to the jump solution at order **2.0** (the in-plane conduction of the layer is O(d²);
  the net flow is the same for every d, the mean field being 1D). Not done: transient and
  Newton on blocks (PR 7), `R_c → 0` (J5), axisymmetric contact (the forms are the same, not
  measured), a contact check against the reference code.

- **PR 7, broken fields in transient and nonlinear problems (2026-12-09).** The steppers of
  `transient.py` (`ThetaStepper`, `NewtonThetaStepper`, the adaptive march) and
  `NewtonSolver` (with its continuation) take a block system: `blocks.BlockForms`
  (`a[i][j]`, `L[i]`, the sub-meshes' entity maps, the parent mesh and each group's `dx`),
  lists of masses, storages and nonlinear terms (one per group, built by the formulation
  with the group's context and function), and the list of the groups' functions as the
  state. Matrices and vectors stay single PETSc objects (`kind="mpi"`), so the linear θ
  scheme still factorises once per step size, MUMPS and CG/GAMG are unchanged, Newton's
  line search, guess-free tolerance and pseudo-transient continuation (mass term over each
  group's cells) work as before, and the adaptive step measures its error over every group.
  A continuous field goes through the same code as a block of one (single forms, no entity
  maps). A coupling that uses `context.time` (`R_c(t)`) is moved into Newton's residual in a
  transient step, because the linear scheme reuses its matrix. The flow through a contact
  is now taken from each group's residual (its interior-facet terms on the interface,
  tested with 1), so in a transient it refers to `t_n + θ Δt` like the outer flows. The
  start of a step after a step with contact is the previous broken field restricted to each
  group's cells. Output, probes and the table monitor follow every instant. A fix on the
  way: an expression in time for a Dirichlet value on a sub-mesh space was frozen at the
  time it was compiled (`_compiled` made a constant on the sub-mesh); those constants now
  follow `context.time` in `update`. `omphys run` no longer refuses contact in transient
  steps; still refused, with a message: a quasi-static physics with contact.
  **Measured** (`test_heat_contact_transient.py`, serial and `mpirun -n 2`): MMS in time,
  1D, k 1 and 2 W/(m·K), ρc_p 1 and 2 J/(m³·K), `R_c = 0.05`, solution linear in x with the
  jump `R_c q(t)` (so P1 is exact in space): L2 error at t = 2 s for Δt = 0.2, 0.1, 0.05,
  0.025 s, backward Euler 1.27e-1, 6.33e-2, 3.16e-2, 1.58e-2 (orders 1.005, 1.004, 1.002),
  Crank-Nicolson 1.45e-3, 3.60e-4, 9.00e-5, 2.25e-5 (2.005, 2.001, 2.000); the same errors
  when `R_c` is written to depend on time (Newton path). Copper/steel wall from 300 K to
  3000 s: backward Euler (60 steps) ends at the stationary solution to 1e-12 K and the
  contact flow to 3e-14; Crank-Nicolson adaptive (tolerance 1e-6, P2; 224 steps, 9 rejected)
  to 7e-8 K. `R_c(t) = 2e-4 + 1e-2 exp(-t/100 s)`: the same end state to 1e-6 K. Nonlinear,
  k(T) linear in T (10 to 30 W/(m·K)) on 5 cm, contact 1e-3, 2 cm of steel radiating
  (ε = 0.8) to 300 K, from 600 K: Kirchhoff and the radiation balance give q =
  4820.245734 W/m²; P1 and P2 at the nodes to 1e-12 and 5e-12 K, the flows (outer, both
  sides of the contact) to 5e-14, 5 Newton iterations, line search only; the same wall as a
  transient with a tabulated c_p (enthalpy form) to 4000 s ends there to 3e-12 K; the
  continuation reproducer of `test_heat_newton_continuation.py` (1D, cut by a contact of
  1e-4) fails plain Newton from 10 K and reaches the Kirchhoff solution with the jump
  through the continuation on the block system.
  Axisymmetric (J2 forms unchanged, now measured): shells r = 0.1-0.2-0.3 m, k 50 and
  5 W/(m·K), `R_c = 1e-3` at r = 0.2 m, 400/300 K: max probe error P1 1.6e-1, 3.7e-2,
  1.3e-2 K and P2 2.3e-3, 1.7e-4, 1.7e-5 K (h = 2, 1, 0.5 cm); radial jump
  `q' R_c/(2π r2)` = 5.0022 K to 1e-4 (P1) and 2e-6 (P2, 0.5 cm); flow through the contact
  P2 2.8e-7, 2.1e-8, 1.3e-9 relative. **Limit `R_c → 0` (J5)**, 1D copper/steel wall,
  h = 2.5 mm (k/h = 6400 W/(m²·K) in the steel), condition number of the block matrix
  (2-norm, dense) and max error of the probes: `R_c` 1e-2: 5.7e5, 1e-12 K; 1e-4: 5.7e5,
  2e-13; 1e-6: 2.1e6, 2e-13; 1e-8: 2.0e8, 1e-10; 1e-10: 2.0e10, 3e-8; 1e-12: 2.0e12, 1e-6;
  1e-14: 2.0e14, 1.2e-4; 1e-16: 2.0e16, 1.8e-3 K (MUMPS). The condition number grows like
  `1/R_c` once `h_c h/k > 1`; CG with GAMG stays at its tolerance (2-4e-6 K) down to 1e-12
  and degrades below (2.4e-5 K at 1e-14, 1.1e-2 K at 1e-16). Practical lower bound: about
  `1e-6 h/k` (here 4e-10 m²·K/W) for 1e-7 K with the direct solver; below it the contact is
  perfect for any purpose and the condition should be left out. The Robin-Nitsche blend
  (Juntunen and Stenberg) that would remove the bound is not done; it stays out of scope
  until a case needs `R_c` that small. Not done either: an explicit per-step energy balance
  test (the consistent flows close each group's balance by construction) and the contact
  check against the reference code.

- **Practical limit of `R_c` (Jânio, 2026-12-09).** Answer to question 1 of the PR #81
  review: the lower bound `R_c ≈ 1e-6 h/k` (`h` the element size at the interface, `k`
  the larger conductivity of the two sides) with MUMPS is documented for users
  (`docs/reference/model-file.md`, "Small `R_c`", and `docs/how-to/run-a-model.md`), with
  the advice to leave the condition out below it. The Robin-Nitsche blend stays future
  work, at low priority, until a case needs a smaller `R_c`.

- **PR 8, first part: electrical contact (2026-12-09).** `electric_currents` declares
  `electrical_contact` (`CONTACT`, `INTERFACE`, `contact_resistance` in Ω·m², > 0) and
  `thin_resistive_layer` (`thickness` in m and `electrical_conductivity` in S/m, both > 0;
  `R_c = d/σ_l`, the J1 layer collapsed onto the interface, without in-plane conduction);
  all may vary in space and time. The formulation gains `contact` with
  `g_c (V_a('+') - V_b('-')) (v_a('+') - v_b('-')) dS`, builds its space through
  `context.function_space` and skips the contact conditions in `stationary`; nothing else
  in the J2 machinery changed. The backend now accepts a quasi-static physics with contact
  in stationary steps (still refused in transient steps: `integrate` takes no block system
  for a quasi-static physics yet). A `BoundaryIntegrand` mapping whose keys are interfaces
  is integrated with `dS` (new `backend.integrate_over_interfaces`, broken fields only), so
  electric reports `contact_power`, `∫ g_c (V_a - V_b)²` with `'+'` the first region of the
  DG field on the parent mesh. Fixed on the way: `BrokenFieldOutput` with VTK only.
  **Measured** (`test_electric_contact.py`, serial and `mpirun -n 2`): 1D series
  (5000/1000 S/m, 10/20 mm, `R_c` = 1e-5 Ω·m², 1 V), probes to 1e-15 V, jump `J R_c`,
  currents (outer and both sides of the contact) to 1e-13, `J² R_c` to 1e-14, P1 and P2,
  `between` either way, and the same as a thin layer; σ(V) linear (Newton on the blocks):
  the current of the Kirchhoff transform with the jump to 1e-9; 2D series on a `.msh`,
  `I = U/(L1/(σ1 A) + R_c/A + L2/(σ2 A))` on every cut to 1e-14; MMS 2D with a jump (σ 1
  and 3, `R_c` = 0.5): L2 P1 1.39e-1, 3.39e-2, 8.44e-3 (h = 1/8 to 1/32; rates 2.03,
  2.00), P2 rates 2.98, 3.11, P3 3.95, 4.09; current through the contact of order 2.3-2.5
  (P1), 3.9-4.5 (P2), 4.9 (P3), `contact_power` 2.3-2.6, 4.0-4.3, 5.6; 3D example from STEP
  (two copper bars, `R_c` = 1e-9 Ω·m²): 186.72 A and 0.6973 W to 1e-13. **Left:** the
  contact's Joule heat in `joule_heating` (a surface source `g_c (V_a - V_b)²` on the heat
  side of the same interface) needs `coupled.py` to take a broken field, and a transient
  step needs `integrate` to take a quasi-static block system; both are refused with a
  message. Mechanical contact on vector fields is not started: `_solve_broken` refuses
  `index_map_bs != 1`, and it would need block spaces of vector elements (bcs per
  component on sub-meshes), a contact term on the displacement jump split in normal and
  tangential stiffness (`k_n [u·n][v·n] + k_t [u_t]·[v_t]`, a linear spring layer; real
  contact with separation is a nonlinear complementarity problem, out of scope), reactions
  per component through the interface and the stress output per group.
- **PR 8, second part: the contact's heat in `joule_heating` (2026-12-23).** `coupled.py`
  takes a broken field: `broken_member.BrokenMember` is a `_Member` whose state is the DG
  field on the parent mesh (what the others read, what relaxation, acceleration and the
  adaptive steps combine) and whose Newton's method solves the block system of its groups,
  restricted before each solve and gathered after it, both exactly. A coupling declares
  `supports_contact`; one that writes into a broken field is asked for its terms once per
  group. `joule_heating` adds `-½ D g_c (V_a - V_b)² (v_a + v_b) dS`, with `g_c (V_a - V_b)²`
  from the electric formulation's new `contact_heat`. **Half to each side** is the
  default, an assumption: it changes the temperatures only when a thermal resistance is
  on the same interface; a parameter for another partition was left out until a model
  needs it. Refused with a message: a monolithic group with a broken member, other
  couplings on one, vector fields, state variables. **Measured**
  (`test_joule_contact.py`): 1D bar-contact-bar, temperatures of both sides exact with and
  without a thermal resistance on the interface, heat out = electric power to 1e-10;
  insulated transient, heat stored = `U I t` to 1e-9; MMS 2D with both fields broken, last
  L2 rates of the temperature 1.95 (P1) and 3.40 (P2). **Left:** a quasi-static contact in a
  transient step solved alone (`_solve_broken`), and mechanical contact (above).

- **PR 8, third part: a quasi-static contact in a transient step (2026-12-26).** `integrate`
  takes a quasi-static block system, as it takes a continuous field: one zero mass per group and
  the step of backward Euler, so the matrix is factorised once and the blocks are solved at each
  instant of the span, the first included. `R_c(t)` and σ(V) go through Newton's method, as
  before. Heat and the potential may also be solved in different steps: the held potential gives
  the heat of the contact (corrected with the second part, now tested). Events (ADR 0043) on a
  broken field were passed over without a word when the physics was solved alone; the validation
  now refuses them. **Measured** (`test_electric_contact.py`, `test_joule_contact.py`, serial and
  `mpirun -n 2`): `U(t)/ΣR` on every cut and `contact_power` at every output instant, 1D and 2D,
  to 1e-13; σ(V) to 1e-12; heat out in the step after the potential, 312.5 W/m² with the
  contact's 97.7 included, to 1e-9. **Left:** the monolithic group, and mechanical contact
  (above). `thin_dielectric_layer` of electrostatics takes the same path since the ADR 0049
  addendum of 2026-12-26.

- **Rule 6, fields of other physics (2026-12-26).** An interface value may read the field of
  another physics that is continuous there, which has one value on both sides (a solubility at the
  temperature of the face). Still refused: the physics' own field, a state or global variable, and
  a field that a contact condition of its physics breaks on the same interface.

- **PR 8, fourth part: the elastic interface of solids (2026-12-26).** Decision (Jânio,
  2026-12-24): mechanical contact is a linear spring layer; contact that opens and closes only
  with a case that needs it. `omphys-solid` declares `elastic_interface` (`CONTACT`,
  `INTERFACE`; `normal_stiffness` > 0 and `tangential_stiffness` >= 0, both required, N/m³,
  varying in space and time) and adds `k_n ([u].n)([v].n) + k_t [u]_t.[v]_t` over the interface,
  `[u] = u_a - u_b`. It resists tension as it does compression. The core solves a vector field on
  the blocks: `split_blocks` zeroes vector arguments, `contact_flows` takes a component,
  `BrokenFieldOutput` and the field on the whole mesh carry the shape, and the context gains
  `boundary_facets` (the group's, for conditions on one component). The von Mises stress is
  projected on each group and gathered in discontinuous elements. Only linear stationary steps
  with the direct solver, alone: `SimulationModel.broken_vector_refusals` is the one rule, used by
  the validation and by the solver, and the module refuses its nonlinear and mixed forms.
  **Measured** (`test_solid_elastic_interface.py`, serial and `mpirun -n 2`): bars in series,
  pulled and pushed, plane strain, plane stress, axisymmetric and 3D, and turned by 30 degrees,
  `F (L1/E1 + 1/k_n + L2/E2)` to 1e-9; pure shear with `k_t` to 1e-9; MMS 2D with a jump in both
  components, L2 rates 2.03 (P1) and 3.05 (P2), the force through the joint of order 1.8 (P1) and
  3.3 (P2); distance to perfect contact proportional to `1/k`; two bars lose 1e-10 of the
  displacement at `k = 1e6 E/h` (MUMPS). **Left:** transient steps, the iterative solver
  (near-null space over the groups), couplings (thermal expansion), the monolithic group.
- **PR 8, fifth part: thermal expansion across the elastic interface (2026-12-27).** A vector
  field that jumps is now a member of the coupled path too (`BrokenMember`), in stationary
  steps: one block per group, the coupling asked once per group for its terms and once for the
  whole field, whose eigenstrain the stresses subtract. It reads other physics, solved in the
  same step or before, through a coupling that declares
  `supports_contact` (next note; one that says nothing is refused, as before); no physics reads
  it yet. `thermal_expansion` declares it, so it also takes a temperature broken by `thermal_contact`, alone or on the
  same interface, each side with its own value. The check of the supports counts the springs, as
  for the solid alone. **Measured** (`test_thermal_expansion_joint.py`, serial and
  `mpirun -n 2`): two bars between fixed supports, force, jump and
  stresses exact, also with a temperature that jumps by 13 K at the joint, in one step or two;
  MMS with both jumps, L2 rates 2.03 (P1) and 3.06 (P2). **Left:** transient steps, the iterative solver, a physics that
  reads the displacement.

- **PR 8, sixth part: transient steps without inertia (2026-12-27).** A vector field that jumps
  is solved at every instant of a transient step, alone or in the coupled path, by the
  quasi-static march the other fields have (ADR 0018), with fixed and adaptive steps; the
  check of the supports counts a stiffness that varies in time, at the start of the step. The
  steps of the solid alone follow the output instants: `adaptive` does not apply to it. A zero
  block between two groups that share no interface is now built with the entity maps, so
  Newton's method solves three groups or more in a row (it stopped with an error, for a scalar
  field too). **Left:** inertia, the iterative solver, a physics that reads the displacement.

- **PR 8, the refusals in the validation (2026-12-27).** `omphys validate` now says what only the
  run refused of a field that jumps, with the rule the solver asks. A coupling declares in its
  interface what its terms declare (`CouplingInterface.supports_contact`, a test compares the two):
  `False` is refused by the validation, and `None`, the default, is left to the run, so that a
  coupling of another package keeps working. State variables of the physics
  (`SimulationModel.broken_states_refusal`), `surface_to_surface` radiation (ADR 0022) and the
  thermal damage of `bioheat` in a transient step (ADR 0038) are refused too. Only where a step
  solves the physics: one that no step solves stays valid.

## Verification plan

Class 1 (continuous field), serial and `mpirun -n 2` with the interface cut
by the partition (checked by counting interface facets on both processes):

- **1D two-layer wall with a surface source at the joint** (analytic,
  piecewise linear): P1 exact to round-off; consistent interface flows on
  both sides equal the analytic values; the energy balance closes
  (outer flows = `q_s`).
- **MMS 2D with an interface**: two regions, `k₁ ≠ k₂`, manufactured `T`
  continuous with a kink, `q_s = k₂∂T/∂n − k₁∂T/∂n` from it; L2 rates p+1
  for P1, P2 (and P3); interface flow of order 2p.
- **Axisymmetric**: two coaxial cylinders with a surface source on the
  interface (logarithmic solution); rate check of the weight on `dS`.
- **Perfect contact measurement**: the reference-solution benchmark case
  (`benchmarks/validation/heat_plate_reference`) with `joint` between copper
  and steel: interface flow equals the 20 W source minus storage, and
  matches the reference's surface integral on that face.
- **Fixed value on an internal surface**: 1D wall with T fixed at an
  interior point (analytic).
- **Validation tests** (unit, no FEM): every rule of section 2.

Class 2 (contact resistance):

- **1D two-layer wall with contact resistance**: jump `ΔT = q R_c`,
  piecewise linear, P1 exact; interface flow equals `q` to round-off.
- **MMS 2D/3D with a jump**: manufactured `T_a`, `T_b` with continuous flux
  and `T_a − T_b = R_c q_n`; rates p+1.
- **Thin-layer cross-check** (J1): the same geometry with a meshed layer of
  thickness `d` and `k = d/R_c` converges to the jump solution as `d → 0`.
- **Transient**: long-time limit equals the steady solution; energy balance
  per step (storage + outer flows = sources).
- **Optional check against the reference code** (its contact condition)
  on the benchmark geometry, with the author's licence.

1D cases need two regions, which Gmsh primitives do not offer: the tests
write a `.msh` with the Gmsh API (as the `.msh` tests do), or the `interval`
primitive gains `layers` (question 6).

## Alternatives considered

The options above (Y1, Y3, D2, P2, F2, O2, G2, J1, J3–J6) with the reasons
given there. In short: the interface must be known to the domain (early,
located errors and an orientation); the continuous class costs little and
serves most needs, so it should not wait for the jumping class; and the
jumping class should share the block machinery the coupling needs rather
than invent a second one.

## Consequences

- Users can measure flows between regions, put heat sources on interfaces
  and fix values on internal surfaces with a small, early-validated
  addition to the model file; most models need no selector, because the
  default facets come from the two region names.
- Every mesh is ghosted by shared facets: slightly more memory per process.
- The context and contract grow (`dS`, interface helpers, interface
  quantities); module authors must restrict their integrands on interfaces.
- `reaction.py` gains the interface case, with its own attribution rules at
  DOFs shared with fixed outer boundaries.
- Contact resistance waits for the spike and for block spaces in the
  backend, a larger change (Dirichlet per block, θ scheme and Newton on
  blocks, outputs with jumps) that should be shared with ADR 0018's
  monolithic path.
- Until then the documented workaround for a contact resistance is a thin
  meshed layer (J1).

### Out of scope

- Surfaces embedded in a single region (a film inside one solid, or a crack
  with the same material on both sides): no `between`; they would need an
  orientation by normal (`normal: +z`) and a source that keeps the embedded
  face. Later, if a case needs it.
- Non-conforming interfaces (different meshes on each side, mortar),
  mechanical contact, gaps with radiation across them.
- A Robin–Nitsche treatment for `R_c → 0` (J5).

## Implementation plan

Small PRs, in this order:

1. **Domain and schema:** `geometry.interfaces`, `Boundary.sides`,
   `Placement`, `BoundaryConditionKind.CONTACT`, validation rules 1–6 with
   located errors, `omphys validate`, JSON schema; `omphys run` refuses
   models with interfaces until PR 2. Unit tests only.
2. **Meshes:** `GhostMode.shared_facet`; interface facets from the cell tags,
   source restrictions (CAD `plane`/`box`, `.msh` groups), merged facet tags,
   rule 7 on every rank, mapping report, `omphys cad` marks shared faces.
   Integration tests on CAD and `.msh`, serial and MPI.
3. **Context and heat, class 1:** ordered `dS` (O1, or O2 if 0.11 refuses
   explicit interior entities), axisymmetric weight, `interface_dofs`,
   `surface_heat_source`, `temperature` on interfaces; 1D analytic, MMS,
   axisymmetric, MPI.
4. **Interface quantities:** `BoundaryIntegrand` with `dS`, consistent
   `BoundaryReaction` on interfaces in `reaction.py`, manifest with
   orientation; energy-balance tests; then the reference-solution benchmark reports the
   copper-to-steel flow.
5. **Spike (branch, not merged, or test-only):** a jump problem on two
   sub-meshes with `entity_maps` in dolfinx 0.11, serial and MPI, P1 and P2;
   record the outcome as a note here and choose J2 or J3.
6. **Broken fields, stationary linear:** block spaces per continuity group,
   output with jumps, reactions per block, `thermal_contact` in heat; 1D
   analytic, MMS, thin-layer cross-check. Preferably on the block machinery
   of ADR 0018 phase 3 (question 3).
7. **Broken fields, transient and nonlinear:** θ scheme and Newton on
   blocks, radiation and k(T) with contact.
8. **Later:** thin conductive layer (in-plane `d k_t ∇_Γ T·∇_Γ v dS` on the
   continuous field), electrical contact and contact Joule heat with the
   electric module (ADR 0018).

## Answers to the questions left open

Jânio (2026-12-08) accepted every recommendation below, as written: interfaces in
`geometry.interfaces` with `between`; every facet between the two regions by default;
class 1 (PRs 1–4) now and the block machinery built once; source and contact on one
interface refused; the mean temperature for field-dependent interface data;
`layers` in the `interval` primitive; `contact_resistance`; ghosting for every model.

1. **Declaration (Y2).** Interfaces in their own `geometry.interfaces`
   mapping with `between: [first, second]`, conditions still under
   `boundary_conditions` with `boundaries:`? *Recommendation:* yes.
2. **Default facets.** Should an interface take, by default, every facet
   between its two regions (so most models need no selector)?
   *Recommendation:* yes, with the source selector only to restrict.
3. **Order with ADR 0018.** Contact resistance needs block spaces, as the
   monolithic coupling does. Build the block machinery once, in whichever
   comes first, or let contact resistance wait for coupling phase 3?
   *Recommendation:* do class 1 (PRs 1–4) now, the spike (PR 5) soon, and
   build the block machinery once, for whichever the author needs first
   (the reference-solution benchmark needs only class 1).
4. **Source and contact on the same interface** (a heater film with
   resistance on each side): refuse for now, or split `q_s` half to each
   side? *Recommendation:* refuse; a model that needs it can mesh the film.
5. **Field-dependent interface data** (`h_c(T)`, `q_s(T)`): which
   temperature — the first side, the mean of both, each side for its own
   term? *Recommendation:* the mean `(T_a + T_b)/2`, named `temperature` in
   the expression, from phase 7.
6. **1D layered primitive.** Add `layers` to the `interval` primitive (a 1D
   multi-region wall without a `.msh`)? *Recommendation:* yes, small, and
   useful for tutorials and the analytic tests.
7. **Contact parameter.** `contact_resistance` (m²·K/W, what thermal
   interface material datasheets give) or `contact_conductance` `h_c`
   (W/(m²·K), what commercial suites ask)? *Recommendation:* resistance, > 0; perfect
   contact is no condition.
8. **Ghosting for every model (G1)** or only for models with interfaces?
   *Recommendation:* every model, one code path.

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
