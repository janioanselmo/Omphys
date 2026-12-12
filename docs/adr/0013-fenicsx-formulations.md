# ADR 0013: Modules publish FEniCSx formulations through `omphys.fenicsx`, built from a `FenicsxContext`

- **Status:** Accepted (Jânio, 2026-12-08)
- **Date:** 2026-12-08

## Context

Weak forms belong to the physics modules (CLAUDE.md, rule 4), but the solver
backend that assembles and solves them lives in the core, which must never
import a module (ADR 0008). The backend therefore needs a way to find the weak
form of a physics by name. A formulation also needs the mesh, the Gmsh tags of
regions and boundaries, integration measures, SI constants and cell-wise
material fields. If each module computed those itself, every module would
duplicate tag lookups, unit handling and material checks.

## Decision

1. Each module publishes one formulation object per physics in the
   `omphys.fenicsx` entry-point group, named like the physics (ADR 0012):

   ```toml
   [project.entry-points."omphys.fenicsx"]
   heat_transfer = "omphys_heat.infrastructure.fenicsx:HEAT_FENICSX"
   ```

2. A formulation satisfies the `FenicsxFormulation` protocol: for now one
   method, `stationary(context, setup) -> LinearForms`, which returns the
   bilinear form, the linear form, the Dirichlet conditions, the function space
   and the field name. Transient and nonlinear methods will be added to the
   protocol when the backend supports them.

3. The core gives the formulation a `FenicsxContext`. It holds the dolfinx mesh
   and tags and offers `dx(regions)`, `ds(boundaries)`, `constant(quantity)`
   (SI value), `material_field(name)` (DG0, constant properties for now),
   `boundary_dofs(space, boundaries)` and `check_whole_domain()`.

4. The backend (`FenicsxSolverBackend`) owns the rest: the PETSc solver
   options, the solve, the convergence check, the output files (XDMF) and the
   field summaries for the run manifest.

## Notes

- 2026-12-08 (transient studies): the protocol gains `mass(context, setup,
  space)`, the bilinear form multiplying the time derivative, as point 2
  anticipated. The backend builds the time scheme (θ method) from `a`, `L` and
  `m`, so a module writes no time-stepping code; `stationary` gives the spatial
  part of a transient problem. `FenicsxContext.time` is a dolfinx constant that
  formulations may use for time-dependent data. This extends the contract
  without breaking it, so it needs no new ADR.
- 2026-12-08 (nonlinear problems): the protocol gains `nonlinear(context,
  setup, u) -> NonlinearTerms | None`. The formulation keeps its linear part in
  `stationary` and returns only the terms that depend nonlinearly on the field,
  built on the function `u` the backend gives it, with a starting value for
  Newton. The backend forms the residual `a(u) - L + N(u)` (and its θ scheme in
  time) and derives the Jacobian with UFL. A linear physics returns `None` and
  keeps the faster linear path (matrix factorised once).
- 2026-12-08 (tabulated properties): the context gains
  `material_tables(name)` (the tables of a property, empty when constant) and
  `material_expression(name, fields)`, a UFL expression with each table
  linearly interpolated in a solved field and held constant outside it. A
  formulation puts the terms with such a property in `nonlinear`; heat does
  so for k(T). `material_field` stays for constant properties.
- 2026-12-08 (axisymmetric models): on `2d_axisymmetric` models the mesh
  coordinates are (r, z) and the context's `dx` and `ds` carry the weight
  2πr, so integrals are over the solid of revolution (m³, m²) as in 3D, and
  a scalar physics whose operators are gradients needs no change. The context
  also offers `axisymmetric` and `radius`. A formulation declares
  `supports_axisymmetric = True` when its forms hold on such models (vector
  physics need hoop terms); the backend refuses the model otherwise. An
  optional attribute, so the contract is extended without breaking it.
- 2026-12-08 (boundary quantities): a formulation may define
  `boundary_quantities(context, setup, u) -> list[BoundaryIntegrand]`, each a
  name, an SI unit and a scalar UFL integrand on the solution `u`. After each
  solve (at the final time of a transient step) the backend integrates every
  integrand with `context.ds` over each named boundary of the model (so with
  the 2πr weight on axisymmetric models), sums over the MPI processes and
  returns the values as `BoundaryQuantity` in `SolveResult`; the run manifest
  records them under `boundary_quantities` and `omphys run` prints them. The
  core stays physics-agnostic: it only integrates what the module gives.
  `context.boundary_measure_unit` (m², m on plane 2D, 1 in 1D) lets the module
  state the unit of the integral. Heat reports `heat_flow`, -k∇T·n with the
  outward normal (positive when heat leaves), with k(T) when tabulated. It is
  computed from the gradient of the discrete field, so it converges at order p
  for Pp elements; a variationally consistent (residual-based) flux, exactly
  conservative, is a possible later refinement (done: see "consistent
  boundary flow" below). Optional, so the contract is extended without
  breaking it.
- 2026-12-08 (values that vary, ADR 0015): the context gains
  `value(value, fields)`, a UFL expression of a parameter value (a dolfinx
  constant for a constant, UFL for an expression or a table), `coordinates`
  and `depends_on(value)`. The bilinear form `a` returned by `stationary` must
  not use `context.time`: the backend assembles it once per step size and
  refuses it otherwise; time-dependent coefficients of `a` go in `nonlinear`.
- 2026-12-08 (lossless high-order output): the backend's output files moved to
  `infrastructure/fenicsx/output.py` (`FieldOutput`). XDMF is unchanged (fields
  interpolated to the geometry degree, so every viewer reads them); a Lagrange
  field of a higher degree than the geometry is also written with dolfinx's
  `VTXWriter` to `<stem>.bp` (ADIOS2), at its own degree and at the same
  instants, and listed in the files of `SolveResult`. If dolfinx has no
  ADIOS2 the `.bp` is skipped and the result's `info["notes"]` says so. The
  formulation contract does not change.
  Essential conditions come from `dirichlet(space, boundaries, value)`, which
  the backend keeps up to date in time through `update()`; `interpolate`
  fills a function with a value (initial values).
- 2026-12-08 (element degree, ADR 0017): the context gains `degree`, the
  Lagrange degree the model file chose for the physics
  (`discretization.degree`, 1 by default). A formulation builds the spaces of
  its fields with it, so one published instance serves every degree; its
  physics interface lists the degrees it offers (`degrees`, P1 only by
  default). An addition, so the contract is extended without breaking it.
- 2026-12-08 (consistent boundary flow): `boundary_quantities` may also
  return a `BoundaryReaction(name, unit)`: "this quantity is the outward flow
  of the solved (scalar) field", which the backend computes from the residual
  of the solve instead of a gradient (`infrastructure/fenicsx/reaction.py`,
  `boundary_reactions(context, residual, bcs)`). The residual is built from
  the forms the formulation already gives: `action(a, u) - L` (+ `N`) for a
  stationary step, and for a transient step the residual of its last θ step,
  `m(u¹ - u⁰)/Δt + θ R(u¹) + (1 - θ) R(u⁰)` (the steppers keep `previous`,
  `residual` and `instant`; `integrate` passes them to an optional
  `last_step` callback). Flow of a boundary = its exterior-facet integrals of
  the residual tested with 1 (the prescribed outflows) minus the residual at
  its fixed DOFs (the reactions). Shared DOFs: prescribed flows go by facet;
  the reaction of a fixed DOF goes to the named boundaries containing it whose
  DOFs are all fixed, split equally when there are several (else to its named
  boundaries; on none, it is left out). So the sum over the boundaries is
  `-R_cells(u; 1)`, source minus storage, to round-off and the solver
  tolerance. MPI: vectors assembled with ghost accumulation, sums over owned
  DOFs, boundary and fixed-DOF flags sent to their owners by reverse scatter.
  The convention: the residual `a - L + N` comes from a divergence-form
  conservation law integrated by parts, so its boundary terms are outflows.
  `BoundaryQuantity.time` is `t_n + θ Δt` of the last step for such values
  (the final time with backward Euler, the middle of the last step with
  Crank-Nicolson, where the value is the mean over the step). Heat now reports
  `heat_flow` this way (decision for the reference-solution benchmark: exactly
  conservative, order 2p at fixed-temperature faces instead of p); the
  gradient flow stays as `HeatFenicsxFormulation.gradient_heat_flow`, not in
  the manifest. Scalar fields only (a vector field would need one value per
  component); an optional return type, so the contract is extended without
  breaking it.
- 2026-12-08 (Newton fallback, ticket NEWTON_CONTINUATION): `NewtonSolver`
  keeps `newtonls` + `bt` as the first try (identical results); on failure it
  restarts from the same start with pseudo-transient continuation
  F(u) + (s/τ) M (u − u_old) = 0, τ dimensionless (s = mean diagonal of J /
  mean diagonal of M), switched-evolution-relaxation growth, plain Newton once
  τ ≥ 1e6; the same per time step in the θ steppers. Chosen because the k(T)
  reproducer stagnated with every SNES line search (bt, l2, cp, basic,
  nleqerr, newtontr) and with a Newton homotopy; pseudo-transient needs nothing
  from the physics. Manifest: `newton_strategy`, and `newton_continued` /
  `newton_pseudo_steps` when used; `newton_iterations` counts failed attempts.
- 2026-12-08 (ticket NEWTON_FALSE_CONVERGENCE): the Newton stopping test no
  longer depends on the start. SNES's `rtol` is relative to the starting
  residual, so an absurd start (1e5 K) let it stop at a wrong field and call
  it converged. Before each Newton run the effective `rtol` becomes
  `rtol · min(1, ‖F(0)‖ / ‖F(u₀)‖)`: the result must be as converged as if
  Newton had started from the zero field, a start that does not depend on the
  user and whose residual carries the problem's own data (Dirichlet values,
  sources, ambient, previous time step), in the residual's units. Starts at
  least as close as zero are unchanged. Details in the `nonlinear.py` docstring.
- 2026-12-08 (nonlinear storage, ADR 0024): a formulation may define
  `storage(context, setup, u) -> form | None` (protocol `Storage`), called only
  in transient steps. A form `S(u; v)` replaces `mass`: the θ step takes
  `(S(u^{n+1}; v) - S(u^n; v)) / dt`, not θ-weighted, and goes through Newton
  (`NewtonThetaStepper` and `integrate` take `storage`; `nonlinear` may then
  be `None`). The context gains `material_integral(names, fields, reference)`,
  the exact antiderivative in a solved field of a product of properties
  (piecewise polynomial for tables, DG0 product times `x - reference` for
  constants). Heat uses it for H(T) = ∫ρc_p dT when ρ or c_p is tabulated.
  Manifest: `nonlinear_storage` lists the physics. Optional, so the contract
  is extended without breaking it.

- 2026-12-08 (interfaces, ADR 0020): the context gains `dS(interfaces)`
  (interior-facet measure whose `'+'` side is the first region of each
  interface), `interface_normal`, `interface_sides`, `interface_tag` and
  `facet_tag`; `boundary_dofs` accepts interfaces. Additions only.

- 2026-12-09 (broken fields, ADR 0020 PR 6): formulations build their spaces with
  `context.function_space(element)` (the mesh, or a continuity group's sub-mesh),
  and compiled forms go through `context.form` (which passes the sub-meshes'
  entity maps). A formulation that supports conditions of kind `CONTACT` defines
  `contact(context, setup, spaces) -> form` (protocol `Contact`): the bilinear
  coupling over `dS`, with `spaces` the space of each region's group. The backend
  then calls `stationary` once per group with a `GroupContext`
  (`infrastructure/fenicsx/blocks.py`: `regions`, `dx`, `ds`, `boundary_dofs` and
  `function_space` of the group) and solves the block system. Heat changed
  `fem.functionspace(context.mesh, ...)` to `context.function_space(...)`; a
  module that keeps the former still works without contact conditions.
- 2026-12-09 (ADR 0020 PR 7): with contact, `mass`, `storage` and `nonlinear` are
  called once per group too, with the group's context and function (so their
  `dx` and `ds` are the group's); the backend builds the θ scheme and Newton's
  method on the block system. No new method: a formulation with `contact` gets
  transient and nonlinear steps as it is. A coupling form that uses
  `context.time` is moved into Newton's residual in transient steps.
- 2026-12-09 (non-local terms, ADR 0022 PR 4): a formulation may define
  `nonlocal_terms(context, setup, u) -> list[NonlocalTerm]` (protocol `Nonlocal`;
  ADR 0022 calls it `nonlocal`, a Python keyword). A `NonlocalTerm` has a `name`,
  the `coefficients` (dolfinx constants or functions) its `nonlinear` forms use,
  `update(u)` (sets them from the whole field), `lagged` and an optional
  `report()` for the manifest (`engine.nonlocal`, with a `summary` line that
  `omphys run` prints). The backend calls `update` once at the start of a
  stationary nonlinear solve (where set-up errors surface), then before every
  residual evaluation of SNES (`NewtonSolver(update=...)` wraps the residual
  callback, the continuation's too), and once more at the solution, before the
  consistent boundary flows; `lagged` terms are instead iterated between Newton
  solves (`nonlocal_terms.solve_lagged`). Not yet in transient steps, coupled
  groups or broken fields: those paths refuse a formulation that returns terms.
  The context gains `store` (objects a formulation shares between its methods),
  `output_dir` and `base_dir` (the model file's folder, from
  `MeshedGeometry.base_dir`, which `GmshMesher` sets); a `BoundaryIntegrand` may
  map boundary names to integrands, to report a quantity on those boundaries only.
  Additions only.
- 2026-12-09 (exact Jacobian of non-local terms, ADR 0022 PR 6): a `NonlocalTerm` may
  give `jacobian()`, returning a `LowRankJacobian(left, coupling, right)`: compiled
  linear forms `l_i(v)` and `r_j(v)` and a small dense matrix `K`, so that the
  Jacobian of the residual is `J_local + sum_ij l_i K_ij r_j^T`. When every non-lagged
  term of a solve gives it, `NewtonSolver(jacobians=...)` makes the SNES operator a
  PETSc `python` matrix that applies `J_local` (still assembled by dolfinx into
  `problem.A`, the preconditioner's matrix) plus the correction, and switches
  `preonly` and `cg` to GMRES (`nonlocal_terms.exact_jacobian_options`); the
  continuation gets the same operator. Without it the local Jacobian is used, as
  before (option B, `NONLOCAL_ITERATION_FACTOR`). The manifest's `strategy` is
  `exact_jacobian`, `exact_residual` or `lagged`. Additions only.
- 2026-12-09 (physics on part of the regions, ADR 0025 PR 2): `check_whole_domain()`
  is removed; the backend builds the context on a sub-mesh of the physics' regions
  when it is restricted (`context.view`, the parent's tag numbers kept), so the
  formulations are unchanged. `ds(boundaries)` now integrates over the tagged facets
  of the mesh (exterior facets of the sub-mesh), so it also takes one-sided
  interfaces; `context.outer_faces()` lists the outer boundaries and one-sided
  interfaces of the physics, the names boundary quantities and reactions are
  reported on. The removal is breaking only for a module that called the check.
- 2026-12-09 (time order, ADR 0028 PR 1): `mass(context, setup, space)` is the
  form multiplying the *highest* time derivative of the field. The domain says
  which one: `FieldVariable.time_order` is 1 (the default, `du/dt`, every physics
  so far) or 2 (`d2u/dt2`, an inertial field such as a displacement). The same
  `mass` and the stationary `a` give the eigenvalue problem `K phi = lambda M phi`
  (ADR 0028): natural frequencies for second-order fields, decay rates for
  first-order ones. A transient step on a second-order field is refused by the
  model validation until the generalized-alpha stepper exists (ADR 0028, PR 4).
  Additions only.

## Alternatives considered

- **Put the formulation in the `PhysicsInterface`:** the interface is in the
  domain, which must not import dolfinx or ufl (rule 1).
- **Let the module solve too (return a solution, not forms):** each module
  would repeat solver set-up, output and MPI handling. Coupling (phase 2) also
  needs forms, so that segregated and monolithic strategies can combine them.
- **Pass raw dolfinx objects instead of a context:** formulations would depend
  on how the mesher numbers tags and stores materials, and every module would
  have to change if that changes.

## Consequences

- A physics module now publishes three kinds of entry points: the manifest
  (`omphys.modules`), the interface (`omphys.physics`) and the formulation
  (`omphys.fenicsx`). A missing formulation is reported when a model is run,
  not when it is validated.
- `FenicsxContext` becomes part of the public contract for module authors:
  new helpers can be added; changing existing ones is a breaking change.
- The MMS tests of a physics can reuse its forms directly and add manufactured
  sources and boundary data, as `omphys_heat` does.
- Coupling forms (phase 2) need their own decision on how forms of several
  physics are combined (pending, see CLAUDE.md).

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
