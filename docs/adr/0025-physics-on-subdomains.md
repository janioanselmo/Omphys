# ADR 0025: A physics may be active on part of the regions; it is solved on a sub-mesh of its regions and coupled to fields on other meshes through entity maps

- **Status:** Accepted (Jânio, 2026-12-09), with the answers to the questions below
- **Date:** 2026-12-09

## Context

The first coupled target of phase 2 (ADR 0018) is the author's COMSOL model of
electrodes in a Petri dish with Joule heating. Electric currents flow only in
the culture medium and in the electrodes; heat flows everywhere (medium,
electrodes, the plastic dish, perhaps a lid or the air gap). The dish and the
lid are electrical insulators: in COMSOL the Electric Currents interface is
simply not active there. ADR 0018 left this out of scope ("Physics on part of
the geometry... needs sub-meshes and its own ADR", answer 4) and offered, until
then, the workaround of a very low conductivity in the dish. This ADR is that
decision.

Other cases need the same thing: a species or a fluid only in one region while
heat runs in all of them (conjugate heat transfer, `modules/bio`), solid
mechanics only in the solid parts of a model whose heat includes an air gap,
and, inside one physics, the continuity groups of ADR 0020 class 2 (contact
resistance), which are sub-meshes too.

What the code does today:

- **The model file and the domain already accept a restriction.**
  `physics.<label>.regions` is in the schema (`NameList`, default empty) and
  in `PhysicsSetup.regions` ("empty means all regions");
  `SimulationModel.regions_of(setup)` resolves the default. The material checks
  look only at the regions of the physics (a region where no physics that
  needs `electrical_conductivity` applies does not need one), sources must lie
  inside the physics' regions, and ADR 0020 rule 5 already says that both
  sides of an interface with a condition must be in the physics' regions,
  noting that "an interface with the physics on one side only is an outer
  boundary for it".
- **The backend refuses it.** `FenicsxContext.check_whole_domain()` raises
  "physics ... applies to only part of the geometry; the FEniCSx backend
  solves on the whole domain for now", and the heat formulation calls it
  first. `docs/theory/heat-transfer.md` lists it as a limitation.
- **Every physics shares one dolfinx mesh.** ADR 0018 relies on it: "a field
  of one physics can be used as a coefficient in the forms of another without
  interpolation", and its section 5 limits cross-physics references to "the
  same mesh and the same instant (no transfer between meshes)".
- **Boundaries do not know their regions.** A `Boundary` is a name and a tag;
  which regions an outer boundary touches is known only after meshing
  (selectors live in `geometry.source`, which the domain does not read,
  ADR 0014). Interfaces do know theirs (`Boundary.sides`, ADR 0020).
- **Meshes are ghosted by shared facets** (ADR 0020, G1, mandatory) and
  `common.tag_interfaces` rebuilds the facet tags after distribution.

The forces are the usual ones: the domain stays pure Python and reports
problems early, with file, line and field (RNF-11); the core knows no physics
(rule 2); physics modules do not know of each other or of couplings (rule 3,
ADR 0018); the formulation contract of ADR 0013 should not change for
formulations that do not care; same results on any number of processes
(RF-24); MMS and an analytical case for every new capability (rule 6); the YAML
stays `schema_version: 1`.

### How comparable tools do it (primary sources)

- **COMSOL Multiphysics 6.4**, *Reference Manual* (shipped as
  `doc/pdf/COMSOL_Multiphysics/COMSOL_ReferenceManual.pdf`, also at
  <https://doc.comsol.com/>):
  - A physics interface has a domain **selection**: "Add to Component" makes
    it "active in the entire model component's geometry by default"; "Add to
    Selection" takes the selected entities (p. 113).
  - The default nodes (the equation, the default boundary condition) take
    "every entity that is not overridden by another node on the same geometric
    entity level"; their selection is not editable (pp. 180, 524).
  - "Equations can be active in different domains, which also affects the set
    of available variables... Variables defined on boundaries, edges, and
    points are active if the adjacent domain is active" (p. 361); the `up` and
    `down` operators return 0 on a side where "the variables in the expression
    are not active" (p. 357).
  - The *Electromagnetic Heating* coupling (Joule heating): its domain
    selection is "the same as for the participating interfaces", and "only
    domains that are active in the physics interfaces selected in the Coupled
    Interfaces section can be selected"; its boundary selection is "the
    exterior and interior boundaries of the Domain Selection of the
    participating physics interfaces" (p. 1337).
  - *AC/DC Module User's Guide* (`doc/pdf/ACDC_Module/ACDCModuleUsersGuide.pdf`,
    pp. 111–112): Electric Insulation `n·J = 0` "is the default boundary
    condition"; "electric insulation as the default boundary condition is not
    applicable to interior boundaries". So the boundary between an active and
    an inactive domain is an exterior boundary of the interface and gets the
    default, natural condition.
- **Elmer** (*ElmerSolver Manual*, CSC, January 20, 2026, ch. 2 "Structure of
  the Solver Input File", pp. 12–13,
  <https://www.nic.funet.fi/pub/sci/physics/elmer/doc/ElmerSolverManual.pdf>):
  each `Body` refers to an `Equation` section, and the "Equation section
  provides us a way to associate each body with a set of solvers"
  (`Active Solvers(2) = 1 2`); a solver is assembled only on the bodies whose
  equation lists it. A variable carries a permutation `Perm(:)` from mesh
  nodes to its own entries (§19.2 "Basic Elmer Functions and Structures",
  p. 97), so it has values only on the nodes of its active bodies, on the one
  mesh.
- **MOOSE** (<https://github.com/idaholab/moose>,
  `framework/doc/content/source/interfaces/BlockRestrictable.md`): "every
  object in MOOSE that supports running on a subset of the mesh domain
  corresponding to a subdomain" inherits `BlockRestrictable` and takes a
  `block` parameter; variables, kernels and materials may be restricted to
  blocks. Boundary conditions are checked at run time: unless an object opts
  out (`checkVariableBoundaryIntegrity()` in `BoundaryRestrictable.h`), the
  variables it uses must be defined on every node of its boundary
  (`framework/src/loops/BoundaryNodeIntegrityCheckThread.C`). Interface
  kernels and finite-volume kernels handle "a block boundary where the
  variable is not defined on one of the adjacent cells".
- **FEniCSx / dolfinx 0.11** (<https://github.com/FEniCS/dolfinx>, tag
  `v0.11.0`): `dolfinx.mesh.create_submesh(mesh, dim, entities)` returns the
  sub-mesh, an `EntityMap` of its cells, an `EntityMap` of its vertices and the
  geometry map; `dolfinx.mesh.transfer_meshtags_to_submesh(tags, submesh,
  vertex_map, cell_map)` carries facet tags over; `fem.form(...,
  entity_maps=[...])` assembles forms whose integration domain, trial, test
  and coefficient functions live on different meshes of the same parent
  ("mixed-domain" assembly). Examples: `python/demo/demo_hdg.py` (a facet
  sub-mesh and a blocked system with `entity_maps`) and
  `python/test/unit/fem/test_assemble_submesh.py`
  (`test_submesh_cell_assembly`, `test_mixed_dom_codim_0`,
  `test_disjoint_submeshes`, `test_interior_interface`).
- **Code_Aster** (`AFFE_MODELE`, document U4.41.01, not re-checked for this
  ADR): a model assigns a phenomenon (mechanics, thermal) to groups of
  elements, so a thermal model and a mechanical model of the same mesh may
  cover different groups; fields move between models with `PROJ_CHAMP`.

The three general-purpose tools (COMSOL, Elmer, MOOSE) keep **one mesh** and
make the equation, the unknowns and the conditions **active on a subset**; the
boundary between active and inactive parts is an exterior boundary of the
physics, with its natural condition by default. dolfinx's way to get a
function space on a subset of cells is a sub-mesh.

### Feasibility, measured on dolfinx 0.11 (2026-12-09, WSL, serial and 3–4 processes)

Standalone scripts (not in the repository), on unit squares and cubes with
`GhostMode.shared_facet`; the electric problem lives on the left half, the
temperature on the whole mesh:

- `div(σ(T) ∇V) = 0` on the sub-mesh (P2), with `σ = 1 + T` and `T` a P1
  function of the **parent** mesh, `V = 0` at `x = 0` and `V = 1` on the cut
  `x = 0.5`: assembled with `entity_maps=[cell_map]` through
  `fem.petsc.LinearProblem`; the exact `V = 2x` is reproduced to `1e-31` (L2
  error squared), serial and MPI.
- The Joule source `σ |∇V|²` with `V` on the sub-mesh, integrated over the
  **parent** cells of the left half (`dx(1)`), as a functional and as a vector
  tested with the parent's P1 test function: 3.000000000000 against the exact
  3, serial and MPI.
- `V` copied from the sub-mesh into a parent function on the left cells
  (`Function.interpolate(u, cells0, cells1)` with the cell map): exact.
- A boundary integral on the sub-mesh with a parent coefficient: exact.
- Facet tags carried with `transfer_meshtags_to_submesh` (3D): an outer face
  spanning both halves keeps the area of its left part (0.5), a face of the
  right half has zero area on the sub-mesh (so "does not touch the physics"
  is measurable), and the parent's interior facets on the cut become exterior
  facets of the sub-mesh with their tag (area 1).
- **Ghosts:** a sub-mesh made from the **owned** cells only has no ghost
  cells, and an interior-facet integral on it fails under MPI ("Cannot compute
  interior facet integral over interprocess facet"); made from the owned
  **and ghost** cells of its regions it keeps the ghost layer (50 ghost cells
  on 4 processes) and gives the serial value. Every check above was repeated
  with that sub-mesh on 4 processes, with the same values (cell integrals are
  not counted twice). So the sub-mesh must be built from owned and ghost
  cells, as the continuity groups of ADR 0020 class 2 must be.

## Options

### S. How a restricted physics is represented

- **S1. No restriction: a very low property outside (the ADR 0018 workaround).**
  The electric physics runs on the whole mesh, the dish gets `σ = 1e-12 S/m`.
  Works today. But every region needs the property (a fake material entry or
  a "dish" material with a fake conductivity), the matrix has coefficients
  apart by 10 to 20 orders of magnitude (direct solvers cope, iterative ones
  do not), a small current leaks, the Joule source must be restricted by hand
  or is computed in the dish too (tiny but non-zero), the unknowns in the dish
  are wasted, and potential and current density are written in regions where
  they mean nothing. Kept as a documented fallback and as the **equivalence
  test** of the real thing.
- **S2. A space on the whole mesh, inactive degrees of freedom fixed.** The
  forms integrate only over `dx(regions)`; every DOF not attached to a cell of
  the physics gets an identity row (fixed at 0). Plain dolfinx, no entity maps,
  the shared-mesh assumption of ADR 0018 stays true. But the system carries the
  inactive DOFs (in the Petri dish, the dish and the lid; in a fluid model, the
  solid), outputs and probes show zeros that look like values, reactions and
  boundary quantities must skip the inactive part, and the identity rows must
  be told apart from real Dirichlet rows in every place that looks at them
  (reactions, `FieldSummary`, the segregated convergence norms). It also
  differs from ADR 0020 class 2, which needs sub-meshes anyway.
- **S3. A sub-mesh per restricted physics** (recommended). The backend builds,
  for each distinct set of regions that is not the whole domain, a sub-mesh
  of their cells (owned and ghost) with `create_submesh`, carries the cell and
  facet tags over, and gives the physics a `FenicsxContext` whose `mesh`,
  `cell_tags` and `facet_tags` are those of the sub-mesh. The formulation
  builds its space on `context.mesh` as today and never learns that it is a
  sub-mesh. Forms that mix meshes (a coefficient of another physics, a
  coupling term) are compiled with the entity maps. No wasted DOFs, outputs
  only where the field exists, reactions and boundary quantities unchanged
  (they work on the physics' own mesh and tags), and the **same sub-mesh
  machinery** as ADR 0020 class 2 and as the block system of ADR 0018 phase 3.
  Costs: every form that reads a field of another mesh needs the entity maps
  (the backend supplies them); probes, outputs and the manifest must handle a
  field on a mesh other than the parent; the sub-mesh is distributed as its
  parent cells are (no rebalancing).
- **S4. Separate meshes per physics, with transfers between them** (MOOSE
  MultiApps, Code_Aster `PROJ_CHAMP`). Needed for different resolutions per
  physics or non-matching meshes; out of proportion here, where the meshes
  match by construction. Out of scope, as in ADR 0018.

### B. Boundaries of a restricted physics

The boundary of the sub-domain `Ω_p` (the union of the physics' regions) is
made of three kinds of facets:

1. facets of the **outer** boundary of the model that touch `Ω_p`;
2. facets of a declared **interface** with exactly one side in `Ω_p`
   ("one-sided interface");
3. **cut** facets: interior facets of the model between a cell of `Ω_p` and a
   cell outside, not in any declared interface.

Choices:

- **B1. Natural condition on every facet without a condition** (recommended),
  as on outer boundaries today and as COMSOL's default nodes do: zero normal
  flux (electric insulation, thermal insulation, no species flux). Cut facets
  can carry no condition because they have no name; to put one there, declare
  the interface.
- **B2. Require a condition, or a declared interface, on every cut facet.**
  Explicit, but the common case (an insulating dish) would need an
  `insulation` condition the physics does not have, and the model file would
  need an interface for every pair of active and inactive regions.

For conditions:

- **C1. A one-sided interface is an outer boundary for that physics**
  (recommended), as ADR 0020 rule 5 already anticipates: `OUTER` condition
  types are allowed on it (the potential on the face of an electrode that is
  left out of the electric physics, convection on the face between a solid
  and a fluid that is not modelled), `INTERFACE` types are not; the normal
  points out of `Ω_p`. This refines ADR 0020 rule 3 ("`OUTER` types only on
  outer boundaries") into "outer **for the physics**".
- **C2. Conditions only on declared outer boundaries.** Then a face between
  two regions could never carry a condition of a physics active on one side,
  and the electrode-surface case would need the electrode to be removed from
  the geometry.

And for outer boundaries named by a condition, whose regions the domain does
not know:

- **V1. Checked at run time, after meshing, on every rank** (recommended):
  every facet of a boundary named by a condition of the physics must lie on
  `Ω_p` (measured through the transferred tags; global counts by MPI
  all-reduce). A boundary with no facet on `Ω_p` is an error; one with only
  part of its facets on `Ω_p` is an error too (question 3).
- **V2. Teach the domain which regions a boundary touches.** It would need
  `geometry.source` (ADR 0014 keeps it out of the domain) or a new
  `boundaries.<name>.regions` key the user must keep consistent with the
  geometry. Not worth it while the run-time check is cheap and early (it runs
  right after meshing, before any solve).

### X. Fields read across a sub-domain

A physics, a material table, an expression or a coupling term may read a field
of another physics (ADR 0018 section 5). Where the other physics is not
active, its field does not exist.

- **X1. Refuse a read outside the field's regions** (recommended): the place
  that reads (a condition, a source, a material assignment, a coupling) must
  lie inside the regions of the physics that solves the field. Checked by the
  domain, with the path of the reader.
- **X2. Extend the field by zero (or by a value) outside.** Silent wrong
  answers (σ(T) with T = 0 K), and a value has no unit-free default.

## Decision

Adopt **S3 + B1 + C1 + V1 + X1**. A physics whose `regions` are not all the
regions is solved on a sub-mesh of its regions; the formulation sees the
sub-mesh as its mesh; facets without a condition on the boundary of the
sub-domain get the natural condition; a one-sided interface is an outer
boundary for the physics; outer boundaries are checked against the sub-domain
right after meshing; and a field is read only where it is solved. Forms that
mix meshes are compiled by the backend with the entity maps. The sub-mesh
helper is the one ADR 0020 class 2 uses for its continuity groups.

### 1. The model file

No new key: `physics.<label>.regions` already exists and keeps its meaning
(default: every region). The Petri dish:

```yaml
geometry:
  space: 3d
  regions: [medium, anode, cathode, dish]
  boundaries: [anode_top, cathode_top, lid, dish_outer]
  interfaces:
    wet_wall: {between: [medium, dish]}         # optional: only to name the cut
  source: {cad: {file: dish.step, unit: mm}}
materials:
  medium:    {library: bio/culture_medium, regions: medium}
  electrode: {library: metals/platinum, regions: [anode, cathode]}
  dish:      {library: polymers/polystyrene, regions: dish}   # no electrical_conductivity needed
physics:
  electric:
    type: electric_currents
    regions: [medium, anode, cathode]           # active only here
    boundary_conditions:
      - {type: electric_potential, boundaries: anode_top, electric_potential: 5 V}
      - {type: ground, boundaries: cathode_top}
      # medium-dish faces: natural (insulation); nothing to write
  heat:
    type: heat_transfer                          # every region (default)
    boundary_conditions:
      - {type: convection, boundaries: [lid, dish_outer],
         heat_transfer_coefficient: 5 W/(m^2*K), external_temperature: 37 degC}
    initial: {temperature: 37 degC}
couplings:
  joule:
    type: joule_heating
    physics: {electric: electric, heat: heat}
    # regions default: where both physics apply = medium, anode, cathode
```

Semantics:

- `regions` lists the regions where the physics' equation, unknowns and
  conditions exist. A list equal to all regions is the whole domain (no
  sub-mesh, today's path).
- Its boundary is the outer boundary touching those regions, the one-sided
  interfaces and the cut facets. Facets without a condition get the natural
  condition of the physics (zero normal flux).
- `boundary_conditions` may name an outer boundary (all of whose facets must
  touch the regions, checked after meshing), an interface with **both** sides
  in the regions (an internal face of the physics, ADR 0020) or an interface
  with **one** side in them (an outer face for the physics, `OUTER` types
  only, normal out of the regions).
- A coupling's `regions` default to the intersection of the regions of its
  physics (ADR 0018 already says "where both physics apply").

### 2. Domain (pure Python)

The shape of the model does not change. New queries and rules in
`SimulationModel` (`omphys validate` reports each with its `ProblemPath`):

- `regions_of(setup)` (exists); `is_whole_domain(setup)`; `face_role(setup,
  boundary)` returning `OUTER` (an outer boundary of the model), `INTERNAL`
  (an interface with both sides in the physics) or `ONE_SIDED` (an interface
  with one side in it); a `ONE_SIDED` face also gives the side that is in.
- **Rule 1 (placement, refines ADR 0020 rules 3 and 5).** On an `OUTER` or
  `ONE_SIDED` face: `OUTER` and `ANY` types; on an `INTERNAL` face:
  `INTERFACE` and `ANY` types; a condition on an interface with **no** side in
  the physics is an error ("interface `x` lies between `a` and `b`, outside the
  regions of physics `electric` (medium, anode, cathode)"). Today's rule 5
  message stays for an `INTERFACE` type on a `ONE_SIDED` face.
- **Rule 2 (sources, materials).** As today: sources inside the physics'
  regions; material properties only where the physics applies.
- **Rule 3 (reads across physics, X1).** A material table of region `r` in a
  field `f` must have `r` inside the regions of the physics that solves `f`; an
  expression in a condition, a source or a coupling that names `f` must sit on
  faces or regions inside them (a `ONE_SIDED` face counts as inside the side
  that is in; an outer boundary is checked after meshing, rule V1); the
  regions of a coupling must lie inside the regions of every bound physics
  (ADR 0018 rule 3, unchanged). Each error names the reader, the field, the
  physics that solves it and its regions.
- **Rule 4 (initial values).** `initial:` values of a restricted physics
  apply to its regions only; nothing new.
- `omphys validate` prints, per physics, its regions (or "every region"), its
  one-sided interfaces and, once the mesh exists (`omphys run`), the area of
  its cut boundary.

### 3. Application

- No schema change. `PhysicsDocument.regions` exists; the JSON schema text
  gains the semantics above.
- The validate use case reports the new rules; the run use case drops the
  "solves on the whole domain" refusal when the backend supports it (PR 2).
- No port changes: `SolverBackend` still receives the validated model and the
  meshed geometry; sub-meshes are an infrastructure detail of the FEniCSx
  backend.

### 4. Infrastructure (FEniCSx)

- **Sub-mesh views** (`infrastructure/fenicsx/submesh.py`, shared with
  ADR 0020 class 2). `SubMeshView(parent, cells)` holds the sub-mesh built
  from the **owned and ghost** cells of a set of regions, its cell and vertex
  `EntityMap`s, the transferred cell tags, the transferred facet tags
  (boundaries and interfaces, `transfer_meshtags_to_submesh`) and the
  parent-to-sub cell numbering. The backend keeps one view per distinct set of
  regions per run (two physics on the same regions share it; the whole domain
  is the parent itself, no view). Whichever of this ADR and ADR 0020 class 2
  lands first writes the helper; the other reuses it.
- **Context.** `FenicsxContext` is built on a view: `mesh`, `cell_tags` and
  `facet_tags` are the sub-mesh's; `dx(regions)` keeps working (region tags
  are the same numbers); `ds(boundaries)` takes outer boundaries and one-sided
  interfaces (both are exterior facets of the sub-mesh, with the normal out of
  `Ω_p`); `dS(interfaces)` takes internal interfaces, ordered as in ADR 0020
  (O1) with the transferred cell tags; `boundary_dofs`, `dirichlet` and the
  axisymmetric weight work unchanged. `check_whole_domain()` is removed (its
  only caller, the heat formulation, drops the call in the same PR). New:
  `context.parent` and `context.entity_maps` for the backend and coupling
  modules; formulations need neither.
- **Run-time checks (V1)**, right after the views are built, on every rank
  with global counts: every boundary named by a condition of the physics has
  all its facets on the sub-mesh (error with the fraction found and the
  regions); the regions have at least one cell; the cut area is recorded.
- **Forms that mix meshes.** The backend compiles every form of a step with
  the entity maps of all views in the step (`fem.form(..., entity_maps=...)`);
  a formulation that reads a field of another physics (ADR 0018
  `FenicsxContext.fields`, which may now be functions on other meshes) or a
  coupling term needs nothing else. Coupling terms are integrated on the
  **target's** mesh, over the coupling's regions: Joule heating writes
  `-σ|∇V|² v_T dx(coupling regions)` on the heat mesh (the parent here) with
  `V` on the electric sub-mesh; σ(T) in the electric forms reads `T` on the
  parent. Both were measured (feasibility above). Whether `fem.form` accepts
  maps it does not need is checked in PR 3; if not, the backend passes only
  the maps of the meshes a form uses (from its coefficients and arguments).
- **Segregated loop and θ scheme (ADR 0018).** Unchanged in shape: each
  physics' residual norm and field change are computed on its own mesh; old
  values of every field live on their own meshes.
- **Monolithic and contact (ADR 0018 phase 3, ADR 0020 class 2).** A block
  system whose blocks live on different meshes is what dolfinx's mixed-domain
  assembly does (`test_mixed_dom_codim_0`); the blocks of a restricted physics
  are on its view. A physics that is both restricted and has contact
  conditions splits **its** regions into continuity groups, each a view of the
  parent (not nested views).
- **Outputs.** A field is written on its own mesh: the XDMF file of a
  restricted physics holds the sub-mesh and the field (ParaView shows it only
  where it exists, and opens it next to the whole-domain fields), and the VTX
  output likewise; nothing is padded with zeros. `FieldSummary` covers the
  physics' regions (as today).
- **Probes (ADR 0019).** Points are located on the parent mesh as today (a
  point outside the model stays an error); for a field on a sub-mesh, a point
  inside the model but outside `Ω_p` has no value: an empty cell in the CSV
  (question 5), and one start-of-run message per probe and field. Points on
  the cut boundary belong to `Ω_p` (closed set).
- **Boundary and region quantities.** Computed on the physics' own mesh and
  tags, as today (`BoundaryReaction`, `boundary_quantities`): the electrode
  current is the consistent reaction on the sub-mesh; a coupling's
  `region_quantities` (total Joule power) are integrated on the target mesh.
- **Manifest.** Per physics: its regions, whether it ran on a sub-mesh, its
  cells and DOFs (global), the area of its cut boundary; per one-sided
  interface: the side used.
- **MPI.** The view is built from owned and ghost cells (measured: owned only
  breaks interior-facet integrals); the sub-mesh is distributed as its parent
  cells are, so a physics on a small region may sit on few processes (load
  imbalance, reported by the per-rank DOF counts in a debug message);
  rebalancing is out of scope. Every check uses global counts, so every rank
  takes the same decision.

### 5. Relation to other decisions

- **ADR 0013:** the context may be built on a sub-mesh; `parent` and
  `entity_maps` are additions; `check_whole_domain` goes. A note there.
- **ADR 0018:** section 5's "same mesh" limit becomes "matching meshes of one
  parent"; the coupling regions default and rule 3 are unchanged; answer 4's
  workaround is replaced (it stays documented as S1 and as a test).
- **ADR 0019:** a probe outside a field's sub-domain is not an error for that
  field (question 5).
- **ADR 0020:** rules 3 and 5 refined by rule 1 above; the sub-mesh helper is
  shared with class 2.

## Verification plan

Serial and `mpirun -n 2` (with the sub-domain cut by the partition, checked by
counting cells of the view on both processes) for every integration test:

1. **Cropped-mesh equivalence (exact).** Heat on region `a` of a two-region
   mesh, with the natural condition on the cut, equals heat on a model whose
   geometry is region `a` alone, meshed with the same cells (a `.msh` written
   from the same Gmsh model): the same values at every node to round-off, the
   same boundary flows.
2. **Low-conductivity equivalence (S1).** The same model on the whole mesh
   with `k_b = ε k_a`: the difference in region `a` decreases like `ε`
   (measured for ε = 1e-2 … 1e-8), so the sub-domain solution is the limit of
   the workaround.
3. **MMS restricted to a sub-domain.** 2D and 3D, two regions, the physics on
   one; manufactured `u` on it with the flux on the cut prescribed through a
   one-sided interface (`heat_flux` there, which also checks C1) and on the
   outer boundary by Dirichlet; L2 rates p+1 for P1 and P2 on the sub-mesh.
4. **1D layers, analytic** (`interval` with `layers`, ADR 0020): heat with a
   source in the middle layer only, solved on the middle layer with the outer
   layers inactive: linear-quadratic profile, exact for P2.
5. **Coupled analytic, constant properties** (after the coupling framework):
   a wire of radius `R₁` (electric and heat) inside a sleeve `R₁ < r < R₂`
   (heat only, electrically inactive), voltage `U` over the length `L`, outer
   surface at `T_s`: `q = σ (U/L)²`; in the wire
   `T = T_s + q R₁²/(2 k₂) ln(R₂/R₁) + q (R₁² − r²)/(4 k₁)`, in the sleeve
   `T = T_s + q R₁²/(2 k₂) ln(R₂/r)`; 3D and axisymmetric; the Joule power
   equals `U·I` from the electrode reaction on the sub-mesh.
6. **Coupled, σ(T), equivalence:** the coupled MMS of ADR 0018 with the
   electric physics on part of the domain and the same with S1, converging as
   in 2.
7. **Outputs and probes:** the XDMF/VTX files of a restricted field hold only
   the sub-mesh cells; a probe line crossing the cut has values inside and
   empty cells outside; the manifest records the cut area (the area of the
   interface, when one is declared there).
8. **Validation (unit, no FEM):** every rule of section 2 with its path;
   run-time checks (a boundary outside, a boundary partly outside) on every
   rank.
9. **COMSOL** (ADR 0018 phase 4): the Petri dish model, temperatures and
   potentials at probes, total current and Joule power.

## Alternatives considered

S1, S2, S4, B2, C2, V2 and X2, with the reasons in "Options". In short: a
sub-mesh is the only representation without wasted unknowns, fake values in
the outputs or special rows; it is the machinery ADR 0020 class 2 and the
monolithic coupling need anyway; and dolfinx 0.11 assembles across sub-meshes
and parent without workarounds (measured).

## Consequences

- The model file gains no key, only meaning: `physics.<label>.regions`, which
  the domain already validates, now runs. The Petri dish needs no fake
  conductivity.
- The FEniCSx backend grows a sub-mesh helper (shared with contact
  resistance), entity maps in form compilation, outputs on several meshes and
  probes that may have no value for a field.
- Formulations do not change (the heat module only drops
  `check_whole_domain()`); coupling modules receive fields that may live on
  other meshes and need not care.
- ADR 0018's shared-mesh assumption becomes "matching meshes of one parent";
  every cross-physics read is checked against the regions of the field.
- A physics on a small region may be unevenly spread over processes; this is
  visible in the manifest and acceptable for now.
- Interior facets between an active and an inactive region are insulated by
  default without being named; the manifest and `omphys run` report their
  area, so an unintended cut is visible.

### Out of scope

- Physics on boundaries only (shells, thin layers with their own unknowns):
  facet sub-meshes, a later ADR.
- Regions that change in time (element birth and death, phase change), and
  different meshes or resolutions per physics (S4).
- Rebalancing a sub-mesh over the processes.
- Physics on part of a region (a selection finer than a region): declare a
  region.

## Implementation plan (small PRs)

1. **Domain rules and `omphys validate`:** `is_whole_domain`, `face_role`,
   rules 1–3 with located errors (rule 3's cross-physics part as soon as the
   coupling framework of ADR 0018 PR 2 exists; before it, no physics reads
   another); the per-physics report. Unit tests only.
2. **Sub-mesh views and a restricted physics alone:** `submesh.py` (or reuse
   of the ADR 0020 class 2 helper if it is already on `main`), the context on
   a view, `ds` on one-sided interfaces, run-time checks, outputs on the
   sub-mesh, probes with empty values, manifest entries; heat drops
   `check_whole_domain()`. Tests 1, 3, 4, 7, 8, serial and MPI; the heat theory
   page loses the limitation.
3. **Coupling across meshes:** entity maps in form compilation, fields of
   other physics on other meshes in `FenicsxContext.fields`, Joule heating on
   a sub-domain; tests 2, 5, 6. Needs ADR 0018 PR 2 (coupling framework) and
   the electric module.
4. **Documentation:** model-file reference (semantics of `regions`, the three
   kinds of boundary facets), a tutorial (a heated wire in an insulating
   sleeve), and the COMSOL Petri dish case when its files are available
   (ADR 0018 phase 4).

## Answers to the questions left open

Jânio (2026-12-09) accepted every recommendation below, as written. Question 8 (the
COMSOL case) still needs the `.mph` file or a screenshot of the selections; it decides the
geometry of the first benchmark, not the design.

1. **Representation.** A sub-mesh per restricted physics (S3), or a space on
   the whole mesh with the inactive unknowns fixed (S2, simpler but wasteful
   and with fake zeros)? *Recommendation:* S3; it shares the code of contact
   resistance and of the monolithic coupling, and dolfinx 0.11 handles it
   (measured).
2. **Unnamed cut facets.** Insulate them silently (natural condition, as
   COMSOL does), or warn when a physics has cut facets not covered by a
   declared interface? *Recommendation:* natural condition without a warning,
   with the cut area in the manifest and in the run output; a model that
   needs a condition there declares the interface.
3. **A boundary partly outside the physics.** A condition names an outer
   boundary only some of whose facets touch the physics' regions (e.g. a
   `bottom` face under both the medium and the dish). Error, or apply the
   condition on the part that touches? *Recommendation:* error, with the
   fraction found; the user restricts the boundary with a selector or splits
   it. A condition applied to half of what the user named is more often a
   mistake than an intention.
4. **Outer conditions on one-sided interfaces (C1).** Allow, e.g., a fixed
   potential on the electrode-medium faces when the electrodes are left out of
   the electric physics? *Recommendation:* yes; it is what ADR 0020 rule 5
   anticipated, and it lets a model drop thin electrodes from the electric
   problem.
5. **Probes outside a field's sub-domain.** Empty value in the CSV with one
   message, or an error as for points outside the model (ADR 0019)?
   *Recommendation:* empty value and one message per probe and field; probes
   are model-level and sampled for every field, so one probe in the dish
   should not stop a run that solves heat there.
6. **Output of a restricted field.** On its sub-mesh (honest, but a second
   mesh in ParaView), or interpolated onto the parent with NaN outside (one
   mesh, but NaN handling varies between readers)? *Recommendation:* on its
   sub-mesh.
7. **Reads outside a field's regions (X1).** Refuse, or extend by zero?
   *Recommendation:* refuse, with the reader, the field and the regions in
   the message.
8. **The COMSOL case.** In the author's model, are the electrodes part of the
   Electric Currents selection (meshed metal with a conductivity) or replaced
   by potentials on their surfaces? And is the lid or the air above the medium
   meshed? *Recommendation:* both work under this ADR (rule 1, C1); the
   answer decides the first benchmark geometry. The `.mph` (outside git) or a
   screenshot of the selections would settle it.
9. **Order.** PRs 1–2 do not need the coupling framework (heat alone on a
   sub-domain is useful and testable); PR 3 does. *Recommendation:* PRs 1–2
   right after ADR 0020 class 2 lands (to reuse its sub-mesh helper), PR 3
   after ADR 0018 PR 2.

## Notes from the implementation

### Note (2026-12-09): PR 1 implemented (domain rules, `omphys validate`)

- `SimulationModel.is_whole_domain`, `face_role` (`FaceRole`: `OUTER`, `INTERNAL`,
  `ONE_SIDED`, `OUTSIDE`; the fourth names an interface with no side in the physics),
  `inner_side` and `one_sided_interfaces`.
- Rule 1 replaces the placement check of ADR 0020 (rules 3 and 5): the messages of an
  outer type on an internal interface, of an interface type on an outer boundary and of
  an interface type on a one-sided interface ("does not cover") are unchanged; a
  condition on an interface with no side in the physics is a new error. A one-sided
  interface takes `OUTER` and `ANY` types, and its values may depend on the field (ADR
  0020 rule 6 is for internal faces, where the side would be ambiguous).
- Rule 3 is checked for material tables of the physics and of couplings, for
  expressions of sources (their regions), of conditions on interfaces (the sides in the
  reader) and of initial values (the reader's regions); conditions on outer boundaries
  are left to the run, as the ADR says. A coupling's reads of its own bound physics need
  no check (ADR 0018 rule 3 already keeps its regions inside them).
- `omphys validate` prints the regions of every physics, and the one-sided interfaces
  with the side in it, only when some physics is on part of the regions (the output of
  other models is unchanged).

### Note (2026-12-09): PR 2 implemented (a restricted physics alone)

- `omphys/infrastructure/fenicsx/submesh.py`: `SubMeshView` builds the sub-mesh from
  the owned and ghost cells of the regions (`create_submesh`) and transfers the cell
  and facet tags (`transfer_meshtags_to_submesh`); the region, boundary and interface
  numbers stay the parent's. It measures, on the parent, the cut area, the area of each
  one-sided interface and of each outer boundary on the regions. The backend keeps one
  view per set of regions; the whole domain uses the parent mesh as before.
- The context is built on the view (`context.view`); `ds` integrates over tagged
  facets, so one-sided interfaces are outer faces with the normal out of the regions;
  internal interfaces whose sides are not both in the physics are skipped.
  `check_whole_domain()` is gone from the context and from heat, electric, solid and
  species (all four run on a sub-domain).
- V1 at run time: a boundary named by a condition that touches the regions on only
  part of its area is an error with the percentage; one that does not touch them is an
  error too. Regions without a cell are an error.
- Outputs: the XDMF/VTX files of a restricted physics hold its sub-mesh; probe points
  outside it get empty CSV cells, with one note per probe and physics; the manifest
  gains `engine.subdomains` (physics, regions, cells, unknowns, cut area and its unit,
  one-sided interfaces with side and area) and `omphys run` prints one line per
  restricted physics.
- Refused with a clear message (until PR 3): a coupled group or a field read across
  physics on different regions (two physics on the same regions share one sub-mesh
  and couple as before), and contact resistance on a restricted physics.
  Surface-to-surface radiation works on a sub-domain (the strips test).
- Tests (`modules/heat/tests/integration/test_heat_subdomain.py`, serial and
  `mpirun -n 2`): 1 (cropped mesh, equal to round-off), the low-conductivity
  workaround (S1: the difference falls by 100 per factor 100 in k), 3 (MMS 2D/3D,
  P1 rate 2, P2 rate 3, each rank owning sub-domain cells), 4 (1D layers, exact), 7
  (outputs and probes), V1 and the refusals; one analytic case each for electric,
  species, solid and Joule heating on the same regions, and the refusal across meshes.

### Note (2026-12-09): PR 3 implemented (coupling across meshes, contact on a sub-domain)

Design choices taken under the author's pre-approval (Jânio, 2026-12-09: the
recommended option until the first release):

- **Every physics on its own mesh.** In a coupled group each member's context is
  built on its own mesh (the whole mesh or the view of its regions); so is the
  context of a coupling role bound to a physics solved earlier. A physics alone
  whose read fields live on another mesh is solved by the coupled path too (a
  group of one, Newton's method), which carries the entity maps.
- **Entity maps.** Measured on dolfinx 0.11 (serial and 2 processes):
  `fem.form` accepts entity maps a form does not need, and a `fem.Constant` of
  the parent mesh may appear in a form on a sub-mesh when the maps are given.
  So the backend passes the cell maps of **every** view of the run to every
  form of a group whose members (or the fields they read) live on different
  meshes (`FenicsxContext.entity_maps`, then `context.form`, the member's and
  the block's `NewtonSolver`, the consistent reactions and the couplings'
  region quantities); groups on one mesh keep no maps, as before. The group's
  time, rate and θ constants stay single objects.
- **Pairs of meshes.** dolfinx relates a sub-mesh to its parent, not two
  sub-meshes to each other. A physics may read the field of a physics on the
  same mesh or on the whole mesh (either direction); two physics on two
  different parts of the regions, neither on every region, reading each other
  are refused with the reader, the field and both region lists (a composed map
  would lift this; no case needs it yet).
- **Contact on a restricted physics.** The continuity groups are built inside
  the physics' own sub-mesh (sub-meshes of the view, with entity maps to it),
  not as views of the parent as section 4 sketched: the block machinery of
  ADR 0020 sees the view as its whole mesh and needs no change apart from the
  one-sided interfaces, which join the outer boundaries as exterior faces of
  each group (`ds`, reactions). Coupling a broken field to other physics stays
  refused, as on the whole mesh.

Tests (serial and `mpirun -n 2`, same values):

- 1D layers, V on the middle layer, T on all three, both ends at T_s: the
  piecewise quadratic profile to 1e-9 K (P2), P = U j to 1e-9
  (`modules/multiphysics/tests/integration/test_joule_subdomain.py`).
- Test 5, wire in an insulating sleeve (`test_joule_across_meshes.py`):
  axisymmetric P2, T − T_s within 1e-7 relative in the wire and 1.1e-5 in the
  sleeve (the logarithm between nodes), terminal current and Joule power = U I
  to 1e-12, cut area 2π R₁ L; 3D on a Gmsh mesh, meshed section 0.22 % short of
  π R₁², T − T_s within 0.25 %, P = U I to 1e-8.
- Test 6, σ(T) two-way on a square of two halves (V on the left half, heat on
  both): segregated = monolithic to 1e-9 of the rise; the S1 workaround (V on
  both halves, σ = ε σ₀ on the right) differs by 2.1e-3, 2.2e-5, 2.2e-7 K for
  ε = 1e-2, 1e-4, 1e-6 (like ε). This is test 2 for the coupled case; test 2
  for heat alone is in PR 2.
- Contact resistance inside heat on layers a | b of a | b | c, the temperature
  on the one-sided interface b | c: probes and both flows exact to 1e-9
  (`modules/heat/tests/integration/test_heat_subdomain.py`).

The Petri dish benchmark (test 9) is a separate PR.
