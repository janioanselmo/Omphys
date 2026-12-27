# ADR 0052: Periodic conditions are model-level constraints, solved with `dolfinx_mpc` in the core's FEniCSx backend

- **Status:** Accepted (Jânio, 2026-12-13: *"concordo com as seis recomendações, pode aceitar a ADR 0052"*)
- **Date:** 2026-12-13
- **Ticket:** `PERIODIC_MPC` (the requirements status lists periodic conditions as a gap;
  ADR 0026 and ADR 0033 left them out "until multipoint constraints exist")

## Context

A periodic condition ties the field on one boundary (the *target*) to the field on another
(the *source*) through a geometric map `x_s = g(x_t)`: `u(x_t) = s · u(g(x_t))`, with
`s = 1` (periodic) or `s = −1` (antiperiodic). It is how a representative cell of a
periodic medium, a strip of an infinitely long device, a channel with repeated
sections or one sector of a rotationally symmetric part is modelled. Today Omphys has
none: the domain says "Periodic conditions come with the physics that need them"
(`core/src/omphys/domain/physics/conditions.py:28`), ADR 0026 (generic PDE, l. 549) and
ADR 0033 (flow, l. 232) list them as out of scope because they need multipoint
constraints.

A periodic condition is not a boundary term of a weak form: it changes the *space* the
field lives in (target degrees of freedom are eliminated in favour of source ones). That
is the same for every physics, so it belongs to the core, not to a module.

### Measured: `dolfinx_mpc` for dolfinx 0.11 (2026-12-13)

`dolfinx_mpc` (J. S. Dokken, MIT licence, a permissive dependency under ADR 0050, accepted
2026-12-13) implements multipoint constraints for DOLFINx by a modified local assembly:
the constrained system `Kᵀ A K` is assembled directly, slave DOFs are recovered by
back-substitution, and in parallel the masters owned elsewhere are added as ghosts.

Read-only query of conda-forge (micromamba 2.10.0, WSL Ubuntu 26.04):

- **`dolfinx_mpc 0.11.0` exists on conda-forge, linux-64**, published 2026-07-09, eight
  builds (Python 3.11 and 3.12 × MPICH/Open MPI × real/complex PETSc). The build that
  matches our stack is **`dolfinx_mpc-0.11.0-py312h1d9f1b0_0`** (real PETSc, MPICH). Its
  run dependencies: `fenics-libdolfinx >=0.11.0,<0.11.1`, `petsc >=3.25.3,<3.26` (real),
  `mpich >=5.0,<6`, `fenics-libbasix >=0.11.0,<0.11.1`, `fenics-basix-nanobind-abi 2.19.*`,
  `nanobind-abi 19`, `libdolfinx_mpc 0.11.0`.
- **Our lock satisfies all of them:** `environment.yml` pins `python=3.12`,
  `fenics-dolfinx=0.11`, `mpich` (l. 15–17); `conda-lock.yml` has
  `fenics-dolfinx 0.11.0 py312h347f9e7_101` (l. 586–614), PETSc 3.25.6 (l. 3228), MPICH
  5.0.1 (l. 2923), basix with `fenics-basix-nanobind-abi 2.19.*` and `nanobind-abi 19`
  (l. 555–566). The local `omphys` environment has the same versions. No conflict is
  expected; the solve of the lock with `dolfinx_mpc` added is still to be run (nothing was
  installed for this ADR).
- **Not on PyPI** (`dolfinx-mpc` and `dolfinx_mpc` both 404), like dolfinx itself.
- Not checked: osx-64/osx-arm64 builds (to confirm when the macOS installer work resumes,
  `INSTALLER_DISTRIBUTION`).
- Upstream tags: `v0.11.0`, `v0.11.0.post0`, then `v0.12.0.dev*`: the package follows the
  dolfinx minor version, so a dolfinx upgrade waits for the matching `dolfinx_mpc`.

Public API of `v0.11.0` we would rely on (read from the tagged sources,
`python/src/dolfinx_mpc/`):

- `MultiPointConstraint(V)`; `create_periodic_constraint_topological(V, meshtag, tag,
  relation, bcs, scale=1.0, tol=…)` (slaves are the closure DOFs of the tagged facets;
  `relation` maps slave coordinates to master coordinates; DOFs of `bcs` are skipped);
  `create_periodic_constraint_geometrical(V, indicator, relation, bcs, scale, tol)`;
  `create_general_constraint`, slip and contact constraints (not used here);
  `finalize()`, which builds a **new function space** (`mpc.function_space`) with the
  extended index map; `backsubstitution(u)`; `homogenize(u)`. `V` may be a sub-space of
  the MPC's space (one component of a vector field).
- `assemble_matrix(form, mpc, bcs, diagval)`, `assemble_vector(form, mpc)`,
  `apply_lifting(b, forms, bcs, constraint)`, and `*_nest` variants for block systems
  (PETSc `MatNest`; no `kind="mpi"` monolithic block assembly).
- `LinearProblem(a, L, mpc, bcs, u, petsc_options_prefix, petsc_options, …)` and
  `NonlinearProblem(F, u, mpc, bcs, J, P, kind, …, entity_maps)` (SNES); both subclass
  the dolfinx classes of the same name and back-substitute after each solve. The solution
  function must live on `mpc.function_space`; test and trial functions may stay on `V`.
- Masters are found by a bounding-box collision search with `relation`, so the meshes on
  source and target need **not** match (a target DOF then gets several master
  coefficients, the interpolation weights); matching meshes give one master per slave.

So the "no build for 0.11" branch of the decision does not arise. The native fallback is
kept as an alternative (below) in case `dolfinx_mpc` lags a future dolfinx minor.

### Where the backend would hook in

- Formulations build their space with `context.function_space(element)`
  (`core/src/omphys/infrastructure/fenicsx/context.py:1037-1046`) and their essential
  conditions with `context.dirichlet(space, boundaries, value)` (`context.py:1259`); e.g.
  heat at `modules/heat/src/omphys_heat/infrastructure/fenicsx/formulation.py:264,288`,
  solid at `modules/solid/src/omphys_solid/infrastructure/fenicsx/formulation.py:773`
  (Taylor–Hood, mixed) and `:779` (vector Lagrange). They return `LinearForms`
  (`context.py:73-104`: `space`, `a`, `L`, `bcs`, `primary`).
- The stationary path: `forms = formulation.stationary(…)` (`backend.py:810`), the unknown
  `fem.Function(forms.space)` (`backend.py:812`) on which the nonlinear terms are built
  (`:813`), then `_solve_linear` (`backend.py:854`, defined at `:1959-1973` with
  `dolfinx.fem.petsc.LinearProblem`) or `NewtonSolver` (`backend.py:870`), which wraps
  `dolfinx.fem.petsc.NonlinearProblem` with continuation, non-local updates and exact
  Jacobians (`nonlinear.py:354-414`).
- Transient: `_System.assemble_matrix` / `assemble_vector` (`transient.py:970-990`) for θ
  and generalised-α linear steps, mass matrices for the initial rate
  (`transient.py:1240,1538`), `NewtonSolver` for nonlinear steps (`transient.py:477,1479`).
- Coupled groups: `NewtonSolver` on block residuals with `kind="mpi"` (`coupled.py:421,806`;
  `nonlinear.py:390-397`), sub-meshes and `entity_maps`; eigen problems assemble with
  `dolfinx.fem.petsc.assemble_matrix` (`eigen.py:254-256`).
- Fields broken on contact interfaces use sub-meshes (`backend.py` `_solve_broken`, ADR 0020).

So an MPC enters at one place per solve path: after the formulation has returned its
space and Dirichlet conditions, before the unknown is created; the formulation itself
does not change.

### Geometry and meshing

Boundaries are named in `geometry.boundaries` (`application/dto/schema.py:283-295`) and
tagged as Gmsh physical groups (`infrastructure/gmsh/primitives.py:369-371`); the mesh is
distributed with shared-facet ghosting (`infrastructure/gmsh/common.py:172-201`). No
adapter calls `gmsh.model.mesh.setPeriodic` today. For primitives it is a few lines in
`primitives._build` before `generate` (`primitives.py:336-339`, `:344-372`), since the
sides are known; for CAD and Boolean shapes Gmsh can match the faces of two named
boundaries given the affine map.

## Decision

### 1. Model file: a model-level `constraints:` block

Periodicity is a relation between two boundaries and a geometric map, shared by every
physics on them, so it is declared once, next to the geometry, not as a boundary condition
of each physics (`BoundaryConditionDoc` has one `boundaries` list and per-physics types,
`schema.py:310-323`):

```yaml
constraints:
  cell_x:
    type: periodic
    source: [left]          # independent side (masters)
    target: [right]         # dependent side (slaves)
    translation: ["1 cm", "0 cm"]      # x_target = x_source + t
    # physics: [heat]       # optional; default: every physics on both boundaries
    # antiperiodic: false   # u(target) = -u(source)
  sector:
    type: periodic
    source: [cut_a]
    target: [cut_b]
    rotation: {axis: [0, 0, 1], angle: "30 deg", center: ["0 m", "0 m", "0 m"]}
```

- Exactly one of `translation` (a vector, lengths with units, `geometry.space` entries) or
  `rotation` (`axis` in 3D only, `angle` with units, `center` with lengths; in 2D only
  `angle` and `center`). Quantities go through pint and are converted to SI at the domain
  boundary (ADR 0005).
- `source` and `target` are outer boundaries (lists, as elsewhere); `physics` defaults to
  every physics whose regions touch both.
- `type` leaves room for other constraint types later (a prescribed jump, a general linear
  relation, `R = 0` of ADR 0026); only `periodic` is in this ADR.

### 2. Domain and validation (pure Python)

A frozen value object `PeriodicConstraint` (name, source, target, transform, physics,
antiperiodic) with `Translation` and `Rotation` transforms, in a new
`domain/physics/constraints.py`; `SimulationModel` holds them and checks, with messages
that name the constraint:

- boundaries exist, are outer boundaries, `source ∩ target = ∅`, a boundary is the target
  of at most one constraint;
- translation not zero, rotation angle not zero, axis not zero, dimensions match
  `geometry.space`; `2d_axisymmetric` accepts only a translation along the symmetry axis;
- each listed physics exists and touches both sides;
- a physics may not have a **natural or Robin condition** (`neumann`, `robin`) or a
  **contact interface** on a source or target boundary ("boundary `right` is periodic in
  constraint `cell_x`; remove condition `convection` there"); a Dirichlet condition on a
  source or target boundary itself is refused too (it would contradict the relation).
- The docstring at `conditions.py:28` is updated: periodicity is a model-level constraint.

### 3. Core, not physics

The FEniCSx backend builds the constraint; formulations are unchanged. A new
`infrastructure/fenicsx/constraints.py` imports `dolfinx_mpc` **inside its functions**
(rule 1), and is the only module that does. It:

1. after `formulation.stationary` (or the transient set-up) returns `space` and `bcs`,
   tags the target facets, builds `MultiPointConstraint(space)`, calls
   `create_periodic_constraint_topological` for each constraint of that physics with the
   relation `x ↦ g(x)` (the inverse of the declared map), the Dirichlet conditions and
   `scale = ±1`, and finalises it;
2. creates the unknown on `mpc.function_space` (`backend.py:812`);
3. solves with `dolfinx_mpc.LinearProblem` in `_solve_linear`, with
   `dolfinx_mpc.NonlinearProblem` inside `NewtonSolver` (a constructor argument picks the
   class; the continuation and statistics stay), and with `dolfinx_mpc.assemble_*` and
   `apply_lifting(…, constraint=mpc)` in `_System` and the mass matrices;
4. back-substitutes after every linear solve and every accepted Newton iterate (the
   `dolfinx_mpc` problems do it; the θ/α steppers call `mpc.backsubstitution`);
5. copies the owned values into a function on the formulation's original `space` and
   scatters forward, so the field that other physics read, the outputs, probes, region
   series and derived fields see an ordinary dolfinx function.

Several periodic pairs on one physics (a cell periodic in x and y) are put into **one**
`MultiPointConstraint` whose relation is the composition on the shared edges and corners
(a target corner maps to the one source corner, not to another target); this is the
pattern of the upstream 3D demo, to be confirmed by the test of decision 8.

No new application port: constraints are an implementation detail of the existing
`SolverBackend` adapter.

### 4. Dirichlet conditions on the same nodes

Dirichlet wins: DOFs fixed by any Dirichlet condition of the physics are passed as `bcs`
and are not made slaves (the `dolfinx_mpc` rule). Typical case: a strip periodic in x with
fixed temperatures on y = 0 and y = H; the corners belong to both. The prescribed values
must agree at paired corners; a mismatch larger than the solver tolerance is reported as a
warning in the run report, not silently averaged.

### 5. Fields and components

- Scalar Lagrange fields: translation and rotation, periodic and antiperiodic.
- Vector Lagrange fields (displacement): **translation only**, all components, through
  the full space. A rotation of a vector field needs `u_t = R u_s`, which couples
  components; it is refused ("a rotational periodic condition on a vector field needs
  rotated components; not yet") until a general-constraint implementation (with
  `create_general_constraint` or our own MPC data) is added.
- A prescribed jump (`u(x + t) = u(x) + E·t`, homogenisation of strains or of a
  macroscopic gradient) is not in this ADR: `dolfinx_mpc` constraints are homogeneous
  linear relations; the jump is obtained by splitting `u = E·x + ũ` with `ũ` periodic,
  which is a physics-level formulation choice. A later ADR, with its own ticket.
- Mixed spaces (`primary` not `None`, ADR 0037) are refused in the first PRs; the MPC on a
  sub-space of a mixed space is supported upstream and can follow.

### 6. Solve paths, in order

1. Stationary, single physics, linear and nonlinear (with non-local terms only when lagged
   or quasi-Newton; the exact Jacobian hook `install_jacobian` is refused with an MPC until
   it uses the constrained assembler).
2. Transient, θ schemes and generalised-α, linear and nonlinear.
3. Eigenvalue and eigenfrequency studies (upstream has a generalised eigenproblem demo).
4. Segregated coupled groups (each member is a single-physics solve).
5. Monolithic coupled groups: `dolfinx_mpc` assembles blocks as `MatNest` only; our
   block solves use `kind="mpi"` and field-split preconditioners. Later, with its own
   ADR if the block assembly has to change.

Every path not yet supported refuses with a message naming the constraint, the physics
and this ADR ("periodic constraint `cell_x`: monolithic coupled groups are not supported
yet (ADR 0052)"). Fields broken on contact interfaces (sub-meshes) are refused.

### 7. Meshing, MPI, outputs

- When the geometry is built by Gmsh (primitives, shapes, CAD), the adapter calls
  `gmsh.model.mesh.setPeriodic` for each constraint (the affine 4×4 matrix of the map), so
  source and target meshes match and each slave has one master. Mesh and STL files are
  used as given; non-matching meshes still work (interpolated masters) and the run
  report says which case applied.
- Before solving, the backend checks that the map sends every target facet midpoint onto
  the source within a tolerance relative to the mesh size, and fails with the largest
  distance found otherwise ("constraint `cell_x`: the translation does not map `right`
  onto `left`; largest gap 1.2 mm").
- MPI is handled by `dolfinx_mpc` (masters owned by another process become ghosts). Every
  test runs serial and with `mpirun -n 2`, with a partition that separates source and
  target.
- Output files are unchanged. The run manifest records each constraint (map, physics,
  number of slave DOFs, matching or interpolated masters, largest gap).
- Reaction-based boundary flows (`reaction.py`, ADR 0013 note) are not reported on a
  source or target boundary (their residual there has no meaning once the DOFs are
  eliminated); gradient-based fluxes are.

### 8. Verification (rule 6)

1. **MMS, scalar, periodic in x:** on `[0, L] × [0, H]`,
   `u = sin(2πx/L)·cos(πy/H) + cos(2πx/L)·y` (periodic in x, not symmetric, so a natural
   condition at x = 0, L would give a different answer), Dirichlet from `u` on y = 0, H;
   P1 and P2: rates `p + 1` in L² and `p` in H¹. Also 3D, periodic in x and y (corners).
2. **Analytic, steady heat in a periodic strip:** `−k Δu = q₀ (1 + cos αx)`,
   `α = 2π/L`, `u = 0` on y = 0 and y = H. Exact:
   `u = q₀ y (H − y)/(2k) + q₀/(k α²) · (1 − cosh(α(y − H/2)) / cosh(αH/2)) · cos αx`.
   And the same with `sin αx`, which shows a phase that natural conditions would not.
3. **Antiperiodic and rotation:** a 2D sector of an annulus with a known angular mode
   (`u = r^n cos nθ`, Laplace), sector angle `π/n` and `antiperiodic: true`.
4. **Nonlinear:** heat with `k(u)` and the periodic MMS of case 1.
5. **Vector:** linear elasticity in a periodic strip, translation, MMS.
6. **Transient:** case 2 with `u(t)` from the series solution, θ = 1 and ½ (rates 1 and 2).
7. **Non-matching meshes:** case 2 read from a mesh file with different divisions on
   source and target; error stays within the mesh-size estimate.

All serial and `mpirun -n 2` (≤ 2 processes, as every MPI test here).

### 9. Dependency

`dolfinx_mpc=0.11` joins `environment.yml`, `conda-lock.yml` and the Docker image. The
`omphys` wheel on PyPI does not list it (conda-only, like dolfinx). A model with
`constraints:` but no `dolfinx_mpc` fails at the start of the solve with "periodic
constraints need the package dolfinx_mpc (conda install -c conda-forge dolfinx_mpc)";
`omphys validate` does not need it. The dolfinx upgrade checklist
(`docs/how-to/maintain-and-update.md`) adds "a `dolfinx_mpc` build for the new minor".

## Alternatives considered

- **Periodic boundary condition type per physics** (`{type: periodic, boundaries: …}` in
  `boundary_conditions`): every module would have to declare it, the schema would need two
  roles in one `boundaries` list, and two physics on the same cell could disagree. The
  relation is geometric and shared; one model-level block is clearer.
- **Own implementation of slave–master elimination** (a prolongation matrix `P` in PETSc,
  `A_r = Pᵀ A P` with `MatPtAP`, our own parallel master search and ghost exchange):
  no new dependency, but weeks of work to reach what `dolfinx_mpc` already does in
  parallel and with nonlinear support, and a global `PtAP` per Newton iteration costs more
  than the modified local assembly. Kept as the fallback if `dolfinx_mpc` ever lags a
  dolfinx minor we need.
- **Periodic mesh topology** (gluing the two sides in the mesh, as some codes do):
  dolfinx has no periodic topology; identifying vertices breaks the geometry and every
  output. Rejected.
- **Weak periodicity (Nitsche or penalty) or Lagrange multipliers:** work on non-matching
  meshes without a dependency, but are inexact (penalty) or need a parameter and a
  facet–facet pairing across processes (Nitsche), or a saddle-point system on a sub-mesh
  (multipliers). Possible later for special cases; not the default.
- **Wait for dolfinx to ship constraints natively:** nothing is announced; the gap stays
  open meanwhile.

## Consequences

- Periodic and antiperiodic conditions for every scalar physics, and translational
  periodicity for vector fields, without changes in any module (rule 2 holds: the core
  learns about constraints, not about physics).
- A new third-party dependency pinned with the dolfinx minor; upgrades need its build too.
- `NewtonSolver`, `_System` and `_solve_linear` gain an optional constraint; the code
  paths without `constraints:` stay byte-for-byte the same (the MPC object is `None`).
- Implementation in small PRs: (1) schema, domain, validation, docs (`model-file.md`),
  `setPeriodic` for primitives; (2) stationary linear and nonlinear, cases 1, 2, 4 and 7;
  (3) transient and vector, cases 5 and 6; (4) rotation and antiperiodic, case 3, and
  eigen studies; (5) segregated coupled groups.

## Open questions (for the author)

Answered by the author on 2026-12-13: all six recommendations accepted, and they are now
part of the decision.

1. **Where to declare:** model-level `constraints:` block (decision 1) or a
   `periodic` boundary-condition type per physics? Recommendation: model-level, with the
   optional `physics:` filter.
2. **Names of the two sides:** `source`/`target` (as above) or `master`/`slave`,
   `from`/`to`? Recommendation: `source`/`target`; "master/slave" stays inside the code,
   where it is the library's term.
3. **Dependency in the conda-forge recipe:** run dependency of `omphys` (always there) or
   optional with the clear error of decision 9? Recommendation: run dependency in the
   recipe and in `environment.yml`, since it is small and already follows the dolfinx pin;
   optional only for the PyPI wheel.
4. **Pure periodic + natural conditions** (no Dirichlet anywhere, a field defined up to a
   constant): refuse at validation, or add a reference value (mean zero) as a later
   constraint type? Recommendation: refuse now with a message that suggests a Dirichlet
   point or boundary; a mean-value constraint later if a case asks.
5. **Prescribed jump for homogenisation:** a later ADR with a physics-level
   `u = E·x + ũ` formulation in `omphys-solid` (and heat, for an imposed macroscopic
   gradient), after v1? Recommendation: yes, after v1, when a homogenisation case exists.
6. **Monolithic coupled groups with periodic conditions:** needed for v1.0.x, or wait for a
   case? Recommendation: wait for a case; segregated groups cover the first uses.

### Note (2026-12-23): PR 4, rotation and antiperiodic (stationary and transient)

Rotations, on scalar and vector Lagrange fields, and `antiperiodic: true` are solved in
stationary and transient steps. Eigenvalue steps still refuse a constrained physics; they
follow in their own PR.

- **Vector fields under a rotation (decision 5) are not refused any more.** The relation
  is `u_t = s R u_s`. `create_periodic_constraint_topological` ties one component to the
  same component only, so the backend uses it for the parallel search of the source
  nodes and weights alone, on one component and without Dirichlet conditions, and writes
  the relations itself through the library's public `add_constraint`: component `i` of a
  target node follows every component `j` of the source with `s R_ij` times the weight.
  Translations take the same path (`R` the identity). Dirichlet degrees of freedom are
  left out component by component, as before.
- **Nodes on the rotation axis** are their own image, and a slave cannot be its own master.
  `u = s R u` is solved there: a periodic scalar is free, an antiperiodic one is zero (a slave
  without masters), a vector keeps only its component along the axis (for an
  antiperiodic half-turn, only the components across it).
- **Chains.** `dolfinx_mpc` does not follow a master that is itself a slave. It happens on
  the axis and, with several constraints or meshes that do not match, next to a corner; such
  masters are replaced by their own masters before the constraint is built.
- **Shared edges** (decision 3) are found on the facets of each target, no longer on its
  plane: after a half-turn the source lies on the plane of the target. Targets must still
  be planar when several constraints apply.
- **A target node without a source point** at its image is an error. Nothing checked it before.
- **A condition on only some of the components a rotation mixes**, where its boundary meets a
  target, is refused.
- **Definiteness** (open question 4): an antiperiodic constraint excludes a constant, so a
  stationary step needs no Dirichlet or Robin condition with it, except for a vector field under
  a half-turn, which leaves two translations free.
- **Incoherent Dirichlet values** (decision 4) are reported in the run's notes, for nodes
  with one source node and with the values at the start of the step. The tolerance is 1e-6 of
  the largest prescribed magnitude, not the solver's, which bounds a residual and
  not a value.
- **Two limits of `dolfinx_mpc` 0.11** met on the way. (a) `assemble_vector` clears the
  entry of a slave while it goes through its masters, so a slave without any keeps its
  reaction in the residual and Newton's method stalls; such a slave gets itself as
  master with a zero coefficient. (b) Lifting considers only the Dirichlet nodes of a
  cell, not those its slaves follow, and the row of such a master is not kept clean. A target
  node next to a corner with a prescribed value, on meshes that do not match, is
  therefore solved only approximately: 0.6 K at a corner prescribed at 13.6 K, not improving
  with the mesh. This was so since PR 2; corrected afterwards (next note).
- **MPI** (decision 7): a test distributes the mesh by hand, so that source and target are on
  different processes.

Verification (serial and `mpirun -n 2`): scalar MMS on a pie with
a node on the axis, periodic (120 degrees) and antiperiodic (60 degrees), L² rates 1.99 (P1)
and 2.99 (P2), H¹ 1.00 and 1.98, also with `k(T)`; elasticity on the same sectors 1.98 and
3.01, H¹ 1.00 and 2.00; half a cylinder, antiperiodic about its axis and periodic along it,
P2 2.76 and 1.78 on two coarse meshes. A sector gives the solution of a full circle meshed with
its turned copies: heat to 1.4e-11 K (stationary and transient), linear elasticity and a
neo-Hookean solid (static and generalized-alpha) and a 3D sector to 2e-16 m. Antiperiodic strip:
1.8e-3 K from the closed form (amplitude 12.4 K), its decaying mode 1.5e-3 K.

### Note (2026-12-23): masters with prescribed values

Limit (b) above is removed for every path that takes constraints: stationary, θ and
generalized-alpha steps, linear and with Newton's method, scalar and vector, with
prescribed values that may change with time.

- **How.** The masters with a prescribed value are taken out of the constraint when it is
  built. Their share of each slave is a known field `g`, zero elsewhere, and the
  solution is `u = w + g`, with `w` tied to the free masters only. Linear problems solve
  `a(w, v) = L(v) − a(g, v)`; Newton's method solves `F(w + g; v) = 0`. `g` is read again from the
  Dirichlet conditions before each solve. The initial acceleration of a second-order step
  leaves it out, since it is zero where the displacement is prescribed.
- **Why not eliminate the rows and columns after the assembly.** The steppers reuse one
  factorised matrix over many steps, so the removed columns would have to be kept and applied at each
  one, and Newton's method, which assembles inside the library, would need a hook in every
  residual and Jacobian. With `g` the matrix is right as assembled, and a model without
  such masters compiles the same forms as before.
- **What was wrong.** The linear solves only. Newton's method lifts increments that are zero at
  convergence, and gave the right values already.
- **What remains.** On sides that do not match, interpolated masters do not balance the flux facet
  by facet. That consistency error of point-by-point ties is there without any prescribed value and
  does not come from the lifting: with a flux through the cuts P2 gives L² 1.5 and H¹ 0.87 (P1: 1.85
  and 0.93), and without one 2.88 and 1.91. A mortar constraint would remove it; not planned here.

Verification (serial and `mpirun -n 2`): the solution on sides that do not match equals, to
1e-10, the one of the system reduced by hand with dense matrices (scalar and vector, translation
and rotation, periodic and antiperiodic); the corner prescribed at 13.6 K has that value; the
antiperiodic pie with 8 and 11 facets on its cuts, up to the prescribed corner, has the rates
above in stationary, backward Euler, Crank-Nicolson and Newton solves, and P1 elasticity on it
its own, static and with inertia. The periodic strip with 8 and 11 facets of PR 2 goes from
2.4e-2 K and 4.1e-3 K (halved) to 2.5e-3 K and 5.4e-4 K.

### Note (2026-12-23): eigenvalue steps

`eigenvalue`, `eigenfrequency` (with `prestress: previous` too) and `buckling` steps take
the constraints. Both matrices are assembled on the constrained space with
`dolfinx_mpc.assemble_matrix`; the rows of the target degrees of freedom get the diagonals of the
Dirichlet rows (ADR 0028, option D1: 1 and 0), so they give eigenvalues at infinity and no
spurious one near the spectrum. Prescribed values count as zero. The target values of each
mode are set from the source before it is scaled and written.

- **Which modes.** Only those that satisfy the constraint. The others of a cyclic or periodic body
  (other circumferential orders or wave numbers) need a complex phase between the sides
  (Bloch-Floquet), which is not in the model file.
- **Modal masses** (ADR 0051) are given with plain translations, for the cell modelled, and
  not with a rotation or an antiperiodic constraint: a rigid translation does not satisfy those.
- **Refused:** an antiperiodic constraint with a prestress or buckling. The reference stress is
  odd in the displacement, so the geometric stiffness changes sign from cell to cell and the
  modes of the body do not follow the constraint.

Verification (serial and `mpirun -n 2`): every eigenvalue in order, pairs included, of a periodic
and an antiperiodic strip, for conduction (fixed and insulated walls) and plane-strain waves
(rollers), with order 4 in h for P2; a strip whose sides do not match; the modes of a sector
among those of the full circle meshed with its turned copies, for conduction and for elasticity,
without and with prestress, and its load factors; `phi^T M phi = 1` on the whole field.

### Note (2026-12-26): PR 5, members of segregated coupled groups

A physics with constraints is solved in a coupled group with `coupling_strategy: segregated`
and in a one-way chain with any strategy, stationary and transient (θ schemes and
generalized-alpha, fixed and adaptive steps), on the whole mesh or on part of the regions.
Every member may have constraints, or only some.

- **How.** Each member with a constraint gets its own `PeriodicSpace`. Its field stays on the
  formulation's space, where the forms of the other members, the coupling terms and the outputs
  read it; its Newton solver works on a function of the constrained space, with the same
  residual. The field is copied back complete after every solve, so the relative change, the
  relaxation, Aitken's and Anderson's mixing see the target values too. After a relaxation or
  a mix they are set again from the source, because the start of a step need not satisfy the
  constraint. The residual in the convergence test is that of the constrained equations.
- **Different constraints on the same sides.** Decision 2 (a boundary is the target of at most
  one constraint) now holds for each physics: with `physics:`, a potential may be
  antiperiodic where the temperature is periodic, which is the natural pair for Joule heating.
- **Monolithic groups stay refused** (open question 6), now by `omphys validate`, with a message
  that suggests `segregated`. So are, before any solve, a constrained physics with several
  fields, with a contact condition, or with a source or flux on an interface inside it, and a
  quasi-static one with only natural conditions in a transient step (as in a stationary step).
- **A limit of `dolfinx_mpc` 0.11** met on the way: it does not assemble integrals over
  interior facets (`RuntimeError` from inside the PETSc callback). A term on an interface of a
  constrained physics, such as the heat of an electrical contact, is refused with a message, for a
  physics on its own too.
- **Not done:** the reuse of the matrix of a member whose residual is affine (ADR 0018); a
  constrained member assembles and factorises at each solve.
- **Known, not changed:** on sides that do not match, the reaction of a corner with a
  prescribed value leaves out the share of the target nodes that follow it. The fields are not
  affected. For a lone electric physics the currents of two electrodes differ by 1.8 % with 8
  and 11 facets on the sides, 1.0 % and 0.5 % when halved twice; to round-off when no
  target node follows a prescribed one.

Verification (serial and `mpirun -n 2`), Joule heating with `sigma(T)`: a manufactured solution,
both fields periodic with a flux through the sides, L² rates 2.17 (P1) and 3.13 (P2), H¹ 1.08
and 2.05, also with the constraint on only one member; P1 on sides that do not match 2.10 and
1.05; in time 0.97 (backward Euler) and 2.08 (Crank-Nicolson). A 60-degree sector with an
antiperiodic potential and a periodic temperature gives the solution of the full circle to
5e-15 V and 2e-12 K, stationary, with fixed and adaptive steps and with a state variable solved
with the temperature; a heated solid with inertia in a 120-degree sector, to 1e-14 of its
displacement, energies included. One cell equals two with the current in one of two layers. A
strip with electrodes on the sides that are periodic for the temperature only is 8e-5 K from its
closed form. Heat and current balance to 1e-11 of the power at every step.

## Added on 2026-12-26: a cell with all its sides periodic

An equation with a term in the value of its field fixes the level of the field by itself. The physics now
says so (`PhysicsInterface.holds_level`), and `omphys validate` asks for no Dirichlet or Robin condition of it.
Today only `pde` does, when it has an `absorption` that is not zero (or a source or weak term that reads the
field). It is what a homogenisation needs, with the split `u = E·x + ũ` above, until there is a constraint on
the mean value (open question 4): the case
`benchmarks/validation/microstructure_conductivity` takes an absorption of 1.6e-7 of the diffusion over the
square of the side, and a laminate comes out within 9e-10 of its closed form.

Source nodes whose weight is below 1e-9 are now left out. The cut-off was a length, 1e-13 m at the least, and
in a cell of 0.4 mm with 400 divisions the round-off of the weights is above it: sides that match
were taken as interpolated, with more source nodes and the same solution.

## Note (2026-12-27): matching meshes for every geometry built by Gmsh

Decision 7 now holds for combined shapes, round primitives, CAD files and FreeCAD documents; until now only
`rectangle` and `box` had `setPeriodic`, and the others were solved with interpolated masters.

- **Pairs of faces.** A side is a set of faces. Each target face is paired with the source face whose
  image has the same corners, edges, centre and area. The centre alone does not do: a fibre and
  the matrix around it share one.
- **Sides that are not congruent** stop the meshing, with the name of a face without a counterpart. Sides that
  are only divided differently (an inclusion that touches one of them) are meshed apart and
  solved with interpolated masters; the manifest counts the pairs (`geometry.periodic`).
- **Chains.** Gmsh leaves two faces without a mesh when each is the copy of the other, or through
  a closed chain of edges (two physics with opposite maps; a hexagon with alternate sources).
  The pair that would close a chain is copied the other way round.
- **A source beyond the target** was accepted: only the targets were checked, and the rest of the source
  was left with a natural condition, without a word. It is refused, except for a physics on
  part of the regions, whose side may face a region without it.
- **Closed chains of corners.** Where the maps bring a corner back to itself after others, the
  corners were left untied, without a word (0.4 % of the effective conductivity of a coarse
  hexagon). They now follow the first of them.
- **1D.** A point has no size to compare a gap with, so the round-off of a coordinate was an error.
- **Not matched:** STL files (their facets are kept) and curved cells (`geometric_order: 2`), refused until the note below.

Verification (serial and `mpirun -n 2`): laminates in 2D and 3D with layers that cut or touch the sides, 1e-8
of the arithmetic and harmonic means; the square array of cylinders against
[Godin, eq. 76](https://arxiv.org/abs/1201.1419), with the cylinder in the middle or in the corners
of the cell, 4.4e-4 and 4.3e-4 at the finest mesh, order 2.0 (the straight cells along the
circle); a manufactured solution with a flux through divided sides, L2 2.13 (P1) and 3.12 (P2),
H1 1.06 and 2.08. The nodes of the two sides are 1e-14 of a cell apart for spheres cut at the corners
of a cube (1 m and 10 um), a sector with a channel through its cuts, a tube, a hexagonal prism, curved
sides, a BREP file and a FreeCAD document.

## Note (2026-12-27): curved cells

`mesh.geometric_order: 2` was refused with constraints because the checks and the search of the two sides
take the facets as flat, and nobody had measured what that does. What was found:

- **Gmsh.** `setOrder` keeps the pairs of `setPeriodic`: the nodes in the middle of the edges match to
  1e-14 of a cell, also on curved sides and after folded cells are repaired (the repair moves
  inner nodes only).
- **The checks of the two sides** use the convex hull of the nodes of a facet. The node of an edge is in it.
- **The search** of the cell that holds a point (`dolfinx`, called by `dolfinx_mpc`) uses the convex
  hull of the nodes of the cell. It finds the nodes of the mesh, so fields of degree 1 and 2 on matching
  sides are tied one to one. Nodes of degree 3 along an edge that bulges out are outside every hull,
  and `dolfinx_mpc` leaves them untied without a word; a point that is not a node may be given to a
  cell it is not in.

Decision: with curved cells every target node must follow a single source node, with weight 1. Otherwise the
run stops: sides meshed apart, or degree 3 where an edge bulges out. Straight cells are solved as before.
Several constraints on one physics still need planar targets.

Verification (serial and `mpirun -n 2`): the array of cylinders above with P2 on curved cells, 2.7e-7 and
2.4e-7 at the finest mesh (4.4e-4 and 4.3e-4 with straight ones), order 4.1; manufactured solutions with a flux
through the sides, P2: between two arcs, L2 3.04 and H1 2.04; on a sector of 120 degrees with curved cuts,
3.11 and 2.12. The series was read in the paper (eq. 76) and checked against a
multipole system solved apart: 1.3e-7 apart at this fraction, which is what it leaves out.

## Note (2026-12-27): physics with several fields, by our own elimination

`laminar_flow` (velocity and pressure, ADR 0033) takes periodic constraints, in stationary and
transient steps, on its own. The model file does not change; only a refusal is lifted.

**Why not `dolfinx_mpc` here.** Measured with 0.11.0:

- it assembles a system with one constraint per block only as a PETSc `nest`; our block solves use one
  `mpi` matrix, which the null space of the pressure, the convergence test by field and MUMPS take;
- its `NonlinearProblem` for blocks fails at the first residual, for `nest` too: it calls
  `dolfinx.fem.petsc._assign_block_data`, which dolfinx 0.11 does not have. Only a linear Stokes
  flow could be solved.

Both are corrected upstream
([pull request 274](https://github.com/jorgensd/dolfinx_mpc/pull/274), merged on 2026-10-03, in
0.12.0.dev1), not in a release for dolfinx 0.11. **To review with the upgrade to dolfinx 0.12:**
whether the library then replaces this path, with a constant that is known only per part of the
fluid, masters with prescribed values and the reactions below.

**Decision** (the alternative "own implementation" above, for this case only).
`infrastructure/fenicsx/elimination.py` writes every unknown as `x = P y + g`: `P` is the identity on
the independent ones and holds the weights of the masters in the row of a slave, `g` is what the
slaves take from prescribed values. The system is assembled whole, by the code that serves the models
without constraints, and what is solved is `Pᵀ A P y = Pᵀ (b − A g)`, or `Pᵀ F(P y + g) = 0` with
Newton's method, whose norms and line search then see that system.

- *One place for the relations.* The search of the source nodes, the weights, the corners, the axis of a
  rotation and the prescribed masters are those of `constraints.py`, which gives them to both paths.
  The two fields share the geometry and its checks. The search still uses `dolfinx_mpc`.
- *Cost.* Two products of sparse matrices per Newton iteration, against the factorisation: 0.03 s and
  0.25 to 1 s with 15 000 unknowns. Two more matrices are kept, of the size of the system's,
  not of its factors.
- *Reactions* (decision 7). They are still not given on the periodic sides, but the force on a wall that
  ends on them is complete: the rows of the slaves are added to those of their masters, prescribed
  ones too. At the two ends of the wall the rows also hold the stress on the sides; with a
  translation the two cancel exactly, and with a rotation, where they do not, that stress is
  taken out.
- *Pressure level.* The parts of the fluid that a constraint joins have one constant, and the balance
  of the prescribed velocities counts no flow through the periodic sides.
  The matrix is then singular. MUMPS finds a null pivot by a threshold, and on these matrices the
  same model gave one or none from mesh to mesh; on another machine one mesh gave a wrong field
  without an error. A one on the diagonal of one pressure unknown of each part makes
  the matrix regular, and the right-hand side, which has no component along the constant, leaves
  the solution the same. A linear solve also checks its residual (ADR 0033,
  last note).
- *Rotation* comes with the relations: the velocity turns, the pressure does not.
- *Uniform motion.* The check of definiteness asks for a condition of Dirichlet type, and `slip`
  is one that may leave the fluid free to run along the planes. The solver, which has the mesh,
  refuses a steady flow that nothing holds back.

**Refused:** `antiperiodic` (the convection and the pressure do not change sign with the velocity),
a flow with constraints in a coupled group, and sides without the same nodes. With interpolated masters
what leaves one side is not what enters the other, so a constant pressure is no longer in the kernel:
its level came from the interpolation error (Couette flow: -0.13 Pa where it is zero, with a
stress of 2 Pa on the wall, and 0.2 % of the velocity).

**Verification** (`test_flow_periodic.py`, serial and two processes; numbers in the
[theory page](../theory/laminar-flow.md)): Poiseuille and Couette flow, exact, with the forces on walls
that end on the sides; rates of a manufactured solution; orders in time of a vortex that crosses both
pairs of sides; the permeability of an array of cylinders against published series, and the
same with the cell cut elsewhere; a sector; parts joined and apart; what is refused.

**Addendum (2026-12-27): in a segregated group.** The flow is solved in the group as on its own, by
the same elimination, and its fields are completed after every sweep and every relaxation, so the
others read whole ones. The other members keep the path of one field (`dolfinx_mpc`). The model file
does not change; a refusal is lifted.

- *Monolithic* stays refused, for every physics. The elimination would serve the whole block matrix,
  but the members with one field assemble their rows on the constrained space of `dolfinx_mpc`, not
  on their own, and the measures of convergence, by member, read those rows.
- *A temperature or a concentration that nothing holds* is refused in a stationary step, as for one
  physics; a transient one keeps the level of its start.

Verification (`test_flow_periodic_coupled.py`, serial and two processes): convection in a stratified
slot against its closed form; the balances of heat and of mass of transient steps, and the cell cut
elsewhere. Rolls between two plates against published Nusselt numbers:
`benchmarks/verification/periodic_convection`.
