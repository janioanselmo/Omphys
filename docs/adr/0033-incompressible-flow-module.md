# ADR 0033: The flow module (`omphys-flow`) solves laminar incompressible Stokes and Navier–Stokes with Taylor–Hood elements and Newton's method, velocity and pressure as two blocks of one physics; heat and species read its velocity through couplings

- **Status:** Accepted (Jânio, 2026-12-11, all recommendations)
- **Date:** 2026-12-09
- **Ticket:** `FLOW_MODULE`

## Context

The architecture (`docs/explanation/architecture.md`) puts **laminar flow
after v1.0** and **turbulent, high-performance CFD out of scope** ("quem
precisar acopla com OpenFOAM via preCICE"). Three modules already wait for a
computed velocity: species advection takes a *given* velocity (source
`advection`, SUPG by default), heat has no advection term at all, and ADR 0025
(physics on sub-domains) was written with conjugate heat transfer in mind. The
ticket `FLOW_MODULE` asks what a first flow module would be, so it can be
planned (and possibly brought before v1.0: question 1).

The equations, for a Newtonian fluid of density ρ (kg/m³) and dynamic
viscosity μ (Pa·s), velocity **u** (m/s), pressure p (Pa), body force **f** (N/m³):

```text
ρ (∂u/∂t + (u·∇)u) − ∇·σ(u, p) = f,     σ = −p I + μ (∇u + ∇uᵀ)
∇·u = 0
```

Stokes flow drops ρ(u·∇)u (and, if stationary, ρ∂u/∂t): linear, symmetric
saddle point. Navier–Stokes is nonlinear through the convective term.

### What the code offers and what it lacks

- **One field per physics.** `PhysicsInterface.variables` is a tuple, but the
  backend takes `variables[0]` as *the* solved field (`backend.py`,
  `coupled.py`), and `LinearForms` has one `field_name` and one `space`.
  Velocity and pressure are two fields of different rank and unit, solved
  together. Vector fields exist (`omphys-solid`, `displacement`).
- **Block systems exist.** `infrastructure/fenicsx/blocks.py` (`BlockForms`,
  `block_action`, `block_norms`, `bcs_by_block`) assembles a linear or
  Newton problem split into blocks, for broken fields (ADR 0020) and for the
  monolithic coupling of ADR 0018, with each block judged in its own units.
- **Newton** (SNES, UFL Jacobian; ADR 0029: no default absolute tolerance) and
  the **θ scheme** (backward Euler, Crank-Nicolson with Rannacher start-up;
  adaptive step, ADR 0023, which names BDF2 as a later option); **generalized-α**
  for second-order fields (ADR 0028).
- **Direct solver by default** (MUMPS inside `single_threaded()`); PETSc
  options can be passed.
- **Expressions** (ADR 0015) have no vectors and no derivatives of fields;
  values may read other physics' scalar fields (ADR 0018).
- **Sub-domains** (ADR 0025): flow only in the fluid regions, heat everywhere.
- **Degrees per physics** (ADR 0017).

### How comparable tools do it (primary sources)

- **Commercial multiphysics suites** (their CFD documentation): creeping flow
  is laminar flow with the inertial term neglected (Stokes flow) and uses P2+P1
  elements, while general laminar and turbulent single-phase flow use linear
  P1+P1 elements; equal-order interpolations (P1+P1, P2+P2, P3+P3) require
  streamline diffusion. Stationary flow uses a fully coupled, damped Newton
  method, with pseudo time stepping when that is not robust; iterative solvers
  use geometric multigrid with Vanka-type smoothers for P1+P1. Outlets offer
  backflow suppression; closed cavities need a pressure point constraint.
- **FEniCSx**, Stokes demo
  (<https://docs.fenicsproject.org/dolfinx/main/python/demos/demo_stokes.html>):
  Taylor–Hood P2–P1 assembled three ways (nested matrix, monolithic block
  matrix with index sets, mixed element); MINRES with a fieldsplit
  preconditioner (algebraic multigrid on velocity, Jacobi on a pressure mass
  matrix); MUMPS for direct solves; the constant pressure null space attached
  to the matrix (iterative) or detected as a null pivot (MUMPS).
  J. S. Dokken's tutorial
  (<https://jsdokken.com/dolfinx-tutorial/chapter2/ns_code1.html>) solves
  Poiseuille flow and the DFG cylinder with an incremental pressure
  correction scheme.
- **Elman, Silvester, Wathen (2014)**: block preconditioners for Stokes
  (pressure mass matrix Schur approximation, mesh-independent) and Oseen /
  Navier–Stokes (pressure convection–diffusion, least-squares commutator).
- **PETSc** `PCFIELDSPLIT` (<https://petsc.org/release/manualpages/PC/PCFIELDSPLIT/>):
  additive, multiplicative and Schur-complement splits, selectable by options.

## Options

### 1. Element pair

- **Taylor–Hood P2–P1 (recommended default).** Inf-sup stable (Taylor and Hood
  1973), no parameters, optimal rates (velocity L2 3, H1 2; pressure L2 2);
  P3–P2 with `degree: 3`. Cost: in 3D tetrahedra, P2 has about 7 to 8 nodes per
  vertex (vertices plus edges), so roughly 23 unknowns per vertex against 4 for
  P1–P1 (*estimate*, from typical edge/vertex ratios ≈ 6.5–7); in 2D about 9
  against 3. Mass conservation only weak (∇·u ≠ 0 pointwise), improved by
  grad-div (LSIC) stabilisation.
- **P1–P1 with PSPG/SUPG/LSIC** (Hughes, Franca, Balestra 1986; Brooks and
  Hughes 1982; Tezduyar 1991). Cheapest per vertex, the default of commercial suites for
  laminar flow; but the stabilisation parameter τ (element size, time step,
  viscosity, velocity) changes the discrete solution, its consistency in time
  dependent and axisymmetric forms is delicate, and the rates are lower (P1
  velocity L2 2). The mesh, not the element, usually limits large 3D runs.
- **Later:** P2–P1 with SUPG/LSIC for convection-dominated flow (Re in the
  hundreds and above), and P1–P1 stabilised as an option for large 3D models.

### 2. How a physics solves two fields (a core change)

- **(a) Block system, one space per field (recommended).** The formulation
  returns `BlockForms`-like forms with blocks `[[A, Bᵀ], [B, 0]]` (velocity,
  pressure), each field in its own space and degree; the backend's block
  machinery (already used by ADR 0018 and 0020) solves it; each field keeps
  its own output, initial value, norm in Newton (`block_norms`) and handle for
  couplings; PETSc fieldsplit index sets come for free. The backend must stop
  assuming `variables[0]` for physics that declare several fields.
- **(b) Mixed element.** One space `P2³ × P1`; the formulation `split`s; the
  backend would need to collapse sub-spaces for output and couplings, and the
  degree of ADR 0017 would mean two degrees. Simplest UFL, but every place
  that reads "the field of a physics" must learn sub-functions.
- **(c) Projection / pressure-correction splitting** (Chorin–Temam, IPCS):
  three linear solves per step with simple preconditioners; cheap for large
  transient runs, but stationary flow is not reachable, the boundary
  conditions on pressure are a known source of error, and the time scheme is
  inside the formulation, not the backend (against ADR 0013).

### 3. Nonlinear solver

- **Newton (recommended default)** with the UFL Jacobian and line search
  (SNES `bt`), the backend's path; quadratic convergence when close.
- **Picard / Oseen** (convective velocity frozen at the last iterate): larger
  convergence radius, linear convergence; useful for the first iterations at
  higher Re. Offered as an option (`nonlinear: {method: picard,
  then_newton_after: n}`), plus continuation in Re through parametric sweeps
  (ADR 0031) or a Stokes initial guess (the default start).

### 4. Time integration

- Velocity has a mass matrix, pressure has none (an index-2 differential
  algebraic system). Backward Euler (θ = 1) works as is. Crank-Nicolson must
  keep the pressure (and the incompressibility constraint) at tₙ₊₁, not
  averaged, or the pressure oscillates; the backend's θ scheme evaluates `L`
  and `N` at both ends, so it must learn "algebraic blocks" that are always
  implicit.
- **BDF2** (second order, L-stable-like damping, one solve per step, no
  Rannacher start-up): the usual choice for incompressible flow (the time-dependent
  solvers of commercial suites are BDF); it is a generic addition to the core, useful
  for every first-order physics, and ADR 0023 already lists it.
- **Recommended:** backward Euler and BDF2 (new, in the core, with its own
  MMS on heat first), CN with an implicit pressure as an option.

### 5. Boundary conditions

| Type | Meaning | Kind |
| --- | --- | --- |
| `wall` | no slip, **u** = 0; `wall_velocity_x/y/z` for a moving wall (lid) | essential |
| `inlet_velocity` | **u** given, by component or `normal_velocity` (profile as expression) | essential |
| `outlet` | traction free, "do-nothing": `(−pI + μ∇u)·n = −p₀ n` (with ∇u, not the symmetric gradient, so Poiseuille leaves undisturbed: Heywood, Rannacher, Turek 1996); `p₀` default 0 | natural |
| `pressure` | normal stress −p₀ **n** with the symmetric stress; optional backflow suppression later | natural |
| `symmetry` | **u**·**n** = 0, zero tangential traction; on planes aligned with the axes as a component condition, on other planes by Nitsche | essential (component) |
| `slip` | as symmetry, for walls | as symmetry |
| `pressure_point` | fixes p at a point when every boundary has prescribed velocity | essential (point) |

A closed cavity (all velocity prescribed) leaves p up to a constant: a rule of
the physics warns, and the default is the constant null space with the output
pressure shifted to zero mean (FEniCSx demo), with `pressure_point` as an
alternative.

### 6. Linear solvers

- **Small (2D, up to some 10⁵ unknowns): direct (MUMPS)**, the current
  default; enough for every verification case below.
- **Large (3D): GMRES (MINRES for Stokes) with fieldsplit Schur**: velocity
  block by algebraic multigrid (GAMG or BoomerAMG, near-null space of the
  vector Laplacian), Schur complement approximated by the viscosity-scaled
  pressure mass matrix (Stokes, mesh independent) or LSC (Navier–Stokes,
  PETSc built-in); PCD later. Offered as a named preset
  (`solver: {preset: stokes_schur}`) so the user does not write PETSc options.
- **Cost (estimates, to be measured):** a 3D Taylor–Hood mesh of 10⁵ vertices
  gives ~2×10⁶ unknowns; a direct factorisation of that saddle point needs tens
  of GB, so above ~10⁵–10⁶ unknowns in 3D the iterative preset is required.

### 7. Coupling

- **Velocity as advection** in heat (`ρ c_p u·∇T`) and species (`u·∇c`): a
  coupling in `omphys-multiphysics` (`flow_advection`, roles `flow` and
  `transported`), which reads the velocity block and writes the term (with
  SUPG for species and heat, the same τ as species). Heat needs no change of
  its own; species' `advection` source stays for a given velocity. One-way:
  solved after the flow, no iteration (ADR 0018 groups).
- **μ(T), ρ(T)** for the flow: tables or expressions in `temperature` (ADR
  0018 mechanism, scalar fields), nothing new.
- **Boussinesq** buoyancy `−ρ₀ β (T − T_ref) g` into the flow: a later
  two-way coupling (`natural_convection`), monolithic by default (strong
  coupling at large Rayleigh numbers).
- **Conjugate heat transfer**: flow on the fluid regions, heat everywhere
  (ADR 0025 entity maps).

## Decision (proposed)

1. **Module `omphys-flow`**, kind `PHYSICS`, one physics `laminar_flow`
   (fields `velocity` (vector, m/s) and `pressure` (Pa); material properties
   `density` and `dynamic_viscosity`), with a setting `inertia: true|false`
   (false = Stokes, the usual "neglect inertial term" switch). Plane 2D, 3D
   and `2d_axisymmetric` without swirl. Body force and gravity sources.
2. **Taylor–Hood P2–P1** default (`degree` is the velocity degree; pressure
   one less; 3 allowed); stabilised P1–P1 and SUPG/LSIC later.
3. **Two fields as two blocks** of one physics (option 2a): a core change,
   recorded in this ADR's implementation PR and in ADR 0013's contract
   (formulations may return block forms for several fields); `variables[0]`
   assumptions removed.
4. **Newton** with line search, Stokes initial guess; Picard option.
5. **Time:** backward Euler first, **BDF2** added to the core (fixed and
   adaptive step); pressure always implicit.
6. **Conditions** as in the table; consistent boundary quantities:
   `volumetric_flow` (m³/s, positive leaving) and `force_x/y/z` (N, the
   reaction from the residual, giving drag and lift).
7. **Solvers:** MUMPS default; a `stokes_schur` fieldsplit preset.
8. **Coupling** `flow_advection` in `omphys-multiphysics` (heat and species);
   Boussinesq later.
9. **Verification** (rule 6), in this order:
   - **MMS** Stokes and Navier–Stokes in 2D (velocity L2 3, H1 2; pressure L2
     2 for P2–P1), and in time (Euler 1, BDF2 2).
   - **Poiseuille** (plane channel and Hagen–Poiseuille pipe in
     `2d_axisymmetric`): exact for P2 (parabola), velocity to round-off,
     pressure drop `ΔP = 12 μ Q L/(h³ w)` (plane, per depth) and
     `8 μ L Q/(π R⁴)` (pipe).
   - **Kovasznay** flow (Kovasznay 1948), Re = 40: exact steady Navier–Stokes,
     convergence rates through Newton.
   - **Lid-driven cavity**, Re = 100, 400, 1000, centreline velocities against
     Ghia, Ghia and Shin (1982), tables 1 and 2.
   - **Taylor–Green vortex** 2D (Taylor and Green 1937), decaying, exact data on
     the boundary (no periodic conditions needed): temporal order.
   - **Later:** DFG cylinder 2D-1 (Re = 20: drag, lift, pressure difference
     against Schäfer and Turek 1996) for the force quantities; Ethier–Steinman
     3D exact solution (1994).
10. **Out of scope for v1 of the module:** turbulence (RANS, LES; preCICE +
    OpenFOAM stays the answer), compressible flow, free surfaces and two-phase
    flow, non-Newtonian viscosity (needs the shear rate in expressions),
    moving meshes and fluid–structure interaction (ALE), porous media
    (Brinkman/Darcy; a candidate soon after, relevant to tissue), rotating
    frames, periodic conditions (need multipoint constraints), backflow
    stabilisation at open boundaries, high-Re stabilisation.

## Alternatives considered

- **Pressure-correction (IPCS) as the only solver**: rejected for v1, no
  stationary flow and the time scheme leaves the backend; a candidate later for
  large transient 3D runs.
- **Stokes and Navier–Stokes as two physics**: rejected, same fields,
  conditions and verification; one switch is clearer (commercial suites do the same).
- **Mixed element (2b)**: simpler formulation, but spreads sub-function
  handling to output, coupling and initial values; the block machinery exists.
- **No flow module; couple to OpenFOAM**: stays the answer for turbulence, but
  the laminar, low-Re flows of microfluidics, cell culture and perfusion are
  small and well served by FEM in the same mesh as heat and species.

## Consequences

- The core learns physics with several fields solved together (a change to
  the formulation contract of ADR 0013, outputs, initial values and coupling
  bindings); `pde` systems (ADR 0026 item 5) and incompressible solids (mixed
  u–p) benefit.
- BDF2 in the core helps every transient physics.
- Species and heat can run on a computed velocity; the species `advection`
  source remains for given velocities.
- The roadmap changes if the module comes before v1.0 (question 1).

## Questions for the author

1. **When?** The architecture puts laminar flow after v1.0. Keep it there
   (this ADR as the plan), or bring it into phase 3 / v1.0? *Recommendation:*
   after v1.0 unless a thesis case needs a computed flow; the BDF2 and
   several-fields core changes may come earlier on their own merit.
2. **Element default:** Taylor–Hood P2–P1 (stable, no parameters) or P1–P1
   stabilised (the default of commercial suites, cheaper)? *Recommendation:* Taylor–Hood;
   stabilised P1–P1 as a later option for large 3D.
3. **Two fields:** block system (2a) or mixed element (2b)?
   *Recommendation:* block system, reusing `blocks.py`.
4. **Nonlinear:** Newton default with a Picard option? *Recommendation:* yes,
   Newton with line search from a Stokes start.
5. **Time scheme:** add BDF2 to the core (all physics) and use backward Euler
   / BDF2 for flow, CN only with an implicit pressure? *Recommendation:* yes.
6. **Physics name and switch:** one `laminar_flow` with `inertia: false` for
   Stokes, or `stokes_flow` and `laminar_flow`? *Recommendation:* one physics
   with the switch.
7. **Closed cavities:** null space with zero-mean pressure by default, or
   require a `pressure_point`? *Recommendation:* null space by default, with a
   warning; `pressure_point` available.
8. **Advection coupling:** a coupling `flow_advection` in
   `omphys-multiphysics` (heat gets advection only through it), or an
   `advection` source in heat like species'? *Recommendation:* the coupling,
   plus, separately, a given-velocity source in heat if you want parity with
   species.
9. **Verification set for the first PR:** MMS, Poiseuille, Kovasznay and the
   Ghia cavity at Re = 100 and 400 (Re = 1000 and Taylor–Green with the
   transient PR)? *Recommendation:* yes.

## References

- C. Taylor, P. Hood, "A numerical solution of the Navier-Stokes equations
  using the finite element technique", *Comput. Fluids* 1(1):73–100, 1973.
  <https://doi.org/10.1016/0045-7930(73)90027-3>
- T. J. R. Hughes, L. P. Franca, M. Balestra, "A new finite element
  formulation for computational fluid dynamics: V. Circumventing the
  Babuška–Brezzi condition", *Comput. Methods Appl. Mech. Eng.*
  59(1):85–99, 1986. <https://doi.org/10.1016/0045-7825(86)90025-3>
- A. N. Brooks, T. J. R. Hughes, "Streamline upwind/Petrov-Galerkin
  formulations for convection dominated flows with particular emphasis on the
  incompressible Navier-Stokes equations", *Comput. Methods Appl. Mech. Eng.*
  32:199–259, 1982. <https://doi.org/10.1016/0045-7825(82)90071-8>
- T. E. Tezduyar, "Stabilized finite element formulations for incompressible
  flow computations", *Adv. Appl. Mech.* 28:1–44, 1991.
  <https://doi.org/10.1016/S0065-2156(08)70153-4>
- H. C. Elman, D. J. Silvester, A. J. Wathen, *Finite Elements and Fast
  Iterative Solvers*, 2nd ed., Oxford University Press, 2014.
  <https://doi.org/10.1093/acprof:oso/9780199678792.001.0001>
- J. G. Heywood, R. Rannacher, S. Turek, "Artificial boundaries and flux and
  pressure conditions for the incompressible Navier–Stokes equations",
  *Int. J. Numer. Methods Fluids* 22(5):325–352, 1996.
  <https://doi.org/10.1002/(SICI)1097-0363(19960315)22:5%3C325::AID-FLD307%3E3.0.CO;2-Y>
- L. I. G. Kovasznay, "Laminar flow behind a two-dimensional grid",
  *Math. Proc. Cambridge Philos. Soc.* 44(1):58–62, 1948.
  <https://doi.org/10.1017/S0305004100023999>
- U. Ghia, K. N. Ghia, C. T. Shin, "High-Re solutions for incompressible flow
  using the Navier-Stokes equations and a multigrid method", *J. Comput.
  Phys.* 48(3):387–411, 1982. <https://doi.org/10.1016/0021-9991(82)90058-4>
- G. I. Taylor, A. E. Green, "Mechanism of the production of small eddies
  from large ones", *Proc. R. Soc. Lond. A* 158:499–521, 1937.
  <https://doi.org/10.1098/rspa.1937.0036>
- M. Schäfer, S. Turek, "Benchmark computations of laminar flow around a
  cylinder", *Notes on Numerical Fluid Mechanics* 52:547–566, 1996.
  <https://doi.org/10.1007/978-3-322-89849-4_39>
- C. R. Ethier, D. A. Steinman, "Exact fully 3D Navier–Stokes solutions for
  benchmarking", *Int. J. Numer. Methods Fluids* 19:369–375, 1994.
  <https://doi.org/10.1002/fld.1650190502>
- FEniCSx, Stokes demo:
  <https://docs.fenicsproject.org/dolfinx/main/python/demos/demo_stokes.html>;
  J. S. Dokken, FEniCSx tutorial, Navier–Stokes:
  <https://jsdokken.com/dolfinx-tutorial/chapter2/ns_code1.html>
- PETSc, `PCFIELDSPLIT`: <https://petsc.org/release/manualpages/PC/PCFIELDSPLIT/>

## Author's answers

Jânio, 2026-12-11: *"sim, aceito tudo, pode seguir"*: every question above is answered with its recommendation.

Scheduling (Jânio, 2026-12-11): the module is for v1.1; for v1.0 the thesis benchmark uses a
prescribed velocity (Poiseuille profile as an expression) in the heat and species advection.

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.

Amendment (Jânio, 2026-12-24): heat and species read the velocity by component
(ADR 0063), instead of the coupling `flow_advection` of decision 8, which may come later as a
shorter way to write the same thing.

Addendum (2026-12-27, proposed with the ticket `FLOW_MODULE`): a flow that depends on what it carries
(buoyancy, a viscosity that depends on the temperature) is solved in a stationary step as **one member
of the segregated group** of ADR 0018, velocity and pressure together by the Newton's method of this
ADR, the others held. The loop judges the momentum residual and the change of the velocity; the
pressure has no evolution of its own and is judged through the momentum equations. Buoyancy is a
`body_force` that reads the temperature (Boussinesq), not a `density` that does: the continuity
equation conserves the volume. Alternatives left out:

- *velocity and pressure as two members of the group*: the pressure has no equation of its own,
  and iterating between them is a splitting scheme, with a splitting error or a slow loop;
- *a monolithic group now*: the block system of ADR 0018 has one row per physics, so its scaling,
  its convergence test and its field splits would all change. It is the natural next step for
  strong buoyancy, where the loop needs many sweeps (95 at a Rayleigh number of 10⁵);
- *a `boussinesq` source with reference density, expansion and gravity*: shorter to write, but it
  can come later as another way to write the same force.

Transient and monolithic groups with a flow stay refused.

Addendum (2026-12-27, proposed with the ticket `FLOW_MODULE`, second stage): **a transient step takes
such a group too**, with a fixed step of backward Euler or BDF2, or adaptive steps of backward Euler
(the step doubling of ADR 0023 on the group). Every physics of the group takes the step's scheme, so
BDF2 is now available for a physics with one field, but only in a group with one of several: on its
own path it would need state variables, contact interfaces and an error estimate that nothing asks
for yet. What does not advance with the order of the scheme is refused by the validation, not solved
at a lower one: state variables and contact interfaces with BDF2, implicitly coupled state variables,
solids with inertia. A group of one direction (the readers follow the flow) goes the same way,
without sweeps. Alternatives left out:

- *each physics with its own scheme* (Crank-Nicolson for the heat, BDF2 for the flow): both of
  second order, but the coupling terms would be taken at different instants, and the order of the
  whole would have to be shown for every pair;
- *lagging the coupling by one step* (no sweeps): first order, or an extrapolation with a limit on
  the step, for a saving that is small: a step that resolves the motion needs 3 to 5 sweeps;
- *adaptive BDF2 for the group*: it needs the error estimate of the flow's own stepper (Milne's
  device) for every member, and a history that a rejected step gives back.

Monolithic groups with a flow stay refused.

Addendum (2026-12-27, proposed with the ticket `FLOW_MONOLITHIC`): **a flow in a monolithic group**.
With `coupling_strategy: monolithic`, a group with a flow is one Newton's method on the block system
of ADR 0018, in a stationary or transient step. Nothing changes in the model file or in what a run
writes; only a refusal is lifted.

- *Rows.* One row and one column per **field**, not per physics: the velocity, the pressure, the
  temperature. A physics with several fields gives the group the rows that it has on its own, and
  UFL derives the blocks between the physics. Groups without such a physics keep their code path.
- *Scale of each row.* The rows of a physics are divided by one number, taken at the start of each
  solve, so that the line search weighs a momentum equation in newton and a heat equation in watt
  alike: the size of the terms of the momentum equations for a flow, the residual at the start for
  one field. If Newton's method fails so, it is tried again with the rows as they are, and then by
  the continuation.
- *Convergence.* The two tests of the segregated loop, at each iteration: the residual of every
  physics on its own scale, and the change of its field, both below `solver.relative_tolerance`. The
  whole residual, which stops the groups without a flow, would hide a flow of small forces. An
  algebraic field (the pressure) is not judged: its row is linear.
- *Pressure known up to a constant.* The null space of the flow, padded with zeros, is given to the
  block matrix, and the level is set after the solve, as for the flow on its own. It is a null space
  only if nobody else in the group reads the pressure, so a group where one does is refused by the
  validation, also where an `outlet` fixes the level: which one it is is known only once the system
  is assembled. The segregated loop takes it.
  Where the fluid is in separate parts, each closed one has a null vector, a level and a balance of
  its own, in every strategy (before, the levels came from the round-off of the solver).
- *Report.* The entry of the group is that of any monolithic one (Newton's iterations, the residual
  of each physics, the linear solver), with the last changes as well.

Direct solver only: `fieldsplit` and `iterative` stay refused with a flow. Alternatives left out:

- *the test and the scales of the groups without a flow*: their scale, the residual at zero fields,
  is nothing for a buoyancy that starts from a uniform temperature, and for a temperature it is that
  of its prescribed values, hundreds of kelvin where the walls differ by one;
- *a pseudo-time step of its own for each field* in the continuation: tried at a Rayleigh number of
  10⁷, it did not reach the solution in 100 steps, where the common one did in 82;
- *a mean value of the pressure as an equation* (a Lagrange multiplier) instead of the null space: a
  dense row, and one more unknown that no other path has.

Addendum (2026-12-27): **periodic sides**, left out above until constraints existed, are taken by a flow
on its own, stationary or transient; see the last note of ADR 0052.

Addendum (2026-12-27): **a closed flow has a regular matrix**. MUMPS looked for the null pivot of a
closed flow by a threshold, and round-off decided whether it found it: over 216 stationary flows
without inertia it missed 95 on one processor and 65 on another. The field was right all the same,
except in 2 of the 216 on the first, where it was wrong and nothing said so.

- *Level.* A one on the diagonal of one pressure unknown of each closed part makes the matrix
  regular, in every strategy. The right-hand side has no component along the constant, so the
  solution stays one of the singular system's, and the level is set after the solve, as before.
- *Check.* A linear solve of a physics with several fields checks its residual, field by field,
  against the size of the terms of the equations, and stops above 10⁻⁸. Newton's method needs no
  such check: its own test is on the residual of the equations, whatever the linear solver returned.

Addendum (2026-12-28, proposed with the ticket `SPECIES_COUPLINGS`): **implicitly coupled state
variables in a transient group with a flow**, refused by the second stage above. That refusal also
shut out the source `immobile_exchange` (ADR 0061), whose variable is always implicit, so a species
that sites hold could not drive the flow that carries it. With `backward_euler`, at a fixed or an
adaptive step and in both strategies, a variable with `coupling: implicit` on a physics with one
field and a time derivative is now eliminated at every point as in ADR 0042 (decision of
23/12/2026). Every equation of the group that reads it, the flow's included, reads its value at the
end of the step as a function of the fields being solved.

Still refused, each with a way out: variables that keep a `maximum`; `bdf2` with any state variable;
an implicit variable of a quasi-static physics of the group, which is iterated around the whole
step; and an implicit rate that reads a field of the flow beyond the first (the pressure), which is
no evolving unknown and may be known up to a constant only.

Verified in `modules/flow/tests/integration/test_flow_species_group.py`. One refusal is new for every
group, with or without a flow: a rate that reads a field solved on other regions passed the
validation, and the run then stopped with an error of the finite element library.

Addendum (2026-12-29): **the module leaves the preview** (author's decision). What was missing is on
main: the cylinder against its published and converged values (#714), a clear error for a value that
is not a number (#700) and the components of the velocity in 3D and on part of the regions (#707). Limits, written
in the module's README: laminar flow only; the direct solver bounds the size in 3D by the memory; no
events or state variables in a step that solves the flow alone.

Addendum (2026-12-29): **a flow on its own may use `linear_solver: iterative`** (section 6), by the
method, the limits and the measurements of ADR 0077. In a coupled group with a flow both `iterative`
and `fieldsplit` stay refused.

Addendum (2026-12-30): **the number that holds the level is as large as the equations it joins**. The
"one on the diagonal" of 27/12/2026 had no relation to the units of the matrix. When the velocities
are eliminated, the rows of the pressure hold the Schur complement, about $h^2/\mu$: 1e7 to 4e8 in
cavities of 300 m and 1 km with 1e-6 Pa s, so a one was close to its round-off. The answers were
right, but the linear systems were solved badly: `test_many_delayed_pivots` sometimes took 28 linear
solves instead of 3 under two processes, depending on the order in which they added up. The number is
now $s_i = \sum_j a_{ji}^2 / |a_{jj}|$, the diagonal of the approximate Schur complement, of the
matrix being solved. The solution does not depend on it, since the right-hand side has no component
along the constant. Residual of the first velocity equations, relative to their right-hand side, in
the cavity of 300 m with 16 cells a side and heat, two processes:

| Number on the diagonal | Residual | Linear solves |
| --- | --- | --- |
| 1 | 1e-3 | 28 |
| $10^{-6} s_i$ (11) | 4e-7 | 3 |
| $10^{-4} s_i$ | 1e-8 | 3 |
| $10^{-2} s_i$ | 4e-10 | 3 |
| $s_i$ (1.1e7) | 3e-10 | 3 |
| $10^{2} s_i$ | 2e-10 | 3 |

The regular matrix no longer has the null space attached. PETSc took the constant out of each
solution, which moved the pressure away from the zero where that row holds it. The line search of
Newton's method takes its slope from the same matrix, so the number times the shift entered it, and
in a cavity of 3 km with 20 cells a side it cut steps that were right (8 to 11 solves instead of 3).
The iterative solver, whose matrix stays singular, keeps the null space.

Addendum (2027-01-01): **Picard iterations before Newton's method, as a choice**
(`solver.picard_iterations`, 0 by default). From the Stokes flow Newton's method alone converges up
to about Re 1250 in the lid-driven cavity with 40 cells a side; above that the pseudo-time
continuation finds the solution in 118 to 584 iterations. A few iterations with the velocity that
carries the momentum held give a start from which Newton's method needs 3 to 11.

- **They give way when they settle:** the velocity changes by less than 1 % (`PICARD_CHANGE`), or by
  less than 10 % (`PICARD_NEAR`) after five iterations without a smaller change, since in the cavity
  they stagnate at 2 % at Re 3200 and about 5 % at Re 5000. Handed over at the first change that grew,
  a flow behind a step at Re 400 ended in another discrete solution (force on the walls 0.0547
  instead of 0.0436 N/m), without a message.
- **They never replace the other path.** If they do not settle, or Newton's method fails from
  their result, the solve starts again from the Stokes flow, with the continuation, and a note says it.
- **Not the default.** The continuation already solves these cases, and the path of a model that
  runs today stays what it was.
- **Refused where nothing would take them:** a transient or eigenvalue step, a step without a flow,
  a flow in a coupled group. A flow without inertia is linear: a note says that they were not used.

| Re, cells a side | Without | With |
| --- | --- | --- |
| 1500, 40 | 118 | 7 Picard + 3 Newton |
| 3200, 40 | 135 | 15 + 4 |
| 5000, 40 | 338 | 14 + 10 |
| 7500, 40 | 584 | 19 + 11 |
| 10000, 40 | fails after 869 | do not settle; fails as without |
| 10000, 80 | not measured | 29 + 5 |
