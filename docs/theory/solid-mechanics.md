# Solid mechanics

Module `omphys-solid`, physics types `solid_mechanics` and
`solid_mechanics_plane_stress`: linear elasticity, stationary, with natural
frequencies (eigenfrequency steps) and elastodynamics, and hyperelasticity for
large deformations (`material_model`, ADR 0034). This page states the
equations the module solves, how they are discretised, what has been done to verify them, and walks through a first model.
Everything here follows the code:

- declarative interfaces (unknown, conditions, properties, units):
  `modules/solid/src/omphys_solid/domain/solid_mechanics.py`;
- weak form (FEniCSx): `modules/solid/src/omphys_solid/infrastructure/fenicsx/formulation.py`;
- reaction forces: `core/src/omphys/infrastructure/fenicsx/reaction.py`.

## Strong form

Small deformations of a linear elastic, isotropic body $\Omega \subset
\mathbb{R}^d$, $d = 2, 3$, with outward unit normal $\mathbf{n}$. With the
small-strain tensor $\boldsymbol{\varepsilon}(\mathbf{u}) = \tfrac12 (\nabla
\mathbf{u} + \nabla \mathbf{u}^T)$ and Hooke's law

$$
\boldsymbol{\sigma} = \lambda \operatorname{tr}(\boldsymbol{\varepsilon}) \mathbf{I}
+ 2 \mu \boldsymbol{\varepsilon},
\qquad
\mu = \frac{E}{2 (1 + \nu)}, \quad
\lambda = \frac{E \nu}{(1 + \nu)(1 - 2 \nu)},
$$

static equilibrium reads

$$
-\nabla \cdot \boldsymbol{\sigma} = \mathbf{f} \quad \text{in } \Omega .
$$

| Symbol | Meaning | SI unit | Model file name |
| --- | --- | --- | --- |
| $\mathbf{u}$ | displacement (the unknown, a vector) | m | `displacement` (field variable) |
| $E$ | Young's modulus | Pa | `youngs_modulus` (material, $E > 0$) |
| $\nu$ | Poisson's ratio | 1 | `poissons_ratio` (material, $-1 < \nu < 0.5$) |
| $\rho$ | density, for gravity | kg/m³ | `density` (material, optional) |
| $\mathbf{f}$ | body force per unit volume | N/m³ | source `body_force` (`force_density_*`), or $\rho \mathbf{g}$ with source `gravity` (`acceleration_*`) |

Vector data are given by component, with the coordinate names of the model's
space: `x`, `y` in plane 2D, `x`, `y`, `z` in 3D, `r`, `z` in 2D axisymmetric
(`traction_x`, `displacement_r`, `force_density_z`, ...). A component left out of
a traction, a body force or gravity is zero.
`omphys validate` refuses a component the space does not have (`traction_z` in
2D, `displacement_x` when axisymmetric), a `prescribed_displacement` without any
component, plane stress outside plane 2D, and 1D models.

### Boundary conditions

| Condition | Model file | Meaning |
| --- | --- | --- |
| Fixed support | `fixed` | $\mathbf{u} = 0$ |
| Prescribed displacement | `prescribed_displacement` with some of `displacement_*` (m) | the components given are fixed; the others are free (`displacement_x: 0 m` alone is a roller) |
| Traction | `traction` with some of `traction_*` (Pa) | $\boldsymbol{\sigma} \mathbf{n} = \mathbf{t}$ |
| Pressure | `pressure` with `pressure` (Pa) | $\boldsymbol{\sigma} \mathbf{n} = -p \mathbf{n}$; positive pushes on the body |
| none | | free surface, $\boldsymbol{\sigma} \mathbf{n} = 0$ |

Prescribed displacements, tractions, pressures and body forces may vary in space
and time (expressions or tables, ADR 0015): in a transient step the solid is
solved at each instant with that instant's values (load increments). `fixed` and `prescribed_displacement` may also go on an interface
between two regions.

### 2D models

- **Plane strain** (`solid_mechanics` on a `2d` model): a long body,
  $\varepsilon_{zz} = 0$; the 2D tensors with $\lambda$ and $\mu$, and
  $\sigma_{zz} = \lambda (\varepsilon_{xx} + \varepsilon_{yy})$.
- **Plane stress** (`solid_mechanics_plane_stress`, `2d` only): a thin plate,
  $\sigma_{zz} = 0$; $\lambda$ is replaced by
  $\lambda^* = 2 \lambda \mu / (\lambda + 2 \mu)$.

Both are per metre of depth: forces in N/m. The choice is the physics `type`;
a 3D or axisymmetric model takes `solid_mechanics`. Plane stress stays a
separate physics type rather than a setting of `solid_mechanics` (Jânio,
2026-12-09).

- **Axisymmetric** (`solid_mechanics` on a `2d_axisymmetric` model): the
  displacement is $(u_r, u_z)$, with no twist. The strain gains the hoop term
  $\varepsilon_{\theta\theta} = u_r / r$ and the integrals carry $2 \pi r$, so
  forces are on the whole body of revolution, in N. A boundary on the axis
  ($r = 0$) needs `prescribed_displacement` with `displacement_r: 0 m`.

## Weak form

Find $\mathbf{u}$ in the vector Lagrange space of degree $p$ (P1 or P2, chosen
with `discretization: {degree: 2}`, ADR 0017), equal to the prescribed components
on their boundaries, such that for every test function $\mathbf{v}$ whose
prescribed components vanish

$$
\int_\Omega \boldsymbol{\sigma}(\mathbf{u}) : \boldsymbol{\varepsilon}(\mathbf{v}) \, dx
= \int_\Omega \mathbf{f} \cdot \mathbf{v} \, dx
+ \sum_{\text{traction}} \int_{\Gamma} \mathbf{t} \cdot \mathbf{v} \, ds
- \sum_{\text{pressure}} \int_{\Gamma} p \, \mathbf{n} \cdot \mathbf{v} \, ds .
$$

Low-order triangles and tetrahedra are too stiff in bending (shear locking): use
P2 for beams, plates and thin walls. A Poisson's ratio of 0.5 (incompressible) is
refused: it needs a mixed formulation, not available yet.

### Reaction forces

For each named boundary and each component, `omphys run` reports
`reaction_force_<axis>`: the force the surroundings exert on the body through
the boundary, in N (3D, axisymmetric) or N/m (plane 2D); this is COMSOL's
convention, kept on purpose (Jânio, 2026-12-09). It is the consistent,
residual-based force, $R_i = \sum_{j \in \Gamma} r(\mathbf{u}_h; \mathbf{e}_i
\varphi_j)$ at the fixed degrees of freedom (the residual
$r = a - L$ tested with the shape functions of the boundary), plus the
prescribed load on loaded boundaries; see
`core/src/omphys/infrastructure/fenicsx/reaction.py`. On a support it is the
support's reaction; on a loaded boundary, the resultant of the load. Over all
boundaries the forces balance the body forces exactly (to round-off), whatever
the mesh. On an axisymmetric model `reaction_force_z` is the axial force and
`reaction_force_r` the integral of the radial traction over the surface (not a
net force, which is zero by symmetry).

### Von Mises stress

The derived field `von_mises_stress` (Pa),
$\sigma_{vm} = \sqrt{\tfrac32 \mathbf{s} : \mathbf{s}}$ with $\mathbf{s}$ the
deviatoric part of the 3D stress tensor ($\sigma_{zz}$ of plane strain, 0 in
plane stress, $\sigma_{\theta\theta}$ when axisymmetric), is projected ($L^2$)
onto continuous Lagrange elements of the displacement's degree and written next
to the displacement (`<study>_<physics>_von_mises_stress.xdmf`); its range is in
the run report and `manifest.json`. The projection smooths the jumps of the
stress between cells, so peaks at re-entrant corners and supports depend on the
mesh.

## Natural frequencies and mode shapes

An `eigenfrequency` step (ADR 0028) solves the free vibration problem
$\mathbf{K} \boldsymbol{\phi} = \omega^2 \mathbf{M} \boldsymbol{\phi}$, where
$\mathbf{K}$ is the stiffness of the weak form above and $\mathbf{M}$ the
inertia,

$$
m(\mathbf{u}, \mathbf{v}) = \int_\Omega \rho \, \mathbf{u} \cdot \mathbf{v} \, dx ,
$$

so the material needs `density`. The displacement is a field of time order 2
(`FieldVariable.time_order`); the natural frequency is $f = \omega / (2 \pi)$ in
Hz. Loads and the values of prescribed displacements are ignored (the supports
stay, as zero displacements). SLEPc finds the modes closest to `around` (default:
the lowest) by shift-and-invert. Without supports, the rigid-body motions come
out at 0 Hz, flagged `rigid` in the manifest. With the mass normalisation (the
default) $\boldsymbol{\phi}^T \mathbf{M} \boldsymbol{\phi} = 1$ and a mode is
in 1/√kg (per metre of depth on plane 2D models); `normalization: max` scales the
largest displacement component to 1. On `2d_axisymmetric` models only the
axisymmetric modes exist, and plane 2D models have in-plane modes only. Equal
frequencies (symmetric sections) have modes that are any basis of their
eigenspace.

## Elastodynamics

With `dynamics: dynamic`, a transient step solves
$\mathbf{M} \ddot{\mathbf{u}} + \mathbf{C} \dot{\mathbf{u}} + \mathbf{K} \mathbf{u} =
\mathbf{F}(t)$ by generalized-α (ADR 0028), with Rayleigh damping
$\mathbf{C} = a_M \mathbf{M} + b_K \mathbf{K}$. The displacement and the velocity start
at rest unless `initial` gives them (whole or by component, `velocity_x`; constants or
expressions in space). The manifest lists the kinetic and strain energies, the work of the
loads and the energy the damping took out, which balance exactly with
$\rho_\infty = 1$. With `thermal_expansion` the solid is a dynamic member of the coupled
loop (thermal shock).

## Large deformations (hyperelasticity)

`solid_mechanics` takes the option `material_model` (ADR 0034):

```yaml
physics:
  solid:
    type: solid_mechanics
    options: {material_model: neo_hookean}   # linear_elastic (default) | saint_venant_kirchhoff | neo_hookean
```

The two hyperelastic models are written in the **total Lagrangian** form: the
unknown is still the displacement $\mathbf{u}(\mathbf{X})$ of the material point
at $\mathbf{X}$ of the reference (undeformed) body, and every integral is over the
reference configuration. With the deformation gradient
$\mathbf{F} = \mathbf{I} + \nabla \mathbf{u}$ (3x3: $F_{zz} = 1$ in plane strain,
$F_{\theta\theta} = 1 + u_r / r$ when axisymmetric), $J = \det \mathbf{F}$, the right
Cauchy-Green tensor $\mathbf{C} = \mathbf{F}^T \mathbf{F}$, $I_1 = \operatorname{tr}
\mathbf{C}$ and the Green-Lagrange strain $\mathbf{E} = (\mathbf{C} - \mathbf{I})/2$,
the first Piola-Kirchhoff (nominal) stress is

| `material_model` | Strain energy $\psi$ | $\mathbf{P}$ |
| --- | --- | --- |
| `saint_venant_kirchhoff` | $\tfrac{\lambda}{2} (\operatorname{tr} \mathbf{E})^2 + \mu \, \mathbf{E} : \mathbf{E}$ | $\mathbf{F} (\lambda \operatorname{tr}(\mathbf{E}) \mathbf{I} + 2 \mu \mathbf{E})$ |
| `neo_hookean` (compressible) | $\tfrac{\mu}{2} (I_1 - 3) - \mu \ln J + \tfrac{\lambda}{2} (\ln J)^2$ | $\mu (\mathbf{F} - \mathbf{F}^{-T}) + \lambda \ln J \, \mathbf{F}^{-T}$ |

with $\lambda$ and $\mu$ from $E$ and $\nu$ as above, so both reduce to Hooke's law
for small strains. Equilibrium, $-\nabla_X \cdot \mathbf{P} = \mathbf{f}_0$, has
the weak form

$$
\int_{\Omega_0} \mathbf{P}(\mathbf{F}) : \nabla \mathbf{v} \, dX
+ \sum_{\text{pressure}} \int_{\Gamma_0} p \, J \mathbf{F}^{-T} \mathbf{N} \cdot \mathbf{v} \, dS
= \int_{\Omega_0} \mathbf{f}_0 \cdot \mathbf{v} \, dX
+ \sum_{\text{traction}} \int_{\Gamma_0} \mathbf{t}_0 \cdot \mathbf{v} \, dS ,
$$

($\nabla \mathbf{v}$ with the hoop term $v_r / r$ when axisymmetric).

- **Loads.** `traction` ($\mathbf{t}_0 = \mathbf{P} \mathbf{N}$), `body_force` and
  `gravity` ($\rho_0 \mathbf{g}$, with the reference density) are dead loads per
  unit of *reference* area and volume. `pressure` follows the deformed surface:
  $J \mathbf{F}^{-T} \mathbf{N} \, dS$ is the deformed area vector (Nanson), so a
  pressure $p$ gives the Cauchy traction $-p \mathbf{n}$ on the deformed body.
- **Newton's method.** The whole left-hand side is the formulation's nonlinear
  term; the backend's Newton's method (line search, pseudo-transient
  continuation as a fallback) uses the exact Jacobian UFL derives from it, and
  starts from zero displacement (or the previous step).
- **Load increments.** A large load in one step can invert cells in the first
  Newton iterate ($J \le 0$, where $\ln J$ is undefined): a compression of 30 %
  prescribed on a face does. Apply it in increments with a transient step, in
  which the solid (quasi-static) is solved at each instant from the previous
  one, and a load that grows with `t`:

  ```yaml
  boundary_conditions:
    - {type: prescribed_displacement, boundaries: right, displacement_x: {expression: "-0.3[m]*t/1[s]"}}
  studies:
    main: {steps: [{type: transient, span: {end: 1 s, step: 0.2 s}}]}
  ```

  A sequence of stationary steps also starts each one from the previous result.
- **Outputs.** The reactions are those of the residual: the force on the deformed
  body, in N. `von_mises_stress` is that of the Cauchy stress
  $\boldsymbol{\sigma} = J^{-1} \mathbf{P} \mathbf{F}^T$, and the components of
  $\boldsymbol{\sigma}$ are written as `cauchy_stress_<ij>` (`xx`, `yy`, `zz`,
  `xy`, `xz`, `yz` in 3D; `xx`, `yy`, `xy` and the out-of-plane `zz` in plane
  strain; `rr`, `zz`, `rz` and `hoop` when axisymmetric). They are values at the
  material points, on the reference mesh: in ParaView, *Warp By Vector* with the
  displacement puts them in the deformed configuration.
- **Choosing a model.** Saint Venant-Kirchhoff is for large rotations with small
  strains: in compression its stress has a maximum and it softens (it admits
  inverted solutions). Neo-Hookean is the usual choice for rubber-like solids
  with moderate compressibility.
- **Not available** (refused with a message): plane stress (`solid_mechanics_plane_stress`
  has no option: the out-of-plane stretch would be an extra unknown per point),
  thermal expansion (needs the split $\mathbf{F} = \mathbf{F}_e \mathbf{F}_\theta$),
  inertia and natural modes of a hyperelastic solid (Newton on the generalized-α
  update, prestressed modes), and **incompressible** materials. These need a
  mixed form: a pressure field (Taylor-Hood P2/P1, or P1/P1 stabilised), the
  split $\psi = \psi_{iso}(\bar{\mathbf{F}}) + p (J - 1)$ (or a penalised
  volumetric energy), a mixed element in the formulation and MMS for both fields.

## Verification

The tests are in `modules/solid/tests/integration/`; all of them also run with
`mpirun -n 2`.

- **Manufactured solutions** (`test_solid_mms.py`), with a fixed boundary and a
  traction $\boldsymbol{\sigma}(\mathbf{u}) \mathbf{n}$ on another, L2 rate
  against the mesh size:

  | Model | P1 | P2 |
  | --- | --- | --- |
  | plane strain | 1.98 | 2.97 |
  | plane stress | 1.97 | 2.97 |
  | 3D | 1.93 | 2.92 |
  | 2d_axisymmetric | 2.07 | 2.99 |

- **Closed-form solutions** (`test_solid_analytic.py`), through `omphys run`:
  - bar under a uniform tension $s$ on rollers, 3D, plane stress and plane
    strain, loaded by a traction or a (negative) pressure: $u_x(L) = s L / E$
    (times $1 - \nu^2$ in plane strain), the lateral contraction, the von Mises
    stress ($s$, or $s \sqrt{1 - \nu + \nu^2}$ in plane strain) and the reaction
    $-s A$, exact to $10^{-9}$ with P1;
  - block under its own weight (`gravity`, and the same as `body_force`): the
    reaction on the base is $\rho g V$ to $10^{-10}$;
  - cantilever in plane stress (2 m × 100 mm, load at the tip) against
    Euler-Bernoulli, $\delta = P L^3 / (3 E I)$: P1 is 32 %, 7.6 % and 2.1 %
    too stiff with 2, 4 and 8 elements through the height; P2 is within
    +0.06 % and +0.10 % (2 and 4 elements), consistent with the +0.2 % shear
    deflection of Timoshenko's beam; the reaction at the clamp is $P$ exactly;
  - thick-walled cylinder under internal pressure (Lamé, $r_1 = 0.1$ m,
    $r_2 = 0.2$ m, plane strain), with
    $u_r(r_1) = \frac{1 + \nu}{E} \left[(1 - 2 \nu) C r_1 + \frac{C r_2^2}{r_1}\right]$,
    $C = p r_1^2 / (r_2^2 - r_1^2)$: axisymmetric, error of $u_r(r_1)$
    $8.5 \times 10^{-5}$ (P1) and $1.5 \times 10^{-6}$ (P2), of the von Mises
    stress at the bore $1.1 \times 10^{-2}$ (P1) and $2.1 \times 10^{-4}$ (P2),
    radial force $p \, 2 \pi r_1 H$ exact; 3D (a quarter of the ring, P2, from
    a Gmsh mesh with a faceted bore), $1.1 \times 10^{-3}$ and
    $7.9 \times 10^{-3}$, and the pressure resultant $p r_1 H$ along x and y
    exact.

- **Natural frequencies** (`test_solid_modes.py`), through `omphys run`:
  - axial bar, 1 m, fixed–free, in plane stress with rollers on its long sides and
    $\nu = 0$, against $f_j = (2j - 1) \sqrt{E/\rho} / (4 L)$: the error of the
    first frequency falls at rates 2 (P1) and 4 (P2), as $h^{2p}$;
  - the same bar free at both ends: a rigid mode at 0 Hz, then
    $\sqrt{E/\rho} / (2 L)$ within $10^{-5}$;
  - cantilever 1 m × 50 mm × 50 mm, 3D, P2 tetrahedra of 25 mm: 40.814 and
    40.815 Hz against 40.769 Hz (Euler-Bernoulli, +0.11 %), 252.94 and 252.95 Hz
    against 255.50 Hz (−1.0 %, shear and rotary inertia at L/h = 20);
  - the first mode of the bar is $\sin(\pi x / (2 L))$ to $2.7 \times 10^{-6}$
    (relative L2, P2), with $\boldsymbol{\phi}^T \mathbf{M} \boldsymbol{\phi} = 1$.
- **Elastodynamics** (`test_solid_dynamics.py`, `test_solid_free_vibration.py`), through
  `omphys run`:
  - suddenly loaded bar: mean tip displacement over a period +0.12 % from $SL/E$, peak
    −2.1 % from twice it; the energy balance closes to $7 \times 10^{-13}$ of the work
    ($\rho_\infty = 1$, with and without damping);
  - fixed–fixed bar started from its first mode by `displacement_x` and `velocity_x`
    expressions: within $1.8 \times 10^{-3}$ of the amplitude over a period
    ($\Delta t = T/100$);
  - cantilever 1 m × 50 mm (plane stress, P2) started from the Euler–Bernoulli first
    mode shape: its period matches the `eigenfrequency` step (40.7153 Hz) up to Newmark's
    period elongation $(\omega \Delta t)^2/12$ (1.320e-3 against 1.316e-3 at T/50,
    3.38e-4 against 3.29e-4 at T/100);
  - suddenly heated bar (`thermal_expansion`, `omphys-multiphysics`): mean tip +0.12 %
    from $\alpha \Delta T L$, peak 1.96 times it.
- **Hyperelasticity** (`test_solid_hyperelastic.py`):
  - manufactured large displacements (gradients up to about 0.5), body force
    $-\nabla_X \cdot \mathbf{P}$ and traction $\mathbf{P} \mathbf{N}$ of the test's own
    stress, applied in 4 load increments; L2 rates: neo-Hookean plane strain P1 2.00,
    P2 2.97; 3D P1 1.96, P2 2.94; axisymmetric P1 2.03, P2 3.07; Saint Venant-Kirchhoff
    plane strain P1 1.98, P2 2.97;
  - uniaxial stretch of a block (3D, plane strain) and a cylinder (axisymmetric) on
    rollers, P1 (homogeneous, so exact): displacement, reaction $P_{11} A_0$, Cauchy and
    von Mises stress against the closed form (the lateral stretch from $P_{22} = 0$) to
    1e-9 or better; neo-Hookean at stretch 1.5 (one step) and 0.7 (10 increments), Saint
    Venant-Kirchhoff at 1.5 and 0.85 (at 0.7 it follows a non-uniform state with 5 % less
    force: its softening in compression); neo-Hookean at 1.5 by a dead traction $P_{11}$
    (5 Newton iterations), a follower pressure $-\sigma_{11}$ (5) and 4 increments (22);
  - small strains (steel cantilever, P2, strains ~1e-6): both models give the linear
    displacements within 2e-6 relative, the von Mises peak within 1.4e-5 and the
    reactions within 2e-3 N of 1.7 kN (the follower pressure turns with the tip).

## Tutorial: a steel cantilever

The example `examples/solid/cantilever/model.yaml` is a steel beam, 2 m long and
100 mm high, clamped at one end and loaded at the other, in plane stress:

```yaml
physics:
  solid:
    type: solid_mechanics_plane_stress
    discretization: {degree: 2}
    boundary_conditions:
      - {type: fixed, boundaries: clamped}
      - {type: traction, boundaries: tip, traction_y: -10 kPa}
```

The load is 1 kN per metre of depth spread over the 100 mm end (10 kPa); the top
and bottom faces have no condition, so they are free. Check and run it:

```bash
uv run omphys validate examples/solid/cantilever/model.yaml
omphys run examples/solid/cantilever/model.yaml   # needs the FEM engine (WSL2, conda or Docker)
```

`omphys run` prints the ranges and the reaction forces:

```text
solid.displacement: -0.000160152 to 5.99807e-06 m
solid.von_mises_stress: 9803.72 to 1.20707e+06 Pa
solid.reaction_force_y through clamped: 1000 N/m
solid.reaction_force_y through tip: -1000 N/m
```

The tip deflection, 0.1602 mm, is Euler-Bernoulli's
$P L^3 / (3 E I) = 1000 \times 2^3 / (3 \times 2 \times 10^{11} \times 8.33 \times 10^{-5})
= 0.1600$ mm plus a little shear; the clamp holds the 1000 N/m load up; the
largest stress, 1.2 MPa, is the bending stress $6 P L / h^2$ at the clamp. The
probe line `steady_solid_probes.csv` gives both displacement components along the
neutral axis. In ParaView, open `steady_solid.xdmf` with the `Xdmf3` reader and
apply *Warp By Vector* to see the deformed beam. Change the degree to 1 and run
again: the beam comes out about 8 % stiffer (shear locking).

## References

- S. P. Timoshenko, J. N. Goodier, *Theory of Elasticity*, 3rd ed., McGraw-Hill,
  1970, §28 (thick-walled cylinder, Lamé) and §21 (bending of a cantilever).
- T. J. R. Hughes, *The Finite Element Method: Linear Static and Dynamic Finite
  Element Analysis*, Dover, 2000, chapters 2 and 4 (weak form, locking).
