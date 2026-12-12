# ADR 0048: Anisotropic material properties: second-order tensors given in full or by principal values and local axes

- **Status:** Accepted (pre-approved, 2026-12-09); implemented 2026-12-12 (domain, schema,
  checks, manifest, heat, bioheat, electric, electrostatics, Joule, species)
- **Date:** 2026-12-11
- **Ticket:** `ANISOTROPIC_PROPERTIES` (RF-08, mandatory: "constant, tabulated, anisotropic or
  dependent on variables")

## Context

A material property is a scalar: a constant, a table of one variable (ADR 0013, 0024) or,
with ADR 0045 (PR #243), an expression. `core/src/omphys/domain/materials/property.py`
still says "anisotropy comes in phase 2 (RF-08)", and no code handles it. Many real
materials conduct differently along different directions:

- thermal conductivity of fibre composites, laminates, wood, graphite, layered electronics
  (a printed circuit board is about 0.3 W/(m·K) through the thickness and 20–40 W/(m·K) in
  plane, an effective property of the copper layers);
- electrical conductivity of muscle and myocardium (along and across the fibres, ratios
  of 2 to 10), of anisotropic crystals, of carbon-fibre plies;
- relative permittivity of crystals and liquid crystals (ADR 0044, ADR 0049);
- diffusivity in fibrous tissue, in white matter (diffusion tensor imaging), in rolled
  or layered membranes;
- permeability of porous media (Darcy), when a porous-flow module exists.

All of these are **symmetric second-order tensors** entering a flux law of the same
shape, `q = −K ∇u`, so the change in the weak form is the same everywhere:
`∫ k ∇u·∇v dx` becomes `∫ (K ∇u)·∇v dx`. Elastic stiffness (a fourth-order tensor) is a
different problem and is out of scope here.

Forces: rule 2 (the core knows no physics: which property may be a tensor is declared by
the physics, the core only offers the mechanism); rule 1 (the domain checks the tensor in
pure Python; UFL only in the infrastructure); rule 5 (units, with pint, at the boundary of
the domain); the orientation of a material is often a property of *where* it sits (two
plies of the same library material at 0° and 45°), not of the material; axisymmetric
models have components in (r, z, θ); the existing table and expression paths (Newton when
the property reads the own field, ADR 0024 and 0045) must keep working per component;
derived fields and couplings that read the property (heat flux, current density, Joule
heating) must use the tensor too; verification (rule 6).

## Decision

### 1. Which properties may be tensors: the physics says so

`ParameterSpec` gains a generic flag, `tensor: bool = False`. A property whose
specification has `tensor=True` accepts a scalar (isotropic, the current form, unchanged)
or a tensor; any other property refuses a tensor at validation, naming the material, the
property and the physics. The first opt-ins:

| Physics (module) | Property | Unit |
| --- | --- | --- |
| `heat_transfer` (heat), `bioheat` (bio) | `thermal_conductivity` | W/(m·K) |
| `electric_currents` (electric) | `electrical_conductivity` | S/m |
| `electric_currents` EQS (ADR 0044), `electrostatics` (ADR 0049) | `relative_permittivity` | 1 |
| `species_transport` (species) | `diffusivity` | m²/s |

`pde` coefficients (ADR 0026) already accept a matrix diffusion coefficient written by
the user and are not changed. Permeability gets the flag when a porous-flow physics is
written. The solid's elasticity tensor is not covered (fourth order; its own ADR).

### 2. Model file: three forms

Under a property, exactly one of `value`, `table`, `expression` (scalar, unchanged),
`tensor` or `principal`:

```yaml
materials:
  crystal:                       # full tensor, in the model's axes
    regions: sample
    properties:
      thermal_conductivity:
        tensor:
          - ["12 W/(m*K)", "3 W/(m*K)", "0 W/(m*K)"]
          - ["3 W/(m*K)", "8 W/(m*K)", "0 W/(m*K)"]
          - ["0 W/(m*K)", "0 W/(m*K)", "5 W/(m*K)"]
        reference: ref_key

  ply_45:                        # principal values in local axes + orientation
    library: polymers/cfrp_ud     # gives principal: [k_fibre, k_transverse, k_transverse]
    regions: ply_2
    orientation: {angle: 45 deg} # 2D: rotation of axis 1 from x, counter-clockwise

  muscle:
    regions: muscle
    orientation:                 # 3D: local axes, may vary in space
      axes: {e1: ["cos(phi(z))", "sin(phi(z))", 0], e2: [0, 0, 1]}
    properties:
      electrical_conductivity:
        principal:
          - {table: {temperature: ["300 K", "320 K"], value: ["0.50 S/m", "0.55 S/m"]}}
          - "0.08 S/m"
          - "0.08 S/m"
```

- **`tensor`**: a square matrix of quantities in the model's coordinates, `d × d` with
  `d` the dimension of the gradient (2 in plane 2D, 3 in 3D; axisymmetric in point 5).
  Entries are constants in v1 (open question 1).
- **`principal`**: `d` principal values in the local axes 1, 2(, 3), each a scalar
  property in any of its forms (quantity text, `{value: ...}`, `{table: ...}`,
  `{expression: ...}`, ADR 0045), so `k₁(T)` and `σ₁(|∇V|)` work.
- **`orientation`** (of the material entry, applying to all its `principal` properties;
  a property may carry its own `orientation` that overrides it):
  - 2D and axisymmetric: `{angle: <angle>}`, axis 1 rotated from the first coordinate
    (x or r) towards the second, counter-clockwise; any pint angle unit (`deg`, `rad`).
  - 3D: `{axes: {e1: [..], e2: [..]}}`, direction vectors in the model's coordinates
    (dimensionless, normalised by the code); `e3 = e1 × e2`. Or
    `{angles: [α, β, γ]}`, intrinsic rotations about z, then the new y, then the new x
    (Z-Y′-X″, "yaw, pitch, roll"); the convention is written in the schema and the
    documentation, the axes form is the one recommended.
  - Components of `axes` and the angles may be expressions **of the coordinates and
    parameters only** (a fibre direction field, a cylindrical winding); a field, a
    variable or `t` is refused (the orientation is assembled once, the `material_field`
    rule of ADR 0045, decision 4).
  - Without `orientation`, the local axes are the model's axes (an orthotropic material
    aligned with x, y, z).
- **Library files** may give `principal` (in the material's own axes, with the reference)
  but not `orientation` nor `tensor` in global axes: where the material sits is the
  model's business. Two plies of one library material are two `materials:` entries with
  different `orientation`.
- **Units:** every component has the dimension of the scalar property (checked as for a
  scalar, ADR 0005); stored and handed to the backend in SI.

### 3. Domain

A new value object in `omphys.domain.materials`, beside the scalar models:

- `TensorModel(components)`: a symmetric `d × d` matrix of `ConstantModel`s.
- `PrincipalModel(values, orientation)`: a tuple of scalar property models (constant,
  tabulated or expression) and an `Orientation` (`Angle2D(angle)`, `Axes3D(e1, e2)`,
  `EulerZYX(alpha, beta, gamma)` or `Identity`), whose components are numbers or
  expressions of space.

`Property` keeps one model; `Property.is_tensor` tells the two apart. `si_unit` is that of
the components.

### 4. Checks (`omphys validate`, pure Python)

- **Shape:** `d × d` for `tensor`, `d` values for `principal`, matching the model's space;
  a tensor in a 1D model is refused ("in 1D the property is a scalar").
- **Symmetry** (`tensor`): `|K_ij − K_ji| ≤ 1e-12 · max|K|`, else refused naming the
  entry. A non-symmetric conductivity (Hall effect, thermal rotation) is not supported.
- **Positive definiteness:** for `tensor`, Sylvester's criterion on the leading minors
  (closed forms for 2 × 2 and 3 × 3, no numpy in the domain), so the eigenvalues
  respect the scalar specification's bounds: `> 0` when the minimum is exclusive,
  `≥ 0` when inclusive (a direction of zero conductivity, a perfect insulating
  laminate, is allowed only where the scalar allows 0). For `principal`, each value is
  checked as a scalar: constants and tables against the bounds, expressions not
  (ADR 0015, answer 5), as for scalars.
- **Orientation:** constant `e1`, `e2` non-zero and orthogonal within 1e-8 rad (a
  non-orthogonal pair is an input error, not silently corrected); expressions are
  normalised in UFL and a run note says that orthogonality is the user's
  responsibility.
- The manifest records each tensor property per region as given (principal values and
  orientation, or the matrix) and, for constant tensors, the global matrix in SI.

### 5. Axisymmetric models

Components are in (r, z, θ), the field does not depend on θ and `∇u = (∂u/∂r, ∂u/∂z, 0)`.

- `tensor` is 2 × 2 in (r, z), or 3 × 3 in (r, z, θ) with `K_rθ = K_zθ = 0`; then
  `K_θθ` does not enter the solution (it multiplies `∂u/∂θ = 0`) and is recorded only.
  A non-zero `K_rθ` or `K_zθ` (helical anisotropy: a wound fibre) gives a θ-flux that
  does not change `u` but appears in the derived flux; refused in v1 (open question 3).
- `principal` takes two values (r-z plane) and `{angle: ...}` from r towards z, or three
  values with the third along θ.
- The weak form keeps the measure `2πr dx` of the context (ADR 0013).

### 6. Infrastructure and weak forms

`FenicsxContext` gains the tensor twins of its material helpers:

- `material_tensor_field(name)`: a `d × d` UFL matrix, `R diag(k₁, …, k_d) Rᵀ` for
  `principal` (columns of `R` the normalised local axes, built in UFL so a
  space-varying orientation works) and the matrix for `tensor`, per region times its
  indicator (the scalar path of ADR 0045); a scalar property gives `k I`. Same refusal
  as `material_field` for values that read fields, variables or `t`.
- `material_tensor_expression(name, fields)`: same, with principal values that read the
  fields (tables, expressions); `material_nonlinear` and `material_varies` look at every
  principal value.
- `material_field` and `material_expression` refuse a tensor property with a message
  naming the helper to use: a formulation that has not opted in cannot read a tensor as
  a scalar by mistake.

Formulations replace `k * grad(u)` by `K * grad(u)` (`ufl.dot(K, grad(u))`) in `a`, in the
residual (Newton path, unchanged rule: a principal value that reads the own field moves the
term to the residual, ADR 0045 decision 5), and in the EQS and electrostatic "mass"
`∫ ε₀ ε_r ∇V·∇v` (ADR 0044, 0049). Natural conditions keep their meaning: a prescribed
normal flux is `−n·K∇u`; insulation is `n·K∇u = 0` (which, with off-diagonal terms, is
*not* `∂u/∂n = 0`: the documentation says so). Robin, contact and thin-layer conditions are
scalar and unchanged. SUPG (heat, species) uses the directional value
`k_u = (u·K u)/|u|²` in the cell Péclet number and τ, which is the scalar one when `K = kI`
and is exact for flow along a principal axis.

### 7. Derived fields and couplings

- Fluxes use the tensor: `heat_flux = −K∇T`, `current_density = −σ∇V`,
  `electric_displacement = ε₀ ε_r E`, the species flux `−D∇c`. They may then be at an
  angle to the gradient; that is the expected physics.
- Boundary flows that are consistent reactions (heat flow, current, charge) are the
  residual of the form and need no change.
- **Joule heating** (multiphysics) becomes `Q = ∇V·σ∇V = E·σE` (equal to `σ|∇V|²` for a
  scalar), through `material_tensor_expression`; `duty_factor` unchanged. Other couplings
  that read a tensor-capable property must use the tensor helper (a test lists them).
- Region integrals and probes of the derived fields are unchanged.

## Verification (rule 6)

All with `mpirun -n 2` as well as serial; the property in the model file, not in Python:

1. **MMS with a full rotated tensor:** constant SPD `K` with distinct eigenvalues
   (ratio 10) rotated by 30° (2D) and by three Euler angles (3D), heat and electric,
   P1 and P2: L2 rates 2 and 3, H1 rates 1 and 2. A second case with a space-varying
   orientation (`e1` = an expression of x, y) and a principal value tabulated in the
   own field (Newton path).
2. **Analytical 1D rotated case:** a 2D slab with principal values `k₁`, `k₂` rotated by
   θ, temperature prescribed on all sides from `T = T₀ + G x` (y-independent): exact at
   every degree (patch test); heat flow through the x faces `K_xx G H` and the derived
   flux's transverse component `−K_yx G` to round-off. Transient version: the erfc
   solution of a semi-infinite solid with diffusivity `K_xx/(ρ c_p)`, backward Euler 1
   and Crank-Nicolson 2.
3. **Orthotropic plate:** `diag(k_x, k_y)` on a rectangle with `T = sin(πx/a)` on the top
   and 0 elsewhere: `T = sin(πx/a) sinh(π√(k_x/k_y) y/a)/sinh(π√(k_x/k_y) b/a)`, rates 2
   and 3. Invariance: the same plate rotated by 30° (geometry and `orientation`) gives the
   same probe values and heat flows within the discretisation error of the rotated mesh.
4. **Axisymmetric:** MMS with an (r, z) tensor with off-diagonal terms.
5. **Couplings:** Joule heating in a bar with a rotated σ against `E·σE` integrated
   exactly; EQS and electrostatics with a tensor ε_r by MMS (after ADR 0049).
6. **Unit tests of the domain:** symmetry, definiteness, bounds, shapes, orthogonality,
   tensor for a scalar-only property, tensor in 1D, helical axisymmetric, library with
   `orientation`.

## Alternatives considered

- **Only principal values + orientation** (no full `tensor`): crystal and DTI data come as
  full matrices; asking the user to diagonalise them is error-prone. Both forms kept.
- **Only diagonal (orthotropic aligned with x, y, z):** covers the simplest laminates but
  not a ply at 45° or a fibre field; rotation is the whole point of RF-08.
- **Orientation in the geometry (per region) instead of the material entry:** the material
  entry already carries `regions`; a second place for per-region data would split one
  fact. Kept on the material entry, with per-property override.
- **Expressions in every full-tensor entry:** symmetry and definiteness could then only be
  checked at run time, cell by cell; the principal form gives the same freedom with
  checks per value. Left as open question 1.
- **Silently symmetrising** a slightly non-symmetric input, or orthonormalising
  non-orthogonal axes: hides input errors. Refused with a tolerance.
- **A tensor type per physics** (in the modules): every module would repeat the checks,
  the YAML form and the rotation; the core owns materials (ADR 0013), the physics only
  declares the flag.

## Consequences

- RF-08 is covered for second-order transport properties; the materials docstring and
  `docs/explanation/architecture.md` lose "anisotropy in phase 2" when the code lands.
- The schema, the GUI forms (ADR 0036, generated from the schema) and the material
  library get the new forms; `scripts/materials_doc.py` prints principal values.
- Formulations of heat, bioheat, electric, species and the Joule coupling change from
  `material_field` to the tensor helpers (a scalar still gives exactly the old forms,
  `k I`, so existing results do not change; the regression suite checks it).
- Implementation in small PRs: (1) domain, schema, checks and manifest; (2) context
  helpers and heat; (3) electric, Joule, species, bio; (4) examples (a PCB with in-plane
  and through-thickness k; a ±45° laminate) and the theory pages.

## Open questions (for the author)

1. **Expressions in the full `tensor` form** (e.g. a DTI tensor field read from an image
   or a formula): allow, with the checks moved to a run-time sample at the quadrature
   points? Recommendation: wait for a case; the principal form covers most.
2. **Cylindrical and spherical local frames** (`orientation: {cylindrical: {axis: [..],
   origin: [..]}}`) for wound pipes and spherical shells: convenient shorthand for the
   `axes` expressions. Wanted in v1?
3. **Helical anisotropy in axisymmetric models** (`K_rθ`, `K_zθ ≠ 0`): only the derived
   θ-flux changes; allow and report the θ component, or keep refusing?
4. **Non-symmetric tensors** (thermal Hall effect, electrical Hall tensor in a magnetic
   field): out of scope unless a case asks.
5. **Elastic anisotropy** (orthotropic, transversely isotropic stiffness) for the solid
   module: a separate ADR with the same `orientation` key? Recommendation: yes, reuse the
   orientation of this ADR.
