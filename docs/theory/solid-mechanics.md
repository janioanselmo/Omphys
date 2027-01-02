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
| $E$ | Young's modulus | Pa | `youngs_modulus` (material, $E > 0$; may follow the temperature, [below](#a-stiffness-that-follows-the-temperature)) |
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
| Total force | `total_force` with some of `force_*` (N; N/m in plane 2D) | $\mathbf{t} = \mathbf{F} / A$, with $A$ the area of the boundaries given, together, before the body deforms |
| Pressure | `pressure` with `pressure` (Pa) | $\boldsymbol{\sigma} \mathbf{n} = -p \mathbf{n}$; positive pushes on the body |
| Elastic interface | `elastic_interface` with `normal_stiffness` and `tangential_stiffness` (N/m³), on an interface | springs between two regions, the displacement jumps ([below](#elastic-interfaces)) |
| none | | free surface, $\boldsymbol{\sigma} \mathbf{n} = 0$ |

A `traction`, a `total_force` or a `pressure` may share a boundary with a `prescribed_displacement`
(or a `fixed` support): a loaded roller, e.g. `displacement_y: 0 m` with
`traction_x` on the same edge (normal component held, shear applied), or the
inverse. The test functions vanish along the fixed components, so the load acts
only on the free ones; its part along the fixed components is taken up by the
support and appears in the reaction force (`reaction_force_*` of that boundary
is the total force the surroundings exert, support plus load), not in the
displacement.

```yaml
    - {type: prescribed_displacement, boundaries: top, displacement_y: 0 m}
    - {type: traction, boundaries: top, traction_x: 50 MPa}
```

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

Low-order triangles and tetrahedra are too stiff in bending (shear locking): keep
P2, the default, for beams, plates and thin walls. A Poisson's ratio of 0.5 (incompressible) is
refused here: it needs the mixed form (below).

### Several materials

Each region of the physics takes the material assigned to it (`materials:` in the
model): $E$, $\nu$ and $\rho$ are cell-wise constant fields, so a body of steel and
aluminium, or of layers, is one physics with one material per region, for every
material model (linear, hyperelastic, mixed); natural modes and dynamics read the
same fields (verified below for stationary steps). The displacement is
continuous across the interface (perfect bond) and the strain and stress jump
there. Two cautions: by default the projected `von_mises_stress` (and
`cauchy_stress_<ij>`) is continuous, so it smears a stress jump over the cells next
to the interface and overshoots on both sides (13 % for layers of 1 and 3 MPa); the
option `stress_field: discontinuous` writes them cell by cell instead (below), which
keeps the jump. And the pressure of the mixed
form is continuous too (Taylor-Hood), so where the exact pressure jumps (materials
of different stiffness side by side, loaded along the interface) it is only
approximate near the interface (1.4 % in the reaction of two layers in parallel,
cells of 0.1 m): refine there or use the displacement form where $\nu$ allows.

### A stiff part that something soft holds

Steel on a gel or a soft rubber is $10^5$ to $10^9$ times stiffer than what holds it, and the round-off of the matrix may
lose its motion as a rigid body. Inside a soft block that does not matter. At the end of a slender soft arm
it does: without a correction, a block on an arm 10 times longer than thick was off by 1.4 % at a contrast of $10^7$.
Where the stiffnesses differ by more than $10^3$, Omphys measures the solution against the balance of forces and, in a
linear problem, corrects it; a note of the run says by how much. A solid in a coupled group is checked only: a note,
and the run stops from 1 % of the largest displacement
([ADR 0089](../adr/0089-level-of-a-region-in-far-weaker-surroundings.md)).

- Where the run stops, give the stiff part a lower modulus: $10^4$ times that of what holds it is already rigid.
- The stress *inside* the stiff part may be round-off where it is far below the largest one. Read it around the part.
- `formulation: mixed` is measured by its displacement, and the pressure is corrected with it. The pressure inside the
  stiff part may be round-off, as the stress.
- With `dynamics: dynamic` each step starts from the last one, so what is lost adds up: the same block, loaded at once,
  was off by 4 % after 100 steps of 0.1 s at $10^7$, and by a third at $10^9$. Omphys follows the error
  over the steps and corrects the displacement, the velocity and the acceleration together.
- A solid in a coupled group with one of these two is not checked. Use the lower modulus there.

### A stiffness that follows the temperature

$E$ and $\nu$ may be tables or expressions of a field that another physics solves, in general
the temperature, solved in the same step or in an earlier one, with or without
[`thermal_expansion`](multiphysics.md). The equation is then

$$
-\nabla \cdot \left[ \mathbb{C}\big(E(T), \nu(T)\big) :
\left( \boldsymbol{\varepsilon}(\mathbf{u}) - \boldsymbol{\varepsilon}_\theta \right) \right]
= \mathbf{f} , \qquad
\boldsymbol{\varepsilon}_\theta = \alpha(T) \, (T - T_\text{ref}) \, \mathbf{I} ,
$$

elasticity with the stiffness of the **current** temperature: the stress depends on the strain
and the temperature of the instant, not on the path to them. In a transient step (quasi-static)
a part that softens under a load moves on, and goes back when it cools. $\alpha$ is the secant
coefficient from $T_\text{ref}$. Plasticity, creep, and parts that solidify or are bonded while
hot, whose stress depends on the history, are not modelled.

The temperature is a coefficient of the solid's problem, which stays linear, and the solid gives
nothing back to the heat equation. The stiffness is evaluated at the quadrature points, with
degree $2p + 2$ for elements of degree $p$ (unless `quadrature_degree` is given): the integrands
are not polynomials. The same holds for the thermal strain and for the projected stresses.
Outside a table the end value is held, and the run warns.

Static steps of the hyperelastic and mixed forms, natural frequencies and buckling take the same
stiffness. Refused by `omphys validate`: a stiffness that reads the displacement, the time, a state
or a global variable; one that follows a field with inertia (`dynamics: dynamic`), where the change
of stiffness does work that the energy balance does not count. With `mesh.adaptive`, a Poisson's
ratio that follows a field has to be a table, whose largest value can be checked (ADR 0062).

### Elastic interfaces

The condition `elastic_interface` joins two regions $a$ and $b$ (`between: [a, b]`) by a
layer of linear springs without thickness, such as a thin adhesive or a joint (ADR 0020).
The displacement jumps by $[\mathbf{u}] = \mathbf{u}_a - \mathbf{u}_b$ and the traction,
which is the same on both sides, is proportional to the jump:

$$
-\boldsymbol{\sigma} \mathbf{n} = k_n \, ([\mathbf{u}] \cdot \mathbf{n}) \, \mathbf{n}
+ k_t \, [\mathbf{u}]_t,
\qquad
[\mathbf{u}]_t = [\mathbf{u}] - ([\mathbf{u}] \cdot \mathbf{n}) \, \mathbf{n},
$$

with $\mathbf{n}$ the normal from $a$ into $b$, $k_n > 0$ the `normal_stiffness` and
$k_t \ge 0$ the `tangential_stiffness`, in N/m³ (Pa/m). The left-hand side of the weak
form gains the symmetric term

$$
\int_\Gamma k_n \, ([\mathbf{u}] \cdot \mathbf{n}) ([\mathbf{v}] \cdot \mathbf{n})
+ k_t \, [\mathbf{u}]_t \cdot [\mathbf{v}]_t \, dS .
$$

:::{warning}
This is a **bonded** joint, not a contact that opens and closes. The springs are the same in
tension and in compression: the interface **resists being pulled apart**, never separates,
and has no friction limit. Under compression nothing keeps the two sides from
interpenetrating by $\sigma_n / k_n$. Where a real joint would open, the result is not that
of the joint: look at the sign of the normal force through it (`reaction_force_*` of the
interface).
:::

For a layer of thickness $d$ much thinner than the parts, of modulus $E_l$ and shear modulus
$G_l$, $k_t = G_l / d$, and $k_n$ lies between $E_l / d$ (a layer free to contract sideways)
and $(\lambda_l + 2 \mu_l) / d$ (one held by stiff parts, the usual case of an adhesive).
With $k_t = 0$ the sides slide freely; each part then needs supports of its own against
that sliding, or the run stops with an error ([below](#supports-and-rigid-motions)).

Each group of regions joined by other faces has its own displacement, on its own part of the
mesh, and one linear system couples them. `von_mises_stress` is continuous within each group
and jumps across the interface.

In a transient step without inertia (`dynamics: quasi_static`, the default) the same equations
hold at every instant, with the loads, stiffnesses and temperature of that instant: the joint
has no memory. Joints with inertia are refused.

With `thermal_expansion` each group carries the thermal strain of its own cells, so where a
`thermal_contact` makes the temperature jump on the same interface each side strains with its
own temperature; $\boldsymbol{\sigma}$ above is then the stress left after that strain. Two bars
between fixed supports, with mean heatings $\bar\theta_i$, show what the joint does:

$$
\sigma = -\frac{\alpha_1 \bar\theta_1 L_1 + \alpha_2 \bar\theta_2 L_2}
{L_1/E_1 + L_2/E_2 + 1/k_n},
\qquad u_b - u_a = \frac{\sigma}{k_n} .
$$

The springs themselves do not expand: the free thermal growth of the adhesive through its
thickness, $\alpha_l \, \theta \, d$, is left out, small next to that of the parts.

### Supports and rigid motions

A rigid motion (a translation, or an infinitesimal rotation) strains nothing, so without
inertia only the supports resist it. If they leave one free, the stiffness is singular: the
displacement is undetermined, even when the loads balance and the stress is not. A direct
solver does not notice and returns whatever its round-off gives. `omphys run` therefore
checks the supports before every stationary or quasi-static solve and stops with an error
that names the part, the motion and what to do:

```text
physics solid: region b can move without deforming (translation along y): the displacement
is undetermined and the matrix singular, even if the loads balance. ...
```

The check looks for the rigid motions of each part of the mesh whose cells are joined by whole
facets (edges in 2D, faces in 3D) that are zero at every prescribed component, are equal where two
parts touch, agree with the periodic sides, and store no energy in the springs of the elastic
interfaces. Parts that touch only at a point or, in 3D, along an edge may turn on each other
there: the error names them unless other supports, or other parts, stop the turn. It does not depend on the mesh or on the solver, and in a supported
model it assembles nothing. `omphys validate` already refuses the plainest case, a component
of the displacement that no condition prescribes (with neither couplings nor periodic sides).

- **To stop only the free motions**, prescribe the components that move on a boundary where
  they should be zero (symmetry planes are the usual choice). If the loads balance, these
  supports carry no force: check it in their `reaction_force_*`.
- **Axisymmetric models** have one rigid motion, the axial translation.
- **Hyperelastic models**: a free translation is an error; a free rotation alone is a note in
  the manifest (`engine.notes`), because the load may stop it (a pendulum). A motion that only
  very soft springs hold (below $10^{-6}$ of the stiffness of the solid) is a note too.
- Steps with **inertia** and **natural modes** need no support: they are not checked.
- **Joints with a stiffness that varies in time** are checked at every instant of a transient
  step, if only they stop a motion; the error gives the time.
- **Many hinges:** with more than 300 parts that touch others only at points or edges (a porous
  mesh of voxels), their turning is not checked, and a note in the manifest says so.
- **Not detected:** a part that slides along a *curved* joint with $k_t = 0$, which the flat
  facets of the mesh hold, weakly.

### Reaction forces

For each named boundary and each component, `omphys run` reports
`reaction_force_<axis>`: the force the surroundings exert on the body through
the boundary, in N (3D, axisymmetric) or N/m (plane 2D); this is the
convention of commercial multiphysics suites, kept on purpose (Jânio, 2026-12-09). It is the consistent,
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

With inertia the residual is the one the time step made zero, at
$t_{n+1-\alpha_f} = t_{n+1} - \alpha_f \Delta t$ ($\alpha_f = \rho_\infty / (1 + \rho_\infty)$),
the instant given with the value:

$$
R_i = \sum_{j \in \Gamma} \Big( M \mathbf{a}_{n+1-\alpha_m} + C \mathbf{v}_{n+1-\alpha_f}
+ \mathbf{f}_\text{int} - \mathbf{f}_\text{ext} \Big)_j .
$$

The forces of all the boundaries, plus the body forces, are then the rate of momentum of the
step (plus the mass-proportional damping) to round-off, whatever the mesh and $\rho_\infty$, and
converge with order 2 in time. A support moves the mass next to it too: without that term, as
reported before 2026-12-27, the reaction of a shaken end was off by up to 0.37 % of its peak with
P2 elements of 1/10 of the bar and 0.15 % with 1/40.

### Von Mises stress

The derived field `von_mises_stress` (Pa),
$\sigma_{vm} = \sqrt{\tfrac32 \mathbf{s} : \mathbf{s}}$ with $\mathbf{s}$ the
deviatoric part of the 3D stress tensor ($\sigma_{zz}$ of plane strain, 0 in
plane stress, $\sigma_{\theta\theta}$ when axisymmetric), is written next
to the displacement (`<study>_<physics>_von_mises_stress.xdmf`); its range is in
the run report and `manifest.json`. It is computed in two steps (ADR 0079):

1. The **components** of the stress are projected ($L^2$) onto continuous Lagrange
   elements of the displacement's degree. This smooths the jumps of the stress between
   cells, so peaks at re-entrant corners and supports depend on the mesh.
2. The root is taken **where a value is read**: at the nodes for the files and the range, at the
   point itself for a probe, at the quadrature points for the mean of a region.

So it is never negative, and it is right where the stress passes through zero, such as the neutral axis of a
beam. Versions up to 1.6 projected the root itself, which has a kink there: with P2 elements the value could
come out negative. Between the nodes a viewer draws straight lines, or the polynomial of the element, so in the
cells crossed by the zero a picture reads a little high; a probe does not.

The option `stress_field` (both physics) chooses those elements:

```yaml
physics:
  solid:
    type: solid_mechanics
    options: {stress_field: discontinuous}   # continuous (default) | discontinuous
```

`discontinuous` projects the components of the stress (with a hyperelastic model, also
written as `cauchy_stress_<ij>`, and the `out_of_plane_stretch`) onto discontinuous Lagrange
elements of one degree less than the displacement's: DG0 (one value per cell) for
P1, DG1 for P2, the space in which the stress of linear elasticity lives on
straight-sided cells. The field then keeps the jump of the stress between two
materials (and between cells): read the value of each region up to the
interface. XDMF holds a DG1 field as its value at each cell's midpoint (the VTX
file at its own degree, ADR 0019). The pressure of the mixed form is its P1
unknown and stays continuous.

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

With `damped: true`, the Rayleigh damping $\mathbf{C} = a_M \mathbf{M} + b_K \mathbf{K}$ is used
(ADR 0051). It keeps the undamped modes, so no quadratic problem has to be solved: each
$\omega$ gives $\lambda^2 + (a_M + b_K \omega^2) \lambda + \omega^2 = 0$ for the motion
$\boldsymbol{\phi}\, e^{\lambda t}$, with the ratio $\zeta = a_M / (2 \omega) + b_K \omega / 2$ and the
damped frequency $\omega \sqrt{1 - \zeta^2} / (2 \pi)$. Verified against the quadratic solver on
the same matrices, in 2D and 3D (`test_solid_rayleigh_modes.py`). About a prestress,
$\mathbf{C} = a_M \mathbf{M} + b_K \mathbf{K}_0$ keeps the stiffness $\mathbf{K}_0$ of the unloaded body, as
in transient steps, and with $b_K \ne 0$ the quadratic problem is solved. Verified on a beam with
an axial load $P$, whose sine modes give
$\lambda^2 + (a_M + b_K \omega_0^2) \lambda + \omega_0^2 (1 - P / P_{cr}) = 0$, below and above the
buckling load (`test_solid_prestress.py`).

### Participation factors and effective modal mass

For a uniform motion of the supports along the coordinate direction $d$, with
$\mathbf{r}_d$ the rigid translation (1 on component $d$, 0 on the others), the mode
$\boldsymbol{\phi}$, $\boldsymbol{\phi}^T \mathbf{M} \boldsymbol{\phi} = 1$, has

$$
\Gamma_d = \boldsymbol{\phi}^T \mathbf{M} \mathbf{r}_d , \qquad
m_d = \Gamma_d^2 ,
$$

the participation factor (√kg) and the effective mass (kg; per metre of depth on
plane 2D models). $\mathbf{M}$ is the matrix of the eigenproblem, without the
constrained degrees of freedom. Its modes are a basis, so over all of them
$\sum m_d = \mathbf{r}_d^T \mathbf{M} \mathbf{r}_d$: the mass of the body less the
share the finite elements assign to the constrained degrees of freedom. That share
falls with the mesh size. With repeated frequencies only the sum of $m_d$ over the eigenspace is defined. On
axisymmetric models only $d = z$ is a rigid translation.

## Linear buckling

A `buckling` step (ADR 0051) after a stationary step solves
$\mathbf{K} \boldsymbol{\phi} = -\lambda \mathbf{K}_\sigma \boldsymbol{\phi}$, where
$\mathbf{K}_\sigma$ is the geometric (initial-stress) stiffness of the stress
$\boldsymbol{\sigma}_0$ of the stationary solution,

$$
k_\sigma(\mathbf{u}, \mathbf{v}) = \int_\Omega \boldsymbol{\sigma}_0 :
(\nabla \mathbf{u}^T \nabla \mathbf{v}) \, dx ,
$$

the second variation of the Green–Lagrange strain under $\boldsymbol{\sigma}_0$ (3×3
gradients: zero out of plane, the hoop term $u_r / r$ on axisymmetric models). The
loads of the stationary step times $\lambda$ buckle the body. The problem is solved
as $\mathbf{K}_\sigma \boldsymbol{\phi} = \mu \mathbf{K} \boldsymbol{\phi}$,
$\mu = -1/\lambda$, with $\mathbf{K}$ positive definite. The initial-displacement
stiffness (the terms linear in the prebuckling displacement gradient) is left out,
as in the classical linear buckling analysis; the verification checks that the
Saint Venant–Kirchhoff tangent minus $\mathbf{K}$, that term and
$\mathbf{K}_\sigma$ is of second order in the prestrain. With
`pressure_direction: follows_surface`, the default here (ADR 0081), a pressure turns with the surface, and $\mathbf{K}_\sigma$ gains the
derivative of its work,

$$
k_p(\mathbf{u}, \mathbf{v}) = \int_\Gamma p \left[ (\nabla \cdot \mathbf{u}) \, \mathbf{n} -
(\nabla \mathbf{u})^T \mathbf{n} \right] \cdot \mathbf{v} \, ds ,
$$

which is symmetric for a uniform pressure on a closed surface, or on one whose edges are held or on planes of symmetry; the run
refuses the others. In plane stress the change of the thickness is left out. With `fixed` the load keeps its
direction and $k_p$ is left out. Prestressed modes have the same default and the same refusals. In a thin ring pressed from outside the coefficient of $E' I / R^3$ is 3 with the first (Lévy
1884; Timoshenko and Gere, *Theory of Elastic Stability*, 7.3) and 4 with the second. The first is found to $-0.19$,
$-0.048$ and $-0.012$ % for walls of 1/25, 1/50 and 1/100 of the radius (`test_solid_following_pressure.py`).
The square of a frequency of the ring falls in a straight line with the pressure, to zero at these loads: ADR 0081 has the
formula and the check.

Euler columns (plane
stress, P2, $L/h = 50$): fixed–free $-2.8 \times 10^{-4}$ from
$\pi^2 EI / (4 L^2)$ (shear), pinned–pinned within $3.4 \times 10^{-3}$ of
$\pi^2 EI / L^2$.

Plates under uniaxial compression ($\nu = 0.3$, P2, `test_solid_plate_buckling.py`) approach
the classical formula $N = k \pi^2 D / b^2$, $D = E h^3 / (12 (1 - \nu^2))$, from below as they
get thinner: a wide strip supported on its loaded edges (plane strain, $k = 1$) $-1.3$, $-0.53$
and $-0.23$ % at $L/h = 25$, 50 and 100; a square plate supported on its four edges (3D,
$k = 4$) $-5.5$ and $-2.8$ % at $b/h = 25$ and 50, which extrapolates to $k = 3.998$ for a thin
plate.

## Elastodynamics

With `dynamics: dynamic`, a transient step solves
$\mathbf{M} \ddot{\mathbf{u}} + \mathbf{C} \dot{\mathbf{u}} + \mathbf{K} \mathbf{u} =
\mathbf{F}(t)$ by generalized-α (ADR 0028), with Rayleigh damping
$\mathbf{C} = a_M \mathbf{M} + b_K \mathbf{K}$. The displacement and the velocity start
at rest unless `initial` gives them (whole or by component, `velocity_x`; constants or
expressions in space). The manifest lists the kinetic and strain energies, the work of the
loads and of the supports that move and the energy the damping took out, which balance exactly
with $\rho_\infty = 1$. With `thermal_expansion` the solid is a dynamic member of the coupled
loop (thermal shock).

The hyperelastic models (`saint_venant_kirchhoff`, `neo_hookean`; 3D, plane strain, plane
stress, axisymmetric) are solved with inertia too: each step of generalized-α is solved by
Newton's method on
$\mathbf{M} \mathbf{a}_{n+1-\alpha_m} + \mathbf{C} \mathbf{v}_{n+1-\alpha_f} +
\mathbf{R}(\mathbf{u}_{n+1-\alpha_f}) = \mathbf{0}$ (generalized midpoint). With
$\rho_\infty = 1$ the internal force of the step is instead a discrete gradient of the
strain energy, $\mathbf{F}_m \bar{\mathbf{S}}$ with the second Piola-Kirchhoff stress
averaged along the straight path from $\mathbf{C}_n$ to $\mathbf{C}_{n+1}$ (Gonzalez 2000;
for Saint Venant-Kirchhoff the energy-momentum method of Simo and Tarnow 1992), which
conserves the energy of a free body to Newton's tolerance (for neo-Hookean, up to the
quadrature of that average, three points: 6e-7 of the work in a block pressed in 10 steps): the
plain midpoint rule does not, and on a large-amplitude swinging cantilever its energy grew
every period until it blew up. The manifest's `strain_J` is then $\int \psi \, dX$ and its
entry says `nonlinear: true` and `energy_conserving`. Rayleigh stiffness damping uses the
tangent stiffness of the undeformed body. In a coupled group (`thermal_expansion`) the step is
the same, with the temperature of the same instant as the displacement; the thermal strain is
then a load, whose work `work_J` counts, and `strain_J` is of the whole deformation.

### The mixed form with inertia

With `formulation: mixed` the pressure has no inertia. A step balances the forces at the
generalized midpoint, the pressure weighted as the displacement, and imposes the constraint at
its end, so that the volume does not drift:

$$
\mathbf{M} \mathbf{a}_{n+1-\alpha_m} + \mathbf{A}(\mathbf{u}_{n+1-\alpha_f}) +
\mathbf{B}^T \mathbf{p}_{n+1-\alpha_f} = \mathbf{F}, \qquad
\mathbf{B} \mathbf{u}_{n+1} + \mathbf{C} \mathbf{p}_{n+1} = \mathbf{g}_{n+1},
$$

$\mathbf{C}$ the mass matrix of the pressure over $K$, zero at $\nu = 0.5$. The initial pressure is
found with the initial acceleration, and an initial displacement or velocity whose volume does
not fit the constraint (interpolated on the mesh, for instance) is corrected first. Both use
$\tau^2 = \beta \Delta t^2$ to weigh the two cases: pressure waves that the step resolves, where
the values given stay, and those it does not, up to incompressible. The
correction of the displacement is weighed by the mass and by the stiffness, so that a stiff part
held by a soft one is not strained by it (ADR 0037, note of 2027-01-01).

Displacement and pressure are of second order for any $\nu$ up to 0.5
(`test_solid_mixed_dynamics.py`). The energies count $p^2 / (2 K)$ and balance as above.

- **Start of a motion.** Where the volume prescribed starts to change with an acceleration (a
  support that moves, a body that heats), the pressure of the first steps is off by an amount that
  falls slowly with the step, or not at all in a coupled group. It is damped by
  $\rho_\infty < 1$ in some tens of steps at 0.8, fewer at 0.5. The normal stresses and the
  reaction forces of those steps are off with it; the displacement and the von Mises stress are
  not. Measured at $\nu = 0.5$ and 0.8, of the largest value: pressure 16, 8 and 4 % with 20, 40
  and 80 steps in a support that moves, 19 % with each in a body that heats; reaction force up to
  4 %. Steps that follow the pressure waves across the body have no such error ($\nu = 0.3$ in the
  same bodies). `omphys validate` warns of it, and the manifest says it in its notes.
- **$\rho_\infty = 1$** damps nothing: where the constraint changes in time, the pressure
  alternates from step to step by an amount that does not fall with the step, while the
  displacement stays right. It is refused with a prescribed displacement that changes in time,
  with `incompressible_neo_hookean` and with `thermal_expansion`.
- Stiffness-proportional damping ($b_K$) is refused; the mass-proportional one is taken.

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
- **Thermal expansion**: with the coupling `thermal_expansion`, see
  [Thermal expansion of a hyperelastic solid](#thermal-expansion-of-a-hyperelastic-solid).
- **Dynamics** (`dynamics: dynamic`): see [Elastodynamics](#elastodynamics).
- **Natural modes and buckling** (ADR 0051): about the solution of an earlier step,
  with `prestress: previous` (the tangent `K_T(u₀)` as stiffness) or a `buckling` step
  (`K = K_T(0)`, `K_σ = K_T(u₀) − K_T(0)`); see the model file reference.
- **Not available** (refused with a message): natural modes of a hyperelastic solid
  without prestress, and an eigenvalue step with a pressure on a surface with a free edge
  (non-symmetric tangent). Incompressible materials: see
  the next section.

### Hyperelastic plane stress (thin plates)

`solid_mechanics_plane_stress` takes the option too, with `linear_elastic`,
`saint_venant_kirchhoff` and `neo_hookean`:

```yaml
physics:
  plate:
    type: solid_mechanics_plane_stress
    options: {material_model: neo_hookean}
```

The plate's deformation gradient is
$\mathbf{F} = \operatorname{diag}(\mathbf{F}_2, \lambda_3)$: the in-plane
$\mathbf{F}_2 = \mathbf{I} + \nabla \mathbf{u}$ and the out-of-plane stretch
$\lambda_3$, the ratio of the deformed to the reference thickness. The plate is free
on its faces, so $S_{33} = 0$ at every point; that condition gives $\lambda_3$ from
$\mathbf{F}_2$ and the unknown stays the 2D displacement. With
$\mathbf{C}_2 = \mathbf{F}_2^T \mathbf{F}_2$, $\mathbf{E}_2 = (\mathbf{C}_2 -
\mathbf{I})/2$, $J_2 = \det \mathbf{F}_2$ and the 3D $\lambda$, $\mu$:

| `material_model` | $S_{33} = 0$ gives | In-plane $\mathbf{P}_2$ |
| --- | --- | --- |
| `saint_venant_kirchhoff` | $\lambda_3^2 = 1 - \dfrac{\lambda}{\lambda + 2 \mu} (\operatorname{tr} \mathbf{C}_2 - 2)$ | $\mathbf{F}_2 (\lambda^* \operatorname{tr} \mathbf{E}_2 \mathbf{I} + 2 \mu \mathbf{E}_2)$, $\lambda^* = \dfrac{2 \lambda \mu}{\lambda + 2 \mu}$ |
| `neo_hookean` | $\mu (\lambda_3^2 - 1) + \lambda \ln (J_2 \lambda_3) = 0$ | $\mu (\mathbf{F}_2 - \lambda_3^2 \mathbf{F}_2^{-T})$ |

Saint Venant-Kirchhoff is then the 2D law with the $\lambda^*$ of linear plane
stress. The neo-Hookean condition has no elementary closed form; in
$y = \ln \lambda_3^2$ it reads $h(y) = \mu (e^y - 1) + \tfrac{\lambda}{2} y + \lambda
\ln J_2 = 0$, with $h$ convex and increasing, so Newton's method from the
small-strain root $y_0 = -2 \lambda \ln J_2 / (\lambda + 2 \mu)$ converges
monotonically. Six steps are written into the UFL expression of the stress (a
local Newton iteration, evaluated at every quadrature point); they reach
round-off for $0.2 \le J_2 \le 10$ and $0 \le \nu \le 0.499$. The global Newton's
method differentiates that expression, $\lambda_3$ included, so its Jacobian is the
consistent tangent.

Loads are per unit of reference area of the edge (reference thickness 1 m) and
reference area of the plate, as in plane strain; the follower `pressure` acts on
the deformed edge, whose area $J \mathbf{F}^{-T} \mathbf{N}$ carries $\lambda_3$.
Outputs: the Cauchy `von_mises_stress`, `cauchy_stress_xx`, `_yy`, `_xy` ($\sigma_{zz}
= 0$) and the derived field `out_of_plane_stretch` ($\lambda_3$, dimensionless). The
plane stress hypothesis needs a thin plate and in-plane loads; Saint Venant-Kirchhoff
needs $\lambda_3^2 > 0$ (moderate strains), as for its other uses.

### Thermal expansion of a hyperelastic solid

With the coupling `thermal_expansion` (module `omphys-multiphysics`), a hyperelastic
solid (`neo_hookean` or `saint_venant_kirchhoff`, in 3D, plane strain, plane stress
and axisymmetric) takes the thermal strain by the **multiplicative split** of the
deformation gradient (Lu and Pister 1975; Holzapfel, *Nonlinear Solid Mechanics*,
2000, §6.10; Vujošević and Lubarda 2002):

$$
\mathbf{F} = \mathbf{F}_e \, \mathbf{F}_\theta, \qquad
\mathbf{F}_\theta = (1 + \alpha \, (T - T_{ref})) \, \mathbf{I} .
$$

$\mathbf{F}_\theta$ is the stress-free thermal stretch; only the elastic part
$\mathbf{F}_e$ stores energy, $J_\theta \psi(\mathbf{F}_e)$ per unit of reference
volume, so

$$
\mathbf{P} = J_\theta \, \mathbf{P}_e(\mathbf{F} \mathbf{F}_\theta^{-1}) \,
\mathbf{F}_\theta^{-T}, \qquad
\boldsymbol{\sigma} = J^{-1} \mathbf{P} \mathbf{F}^T = J_e^{-1} \mathbf{P}_e \mathbf{F}_e^T ,
$$

with $\mathbf{P}_e$ the model's stress (tables above). The stretch is the **linear**
law $1 + \alpha \Delta T$ (not $e^{\alpha \Delta T}$ nor $J_\theta^{1/3}$ of a
volumetric law): with the secant coefficient $\alpha$ (constant or tabulated in $T$,
as in linear thermal stress) it is the definition of $\alpha$, $\Delta L / L_0 =
\alpha \Delta T$, so a free body stretches by $1 + \alpha \Delta T$ exactly and,
for small strains, the result is that of linear thermal stress. In plane strain
$F_{zz} = 1$ while $F_{\theta,zz} = 1 + \alpha \Delta T$ (the thickness is held);
in plane stress $S_{33} = 0$ is solved for the elastic thickness stretch of
$\mathbf{F}_{e2} = \mathbf{F}_2 / (1 + \alpha \Delta T)$ and the written
`out_of_plane_stretch` is $(1 + \alpha \Delta T)$ times it. The Cauchy stresses, the
von Mises stress and the reactions include the thermal stretch; Newton's Jacobian
is again UFL's derivative (in a monolithic coupling, also with respect to the
temperature). One `thermal_expansion` coupling per hyperelastic solid; the mixed
form `incompressible_neo_hookean` takes the same split (next section).

## Nearly incompressible and incompressible solids (mixed form)

As $\nu \to 0.5$ (rubber, soft tissue, metals in plastic flow) the bulk modulus
$K = E / (3 (1 - 2 \nu))$ grows without bound and the displacement-only form
**locks**: the discrete displacement cannot be nearly divergence-free without
freezing, P1 elements far more than P2. The option `formulation: mixed`
(ADR 0037) makes the pressure an unknown of its own:

```yaml
physics:
  solid:
    type: solid_mechanics
    options: {material_model: incompressible_neo_hookean, formulation: mixed}   # or linear_elastic
    discretization: {degree: 2}     # Taylor-Hood: displacement P2, pressure P1
```

The displacement $\mathbf{u}$ (vector P2) and the pressure $p$ (P1, Pa) are
Taylor-Hood elements, which satisfy the inf-sup (LBB) condition: the error does
not depend on $\nu$. The material may then have $\nu = 0.5$ exactly. With
$\mu = E / (2 (1 + \nu))$ and the bulk compliance $1/K = 3 (1 - 2 \nu) / E$ (zero at
$\nu = 0.5$), for all test functions $(\mathbf{v}, q)$:

- **`linear_elastic`** (Herrmann's form; the same material as the displacement
  form, $\boldsymbol{\sigma} = 2 \mu \operatorname{dev} \boldsymbol{\varepsilon} - p
  \mathbf{I}$, $p = -K \operatorname{tr} \boldsymbol{\varepsilon}$):

  $$
  \int_\Omega 2 \mu \operatorname{dev} \boldsymbol{\varepsilon}(\mathbf{u}) :
  \boldsymbol{\varepsilon}(\mathbf{v}) - p \operatorname{tr}
  \boldsymbol{\varepsilon}(\mathbf{v}) \, dx = L(\mathbf{v}), \qquad
  -\int_\Omega q \left(\operatorname{tr} \boldsymbol{\varepsilon}(\mathbf{u}) +
  \frac{p}{K}\right) dx = 0 ,
  $$

  with the 3x3 strain ($\varepsilon_{zz} = 0$ in plane strain, the hoop strain
  $u_r / r$ when axisymmetric).
- **`incompressible_neo_hookean`** (uncoupled neo-Hookean, Simo-Taylor), for
  rubber-like solids: $\psi = \tfrac{\mu}{2} (\bar I_1 - 3) + \tfrac{K}{2} (J - 1)^2$,
  $\bar I_1 = J^{-2/3} I_1$, in the perturbed Lagrangian form (total Lagrangian, as
  above):

  $$
  \int_{\Omega_0} \left(\mathbf{P}_{iso} - p J \mathbf{F}^{-T}\right) : \nabla \mathbf{v}
  \, dX = \text{loads}(\mathbf{v}), \qquad
  -\int_{\Omega_0} q \left(J - 1 + \frac{p}{K}\right) dX = 0 ,
  \qquad \mathbf{P}_{iso} = \mu J^{-2/3} \left(\mathbf{F} - \tfrac{I_1}{3}
  \mathbf{F}^{-T}\right).
  $$

  At $\nu = 0.5$ the constraint is $J = 1$ exactly. The Cauchy stress is
  $\boldsymbol{\sigma} = J^{-1} \mathbf{P}_{iso} \mathbf{F}^T - p \mathbf{I}$ (the first
  term is deviatoric), so $p = -K (J - 1)$ is its pressure. For small strains it is
  the linear form above. Newton's method uses the exact Jacobian of both
  equations; loads and load increments as for the other hyperelastic models.

**Thermal expansion** (coupling [`thermal_expansion`](multiphysics.md)). With
`linear_elastic`, the elastic strain is $\boldsymbol{\varepsilon} - \alpha \Delta T \,
\mathbf{I}$, whose deviator is that of $\boldsymbol{\varepsilon}$, so the temperature enters the second equation alone:

$$
-\int_\Omega q \left(\operatorname{tr} \boldsymbol{\varepsilon}(\mathbf{u}) +
\frac{p}{K} - 3 \alpha \Delta T\right) dx = 0 ,
$$

and at $\nu = 0.5$ the volume follows the temperature, $\nabla \cdot \mathbf{u} = 3 \alpha
\Delta T$, whatever the stress.

`incompressible_neo_hookean` takes the split of the other hyperelastic models (above),
$\mathbf{F} = \mathbf{F}_e \mathbf{F}_\theta$ with $\mathbf{F}_\theta = (1 + \alpha \Delta T)
\mathbf{I}$ and $J_\theta = (1 + \alpha \Delta T)^3$. Its energy per unit of reference volume is
$J_\theta \, [\tfrac{\mu}{2} (\bar I_1(\mathbf{F}_e) - 3) - p (J_e - 1) - p^2 / (2 K)]$ (Kadapa
et al. 2021, for growth and with $p$ of the opposite sign), hence

$$
\mathbf{P} = J_\theta \, \mathbf{P}_{iso}(\mathbf{F}_e) \, \mathbf{F}_\theta^{-T}
- p J \mathbf{F}^{-T}, \qquad
-\int_{\Omega_0} q \left(J - J_\theta \left(1 - \frac{p}{K}\right)\right) dX = 0 .
$$

At $\nu = 0.5$, $J = J_\theta$. The strain measure is that of `neo_hookean`; the two laws are
not the same, so below $\nu = 0.5$ their stresses agree to first order in the strain only.

The temperature may come from an earlier step, the same step or a
group in which it depends on the displacement, segregated or monolithic. In a monolithic one
the forces and the volumes of the solid are judged apart, each against its own terms, and
Newton's method takes full steps for every physics of the group.

The pressure is **positive in compression** (minus the mean normal stress) and is
written as the derived field `pressure` (the P1 unknown itself), next to
`von_mises_stress` (and, for the neo-Hookean, `cauchy_stress_<ij>`); the reactions
are those of the momentum equations. Pressure needs no boundary condition: a
traction or free boundary fixes its level.

**Pressure level of an enclosed body.** At $\nu = 0.5$, a body with the normal
displacement prescribed on its whole boundary (`fixed`, rollers, symmetry planes or given
displacements) feels no uniform pressure: the displacement is unique, the pressure is
known up to a constant. The run finds this from the assembled equations, gives the
pressure with **zero mean over the body** (its reference volume; the solid of revolution
on axisymmetric models) and says so in a note, printed and kept in `manifest.json`. The
normal stresses and the reaction forces on the enclosing boundaries follow from that
choice, so only their differences have a physical meaning; the displacement and the von
Mises stress do not depend on it. The pressure also enters the geometric stiffness, hence
the frequencies with `prestress: previous` and the load factors of `linear_elastic` do
depend on it.

- Each separate body has its own constant; the note names the regions when only some of
  them are enclosed.
- The level is determined, and nothing is changed, when part of the boundary is free or
  loaded, or when any region of the body is compressible ($\nu < 0.5$).
- The prescribed displacements must keep the volume enclosed: $\int_\Gamma \mathbf{u} \cdot
  \mathbf{n} \, ds = 0$ for `linear_elastic`, $\int_\Omega (J - 1) \, dX = 0$ for
  `incompressible_neo_hookean` (a square stretched by $\lambda$ must shorten to
  $1/\lambda$, not to $2 - \lambda$). Otherwise there is no solution, and the run stops
  with the change of volume, in a transient step with the instant too. What the
  interpolation of the values leaves, below 0.1 % of the volume moved, is spread
  uniformly over the body.
- With thermal expansion the volume given must be that of the heated material,
  $\int_\Gamma \mathbf{u} \cdot \mathbf{n} \, ds = \int_\Omega 3 \alpha \Delta T \, dx$: a body
  held all around cannot be heated, and the run says by how much the volumes differ. For
  `incompressible_neo_hookean` the condition is $\int_\Omega (J - J_\theta) \, dX = 0$. In a
  coupled group the final temperature decides: the first iterations may not fit.
- With elastic constants that read a field of the same group, whether the level is free is
  decided at the start of that field and confirmed with its solution. The run stops where
  $\nu$ reaches 0.5, or leaves it, on the way, and where $E$ is zero at the start.

- **Choosing.** Use `mixed` from $\nu \approx 0.45$ up, and always at
  $\nu = 0.5$; the pressure adds about 12 % to the unknowns of P2 displacement in
  2D (4 % in 3D), and the matrix is a saddle point (direct solver by default). `incompressible_neo_hookean` for rubber at large strains; the compressible
  `neo_hookean` stays for moderate $\nu$.
- **Natural modes and buckling** (ADR 0051). The pressure has neither inertia nor
  geometric stiffness: the matrices are
  $\begin{pmatrix} \mathbf{K}_{uu} & \mathbf{B}^T \\ \mathbf{B} & -\mathbf{C} \end{pmatrix}$
  against $\mathbf{M}$ or $\mathbf{K}_\sigma$ in the displacement block and zero elsewhere.
  The pressure unknowns (and, at $\nu = 0.5$, the volume-changing displacements) give
  eigenvalues at infinity, which the shift-and-invert of the solver sends to zero, away
  from the modes sought. The geometric stiffness uses
  $\boldsymbol\sigma = 2\mu\,\mathrm{dev}\,\boldsymbol\varepsilon - p\mathbf{I}$. In a
  buckling step the indefinite $\mathbf{K}$ is still positive on the vectors
  $\mathbf{K}^{-1}\mathbf{K}_\sigma\mathbf{x}$ the solver works with. The tangent of
  `incompressible_neo_hookean` also changes in its pressure terms (the cofactor of
  $\mathbf{F}$), so both matrices of its buckling step are indefinite and the step solves a
  general eigenproblem, whose real eigenvalues are the load factors. Modes hold the displacement only. Where the
  constant pressure is undetermined (above), these steps set it to zero at one node of each
  body concerned; the modes do not depend on that node.
- **Load increments.** Newton starts from the prescribed values on the boundary,
  with the interior still at the previous state; a P2 cell next to a boundary moved
  by more than about a third of its size starts inverted ($J < 0$, where
  $J^{-2/3}$ is undefined). Apply large displacements in increments (a transient
  step with a load growing with `t`). The same goes for a temperature: with a side fixed,
  $\alpha \Delta T$ from $-0.2$ to $0.6$ was solved in one step, $0.8$ and $-0.6$ in a ramp.
- **Not available yet** (refused with a message): `formulation: mixed` with
  `saint_venant_kirchhoff` or `neo_hookean`, with degree 1 (P1-P1 is not stable),
  in a monolithic group with inertia, with a flow or with a linear solver other than `direct`,
  periodic constraints and contact interfaces; plane stress (no locking there:
  $\sigma_{zz} = 0$ frees the thickness).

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
- **Modes under a loaded roller** (`test_solid_loaded_modes.py`), 3D and axisymmetric: one end
  prescribes the tangential displacement and carries an axial compression $\sigma$, a uniform
  stress whose geometric stiffness moves $\rho \omega^2$ by $\sum_j \sigma_{jj} k_j^2$, so the modes
  have exact solutions of the continuum, and the errors of the eigenvalues fall as $h^{2p}$:
  - prestressed frequencies of a box between sliding walls (standing elastic waves) and of a
    cylinder in a smooth sleeve ($J_1(q R) = 0$, with the hoop term), first three:
    P1 1.9–2.3, P2 4.0–4.2, to $3 \times 10^{-5}$ or better in $\omega^2$ (P2);
  - buckling of a thick plate ($h/L = 0.3$, 3D), whose critical stress is $\rho c^2$ of the
    antisymmetric Rayleigh–Lamb wave of the same wave number, and of a thick tube
    ($r_i/r_o = 0.8$, axisymmetric), the same with the Pochhammer–Chree wave: first factor P1
    2.1 and 2.0, P2 4.8 and 4.0, to $8 \times 10^{-5}$ and $3 \times 10^{-6}$ (P2).
- **Buckling of `incompressible_neo_hookean`** (`test_solid_rubber_buckling.py`), P2-P1,
  $\nu = 0.5$:
  - block in plane strain ($H/L = 0.4$, $L$ half a wave length) about half of the critical
    strain (13 %), against the exact solution of the extrapolated problem, itself 1 at the
    critical state of Biot (1965): factor 2.224872, error 2.1e-6 with 760 cells, rate 4.0; in
    3D 2.7e-4;
  - thick tube, axisymmetric ($r_i/r_o = 0.9$), about the critical state (7.0 %): the factor is 1
    to 1.8e-6, rate 4.7;
  - slender column, small strains: 0.6 % from the displacement form of `neo_hookean` at
    $\nu = 0.49$, 1.4 % from `linear_elastic` in the mixed form.
- **Modal mass** (`test_solid_modal_mass.py`), through `omphys run`:
  - all the modes of small P1 meshes (clamped, free, prestressed, axisymmetric, 3D): the
    effective masses sum to the free mass within $10^{-11}$;
  - fixed–free axial bar, first mode against $8/\pi^2$ of the mass: rates 2.00 (P1) and
    3.98 (P2), as the eigenvalues;
  - cantilever, plane stress, P2, $L/h = 50$: 61.306, 18.843, 6.482 and 3.317 % of the mass
    against 61.308, 18.830, 6.473 and 3.309 % (Euler-Bernoulli); ten bending modes add up to
    96.03 % (95.95 %);
  - square section, 3D, $L/h = 20$: the first pair adds up to 61.22 % in each transverse
    direction, the second to 18.92 %;
  - free plate: the three rigid modes carry the whole mass, the elastic ones less than
    $10^{-20}$ of it.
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
- **Hyperelastic dynamics** (`test_solid_hyperelastic_dynamics.py`):
  - MMS in time, homogeneous large deformation `u = sin(ωt) G x` (P1 exact in space):
    L2 rates 2.03 (neo-Hookean), 2.07 (Saint Venant-Kirchhoff) with ρ∞ = 1 (discrete
    gradient and midpoint), 2.06 with ρ∞ = 0.5;
  - MMS in space, large displacement growing linearly in time: plane strain P1 1.98–2.02,
    P2 2.97, 3D P1 1.98;
  - fixed–fixed bar at small amplitude: as the linear one (1.76e-3 of the amplitude over a
    period at T/100), energies at the start within 1e-7 of the linear closed forms;
  - cantilever swinging its tip about 0.2 m, 20 periods at T/40: energy within 1.9e-13
    of its start (the midpoint rule's grew 6.3 % in 20 periods at T/80 and blew up at T/40).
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

- **Hyperelastic plane stress** (`test_solid_hyperelastic_plane_stress.py`):
  - manufactured large in-plane displacement (that of plane strain), with the test's
    own stress in weak form ($\int \mathbf{P}(\mathbf{u}_e) : \nabla \mathbf{v}$, so its
    iteration is not differentiated in space): the in-plane block of the 3D
    $\mathbf{P}$, $\lambda_3$ from its own iteration on $S_{33} = 0$ in $\lambda_3$ (not
    in $\ln \lambda_3^2$) or the Saint Venant-Kirchhoff closed form; 4 load increments; L2 rates neo-Hookean P1 1.98,
    P2 2.97; Saint Venant-Kirchhoff P1 1.96, P2 2.97;
  - uniaxial tension of a thin plate on rollers (P1, homogeneous, so exact):
    $P_{22} = P_{33} = 0$ is the 3D uniaxial state, so the lateral stretch and
    $\lambda_3$ are both the 3D lateral stretch; displacement, reaction $P_{11} W$,
    `out_of_plane_stretch`, Cauchy $\sigma_{11}$ and von Mises against the closed form to
    1e-9 or better, neo-Hookean at 1.5 (one step) and 0.7 (10 increments), Saint
    Venant-Kirchhoff at 1.5 and 0.85; both at 1.5 by a dead traction $P_{11}$ and a
    follower pressure $-\sigma_{11}$ (on the edge thinned by $\lambda_3$);
  - small strains (steel cantilever, P2): both models give the linear plane stress
    displacements and von Mises stress (deflection within 3e-6 relative, von Mises peak within 1.3e-5; the small axial displacement differs by 1e-10 m, the shortening of the rotation), $\lambda_3 = 1$ within 1e-5.

- **Modes of the mixed form** (`test_solid_mixed_modes.py`, ADR 0051), serial and
  `mpirun -n 2`: incompressible square with sliding sides, shear waves
  $\omega^2 = \pi^2 (m^2 + n^2) \mu / \rho$, eight modes with their copies and none
  spurious, within 0.12 % at $h = 0.1$, first one at rate 3.8 (the same at
  $\nu = 0.4999$, where P1 displacement gives 1.49 times the first $\omega^2$); the cube
  likewise; the square held on every side against the published first Stokes eigenvalue
  52.344691168 (2.9e-4 high at $h = 0.1$); at $\nu = 0.3$ the modes and load factors of the
  displacement form; a fixed-free column at $\nu = 0.5$ within 0.3 % of Euler's load.
- **Mixed u-p form** (`test_solid_incompressible.py`, ADR 0037), serial and
  `mpirun -n 2`:
  - manufactured solutions (Taylor-Hood P2-P1, a divergence-free displacement and a
    smooth pressure, body force, traction and the constraint's source of the test's
    own stress), L2 rates of the displacement and the pressure, meshes 1/8, 1/16,
    1/32 (3D 1/3, 1/6, 1/12):

    | Case | $\nu$ | u | p |
    | --- | --- | --- | --- |
    | linear, plane strain | 0.4999 / 0.5 | 2.96 | 2.26 |
    | linear, axisymmetric | 0.4999 / 0.5 | 2.97 | 2.10 |
    | linear, 3D | 0.5 | 2.98 | 2.51 |
    | incompressible neo-Hookean, plane strain (strains up to ~0.25, 4 increments) | 0.5 / 0.4999 | 2.96 | 2.28 |
    | incompressible neo-Hookean, axisymmetric | 0.5 | 2.98 | 2.18 |

    The pressure converges at rate 2 or a little faster on these meshes.
  - **Locking**, the same divergence-free displacement (the exact solution for every
    $\nu$), plane strain: P1 displacement-only, L2 errors 1.10e-2, 2.83e-3, 7.51e-4
    (rate 1.93) at $\nu = 0.3$ but 1.19e-1, 1.32e-1, 5.50e-2 (rate 0.56) at
    $\nu = 0.4999$, 11 to 73 times worse; Taylor-Hood 3.16e-4, 4.18e-5, 5.21e-6 (rate
    2.96) at $\nu = 0.3$, 0.4999 and 0.5 alike (within 0.2 %).
  - Lamé's cylinder (axisymmetric, plane strain along z, P2-P1, 5 mm cells): error of
    $u_r(r_1)$ 1.0e-6 to 1.1e-6, of the von Mises stress at the bore 2.5e-4 and of the uniform
    pressure $-p_i r_1^2 / (r_2^2 - r_1^2)$ below 1.1e-4, at $\nu$ = 0.3, 0.4999 and 0.5; the
    radial force $p \, 2 \pi r_1 H$ exact.
  - Uniaxial stretch of the incompressible neo-Hookean ($\nu = 0.5$) on rollers, 3D,
    plane strain and axisymmetric, at stretches 1.1 (one step), 1.5 and 0.7 (10
    increments): lateral stretch $\lambda^{-1/2}$ ($1/\lambda$ in plane strain), the
    reaction $\mu (\lambda - \lambda^{-2}) A_0$ ($\mu (\lambda - \lambda^{-3})$ in plane
    strain), Cauchy $\sigma_{11}$, von Mises and the pressure $-\sigma_{11}/3$
    ($-(\sigma_{11} + \sigma_{33})/3$ in plane strain), all to 1e-8 or better.
- **Mixed form in a monolithic group** (`test_solid_mixed_monolithic.py`), serial and
  `mpirun -n 2`: the solid expands with the temperature and the heat source reads the
  displacement.
  - Manufactured solution in plane strain, P2-P1 with a P2 temperature, meshes 1/4, 1/8 and 1/16,
    L2 rates at $\nu$ = 0.3, 0.4999 and 0.5: temperature 2.96, displacement 3.00 to 3.01, pressure
    2.03 to 2.09. Axisymmetric, $\nu$ = 0.4999 and 0.5: 2.95, 3.02 and 2.10. In 3D, $\nu$ = 0.5,
    meshes 1/3 and 1/6: 3.24, 2.65 and 1.93.
  - A good conductor cooled on its sides, a scalar equation for its temperature: the rise (67 K,
    and 70 K for `incompressible_neo_hookean`) within 3e-6.
  - The fields of the converged segregated loop within 3e-11 (relative L2) in 15 cases: $\nu$ from
    0.3 to 0.5, axisymmetric, 3D, `incompressible_neo_hookean`, radiation, a stiffness that reads
    the temperature, Joule heating as a third physics, Euler, Crank-Nicolson and adaptive steps,
    state variables (implicit, explicit, the highest temperature reached). The enclosed body too, in
    2 iterations against 22, and in time.
  - Bars held between rollers at $\nu$ = 0.5, two of them in one group and one in 3D, against their
    closed form: displacement within 1.2e-4, pressure within 2.5e-3 (meshes of 0.05 m).
  - A body at its reference temperature does not move (1e-18 m), and a rise of 1e-8 K expands it as
    in the loop, within 2e-6.
- **Pressure level of an enclosed incompressible body** (`test_solid_pressure_level.py`),
  serial and `mpirun -n 2`, $\nu = 0.5$, $\mu$ = 1 Pa:
  - fixed unit square with a manufactured displacement and $p = y \cos \pi x$ (zero mean):
    root mean square error of $p$ at 25 points 6.8e-3, 1.2e-3 and 3.3e-4 Pa on unrelated
    meshes of 0.2, 0.1 and 0.05 m; before, its mean was about 112, -7 and 7 Pa there;
  - uniform body force on rollers, $\mathbf{u} = 0$ and $p$ linear with zero mean, exact to
    1e-8 on any mesh: linear and neo-Hookean, plane strain, 3D, axisymmetric, three
    separate bodies (two of them enclosed) and, to the order of the geometry, a curved
    mesh; with a free side $p = 0$ there;
  - prescribed displacements that keep the volume or not, at each instant of a transient
    step too; natural frequencies of three separate bodies together against each alone.
- **The same with elastic constants that read a field** (`test_solid_pressure_level_coupled.py`),
  serial and `mpirun -n 2`: a stiffness proportional to the temperature or to an electric
  potential, and a ratio that is 0.5 only at 0 K, segregated and monolithic, stationary and
  transient: displacement and pressure within 1e-6 of those of separate steps.
- **Two materials** (`test_solid_multimaterial.py`), serial and `mpirun -n 2`, Gmsh
  meshes of two regions:
  - Bar of two materials in series (steel-like $E_1$ = 200 GPa, $\nu_1$ = 0.3 and
    $E_2$ = 70 GPa, $\nu_2 = \nu_1 E_2 / E_1$, so the contraction is compatible)
    under a tension $s$, plane stress, 3D and axisymmetric, displacement P1 and
    mixed P2-P1: end displacement $s (L_1/E_1 + L_2/E_2)$, interface displacement
    $s L_1 / E_1$, contraction, reaction $-s A$ and von Mises $s$ to 1e-9, mixed
    pressure $-s/3$ to 1e-8.
  - Two layers in parallel (same $\nu$, $E$ = 1 and 3 MPa), stretched together in
    plane strain: reaction $-(P_{11}^{(1)} H_1 + P_{11}^{(2)} H_2)$ and the lateral
    contraction to 1e-9, linear (stretch 1.001), neo-Hookean and Saint
    Venant-Kirchhoff (stretch 1.3).
  - The same layers with `stress_field: discontinuous`: the range of the von Mises
    stress (and of the Cauchy $\sigma_{11}$, $\sigma_{33}$ of the hyperelastic models)
    is exactly the two layers' values, to 1e-12 (linear P1 and P2, neo-Hookean and
    Saint Venant-Kirchhoff P1); the continuous projection of the same runs overshoots
    both by about 13 % (linear P1: 594 to 3306 Pa for 977 and 2930 Pa).
- **Buckling, large strains and motion against another program** (`test_solid_open_reference.py`):
  sixteen cases against NGSolve and exact or published answers, coarse here and refined by hand
  ([README](https://github.com/janioanselmo/Omphys/blob/main/benchmarks/validation/solid_open_reference/README.md)).
- **Stiffness that follows the temperature** (`test_stiffness_of_temperature.py` in
  `omphys-multiphysics`), $E$ from 200 to 80 GPa and $\nu$ from 0.2 to 0.4 between 300 K and 500 K:
  bar between supports with $T$ linear, against $\int dx / E$ in closed form, 2e-8 (in the same step
  and after it); bar softening under a load at every instant of a transient step, 1e-9; slab
  held in its plane, against quadrature, 5e-6 in the reaction (3D and plane strain); thick
  cylinder, against the radial equation integrated by Runge-Kutta, 6e-8 in the axial force,
  5e-7 in the outer displacement and 5e-5 at the bore (1e-5 with half the mesh size); MMS with
  $E(T)$, $\nu(T)$ and the thermal strain, L2 rates 1.99 (P1) and 3.04 (P2) in plane strain and plane
  stress. $E(T(x))$ gives the displacement, modes and buckling load of the same $E(x)$.
- **Elastic interfaces** (`test_solid_elastic_interface.py`):
  - two bars in series, pulled and pushed, in plane strain, plane stress, axisymmetric and 3D,
    and turned by 30 degrees: $\delta = F (L_1/(E_1 A) + 1/(k_n A) + L_2/(E_2 A))$ to
    $10^{-9}$, as the forces through the joint; pure shear, $\delta = \tau (L_1/G_1 + 1/k_t +
    L_2/G_2)$, to $10^{-9}$;
  - manufactured displacement that jumps in both components, different $E$, $\nu$ on each side
    and $k_n \ne k_t$: L2 rates 2.03 (P1) and 3.05 (P2);
  - with $k$ from $10^{13}$ to $10^{16}$ N/m³ the solution goes to that of perfect contact as
    $1/k$ (1.1e-2 to 1.1e-5);
  - the reactions balance the loads and the two sides of the joint take opposite forces, to
    $10^{-8}$; the stress of blocks side by side is each one's own up to the interface;
  - with `thermal_expansion` (`omphys-multiphysics`, `test_thermal_expansion_joint.py`):
    two bars of different $\alpha$ and $E$ between fixed supports, heated evenly (plane stress,
    plane strain, 3D), force and jump of the formula above to $10^{-7}$ or better; free expansion
    without stress ($10^{-8}$ of the restrained one); heat through a `thermal_contact` on the
    same interface (a jump of about 13 K), force and displacements on both sides to $10^{-7}$ and
    the stress at the interface that of each side's own temperature; manufactured temperature and
    displacement that both jump: L2 rates of the displacement 2.03 (P1) and 3.06 (P2);
  - in time, without inertia: bars in series under a load, and with a $k_n$, that vary in time, exact
    at every instant to $10^{-9}$, with fixed and adaptive steps; bars heated evenly in time, or
    from one end, force of the formula above with the mean temperatures of each instant to
    $10^{-8}$; the end of a long transient step is the stationary solution to $10^{-8}$;
    manufactured solution, L2 rates of the displacement: in space 2.02 (P1) and 2.96 (P2), in
    time 0.96 (backward Euler) and 1.83 (Crank-Nicolson; 2.25 for the temperature);
  - an axisymmetric joint with its normal along the axis (to $10^{-8}$) and along the radius (a
    ring glued around a cylinder, Lamé, to $10^{-4}$ in the force); two joints in one model, to
    $10^{-7}$.
- **Hyperelastic thermal expansion** (`test_solid_hyperelastic_eigenstrain.py`;
  coupled runs in `omphys-multiphysics`, `test_thermal_expansion_hyperelastic.py`),
  serial and `mpirun -n 2`:
  - manufactured large displacement with a given thermal strain $s(\mathbf{x}) =
    \alpha \Delta T$ from 0.05 to 0.2, through the couplings' extension point, body
    force and traction of the test's own $\mathbf{P} = J_\theta \mathbf{P}_e
    \mathbf{F}_\theta^{-T}$; L2 rates: neo-Hookean plane strain P1 1.98, P2 2.97; plane stress P1 1.98, P2 2.96; 3D P1 1.89, P2 2.93; axisymmetric P1 2.03, P2 3.08; Saint Venant-Kirchhoff plane strain P1 1.99, P2 2.96, plane stress P1 1.98;
  - free expansion of a rubber-like block ($E$ = 1 MPa, $\alpha \Delta T$ = 0.1) on
    rollers, heat transfer coupled, both strategies, neo-Hookean and Saint
    Venant-Kirchhoff: stretch $1.1$ and no stress to round-off in 3D, plane stress
    (`out_of_plane_stretch` 1.1) and axisymmetric; in plane strain the in-plane stretch
    (1.13154 neo-Hookean, 1.12827 Saint Venant-Kirchhoff) and $\sigma_{zz}$ of the
    closed form to 1e-13;
  - bar held at both ends, sides free (3D): lateral stretch, Cauchy $\sigma_{11}$
    (−92 645.5 Pa neo-Hookean, −74 983.9 Pa Saint Venant-Kirchhoff), von Mises and the
    reactions $P_{11} A_0$ against the closed form to 1e-13;
  - thick cylinder with the logarithmic temperature (steel, strains ~1e-3,
    neo-Hookean P2): $u_r$ within 8.7e-4 of the linear closed form.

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
solid.von_mises_stress: 10508.5 to 1.20822e+06 Pa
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

Example of the mixed form: `examples/solid/rubber_pad` (a bonded rubber disc
compressed by 10 %, incompressible neo-Hookean, axisymmetric; see its README).

## References

- S. P. Timoshenko, J. N. Goodier, *Theory of Elasticity*, 3rd ed., McGraw-Hill,
  1970, §28 (thick-walled cylinder, Lamé) and §21 (bending of a cantilever).
- T. J. R. Hughes, *The Finite Element Method: Linear Static and Dynamic Finite
  Element Analysis*, Dover, 2000, chapters 2 and 4 (weak form, locking).
- L. R. Herrmann, "Elasticity equations for incompressible and nearly
  incompressible materials by a variational theorem", *AIAA J.* 3(10):1896–1900,
  1965. <https://doi.org/10.2514/3.3277>
- J. C. Simo, R. L. Taylor, K. S. Pister, "Variational and projection methods for
  the volume constraint in finite deformation elasto-plasticity", *Comput. Methods
  Appl. Mech. Eng.* 51:177–208, 1985. <https://doi.org/10.1016/0045-7825(85)90033-7>
- D. Boffi, F. Brezzi, M. Fortin, *Mixed Finite Element Methods and Applications*,
  Springer, 2013, chapter 8. <https://doi.org/10.1007/978-3-642-36519-5>
- C. Kadapa, Z. Li, M. Hossain, J. Wang, "On the advantages of mixed formulation and
  higher-order elements for computational morphoelasticity", *J. Mech. Phys. Solids*
  148:104289, 2021. <https://doi.org/10.1016/j.jmps.2020.104289>
- A. N. Gent, P. B. Lindley, "The compression of bonded rubber blocks", *Proc. Inst.
  Mech. Eng.* 173(1):111–122, 1959.
