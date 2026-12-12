# ADR 0034: Physics options (a choice among named alternatives, per setup) and hyperelasticity in the total Lagrangian form

- **Status:** Accepted (pre-approval, Jânio, 2026-12-09: "até chegar a primeira versão,
  fica TUDO pré-aprovado!")
- **Date:** 2026-12-09

## Context

Ticket `SOLID_MECHANICS_MODULE` asks for large-deformation hyperelasticity in
`omphys-solid`: a material model chosen in the model file (`material_model:
linear_elastic | neo_hookean | ...`), Newton's method with an exact Jacobian and
load increments. Two things were missing:

1. **Where the choice goes.** A constitutive model is neither a quantity (a
   material property or a parameter, ADR 0005), nor a numerical setting (a
   `discretization` section, ADR 0027 §1.1), nor an equation block (a
   configurable physics, ADR 0026). ADR 0027 §2 proposes physics-level
   *parameters* (quantities, expressions), not choices. The core has one
   physics-level choice already, `dynamics: quasi_static | dynamic` (ADR 0028),
   but as a dedicated field: one field per physics would make the core know
   concrete physics (rule 2 of `CLAUDE.md`).
2. **How the nonlinear solid is solved.** The backend already solves
   `a(u, v) - L(v) + N(u; v) = 0` with Newton's method (PETSc SNES, backtracking
   line search, pseudo-transient continuation as a fallback; Jacobian by UFL),
   and a quasi-static physics in a transient step is solved as a stationary
   problem at each instant, from the previous instant.

## Decision

### 1. Physics options (core, generic)

`PhysicsOption(name, choices, default, description)` in
`omphys.domain.physics`; a `PhysicsInterface` lists the options it offers
(`options`, unique names), a `PhysicsSetup` holds the choices made
(`options: ((name, choice), ...)`, each a known option and one of its choices,
at most once) and `PhysicsSetup.option(name)` returns the choice or the
default. The model file has an optional block per physics:

```yaml
physics:
  solid:
    type: solid_mechanics
    options: {material_model: neo_hookean}
```

The conversion checks each key and choice and reports a problem at
`physics.<label>.options.<key>`. The core never looks at what a choice means.

### 2. Hyperelasticity (module `omphys-solid`)

- `solid_mechanics` offers `material_model`: `linear_elastic` (default,
  unchanged), `saint_venant_kirchhoff` and `neo_hookean` (compressible,
  ψ = μ/2 (I₁ − 3) − μ ln J + λ/2 (ln J)²), both from the material's `E` and
  `ν`, so both reduce to linear elasticity for small strains.
  `solid_mechanics_plane_stress` offers no option (see below).
- **Total Lagrangian form** on the reference mesh with the 3x3 deformation
  gradient (`F_zz = 1` in plane strain, `F_θθ = 1 + u_r/r` when axisymmetric).
  The whole residual `∫ P(F) : ∇v dX` goes into `NonlinearTerms` (the bilinear
  form is zero), so the backend's Newton's method runs with the exact Jacobian
  UFL derives, and the reactions come from the residual as before.
- **Loads:** `traction`, `body_force` and `gravity` are dead loads per unit of
  reference area/volume (nominal); `pressure` follows the deformed surface
  (`p J F⁻ᵀ N`), as the usual boundary load with geometric nonlinearity in commercial multiphysics suites.
- **Load increments:** reuse, not a new mechanism. A transient step solves the
  quasi-static solid at each instant from the previous one, so loads that grow
  with `t` are load increments; a sequence of stationary steps also continues
  from the previous step. The backend's pseudo-transient continuation remains
  the fallback of each solve.
- **Outputs:** `von_mises_stress` of the Cauchy stress σ = J⁻¹ P Fᵀ and its
  components `cauchy_stress_<ij>` (deformed configuration, at the material
  points, written on the reference mesh: warp by the displacement to see
  them in place).
- **Refused, with a message:** a hyperelastic model in plane stress (no
  option), an eigenstrain (thermal expansion: needs F = F_e F_θ), inertia and
  natural modes (the backend refuses nonlinear terms there).

## Alternatives considered

- **A dedicated core field `material_model`** (as `dynamics`). Rejected: the
  core would know a concept of one physics.
- **A `discretization` section** (ADR 0027 §1.1). Rejected: a constitutive law is
  not a numerical setting, and sections are free-form blocks without a schema.
- **Separate physics types** (`solid_mechanics_neo_hookean`). Rejected: one
  physics per model × space × hypothesis multiplies interfaces, and couplings
  bind physics by type.
- **Choice per material** (per-domain material models, as in commercial multiphysics suites). Deferred: a
  material property is a quantity today; per-region models can come with ADR 0027
  §2 (a region override of physics-level values).
- **Residual as linear stiffness plus a correction.** Rejected: the cancellation
  adds round-off and nothing else uses `a` for a nonlinear physics.

## Consequences

- Any physics can now offer choices without touching the core (e.g. a species
  kinetics law, a radiation model). `omphys validate` checks them.
- **Incompressible materials** (ν → 0.5, rubber) need a mixed form, out of
  scope here: a pressure field `p` (P1 with P2 displacement, Taylor-Hood, or
  P1/P1 stabilised), the energy split `ψ = ψ_iso(F̄) + p (J − 1)` (or a
  penalised `U(J)` with a perturbed Lagrangian), a two-field function space and
  block or monolithic mixed elements in the formulation (the backend already
  solves one function; a mixed element would be one function), an inf-sup
  stable pair verified by MMS for both fields, and the pressure output.
- **Plane stress hyperelasticity** needs the out-of-plane stretch as a local
  unknown (σ₃₃ = 0 at each point; closed form only for incompressible
  neo-Hookean).
- **Nonlinear dynamics** needs Newton on the generalized-α update (ADR 0028). Done
  2026-12-11 (ADR 0028, note of that date), with an energy-conserving step for ρ∞ = 1.

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
