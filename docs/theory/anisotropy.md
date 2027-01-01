# Anisotropic material properties

Shared by several modules (ADR 0048, RF-08). This page states what an anisotropic
property is in Omphys, how the model file places it, what changes in the weak
forms and in the boundary conditions, and how it was verified. The model file
syntax is in the
[reference](../reference/model-materials.md#anisotropic-material-properties); a worked
case is in [Model an anisotropic material](../how-to/model-an-anisotropic-material.md).
Everything here follows the code:

- tensors, orientations and checks (pure Python): `core/src/omphys/domain/materials/tensor.py`;
- the UFL tensor of a region-wise material (`material_tensor_field`,
  `material_tensor_expression`, `along`): `core/src/omphys/infrastructure/fenicsx/context.py`;
- weak forms: the `formulation.py` of each module (heat, electric, species; bioheat
  and Joule heating reuse them).

## Property tensors

Many materials conduct differently along different directions: a fibre ply along
its fibres, a printed circuit board along its copper layers, muscle along its
fibres, a crystal along its axes. For a transport law of the form

$$
\mathbf{q} = -\mathbf{K} \nabla u ,
$$

the scalar coefficient $k$ becomes a second-order tensor $\mathbf{K}$, a $d \times d$
matrix in the model's coordinates ($d$ the dimension of the gradient). The flux is
then in general not parallel to the gradient. The physics declares which of its
properties may be a tensor; the core offers the mechanism only:

| Physics | Property | Unknown $u$ | Flux | SI unit |
| --- | --- | --- | --- | --- |
| `heat_transfer`, `bioheat` | `thermal_conductivity` | $T$ | $-\mathbf{K}\nabla T$ (heat flux) | W/(m·K) |
| `electric_currents` (and the Joule role) | `electrical_conductivity` | $V$ | $-\boldsymbol{\sigma}\nabla V$ (current density) | S/m |
| `electric_currents` (electroquasistatic), `electrostatics` | `relative_permittivity` | $V$ | $-\varepsilon_0 \boldsymbol{\varepsilon}_r \nabla V$ (displacement) | 1 |
| `species_transport` | `diffusivity` | $c$ | $-\mathbf{D}\nabla c$ (diffusive flux) | m²/s |

Any other property refuses a tensor at validation. A scalar $k$ is the tensor
$k\mathbf{I}$, and the forms built from it are exactly the isotropic ones, so models
without tensors give the same results as before.

### Symmetric and positive definite

Omphys accepts **symmetric** tensors only, $K_{ij} = K_{ji}$: by Onsager's reciprocal
relations this holds for conduction and diffusion without a magnetic field or
rotation. A full `tensor` is refused when
$|K_{ij} - K_{ji}| > 10^{-12} \max |K|$, naming the entry; it is never symmetrised
silently. Hall-type (non-symmetric) tensors are out of scope.

The tensor must also be **positive definite** (or semi-definite, where the scalar
property may be zero): $\boldsymbol{\xi} \cdot \mathbf{K} \boldsymbol{\xi} > 0$ for
every direction $\boldsymbol{\xi} \ne 0$, so that the flux never runs up the
gradient and the dissipation $\nabla u \cdot \mathbf{K} \nabla u$ is non-negative.
`omphys validate` computes the eigenvalues of a constant tensor in closed form (no
numerical library in the domain) and checks them against the bounds of the scalar
property: $> 0$ where the scalar minimum is exclusive, $\ge 0$ where it is inclusive
(a direction of zero conductivity is then allowed). For the `principal` form each
principal value is checked as a scalar would be: constants and tables against the
bounds, expressions not (as for scalars).

## Coordinate systems and rotation

A symmetric tensor has $d$ real eigenvalues $k_1, \dots, k_d$ (the **principal
values**) and orthonormal eigenvectors $\mathbf{e}_1, \dots, \mathbf{e}_d$ (the
**principal or local axes**). With $\mathbf{R} = [\mathbf{e}_1 \, \cdots \,
\mathbf{e}_d]$, the rotation whose columns are the local axes written in the
model's coordinates,

$$
\mathbf{K} = \mathbf{R} \, \operatorname{diag}(k_1, \dots, k_d) \, \mathbf{R}^{\mathsf{T}} .
$$

The model file gives $\mathbf{K}$ in one of two ways:

- **`tensor`**: the matrix itself, in the model's axes (2 × 2 in plane 2D, 3 × 3 in
  3D), constants only. Suited to measured or tabulated crystal data.
- **`principal`**: the $d$ principal values, each a scalar property in any of its
  forms (a quantity, `value`, `table`, `expression`), with an **`orientation`** that
  places the local axes. Suited to a material whose data come in its own axes
  (fibre and transverse), and the only form a library file may use: where the
  material sits is the model's business, so two plies of one library material are
  two `materials:` entries with different orientations.

`orientation` is a key of the material entry (it applies to all its `principal`
properties) or of one property (which then overrides it). Without it the local axes
are the model's axes: $\mathbf{R} = \mathbf{I}$, an orthotropic material aligned with
$x, y(, z)$.

**2D and axisymmetric:** `{angle: θ}`, axis 1 rotated counter-clockwise from the first
coordinate ($x$ or $r$) towards the second ($y$ or $z$):

$$
\mathbf{R} = \begin{pmatrix} \cos\theta & -\sin\theta \\ \sin\theta & \cos\theta \end{pmatrix},
\qquad
\mathbf{K} = \begin{pmatrix}
k_1 \cos^2\theta + k_2 \sin^2\theta & (k_1 - k_2) \sin\theta \cos\theta \\
(k_1 - k_2) \sin\theta \cos\theta & k_1 \sin^2\theta + k_2 \cos^2\theta
\end{pmatrix}.
$$

**3D, by axes** (recommended): `{axes: {e1: [...], e2: [...]}}`, two direction vectors
in the model's coordinates, normalised by the code, with $\mathbf{e}_3 = \mathbf{e}_1
\times \mathbf{e}_2$. Constant axes must be orthogonal within $10^{-8}$ rad; a
non-orthogonal pair is an input error and is not corrected.

**3D, by angles:** `{angles: [α, β, γ]}`, intrinsic rotations about $z$, then the new
$y$, then the new $x$ (Z-Y′-X″, "yaw, pitch, roll"):

$$
\mathbf{R} = \mathbf{R}_z(\alpha) \, \mathbf{R}_y(\beta) \, \mathbf{R}_x(\gamma),
$$

with the usual right-handed rotation matrices about each axis. Angles take any pint
angle unit (`deg`, `rad`); a number without one is refused, and an expression is in rad.

**Varying orientation.** Angles and axis components may be expressions of the
coordinates and parameters (a fibre field, a winding), never of a field, a variable
or `t`: the orientation is assembled once. The solver builds $\mathbf{R}$ in UFL,
normalising the axes at every quadrature point; keeping varying axes orthogonal is
the model's responsibility (a run note says so).

A small complete model with a full tensor: a square of a crystal whose axes are not
those of the model, held at two temperatures on opposite sides.

```yaml
schema_version: 2
name: crystal_square
description: A full conductivity tensor given in the model's axes.

geometry:
  space: 2d
  regions: [sample]
  boundaries: [hot, cold]
  source:
    primitive: rectangle
    size: [10 mm, 10 mm]
    sides: {hot: xmin, cold: xmax}

mesh:
  max_size: 0.5 mm

materials:
  crystal:
    regions: sample
    properties:                       # illustrative values
      thermal_conductivity:
        tensor:
          - ["12 W/(m*K)", "3 W/(m*K)"]
          - ["3 W/(m*K)", "8 W/(m*K)"]

physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 60 degC}
      - {type: temperature, boundaries: cold, temperature: 20 degC}

studies:
  main:
    steps: [{type: stationary}]
```

Its eigenvalues are $10 \pm \sqrt{13}$ W/(m·K), both positive. The same material by
principal values would be `principal: ["13.61 W/(m*K)", "6.39 W/(m*K)"]` with
`orientation: {angle: 28.15 deg}`. In 3D the orientation fragments read:

```yaml
orientation: {axes: {e1: [1, 1, 0], e2: [0, 0, 1]}}         # fibres along x = y, axis 2 along z
orientation: {angles: [30 deg, 20 deg, 10 deg]}             # Z-Y'-X''
orientation: {axes: {e1: ["-y", "x", 0], e2: [0, 0, 1]}}    # fibres wound around the z axis
```

## Strong and weak form

With a tensor the conservation law of each physics keeps its shape; only the flux
changes. For heat,

$$
\rho c_p \frac{\partial T}{\partial t} - \nabla \cdot (\mathbf{K} \nabla T) = Q
\quad \text{in } \Omega ,
$$

and likewise $-\nabla \cdot (\boldsymbol{\sigma} \nabla V) = 0$,
$-\nabla \cdot (\varepsilon_0 \boldsymbol{\varepsilon}_r \nabla V) = \rho_v$ and
$\partial_t c + \nabla \cdot (\mathbf{u} c - \mathbf{D} \nabla c) = R$. Multiplying by
a test function $v$ and integrating by parts,

$$
\int_\Omega (\mathbf{K} \nabla T) \cdot \nabla v \, dx
- \int_{\partial\Omega} (\mathbf{K} \nabla T \cdot \mathbf{n}) \, v \, ds
= \int_\Omega Q \, v \, dx
\quad \left(- \int_\Omega \rho c_p \frac{\partial T}{\partial t} v \, dx\right),
$$

so every term $\int k \nabla u \cdot \nabla v \, dx$ of the isotropic page becomes
$\int (\mathbf{K} \nabla u) \cdot \nabla v \, dx$ (`ufl.inner(ufl.dot(K, grad(u)),
grad(v))`), in the bilinear form $a$ or, when a principal value reads the own field,
in the residual solved by Newton's method (the rule of ADR 0045 for scalars). The
form is symmetric because $\mathbf{K}$ is, and coercive because $\mathbf{K}$ is
positive definite: with eigenvalues between $\lambda_{\min} > 0$ and
$\lambda_{\max}$,

$$
\lambda_{\min} |\nabla v|^2 \le \nabla v \cdot \mathbf{K} \nabla v \le
\lambda_{\max} |\nabla v|^2 ,
$$

so the existence, uniqueness and convergence rates of the isotropic problem carry
over, with constants that grow with the anisotropy ratio
$\lambda_{\max}/\lambda_{\min}$. Strong anisotropy (ratios of $10^3$ and more)
therefore needs finer meshes, best aligned with the principal axes.

In the solver a constant tensor is a cell-wise constant (DG0, $d \times d$) field
built region by region, a scalar region giving $k\mathbf{I}$; regions with a scalar
and regions with a tensor may be mixed. A varying orientation or a principal value
that is a table or an expression is evaluated at the quadrature points.

### Stabilisation along the velocity

With advection (heat, species) the SUPG parameter needs one diffusivity per cell. It
uses the value along the velocity $\mathbf{u}$,

$$
k_{\mathbf{u}} = \frac{\mathbf{u} \cdot \mathbf{K} \mathbf{u}}{|\mathbf{u}|^2}
\qquad (\operatorname{tr}\mathbf{K}/d \text{ where } \mathbf{u} = 0),
$$

which is $k$ for a scalar and the exact value for a flow along a principal axis.

## Boundary conditions and interfaces

The natural boundary term is the **normal component of the flux**,
$\mathbf{K} \nabla u \cdot \mathbf{n}$, not $k \, \partial u / \partial n$:

| Condition | Isotropic | Anisotropic |
| --- | --- | --- |
| prescribed inward flux $q$ | $k \nabla T \cdot \mathbf{n} = q$ | $\mathbf{K} \nabla T \cdot \mathbf{n} = q$ |
| insulation (no condition) | $\partial T / \partial n = 0$ | $\mathbf{K} \nabla T \cdot \mathbf{n} = 0$ |
| convection, radiation | $k \nabla T \cdot \mathbf{n} = h (T_\infty - T)$, … | $\mathbf{K} \nabla T \cdot \mathbf{n} = h (T_\infty - T)$, … |
| fixed value | $T = T_D$ | $T = T_D$ (unchanged) |

The conditions keep their parameters and their model file form: only the operator
on the left changes, and it comes from the weak form without any extra term. The
consequence to keep in mind is the insulated face. With off-diagonal terms,
$\mathbf{K} \nabla T \cdot \mathbf{n} = 0$ is **not** $\partial T / \partial n = 0$: on
a face $y = 0$ it reads $K_{yx} \partial_x T + K_{yy} \partial_y T = 0$, so the
isotherms meet an insulated face at an angle and heat runs along the fibres to it.
A plane of symmetry of the geometry is a plane of symmetry of the solution only when
it is also one of the material (a principal plane); otherwise cutting the model in
half and insulating the cut gives a different problem
(`modules/heat/tests/integration/test_heat_anisotropic_symmetry.py` compares the full and
the half model in both situations).

Conversely, a fixed-value face along which the field varies carries a **cross
flux**: on a face $y = 0$ held at $T = T_0 + G x$, $\partial_x T = G$ and the normal
flux contains $K_{yx} G$, even if $T$ does not change across the face.

Robin, contact-resistance and thin-layer conditions remain scalar (a transfer
coefficient per unit area). **Interfaces** between regions without a condition keep
continuity of the field and of the normal flux,
$(\mathbf{K} \nabla u)^+ \cdot \mathbf{n}^+ + (\mathbf{K} \nabla u)^- \cdot
\mathbf{n}^- = 0$, also between a scalar region and a tensor one; the tangential
gradient is continuous, the normal one jumps.

### Boundary flows and the corner convention

The flow through a named boundary is the consistent (residual) reaction, as for a
scalar property: it needs no change, since it is computed from the weak form, and it
closes the balance to round-off. The split of the reaction of a node shared by two
fixed boundaries is a convention (half to each); with anisotropy both faces of a
corner often carry flux (the cross flux above), so that split shows as a first-order
error in $h$ in each face's flow while the total stays exact. The author decided on
12/12/2026 to keep this convention and document it; it is described, with the
numbers of the rotated slab, in `core/src/omphys/infrastructure/fenicsx/reaction.py`,
under "Shared edges and corners" in [Run a model](../how-to/run-a-model.md), and in
[Heat transfer: nodes shared by boundaries](heat-transfer.md#nodes-shared-by-boundaries).

## Axisymmetric models

On a `2d_axisymmetric` model the components are in $(r, z, \theta)$ and the field
does not depend on $\theta$, so $\nabla u = (\partial_r u, \partial_z u, 0)$.

- A `tensor` is 2 × 2 in $(r, z)$, or 3 × 3 in $(r, z, \theta)$ with
  $K_{r\theta} = K_{z\theta} = 0$; $K_{\theta\theta}$ multiplies
  $\partial_\theta u = 0$, so it does not enter the solution and is only recorded.
  Non-zero $K_{r\theta}$ or $K_{z\theta}$ (helical anisotropy, a wound fibre) would
  give a $\theta$-flux that does not change $u$; it is refused for now (ADR 0048,
  open question 3).
- `principal` takes two values in the $(r, z)$ plane with `{angle: θ}` from $r$
  towards $z$, or three values, the third along $\theta$.

The divergence of $\mathbf{q} = -\mathbf{K}\nabla u$ in cylindrical coordinates,
without $\theta$ dependence, is

$$
\nabla \cdot \mathbf{q} = \frac{1}{r} \frac{\partial (r q_r)}{\partial r}
+ \frac{\partial q_z}{\partial z}
= \frac{\partial q_r}{\partial r} + \frac{\partial q_z}{\partial z} + \frac{q_r}{r},
$$

with $q_r = -(K_{rr} \partial_r u + K_{rz} \partial_z u)$. The weak form is the plane
one with the measure $2\pi r \, dx$ (and $2\pi r \, ds$), exactly as for a scalar;
the term $q_r / r$ appears only in the strong residual used by SUPG. On the axis the
weight $r$ vanishes and no condition is imposed there.

A complete axisymmetric model: a tube wall whose fibres lie in the $(r, z)$ plane at
60° from $r$.

```yaml
schema_version: 2
name: wound_tube_wall
description: An axisymmetric wall with fibres at 60 degrees from r in the (r, z) plane.

geometry:
  space: 2d_axisymmetric
  regions: [wall]
  boundaries: [inner, outer]
  source:
    primitive: rectangle
    origin: [10 mm, 0 mm]
    size: [5 mm, 20 mm]
    sides: {inner: xmin, outer: xmax}

mesh:
  max_size: 0.5 mm

materials:
  composite:
    regions: wall
    orientation: {angle: 60 deg}      # axis 1 from r towards z
    properties:                       # illustrative values
      thermal_conductivity:
        principal: ["5 W/(m*K)", "0.6 W/(m*K)", "0.6 W/(m*K)"]   # along, across, hoop

physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: inner, temperature: 80 degC}
      - {type: convection, boundaries: outer,
         heat_transfer_coefficient: 25 W/(m^2*K), external_temperature: 20 degC}

studies:
  main:
    steps: [{type: stationary}]
```

## Derived fields and couplings

Derived fluxes use the tensor and may point at an angle to the gradient, which is
the expected physics: the heat flux $-\mathbf{K}\nabla T$, the current density
$\mathbf{J} = -\boldsymbol{\sigma}\nabla V$, the electric displacement
$\mathbf{D} = \varepsilon_0 \boldsymbol{\varepsilon}_r \mathbf{E}$ (and the energy
density $\mathbf{E} \cdot \mathbf{D} / 2$), the diffusive flux $-\mathbf{D}\nabla c$.
Joule heating becomes

$$
Q_J = \mathbf{E} \cdot \boldsymbol{\sigma} \mathbf{E} = \nabla V \cdot \boldsymbol{\sigma} \nabla V \ge 0,
$$

equal to $\sigma |\nabla V|^2$ for a scalar; the SAR of the bioheat module uses the
same product. The run manifest lists each tensor property under
`anisotropic_materials`, as given and, for constant principal values, as the global
matrix in SI (`matrix_si`).

## Verification

Rates are the L2 and H1 rates of the finest mesh pair; the property is in the model
file, not in Python. Tests run serial and with `mpirun -n 2` in CI.

**Method of manufactured solutions** (PR #259, the EQS row PR #269):

| Case | L2 P1 | L2 P2 | H1 P1 | H1 P2 |
| --- | --- | --- | --- | --- |
| heat 2D, principal (10, 1) rotated 30° | 1.84 | 3.14 | 1.05 | 2.09 |
| heat 3D, principal (10, 3, 1), angles 30°/20°/10° | 2.37 | 3.27 | 1.08 | 2.13 |
| heat 2D, angle varying in space + $k_1(T)$ table (Newton) | 1.86 | 3.14 | 1.05 | 2.09 |
| heat axisymmetric, full $(r, z)$ tensor with off-diagonal terms | 2.11 | 3.13 | 1.06 | 2.07 |
| electric currents 2D, full $\boldsymbol{\sigma}$ | 2.01 | 3.13 | 1.04 | 2.07 |
| electric currents 3D, full $\boldsymbol{\sigma}$ | 2.47 | 3.28 | 1.09 | 2.13 |
| electrostatics 2D, $\boldsymbol{\varepsilon}_r$ principal rotated 20° | 1.94 | 3.14 | 1.04 | 2.08 |
| species 2D, $\mathbf{D}$ rotated 40° with advection, SUPG off / on | 2.05 / 2.09 | 3.13 / 3.13 | | |
| electroquasistatic 2D, full $\boldsymbol{\sigma}$ + $\boldsymbol{\varepsilon}_r$ rotated 20° | 1.98 | 3.05 | | |
| electroquasistatic axisymmetric, same | 2.08 | 2.99 | | |

The derived current density and displacement converge at order $p$ (P1 0.89–1.10,
P2 1.86–2.17).

**Closed-form solutions:**

- *Orthotropic plate* $\operatorname{diag}(k_x, k_y)$ with $T = \sin(\pi x/a)$ on one
  side: $T = \sin(\pi x / a) \sinh(\pi \sqrt{k_x/k_y}\, y / a) / \sinh(\pi
  \sqrt{k_x/k_y}\, b / a)$; L2 rates 2.34 (P1) and 3.15 (P2). The same plate rotated
  by 30° (mesh and `orientation`) gives the same errors to about $10^{-12}$
  relative.
- *Rotated slab* (P1, through `omphys run`): $T = T_0 + G x$ is exact to $10^{-9}$ at
  the probes, the heat flows are $K_{xx} G H$ through the $x$ faces and
  $K_{yx} G W$ through the $y$ faces (where the normal flux is prescribed) to
  $10^{-9}$.
- *Rotated slab, transient* (PR #269): heated from one face, the erfc solution of a
  semi-infinite solid with diffusivity $K_{xx}/(\rho c_p)$ ($K_{xx}$ is neither
  principal value), the transverse flux prescribed on the $y$ faces; time rates
  0.97 (backward Euler) and 1.96 (Crank-Nicolson).
- *Scalar and tensor regions together* (PR #269): layers in series, a scalar $k_A$
  and a rotated principal $\mathbf{K}$ (10, 1 at 30°), P1 and P2: the piecewise-linear
  temperature is exact to $10^{-9}$ K and the flows through the outer faces and
  through the interface, from each side, to $10^{-9}$.
- *Bioheat* (PR #269): a Pennes slab with fibres at 30° (0.5 / 0.2 W/(m·K)), cosh
  profile with $m^2 = h_v / K_{xx}$: temperature to $10^{-5}$ K on a line, the skin
  and side flows to $10^{-5}$ relative; no code was needed beyond the heat forms.
- *Joule heating*: $V = G x$ and $\boldsymbol{\sigma}$ principal (5, 1) at 30°: the
  Joule power is $\sigma_{xx} G^2 A$ to $10^{-9}$.
- *Corner reactions* (PR #269): the rotated slab held on all four faces, each face's
  flow 6 % to 12 % off on 0.25 m cells and half that on 0.125 m cells, the sum zero
  to $10^{-12}$ (the convention above).

- *Circuit board* ([`examples/thermal/circuit_board`](https://github.com/janioanselmo/Omphys/tree/main/examples/thermal/circuit_board)): an
  orthotropic board, 17.4 W/(m·K) in plane and 0.26 through, heated on a small footprint
  and cooled on both faces, against a double cosine series.
- *±45° laminate* ([`examples/thermal/angle_ply_laminate`](https://github.com/janioanselmo/Omphys/tree/main/examples/thermal/angle_ply_laminate)): one
  material in two orientations; the effective conductivity and the temperature at the free
  edges against the sine series of the edge effect.
- *Cut by symmetry*: with principal axes at 0° or 90° the half model gives the full one and
  the closed form; at 30° it does not.

Unit tests cover the domain checks (symmetry, eigenvalues, bounds, shapes,
orthogonality, rotations) and the validation of the model file forms.

## Not yet

From the open questions of ADR 0048: expressions in the full `tensor` form (a
tensor field); cylindrical and spherical local frames as a shorthand for the `axes`
expressions; helical anisotropy in axisymmetric models; non-symmetric tensors;
elastic (fourth-order) anisotropy of the solid module.

## References

1. J. F. Nye. *Physical Properties of Crystals: Their Representation by Tensors and
   Matrices*. Oxford University Press, 1957. (Second-order property tensors,
   symmetry, principal axes, transformation under rotation.)
2. H. S. Carslaw, J. C. Jaeger. *Conduction of Heat in Solids*, 2nd ed. Oxford
   University Press, 1959. (Conduction in anisotropic solids; the erfc solution of
   the semi-infinite solid.)
3. M. N. Özışık. *Heat Conduction*, 2nd ed. Wiley, 1993. (Heat conduction in
   anisotropic solids.)
4. L. Onsager. Reciprocal relations in irreversible processes. I. *Physical Review*
   37 (1931) 405–426.
5. M. G. Larson, F. Bengzon. *The Finite Element Method: Theory, Implementation, and
   Applications*. Springer, 2013.
