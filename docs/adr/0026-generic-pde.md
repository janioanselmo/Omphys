# ADR 0026: A user-written PDE (`omphys-pde`) is declared in coefficient or general form, with every coefficient unit-checked against the field and the equation, and translated to UFL by the module; a restricted weak form comes later

- **Status:** Accepted (Jânio, 2026-12-09), with the answers to the questions below
- **Date:** 2026-12-09

## Context

RF-17 (phase 3, `docs/explanation/architecture.md`) asks for a "PDE in
coefficient form defined in the YAML": a physics module, `omphys-pde`, in which
the user writes an equation that no dedicated module offers yet (a diffusion
with reaction for a drug in a gel, a potential equation of an unusual material,
a prototype before a module is written, a teaching example). The plan in
`modules/pde/README.md` is the coefficient form,

```text
e_a ∂²u/∂t² + d_a ∂u/∂t + ∇·(−c∇u − αu + γ) + β·∇u + a u = f
```

with "MMS on each coefficient separately and combined". This ADR decides how
such an equation is written, checked, solved and verified, and how far it goes
(scalar or vector fields, systems, second-order time, eigenvalues).

What the code offers today:

- **A physics is a static `PhysicsInterface`** published by entry point
  (ADR 0012): its fields, condition types, source types and material
  properties, each with a fixed unit, are known before any model is read. A
  user-written PDE has none of that until the model says what the field is,
  what its unit is and which coefficients it has. This is the central design
  problem: the interface must be built *from* the model file, without the core
  learning what a coefficient form is (rule 2).
- **Values that vary are expressions** (ADR 0015): a hand-written grammar parsed
  into an AST in the domain, with dimensional analysis, dependences (space,
  time, field), column-precise errors, and a translator to UFL in the
  infrastructure. No `eval`, no Python, no user code. The language has no
  derivatives of fields and no vectors (both listed out of scope there).
- **Formulations return forms** (ADR 0013): `stationary` (`a`, `L`, Dirichlet
  conditions, space), `mass` (the form multiplying ∂u/∂t), `nonlinear`
  (`N(u; v)`, Newton with a UFL Jacobian), `storage` (ADR 0024), boundary
  quantities and the consistent boundary flow from the residual. The backend
  owns the θ scheme, Newton, outputs and the manifest. The residual convention
  is "a divergence-form conservation law integrated by parts, so its boundary
  terms are outflows". There is no second-order time stepper and no eigenvalue
  study.
- **Units** (ADR 0005, ADR 0010): every quantity has an explicit unit, SI inside
  the domain; `Dimension` and `Quantity.dimension` are in the shared kernel.
- **Coupling** (ADR 0018) binds roles to physics by the fields they solve (name
  and dimension), lets expressions and tables read the fields of other physics,
  and solves coupled groups segregated (phase 2) or monolithic (phase 3).
- **Sub-domains** (ADR 0025): `physics.<label>.regions` restricts a physics to a
  sub-mesh; the cut boundary gets the natural condition.
- **Degrees** (ADR 0017): a physics lists the Lagrange degrees it has verified.

The forces: safety (a model file is data and may come from someone else:
nothing in it may run code); units checked by `omphys validate` before any FEM
run, with file, line, field and column (RNF-11); the domain stays pure Python,
UFL only in the infrastructure (rule 1); the core knows no concrete physics and
no particular equation form (rule 2); the formulation contract of ADR 0013 does
not change for other modules; same result on any number of processes (RF-24);
verification (rule 6) for an equation the module authors never saw; the YAML
stays `schema_version: 1` (only additions).

### How comparable tools do it (primary sources)

- **Commercial multiphysics suites** (their equation-based modelling
  documentation):
  - Three formats: the general form, the coefficient form and the weak form;
    which one to choose is mostly a matter of convenience, and internally the
    general and coefficient forms are converted to the weak form.
  - **General form**: `e_a ∂²u/∂t² + d_a ∂u/∂t + ∇·Γ = f`, with the
    generalized Neumann condition `−n·Γ = g − qu + hᵀμ`, a general constraint
    `0 = R` and a Dirichlet condition `u = r`. Γ is the flux vector, typically
    the flux of a conserved quantity, whose normal component is continuous
    across interior surfaces. The coefficients can be functions of the spatial
    coordinates, the solution, time and the space and time derivatives of the
    solution.
  - **Coefficient form**: the equation above, with the Neumann condition
    `n·(c∇u + αu − γ) = g − qu + hᵀμ`. The equation is linear when the
    coefficients vary only with the spatial coordinates, nonlinear if c, α,
    β, a, h or q depend on u or its derivatives. c may be a scalar or an n×n
    matrix; α, β, γ are vectors. The coefficient form is a special case of the
    general form with `Γ = −c∇u − αu + γ` and `F = f − β·∇u − au`, with no
    difference in performance. Names: e_a mass, d_a damping or mass, c
    diffusion, α conservative flux convection, β convection, a absorption, γ
    conservative flux source, f source; g boundary source, q boundary
    absorption.
  - **Systems**: every form supports several dependent variables; the
    coefficients become matrices over the variable index; a singular
    `e_a`/`d_a` makes the system a DAE.
  - **Time**: a stationary step treats all time derivatives as zero, so e_a
    and d_a do not matter; `e_a = 0, d_a = 1` is parabolic (heat),
    `e_a = 1, d_a = 0` an undamped wave.
  - **Eigenvalues**: `u(t) = û e^{−λt}`, so `∂u/∂t → −λû`, `∂²u/∂t² → λ²û`;
    boundary conditions are treated as homogeneous and source or flux terms
    independent of the dependent variables are ignored; quadratic problems in
    λ are solved exactly in one step.
  - **Weak form**: contributions `W` per domain, boundary, edge and point
    selection, summed to `0 = Σ∫W`; a test operator distinguishes test
    functions from the solution and must occur linearly in each contribution
    (terms nonlinear in it are an error). Example:
    `test(u)*f+(Gammax*test(ux)+Gammay*test(uy))`.
  - **Units**: by default dimensionless, but units can be declared for the
    dependent variable and for the source term (the two sides of the
    equation); with the units of length and time they define the units of
    every other term.
  - **Conditions**: Dirichlet (each variable prescribed or not), constraint
    (`R = 0`), flux/source (`g`, and `q` for a Robin condition), and zero flux
    as the default boundary condition (insulation).
  - **Axisymmetry**: ∇ is the plain vector of partial derivatives, not the
    cylindrical divergence; the user multiplies the equation and its boundary
    conditions by a volume factor (r in an axisymmetric geometry).
- **FreeFEM** (documentation, "Keywords: Problem and Solve" and "Weak Form and
  Boundary Condition", <https://doc.freefem.org/documentation/finite-element.html>,
  source `FreeFem/FreeFem-doc`, `source/documentation/finite-element.rst`): "a
  problem must be given in variational form, so we need a bilinear form
  a(u,v), a linear form ℓ(f,v), and possibly a boundary condition form"
  (`problem P(u, v) = a(u,v) - l(f,v) + (boundary condition)`), written with
  `int2d(Th)(...)`, `int1d(Th, label)(...)` and `on(label, u=g)`; Dirichlet
  values are imposed by default with a penalty `tgv` ("Huge value (10³⁰)").
  FreeFEM is a full interpreted language: its scripts can also run shell
  commands (`exec`, "Execute an external command", `references/functions.rst`).
- **FEniCS / UFL** (<https://docs.fenicsproject.org/ufl/main/manual/form_language.html>):
  "UFL is built on top of the Python language, and any Python code is valid in
  the definition of a form"; measures `dx` (cell), `ds` (exterior facet), `dS`
  (interior facet); "UFL can compute derivatives of functionals or forms w.r.t.
  to a `Coefficient`" (`derivative`, used for Newton Jacobians). A form is
  Python code, not data.
- **Firedrake** (<https://www.firedrakeproject.org/variational-problems.html>):
  "Firedrake uses the UFL language to express variational problems";
  `solve(a == L, s)` for linear and `solve(F == 0, s)` for nonlinear problems;
  "UFL automates the symbolic differentiation of F to obtain the Jacobian".
  Same model as dolfinx: the user writes Python.
- **MOOSE** (`framework/doc/content/syntax/Kernels/index.md`,
  <https://github.com/idaholab/moose>): "A 'Kernel' is a piece of physics. It
  can represent one or more operators or terms in the weak form of a partial
  differential equation"; "To implement your own physics in MOOSE, you create
  your own kernel by subclassing the MOOSE `Kernel` class" (C++,
  `computeQpResidual`, with automatic differentiation in `ADKernel`). An input
  file composes an equation from stock kernels, each one term: `Diffusion`,
  `MatDiffusion`, `TimeDerivative`, `ConservativeAdvection`, `Reaction`
  ("a simple first-order reaction term"), `BodyForce`, `CoupledForce`
  (`framework/doc/content/source/kernels/`). Space-time data use
  `ParsedFunction`, an expression in `x, y, z, t` parsed by the *fparser*
  library (`source/functions/MooseParsedFunction.md`).
- **Elmer** (`fem/src/modules/ModelPDE.F90`, <https://github.com/ElmerCSC/elmerfem>,
  branch `devel`): "A prototype solver for advection-diffusion-reaction
  equation, This equation is generic and intended for education purposes". It
  reads the material keywords `diffusion coefficient`, `reaction coefficient`,
  `convection coefficient`, `time derivative coefficient` and `convection
  velocity i`, the body force `field source`, and the boundary keywords `field
  flux`, `robin coefficient` and `external field`; it assembles
  `ρ ∂u/∂t − ∇·(D∇u) + C a·∇u + R u = f` (lines 150–190). Keyword values may be
  MATC expressions or user Fortran procedures (ADR 0015).
- **deal.II** has no equation input language: the weak form is C++ written by
  the user; string functions go through `FunctionParser`, which "is a wrapper
  class for the muparser library" (<https://www.dealii.org/current/doxygen/deal.II/classFunctionParser.html>).

So: the general-purpose GUI tools (commercial suites) offer all three forms and derives
the units of every coefficient from two declared units; the code-first tools
(FreeFEM, UFL, Firedrake, deal.II) offer a weak form in a programming language,
which is code and cannot be accepted from an untrusted model file; MOOSE and
Elmer compose fixed terms from an input file, with parsed expressions for the
data. None checks the dimensions of a user equation before solving; commercial suites
report inconsistent units as warnings.

### Feasibility (2026-12-09, the UFL of the WSL environment with dolfinx 0.11, serial, no JIT, no MPI)

A standalone script (not in the repository) built, on an abstract P2 triangle
space, the strong-form source of a manufactured solution
`u_m = sin(πx) eʸ` for the coefficient form with a nonlinear diffusion
`c = 1 + u²`, constant α, γ = (y, 0), β = (1, 2) and a = 4, as
`div(−c∇u_m − αu_m + γ) + β·∇u_m + a u_m` with `ufl.div`/`ufl.grad` on
`SpatialCoordinate` and `expand_derivatives`; evaluated at (0.3, 0.7) it equals
the hand-differentiated value to 3.6e-15. `ufl.derivative` of the coefficient
form residual gave a bilinear Jacobian. So the automatic strong-form MMS and
Newton need no symbolic algebra outside UFL. No mesh, form compilation or solve
was run (the machine was busy; the plan's PRs run them).

## The equations

For one scalar field `u` (unit `[u]`) the module solves, in the regions of the
physics, the **coefficient form**

```text
e_a ∂²u/∂t² + d_a ∂u/∂t + ∇·(−c∇u − αu + γ) + β·∇u + a u = f
```

or the **general form**

```text
e_a ∂²u/∂t² + d_a ∂u/∂t + ∇·Γ = F          (Γ and F expressions of x, t, u, ∇u)
```

with, on boundaries, the Dirichlet condition `u = r` and the flux condition

```text
−n·Γ = g − q u          (coefficient form: Γ = −c∇u − αu + γ, so n·(c∇u + αu − γ) = g − q u)
```

where `n` is the outward normal, so `g` is an **inward** flux, as in commercial suites and
as heat's `heat_flux` and electric's `normal_current_density`. A boundary
without a condition has zero flux (`−n·Γ = 0`). Multiplying by a test function
`v` and integrating by parts gives the residual in Omphys' convention (ADR
0013: boundary terms are outflows):

```text
R(u; v) = ∫ (e_a ∂²u/∂t² + d_a ∂u/∂t) v dx − ∫ Γ·∇v dx − ∫ F v dx − Σ ∫ (g − q u) v ds
```

and for the coefficient form, split as the formulation contract wants:

```text
a(u, v) = ∫ (c∇u + αu)·∇v dx + ∫ (β·∇u + a u) v dx + Σ ∫ q u v ds
L(v)    = ∫ γ·∇v dx + ∫ f v dx + Σ ∫ g v ds
m(u, v) = ∫ d_a u v dx
```

Axisymmetric models need nothing from the user: the context's `dx` and `ds`
carry 2πr (ADR 0013 note), so `∫ Γ·∇v dx` is the weak form of the *physical*
divergence `(1/r)∂(rΓ_r)/∂r + ∂Γ_z/∂z`. This differs from the PDE
interfaces of commercial suites, where ∇ is the plain vector of partial derivatives and the user
multiplies by r; it is what heat and electric already do.

## Options

### F. Which forms a model may write

- **F1. Coefficient form only.** Every term is a named coefficient, each with a
  dimension derived from two units (see U), each a constant, expression or
  table (ADR 0015). Linear or nonlinear is decided per coefficient by its
  dependences; the split into `a`, `L`, `m`, `N` is mechanical; the strong
  form is known, so the MMS source can be generated independently of the weak
  form (see V). Covers diffusion, reaction, convection, Poisson, Helmholtz,
  heat, electric potential, Darcy pressure, Fick, telegraph and wave
  equations. Cannot write a flux that is not of the form `−c∇u − αu + γ` with
  scalar-or-matrix `c` (p-Laplacian `−|∇u|^{p−2}∇u` is reachable only if `c`
  may depend on `∇u`, see N).
- **F2. General form: flux Γ and source F as expressions.** Strictly more
  general (the coefficient form is the substitution `Γ = −c∇u − αu + γ`, `F = f − β·∇u − au`), and still a
  strong form: the MMS source is `∇·Γ(u_m) − F(u_m)` in UFL. Needs derivatives
  of the field in the expression language (`∂u/∂x`), which ADR 0015 left out,
  and a vector written as a list of scalar expressions (one per coordinate).
  Coefficient checks are fewer (Γ has one dimension, `[f]·m`), and errors are
  less specific ("the flux has the wrong dimension" rather than "the
  diffusion has the wrong dimension").
- **F3. Restricted weak form, without `eval`.** The user writes the integrand,
  in a grammar that extends ADR 0015's with test functions (`test(u)`) and a
  few UFL-named vector operators (`grad`, `dot`, `inner`), parsed by our parser
  into AST nodes and translated to UFL; the YAML key decides where it is
  integrated (domain, or a named boundary through a condition), so no
  measures or tags are written. The most general (any second-order scalar
  equation, energy-like forms, boundary-only terms), but: no strong form, so
  the independent MMS check is impossible (only the "residual MMS", see V);
  the checker must prove that every additive term is linear in exactly one
  test function and must track shapes (scalar or vector), a real extension of
  the grammar; the split into `a`, `L`, `m` needs a linearity analysis in the
  trial function or everything goes through Newton; and the Omphys sign
  convention for boundary flows (ADR 0013) is no longer guaranteed by
  construction.
- **F4. Real UFL text.** Rejected: UFL is Python ("any Python code is valid in
  the definition of a form"), so accepting it means `eval` (ADR 0015 force 1,
  option D).
- **F5. Combinations.** Commercial suites offer all three because each is convenient for
  something. In Omphys they can arrive in order, since each needs more
  machinery than the previous one: F1 needs only today's expressions; F2 needs
  field derivatives in expressions; F3 needs test functions, shapes and a
  linearity checker.

### N. Unknowns: scalar, systems, vectors

- **N1. One scalar field per physics.** Fits the formulation contract
  unchanged (`LinearForms` returns one space and one field name), outputs,
  probes and the consistent boundary flow (scalar only, ADR 0013 note).
- **N2. Systems as several single-field `pde` physics coupled by ADR 0018.**
  Each equation is its own physics; a coefficient of one may read the field of
  another (ADR 0018 section 5), and the dependence graph puts them in one
  coupled group, solved segregated now and monolithic (one Newton, block
  Jacobian by UFL) in ADR 0018 phase 3. No contract change; each field keeps
  its own degree and regions (ADR 0025: a species only in the gel). Limits:
  cross time-derivative terms (an off-diagonal `d_a`, DAE systems) cannot be
  written; cross-diffusion (`∇·(c₁₂∇u₂)`) needs the gradient of another
  physics' field, which ADR 0018 section 5 excludes from expressions today.
- **N3. One physics with several fields on a mixed element** (the
  "number of dependent variables" of commercial suites). Allows matrices of coefficients and
  off-diagonal time terms, but needs a contract extension (several fields per
  `LinearForms`, sub-function outputs, reactions per component) and duplicates
  what ADR 0018's monolithic strategy will do between physics.
- **N4. Vector fields** (`shape: vector`, e.g. a user-written elasticity). Needs
  vector and tensor coefficients (a fourth-order `c` in the system form),
  vector expressions, hoop terms on axisymmetric models (ADR 0013 note) and
  vector boundary data. Solid mechanics gets its own module
  (`SOLID_MECHANICS_MODULE`), which is the better place for the common vector
  PDE; a generic vector PDE can follow with F3 once shapes exist.

### I. How the physics interface comes from the model

- **I1. A static interface `pde` with a dimensionless field `u`.** No core
  change, but the field has no name or unit, so no coupling by field (ADR 0018
  matches roles by name and dimension), no unit checks, and every PDE in a
  model would solve a field called `u`.
- **I2. A configurable physics** (recommended). The `omphys.physics` entry point
  of the module publishes, instead of a `PhysicsInterface`, an object
  satisfying a small domain protocol, `ConfigurablePhysics`, whose
  `configure(equation, space)` receives the model's `equation:` block (already
  turned into domain values: quantities, expressions, tables, names) and
  returns a `PhysicsInterface` (field name and unit, generated condition types
  with their units, degrees, `quasi_static`) plus an opaque, frozen
  *specification* that the module's formulation reads. The core learns only
  "some physics are configured by an `equation` block"; what a coefficient is
  stays in the module's pure-Python domain (rule 2 holds, `omphys validate`
  still works without the FEM engine).
- **I3. Teach the core the coefficient form** (a `domain/equations` context).
  Simple to call, but the core would then know an equation form, which is
  exactly rule 2's line; and a second family (a boundary PDE, a vector form)
  would grow the core again.

### U. Units

- **U1. Dimensionless by default** (the default of commercial suites). Easy to start, but it
  bypasses ADR 0005; every coefficient's unit check becomes "everything is
  1", and a field that a coupling or another physics reads would have no
  dimension.
- **U2. Two declared units: the field's `[u]` and the equation's `[f]`**
  (the two quantities of commercial suites, recommended), both required, `1` allowed. Every
  other unit follows (table below), so each coefficient, condition parameter
  and initial value is checked by the existing `ParameterSpec` machinery.
- **U3. Infer `[f]` from the first coefficient given.** Saves a line, but the
  error then lands on the *second* coefficient, which may be the right one,
  and changing the order of keys changes the message.

### V. Verification of an equation nobody has seen

- **V1. Strong-form MMS** (coefficient and general forms). From a manufactured
  `u_m(x, t)`, the infrastructure builds in UFL the source
  `f_m = e_a ∂²u_m/∂t² + d_a ∂u_m/∂t + ∇·Γ(u_m) + ...`, the Dirichlet data
  `u_m` and the flux data `g_m = −n·Γ(u_m) + q u_m`, with the user's own
  coefficients evaluated at `u_m` (so nonlinear coefficients are covered),
  solves on refined meshes and reports L2 and H1 rates (expected p+1 and p).
  The source is built from the strong operator, not from the weak form, so a
  sign or a missing term in the translation to the weak form is caught.
- **V2. Residual MMS.** Solve `R(u; v) = R(u_m; v)`; `u_m` is then the exact
  solution of the continuous problem for any form, weak form included, with no
  strong form needed. It checks convergence and the discretization, but not
  the translation (a wrong weak form is wrong on both sides). The only
  automatic check available for F3.
- **V3. Equivalence with existing modules.** Heat and electric written as a
  `pde` must reproduce those modules to round-off: same mesh, same degree,
  same forms up to the order of summation. Catches sign and unit conventions
  against code that is already verified against analytical solutions and
  an independent reference solution (benchmark `heat_plate_reference`).

## Decision

Adopt **I2 + U2 + F1 first, then F2, then F3 (F5 in order) + N1 with N2 for
systems + V1, V2 and V3**. A physics module `omphys-pde` (`PHYSICS`, physics
type `pde`) publishes a configurable physics; the model's `equation:` block
names one scalar field and its unit, the unit of the equation, the form and its
coefficients; the module's domain derives the unit of every coefficient,
generates the physics interface (Dirichlet and flux conditions in the field's
units) and checks everything in `omphys validate`; its formulation translates
the coefficients to UFL forms in the infrastructure through `context.value`,
splitting them into `a`, `L`, `m` and `N` by their dependences. Systems are
several `pde` physics coupled through ADR 0018. Second-order time, eigenvalue
studies and vector fields are separate decisions.

### 1. The model file

A drug diffusing and decaying in a gel, released from a coated face:

```yaml
schema_version: 1
name: drug_release
geometry:
  space: 2d
  regions: [gel, tissue]
  boundaries: [coating, outer]
  source: {primitive: {...}}
materials: {}                         # the coefficients live in the equation
physics:
  drug:
    type: pde
    equation:
      form: coefficient               # coefficient | general (weak: later, section 9)
      field: concentration            # the unknown's name, unique in the model
      unit: mol/m^3                   # [u]
      source_unit: mol/(m^3*s)        # [f]: the unit of every term of the equation
      coefficients:                   # omitted coefficients are zero
        damping: 1                    # d_a: [f]·s/[u] = 1
        diffusion: 2e-10 m^2/s        # c: [f]·m²/[u] = m²/s
        absorption: 1e-4 1/s          # a: [f]/[u] = 1/s (first-order decay)
      by_region:                      # optional overrides, each region at most once
        - regions: [tissue]
          coefficients:
            diffusion: 5e-11 m^2/s
            absorption: {expression: "1e-4[1/s] + 2e-5[1/s]*(concentration/1[mol/m^3])"}
    boundary_conditions:
      - type: flux                    # −n·Γ = flux − absorption·u (inward flux)
        boundaries: coating
        flux: {expression: "1e-7[mol/(m^2*s)]*exp(-t/1[h])"}
      - {type: dirichlet, boundaries: outer, concentration: 0 mol/m^3}
    initial: {concentration: 0 mol/m^3}
    discretization: {degree: 2}
studies:
  release:
    steps:
      - {type: transient, span: {end: 24 h, step: 10 min}, physics: [drug]}
```

The heat equation, written as a PDE (equivalent to `heat_transfer` with
constant properties, convection on `walls`):

```yaml
physics:
  heat_as_pde:
    type: pde
    equation:
      form: coefficient
      field: temperature
      unit: K
      source_unit: W/m^3
      coefficients:
        damping: 3.9e6 J/(m^3*K)      # ρ c_p
        diffusion: 45 W/(m*K)         # k (a matrix: [[kxx, kxy], [kyx, kyy]], or a diagonal [kxx, kyy])
        source: 1 MW/m^3              # Q
    boundary_conditions:
      - {type: flux, boundaries: walls, flux: {expression: "10[W/(m^2*K)]*20[degC]"},
         absorption: 10 W/(m^2*K)}    # h (T_ext − T) = h T_ext − h T
      - {type: dirichlet, boundaries: base, temperature: 80 degC}
    initial: {temperature: 20 degC}
```

A nonlinear equation in general form (a p-Laplacian with `p = 3`, after PR 6):

```yaml
    equation:
      form: general
      field: u
      unit: 1
      source_unit: 1/m^2
      flux:                            # Γ, one entry per coordinate of the space
        - {expression: "-sqrt(diff(u, x)^2 + diff(u, y)^2) * 1[m] * diff(u, x)"}
        - {expression: "-sqrt(diff(u, x)^2 + diff(u, y)^2) * 1[m] * diff(u, y)"}
      source: 1 1/m^2                 # F
```

Two coupled species (a system, N2): each is a `pde` physics whose coefficients
read the other's field; the step solves both, and ADR 0018 groups them.

```yaml
physics:
  a_species:
    type: pde
    equation:
      form: coefficient
      field: c_a
      unit: mol/m^3
      source_unit: mol/(m^3*s)
      coefficients:
        damping: 1
        diffusion: 1e-9 m^2/s
        source: {expression: "-2[m^3/(mol*s)]*c_a*c_b"}     # A + B → C, rate k c_a c_b
  b_species:
    type: pde
    equation:
      form: coefficient
      field: c_b
      unit: mol/m^3
      source_unit: mol/(m^3*s)
      coefficients:
        damping: 1
        diffusion: 2e-9 m^2/s
        source: {expression: "-2[m^3/(mol*s)]*c_a*c_b"}
studies:
  main:
    coupling_strategy: segregated     # monolithic once ADR 0018 phase 3 ships
    steps: [{type: transient, span: {end: 1 h, step: 1 min}, physics: [a_species, b_species]}]
```

Rules of the syntax:

- `equation` is accepted only for a physics type that is configurable; it is
  required for `pde`. Scalars in it are values in the forms of ADR 0015
  (quantity text, `{expression: ...}`, `{table: ...}`); `form`, `field` and the
  units are plain strings.
- **Coefficient names** are descriptive, with the usual symbol in the reference
  page and in every message: `mass` (e_a), `damping` (d_a), `diffusion` (c),
  `conservative_convection` (α), `conservative_source` (γ), `convection` (β),
  `absorption` (a), `source` (f). General form: `mass`, `damping`, `flux` (Γ),
  `source` (F), and `storage` (S, section 4). Omitted means zero, except that
  at least one spatial term must be present (rule 6).
- **Vectors** (α, β, γ, Γ) are lists with one value per coordinate of the
  model's space (`x, y, z`; `r, z` on axisymmetric models; one on `1d`).
  **`diffusion`** is a scalar, a list (a diagonal matrix) or a list of lists
  (a full matrix), each entry a value.
- `by_region` entries replace coefficients on their regions; the rest keep the
  equation's coefficients (commercial suites do the same with several coefficient-form
  nodes on domain selections).
- **Expressions** in coefficients may use `x, y, z` (or `r, z`), `t`, the
  physics' own field, fields of other physics (ADR 0018 section 5, which makes
  a coupled group), and, new, `diff(<field>, <coordinate>)`, the partial
  derivative of the physics' own field (PR 2; dimension `[u]/m`). In general
  form `flux` and `source` are where `diff` is mostly used; in the coefficient
  form it lets `diffusion` depend on `|∇u|`.

### 2. Units

From `unit` `[u]` and `source_unit` `[f]`, with lengths in m and times in s:

| Name | Symbol | Dimension | Heat (`[u]` = K, `[f]` = W/m³) | Electric (V, A/m³) |
| --- | --- | --- | --- | --- |
| `mass` | e_a | [f]·s²/[u] | | |
| `damping` | d_a | [f]·s/[u] | J/(m³·K) (ρc_p) | (none, quasi-static) |
| `diffusion` | c | [f]·m²/[u] | W/(m·K) (k) | S/m (σ) |
| `conservative_convection` | α | [f]·m/[u] (vector) | | |
| `conservative_source` | γ | [f]·m (vector) | | |
| `convection` | β | [f]·m/[u] (vector) | J/(m²·s·K) (ρc_p **u**) | |
| `absorption` | a | [f]/[u] | | |
| `source` | f | [f] | W/m³ (Q) | A/m³ (Q_j) |
| general `flux` | Γ | [f]·m (vector) | W/m² | A/m² |
| general `source` | F | [f] | | |
| general `storage` | S | [f]·s | J/m³ (enthalpy) | |
| condition `flux` | g | [f]·m | W/m² | A/m² |
| condition `absorption` | q | [f]·m/[u] | W/(m²·K) (h) | |
| `dirichlet`, `initial` | r, u₀ | [u] | K | V |
| boundary flow (reaction) | | [f]·m³ | W | A |

Each becomes a `ParameterSpec` of the generated interface (or of the
specification, for coefficients), so the existing checks apply: dimension of
constants and tables, dimension inference of expressions (ADR 0015), `°C`
rules (ADR 0010: a field in `degC` is solved in K; a lone `[degC]` literal is
absolute). The boundary flow's unit uses `context.boundary_measure_unit` on
plane 2D and 1D models (ADR 0013 note), as heat does.

### 3. Conditions

`configure` generates, for the field `<f>`:

| Type | Kind | Parameters | Placement |
| --- | --- | --- | --- |
| `dirichlet` | DIRICHLET | `<f>` ([u]; space, time) | ANY (ADR 0020) |
| `flux` | ROBIN (NEUMANN when `absorption` is absent) | `flux` ([f]·m), `absorption` ([f]·m/[u]); space, time, field | OUTER (and one-sided interfaces, ADR 0025) |

- A boundary without a condition has zero flux (the usual zero-flux default);
  so does the cut boundary of a physics on part of the regions (ADR 0025, B1).
- On an internal interface (ADR 0020 class 1) a surface source
  `interface_flux` (`∫_S g v dS`, [f]·m, placement INTERFACE) follows the heat
  module's surface source when that lands; a jump condition (class 2) follows
  ADR 0020 class 2. Neither is in the first PRs.
- Constraints `R = 0`, weak constraints, periodic conditions and point or edge
  sources are out of scope.
- The consistent boundary flow (`BoundaryReaction`, ADR 0013 note) is reported
  as `flow` in `[f]·m³` (outward), so the total flux through an electrode or
  a coated face is in the manifest with no user expression.

### 4. Studies and nonlinearity

- **Stationary:** `mass` and `damping` are ignored, as in commercial suites;
  `omphys validate` lists them as "ignored in stationary steps" (a note, not a
  warning).
- **First-order transient:** `damping` gives `mass(...)` = `∫ d_a u v dx`, and
  the backend's θ scheme, Rannacher start-up and adaptive steps (ADR 0023) work
  unchanged. `damping` may vary in space (and by region), not in time or with
  a field: the backend assembles the mass form once. A conservative nonlinear
  time term is written in general form as `storage: S(u)` (`∂S(u)/∂t`), which
  maps to ADR 0024's `storage` protocol (Newton per step); a non-conservative
  `d_a(u) ∂u/∂t` is refused with that suggestion (question 6).
- **Quasi-static:** with `mass` and `damping` both absent, `configure` sets
  `quasi_static = True` (like electric currents): a transient step solves the
  equation at each instant and no initial value is needed.
- **Second-order transient (`mass`, e_a):** needs a second-order stepper
  (Newmark-β or generalized-α) that does not exist. Until a separate ADR adds
  it to the backend (shared with solid dynamics), a transient step with a
  `mass` coefficient is refused by `omphys validate`; in stationary steps it is
  ignored as above (question 7).
- **Eigenvalues:** a later study type (`eigenvalue`, SLEPc through dolfinx),
  also needed by solid mechanics (modes); its own ADR. The PDE formulation will
  give the stiffness from `a` (homogeneous conditions, sources dropped, as
  commercial suites do) and the mass from `damping` (λ) or `mass` (λ², a quadratic
  problem).
- **Nonlinearity**, decided per term by `depends_on` (ADR 0015) on the
  physics' own field and `diff` of it: a term whose coefficient depends on
  them goes to `nonlinear` (Newton, Jacobian by `ufl.derivative`, the
  continuation fallback and the start-independent stopping test of ADR 0013's
  notes); a coefficient of a bilinear term that depends on time also goes to
  `nonlinear` (the θ stepper refuses `t` in `a`, ADR 0015 note); a coefficient
  that reads only fields of *other* physics stays in `a` and the backend
  reassembles it (ADR 0018 section 4). Everything else is in `a`, `L`, `m`
  (one factorisation). Newton starts from the initial value when given, else
  from the mean Dirichlet value, else zero; the manifest lists the split.

### 5. Layers and security

- **Core, domain:** `omphys.domain.physics` gains `ConfigurablePhysics`
  (protocol: `name`, `description`, `configure(equation, space) ->
  ConfiguredPhysics`), `ConfiguredPhysics(interface, specification)` and
  `EquationBlock`, an immutable tree of names, lists and `ParameterValue`s
  with the path of every node (for messages). `PhysicsSetup` gains
  `specification` (opaque to the core). No knowledge of any equation form.
- **Core, application:** `PhysicsDoc.equation` (a nested mapping; values in the
  ADR 0015 forms) is converted into an `EquationBlock`, keeping each node's
  line; the `PhysicsCatalog` returns either kind; conversion calls `configure`
  and validates the setup against the produced interface as for any physics.
- **Core, infrastructure:** the entry-point loader accepts a configurable
  object under `omphys.physics`; `omphys modules` marks it "configured by the
  model".
- **Expressions (core domain and infrastructure):** `diff(field, coordinate)`
  joins the grammar, allowed only in scopes that ask for it
  (`Scope.derivatives`), with dimension `[field]/m` and a `FIELD` dependence;
  the UFL translator maps it to `ufl.grad(u)[i]` (with `r, z` as mesh x, y on
  axisymmetric models). Note to ADR 0015.
- **Module, domain (`omphys_pde.domain`, pure Python):** the coefficient and
  general forms, the unit table, `configure`, every rule of section 8.
- **Module, infrastructure (`omphys_pde.infrastructure.fenicsx`):** the UFL
  forms, through `context.value` (coefficients), `context.dirichlet`,
  `context.dx`/`ds`, `context.function_space` and `context.degree`; the only
  place UFL appears.
- **Security:** nothing in the model is executed. Every string is either a
  name checked against a list, a unit read by `Quantity` (pint's tokenizer, no
  Python `eval`), or an expression parsed by ADR 0015's parser (length and
  depth limits). The weak form (section 9) uses the same parser; real UFL text
  is never accepted.
- **MPI:** the specification is data parsed identically on every rank; forms
  are compiled the same everywhere; errors from `configure` are raised before
  meshing, on every rank.

### 6. Coupling (ADR 0018) and sub-domains (ADR 0025)

- The field of a `pde` physics is an ordinary field: other physics, tables and
  expressions may read it, and its coefficients may read theirs; each read is
  an edge of the dependence graph. A `pde` that solves a field of the right
  name and dimension may be bound to a coupling role (roles match by fields).
- **New rule (extends ADR 0018 section 2):** a role that a coupling *writes
  into* declares the dimension of the residual it adds to (heat: W/m³). A
  `pde` bound to it must have a `source_unit` of that dimension; otherwise
  `joule_heating` would add W/m³ to an equation scaled by 1/(ρc_p) in K/s. The
  dedicated modules satisfy it by construction.
- **Gradient of another physics' field** (`diff(c_b, x)` in `c_a`'s
  equation, needed for cross-diffusion and chemotaxis): ADR 0018 section 5
  excludes it from expressions; this ADR proposes lifting that restriction for
  `diff` only, in PR 7 (question 4).
- `physics.<label>.regions` works as for any physics (ADR 0025): the
  equation, field and conditions exist on the sub-mesh, the cut boundary has
  zero flux; `by_region` must stay inside those regions.

### 7. Outputs and manifest

The field is written like any other (XDMF, VTX for degree > geometry), with its
name and SI unit. The run manifest records, per `pde` physics, the form, the
field and its unit, `source_unit`, every coefficient as written and its derived
unit, the regions of each `by_region` entry, whether the problem was linear,
and which terms went to `a`, `L`, `m`, `N` and `storage`.

### 8. Validation rules (`omphys validate`, no FEM engine)

Each problem carries its `ProblemPath` and line; expression problems add the
column (ADR 0015). Rules:

1. `equation` is present for `pde` and absent for non-configurable types;
   every key is known for its `form` (the message lists the allowed keys).
2. `field` is an identifier, not a reserved name (`x, y, z, r, t, pi`, a
   function name, `test`, `diff`), and solved by no other physics of the model
   (ADR 0018 rule 4).
3. `unit` and `source_unit` parse as units.
4. Every coefficient and parameter has the dimension of the table in section 2;
   vectors have one entry per coordinate of the space; `diffusion` is a
   scalar, an n-list or an n×n list of lists.
5. Dependences: coefficients may depend on space, time, fields and `diff` of
   the physics' own field; `damping` and `mass` on space only; Dirichlet values
   on space and time; initial values on space.
6. Well-posedness: at least one spatial term (`diffusion`, `flux` or a
   conservative term) on every region of the physics; a constant
   `diffusion` must be positive (positive definite for a constant matrix,
   checked on its symmetric part); a stationary step on a physics with no
   Dirichlet condition, no condition `absorption` and no `absorption`
   coefficient is warned ("the solution is determined only up to a
   constant").
7. `by_region`: its regions are regions of the physics, each named at most once
   across entries.
8. Studies: a transient step on a physics with `mass` is refused until the
   second-order stepper exists; a field-dependent `damping` is refused with the
   `storage` suggestion.
9. Couplings: rule of section 6 on the residual dimension of written roles.

Examples:

```text
model.yaml:12: physics.drug.equation.coefficients.diffusion: diffusion (c) must have the
dimension of m^2/s (source_unit mol/(m^3*s) × m² ÷ unit mol/m^3), got 2e-10 m^2
model.yaml:16: physics.drug.equation.by_region[0].coefficients.absorption: column 11:
cannot add 1/s and mol/(m**3*s)
    1e-4[1/s] + 2e-5[mol/(m^3*s)]*(concentration/1[mol/m^3])
              ^
model.yaml:9: physics.wave.equation.coefficients.mass: a transient step needs a
second-order time scheme for mass (e_a), which Omphys does not have yet (ADR 0026);
use damping (d_a) for a first-order equation
model.yaml:7: physics.drug.equation.field: 'temperature' is already solved by physics 'heat'
```

### 9. The restricted weak form (later, PR 8)

When it comes, a `form: weak` equation has `weak:` (domain integrands) and a
condition type `weak_contribution` (boundary integrands), in the standard weak-form sign
convention (the contributions sum to zero, so a weak expression written in that
convention is copied as is; the module negates it into Omphys' residual) and
with `test(<field>)` for the test function (dimension `[u]`, so a domain
integrand has `[f]·[u]` and a boundary one `[f]·m·[u]`). The grammar gains
`grad`, `dot`, `inner` and shapes (scalar, vector) in the checker, which proves
that each additive term is linear in exactly one test function. Example (the
coefficient-form diffusion above):

```yaml
      weak:
        - {expression: "-2e-10[m^2/s]*inner(grad(concentration), grad(test(concentration)))
                        - 1e-4[1/s]*concentration*test(concentration)"}
```

Its details (shapes, linearity proof, how the time derivative is written) get
a note to this ADR before the PR, or a new ADR if they change anything above.

## Verification plan

Serial and `mpirun -n 2` for every integration test, P1, P2 and P3 (the degrees
the module will declare, ADR 0017):

1. **Strong-form MMS per coefficient** (V1), 2D and 3D: `diffusion` alone
   (scalar, diagonal, full matrix), and `diffusion` plus each of
   `absorption`, `convection`, `conservative_convection`,
   `conservative_source`, `source`, then all combined; with Dirichlet on part
   of the boundary and `flux` with `absorption` on the rest; L2 rates p+1, H1
   rates p. Axisymmetric for the combined case.
2. **Nonlinear MMS:** `diffusion = c₀(1 + u²)`, `absorption(u)`, flux
   absorption `q(u)`; general form p-Laplacian (after PR 6); same rates,
   Newton converging quadratically (iterations in the manifest).
3. **Time MMS:** `damping` with `u_m(x, t)`: backward Euler rate 1,
   Crank-Nicolson rate 2 (Δt refinement on a fine mesh); time-dependent
   Dirichlet and flux data; quasi-static case.
4. **Residual MMS** (V2) on the same cases, which must agree with test 1; the
   only automatic check of the weak form (PR 8), with the equivalence tests
   below.
5. **Equivalence with heat** (V3): the reference plate benchmark
   (`benchmarks/validation/heat_plate_reference`) and a transient case, written as
   `pde`: same DOF values to 1e-12 relative, same boundary flows; `k(T)` as a
   table in `temperature` (Newton path).
6. **Equivalence with electric:** the bar with uniform field (resistance
   through the boundary `flow`) and coaxial cylinders, axisymmetric too.
7. **Analytical:** 1D convection–diffusion boundary layer
   `u = (e^{Pe·x/L} − 1)/(e^{Pe} − 1)` for moderate Péclet; reaction–diffusion
   `u = cosh(x/ℓ)/cosh(L/ℓ)` with `ℓ = √(c/a)`; Poisson on a disc;
   `conservative_source` constant with a `flux` condition (only the boundary
   sees it).
8. **Sub-domain and coupling:** the drug model above with `drug` on `gel` only
   (ADR 0025) against the cropped mesh; two `pde` species coupled by reaction
   against the segregated solution of the same equations written as one
   manufactured system (after ADR 0018 PR 2).
9. **Validation (unit, no FEM):** every rule of section 8 with its path, line
   and column; the generated interface (condition types, units, `quasi_static`)
   for each form.
10. **User-facing automatic MMS** (`omphys verify`, PR 5): from a model file and
    a manufactured solution, the command runs V1 (or V2 for the weak form) on
    the user's own equation over three or more refinements and prints the
    rates, with `--per-term` repeating it with each coefficient alone (plus
    `diffusion`, to stay well posed). Smooth coefficients are required: a
    model with `by_region` discontinuities is refused by `verify`.

## Alternatives considered

F1 alone forever, F4, N3, N4 now, I1, I3, U1 and U3, with the reasons in
"Options". In short: the coefficient form covers most needs, has a strong form
for independent verification and gives the best unit messages, so it comes
first; the general form is the same machinery plus `diff`; the weak form is
the most powerful but the least checkable, so it comes last and never as real
UFL; systems as coupled physics reuse ADR 0018 instead of a second mechanism;
and a configurable physics keeps the equation forms out of the core.

## Consequences

- A model can solve an equation no module offers, with its own field name and
  units, checked like every other value, coupled to other physics by name and
  dimension, on a sub-domain, in stationary, first-order transient and
  quasi-static steps, linear or nonlinear.
- The core gains one domain protocol (`ConfigurablePhysics`), an `equation`
  block in the schema, an opaque `specification` on `PhysicsSetup` and the
  `diff` function in the expression grammar. Other modules see no change.
- The expression grammar grows (`diff`), and later (weak form) shapes and test
  functions; each is part of the model-file contract (RNF-10).
- ADR 0018 gains the residual-dimension rule for written roles, and possibly
  `diff` of other physics' fields (question 4).
- `omphys verify` gives users the MMS evidence that rule 6 asks of module
  authors, for their own equations.
- Stabilisation of convection-dominated problems is not offered: a cell
  Péclet number above 1 gives oscillations, as with the plain coefficient
  form of commercial suites (which offer a separate stabilised convection–diffusion interface). The
  run reports the largest cell Péclet number of a linear equation with
  `convection` and warns above 1 (PR 4); SUPG is a follow-up.

### Out of scope

- Second-order time stepping and eigenvalue studies (separate ADRs, shared with
  solid mechanics), frequency-domain (complex) studies.
- Vector and tensor fields, systems on one mixed element (N3, N4).
- Equations on boundaries, edges or points (boundary PDEs: facet
  sub-meshes, after ADR 0025's out-of-scope item).
- Constraints `R = 0`, weak constraints, periodic conditions, point sources.
- Mixed space-time derivatives in coefficients (a time derivative such as `ut` in expressions).
- Coefficients from material properties by name (they come with material
  expressions, ADR 0015 out of scope; `by_region` serves until then).

## Implementation plan (small PRs)

1. **Configurable physics in the core:** `ConfigurablePhysics`,
   `ConfiguredPhysics`, `EquationBlock`, `PhysicsSetup.specification`,
   `PhysicsDoc.equation`, catalog and loader, located errors under
   `physics.<label>.equation`; a toy configurable physics in the tests. Notes
   to ADRs 0004 and 0012.
2. **`diff` in expressions:** grammar, `Scope.derivatives`, dimension and
   dependence, UFL translation (axisymmetric mapping); unit tests and one
   UFL-only test. Note to ADR 0015.
3. **`omphys-pde` domain, coefficient form:** package and manifest, unit table,
   `configure`, generated interface, rules 1–8, `omphys validate` output; unit
   tests only.
4. **FEniCSx formulation, coefficient form:** linear and nonlinear,
   stationary, first-order transient and quasi-static; `dirichlet` and `flux`;
   boundary `flow`; Péclet warning; tests 1, 3, 4 (coefficient form), 5, 6,
   7, 8 (sub-domain part), serial and MPI; degrees (1, 2, 3); theory page and
   a tutorial (the drug release model).
5. **`omphys verify`:** automatic MMS from a model and a manufactured solution
   (test 10), with its CLI reference.
6. **General form:** `flux`, `source`, `storage`; test 2 (p-Laplacian) and
   the general-form versions of tests 1 and 3.
7. **Systems through coupling:** two species (test 8, coupling part),
   residual-dimension rule for written roles, `diff` of other physics' fields
   if question 4 is accepted. Needs ADR 0018 PR 2 (coupling framework).
8. **Restricted weak form** (section 9), after its note: grammar shapes, test
   functions, linearity check, `weak_contribution`; tests 4 and V3-style
   equivalence with the coefficient form.

## Open questions for the author

1. **Forms and order.** Coefficient form first (PRs 3–5), general form next
   (PR 6), restricted weak form last (PR 8)? *Recommendation:* yes; the
   coefficient form covers RF-17 as written, and each later form needs more
   machinery and has weaker automatic verification.
2. **Coefficient names.** Descriptive keys (`diffusion`, `absorption`) or
   the usual symbols (`c`, `a`, `e_a`, `d_a`)? *Recommendation:* descriptive
   keys, as ADR 0015 chose full field names; the symbol appears in the
   reference page and in every error message, so a user of commercial suites finds it.
3. **Units.** Require both `unit` and `source_unit` (U2), infer the second
   (U3), or default to dimensionless (U1)? *Recommendation:* require both,
   with `1` allowed; it is ADR 0005's rule and gives the precise messages of
   section 8.
4. **Systems.** Several single-field `pde` physics coupled through ADR 0018
   (N2), or one physics with several fields on a mixed element (N3)? And lift
   ADR 0018's "no gradients of other fields" for `diff` (cross-diffusion,
   chemotaxis)? *Recommendation:* N2, and lift the restriction for `diff`
   only, in PR 7; N3 only if a case needs off-diagonal time terms.
5. **Weak-form convention.** The standard weak-form sign (contributions sum to zero) and
   `test(u)`, or Omphys' residual sign and a named test function?
   *Recommendation:* the standard weak-form convention and `test(u)`, with UFL's names for
   operators (`grad`, `inner`, `dot`), so expressions copy over from commercial suites
   and read naturally to FEniCS users.
6. **Field-dependent time coefficient.** Refuse `damping(u)` and offer
   `storage: S(u)` in general form (conservative, ADR 0024), or also accept the
   non-conservative `d_a(u) ∂u/∂t` through Newton? *Recommendation:* refuse
   and point to `storage`; add `d_a(u)` only if a real case needs the
   non-conservative form.
7. **Second-order time and eigenvalues.** In this ADR, or separate ADRs shared
   with solid mechanics (dynamics and modes)? *Recommendation:* separate
   ADRs; until then `mass` is refused in transient steps and ignored in
   stationary ones.
8. **User-facing MMS.** An `omphys verify` command fed by a `verification:`
   block (ignored by `omphys run`), or MMS only in the module's own tests?
   *Recommendation:* the command and the block; a user-written equation has no
   module author to verify it, and the strong-form MMS costs little once PR 4
   exists.
9. **Coefficients per region.** `by_region` overrides inside the equation, or
   coefficients that name material properties assigned by `materials:`?
   *Recommendation:* `by_region` now; material-property references when
   material expressions arrive (ADR 0015 out of scope), since they need
   property definitions with units for arbitrary names.
10. **Type name.** One physics type `pde` with a `form:` key, or one type per
    form (`coefficient_form_pde`, `general_form_pde`)? *Recommendation:* one
    type `pde`; the form changes the keys of `equation`, not the physics.
11. **Schedule.** PRs 1–2 touch only the core and are useful by themselves
    (`diff` serves heat's h(|∇T|)-type expressions too); PRs 3–6 need nothing
    else; PR 7 needs ADR 0018 PR 2. *Recommendation:* start at phase 3, after
    the current ORDER (`INTERNAL_FACES_DS`, `FREECAD_FEM_SOLVER`); PRs 1–2 may
    go earlier if a terminal is free.

## Answers to the questions left open

Jânio (2026-12-09) accepted every recommendation above, as written:

1. **Forms and order:** coefficient form first (PRs 3–5), then the general form
   (PR 6), then the restricted weak form (PR 8).
2. **Coefficient names:** descriptive keys (`diffusion`, `absorption`, ...),
   with the usual symbol (`c`, `a`, `e_a`, `d_a`, ...) in the reference page and
   in every error message.
3. **Units:** `unit` and `source_unit` are both required; `1` is accepted for a
   dimensionless field or equation.
4. **Systems:** several single-field `pde` physics coupled through ADR 0018
   (N2); ADR 0018's "no gradients of other fields" is lifted for `diff` only,
   in PR 7. A mixed element (N3) only if a case needs off-diagonal time terms.
5. **Weak-form convention:** the standard weak-form sign (contributions sum to zero) and
   `test(u)`, with UFL's names for operators (`grad`, `inner`, `dot`).
6. **Field-dependent time coefficient:** `damping(u)` is refused, with a
   message pointing to `storage: S(u)` in the general form.
7. **Second-order time and eigenvalues:** in their own ADRs, shared with solid
   mechanics (dynamics and natural modes); until then `mass` is refused in
   transient steps and ignored in stationary ones.
8. **User-facing MMS:** an `omphys verify` command fed by a `verification:`
   block, which `omphys run` ignores.
9. **Coefficients per region:** `by_region` now; coefficients naming material
   properties later, with material expressions.
10. **Type name:** one physics type `pde` with a `form:` key.
11. **Schedule:** phase 3, after the current ORDEM of `CLAUDE.md`; PRs 1–2 may
    go earlier if a terminal is free.

## Note (2026-12-09): first PR done (implementation plan items 1, 3 and 4 in one)

The configurable physics in the core (item 1), the module's domain (item 3) and
its FEniCSx formulation (item 4) landed together in the first PR of the module,
for the coefficient form. Choices made under the author's pre-approval:

- `ConfigurablePhysics` is a frozen dataclass (`name`, `configure`,
  `description`) rather than a `Protocol`, so the entry-point loader checks it
  with `isinstance` like `PhysicsInterface`. `ConfiguredPhysics` also carries the
  regions the block names (`by_region`), stored on the setup as
  `PhysicsSetup.equation_regions`, so the model checks they exist and lie in the
  physics' regions, located at their key.
- `EquationBlock` holds texts and numbers as written; `{expression}` and
  `{table}` are parsed by the core (with their columns), so the module reads
  quantities with `Quantity.parse`. Constants are checked by `configure`;
  expressions by a rule of the generated interface, because they may read the
  fields of other physics, which only the setup knows.
- The `flux` condition is one type of kind `ROBIN` whether or not `absorption` is
  given (a kind is per type); it needs `flux`, `absorption` or both.
- `mass` (e_a) is accepted by `omphys validate` with a note; the formulation
  refuses it when a transient step asks for the mass form (the rule cannot see
  the studies). Studies-aware validation is left for item 5 or later.
- The "only up to a constant" warning is given when the equation is
  quasi-static (no `damping`) and has no Dirichlet condition, no boundary
  `absorption` and no `absorption` coefficient.
- Terms whose coefficient reads the physics' own field (or, in `a`, time) go to
  `nonlinear`; coefficients reading only other physics' fields stay in `a`/`L`
  (as heat does with `k(V)`).
- Degrees 1, 2 and 3 are offered (P3 verified in plane 2D).
- Not in this PR: `diff` in expressions (item 2), `omphys verify` (item 5), the
  Péclet warning, the manifest's record of the split (section 7), electric
  equivalence and the sub-domain test of the verification plan.

## Note (2026-12-09): items 2 and 5 and the Péclet note

Done under the author's pre-approval, in one PR:

- **`diff` (item 2).** `diff(<field>, <coordinate>)` is parsed (no `eval`) into
  a `Derivative` node with two bare names; the parser refuses other arguments,
  `t` and anything not a coordinate. `Scope.derivatives` lists the fields whose
  derivatives a scope allows; empty by default, so every other parameter of
  every physics refuses `diff` with a message naming where it is available. The
  `pde` coefficient rule allows the physics' own field only (not boundary
  conditions, not other physics' fields: PR 7). The dimension is [u]/m and the
  dependence is `FIELD` (not `SPACE`), so the term goes to Newton's method. The
  UFL translator gives `ufl.grad(u)[i]`, `i` the coordinate's position in the
  space (`r`, `z` are mesh x, y). MMS with `c = 1 + 0.5 u_x² + 0.1 u_y²`: P1 1.93,
  P2 3.07.
- **`omphys verify` (item 5).** A `verification:` block (`solution`, optional
  `physics`, `field`, `levels` 3–6) is checked by `omphys validate`
  (`ValidationReport.verification`) and ignored by `omphys run`. The core use
  case `verify_model` meshes the model `levels` times with `mesh.max_size`
  halved and calls the port `ManufacturedSolver`; its FEniCSx adapter asks the
  physics' formulation for `manufactured(context, setup, exact, v)`, the
  residual at the manufactured solution written from the strong operator, and
  solves `F(u; v) = M(v)` with Newton's method, the Dirichlet boundaries taking
  the solution. Rates are least-squares slopes in `N^(-1/d)`; the command passes
  when both reach `p + 1 − 0.25` and `p − 0.25`. Any physics may offer
  `manufactured`; today only `pde` does (others answer that they cannot be
  verified this way). `by_region` is refused. Measured: 2.15/1.08 (P1),
  3.26/2.13 (P2) and 3.12/2.09 (axisymmetric P2); an altered weak form gives
  −0.19. Not done: `--per-term` (done in the next note).
- **Péclet.** `FenicsxContext.notes` lets a formulation add run notes; the
  `pde` formulation notes the largest cell Péclet number `|α + β| h / (2 c_v)`
  (c_v the diffusion along the flow) above 1, for coefficients that do not
  depend on the field. Coupled (segregated) solves do not collect the notes yet
  (done in the next note).

## Note (2026-12-09): manifest, per-term verification, studies-aware rules

Done under the author's pre-approval, in one PR:

- **Manifest (section 7).** A specification may offer `record(setup)` (domain
  protocol `RecordedSpecification`); `run_model` writes it under
  `physics.<label>.equation`. The coefficient form records `form`, `field`,
  `unit`, `source_unit`, each coefficient as written with its symbol, SI unit
  and `term` (`a`, `L`, `m`, `N`, or `none` for `mass`), the same per
  `by_region` entry (with its regions) and for the `flux` condition terms, and
  `linear`. The split is decided by one domain function, `destination`, which
  the formulation now uses too, so the record and the forms cannot disagree.
  `storage` comes with the general form.
- **Studies-aware rules (rule 8).** `PhysicsInterface.step_rules`: functions
  `(setup, step)` the model calls with every study step that solves the
  physics, their findings located like the other rules with the study and step
  in the message. The `pde` rule refuses `mass` in a transient step at the
  `mass` key (the formulation's refusal stays as a guard); stationary steps keep
  the note.
- **Rules of the whole model (2026-12-27).** `PhysicsInterface.model_rules`: functions
  `(model, setup, step)`, for what depends on the other physics of the step or on the
  materials. They run once nothing else is wrong in the model, so they may follow its
  references; their paths start at the root of the file, and a finding repeated in several
  steps is reported once. Couplings have the same (ADR 0018, note of 2026-12-27). Used by `omphys-electric` (ADR 0049), `omphys-heat` and
  `omphys-bio` (ADR 0020); the solver raises the findings of the same rules.
- **`omphys verify --per-term` (test 10).** A specification may offer
  `separated()` (protocol `SeparableSpecification`): `(name, specification)`
  pairs. The coefficient form gives `diffusion` alone, then `diffusion` with each
  other coefficient (`mass` and `damping` left out); none without `diffusion` or
  with `by_region`. `verify_model(per_term=True)` runs the whole equation, then
  each variant on the same meshes; `VerificationReport.terms` holds them and
  `ok` needs every one. The boundary conditions stay in every run.
- **Reads of other fields.** A coefficient reading another physics' field was
  not seen by the solve plan (the model looked only at conditions, sources and
  initial values), so the physics could be solved before the field existed. A
  specification may offer `equation_values()` (protocol `ValuedSpecification`):
  the model adds those reads to its field needs (ADR 0018), so the order and
  the coupled groups take them into account and `omphys validate` lists them.
- **Péclet in coupled groups.** `ClusterResult.notes` gathers the members'
  context notes; the backend adds them to the run's notes.
- **Verification plan:** test 6 (electric: the σ problem with electrode,
  ground, fed face and current source, plane P1/P2 and axisymmetric P2) and the
  sub-domain part of test 8 (three layers against the cropped model) are in
  `test_pde_equivalence.py` and `test_pde_subdomain.py`.

## Note (2026-12-09): per-term verification of the conditions, reads checked against regions

Done under the author's pre-approval, in one PR:

- **`--per-term` isolates the natural conditions.** The term runs used to keep
  every boundary condition, so a wrong `flux` term failed every run instead of
  being named. Now the term runs keep only the Dirichlet conditions and hold
  the boundaries of the natural ones at the manufactured solution
  (`ManufacturedSolution.fixed`, not written in the model file); then each
  natural condition gets a run of its own with the first variant of
  `separated()` (the base term, `diffusion` alone), the Dirichlet conditions
  and the other natural boundaries held (`VerificationReport.conditions`,
  printed as `condition flux on fed (boundary_conditions[1])`). Measured: the
  example 3.26/2.13 (P2) in every run; a weak form counting `g` twice fails
  the whole equation and the condition's run (L2 rate −0.06, P1) while every
  term passes (2.13–2.14).
- **Reads of other fields against regions.** A coefficient reading another
  physics' field was ordered in the solve plan but not checked against the
  regions where that field is solved. The model now checks the values of a
  `ValuedSpecification` like those of conditions and sources (ADR 0025, rule
  3), in the regions a new protocol, `PlacedSpecification.value_regions`, says
  each value acts in: the coefficient form answers the entry's regions for a
  `by_region` value and the physics' regions, less those whose entry replaces
  the coefficient, for an equation value. The error is located at the
  coefficient's key.
- Still open: `storage` in the record waits for the general form (PR 6), as
  does `diff` of other physics' fields (PR 7).

## Note (2026-12-10): the general form (implementation plan item 6)

Done under the author's pre-approval, in one PR:

- **Where the keys go.** The example of section 1 writes `flux` and `source`
  directly under `equation`; the general form instead takes them, with
  `mass`, `damping` and `storage`, under `coefficients:` (and in `by_region`
  entries), as the coefficient form does. Section 1's "coefficient names"
  list them that way, and one place for them keeps `by_region`, the record
  and the messages the same for both forms. The p-Laplacian of section 1
  becomes `coefficients: {flux: [...], source: 1 1/m^2}`.
- **Terms.** `flux` (Γ, [f]·m, a vector) and `source` (F, [f]) go to `L` when
  they do not read the field and to `N` otherwise; a `flux` that does not read
  the field is refused (it leaves the field without a spatial operator), which
  is rule 6's "spatial term" for this form. `omphys verify` builds the strong
  operator `∇·Γ(u_m) − F(u_m)`; `--per-term` gives the whole equation only.
- **Storage (section 4, question 6).** `storage` (S, [f]·s) may read space and
  the physics' own field only: not time, not `diff`, not other physics'
  fields, because ADR 0024's protocol differences `S(u^{n+1}) − S(u^n)` by
  replacing the own field alone; a storage that reads no field is warned (its
  derivative is zero). The formulation's `storage` returns
  `∫ (d_a u + S(u)) v dx` (so `damping` beside `storage` is folded in, and
  `mass` keeps its refusal); without `storage` it returns `None` and `damping`
  gives the mass form. The record gives `term: storage` to `storage` and to
  a `damping` folded into it (section 7); the backend lists the physics in
  `engine.nonlinear_storage`.
- **Verification** (`test_pde_general_form.py`, serial and `mpirun -n 2`):
  regularised p-Laplacian (p = 3) with F = 1 − u³, L2 rates 1.97 (P1) and
  3.07 (P2); S = (2 + x)u with a field-dependent flux, manufactured solution
  linear in time: 2.00 (P1), 3.08 (P2); nonlinear S = (2 + x)u + 0.1u² with a
  conservative convection in Γ: backward Euler 0.98, Crank–Nicolson 2.02;
  `c u_t = D u_xx` as `storage: c*u` through `omphys run`: τ = cL²/(Dπ²)
  measured 1.013253 s (1.013212 s exact, c = 1) and 4.052858 s (4.052847 s,
  c = 4), with the storage recorded in the manifest.
- Still open: `diff` of other physics' fields and systems through coupling
  (PR 7), the restricted weak form (PR 8).

## Note (2026-12-11): systems through coupling (implementation plan item 7)

Done under the author's pre-approval, in one PR:

- **`diff` of other physics' fields (answer 4).** The coefficients of a `pde`
  (both forms, `by_region` too) list every field of the model in
  `Scope.derivatives`, so `diff(w, x)` of another physics' field is checked
  like the own field's (dimension [w]/m, a `FIELD` dependence) and translated
  to `ufl.grad(w)[i]` of that physics' function. Not offered, by choice: in
  the `flux` condition's parameters (as for the own field), in `storage` (ADR
  0024's scheme differences `S(u)` alone), in Dirichlet and initial values,
  and in the parameters of other modules (ADR 0018, section 5 still holds
  there). A coefficient reading only other fields, gradients included, keeps
  its term in `a` or `L` (it is linear in the own field), and its read is a
  need of the solve plan (`u reads w from w (equation: convection)`), so
  physics that read each other are one coupled group, solved `segregated` or
  `monolithic` with no change to the backend's loops.
- **A bug this exposed in the coupled path.** A cluster builds its forms on
  placeholders that `ufl.replace` later swaps for the members' functions;
  they were DG0, and UFL folds the gradient of a cell-wise constant to zero
  when the form is written, so a `diff` of another member's field vanished
  silently. They are now continuous P1 (note to ADR 0018).
- **Péclet note.** It is not measured for a `convection`,
  `conservative_convection` or `diffusion` that reads any field (other fields
  are not solved yet when a cluster builds its forms).
- **Residual-dimension rule (section 6, rule 9).** `PhysicsInterface` gains
  `residual_unit` (`None` by default: the dedicated modules satisfy their
  roles by construction); the generated interface of a `pde` sets it to its
  `source_unit`. A coupling role written into checks it against its own
  `residual_unit`: a `pde` temperature in `source_unit: K/s` bound to
  `joule_heating`'s `heat` role (W/m³) is refused at
  `couplings.<label>.physics.heat`, naming both units.
- **Verification** (`test_pde_system.py`, serial and `mpirun -n 2`, same
  numbers): two equations reading each other's field and gradient,
  `-∇·((1 + w²)∇u) + ∇w·∇u + u = f_u` and `∇·(−∇w + ½∇u) + (1 + u²)w = f_w`,
  manufactured `u = sin πX sin πY`, `w = X e^Y` with the sources written by
  hand from the strong form; the error is the RMS of the pointwise errors on a
  20 × 20 grid of points off the nodes (the meshes are unstructured and not
  nested, so the largest pointwise error was too noisy for a rate): P1
  1.98 (u) / 2.01 (w), P2 3.02 / 3.28, the same with both strategies to
  1e-12, 18 sweeps against 6 Newton iterations. Analytic: a concentration
  drifting along the gradient of a `heat_transfer` temperature (Soret,
  `conservative_convection: D_T diff(temperature, x)`, zero flux):
  `c = c₀ exp(−(D_T/D)(T − T₀))` to 4e-10 relative (P2). Joule heating written
  into a `pde` heat equation (`source_unit: W/m^3`): the parabola
  `σE²x(L − x)/(2k)` to 7e-12 of its peak (P2). Validation: the reads and the
  group, `diff` of a field no physics solves (two located messages: the
  unsolved read and `diff of 'c': no such field here`), `diff` of another
  field with the wrong unit, `diff` in a condition and in `storage`, and the
  residual-dimension rule.
- Still open: the restricted weak form (PR 8). A system on one mixed element
  (N3) stays out until a case needs off-diagonal time terms.

## Note (2026-12-11): the restricted weak form (implementation plan item 8)

Done under the author's pre-approval, in one PR. Section 9 left the details
to this note; the choices:

- **Keys.** `form: weak` takes `weak:` (a list of `{expression: ...}`, the
  domain contributions; one alone may be written without the list) and
  `coefficients:` with only the time terms (`mass`, `damping`, `storage`, as in
  the general form). `by_region` is refused in the weak form (a region cannot
  be named inside an expression; it can follow when a case needs it). Each
  form now lists its own keys, and a key of another form is refused at the key.
- **Convention** (question 5): the standard weak-form sign, the contributions sum to zero;
  the residual is their negative. `test(u)` has the dimension of `u`, so a
  domain contribution has `[f]·[u]` and a boundary one `[f]·m·[u]`.
- **Grammar and checker** (core, note to ADR 0015): `test`, `grad`, `dot`,
  `inner`, refused outside a weak scope. Shapes are scalar or vector (no
  vector literals, no components, no tensors: a convection is written with
  `diff`, as `(b1*diff(u, x) + b2*diff(u, y))*test(u)`). The linearity proof
  is a degree count: `test` has degree 1, `*`, `dot` and `inner` add degrees
  (at most 1), both sides of `+`/`-` must have the same degree, and the test
  function may not appear in a denominator, a power, a function or `if`; the
  whole expression is a scalar of degree 1. So the four refusals asked for are
  located at a column: an unknown symbol (parser/checker), a wrong dimension
  (the whole expression), a missing test function (the operator of the sum, or
  the whole expression when there is none), a nonlinear one (the operator of
  the product).
- **Boundary contributions.** A condition type `weak_contribution` (kind
  ROBIN, outer boundaries) with one parameter, `contribution`. Its expression
  needs test functions in a core check of condition parameters, so
  `ParameterSpec` gains `tests` and `derivatives` (fields whose test function
  and derivatives an expression of that parameter may use) and
  `PhysicsSetup.value_scope` gives the model's checks of varying values the
  extended scope. The weak form keeps `dirichlet` and `flux`.
- **Time** ("how the time derivative is written"): not in the expression; the
  general form's `damping` and `storage` are the time terms (the mass form and
  ADR 0024's storage protocol, unchanged). A time derivative such as `ut` would need a
  linearity analysis in the time derivative and a mass form extracted from the
  expression; nothing needs it yet.
- **Split.** No linearity analysis in the trial function: a contribution
  that reads the field goes to `N` (Newton's method; a linear form converges
  in one iteration), one that does not to `L`. The record gives `term` per
  contribution (`weak`, `weak_conditions`), and `linear`.
- **Well-posedness.** At least one contribution must read the field (else
  "no operator"); the "up to a constant" warning counts a contribution or a
  `weak_contribution` that reads the field itself (not only through `grad` or
  `diff`) as holding it.
- **Verification.** `omphys verify` on a weak form runs the residual MMS (V2):
  the manufactured right-hand side is the weak form's residual at `u_m`.
  Integration tests (`test_pde_weak_form.py`, serial and `mpirun -n 2`):
  strong-form MMS of the nonlinear `-(1 + u²)∇u·∇v - (u³ + u_x)v` with a
  boundary `(g - q u)v`, source and boundary data built in UFL from the strong
  operator: L2 rates 2.00 (P1), 3.08 (P2); `omphys verify` 2.17/1.08 (P1),
  3.26/2.13 (P2); equivalence (V3) through `omphys run`: heat with a
  convection term in coefficient form against weak form, stationary P1/P2 and
  Crank–Nicolson P2, probes to 1.6e-14 relative, flows to 5e-12; a nonlinear
  general form against its weak form, 3e-16; axisymmetric P2 (the weak form
  written without a factor r, the measures carry 2πr), 3e-15.
- Still open: `by_region` and vector literals in the weak form, a time derivative such as `ut`.

## Implementation notes (`mass` in transient steps, 2026-12-27)

- `mass` (e_a) is solved in transient steps, by the generalized-α of ADR 0028 (its note of the
  same date has the design and the measurements), with `damping`, `absorption`, convection,
  Newton's terms, the general and the weak form, and an initial rate (`<field>_rate`). This
  replaces the refusal of the first version. `damping` next to `mass` has the `term` `c`
  in the manifest (it was `none`).
- Still refused: `storage` next to `mass`; damped modes (ADR 0051); a region without `mass`;
  terms that read the own field, in a coupled group; co-simulation.

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
