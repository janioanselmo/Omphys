# ADR 0018: Physics are coupled through shared fields and coupling terms, solved segregated or monolithic by the core

- **Status:** Accepted (Jânio, 2026-12-08), with the answers to the questions below
- **Date:** 2026-12-08

## Context

Phase 2 of the roadmap brings coupled physics (RF-19, RF-23). The first target
is **electrothermal coupling (Joule heating)**, as in a reference model the author
has: electric currents and heat conduction in solids, 3D, electrodes in a Petri
dish. The equations are

```text
∇·(σ(T) ∇V) = 0                          electric currents, stationary / quasi-static
ρ c_p ∂T/∂t − ∇·(k ∇T) = σ(T) |∇V|²      heat, with the Joule source
```

so the coupling goes both ways: the electric field heats the material, and
the temperature changes the conductivity. Later couplings must fit the same
design: thermal expansion (heat → solid mechanics, and possibly mechanical
dissipation back), conjugate heat transfer with flow, Arrhenius damage
(`modules/multiphysics/README.md`, `modules/bio/README.md`).

The forces are:

- **Modules do not depend on each other (CLAUDE.md rule 3, ADR 0008).** A
  `PHYSICS` module (heat, electric) knows nothing of other physics; a
  `COUPLING` module (`omphys-multiphysics`) depends only on physics modules;
  the core knows no physics at all. Today the domain has an empty
  `omphys.domain.coupling` package and a study-level `coupling_strategy`
  (`monolithic` by default, `segregated`) that the backend ignores.
- **The formulation contract (ADR 0013).** Each physics publishes a
  formulation in `omphys.fenicsx` and builds its forms from a
  `FenicsxContext`: `stationary` (`a`, `L`, Dirichlet conditions, space),
  `mass`, `nonlinear` (`N(u; v)` built on the function `u` the backend gives
  it) and optional `boundary_quantities`. The backend owns solvers, time
  scheme, Newton, output and the manifest. ADR 0013 already notes that
  coupling needs *forms* so that segregated and monolithic strategies can
  combine them, and leaves "how forms of several physics are combined" to
  this ADR.
- **Values that depend on other physics (ADR 0015).** Expressions and tables
  may depend on the fields *of the physics they belong to*; fields of other
  physics are explicitly out of scope "until the coupling ADR". σ(T) in the
  electric physics is exactly that case. Material tables are the same:
  `FenicsxContext.material_expression` refuses a table in a variable the
  physics does not solve.
- **Newton and the θ scheme.** Field-dependent terms go through `nonlinear`
  and Newton (SNES) with a UFL Jacobian; the θ steppers evaluate `L` and `N`
  at tₙ and tₙ₊₁ by `ufl.replace`, with Rannacher start-up for
  Crank-Nicolson. A coupled transient has a physics with a time derivative
  (heat) and one without (quasi-static electric currents).
- **MPI (RF-24).** Same file, same result on any number of processes; every
  decision (convergence, errors) must be the same on every rank.
- **Early validation (RNF-11).** `omphys validate`, without the FEM engine,
  must report a coupling to a physics that is not in the model, a field that
  no physics solves, a wrong dimension, or a study step that solves one side
  of a coupling and not the other, with file, line and field.
- **Manifest and outputs.** The run manifest must say how the coupled system
  was solved (strategy, iterations, convergence) so a result can be judged.
- **Verification (rule 6).** A coupling needs the same evidence as a physics:
  an MMS of the coupled system with the expected rates, and analytical
  solutions; later a cross-check with the reference model.

What the code does today (`infrastructure/fenicsx/backend.py`): for each
study step the backend loops over the physics of the step, one after the
other, each with its own `FenicsxContext`, and keeps the last solution of
each physics in `states` (by label) to start the next step. Every physics is
on the whole mesh (`check_whole_domain`) and all share the one dolfinx mesh,
so a field of one physics can be used as a coefficient in the forms of
another without interpolation. Nothing passes a field from one physics to
another yet.

### How comparable tools do it

Only what is well known, for orientation:

- **Commercial multiphysics suites** add a coupling node that links two physics
  interfaces; for Joule heating it adds the resistive
  losses to the heat equation, and the temperature from heat transfer can be
  selected as the model input of temperature-dependent material properties.
  The study's solver can be fully coupled or segregated (groups of variables
  solved in turn); the user can change it in the solver sequence.
- **MOOSE** solves several variables in one nonlinear system (fully coupled,
  Newton or JFNK), with kernels that read the values of coupled variables. It
  also offers MultiApps with Transfers, where separate applications exchange
  fields and may iterate to a fixed point (Picard), for loosely or tightly
  coupled problems with different meshes or time steps.
- **FEniCS / dolfinx** offers mixed elements (one function space with
  several sub-fields) and block assembly of several function spaces
  (blocked or nest PETSc matrices); recent dolfinx releases also accept
  lists of forms and functions in their nonlinear problem. There is no
  coupling framework: the user writes the coupled forms.

## Options

All options share one observation: a physics formulation can take a field of
another physics as an ordinary UFL coefficient (a dolfinx `Function` on the
same mesh). Whether that function is frozen (the last iterate of the other
physics) or an unknown of the same Newton system is a choice of the solver,
not of the formulation. The options differ in what the backend does with it.

### A. Monolithic: one system, all residuals together, one Newton

The residuals of the coupled physics, `F_i = a_i(u_i) − L_i + N_i(u_i) +
(coupling terms on i)`, are solved together; the Jacobian has blocks
`J_ij = ∂F_i/∂u_j` derived by UFL (`ufl.derivative`), so the off-diagonal
blocks (∂F_heat/∂V from the Joule source, ∂F_electric/∂T from σ(T)) come out
of the forms automatically. Two ways in dolfinx:

- **Mixed element:** one space `V × T`; each formulation would have to work on
  sub-functions (`split`), which changes the contract (a formulation builds
  its own space today).
- **Block system:** each physics keeps its own space (and its own degree, see
  ADR 0017); the backend assembles a block matrix or a nest
  matrix from the list of residuals and unknowns.

- **Pros:** quadratic Newton convergence for the whole system; robust for
  strong two-way coupling (σ(T) with large dσ/dT, thermal runaway); the θ
  scheme sees one residual; no extra tolerance to tune.
- **Cons:** larger systems: a direct solver needs more memory and time per
  factorisation, and iterative solvers need block (field-split)
  preconditioners that depend on the physics; every term must be
  differentiable; a failing Newton gives little hint of which physics is the
  problem; one-way couplings pay for a system they do not need.

### B. Segregated (staggered): each physics solved in turn, fields exchanged, iterated to a fixed point

In each step (each time step for transients) the backend solves the coupled
physics one after the other (Gauss-Seidel order), each with its own
formulation and solver path (linear or Newton), the other fields frozen at
their latest values, and repeats until the fields agree (Picard / fixed-point
iteration), with a tolerance, an iteration limit and optional
under-relaxation.

- **Pros:** reuses each physics' solver path and preconditioner as it is
  today; small systems, cheap per iteration, scales to large 3D models with
  iterative solvers; one-way couplings take one pass with no iteration; easy
  to report which physics did not converge; the electric field is often
  nearly independent of T, so for Joule heating a few iterations suffice.
- **Cons:** linear (at best) convergence of the outer loop; it may converge
  slowly or diverge for strong coupling, which then needs relaxation or a
  smaller time step; a transient with only one pass per time step ("loose"
  staggering) loses accuracy and stability, so it must iterate per time step;
  the matrix of a physics whose coefficients depend on another field is
  reassembled each iteration (factorisation reuse lost).

### C. Both, chosen per study (or step) in the model file

The same forms feed either strategy; the model chooses (`coupling_strategy`
already exists in the study schema).

- **Pros:** the user picks speed or robustness per problem, as in commercial multiphysics suites; the
  two strategies check each other in the verification tests (same converged
  answer); the formulation contract is the same for both.
- **Cons:** two code paths in the backend to keep and test; two sets of
  settings to document.

### How a COUPLING module plugs in

Whatever the strategy, two kinds of cross-physics data exist, and they need
different machinery:

1. **Property or value dependences** (σ(T), k(c), h(T) on a surface of
   another physics): data only. The core can provide them with no physics
   knowledge, by making the fields of other physics available to tables and
   expressions. No coupling module is needed.
2. **Coupling terms** (the Joule source σ|∇V|², thermal strain in the
   stress, an interface flux between fluid and solid): physics knowledge, so
   they belong to a `COUPLING` module. The module receives the unknowns, test
   functions and contexts of the physics it couples, by role, and returns
   residual contributions, each attached to the physics whose equation it
   enters. It never builds a solver.

Alternatives for (2) were: let the coupling module *wrap* the physics
formulations and return a new combined formulation (more powerful, but each
coupling module would re-implement the combination and the strategies), or
let one physics declare "extension points" that a coupling fills (makes the
physics aware of couplings). Returning residual contributions keeps the
physics ignorant of couplings and leaves solving to the core.

## Decision

**Option C, implemented segregated first. Fields of other physics become
ordinary coefficients that any formulation, table or expression may use;
coupling terms come from `COUPLING` modules as residual contributions; the
core groups the physics of a step by their dependences and solves each
group by the chosen strategy.**

### 1. The model file (Joule heating)

```yaml
schema_version: 1
name: petri_dish_electrodes
geometry: {space: 3d, source: {cad: {file: dish.step, unit: mm}}, ...}
materials:
  medium:    {library: bio/culture_medium, regions: medium}   # electrical_conductivity table in temperature
  electrode: {library: metals/platinum, regions: [anode, cathode]}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: anode_top, electric_potential: 5 V}
      - {type: ground, boundaries: cathode_top}
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: convection, boundaries: [lid, walls], heat_transfer_coefficient: 5 W/(m^2*K),
         external_temperature: 37 degC}
    initial: {temperature: 37 degC}
couplings:
  joule:                                    # label, like physics labels
    type: joule_heating                     # from the omphys.couplings entry points
    physics: {electric: electric, heat: heat}   # role of the coupling -> physics label
    # regions: [medium, anode, cathode]     # optional; default: where both physics apply
studies:
  main:
    coupling_strategy: segregated           # monolithic | segregated (study default)
    steps:
      - type: transient
        span: {end: 600 s, step: 5 s}
        physics: [electric, heat]           # both sides of the coupling in the same step
        coupling: {tolerance: 1e-6, max_iterations: 30, relaxation: 1.0}  # segregated loop
```

σ(T) needs nothing in the coupling: the medium's `electrical_conductivity`
is a table in `temperature` (or, once material expressions exist, an
expression), and the electric physics gets the temperature of `heat` because
`heat` is solved in the same step. An expression in a condition of the
electric physics may likewise read `temperature` (section 5).

`couplings` is a mapping of labels, like `physics` and `studies` (the list in
the architecture sketch becomes a mapping). `physics:` binds the **roles**
the coupling interface declares to physics labels; roles, not `from`/`to`,
because many couplings act both ways. The schema stays `schema_version: 1`:
the change only adds keys. A step may override the study's
`coupling_strategy` and gives the settings of the outer loop in `coupling:`.

### 2. Domain (pure Python)

`omphys.domain.coupling` gets, replacing the planned `Coupling` and
`CouplingDirection`:

- **`CouplingRole`**: a name (`electric`, `heat`) and the fields the bound
  physics must solve, by name and dimension (`electric_potential` V,
  `temperature` K). Roles match by fields, not by physics type, so
  `joule_heating` also binds a `bioheat` physics that solves `temperature`.
  A role may also list the material properties the coupling reads
  (`electrical_conductivity`, S/m).
- **`CouplingInterface`**: published by a coupling module (entry-point group
  `omphys.couplings`, as ADR 0012 anticipated), with a name, its roles, the
  roles whose equations it writes into (`writes`: `heat`) and the fields it
  reads (`reads`: `electric.electric_potential`, plus `heat.temperature`
  through σ), and `ParameterSpec`s for its own parameters, if any (none for
  Joule heating; an expansion coefficient reference temperature for thermal
  expansion).
- **`CouplingSetup`**: label, interface, role bindings, regions (default:
  the regions where all bound physics apply), parameters. Checked against its
  interface on construction, as `PhysicsSetup` is.
- **Dependence graph.** `SimulationModel` builds, for each study step, a
  directed graph whose nodes are the physics of the step and whose edges
  "A needs a field of B" come from (i) couplings (`writes` ← `reads`), (ii)
  material tables and (iii) expressions of A that name a field of B. Its
  strongly connected components are the **coupled groups**; the groups in
  topological order are the solve order. Electric ↔ heat with σ(T) is one
  group; with constant σ the group splits and electric is solved once, then
  heat (one-way, no iteration).

`SimulationModel` validation adds, each problem with its `ProblemPath`:

1. the coupling type is known; every role is bound, to an existing physics
   label, and no physics is bound to two roles of one coupling;
2. each bound physics solves the role's fields with the right dimension;
3. the coupling's regions lie inside the regions of every bound physics and
   are not empty; the materials there have the properties the coupling reads;
4. a field named by a coupling, table or expression is solved by exactly one
   physics in the model (a name solved by two physics, e.g. two heat setups,
   is ambiguous and reported; qualified names may come later);
5. in each study step, every field a solved physics needs is either solved
   in the same step or by an earlier step of the same study (then it is
   frozen at that result); otherwise the step is reported ("step 2 solves
   `heat` but the coupling `joule` needs `electric_potential`, which no step
   up to it solves");
6. a coupling of the same type between the same physics appears at most once;
7. a transient step where a coupled group has no physics with a time
   derivative is allowed (it is solved as a sequence of stationary problems);
8. `coupling:` settings are valid (tolerance in (0, 1), at least one
   iteration, relaxation in (0, 1]); `monolithic` is refused with a clear
   message until phase 3 ships it.

`Study.coupling_strategy` stays and becomes the default of its steps;
`Stationary` and `Transient` gain an optional strategy and a
`CouplingSettings` value object (tolerance, maximum iterations, relaxation).

### 3. Application

- The Pydantic schema gains `couplings` and the step's `coupling:`;
  conversion looks interfaces up in a `CouplingCatalog` port (like
  `PhysicsCatalog`), so `omphys validate` checks couplings without the FEM
  engine.
- The scope of the expressions of a physics (ADR 0015) is extended with the
  fields of the other physics of the model, with their dimensions; the
  dependence analysis then names the physics each expression reads, which
  feeds the dependence graph.
- `omphys modules` lists couplings with the physics they need.

### 4. Infrastructure (FEniCSx)

**Contract for coupling modules.** A coupling module publishes, in a new
entry-point group `omphys.fenicsx.couplings` (named like the coupling), an
object satisfying

```python
class FenicsxCoupling(Protocol):
    def terms(self, group: CoupledGroup, setup: CouplingSetup) -> list[CouplingTerm]: ...
```

`CoupledGroup` gives, by role: the physics' `FenicsxContext`, its unknown
`u` (a dolfinx `Function`), its test function and its space. A
`CouplingTerm` is a UFL form linear in the test function of one role, added
to that physics' residual `a(u) − L + N(u)` (so a source enters with a minus
sign), plus whether the core may treat it as independent of the target's
own unknown. Joule heating returns one term on `heat`:

```python
sigma = ctx_e.material_expression("electrical_conductivity", group.fields)
q = sigma * ufl.inner(ufl.grad(V), ufl.grad(V))
return [CouplingTerm("heat", -q * v_T * ctx_h.dx(setup.regions))]
```

Optionally, like `boundary_quantities`, a coupling may report region
integrals (`region_quantities`: total Joule power in W per region), recorded
in the manifest; for Joule heating this gives the energy check P = Σ V·I over
the electrodes.

**Fields of other physics in the contexts.** `FenicsxContext` gains
`fields`, a mapping from field name to the dolfinx functions of the *other*
physics the step can see (members of the group, or results of earlier
groups and steps). `value(...)` and `material_expression(...)` merge them
into the fields the formulation passes, so a table of σ in `temperature`
works in the electric formulation, which only passes
`{"electric_potential": u}`. The electric formulation writes
`a = σ ∇V·∇v dx` with σ = `material_expression(...)`; σ contains the function
T, and the formulation never knows whether T is frozen or an unknown.

A formulation still decides between `a` and `nonlinear` by its *own* field
(`depends_on` on its own field name): σ(T) is linear in V, so it stays in
`a`. The backend must then reassemble `a` whenever a field it contains
changes (each outer iteration, each time step); as with `context.time`
(ADR 0013 note), the backend detects coefficients of other physics in `a`
from the form's coefficients and disables the "assemble once" path for it.

**Backend loop.** For each step, the backend asks the domain for the
coupled groups in order. A group of one physics is solved exactly as today.
A larger group is solved by its strategy:

- **Segregated** (phase 2): build every formulation and coupling term once
  per step on functions that persist; then, per stationary solve or per time
  step, sweep the physics in group order (the order of the step's
  `physics:` list, then of the model), solving each with its usual path:
  linear when its residual is affine in its unknown with fixed coefficients,
  Newton otherwise (a coupling term on it that depends on its unknown sends
  it to Newton). After each sweep, assemble every residual of the group with
  the current fields; converged when each residual norm has dropped by
  `tolerance` from the first sweep **and** the relative change of each field
  (L2) is below `tolerance`. Norms are global (MPI all-reduce), so every
  rank takes the same decision. Relaxation `ω` blends each new field with
  the previous one. Not converging in `max_iterations` is an error naming
  the physics with the largest residual and suggesting relaxation or a
  smaller time step.
- **Monolithic** (phase 3): the residuals of the group (with coupling terms)
  and their unknowns go, as lists, to a blocked nonlinear problem; UFL
  derives all blocks of the Jacobian. Each physics keeps its own space,
  formulation and degree; no mixed element. The linear solver is direct by
  default; iterative solves need field-split preconditioning, configured
  later.

**Transient steps.** A physics with a mass form gets the θ scheme as today
(its residual θ-weighted between tₙ and tₙ₊₁, coupling terms included, which
needs the old values of every field the term reads; the backend keeps them).
A physics without a mass form in the group (quasi-static electric currents;
`mass` may return `None`, an extension of the contract) is imposed at tₙ₊₁ in
full. Rannacher start-up applies to the group as a whole. The segregated
loop iterates inside each time step (one pass per time step is not offered:
it changes the accuracy and stability of the scheme silently).

**States, outputs and manifest.** `states` keeps one function per physics
label as today. Each physics keeps its own output files. The manifest gains,
per study step, `coupling`: the groups, the strategy, outer iterations
(total and maximum per time step), the final residual of each physics, and
any coupling quantities.

### 5. Expressions and tables that read other physics (ADR 0015)

Lifting ADR 0015's restriction:

- An expression of a physics may name any field solved by another physics of
  the model (`temperature` in a condition of `electric`, `electric_potential`
  in a heat source). It is a `field` dependence for `varies_in`, so a
  parameter that already accepts the physics' own fields accepts them;
  the dimension check uses the other field's dimension.
- A material table may be in the field of any physics (σ in `temperature`).
  Material properties written as expressions stay a separate step (ADR 0015,
  out of scope), but the same rule will apply to them.
- Each such reference is an edge of the dependence graph, so the step must
  solve or have solved that field (validation rule 5).

Limits: fields only by bare name (unique in the model); no gradients or
derived quantities of other fields in expressions (σ|∇V|² is a coupling term,
not an expression); Dirichlet values still may not depend on fields; the
reference is to the same mesh and the same instant (no time lag, no
transfer between meshes).

### 6. First modules

- `omphys-electric` (`PHYSICS`): `electric_currents`, field
  `electric_potential` (V), property `electrical_conductivity` (S/m),
  conditions `electric_potential`, `ground`, `normal_current_density`,
  natural insulation, source `current_source` (A/m³, mainly for MMS),
  boundary quantity `current` (A); stationary, and quasi-static in transient
  steps (no mass form); axisymmetric supported.
- `omphys-multiphysics` (`COUPLING`, depends on heat and electric):
  `joule_heating` with roles `electric` (field `electric_potential`, property
  `electrical_conductivity`) and `heat` (field `temperature`), writing into
  `heat`.

## Verification plan

- **Electric alone** (phase 1): MMS in 2D and 3D (rates p+1 in L2); coaxial
  cylinders (log potential, axisymmetric too); a bar with a uniform field and
  resistance `R = L/(σA)` checked through the boundary `current`.
- **Coupled MMS:** manufactured V and T in 2D with σ(T) = σ₀(1 + α(T − T₀)),
  stationary, all source terms derived from the model data; L2 rates for both
  fields with P1 and P2, with segregated and (phase 3) monolithic giving the
  same discrete solution to the tolerance. In time: the same with T
  depending on t, backward Euler order 1 and Crank-Nicolson order 2 for the
  coupled system.
- **Analytical, constant properties:** a wire of radius R with a voltage U
  over its length L and fixed surface temperature T_s:
  `T(r) = T_s + σ (U/L)² (R² − r²) / (4k)` (3D and axisymmetric).
- **Analytical, σ(T) (nonlinear, two-way):** with electrodes that are
  equipotential and isothermal at the same temperature T₀, and all other
  boundaries insulated electrically and thermally, the temperature is a
  function of the potential alone:
  `∫_{T₀}^{T} k(s)/σ(s) ds = (V − V₁)(V₂ − V)/2`, in any geometry. With
  constant k and σ = σ₀/(1 + β(T − T₀)) it gives T(V) in closed form; a
  1D bar and a 3D block with the same electrodes both check it.
- **Energy:** total Joule power equals V·I at the electrodes (steady,
  insulated sides) and, in a transient, the stored energy plus the losses.
- **MPI:** every test serial and with `mpirun -n 2`, same iterations.
- **Cross-check with an independent reference solution** (phase 4): the author's Petri dish model,
  same mesh source and properties, comparing temperature and potential at
  probes, total current and Joule power, documented with the differences
  (`docs/how-to` guide on comparing with another code).

## Alternatives considered

- **Only monolithic (A):** simplest backend story and most robust, but every
  coupled model pays for the large system, iterative solvers need
  physics-specific block preconditioners before anything runs at scale, and
  one-way couplings gain nothing.
- **Only segregated (B):** cheapest to build and enough for Joule heating
  with moderate dσ/dT, but RF-23 asks for both, and strong couplings
  (thermal runaway, thermo-mechanics with contact) need the monolithic path.
- **Mixed element for the monolithic path:** one space for all fields would
  force formulations to work on sub-functions of a space they did not build,
  breaking ADR 0013; block systems keep each formulation as it is.
- **Coupling modules that wrap formulations:** see "How a COUPLING module
  plugs in": each coupling would re-implement combination and strategies.
- **Field transfer between separate meshes (MOOSE MultiApps style):** needed
  for different meshes per physics or different time scales; out of scope
  while all physics share one mesh.
- **Require a coupling entry for every property dependence:** explicit, but
  σ(T), k(c), h(T)… would each need a coupling type, and the data already
  say what they depend on; the dependence graph and the validation report
  make the implicit coupling visible instead.

## Consequences

- Physics modules stay independent: they take other fields as coefficients
  without knowing which physics solves them; cross-physics terms live in
  `omphys-multiphysics` and its successors.
- `FenicsxContext` grows (`fields`; `mass` may return `None`), as ADR 0013
  allows, without breaking existing formulations; a new protocol,
  `FenicsxCoupling`, and two entry-point groups (`omphys.couplings`,
  `omphys.fenicsx.couplings`) join the module contract.
- The backend changes from "loop over physics" to "loop over coupled groups";
  the θ steppers must handle a group (several residuals, some without mass)
  and keep old values of every field. This is the largest change and is done
  segregated first.
- A bilinear form with coefficients from other physics is reassembled when
  they change; models that do not couple keep today's speed.
- `omphys validate` reports coupling problems and the solve order before any
  FEM run; the manifest records how the coupled system converged.
- The study-level `coupling_strategy` default must be settled (question 1).

### Out of scope

- Different meshes per physics, transfers between meshes, different time
  steps per physics (sub-cycling), co-simulation with other codes (preCICE).
- Physics on part of the geometry (today every physics is on the whole mesh):
  the Petri dish may need electric currents only in the medium and the
  electrodes; that needs sub-meshes and its own ADR (question 4).
- Frequency-domain (AC) electric currents with displacement currents and
  complex fields; electromagnetic heating beyond resistive losses.
- Interface couplings on internal faces (conjugate heat transfer, contact
  resistance), which need `dS` integrals; the contract allows them (a term
  is any form), the context does not offer interior-facet measures yet.
- Field-split preconditioners, Anderson/Aitken acceleration of the
  segregated loop, adaptive time steps.

## Implementation plan

1. **`electric_currents` physics module** (stationary, quasi-static in
   transient steps), with MMS, analytical cases, theory page and tutorial;
   independent of everything below.
2. **Coupling framework, segregated, and `joule_heating`.** Domain
   (`CouplingRole`, `CouplingInterface`, `CouplingSetup`, dependence graph,
   validation rules), schema and `omphys validate`; fields of other physics
   in expressions and material tables; `FenicsxContext.fields`;
   `FenicsxCoupling`; the backend's group loop with the segregated strategy
   (stationary and transient); `omphys-multiphysics` with Joule heating; the
   verification above (wire, σ(T) potential-temperature relation, coupled
   MMS in space and time), serial and MPI.
3. **Monolithic strategy:** blocked nonlinear problem over the group, θ
   scheme on the group, equal answers to segregated in every coupled test,
   Newton iterations reported; a first field-split option for iterative
   solves if a benchmark needs it.
4. **Validation against the reference model** of the electrodes in a Petri dish
   (needs the case files and, if required, physics on sub-domains).

### Item 2 done (2026-12-09)

Segregated strategy and `joule_heating` (module `omphys-multiphysics`), as
decided above, with these measured numbers (serial and `mpirun -n 2`, same
values and iterations):

- Wire, 2D axisymmetric, P2: T(0) and T(R/2) exact to 1e-9 K; Joule power
  equals U I to 1e-9.
- Kohlrausch relation with σ(T) as a linear two-point table (exact, so the
  table is σ₀(1 + β(T − T₀)) rather than σ₀/(1 + β(T − T₀)), which a table
  would only approximate): T − T₀ within 2e-10 (1D, P2) and 1e-8 (3D block,
  P2) relative; 10 fixed-point iterations to a tolerance of 1e-10.
- Coupled MMS (σ(T) and Joule, sources written as expressions, pointwise
  error off the nodes): P1 1.99, P2 3.11 in 2D; in time (1D, P2), backward
  Euler 0.98 and Crank-Nicolson 2.08, 4 to 5 iterations per step.
- The 3D wire was not run (the axisymmetric one covers the formula); the
  transient energy balance is not checked yet.

Implementation notes: groups linked by needs march together in time (one
cluster); a physics that reads nothing, receives no term and is read by none
keeps the former path, unchanged; members are solved with Newton (a linear
member converges in one iteration); a physics whose field is broken on an
interface (contact, ADR 0020) cannot be coupled yet.

### Item 3 done (2026-12-09)

Monolithic strategy, as decided in section 4: `coupling_strategy: monolithic`
is accepted by `omphys validate` and solved by `omphys run`. Each coupled group
is one block system whose rows are the members' residuals exactly as the
segregated strategy builds them (θ scheme, coupling terms, quasi-static rows
without mass) and whose unknowns are the members' functions, each in its own
space; the core's `NewtonSolver` takes the list of rows (the block path built
for contact resistance, ADR 0020) and UFL derives every Jacobian block. One
PETSc matrix (`kind="mpi"`), the step's linear solver. No new file: the
`_Block` of `coupled.py` and `blocks.block_norms`.

- **Settings.** The step's `solver:` (Newton's tolerances and iteration
  limit); `coupling:` stays the segregated loop's. Rows of different physics
  have different units (A and W), so the whole-residual test of SNES is
  followed by a per-physics one, ‖R_i‖ ≤ rtol ‖R_i(0)‖ (or ≤ atol), with up to
  three more Newton runs; the report gives each member's relative residual.
  Newton's iterations are reported as the group's `iterations`.
- **Measured** (serial and `mpirun -n 2`, same numbers and iterations):
  Kohlrausch 1D and 3D, monolithic = segregated to 4e-11 K (1D) and 7e-10 K
  (3D), 5 Newton iterations against 11 sweeps; Newton's residual norms 4.1e8,
  2.7e7, 5.8e4, 8.9e2, 0.50, 5.8e-7 (quadratic, local order 1.8). Strong
  coupling (σ = σ₀(1 + β(T − T₀)), β = +0.02 1/K, T − T₀ = 319 K): the fixed
  point does not converge in 100 iterations, Newton's method takes 11 and
  meets the Kohlrausch relation to 4e-5. Coupled MMS with both strategies:
  P1 1.99, P2 3.11; backward Euler 0.98, Crank-Nicolson 2.08; 4 Newton
  iterations per stationary solve against 5 sweeps, 2 per time step against
  4 to 5.
- **3D wire and transient energy balance** (Jânio, 2026-12-09, answer 1 to the
  questions of PR #89: in this item). Wire on a Gmsh mesh of a cylinder (P2,
  first-order geometry): T(0) and T(R/2) − T_s within 1.7e-3 relative, the
  facetted section being 0.12 % short of πR² (measured through the current);
  Joule power = U I to 1e-8. Energy balance at every time step (1D, P1, σ(T),
  convection only): ρc_p ∫(Tⁿ⁺¹ − Tⁿ)/Δt = θ(P − Q)ⁿ⁺¹ + (1 − θ)(P − Q)ⁿ,
  every term integrated from the nodal fields of the probes, closes to 3e-13
  of the Joule power, backward Euler and Crank-Nicolson, both strategies.
- **σ linear in T in the Kohlrausch case** (answer 2): kept; why in
  `docs/theory/multiphysics.md` (the two-point table is exact for it).
- **Not done here** (separate items): field-split preconditioners for
  iterative solves of the block system; adaptive coupled time steps; Anderson
  acceleration of the segregated loop; coupling with contact resistance.
  Notes for them: the adaptive step would be simple on top of this, since the
  monolithic group is one Newton solve per step, so the single-field
  controller (ADR 0023: two half-steps, error estimate, retry) only needs the
  group's fields in its error norm and the block solve as its step; Anderson
  acceleration would sit in `_iterate` (a short history of sweep differences
  per member, a small least-squares problem per sweep, global norms), also
  self-contained.

### Note (2026-12-09): thermal expansion (heat → solid)

`thermal_expansion` in `omphys-multiphysics`, one-way: roles `heat`
(`temperature`) and `solid` (`displacement`, residual N/m³, property
`thermal_expansion_coefficient` in 1/K), required parameter
`reference_temperature` (K). The solid receives the thermal strain
**ε**_th = α(T − T_ref)**I**. Choices (pre-approved until the first release,
recorded here):

- **Eigenstrain extension point in the solid.** The coupling does not import
  `omphys-solid`; the solid formulation publishes in its context's `store`
  (key `solid.eigenstrain`) a function `add(eps, v)` that records a 3×3
  eigenstrain and returns σ\*(ε\*):ε(v), with σ\* computed for its own
  hypothesis (3D/axisymmetric, plane strain with σ_zz, plane stress with λ\*).
  The coupling subtracts it from the residual. The same point will serve
  other eigenstrains (moisture swelling, piezoelectric strain, initial strain).
  A store entry rather than a protocol method, so no core type changes; if a
  second physics takes eigenstrains, promote it to a documented optional
  method of the formulation.
- **Derived fields see the eigenstrain.** Derived fields are built in a fresh
  context; the backend now copies a coupled member's `store` into it
  (`MemberResult.store`, `write_derived_fields(store=...)`), so the von Mises
  stress subtracts the thermal strain. Reactions need nothing: they come from
  the member's residual, coupling terms included.
- **Solid is quasi-static.** `solid_mechanics` and
  `solid_mechanics_plane_stress` now set `quasi_static=True`: in a transient
  step the solid is solved at every instant with that instant's temperature
  (no initial value needed). When elastodynamics lands (ADR 0028), the dynamic
  response replaces this for transient steps; quasi-static thermal stress will
  then need a physics setting (e.g. `dynamics: quasi_static`) or the
  generalized-α path with negligible inertia. To decide then.
- **α per coupling region**, zero elsewhere; a constant or a table in
  temperature (a secant coefficient about T_ref), not a table in another field.
- **Not done:** the thermal stress back into the heat equation
  (thermoelastic damping, two-way), temperature-dependent E and ν are already
  read by the solid, a stress-free temperature per region (one T_ref per
  coupling; use two couplings with `regions:` for two), heat on a sub-mesh
  (ADR 0025) with the solid on the whole mesh.

Measured (serial and `mpirun -n 2`): see `docs/theory/multiphysics.md`,
"Thermal expansion (thermal stress)".

### Note (2026-12-09): adaptive coupled time steps and accelerated fixed point

Pre-approved until the first release (Jânio, 2026-12-09); ticket
`COUPLING_SEGREGATED_JOULE`.

- **Adaptive steps in coupled groups.** The ADR 0023 controller (step
  doubling, error per step, output instants hit exactly, backward Euler start
  of Crank-Nicolson, failed solves retried at a quarter, Newton's continuation
  only as the last attempt at `min_step`) runs on the whole cluster, either
  strategy. The error is `max_i e_i`, `e_i` ADR 0023's relative estimate on
  member i's own field (its own maximum norm and size): a weighted maximum
  norm with one weight per field. A single norm over the concatenated values
  would mix units (V with K) and let the larger number hide the smaller
  field's error. Quasi-static members are measured too. The domain now refuses
  adaptive steps only for coupled physics with inertia (second-order fields),
  whose estimate (Zienkiewicz-Xie, ADR 0028) is per field and not yet on the
  coupled step. The manifest's `coupling` entry gets `adaptive` (counts, the
  smallest and largest step, and `steps_s`, the accepted steps).
- **Acceleration of the segregated loop** (`coupling.acceleration: none |
  aitken | anderson`, `coupling.history` for Anderson, default 5): the sweep,
  without relaxation, is the fixed-point map of all the group's fields; after
  a sweep that has not converged the next start is Aitken's
  `x + ω_k f_k` (dynamic ω, the first being `relaxation`, |ω| ≤ 2) or
  Anderson's (Walker and Ni's form, mixing factor `relaxation`). Each member's
  values are divided by the norm of its field after the first sweep, so the
  inner products add relative changes (the measure of the convergence test).
  The monolithic strategy ignores it.

Measured (serial and `mpirun -n 2`): coupled MMS (1D, P2) error at the end
∝ tol^0.51 (backward Euler) and tol^0.64 (Crank-Nicolson), steps ∝ tol^-0.50
and tol^-0.27, both strategies; copper wire heated from 293 K, tolerance 1e-6:
within 1.6e-3 K of a 1.5 s fixed step over a 14.1 K rise, 42 steps instead of
400, none rejected or failed. Kohlrausch bar (1D, P2, tolerance 1e-11),
sweeps plain / `relaxation: 0.5` / Aitken / Anderson: moderate coupling
11 / 49 / 8 / 7; strong coupling (319 K rise) not converged in 200 / 39 / 21 /
25. Tests: `modules/multiphysics/tests/integration/test_joule_adaptive.py`,
`test_joule_acceleration.py`.

### Note (2026-12-10): field-split preconditioner of the monolithic block system

Pre-approved until the first release (Jânio, 2026-12-09); ticket
`COUPLING_SEGREGATED_JOULE` (its "precondicionadores por blocos" item).

- **Where the option lives.** `solver: {linear_solver: fieldsplit, fieldsplit:
  {type, blocks}}`, not `coupling:`: the monolithic Newton's method already
  follows the step's `solver:` settings and `coupling:` stays the segregated
  loop's (with its warning). The domain refuses it in a step solved
  `segregated`, in a step without a coupled group, with a block naming no
  coupled physics, and `schur` for a group of more than two physics; a physics
  solved alone in such a step gets the `iterative` solver.
- **Matrix.** The block system stays one `kind="mpi"` matrix (no `MatNest`):
  each physics' split is the contiguous range of its owned rows on each
  process, an index set with the field's block size. PETSc `PCFIELDSPLIT`
  inside flexible GMRES (restart 100, right-preconditioned, so the test is on
  the true residual); `multiplicative` (block Gauss-Seidel in solve order) by
  default, `additive`, or `schur` (full factorisation, `selfp`).
- **Blocks.** One V-cycle each: BoomerAMG for a scalar field, GAMG for a
  vector field with the rigid-body modes as near-null space (composed on the
  split's index set, which `PCFIELDSPLIT` hands to the sub-matrix), or LU
  (MUMPS) by `blocks: {label: lu}`.
- **Options.** dolfinx's `NonlinearProblem` deletes its options once the SNES
  has read them, but the sub-solvers are created at the first set-up inside a
  solve: their options are put in PETSc's database around each solve and
  removed after (`FieldSplit.scope`), also for the continuation's problem.
- **Manifest.** `coupling[].linear_solver` of every monolithic step: the
  solver, Newton and linear iterations and their ratio.

Measured (`mpirun -n 2`): same answers as the direct solver to the solver
tolerance; linear iterations per Newton iteration 8.3 / 8.7 / 9.3 on a 3D
copper wire of 8 880 / 31 566 / 110 232 unknowns, 12.2 / 12.8 / 13.3 on the
strongly coupled 3D Kohlrausch bar. The field split is not faster below
some 3·10⁴ unknowns (direct 5.3 s, split 6.2 s at 31 566); at 110 232 it
takes 14–17 s against 36.6 s. GMRES with one GAMG over the whole block matrix
(`iterative`) took 222 s and 46 Newton iterations at 8 880 unknowns and did
not finish in 900 s at 31 566. Table in
`docs/how-to/choose-a-coupling-strategy.md`. Thermal expansion (heat → solid)
is one-way, so it has no block system; the vector-block path (GAMG with
rigid-body modes) is checked on a synthetic two-way thermoelastic system
(`core/tests/integration/test_fieldsplit_blocks.py`).

### Note (2026-12-11): gradients of other fields in `pde` coefficients (ADR 0026, item 7)

Section 5's "no gradients of other fields in expressions" is lifted for the
coefficients of a `pde` physics only (ADR 0026, answer 4): they may read
`diff(<field>, <coordinate>)` of any field of the model. Two consequences
here:

- **Placeholders.** The forms of a cluster are built on placeholders that
  `ufl.replace` swaps for the members' functions. They were DG0 functions, and
  UFL folds the gradient of a cell-wise constant to zero when the form is
  written, so a `diff` of another member's field vanished silently. They are
  now continuous P1 functions (`coupled._placeholder`); nothing else changes.
- **Written roles check the residual unit** (ADR 0026, section 6): a physics
  that declares `PhysicsInterface.residual_unit` (a `pde` declares its
  `source_unit`) bound to a role the coupling writes into must have the
  dimension of the role's `residual_unit`, or `omphys validate` reports it at
  `couplings.<label>.physics.<role>`. The dedicated modules declare none and
  satisfy their roles by construction.

- **Essential values that read another physics' field** (2026-12-26, species). A fixed
  `concentration` may be Sieverts' law, $K_s(T) \sqrt{p}$. `FenicsxContext.dirichlet` keeps such a
  value apart (`field_conditions.FieldCondition`) and the backend interpolates it again before
  each solve of the physics, on its own or as a member of a segregated group; the field may live on
  another mesh of the family. Which parameters may do so is the module's choice (`varies_in`).
  The validation refuses it when the field is solved in the same **monolithic** block: the
  condition's row would need the derivative in the other field. *Rejected:* imposing the value by a
  large transfer coefficient, which needs nothing from the core but puts a term $10^6$ times the
  others in the residual, and the relative test of Newton's method (ADR 0029) loosens by as much
  for the equations inside.

### Note (2026-12-27): rules of the whole model

`CouplingInterface.model_rules`, like `PhysicsInterface.model_rules` (ADR 0026): functions
`(model, setup, step)`, called for each study step that solves a physics the coupling writes
into, once nothing else is wrong in the model. Their paths start at the root of the file. The
terms raise what the same functions find, so `omphys validate` and the run agree. First uses:
`thermal_expansion` (a coefficient that is neither a constant nor a table in the temperature)
and `joule_heating` (an electric contact with the temperature on one side only). The field is
optional; a coupling without it behaves as before.

### Note (2026-12-28): quadrature of the Jacobian of an axisymmetric block

- *Defect.* UFL estimates the degree of the quadrature of each form apart. A source or a condition
  that varies in space raises that of the residual, and is not in the derivative: 9 and 7 in a
  manufactured thermoelastic model. The two rules integrate polynomials alike, but not the terms in
  1/r of an axisymmetric model, so the matrix is not the derivative of the residual. Newton's method
  then converges linearly (a factor of about 5 per iteration), also for a linear problem, and a
  group could stop with an error before the tolerance. No wrong result: what is solved is the
  residual.
- *Decision.* In a monolithic group of an axisymmetric model, each block of the Jacobian is
  integrated with the degree of the residual of its row, where its own is lower. An explicit degree
  is kept. Everything else is compiled as before: other spaces, segregated groups, single physics
  and the integrals whose degrees are the same.
- *Rejected:* the degree of the Jacobian for the residual (it would change what is solved, and
  integrate the data worse); a fixed degree for all; the same in every space (more points in every
  assembly for terms that are integrated alike).
- *Measured* (a manufactured thermoelastic model about an axis, tolerance 1e-10): displacement form,
  1 iteration, where it stopped with an error on every mesh; mixed form, 2 iterations where it took
  9, 8, 6 and 5 on meshes of 1/4 to 1/32. Assembly of the matrix 1.2 to 1.3 times as long on the
  finest. Of 309 fields of the groups in the tests, 292 keep their bits; the others change by up to
  1e-10, what the tolerance leaves: solved to 1e-13 without this change, they are those of now.
- *Extended on the same day.* The rule holds in every group and for one physics solved on its own
  by Newton's method (stationary, and the time steps of first order), and only where the derivative
  divides by the position: the other terms are integrated alike, and keep their form and its cost.
  - *Segregated groups.* A linear solid with a periodic condition took 14, 12 and 9 iterations on
    meshes of 1/4, 1/8 and 1/16, and one with an elastic interface 10, 9 and 6; both take 1. A
    member whose matrix is kept (affine in its field) took 1 already, but solved the system of the
    lower degree: it left 1.2e-4 to 5.9e-6 of the residual that the run reports, and its field was
    2e-5 to 3e-7 away, under 1/100 of the error of the mesh. It now solves that residual to
    round-off, as the monolithic group does.
  - *One physics.* A hyperelastic solid has a fixed degree, the same in both forms: nothing to
    correct. A linear one is solved once, without Newton's method. A `pde` with a term in 1/r^2 took
    6, 4 and 4 iterations and takes 3; four steps in time, 7, 7, 7 and 6, and now 3 each.
  - *Left as it is.* A flow on its own: u_r = 0 is prescribed on the axis, and the iterations are
    the same with either degree (4, on three meshes).
  - *Not covered:* the steps of second order in time, not measured.

## Answers to the questions left open

Jânio (2026-12-08) accepted every recommendation below, as written. The default
`coupling_strategy` became `segregated` in the same change (schema and domain).

1. **Default strategy.** The schema already defaults `coupling_strategy` to
   `monolithic`, which phase 2 will not have. *Recommendation:* change the
   default to `segregated` now (no model file couples physics yet, so no file
   changes behaviour) and keep it; `monolithic` is opt-in from phase 3.
2. **Property dependences without a coupling entry.** Should σ(T) work
   simply because the conductivity table is in `temperature` and `heat` is
   in the step? *Recommendation:* yes (section 5), with `omphys validate`
   printing the coupled groups so the dependence is visible.
3. **Roles bound by fields, not by physics type.** *Recommendation:* yes, so
   `joule_heating` works with `heat_transfer` and a future `bioheat` alike;
   a coupling may still list accepted physics types if a term only makes
   sense for one.
4. **The reference case.** How are the electrodes driven (fixed voltage, fixed
   current through a terminal, AC), is the study stationary or transient,
   does σ depend on T, and are electric currents only in the medium and
   electrodes? *Recommendation:* first target DC (or AC as RMS with
   negligible displacement current) with fixed voltages; a current-driven
   terminal (floating potential) as a later electric feature; if currents
   are restricted to part of the geometry, write the sub-domain ADR before
   phase 4 and, until then, give the dish a very low conductivity.

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.

### Note (2026-12-31): the expansion coefficient as an expression

`thermal_expansion_coefficient` also takes an expression (ADR 0045), as a thermal conductivity does.

- **Same meaning as a table.** The strain is α(T)(T − T_ref): the secant coefficient from
  `reference_temperature`, never an integral of a tangent one. Nothing in a model can tell the two apart, so the
  documentation says it wherever the property is described, with the conversion, and a test holds it (the two
  differ by 14 % there).
- **What it may read:** the temperature, the coordinates and the fields of physics other than the solid, as the
  stiffness of the solid does. A conductivity may also read the time, state variables and global variables. They are
  refused here until a case asks for them (the shrinkage of a resin that cures would): the balance of energy with inertia and the
  coupled loop were not verified with them.
- A table is still in the temperature only; an expression has no ends, so only its `valid_for` gives a warning.

### Note (2027-01-01): each physics of the block system on its own scale

Tickets `FIELDSPLIT_SMALL_ROW` and `ITERATIVE_ZERO_FIELD_GROUP`; changes the note of 2026-12-10.

- **The problem.** GMRES stopped by the residual of all the rows together. The equations of two
  physics have different units, so those of a small field were left unsolved (the run warned,
  [ADR 0029](0029-newton-without-default-absolute-tolerance.md)). With `iterative`, one multigrid over
  all the rows also gave a field of zeros a part of the other one: a transient group stopped with "not
  every physics' rows converged", although the direct solver solved it.
- **The stop.** The residual of each physics is divided by its load: the larger of its right-hand side
  and of what the other fields do to it. Flexible GMRES makes the weighted norm small; the matrix and the
  preconditioner do not change. The loads are measured again with the solution, and the solve goes on,
  three times at most, where a physics does not meet the tolerance on them. The check of every physics
  after Newton's method stays as it was.
- **`iterative` is now the field split** with its defaults, for a group without a flow or a mixed solid
  (those have their own, ADR 0080). The balanced stop with a single multigrid over the whole matrix did
  not converge in 10 000 iterations, and the table of the how-to guide had already shown it some 150
  times slower than the field split.

Rejected: scaling the matrix itself, which changes what Newton's method measures; a looser check of a
field that is zero, which would hide one that is wrong.

### Note (2027-01-02): a field that nothing drives is zero

- **The problem.** The electrodes of a potential that the heat reads go back to 0 V. The segregated
  loop compared the change of the potential with the potential, both round-off: the field fell by 1e14
  in each sweep and its relative change stayed at 1e14. The loop ended when the squares of the norms
  fell below the smallest number of double precision, or stopped there with "did not converge"; with
  `relaxation: 0.5` it never ended. In a monolithic group the same field was judged by the residual it
  started from, round-off too, and the run stopped.
- **The decision.** Where the residual of a field at zero, the other fields as they are, is exactly zero,
  and the load of its equations (the residual without what its own field adds, linearised) is round-off of
  their terms, its only solution is zero. The field is then set to zero, and the tests judge it as any
  other. A field that something drives, however small, has a residual at zero and never gets there.
- A norm below 1e-150, whose square double precision does not hold, counts as zero in these tests.

Rejected: comparing the change with the largest value the field has had, which would accept a small field
that is wrong.

### Note (2027-01-02): the residual reported of a row accepted at round-off

- **The problem.** A monolithic run with a product of a reaction converged and reported a last residual of
  1.5e15 for it. The scale is the residual at zero fields, and there the rate is nil but for 3.4e-29,
  which is not zero and so counted as data. The row had been accepted rightly, at the round-off of its
  terms: 5e-14 left, where the reaction adds 0.018.
- **The decision.** The residual of an accepted row that is above the tolerance is reported relative to its
  data, the residual linearised at the solution with its own field at zero, if those are larger: 2.8e-12
  here. What is accepted, the iterations and the results are those of before.

Rejected: that scale in the test itself, which would change what is accepted.
