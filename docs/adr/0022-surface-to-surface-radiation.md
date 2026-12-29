# ADR 0022: Surface-to-surface radiation by the net-radiation method on facet patches, coupled through a non-local term of the heat residual

- **Status:** Accepted (Jânio, 2026-12-08), with the answers to the questions below
- **Date:** 2026-12-08

## Context

RF-13 asks for "surface radiation" in heat transfer. Today the heat module
offers radiation **to the ambient only** (`type: radiation`): each surface
point loses

```text
q = ε σ (T⁴ − T_amb⁴)        (W/m², positive leaving the solid)
```

`HeatFenicsxFormulation.nonlinear` adds `ε σ (u⁴ − T_amb⁴) v ds` to the
nonlinear terms, the backend forms the residual `a(u) − L + N(u)` and solves
it with SNES Newton (`infrastructure/fenicsx/nonlinear.py`, `NewtonSolver`),
with the Jacobian derived by UFL. The term is **local**: the flux at a point
depends only on the temperature at that point, so the Jacobian keeps the
sparsity of the conduction matrix.

Many practical models need surfaces that **see each other**: furnaces and
ovens, electronics enclosures, vacuum and space hardware, cavities in
insulation, concentric pipes and shields, heaters radiating to a load. There
the radiation a surface receives depends on the temperature of every other
surface in view, so the term becomes **non-local**:

```text
q_i = ε_i (σ T_i⁴ − G_i),    G_i = Σ_j F_ij J_j + F_i,amb σ T_amb⁴
J_i = ε_i σ T_i⁴ + (1 − ε_i) G_i            (grey, diffuse, opaque)
```

with `F_ij` the view factors, `J` the radiosity and `G` the irradiation (net-
radiation or radiosity method; Modest, ch. 5; Howell et al., ch. 6). This
breaks two assumptions of the current code: the residual is a UFL form whose
coefficients are local, and the Jacobian is sparse.

The forces are:

- **Layers (CLAUDE.md rule 1) and physics in modules (rule 2).** View
  factors are geometry, but the radiosity balance is heat physics; the core
  must not learn about emissivity or σ. Weak forms stay in
  `modules/heat/.../infrastructure/fenicsx/` (rule 4).
- **The formulation contract (ADR 0013).** Formulations return UFL forms;
  the backend owns Newton, the θ scheme and the consistent boundary flow
  (`BoundaryReaction`). A non-local term needs a hook the contract does not
  have yet.
- **Units and validation (ADR 0005, RNF-11).** `omphys validate`, without the
  FEM engine, must report a wrong emissivity, an enclosure that references
  missing boundaries, or radiation declared twice on a surface, with file,
  line and field.
- **Space dimensions.** Omphys runs 1D, 2D planar, 2D axisymmetric and 3D. View
  factors differ in each (2D planar surfaces are infinitely long strips;
  axisymmetric surfaces are rings of revolution).
- **MPI (RF-24).** Same file, same result on any number of processes. Boundary
  facets are distributed among ranks, but every facet may see every other.
- **Cost.** `N` radiating surface elements give `N²` view factors: dense
  storage of 10⁴ facets is 0.8 GB in double precision, and computing the
  factors with occlusion is the most expensive part of the run.
- **Verification (rule 6).** An analytical solution and a convergence test
  are mandatory; for radiation, closed-form view factors and enclosure
  answers exist (Howell's catalogue; textbook enclosures).
- **Element degree (ADR 0017).** The temperature may be P1, P2 or P3; the
  radiation data must not force P1.

### How comparable tools do it (primary sources)

- **Commercial multiphysics suites** (their heat-transfer documentation):
  - Theory (the radiosity method for diffuse-gray surfaces): radiosity `J` is
    a dependent variable (a shape function on the boundaries),
    `J = ρ_d (G_m(J) + G_ext + G_amb) + ε e_b(T)`; the ambient view factor
    `F_amb` is the fraction of the field of view not covered by other
    boundaries.
  - View factor methods: **hemicube** (default; z-buffered projection on the
    faces of a hemicube, with generalisations to 2D and 1D, accounts for
    shadowing; resolution 256), **direct area integration** (integration
    order 4; shadowing not taken into account, so global energy is not
    conserved when something blocks the view; elements facing away are
    excluded) and **ray shooting** (backward ray tracing; needed for specular
    and semitransparent surfaces). For 2D axisymmetric models the hemicube is
    evaluated on a virtual 3D geometry obtained by revolving the 2D
    boundaries, with a number of azimuthal sectors.
  - Radiation groups: sets of boundaries that can see one another, to speed
    up the radiation calculations.
  - Solver: the default Jacobian keeps only local contributions to radiosity,
    a lumped Jacobian that saves memory; an option including the total
    irradiation gives a partly dense Jacobian in the radiosity rows and
    columns; the radiosity is P1 whatever the temperature degree; the default
    solver puts temperature and radiosity in **separate segregated groups**.
- **Elmer** (Elmer Models Manual, version 26.1, ch. 1 "Heat Equation",
  <https://www.nic.funet.fi/pub/sci/physics/elmer/doc/ElmerModelsManual.pdf>;
  sources `fem/src/ViewFactors.F90`, `fem/src/RadiationFactors.F90` in
  <https://github.com/ElmerCSC/elmerfem>):
  - `Radiation = Diffuse Gray` on a boundary; each boundary **element** is a
    radiating surface. `Radiation Boundary = n` groups closures that do not
    see each other; `Radiation Boundary Open = True` lets a closure be
    partially open ("the missing part of the radiation angle is assumed to be
    ideal radiation" at `External Temperature`), otherwise the view factors
    are normalised.
  - Two models: **Gebhart factors** (the default: `J` eliminated, a dense
    element-to-element factor matrix enters the heat matrix;
    `Implicit Gebhart Factor Fraction` treats the largest factors implicitly
    and the rest explicitly; `Minimum Gebhart Factor` drops small ones to
    keep sparsity) and the **radiosity model** (`Radiosity Model = True`,
    which "do[es] not mess with the matrix structure" and "should often be
    the method of choice"; one radiosity linear system per nonlinear
    iteration, two with Newton linearization).
  - View factors by a separate `ViewFactors` program or on the fly; shadowing
    "resolved by casting rays between elements" (`Viewfactor Number Of
    Rays`, recursive subdivision with `Viewfactor Area Tolerance`);
    axisymmetric factors with `Viewfactor Divide` and `Viewfactor Combine
    Elements`; results stored in files and reused; `Minimum View Factor`
    cut-off; `Viewfactor Symmetry x|y|z` (release 9.0).
- **CalculiX CrunchiX 2.24** (*User's Manual*, <http://www.dhondt.de/ccx_2.24.pdf>,
  §6.9.x heat transfer and §7.107 `*RADIATE`, §7.141 `*VIEWFACTOR`):
  - Cavity radiation is a distributed-flux label `RxCR` on element faces; the
    sink temperature of each face "is calculated based on the interaction of
    the surface at stake with all other cavity radiation surfaces". The
    temperature on the card is the environment for "viewfactors smaller than
    1"; a negative absolute value declares the cavity **closed** and "the
    viewfactors are scaled to one exactly". `CAVITY=` names separate cavities.
  - View factors: faces triangulated; Lambert's formula reduces the four-fold
    integral to two; one-point integration on the base triangle and the
    analytical formula over the other triangles (more points by raising
    `factor` in `radmatrix`). `*VIEWFACTOR,READ|WRITE|NO CHANGE` caches them in
    a file. The manual does not describe occlusion handling.
  - Coupling: the sink temperatures from cavity radiation are recomputed in
    `radflowload` before every iteration (§10.7), so radiation enters each
    Newton iteration as an updated local condition: a lagged (fixed-point)
    treatment of the non-local part.
- **Algorithms**, for the options below: Cohen and Greenberg (1985), the
  hemicube; Walton (2002), NISTIR 6925, obstructed view factors by adaptive
  integration (the View3D program); Schröder and Hanrahan (1993), closed form
  of the polygon-to-polygon form factor; Hottel's crossed-strings method for
  2D (Modest, ch. 4); Möller and Trumbore (1997), ray-triangle intersection;
  Larsen and Howell (1986) and Lawson (1995), smoothing of approximate
  exchange areas so that reciprocity and summation hold.

## Physics scope

In scope:

- **Grey, diffuse, opaque surfaces** (emissivity = absorptivity, independent
  of wavelength and direction), transparent non-participating medium between
  them (vacuum or a gas that is not meshed).
- **Closed enclosures** (every direction from a surface ends on another
  surface of the enclosure) and **partial enclosures**, where the part of the
  hemisphere not covered by surfaces sees a black ambient at `T_amb`
  (`F_i,amb = 1 − Σ_j F_ij`). Radiation to the ambient only (`type:
  radiation`) stays as it is: it is the special case `F_ij = 0`.
- Emissivity constant per condition first; later in space and temperature
  (ADR 0015), which only changes when the radiosity system is rebuilt.
- Surfaces at fixed temperature (Dirichlet) take part in the exchange; their
  net flow appears in the consistent `heat_flow`.
- Stationary and transient studies; 2D planar, 2D axisymmetric and 3D.

Out of scope (each needs its own decision):

- **Participating (semi-transparent) media**: absorbing, emitting or
  scattering gases, glass, ceramics (radiative transfer equation, P1 or
  discrete ordinates).
- Spectral (band) and directional properties; specular and semitransparent
  surfaces (they need ray tracing of the reflections, "ray
  shooting").
- External sources (sun, lamps) and their shadows.
- Moving or deforming geometry (view factors are computed once per run).
- Radiation across **interior facets** between two meshed regions (ADR 0014
  rejects interior boundaries; a meshed air region is a participating
  medium, see above). The gap must not be meshed.
- 1D models: the two end points of a 1D domain face away from each other;
  the condition is refused there.

## Options

The decision has four parts: what a radiating "surface" is (the unknowns of
the radiosity balance), how view factors are computed, how the non-local
term enters the FEM solve, and how it runs in MPI.

### 1. Surface patches: per facet, per agglomerated patch, or per named boundary

The radiosity balance is solved on `N` **patches**, each with uniform
radiosity and irradiation:

- **(a) One patch per boundary facet** (Elmer, CalculiX; the P1 radiosity of
  commercial suites is close to it). Resolves the variation of irradiation along a
  surface; `N` grows with the mesh (`N²` cost).
- **(b) Agglomerated patches** of a target size (facets grouped by
  proximity and normal, inside one named boundary). Decouples the radiation
  resolution from the conduction mesh: the conduction mesh can be refined
  without `N²` blowing up.
- **(c) One patch per named boundary** (the classical lumped enclosure of
  textbooks). Cheap and exact when each surface is isothermal, and it is the
  natural form of the analytical verification cases; poor for large surfaces
  with strong gradients.

What is averaged matters. The proposal keeps **emission local** and
averages only the **irradiation**:

```text
q(x) = ε(x) σ T(x)⁴ − ε(x) G_i        for x on patch i
E_i  = (1/A_i) ∫_i ε σ T⁴ ds            (patch-mean emitted power, enters the balance)
```

so that a hot spot still radiates more, and with the patch balance written
in terms of `E_i` and `A_i` the total emitted power equals the total absorbed
power plus what leaves to the ambient, exactly (energy conservation to
round-off in a closed enclosure, which the consistent `heat_flow` will show).
Averaging `T` and then taking `T⁴` would not conserve energy.

Patch values are constant per patch, so they do not depend on the element
degree: P2 or P3 temperatures integrate `T⁴` by quadrature inside each patch.

### 2. View factors

For two patches, `F_ij = (1/A_i) ∫_i ∫_j cos θ_i cos θ_j / (π r²) V(x, y) dA_j dA_i`,
with `V` the visibility (1 if the segment is not blocked). Methods:

- **(a) Analytic / double-area integration without occlusion.** Polygon
  to polygon in closed form by contour integration (Schröder and Hanrahan
  1993), or Gauss quadrature of the double integral ("direct area
  integration" in commercial suites, CalculiX's mixed one-point/analytic scheme). Exact or high
  order, deterministic, cheap; **wrong when something blocks the view**
  (energy then not conserved). Quadrature is inaccurate for
  adjacent patches (the kernel is singular at a shared edge): use the closed
  form there.
- **(b) Hemicube** (Cohen and Greenberg 1985; the default of commercial suites). Renders the
  scene from each patch onto a hemicube z-buffer; handles occlusion
  naturally; error from pixel aliasing, controlled by resolution; cost
  `O(N · (resolution² + N))`; easiest fast on a GPU, which Omphys does not
  use.
- **(c) Ray casting** (Monte Carlo or quasi-random rays from each patch,
  first hit by a bounding-volume hierarchy, BVH). General, handles occlusion;
  statistical noise `O(rays^-1/2)` per factor unless many rays.
- **(d) Hybrid: unobstructed factor from (a), times a visibility fraction
  from a few rays between quadrature points** (Elmer's rays with recursive
  subdivision; Walton's View3D adaptive integration with obstruction tests).
  Accurate where unobstructed, occlusion only where needed; obstruction tests
  can be skipped for pairs no third patch can block (bounding volumes) or
  when the enclosure is declared convex.

Common to all:

- **Back-face culling:** pairs facing away (`cos θ ≤ 0`) are zero.
- **Reciprocity and summation.** Exact factors satisfy `A_i F_ij = A_j F_ji`
  and, in a closed enclosure, `Σ_j F_ij = 1`. Numerical factors violate both
  a little, which breaks energy conservation. Store the exchange areas
  `S_ij = A_i F_ij`, symmetrise `S ← (S + Sᵀ)/2`, and for a closed enclosure
  rescale symmetrically (`S_ij ← d_i S_ij d_j`, iterated until the row sums
  equal `A_i`; a least-squares smoothing in the spirit of Larsen and Howell
  1986 / Lawson 1995) so both hold to round-off. For a partial enclosure,
  only symmetrise; `F_i,amb = 1 − Σ_j F_ij` (clipped at 0, with a warning if
  it was negative beyond a tolerance). Report the corrections made (largest
  relative change) in the manifest: a large correction means too coarse a
  view factor computation.
- **Cost.** `N(N−1)/2` pairs (reciprocity halves it); per pair, the
  unobstructed factor is `O(1)`, the visibility `O(rays · log N)` with a BVH.
  Memory `8 N²` bytes dense: 1 000 patches 8 MB, 5 000 patches 200 MB, 10 000
  patches 800 MB. A `minimum_view_factor` cut-off (as in Elmer) can make it
  sparse later.
- **Dimension.**
  - *2D planar:* patches are segments of infinitely long strips; the
    unobstructed factor is exact by **Hottel's crossed strings**
    (`F_ij = (crossed − uncrossed) / (2 L_i)`); occlusion by testing the
    strings (or rays) against the other segments, with subdivision.
  - *2D axisymmetric:* patches are rings (frusta) of revolution; a surface
    can see itself and its own other side of the axis. Two routes: revolve
    the boundary into a virtual 3D mesh with `M` azimuthal sectors and reuse
    the 3D code (as commercial suites do), or integrate ring to ring with one azimuthal
    integral and occlusion tested on the revolved geometry (Elmer's
    axisymmetric factors). The first reuses the 3D verification; the second
    is cheaper per pair.
  - *3D:* triangles and quadrilaterals (facets of tetrahedra and hexahedra).
- **Caching.** View factors depend only on the radiating geometry, the patch
  definition and the method settings. Key: SHA-256 of the patch vertices in
  a **canonical order independent of the partition** (patches sorted by
  rounded centroid, then by vertices), the patch-to-facet grouping, the
  method, its parameters and an algorithm version number. Store as `.npz`
  next to the results (`results/<name>/cache/view_factors-<key>.npz`), with
  an option to point to a shared cache directory. The manifest records the
  key and whether the cache was hit.

### 3. Coupling into the FEM problem

The non-local part `−ε G_i(T)` cannot be written as a UFL form of `u`. Three
ways:

- **(A) Lagged irradiation, outer fixed point (Picard).** Given `T⁽ᵏ⁾`, compute
  `E`, solve the radiosity system for `G`, put `G` into the heat residual as
  a known coefficient (exactly the current radiation term with
  `T_amb⁴ → G/σ`, i.e. CalculiX's updated sink temperature), solve the heat
  problem with Newton (local Jacobian `4εσT³`), repeat until `G` stops
  changing. Minimal change to the backend, sparse Jacobian. Convergence is
  linear; slow when radiation dominates conduction (poorly conducting
  walls, high temperature, low emissivity, nearly closed
  cavities); can be accelerated (relaxation, Anderson).
- **(B) One Newton loop with the exact residual and a local (lumped)
  Jacobian.** Before each residual evaluation the backend recomputes `E`,
  solves the radiosity system and updates `G`; the Jacobian keeps only the
  local part `4εσT³` (the default of commercial suites, "only local contributions"). No nested
  loops and the converged answer is the exact discrete solution, but the
  convergence is that of a quasi-Newton method (linear); SNES's line search
  needs the same consistent residual.
- **(C) Full Newton with the non-local Jacobian.** The derivative of the
  non-local term is a dense `N × N` coupling between patches,
  `−B_ε F (I − R F)⁻¹ diag(1/A) B_4ᵀ` (with `R = diag(1 − ε)`, `B_ε` and `B_4`
  sparse DOF-to-patch matrices of `∫ ε φ_a` and `∫ 4εσT³ φ_a` over each patch).
  Three ways to use it:
  - assemble it into the matrix (Elmer's Gebhart factors, the "total
    irradiation" option of commercial suites): fill-in `O(N²)` couples every radiating DOF with
    every other; direct solvers lose most of their speed;
  - keep it as a **low-rank / matrix-free correction**: a PETSc shell matrix
    `J x = J_local x + B_ε (C (B_4ᵀ x))`, where applying `C` is one radiosity
    solve; Krylov solver preconditioned by `J_local` (already factorised or
    AMG). Quadratic Newton convergence, sparse storage, cost per Krylov
    iteration `O(N²)`. (PETSc's `MATLRC` stores the low-rank factors densely
    over all DOFs: too much memory for `N` in the thousands.)
  - a Woodbury update of a direct factorisation of `J_local`: exact, but
    needs `N` back-solves per Newton iteration.
- **(D) Radiosity as an extra unknown on the boundary** (commercial suites): `J` as a
  field on a boundary submesh, solved together with `T` (monolithic) or in its
  own segregated group. Mixed-dimensional block system in dolfinx; the
  dense block is still there (in the `J` rows), only moved.

For transients, the term is part of `N(u)` and the θ scheme evaluates it at
`tₙ` and `tₙ₊₁`; `G(Tⁿ)` is computed once per step and kept. A lagged
treatment over a time step (one Picard pass per step) is not acceptable:
it loses stability and order (ADR 0018 made the same point for segregated
coupling).

### 4. MPI

The radiating geometry is small (`O(N)` coordinates) next to the volume
mesh, so every option below **replicates the patch geometry on every rank**
(`allgather`), with patches in the canonical order of the cache key.

- **(a) Everything on rank 0:** rank 0 computes and stores `F` and solves the
  radiosity system; every iteration `E` is reduced to rank 0 and `G`
  broadcast. Simplest, deterministic, but the view factor computation does
  not scale and rank 0 holds `N²` numbers.
- **(b) Rows distributed:** each rank computes the rows of the patches it
  owns (any rank can, since geometry is replicated), stored as a PETSc
  distributed dense matrix (`MATMPIDENSE`); the radiosity system
  `(I − R F) J = ...` is solved with GMRES (it is diagonally dominant when
  some `ε > 0` or the enclosure is open, so a few iterations suffice); `E` is
  assembled per patch with an `allreduce` of an `N`-vector. Scales in time
  and memory.
- Either way, **same answer on any number of ranks** requires deterministic
  view factors: quasi-random ray points seeded per patch pair (never by
  rank), sums in a fixed order. Per-iteration communication is two
  `N`-vectors; negligible next to the FEM solve.

## Decision

**Grey diffuse net-radiation method on patches (per facet by default,
agglomerated or per named boundary on request), with local emission and
patch-constant irradiation; hybrid view factors (closed form or quadrature
for the unobstructed factor, times a deterministic ray-cast visibility),
symmetrised and, for closed enclosures, rescaled; the non-local term enters
the heat residual through a new optional `nonlocal` hook of the formulation
contract, solved first by Newton with the exact residual and the local
Jacobian (option B, with option A as a fallback), then with the matrix-free
non-local Jacobian (option C); patch geometry replicated, view factor rows
distributed, results cached by a partition-independent geometry hash.**

### 1. The model file

```yaml
physics:
  heat:
    type: heat_transfer
    discretization:
      degree: 2
      surface_to_surface:                 # optional; these are the defaults
        view_factors: auto                # auto | unobstructed | hybrid | hemicube (later)
        rays: 16                          # per patch pair, for the visibility
        patches: facets                   # facets | boundaries | {size: 5 mm}
        cache: true
    boundary_conditions:
      - type: surface_to_surface
        boundaries: [heater]
        emissivity: 0.9
        enclosure: oven                   # optional; default: one enclosure per physics
      - type: surface_to_surface
        boundaries: [walls, load]
        emissivity: 0.6
        enclosure: oven
      - type: surface_to_surface
        boundaries: [door]
        emissivity: 0.1
        enclosure: oven
        ambient_temperature: 20 degC      # this surface also sees the outside (open enclosure)
      - {type: temperature, boundaries: heater, temperature: 800 degC}   # allowed with s2s
      - {type: convection, boundaries: [walls], heat_transfer_coefficient: 5 W/(m^2*K),
         external_temperature: 20 degC}                                     # allowed with s2s
```

- `surface_to_surface` is a new condition type of `heat_transfer` (kind
  ROBIN), with `emissivity` (dimensionless, in [0, 1]) and optional
  `ambient_temperature` (K). A surface **with** `ambient_temperature` sends
  what it does not see of the enclosure to a black ambient at that
  temperature (the ambient view factor `F_amb` of commercial suites, Elmer's `Radiation Boundary Open`,
  CalculiX's environment temperature); a surface **without** it must be
  closed: its view factors are rescaled to sum to one, and if the computed
  sum is below `1 − tolerance` (default 2 %) the run stops ("surface door sees
  8 % of the outside; give ambient_temperature or add the missing
  surfaces"). Explicit, because silently closing an open enclosure gives
  plausible wrong answers.
- `enclosure` is an identifier (not a quantity): like the radiation groups of
  commercial suites, Elmer's `Radiation Boundary` and CalculiX's `CAVITY`, it tells which
  surfaces can see each other, so pairs across enclosures are never computed.
  Default: one enclosure per physics. This needs the schema to accept
  identifier-valued condition parameters (today every extra key is parsed as
  a quantity or expression): `ParameterSpec` gains a kind `identifier`.
- The numerical settings go in `discretization.surface_to_surface`, next to
  the element degree (ADR 0017): they set the radiation resolution, not the
  physics.
- The schema stays `schema_version: 1`: only keys are added.

### 2. Validation (`omphys validate`, no FEM engine)

- `emissivity` dimensionless in [0, 1]; `ambient_temperature` a temperature
  (with the `[degC]` warning of ADR 0015 for expressions);
- a boundary in at most one `surface_to_surface` condition, and never both
  `radiation` and `surface_to_surface` (double counting); `temperature`,
  `convection` and `heat_flux` may share it;
- every enclosure has at least two surfaces, or one surface (a single
  concave surface sees itself) with a warning;
- refused in 1D; `patches: {size: ...}` a positive length; `rays ≥ 1`;
- each enclosure listed with its surfaces, closed or open, in the validation
  summary.

Checks that need geometry run at the start of `omphys run`, on every rank
with the same message (as for CAD, ADR 0014): a surface not on the outer
boundary, a closed surface whose factors sum well below one, a negative
ambient factor beyond tolerance, `N` above a limit (default 20 000 patches
per enclosure, with the memory estimate in the message).

### 3. Where the code goes

- **Core (`omphys`)**, physics-agnostic:
  - formulation contract (ADR 0013 note): optional
    `nonlocal(context, setup, u) -> list[NonlocalTerm]`; a `NonlocalTerm` has
    `coefficients` (dolfinx functions or constants used in the forms of
    `nonlinear`), `update(u)` (called by the backend before every residual
    evaluation, and before the consistent boundary flow) and optionally
    `jacobian_action(u) -> (B_left, apply_C, B_right)` for option C. The
    backend wraps SNES's residual callback; the θ steppers call `update` at
    `tₙ` and `tₙ₊₁`;
  - `FenicsxContext` helpers for a boundary submesh and DG0 functions on it
    (one value per facet) usable in `ds` integrals of the parent mesh
    (dolfinx mixed-dimensional forms with `entity_maps`; to confirm in a
    spike on dolfinx 0.11). With `patches: boundaries` a dolfinx `Constant`
    per boundary is enough, so the first PR does not need the submesh.
- **Heat module (`omphys_heat`)**:
  - `domain`: the `surface_to_surface` condition type and its rules;
  - `infrastructure/radiation/`: patches, view factors (pure numpy, lazy
    imports, no dolfinx: testable on Windows without the FEM engine), the
    reciprocity/summation correction, the cache, the radiosity solve;
  - `infrastructure/fenicsx/`: the `NonlocalTerm` of the enclosure and the
    term `ε σ u⁴ v ds − ε G v ds` in `nonlinear`.

  View factors stay in the heat module until a second physics needs them;
  then they move to the core as geometry utilities in a separate ADR.

### 4. Results and manifest

Per enclosure: number of patches, method and settings, time spent, cache
key and hit, largest reciprocity and summation corrections, smallest and
largest ambient factor, radiosity iterations, nonlinear iterations. A
boundary quantity `net_radiation` (W; W/m on plane 2D), the net radiative
flow leaving each named boundary, `∫ ε (σT⁴ − G) ds`, next to `heat_flow`
(which includes it). Optionally the irradiation `G` as a facet field in the
output (later).

## Verification plan

View factors, no FEM (pure numpy unit tests, Windows):

1. Closed forms from Howell's catalogue
   (<http://www.thermalradiation.net/indexCat.html>): parallel coaxial
   rectangles and discs, perpendicular rectangles with a common edge,
   concentric spheres and coaxial cylinders (finite and infinite), 2D strips
   (crossed strings). Error decreasing with patch refinement, at the expected
   rate.
2. Reciprocity and summation residuals before and after the correction, on
   closed boxes, spheres and cylinders; corrections shrink with refinement.
3. Occlusion: two parallel plates with a blocking plate between (factor 0
   when fully blocked; a known partial value when half blocked); a concave
   L-shaped cavity.
4. Axisymmetric: sphere in sphere and cylinder in cylinder as revolved rings,
   against the 3D closed forms; 2D planar against crossed strings.
5. Determinism: identical factors (bitwise) for the same geometry in
   different facet orders and partitions; cache hit on the second run.

Radiosity and coupled FEM (integration, WSL, serial and `mpirun -n 2`):

6. **Two parallel plates**, isothermal faces (Dirichlet): the lumped answer
   `q = σ(T₁⁴ − T₂⁴) / (1/ε₁ + 1/ε₂ − 1)` in the limit of large aspect ratio
   (2D planar strips with the gap ends open to a 0 K ambient, error
   `O(gap/width)` as the analytic finite-plate formula predicts), and the
   exact finite-plate enclosure answer with Howell's `F₁₂`.
7. **Concentric cylinders (2D planar) and spheres (3D and 2D axisymmetric):**
   `Q = σ A₁ (T₁⁴ − T₂⁴) / (1/ε₁ + (A₁/A₂)(1/ε₂ − 1))`, with fixed temperatures
   and then with conduction through both shells (a 1D nonlinear equation
   solved to 1e-12 in the test gives the reference); the coupled FEM converges
   to it with mesh refinement.
8. **Three-surface enclosure** (long triangular or rectangular duct, 2D
   planar, one surface re-radiating/insulated): the net-radiation equations
   solved independently in the test; `patches: boundaries` reproduces them to
   round-off, `patches: facets` converges to the same total flows.
9. **Energy balance:** in a closed enclosure the net radiation sums to zero
   (round-off), and the consistent `heat_flow` closes the balance with the
   sources, stationary and transient.
10. **Manufactured solution:** choose `T` piecewise uniform on each radiating
    surface and smooth inside (so `G` is known exactly from the analytic view
    factors), derive the source and the other boundary data; the temperature
    error converges at the element rate (P1 2, P2 3), showing the radiation
    term does not spoil the order. A second manufactured case with `T`
    varying along the surfaces measures the patch error (expected `O(h)` in
    `G` with piecewise-constant irradiation, documented).
11. **Solvers agree:** options A, B and C give the same answer to the solver
    tolerance; iteration counts recorded (C quadratic).
12. **MPI:** same view factors, same temperatures (to tolerance) and the same
    manifest numbers on 1, 2 and 3 processes.
13. **Cross-check with an independent reference solution**: a small oven with a load,
    hemicube and direct area integration, as a benchmark under
    `benchmarks/validation/`.

## Alternatives considered

- **Lumped enclosures only (one patch per named boundary):** simple and enough
  for textbook cases, but wrong for large surfaces with strong temperature
  gradients (a heater facing a cold load). Kept as `patches: boundaries`.
- **Gebhart factors assembled into the heat matrix (Elmer's default):** the
  fill-in couples every radiating DOF with every other, which ruins direct
  solvers and AMG beyond a few thousand facets; the matrix-free correction
  gives the same Newton convergence without it.
- **Radiosity as a boundary field solved monolithically (commercial suites):** needs
  mixed-dimensional block systems in the backend for one physics, and the
  dense block is still there; commercial suites themselves solve it segregated by default.
  Revisit with the monolithic coupling of ADR 0018.
- **Hemicube as the first method:** handles occlusion uniformly, but its
  aliasing error is harder to verify and it needs a rasteriser Omphys does
  not have; possible later as `view_factors: hemicube`.
- **Pure Monte Carlo ray casting:** general, but noisy factors break
  reciprocity and slow convergence; used only for the visibility fraction.
- **External view factor tools (View3D, Elmer's `ViewFactors`):** proven, but
  separate binaries with their own geometry formats, not in conda-forge for
  every platform, and MPI and caching would still be ours. Useful as an
  independent check in tests if available.
- **Averaged temperature per patch (`T` then `T⁴`):** does not conserve
  energy; the patch-mean of `εσT⁴` does.

## Consequences

- The formulation contract gains an optional `nonlocal` hook; the backend's
  Newton gains a residual callback and, later, a shell Jacobian. Physics
  without non-local terms are unaffected (linear path, factorisation reuse).
- Condition parameters may be identifiers (`enclosure`), a small extension of
  `ParameterSpec` and the schema, usable by other physics.
- Runs with radiation enclosures cost `O(N²)` in memory and time; the
  manifest and the start-of-run messages make `N` and the memory visible,
  and the cache avoids paying twice.
- The heat module grows a numerical geometry library (view factors) with its
  own unit tests, runnable without the FEM engine.
- A coupled model (ADR 0018) with radiation in the heat physics works
  unchanged: the non-local term is internal to the heat residual.
- Interior radiation across meshed gaps and participating media remain
  impossible until interior facets (`dS`) and a radiative transfer physics
  are decided.

## Implementation plan (small PRs)

1. **View factors, unobstructed** (`omphys_heat/infrastructure/radiation`):
   3D closed form and quadrature, 2D crossed strings, reciprocity and
   summation correction, cache key; unit tests 1, 2, 5. No FEM.
2. **Occlusion and axisymmetric:** BVH and deterministic rays (hybrid
   method), revolved rings for 2D axisymmetric; unit tests 3, 4.
3. **Domain, schema and `omphys validate`:** identifier parameters,
   `surface_to_surface` condition, `discretization.surface_to_surface`, the
   rules of section 2; unit tests with file, line and field.
4. **Lumped coupling (`patches: boundaries`):** `nonlocal` hook and residual
   callback in the backend (option B, option A as fallback), heat
   formulation, manifest, `net_radiation`; integration tests 6–9 in serial
   and MPI (row-distributed factors, replicated geometry).
5. **Facet and agglomerated patches:** boundary submesh and facet DG0
   coefficients; tests 7–10 with refinement; an example in
   `examples/thermal/` (a heater radiating to a load in a box).
6. **Exact Jacobian (option C):** shell Jacobian with the radiosity solve,
   preconditioned by the local Jacobian; test 11; performance note.
7. **Transient and documentation:** θ scheme with `update` at both instants,
   transient tests; theory page, how-to, tutorial; reference-solution cross-check (test 13).

### Note (2026-12-09): PRs 1 and 2 implemented (view factors, no FEM)

Code in `modules/heat/src/omphys_heat/infrastructure/radiation/` (pure numpy; nothing
else imports it yet); tests `modules/heat/tests/test_radiation_view_factors.py` (tests
1, 2, 5) and `test_radiation_occlusion.py` (tests 3, 4). numpy joins the `dev`
dependency group so the tests run with `uv` on Windows.

How the plan above was realised:

- **3D unobstructed factor:** each facet clipped to the half-space in front of the
  other; the inner integral in closed form by Lambert's contour formula
  (differential area to polygon), the outer one by a degree-5 Gauss rule on
  subtriangles refined **adaptively** where a subtriangle is closer to the other facet
  than twice its size (graded towards the shared edge of adjacent facets, so the
  near-field cost grows like `2^depth`, not `4^depth`; `max_subdivision`, default 6);
  far pieces use 3-point and 1-point rules (beyond 5 and 12 diameters). This replaces
  the full Schröder–Hanrahan closed form: the adjacent-pair error falls by 4 per level
  (measured), 1e-9 at the default depth.
- **2D planar:** Hottel's crossed strings after clipping; exact to round-off.
- **Pairs once, in canonical order:** facets sorted by quantised coordinates
  (triangles rotated to their smallest vertex; patches by their smallest facet), each
  pair `i < j` computed once, so exchange areas are symmetric by construction and
  **bitwise identical** for any numbering (tested with renumbered vertices, facets,
  patches and rotated triangles, with and without occlusion). The cache key is the
  SHA-256 of the algorithm version, the settings and the canonical quantised
  geometry and grouping (sorting by quantised vertices rather than rounded centroids:
  same independence, with integers); the `.npz` stores canonical order and is read
  back in any numbering.
- **Occlusion (hybrid):** `rays` (default 16) segments per pair between fixed
  low-discrepancy points, weighted by `cos θ_i cos θ_j / r²`; a BVH traversed breadth
  first in numpy, Möller–Trumbore for triangles. Only facets with some vertex
  **behind** their own plane can block anything, so only those enter the BVH; on a
  convex enclosure there are none and `auto` casts no rays (`hybrid` tests every
  facet: same factors, a check of the culling).
- **Axisymmetric:** revolved into `M` sectors (answer 6); only the rows of sector 0 are
  computed, times `M` (exact by symmetry).
- **Correction:** symmetrise, error if a closed row sums below `1 − tolerance` (2 %),
  symmetric Sinkhorn rescaling of the closed rows (to 1e-14), ambient factor clipped
  at 0 with the negative ones reported; reported quantities: reciprocity and summation
  corrections (largest change of a factor), closure residual, iterations.

Measured accuracy (all against closed forms):

| Case | Result |
|------|--------|
| Parallel aligned rectangles (C-11), perpendicular with a common edge (C-14) | error ≤ 1e-6 asserted, ~1e-9 measured |
| Unit cube, opposite 0.19982 / adjacent 0.20004 | error ~1e-9; row sums 1 ± 1e-8 |
| Coaxial disks (C-41), polygonal disks | error `O(sides⁻²)` (ratio 4.0 per doubling), < 2e-3 at 48 sides |
| 2D strips, crossed strings | exact (1e-12) |
| Plate fully blocked / wall halving the view | 0 exactly / C-11 of the halves to 1e-6 |
| Concave L-shaped 2D cavity, strings around the corner | error < 2e-3 with 16 rays; row sums 1 ± 5e-3 |
| Concentric spheres 3D (icosphere, 160 facets) | `F_12 = 1 − 1e-7`, `F_21 = 0.25 ± 1e-6`; closure of the outer row 1.3e-3 (160 facets), 6e-4 (640): the ray estimate of partial visibility, removed by the correction |
| Concentric spheres, axisymmetric (8 segments × 16 sectors; 16 × 32) | `F_21 = 0.249998`; `0.2499995` |
| Coaxial disks, axisymmetric | error `O(M⁻²)` (ratio 4 per doubling) |

Performance (pure numpy, one process, on the development machine while shared with
other jobs, so upper bounds): closed box, no rays: 48 facets 0.9 s, 192 facets 2.2 s,
768 facets 8 s, 1 728 facets 21 s (~13 µs per pair); concentric spheres with rays:
160 facets 4 s, 640 facets 34 s; axisymmetric 16 segments × 32 sectors 16 s. The
`O(N²)` cost is what ADR 0022 anticipated; 10⁴ facets would take tens of minutes, so
the cache, `patches: {size}` agglomeration (which today still sums facet pairs) and a
compiled kernel are the levers for later PRs.

### Note (2026-12-09): PR 3 implemented (domain, schema, `omphys validate`)

The condition and its settings are validated; `omphys run` refuses them until PR 4.
Code in `omphys_heat/domain/surface_to_surface.py`; tests
`modules/heat/tests/test_surface_to_surface.py` (real YAML files, file, line and field)
and, for the core pieces, `core/tests/unit/domain/test_physics_extensions.py` and
`core/tests/unit/application/test_validate_extensions.py`.

Core extensions (physics-agnostic, each small):

- **Identifier parameters** (answer 3): `ParameterSpec.kind` is `QUANTITY` (default) or
  `IDENTIFIER`; names given to identifier parameters are kept apart in
  `Parameters.labels` (read with `identifier()`), so code that reads values never meets
  one. The conversion reads a name, not a quantity, for such a parameter.
- **Physics settings under `discretization`:** a `DiscretizationSection` (name and a
  `read` function) declared by the physics; `Discretization.sections` holds the object
  read, opaque to the core. A `SettingsError` carries the key inside the block, so the
  problem is located there. The JSON Schema allows any object under `discretization`
  besides `degree` (the keys depend on the physics).
- **Physics rules:** `PhysicsInterface.rules`, functions of the setup and the model's
  space returning `Finding` items (error, warning or note, with a path under the
  setup); the model raises the errors located at their fields, the report carries the
  warnings and the notes (the validation summary: each enclosure with its surfaces,
  closed or open, and the settings).
- **`BoundaryConditionType.with_essential`:** the example of §1 puts a fixed
  temperature and `surface_to_surface` on the same boundary, which the generic rule
  (an essential condition takes no other) refused; a type may now declare that it
  shares a boundary with an essential condition.
- **`BoundaryConditionType.unsolved`:** a reason text; `omphys run` refuses a model
  using the type before meshing ("cannot be solved yet: ... (ADR 0022 PR 4)"). PR 4
  removes it from `surface_to_surface`.

Choices within the decision, for the author to confirm:

- `emissivity` and `ambient_temperature` take **constants** for now (§ Physics scope:
  constant ε first); `ambient_temperature` is at least 0 K.
- Conditions without `enclosure` share the enclosure named `default`.
- `discretization.surface_to_surface` adds `max_patches` (20 000) and
  `closure_tolerance` (0.02) to the keys of §1, since §2 calls them defaults; `cache`
  is `true`, `false` or `{directory: path}` (answer 8; a relative path is taken from
  the model file's folder). `view_factors: hemicube` is refused as not available yet.
- The messages of the run-time checks (patch limit with the memory estimate and the
  pointer to `patches: {size: ...}`; the 98 % closure check) are written now
  (`check_patch_count`, `check_closure`) for PR 4 to call.

### Note (2026-12-09): answers to the PR 3 questions

Jânio (2026-12-09) accepted the suggestions of the PR 3 review
(`ADR_0022_PR3_QUESTIONS`):

1. The four core mechanisms (`DiscretizationSection`, `PhysicsInterface.rules`,
   `BoundaryConditionType.with_essential` and `.unsolved`) are recorded in
   their own short ADR, without code changes: ADR 0027.
2. A fixed temperature and `surface_to_surface` on the same boundary (allowed
   by `with_essential`): yes.
3. `emissivity` and `ambient_temperature` only constant for now: yes
   (constant ε first, answer 7).
4. The enclosure `default` for conditions without `enclosure`, the keys
   `max_patches` and `closure_tolerance`, `cache` relative to the model
   file's folder, and `ambient_temperature` of at least 0 K: yes.

### Note (2026-12-09): PR 4 implemented (lumped coupling, `patches: boundaries`)

`omphys run` solves `surface_to_surface` with `patches: boundaries` in stationary
steps. Code: the hook in `core/.../fenicsx/context.py` and `nonlocal_terms.py`, the
backend wiring in `backend.py` and `nonlinear.py`, the heat side in
`omphys_heat/infrastructure/fenicsx/enclosure.py` and `radiation/radiosity.py`. Tests:
`modules/heat/tests/test_radiation_radiosity.py` (radiosity against textbook cases;
distributed view factors bitwise equal for 1, 2 and 3 fake processes, 2D, 3D and
axisymmetric) and `modules/heat/tests/integration/test_heat_surface_to_surface.py`
(tests 6 to 9 below, serial and `mpirun -n 2`). Contract details: ADR 0013, note of
2026-12-09 (non-local terms).

How the plan was realised, and where it departs from the text above:

- **The hook is `nonlocal_terms`**, not `nonlocal` (a Python keyword). A
  `NonlocalTerm` has `name`, `coefficients`, `update(u)`, `lagged` and an optional
  `report()`; `jacobian_action` comes with PR 6. One term per enclosure, one dolfinx
  constant (the irradiation `G_i`) per boundary.
- **Option B by default, A as a setting** (answer 4): the new key
  `discretization.surface_to_surface.irradiation: exact | lagged`. `exact` wraps the
  SNES residual callback, so `update` runs before every residual evaluation (line
  search included); with the local Jacobian the convergence is linear, so Newton is
  allowed 4 × `solver.max_iterations` in that case (`NONLOCAL_ITERATION_FACTOR`).
  `lagged` holds `G` during each Newton solve and repeats until `G` changes by less
  than `relative_tolerance`.
- **Emission as patch means of `ε σ T⁴`** (not `ε σ T̄⁴`), and the view factors
  corrected in the **finite element areas** of the boundaries: the net radiation of a
  closed enclosure then sums to zero to round-off, also on axisymmetric models, where
  the revolved facets (64 sectors) are a little smaller than the surface of revolution
  (reported as `facet_area_difference` in the manifest).
- **View factors under MPI:** the radiating facets are gathered on every process
  (owned exterior facets, oriented away from the solid), each process computes the
  rows of a share of whole, globally aligned blocks of pairs and the partial rows are
  summed in canonical order after an `allgather`, so the factors are bitwise the same
  on any number of processes (a first version that split rows freely differed in the
  last bits in 3D). Rank 0 reads and writes the cache.
- **Run-time checks:** `check_patch_count` and `check_closure` (98 %) run at the first
  update, inside the solve, with the physics named in the message. `patches: facets`
  (the default) and `{size}` are refused there too, pointing to
  `patches: boundaries` and PR 5; so are transient steps (PR 7), a physics in a
  coupled group (ADR 0018) and a field broken by a contact resistance (ADR 0020). Since
  2026-12-27 `omphys validate` refuses the last two, with the rules the solver asks
  (`radiation_in_a_group`, `radiation_across_contacts`).
- **`heat_flow` and `net_radiation`:** `net_radiation` (W, or W/m in plane 2D) is
  `∫ ε (σ T⁴ − G) ds` on each radiating boundary; `heat_flow` stays the consistent
  flow conducted out of the solid. On a boundary at a fixed temperature the two differ
  by what the fixed temperature supplies (zero `heat_flow` on an isothermal body), so
  test 9 checks the balance on boundaries whose temperature is solved.
- **Core additions** for this (ADR 0013 note): `context.store`, `context.output_dir`,
  `context.base_dir` (from `MeshedGeometry.base_dir`, set by `GmshMesher`), and a
  `BoundaryIntegrand` may map boundaries to integrands.

Measured (serial; the same assertions pass with `mpirun -n 2`, 19 tests in 126 s):

| Test | Case | Result |
|------|------|--------|
| 6 | Parallel strips, width 1, gap 0.1, ε 0.8 / 0.5, 800 / 400 K, gap ends open to 0 K | net radiation equals the net-radiation equations with Hottel's `F₁₂` to 1e-10; 1 Newton iteration |
| 6 | Same, gap/width 0.01 | within `3·gap/width` of the infinite-plate formula |
| 5 | Second run of the same model | cache hit |
| 7 | Concentric cylinders (2D), spheres (axisymmetric), cube in a box (3D), fixed temperatures | the closed form with the model's areas to 1e-9; closed enclosure conserved to 1e-9; 2D within 5 % of the true circles |
| 7, 9 | Heated rod (q = 2e5 W/m³, k = 20, P2) in a shell cooled at 300 K | hottest temperature against the 1D nonlinear reference: 4.0e-3, 9.9e-4 of the rise (h = 0.1, 0.05; second order, the polygonal rod); `heat_flow` at the cold face equals the net radiation to 1e-6; Newton 23 and 34 iterations (exact), 20 outer and 49 Newton iterations (lagged) |
| 8 | Three-plate duct, one re-radiating, `exact` and `lagged` | net radiation equal to the equations solved in the test to 1e-6 (Newton's tolerance; the re-radiating plate's temperature is solved); 8 Newton iterations (exact), 11 outer (lagged) |

Timing (serial, shared machine): the axisymmetric spheres (64 sectors) take about
100 s, the 3D boxes 16 s, every other case below 2 s.

### Note (2026-12-09): PR 6 implemented (exact Jacobian, option C)

`irradiation: exact` (the default) now uses the exact Jacobian, and Newton's method
converges quadratically. Code: `LowRankJacobian` and `NonlocalTerm.jacobian` in
`core/.../fenicsx/context.py`, `install_jacobian` and `exact_jacobian_options` in
`nonlocal_terms.py`, `NewtonSolver(jacobians=...)` in `nonlinear.py`;
`RadiationEnclosure.jacobian` in `omphys_heat/infrastructure/fenicsx/enclosure.py`.
Tests: `test_the_exact_jacobian_converges_quadratically_to_the_same_answer` in
`modules/heat/tests/integration/test_heat_surface_to_surface.py` (test 11, serial and
`mpirun -n 2`) and `core/tests/unit/infrastructure/test_fenicsx_nonlocal_terms.py`.

**Representation.** The irradiation depends on the temperature only through the
patch-mean emitted powers `E_j`, so its derivative has rank at most the number of
patches `p`:

```text
J = J_local + sum_ij l_i K_ij r_j^T,
l_i(v) = ∫_Γi ε_i v ds,   r_j(v) = ∫_Γj 4 ε_j σ T³ v ds,   K = −M⁻¹ F diag(1/A),
M = I − F diag(1 − ε).
```

`J_local` is UFL's derivative at fixed `G` (as before) and stays the assembled AIJ
matrix; the SNES operator is a PETSc `python` matrix applying `J_local x + Σ l_i (K
(rᵀx))_i` (and its transpose), the vectors assembled at each Jacobian evaluation with
the Dirichlet rows and columns left out, as dolfinx does for `J_local`. Each Newton
step is solved with GMRES preconditioned by `J_local`: with the direct solver, its
LU factorisation, so the preconditioned operator is the identity plus rank `p` and
GMRES ends in at most `p + 1` iterations (`ksp_rtol` 1e-12, so the step is the
Newton step); with the iterative solver, CG (the operator is not symmetric) becomes
GMRES with GAMG on `J_local` and the study's tolerances. Not chosen: assembling the
dense block into the AIJ matrix (fill-in `O(n_Γ²)` among the degrees of freedom of the
radiating boundaries, and a new sparsity pattern), and a Sherman–Morrison–Woodbury
preconditioner (`p` extra solves per Jacobian, and exact only with a direct solver);
the shell keeps the user's preconditioner unchanged. The term interface is generic
(`LowRankJacobian`), so PR 5's facet patches can give the same form: there `p` grows
with the mesh, and a dense `K` of size `p²` with GMRES restarts (default 30) will need
the matrix-free radiosity solve of § 3 instead; to measure in PR 5.

**Measured** (serial; the same assertions pass with `mpirun -n 2`). Newton iterations
at the default tolerances (`relative_tolerance` 1e-8), in the PR 4 tests:

| Case | Option B (PR 4) | Option C (PR 6) |
|------|-----------------|-----------------|
| Heated rod in a cooled shell, P2, h = 0.1 / 0.05 | 23 / 34 | 9 / 11 |
| Three-surface duct, one re-radiating wall, P2 | 8 | 3 |

Test 11 (tolerance 1e-12, h = 0.05): the residual of C falls 3.1e1 → 2.0e-2 → 8.0e-9
on the rod (12 iterations, observed orders 1.98 and 2.0) and 1.8 → 7.2e-4 → 1.6e-10
on the duct (4 iterations, order 1.98), also with the iterative linear solver; B's
orders tend to 1.0 (ratio 0.38 per iteration on the rod, 0.16 on the duct). With
SNES's step-size test (`snes_stol`, on in every run) B stops on it before the residual
test (rod 34 iterations, duct 11), 1e-9 to 2e-9 (relative) from the answer; with that
test off, B meets the residual test too and C equals B to 1e-11 in the hottest
temperature and 1e-10 in the net radiation, and the duct's net radiation equals the
net-radiation equations to 1e-10 (the re-radiating plate is isothermal, so the
discrete answer is exact). The extra cost per Newton iteration is one GMRES solve of at
most `p + 1` iterations on the same factorisation and `2p` vector assemblies on the
boundaries; not timed separately (the test cases run in seconds either way), expected
small against the factorisation for `patches: boundaries`.

**Decisions (Jânio, 2026-12-09, accepted suggestions):**

1. `irradiation: exact` stays the default and, now that option C exists, uses the
   exact Jacobian; the iteration cap returns to `solver.max_iterations` (the factor
   `NONLOCAL_ITERATION_FACTOR` = 4 now applies only to a non-local term without
   `jacobian`, option B, which no physics uses today). Option B is no longer a setting:
   `exact` means C and `lagged` means A.
2. The hook keeps the name `nonlocal_terms` (`nonlocal` is a Python keyword); the text
   above that says `nonlocal` means it.
3. `heat_flow` on a radiating boundary at a fixed temperature is the flow *conducted*
   out of the solid there (what the fixed temperature takes or supplies), and
   `net_radiation` the radiation, reported separately; on a radiating boundary whose
   temperature is solved the two are equal. Documented in the model-file reference
   (`surface_to_surface`, Results) and the theory page (heat transfer, Heat flow).

### Note (2026-12-09): PR 5 implemented (facet and agglomerated patches)

`omphys run` solves `patches: facets` (the default) and `patches: {size: ...}`, and
`patches: boundaries` now goes through the same code. Code: `FactoredJacobian` in
`core/.../fenicsx/context.py` and its operator in `nonlocal_terms.py`; the stationary
Newton solve and the boundary integrals now pass `context.entity_maps`;
`omphys_heat/infrastructure/radiation/patches.py` (agglomeration) and
`RadiositySolver` in `radiation/radiosity.py`; `enclosure.py` rewritten. Tests:
`modules/heat/tests/test_radiation_patches.py`, the PR 5 section of
`modules/heat/tests/integration/test_heat_surface_to_surface.py` (serial and
`mpirun -n 2`), `core/tests/unit/infrastructure/test_fenicsx_nonlocal_terms.py`.
Example: `examples/thermal/radiant_oven` (a heater radiating to a load in a closed
cavity, 2D, from a STEP file; `examples/thermal`, as § Implementation plan says).

Choices within the decision (pre-approved by the author until the first release):

- **The irradiation is a DG0 function on a sub-mesh of the radiating facets** (one
  sub-mesh and entity map per enclosure, appended to `context.entity_maps`), used in
  the `ds` integrals of the parent mesh; dolfinx 0.11 assembles these mixed forms
  (checked in a spike, serial and two processes: owned sub-mesh cells are owned parent
  facets). The `{size}` and `boundaries` patches set the same value on the facets of a
  patch, so one code path serves the three kinds; the PR 4 and PR 6 tests pass
  unchanged on it.
- **Emission and areas per facet by one vector assembly** on the DG0 space
  (`∫ ε σ T⁴ w ds`, `∫ w ds`), gathered in the order of the processes and summed into
  patches; the view factor library keeps its canonical order, so the factors stay
  bitwise the same on any number of processes.
- **The Jacobian with many patches (the PR 6 warning).** `LowRankJacobian` stores one
  vector per patch and a dense `p × p` coupling: with `p` growing with the mesh that is
  `p` assemblies and `p²` memory per Jacobian. The new `FactoredJacobian` keeps two
  sparse matrices, `L` (`∫ ε v w ds`) and `R` (`∫ 4 ε σ T³ v w ds`), and a map `C`
  applied without forming it (`C = P K Pᵀ`, `P` the facet-to-patch sum); the shell
  operator is `J_local + L C Rᵀ`, Dirichlet rows and columns masked as before.
- **The radiosity balance with many patches.** `RadiositySolver` computes
  `H = M⁻¹ F` once (dense LU, `O(p³)`) up to `DIRECT_LIMIT` = 4 000 patches and then
  applies `G = H E + h` and `K y = −H (y/A)` with one product each; above, every
  solve is GMRES on `M` (restart 100, relative tolerance 1e-13, a small deterministic
  numpy implementation so every process does the same operations), with no second
  `p²` matrix. Measured on one thread (numpy, OpenBLAS), set-up and one solve:

  | p | dense: set-up / solve | GMRES: solve (iterations) |
  |---|---|---|
  | 1 000 | 0.35 s / 1.0 ms | 11 ms (7) |
  | 2 000 | 2.6 s / 3.4 ms | 40 ms (7) |
  | 4 000 | 18 s / 21 ms | 184 ms (6) |

  A Newton solve needs a few hundred solves (residuals, line search and one per
  GMRES iteration of each step), so the dense set-up pays for itself up to about
  4 000 patches; above, its `p³` cost (minutes) and second `p²` matrix do not. The
  view factors themselves (`O(N²)` facet pairs, ~13 µs each) dominate in both cases.
- **GMRES restart of the Newton step.** Kept at PETSc's default (30): the
  preconditioned operator is the identity plus a smoothing (radiative) correction
  whose eigenvalues cluster, so the iteration count does not grow with `p`
  (measured below).
- **Agglomeration** (`patches.py`): within each named boundary, recursive bisection at
  the median of the facet centroids along the longest extent, until a group spans at
  most `size` in every coordinate direction and its normals stay within 30° of their
  mean; ties broken by a quantised geometric order, patches numbered in that order, so
  the grouping depends on the geometry only. View factors are still summed from facet
  pairs (no saving in their time; a far-field patch-level quadrature is a later
  optimisation).
- **Closure check per boundary, worst patch**: `check_closure` gets the smallest row
  sum among the patches of a closed boundary (so the message names the boundary, and
  no patch is rescaled from below 98 %).
- **Manifest:** `patch_count`, `patches` per surface, `radiosity` (`direct` or
  `gmres`, GMRES iterations), `radiosity_set_up_seconds`; the boundary-to-boundary
  `view_factors` of each surface are the area-weighted sums of the patch factors (equal
  to the PR 4 values with `boundaries`).

Measured (serial; the same assertions pass with `mpirun -n 2`):

| Test | Case | Result |
|------|------|--------|
| 6–9, 11 | Every PR 4 and PR 6 case on the new code path (`patches: boundaries`) | unchanged: same tolerances, same Newton counts (quadratic) |
| 7 | Concentric cylinders (2D), 189 facet patches, fixed temperatures | net radiation equals the lumped closed form to 1.2e-7 (rotational symmetry: the radiosity is nearly uniform); closed enclosure conserved to 1e-9; 1 Newton iteration |
| 7 | Cube in a box (3D), 480 facet patches | conserved to 1e-9; 1.1 % below the lumped answer (the cube's corners see the box differently from its face centres: what facets resolve) |
| 5 | Facet factors, second run | cache hit, same answer |
| 8 | Duct, `{size: 10 m}` | 3 patches, equal to `boundaries` to 1e-10; `{size: 0.26 m}`: 4 patches per wall, conserved |
| 8 | Duct, facets, P1, h = 0.1 / 0.05 / 0.025 (30 / 60 / 120 patches) | net radiation of the hot wall 10 745.40 / 10 741.98 / 10 741.05 W/m: differences fall 3.7 times per halving (order ~1.9); re-radiating wall's net radiation below 1e-6; GMRES iterations per Newton step 6 at every size (restart 30 not reached) |
| — | `examples/thermal/radiant_oven` (248 facet patches, P2) | heater 2000.0 W/m out, load net radiation 2e-8 W/m, cavity sum 4e-12 W/m, outer walls carry the 2 kW/m to the air; 7 Newton iterations, 15 radiosity solves; view factors 9 s with rays |

The answer to the PR 6 warning: for the sizes measured the dense `p × p` coupling is
no longer formed per Jacobian, each radiosity solve is a product by `H`, and GMRES
needs 6 iterations per Newton step independently of `p`; the matrix-free radiosity
solve is used above 4 000 patches.

### Note (2026-12-09): PR 7, transient steps (partial: the reference case and the tutorial remain)

`omphys run` solves `surface_to_surface` in transient steps (fixed and adaptive θ
steps). Code: `NewtonThetaStepper(nonlocal_terms=..., entity_maps=...)` and
`integrate(..., nonlocal_terms=...)` in `core/.../fenicsx/transient.py`, `scaled` in
`nonlocal_terms.py`; the backend passes the terms and reports them. How-to:
`docs/how-to/model-radiation-between-surfaces.md`. Tests: the PR 7 section of
`modules/heat/tests/integration/test_heat_surface_to_surface.py`.

- **Both time levels exact**, as § 3 asks: the stepper keeps a copy of every
  coefficient of the non-local terms (here the irradiation function) for the old level;
  at the start of each step it updates the terms from `uⁿ` and copies the values, and
  `N(uⁿ)` is the nonlinear form with `u → uⁿ` *and* `G → G(uⁿ)`. `N(uⁿ⁺¹)` uses `G`
  updated before every residual evaluation, as in a stationary step.
- **Exact Jacobian weighted by θ**: the new level enters the residual times θ, so the
  terms' `jacobian` is scaled by the θ of the step (Rannacher half-steps: 1).
- **`irradiation: lagged` is refused** in transient steps (a lag over a step loses
  stability and order, § 3); the message points to `exact`.
- **Bug found and fixed:** after a transient step the backend evaluates the boundary
  quantities on the state function, not on Newton's unknown; the enclosures were cached
  per unknown, so `net_radiation` was taken with a fresh, zero irradiation. They are
  now cached per context.

Measured (serial): a rod (R = 0.5 m, k = 1e7 W/(m·K), so isothermal; ρc = 4e6
J/(m³·K)) at 1 000 K in a shell held at 300 K (2D, ε 0.7 / 0.4), cooling for 2 000 s,
against the lumped ODE solved with RK4 (rod volume of the inscribed polygon):
Crank–Nicolson with 4 / 8 / 16 steps, errors 5.5e-3 / 1.4e-3 / 3.6e-4 of the drop,
observed order 1.98 and 1.97, the same with `boundaries` and `facets` patches; about
two Newton iterations per step. Adaptive (step doubling, tolerance 1e-4): 5 steps, no
rejection, error 6.7e-4, net radiation at the end equal to the ODE's rate to 1.3e-4.
With a tolerance of 1e-6 the adaptive step fell to `min_step` at t = 0 (the estimate
stays at 1.4e-5): the initial state is not compatible with the shell's fixed face
(1 000 K inside, 300 K on the face), an error that does not shrink with the step; not
investigated further (question for the author).

Reference-solution cross-check (test 13, stationary part):
`benchmarks/validation/radiant_oven_reference`, the radiant oven example against an
independent reference solution (hemicube view factors), three meshes each. On 2.5 mm, P2,
facet patches: temperatures within 0.02 K of the reference's finest mesh, boundary heat
flows within 0.07 W/m (0.01 %), both inside the reference's own mesh spread (0.04 K,
0.23 W/m).

Still to do for PR 7: the tutorial and the transient part of the reference case.

### Note (2026-12-28): curved facets (`mesh.geometric_order: 2`)

Second-order cells were refused, because the view factors were those of flat facets. They are now
taken in 2D, axisymmetric and 3D models (`radiation/curved.py`, `radiation/quadratic.py`). Straight
cells keep their algorithm, their numbers and their cache entries.

- *Facets.* `SurfaceMesh.midpoints` holds the middle nodes. They come from the map of the cell, not
  from a numbering of its nodes. A second-order mesh whose facets are all flat uses the flat path.
- *Unobstructed exchange.* Quadrature over one curved facet, with its normal and measure at each
  point; the other through its contour (exact in 2D; in 3D chords of the curved edges, extrapolated).
  Neighbours on a smooth surface, and a facet with itself, are integrated over both.
- *Visibility.* Rays against the arcs (2D) or 16 flat triangles per facet (3D). Their ends come
  from one Hammersley sequence over the pair.
- *Revolution* into 32 sectors of curved triangles, against 64 flat ones.
- *Alternative not taken:* cutting each curved facet into flat ones for the existing code. It stays
  second order, and 4 pieces per facet cost 16 times the pairs.

**Found on the way, not changed:** the rays of *flat* facets take one coordinate of the two ends from
the same sequence, shifted by a constant, so more rays do not converge to the exact fraction. On two
concentric circles of 16 facets, F22 (0.5) is off by 4.5e-2 with 16 rays and with 256; with curved
facets, by 8.8e-3 and 1.5e-3. In a closed enclosure the correction takes most of it away. A change
there moves published numbers and every cache entry, so it is a decision of its own.

**Still refused:** `mesh.adaptive`, periodic constraints on the temperature and coupled groups, as
with straight cells.

**Verification** (`test_radiation_curved.py`; `test_heat_curved_radiation.py`, also on two
processes): closed forms of two cylinders, half circle, half sphere, coaxial cylinders, concentric
circles and spheres; summation and reciprocity before the correction; the net radiation of concentric
shells in 2D, axisymmetric and 3D models; a heated rod in a cooled shell. Numbers in the
[theory page](../theory/heat-transfer.md).

### Note (2026-12-28): the rays between flat facets

The defect found above is corrected (approved by the author on 2026-12-28). It is in every version
from 0.1.0 to 1.4.0 and there were two causes:

- *The ends of the rays.* The two ends took one coordinate from the same sequence, shifted by a
  constant: on a pair of segments the rays filled a line of the square of the two coordinates, not
  the square. One sequence now covers the pair (`flat_ray_ends`): `(k + 1/2) / n` with the
  golden-ratio sequence on segments, with a 3D Sobol' sequence on triangles.
- *The weight, planar 2D only.* The rays had the kernel of 3D, `1 / r⁴` with cosines that carry a
  factor `r` each, instead of the one of infinite strips, `1 / r³`.

**Alternative not taken:** the Hammersley sequence of the curved facets. With flat facets on evenly
divided surfaces the edge of a shadow is often a diagonal of the pair, where base 2 puts about
`sqrt(n)` of its points: at a corner that hides part of a cavity the error fell only from 1.7e-2 to
4.0e-3 between 16 and 1024 rays, against 7.9e-3 to 1.3e-4. In 3D it was worse with 16 rays too. The
curved facets keep it, and their numbers.

**Cache.** The key of flat surfaces has a version of the rays (`flat_rays`), unless the method is
`unobstructed`. Factors stored by earlier versions are computed again; those of curved facets stay.

Relative errors of the raw factors, with 16 / 256 rays (exact: closure, crossed strings, Howell C-11):

| Case | Before | After |
| --- | --- | --- |
| Concentric circles, 16 facets each, F22 | 9.1e-2 / 9.1e-2 | 2.3e-3 / 2.1e-3 |
| Two strips, a shield between them, 4 facets each | 2.6e-2 / 2.6e-2 | 5.4e-3 / 1.8e-3 |
| L-shaped cavity, 4 facets per side, past the corner | 5.2e-3 / 5.3e-3 | 7.9e-3 / 8.2e-5 |
| L-shaped cavity, 16 facets per side | 3.1e-4 / 3.1e-4 | 2.1e-3 / 5.0e-6 |
| Concentric spheres, 80 facets each, F22 | 1.8e-3 / 1.6e-3 | 1.1e-4 / 4.4e-4 |
| Two plates, a wall between them (3D) | 9.4e-3 / 9.6e-3 | 4.3e-3 / 4.5e-4 |
| Concentric spheres by revolution, F22 | 1.9e-3 / 2.3e-3 | 8.8e-4 / 3.4e-5 |

The L-shaped cavity is worse with the default 16 rays: the constant error of before happened to be
small there. In a closed cavity the correction of reciprocity and summation takes most of the error
away: the heat flux on the outer of the two circles (emissivity 0.8, one patch per facet) was off by
8.5e-3 and is now by 3.5e-3 with 16 rays, 1.2e-4 with 256. An open cavity has no such correction and keeps the whole
error. The time per ray is the same.
The radiant oven against the independent reference: largest temperature difference on the 2.5 mm mesh
0.018 K before, 0.012 K after; on 10 mm 0.21 K before, 0.13 K after, with the heat flow of the bottom
wall further away there (0.15 and 0.20 W/m, of 415).

A closed cavity could also be refused as open (more than 2 % of the view missing): with 16 rays
and 6 to 48 facets per circle (even numbers), 7 of 22 cases. Now 2 very coarse ones are, circles of 6
(accepted before, by chance) and of 10 facets; the message now says that more `rays` help.

## References

- CSC – IT Center for Science, *Elmer Models Manual*, version 26.1 (January
  2026), ch. 1 "Heat Equation".
  <https://www.nic.funet.fi/pub/sci/physics/elmer/doc/ElmerModelsManual.pdf>;
  source <https://github.com/ElmerCSC/elmerfem> (`fem/src/ViewFactors.F90`,
  `fem/src/RadiationFactors.F90`, `fem/tests/radiator3d_radiosity*`).
- G. Dhondt, *CalculiX CrunchiX User's Manual*, version 2.24: `*RADIATE`,
  `*VIEWFACTOR`, §10.7. <http://www.dhondt.de/ccx_2.24.pdf>
- M. F. Modest, *Radiative Heat Transfer*, 3rd ed., Academic Press, 2013,
  ch. 4 (view factors, crossed strings) and ch. 5 (grey diffuse enclosures).
- J. R. Howell, M. P. Mengüç, K. Daun, R. Siegel, *Thermal Radiation Heat
  Transfer*, 7th ed., CRC Press, 2020; J. R. Howell, *A Catalog of Radiation
  Heat Transfer Configuration Factors*, <http://www.thermalradiation.net/indexCat.html>.
- M. F. Cohen, D. P. Greenberg, "The hemi-cube: a radiosity solution for
  complex environments", *SIGGRAPH '85*, Computer Graphics 19(3), 31–40, 1985.
- P. Schröder, P. Hanrahan, "On the form factor between two polygons",
  *SIGGRAPH '93*, 163–164, 1993.
- G. N. Walton, *Calculation of Obstructed View Factors by Adaptive
  Integration*, NISTIR 6925, NIST, 2002.
- T. Möller, B. Trumbore, "Fast, minimum storage ray-triangle intersection",
  *Journal of Graphics Tools* 2(1), 21–28, 1997.
- M. E. Larsen, J. R. Howell, "Least-squares smoothing of direct-exchange
  areas in zonal analysis", *J. Heat Transfer* 108(1), 239–242, 1986;
  D. A. Lawson, "An improved method for smoothing approximate exchange
  areas", *Int. J. Heat Mass Transfer* 38(16), 3109–3110, 1995.
- F. P. Incropera et al., *Fundamentals of Heat and Mass Transfer*, ch. 13
  (radiation exchange between surfaces; enclosure examples).

The commercial-suite, Elmer and CalculiX statements above were checked in those
documents on 2026-12-08; bibliographic details of the papers (pages, issue)
should be checked before they are copied into the public theory page.

## Answers to the questions left open

Jânio (2026-12-08) accepted every recommendation below, as written: `facets` by
default with the 20 000-patch limit; closed by default with the 98 % check;
`enclosure` as an identifier parameter; solver path B first, C later, A as a
fallback; hybrid view factors only; revolve for axisymmetric models; a small
reference oven with constant ε as the first benchmark; cache next to the results.

1. **Patches by default.** Per facet (accurate, `N²` grows with the mesh) or
   agglomerated to a size (cheaper, one more setting)? *Recommendation:*
   `facets` by default with the 20 000-patch limit and a clear message
   pointing to `patches: {size: ...}`; `boundaries` for lumped models.
2. **Closed or open by default.** Should a surface without
   `ambient_temperature` be closed (factors rescaled, error if the sum is
   below 98 %)? *Recommendation:* yes, as in Elmer and CalculiX's closed
   cavities, with the check so an open geometry is never silently closed.
3. **`enclosure` as an identifier parameter.** Accept the small core change
   (identifier-valued parameters), or list the enclosures in a separate
   physics-level block? *Recommendation:* identifier parameter; it keeps all
   radiation data in the condition and is reusable.
4. **Solver path.** Start with option B (exact residual, local Jacobian, one
   Newton loop) and add the matrix-free exact Jacobian (C) only if a
   benchmark converges slowly? Or go straight to C? *Recommendation:* B
   first (PR 4), C in PR 6; A kept as a fallback setting.
5. **View factor method.** Hybrid (closed form or quadrature times ray
   visibility) as the only method at first, hemicube later only if needed?
   *Recommendation:* yes.
6. **Axisymmetric view factors.** Revolve to a virtual 3D surface with `M`
   sectors (as commercial suites; reuses the 3D code and tests) or ring-to-ring
   integration (cheaper)? *Recommendation:* revolve first, ring-to-ring as an
   optimisation.
7. **Target case.** Is there a model in mind (oven, vacuum furnace,
   electronics box, Petri dish incubator)? Sizes, temperatures and whether
   emissivity varies with temperature decide the first benchmark and
   whether ε(T) is needed in the first release. *Recommendation:* a small
   oven built in the reference code as the cross-check, constant ε first.
8. **Cache location.** Next to the results (`results/<name>/cache/`) or in a
   user cache directory shared between runs and models? *Recommendation:*
   next to the results by default (reproducible, easy to delete), with an
   option for a shared directory.

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
