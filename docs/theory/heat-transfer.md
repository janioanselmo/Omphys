# Heat transfer

Module `omphys-heat`, physics type `heat_transfer`. This page states the
equations that the module solves, how they are discretised and what has been
done to verify the implementation. Everything here follows the code:

- declarative interface (unknowns, conditions, properties, units):
  `modules/heat/src/omphys_heat/domain/heat_transfer.py`;
- weak form (FEniCSx): `modules/heat/src/omphys_heat/infrastructure/fenicsx/formulation.py`;
- time scheme: `core/src/omphys/infrastructure/fenicsx/transient.py`;
- Newton's method: `core/src/omphys/infrastructure/fenicsx/nonlinear.py`;
- solution order and starting values: `core/src/omphys/infrastructure/fenicsx/backend.py`.

## Strong form

Heat conduction in a solid body $\Omega \subset \mathbb{R}^d$, $d = 1, 2, 3$,
with boundary $\partial\Omega$ and outward unit normal $\mathbf{n}$:

$$
\rho c_p \frac{\partial T}{\partial t} - \nabla \cdot (k \nabla T) = Q
\quad \text{in } \Omega \times (t_0, t_f],
$$

with $T(\mathbf{x}, t_0) = T_0$ in a transient step. A stationary step drops the
time derivative:

$$
- \nabla \cdot (k \nabla T) = Q \quad \text{in } \Omega .
$$

### Unknown, data and units

All quantities are converted to SI at the boundary of the domain layer (ADR
0005), so a model file may give `200 degC` or `5 mm`; the solver sees K and m.
Temperatures are always absolute: `degC` is converted to K before it enters any
term, which matters for radiation ($T^4$).

| Symbol | Meaning | SI unit | Model file name |
| --- | --- | --- | --- |
| $T$ | temperature (the unknown) | K | `temperature` (field variable) |
| $k$ | thermal conductivity | W/(m·K) | `thermal_conductivity` |
| $\rho$ | density | kg/m³ | `density` |
| $c_p$ | specific heat capacity | J/(kg·K) | `heat_capacity` |
| $Q$ | volumetric heat source | W/m³ | `power_density` (source `heat_source`) |

### Material properties

| Property | Required | Bounds |
| --- | --- | --- |
| `thermal_conductivity` ($k$) | always | $k \ge 0$ |
| `density` ($\rho$) | by transient steps | $\rho \ge 0$ |
| `heat_capacity` ($c_p$) | by transient steps | $c_p \ge 0$ |

`density` and `heat_capacity` are optional for a purely stationary model; they
are flagged `needed_by_transient`, so `omphys validate` reports a material
without them when a transient step solves the physics. In the solver a
constant property is a cell-wise constant (DG0) field built from the material
of each region.

The thermal conductivity may be a table in temperature, $k(T)$, linearly
interpolated between its points and held at the end values outside them
(`extrapolation: constant`; `error` is refused by the solver). Conduction is
then nonlinear: the term $\int_\Omega k(T) \nabla T \cdot \nabla v \, dx$
moves from $a$ into $N$ and Newton's method solves the problem, also in
transient steps. Regions with a constant $k$ may be mixed with tabulated ones.

`density` and `heat_capacity` may be tables in temperature too, with the same
interpolation and extrapolation (ADR 0024). The storage term is then written in
enthalpy form (see "Tabulated density and heat capacity (enthalpy form)"
under the time discretisation below) and each
time step is solved with Newton's method. Constant and tabulated regions may be
mixed, and $\rho$ and $c_p$ may have different table points.

### Boundary conditions

Let $\Gamma_D$, $\Gamma_q$, $\Gamma_h$ and $\Gamma_r$ be the boundaries with
fixed temperature, heat flux, convection and radiation. Boundaries with no
condition are insulated. Convection and radiation may be applied to the same
boundary (their contributions add); a fixed temperature excludes any other
essential condition on that boundary.

| Model file `type` | Kind | Condition | Parameters (SI unit) |
| --- | --- | --- | --- |
| `temperature` | Dirichlet | $T = T_D$ on $\Gamma_D$ | `temperature` (K) |
| `heat_flux` | Neumann | $k \nabla T \cdot \mathbf{n} = q$ on $\Gamma_q$ | `heat_flux` (W/m²) |
| `total_power` | Neumann | $q = P / A$, with $A$ the area of the boundaries given, together | `power` $P$ (W; W/m in plane 2D, W/m² in 1D) |
| `convection` | Robin | $k \nabla T \cdot \mathbf{n} = h (T_\infty - T)$ on $\Gamma_h$ | `heat_transfer_coefficient` $h \ge 0$ (W/(m²·K)), `external_temperature` $T_\infty$ (K) |
| `radiation` | Robin, nonlinear | $k \nabla T \cdot \mathbf{n} = \varepsilon \sigma (T_{amb}^4 - T^4)$ on $\Gamma_r$ | `emissivity` $0 \le \varepsilon \le 1$ (–), `ambient_temperature` $T_{amb}$ (K) |
| (none) | natural | $k \nabla T \cdot \mathbf{n} = 0$ | – |

Sign convention: $q$ is the heat flux **entering** the body (W/m²); a negative
value removes heat. With $-k\nabla T$ the conductive heat flux vector, the
inward flux through the surface is $k \nabla T \cdot \mathbf{n}$, which is what
every row of the table prescribes.
$\sigma = 5.670374419 \times 10^{-8}$ W/(m²·K⁴) is the Stefan–Boltzmann
constant (exact in the 2019 SI).

### Interfaces between regions (ADR 0020)

An interface $\Gamma_I$ between two regions (`geometry.interfaces`, with
`between: [first, second]`) is internal: with no condition the temperature and
the normal heat flux are continuous across it (perfect contact). Three conditions
may be placed on it:

| Model file `type` | Condition on $\Gamma_I$ | Parameters (SI unit) |
| --- | --- | --- |
| `surface_heat_source` | $T$ continuous; $(k \nabla T)^+ \cdot \mathbf{n}^+ + (k \nabla T)^- \cdot \mathbf{n}^- = -q_s$ | `heat_flux` $q_s$ (W/m²), heat deposited per unit area |
| `temperature` | $T = T_D$ on $\Gamma_I$ | `temperature` (K) |
| `thermal_contact` | $-k_a \nabla T_a \cdot \mathbf{n}_a = -k_b \nabla T_b \cdot \mathbf{n}_a = (T_a - T_b)/R_c$ | `contact_resistance` $R_c$ (m²·K/W), > 0 |

Here $\mathbf{n}^\pm$ is the outward normal of each side, so the heat leaving the
interface through both sides is $q_s$ (a heater film, friction). The weak form
gains $\int_{\Gamma_I} q_s \, v \, dS$ on the right-hand side; $v$ is
continuous, so the side does not matter. The `'+'` side of `dS` is the first
region (ordered integration entities): $\mathbf{n}^+$ points from the first
region into the second, whatever side UFL would pick. On axisymmetric models
the weight is $2 \pi r^+$.

With `thermal_contact`, $a$ is the first region and $b$ the second,
$\mathbf{n}_a$ points from $a$ into $b$, and the temperature jumps across
$\Gamma_I$. No continuous space holds a jump, so the regions are grouped into
continuity groups (joined by faces without contact) and each group has its own
temperature $T_g$ in a Lagrange space on its sub-mesh (ADR 0020, J2). Testing
the heat equation of each group with $v_g$ and adding, the flux terms on
$\Gamma_I$ become

$$
\int_{\Gamma_I} h_c \, (T_a - T_b)(v_a - v_b) \, dS, \qquad h_c = 1/R_c,
$$

on the left-hand side, a symmetric positive term: the system is a block system
with the groups' forms on the diagonal and this term coupling them. The heat
flow through $\Gamma_I$ is $\int_{\Gamma_I} h_c (T_a - T_b) \, dS$, from $a$
into $b$; it is what each group's discrete balance exchanges through the
interface, so it closes them exactly. Verification
(`test_heat_contact.py`): a 1D two-layer wall is exact (jump $q R_c$ and flows
to round-off, P1 and P2); a 2D MMS with a jump converges at $p + 1$ in L2 (P1
2.00, P2 3.11) and its interface flow at order $\ge 2p$; a meshed layer of
thickness $d$ and $k = d/R_c$ converges to the contact solution at order 2 in
$d$.

Transient and nonlinear problems with contact use the same block system: the θ
scheme adds each group's mass (or the change of its enthalpy, for a tabulated
heat capacity) on the diagonal, and Newton's method takes the residual of every
group, the coupling included, with the block Jacobian. A contact resistance
that depends on time puts $h_c(t)$ in the residual instead of the matrix.
Verification (`test_heat_contact_transient.py`, serial and `mpirun -n 2`): a
manufactured solution linear in $x$ with a jump $R_c q(t)$ isolates the time
error (backward Euler order 1.00, Crank-Nicolson 2.00, the same through
Newton's method); the copper/steel wall heated from 300 K ends at the stationary
jump (backward Euler, and Crank-Nicolson with adaptive steps); a wall with
$k(T)$, the contact and radiation matches Kirchhoff's transform to round-off
(P1 and P2), and reaches it as a transient with a tabulated $c_p$; two coaxial
shells give the logarithmic profiles and the radial jump
$q' R_c / (2 \pi r_2)$ (P2: $10^{-5}$ relative). The matrix gets
ill-conditioned as $R_c \to 0$ (condition number $\sim 1/R_c$ once
$h_c h / k > 1$); with the direct solver the error stays below $10^{-7}$ K down
to $R_c = 10^{-10}$ m²·K/W on the test wall (see the [model-file reference](../reference/model-physics.md#contact-resistance)).

**Energy of each time step.** Testing group $g$'s equation with $v_g = 1$
(admissible: each group has its own space) gives the discrete balance of the
θ scheme,

$$
\int_g \rho c_p \frac{T_g^{n+1} - T_g^n}{\Delta t} \, dV = \int_g Q \, dV
- \sum \dot Q_{\text{out}}^{n+\theta},
$$

where the flows leaving $g$ (outer faces, consistent, and the contact
$\int h_c (T_a - T_b) \, dS$) are those the manifest reports for the step, at
$t_n + \theta \Delta t$. `test_heat_contact_energy_balance.py` checks it step by
step on a 2D copper square in the corner of an L-shaped steel plate (source,
convection on both, fixed temperature, contact): every step of backward Euler
(P1, P2) and of Crank–Nicolson after its start-up (P2) closes to below
$10^{-9}$ W/m of a 500 W/m source, in each group, serial and `mpirun -n 2`.

**Re-entrant corners.** Where the two faces of a contact meet at a re-entrant
corner of one region (the steel around a copper block), the contact acts on
that region as a flux (Robin) condition, a lower-order term, so near the corner
the temperature has the singular part of an insulated corner,
$r^{\pi/\omega} \cos(\pi \varphi / \omega)$ ($r^{2/3}$ for $\omega = 3\pi/2$),
and uniform meshes converge at order $2\pi/\omega = 4/3$ in $h$ for smooth
functionals, whatever the degree. A mesh graded towards the corner, local size
$h(r) = H r^{1-\mu}$ with $\mu < (\pi/\omega)/p$, keeps $O(H^{-2})$ cells in 2D
and restores the smooth order. Measured with the contact flow of a 2D corner
(`test_heat_contact_graded.py`, reference from P3 on graded meshes), order in
$H$ between $H = 0.05$ and $0.025$ m: P1 uniform 1.85 (pre-asymptotic, falling
towards 4/3), graded ($\mu = 0.5$) 1.99; P2 uniform 1.69, then 1.38 at
$H = 0.0125$ m, graded ($\mu = 0.25$) 3.05, then 3.2, with an error 5700 times
smaller for 3.4 times the unknowns. Omphys takes graded meshes as files
(`geometry.source.mesh`; Gmsh's size fields make them).

**Against an independent reference solution.** A contact conductance
$h_c = 1/R_c$ is the same condition. Cross-checks against an independent
reference solution are run internally; the repository publishes only relative
differences. On the copper block in a steel plate of
`benchmarks/validation/heat_contact_reference` ($R_c = 2 \cdot 10^{-4}$ m²·K/W),
the contact flow of Omphys P2 (2 mm) differs from the reference's finest mesh by
$3.8 \cdot 10^{-6}$ W stationary (the reference's own mesh spread
$8.2 \cdot 10^{-6}$ W) and $10^{-4}$ W at the end of a 300 s transient; the
temperatures and the jump next to the face agree within the reference's spread.
In the reference code the flow from the jump equals the copper balance to
$10^{-11}$ W, while gradient surface integrals still miss it by 0.06 % and
0.28 %, which is why Omphys reports the flow from the jump.

### Volumetric source

A `heat_source` adds $Q$ (W/m³), constant, on the regions it names (all the
regions of the physics when none are named).

### Advection by a given velocity (ADR 0040)

An `advection` source carries the heat with a prescribed velocity $\mathbf{u}$
(m/s), so the equation becomes

$$
\rho c_p \left( \frac{\partial T}{\partial t} + \mathbf{u} \cdot \nabla T \right)
- \nabla \cdot (k \nabla T) = Q .
$$

Its components are named after the coordinates of the space (`velocity_x`,
`velocity_y`, `velocity_z`; `velocity_r`, `velocity_z` on axisymmetric models;
those not given are zero); each may be an expression in space and time or read
another physics' field, never the temperature itself. A flow solver is not
needed where a laminar profile can be written in closed form (Poiseuille, plug flow);
otherwise the components read the velocity of a `laminar_flow` physics, see
[heat and species carried by the flow](laminar-flow.md#heat-and-species-carried-by-the-flow).
At most one per physics; it needs `density` and `heat_capacity` also in
stationary studies, constant or tabulated in another field (not in $T$).

The term is written in the *non-conservative* form
$\int_{\Omega_u} \rho c_p (\mathbf{u} \cdot \nabla T) v \, dx$, so the natural
condition of an outlet without a condition is a zero *conductive* flux,
$-k \nabla T \cdot \mathbf{n} = 0$ (the usual outflow condition of heat transfer
in a fluid), and `heat_flow` stays the conductive flow.

**SUPG.** Where advection dominates (cell Péclet number
$\mathrm{Pe}_h = \rho c_p |\mathbf{u}| h / (2k) > 1$) Galerkin's method oscillates.
The streamline-upwind Petrov-Galerkin method (Brooks and Hughes 1982; Donea and
Huerta 2003, §2.3 and §5.4) adds, on every cell, the strong residual
$r(T) = \rho c_p (\partial_t T + \mathbf{u} \cdot \nabla T) - \nabla \cdot (k \nabla T) - Q$
tested with $\tau \, \mathbf{u} \cdot \nabla v$; $r$ vanishes for the exact
solution, so the method stays consistent (the convergence orders are kept). $Q$ is
all the heat given inside the cells, also by a coupling (`joule_heating`,
`electromagnetic_heating`, `reactions`). The
parameter is that of the 1D optimal scheme, with the element size $h_e = h/p$
and the diffusivity $\alpha = k / (\rho c_p)$:

$$
\tau = s \, \frac{h_e}{2 |\mathbf{u}|} \left( \coth \mathrm{Pe} - \frac{1}{\mathrm{Pe}} \right),
\qquad \mathrm{Pe} = \frac{|\mathbf{u}| h_e}{2 \alpha},
$$

which makes P1 exact at the nodes in 1D for any Péclet number and tends to
$s h_e^2 / (12 \alpha)$ where conduction dominates, so the stabilisation fades
there. `streamline_stabilization` sets $s$ (0 to 2; 1 by default, as in
`species_transport`). In a transient step the mass term gets the same test
function; $\tau$ does not depend on the time step. A velocity that depends on
time multiplies the unknown, so its terms go to Newton's method (one iteration);
in a transient step SUPG is then off by default and refused if asked for. A
conductivity given as an expression of the temperature, the time, a state or a global
variable is taken only without SUPG (`streamline_stabilization: 0`), with a mesh fine
enough for a cell Péclet number below 1; $\tau$ needs a reference value, which a table has. The run
notes the largest cell Péclet number of the advection and whether SUPG is on.
If the velocity or a material reads another field, the number is that of the solved
fields at the end of the step, or, in an `eigenvalue` step, those of the steps before it.

*Decay rates.* In an `eigenvalue` step the terms above, with those of SUPG on both sides,
give a non-symmetric problem, whose rates may be complex
([ADR 0051](../adr/0051-eigenvalue-study.md); "Modes of a field carried by a flow" in the
[model file reference](../reference/model-studies.md#modes-of-a-field-carried-by-a-flow)).

*Quadrature.* All the volume terms share one quadrature degree, those tested with
$v$ and those with $\tau \mathbf{u} \cdot \nabla v$. The method is consistent because
$r(T)$ vanishes for the exact solution, so its parts (transport, diffusion, storage,
sources) must cancel at the same points; integrated with a degree each, they leave
an error that can exceed the discretisation error at high Péclet numbers.
UFL estimates the degree of an integrand by adding up its factors,
and counts every square root, quotient and hyperbolic tangent of $\tau$: $\tau$
alone is estimated at 10 for a velocity linear in space and at 14 for a quadratic
one. But $\tau$ is one smooth function of $\mathbf{u}$, $k$ and $\rho c_p$, so it counts
as UFL counts a single function of such an argument, and the common degree is

$$
q = \max_i q_i + q_\tau, \qquad
q_\tau = \begin{cases} 0 & \text{data constant on each cell} \\
\max(q_{\mathbf{u}}, q_k, q_{\rho c_p}) + 2 & \text{otherwise,} \end{cases}
$$

where $q_i$ is UFL's estimate of the part $i$ of $r$ times $v$ or
$\mathbf{u} \cdot \nabla v$, whichever is larger (and the weight
$2 \pi r$), so sources, tables and expressions count their full degree. For a plane Poiseuille profile it is 8 with P1 and 10 with P2, where UFL
estimates 18 and 20. Curved cells (`mesh.geometric_order: 2`) add the degree of the
Jacobian determinant, 2 in 2D and 3 in 3D, and the field of another physics counts
with the degree of its own `discretization`. Boundary terms keep UFL's degree;
`discretization.quadrature_degree`, when the model gives it, sets all of them.

**Enthalpy flow.** With advection the run also reports, per named boundary,
`enthalpy_flow` $= \int_\Gamma \rho c_p T \, \mathbf{u} \cdot \mathbf{n} \, ds$
(outward, relative to 0 K, in the unit of `heat_flow`). For a divergence-free
velocity, testing the discrete equations with $v = 1$ (the SUPG term vanishes)
gives the energy balance exactly: the sum over the boundaries of `heat_flow`
plus `enthalpy_flow` equals the heat generated. The mixing-cup outlet temperature
follows as $T_{in} + \Delta$ `enthalpy_flow` $/ (\rho c_p \dot V)$.

## Weak form

Let $V = \{ v \in H^1(\Omega) : v = 0 \text{ on } \Gamma_D \}$. Multiplying by
$v \in V$, integrating by parts and inserting the boundary conditions gives, for
the stationary problem, find $T$ with $T = T_D$ on $\Gamma_D$ such that

$$
a(T, v) + N(T; v) = L(v) \quad \forall v \in V,
$$

with the bilinear form $a$, the linear form $L$ and the nonlinear radiation
term $N$:

$$
a(T, v) = \int_\Omega k \nabla T \cdot \nabla v \, dx
+ \sum_{\Gamma_h} \int_{\Gamma_h} h \, T v \, ds ,
$$

$$
L(v) = \int_\Omega Q v \, dx
+ \sum_{\Gamma_q} \int_{\Gamma_q} q v \, ds
+ \sum_{\Gamma_h} \int_{\Gamma_h} h T_\infty v \, ds ,
$$

$$
N(T; v) = \sum_{\Gamma_r} \int_{\Gamma_r} \varepsilon \sigma \left(T^4 - T_{amb}^4\right) v \, ds .
$$

In the code, `HeatFenicsxFormulation.stationary` returns $a$, $L$ and the
Dirichlet conditions (`LinearForms`), and `HeatFenicsxFormulation.nonlinear`
returns $N$ (`NonlinearTerms`), or nothing when the model has no radiation.
The temperature is approximated with continuous Lagrange elements of the
degree the model file chooses, `discretization: {degree: p}` with p = 1 (the
default), 2 or 3 (ADR 0017); `HEAT_FENICSX`, the formulation published in the
`omphys.fenicsx` entry-point group, reads it from the context.

Without radiation the stationary problem is linear and is solved directly
(`LinearProblem`): LU with MUMPS by default (`solver.linear_solver: direct`),
or conjugate gradients with algebraic multigrid (GAMG) for `iterative`. An
advection or a conductivity that depends on the temperature makes the matrix
nonsymmetric, and `iterative` then takes GMRES (ADR 0084).

### Axisymmetric models

On a `2d_axisymmetric` model the mesh is the half-section $(r, z)$, $r \ge 0$,
and the temperature does not depend on the angle. In cylindrical coordinates
the conduction operator is

$$
\nabla \cdot (k \nabla T) = \frac{1}{r} \frac{\partial}{\partial r}\left(r k
\frac{\partial T}{\partial r}\right) + \frac{\partial}{\partial z}\left(k
\frac{\partial T}{\partial z}\right),
$$

and the gradient has the same components as in the plane. Integrating over the
solid of revolution, $dV = 2\pi r \, dr \, dz$ and $dA = 2\pi r \, d\ell$, so
the weak form is the one above with every $dx$ and $ds$ weighed by $2\pi r$.
`FenicsxContext.dx` and `ds` apply that weight, and the formulation needs no
other change. On the axis $r = 0$ the weight vanishes: the natural condition
there is the symmetry condition $\partial T / \partial r = 0$. The factor
$2\pi$ cancels in the solution but keeps integrals (power, heat flow) equal to
those of the full body.

### Mass term

A transient step also needs the bilinear form that multiplies the time
derivative, returned by `HeatFenicsxFormulation.mass`:

$$
m(T, v) = \int_\Omega \rho c_p \, T v \, dx ,
$$

so that the semi-discrete problem reads

$$
m\!\left(\frac{\partial T}{\partial t}, v\right) + a(T, v) + N(T; v) = L(v)
\quad \forall v \in V .
$$

## Time integration: the θ scheme

The time scheme is generic: the backend builds it from $a$, $L$, $m$ (and $N$)
given by the formulation (`ThetaStepper` and `NewtonThetaStepper` in
`transient.py`). The step is divided into instants
$t_0 < t_1 < \dots < t_M = t_f$ with a fixed step $\Delta t$ (`span.step`; see
[Adaptive time step](#adaptive-time-step) for the alternative); the
last interval is shorter when $\Delta t$ does not divide the span, so the
integration ends exactly at $t_f$. One step from $t_n$ to $t_{n+1}$ solves, for
the linear problem,

$$
\frac{m(T^{n+1}, v)}{\Delta t} + \theta\, a(T^{n+1}, v)
= \frac{m(T^n, v)}{\Delta t} - (1 - \theta)\, a(T^n, v)
+ \theta L(v; t_{n+1}) + (1 - \theta) L(v; t_n)
$$

with

| `scheme` | θ | Order in time |
| --- | --- | --- |
| `backward_euler` (default) | 1 | 1 |
| `crank_nicolson` | ½ | 2 |

Since $\Delta t$ and the coefficients of $a$ and $m$ do not change in time, the left-hand matrix is assembled
and factorised once and reused at every step; only the right-hand side is
assembled again (and the matrix once more when the last interval is shorter).
Dirichlet values are imposed at each step through lifting; a fixed temperature
that varies in time is interpolated again at $t_{n+1}$ (and at the end of each
start-up half-step) before the right-hand side is assembled.

With radiation, each step solves the nonlinear residual

$$
F(T^{n+1}; v) =
\frac{m(T^{n+1} - T^n, v)}{\Delta t}
+ \theta \left[ a(T^{n+1}, v) - L(v; t_{n+1}) + N(T^{n+1}; v) \right]
+ (1 - \theta) \left[ a(T^n, v) - L(v; t_n) + N(T^n; v) \right] = 0
$$

with Newton's method (next section), starting from $T^n$.

### Tabulated density and heat capacity (enthalpy form)

With $\rho(T)$ or $c_p(T)$ tabulated, the storage $\rho c_p \, \partial_t T$
is no longer bilinear. Since $\rho(T) c_p(T) \, \partial_t T = \partial_t H(T)$
for the enthalpy per unit volume

$$
H(T) = \int_{T_{ref}}^{T} \rho(s)\, c_p(s) \, ds \quad \text{(J/m³)}, \qquad
T_{ref} = 298.15 \text{ K},
$$

a step of the θ scheme solves (ADR 0024)

$$
F(T^{n+1}; v) =
\frac{1}{\Delta t} \int_\Omega \left[ H(T^{n+1}) - H(T^n) \right] v \, dx
+ \theta \left[ a(T^{n+1}, v) - L(v; t_{n+1}) + N(T^{n+1}; v) \right]
+ (1 - \theta) \left[ a(T^n, v) - L(v; t_n) + N(T^n; v) \right] = 0 .
$$

The storage difference is not θ-weighted; for constant $\rho c_p$ it is exactly
$m(T^{n+1} - T^n, v)/\Delta t$, and models without tables keep the linear path.
$H$ is computed exactly from the tables: on each interval between the union of
the points of both tables, $\rho$ and $c_p$ are linear, their product quadratic
and $H$ cubic; outside the tables the end values are held and $H$ is linear. $H$
is continuous with a continuous derivative ($\rho c_p$), so the Jacobian that UFL
derives, $\frac{1}{\Delta t}\int_\Omega \rho(T) c_p(T)\, \delta T\, v \, dx +
\dots$, is the exact derivative of the residual.

Why this form and not an apparent heat capacity $C(T^*)(T^{n+1} - T^n)$:

- **Conservation.** Tested with $v = 1$ (insulated body) the step gives
  $\int_\Omega H(T^{n+1}) - \int_\Omega H(T^n) = \Delta t \, [\theta (\text{sources} -
  \text{outflows})^{n+1} + (1 - \theta)(\dots)^n]$ to the Newton tolerance, and
  the consistent heat flows of the last step add up to the sources minus the
  storage $\int_\Omega (H(T^{n+1}) - H(T^n)) \, dx / \Delta t$.
- **Latent heat.** A phase change smeared over a narrow peak of $c_p$ is
  accounted for whatever the step: $H$ jumps by the peak's area even if a
  point crosses the peak in one step, where $C(T^*)$ would miss it.
- **Order.** Backward Euler stays first order and Crank–Nicolson second order
  (the quotient approximates $\partial_t H$ at the middle of the step).

`manifest.json` then lists the physics in `engine.nonlinear_storage`; the
Newton counts include these steps. The adaptive time step works unchanged: Δt
enters only through $1/\Delta t$.

The initial value $T^0$ is, in order of preference, the result of an earlier
step of the same study for this physics, or the uniform `initial` temperature
of the physics. Model validation requires one of the two for a transient step.

### Adaptive time step

With `adaptive` (ADR 0023) the instants $t_k$ of the span are output instants
and the steps between them vary. From $T^n$ with a step $h$, one θ step gives
$T_h$ and two steps of $h/2$ give $T_{h/2}$. For a scheme of order $p$ their
difference estimates the local error of $T_{h/2}$ (Richardson):

$$
\mathrm{err} = \frac{\lVert T_{h/2} - T_h \rVert_\infty}{(2^p - 1)\,
\max(\lVert T_{h/2} \rVert_\infty, \lVert T^n \rVert_\infty)} ,
$$

maximum norms over the nodal values, reduced over the MPI processes. If
$\mathrm{err} \le \mathrm{tol}$ the step is accepted with $T^{n+1} = T_{h/2}$;
in any case the next step is

$$
h_\text{new} = h \cdot \min\!\left(3,\ \max\!\left(0.2,\ 0.9
\left(\frac{\mathrm{tol}}{\mathrm{err}}\right)^{1/(p+1)}\right)\right)
$$

(the step is kept when an accepted step could grow by less than 25 %, so the
factorised matrix is reused), and a step whose solve fails is retried with
$h/4$. Since the local error is $O(h^{p+1})$, the steps scale as
$\mathrm{tol}^{-1/(p+1)}$ in number and the global error as
$\mathrm{tol}^{p/(p+1)}$: $\mathrm{tol}^{1/2}$ for backward Euler,
$\mathrm{tol}^{2/3}$ for Crank–Nicolson (measured 0.51 and 0.74 on a
manufactured solution). With Crank–Nicolson the first two accepted steps are
backward Euler ($p = 1$), the adaptive form of the Rannacher start-up. Steps
are shortened to land exactly on each output instant.

## Newton's method for radiation

With radiation the stationary residual is

$$
F(T; v) = a(T, v) - L(v) + N(T; v) = 0 \quad \forall v \in V ,
$$

solved by `NewtonSolver` (dolfinx `NonlinearProblem`, PETSc SNES `newtonls`
with backtracking line search). The Jacobian is derived from $F$ by UFL
(automatic symbolic differentiation), so it contains the exact linearisation of
the radiation term, $\int_{\Gamma_r} 4 \varepsilon \sigma T^3 \, \delta T \, v \, ds$.
The study's `solver` settings control it: `relative_tolerance` (default
$10^{-8}$), `absolute_tolerance` (none by default) and `max_iterations`
(default 25); the linear systems inside Newton use the same `linear_solver`.
Newton stops when $\|F\| \le$ `relative_tolerance` $\cdot \min(\|F(T_0)\|,
\|F(0)\|)$, when its step is below $10^{-8}$ of the solution, or, if given, when
$\|F\| \le$ `absolute_tolerance` (ADR 0029: an absolute value in the
residual's units suits one scale only), with $T_0$
the initial value and $F(0)$ the residual of the zero field (0 K, Dirichlet
rows included). The second term keeps the test from loosening when the
initial value is far off: from 1e5 K the starting residual is $10^{8}$ times
that of the zero field, and a test relative to it alone accepted a wrong
field.

If Newton's method fails (it can stagnate when the start is far off and the
Jacobian there misses the nonlinearity, as with a conductivity table entered
from a temperature outside it, where $k$ is constant), the solve restarts from
the same starting value with **pseudo-transient continuation**: it marches

$$
F(T^{k+1}; v) + \frac{s}{\tau_k} \int_\Omega (T^{k+1} - T^k)\, v \, dx = 0
$$

towards the steady state, each step solved by the same SNES, with a
dimensionless pseudo-time step $\tau_k$ (the scale $s$ is the ratio of the
mean diagonals of the Jacobian and of the mass matrix, so $\tau = 1$ damps as
much as the Jacobian's own diagonal). $\tau$ starts at 1, grows as the residual
falls (switched evolution relaxation, at least doubling after an easy step),
shrinks by 4 after a failed step, and once it reaches $10^6$ plain Newton
finishes. For heat this is a march with an artificial heat capacity; it needs
nothing from the physics. A problem that Newton solves directly never reaches
the fallback, so its iterations and result do not change. The same fallback
applies to each time step of a transient step. Design and measurements:
docstring of `nonlinear.py`.

A run that fails even so stops with an error that suggests a smaller time
step, a closer initial value or more iterations. `manifest.json` records the
total number of Newton iterations (`engine.newton_iterations`, failed attempts
included) and `engine.newton_strategy` (`line_search`, or
`line_search+pseudo_transient` if any solve needed the fallback, then also
`newton_continued`, the number of such solves, and `newton_pseudo_steps`).

Starting value of a stationary step (`_set_start` in `backend.py`), in order of
preference:

1. the result of an earlier step of the same study for this physics;
2. the uniform `initial` temperature of the physics, if given;
3. the formulation's guess: the highest temperature among all boundary
   condition parameters (`temperature`, `external_temperature`,
   `ambient_temperature`).

The guess comes from above on purpose: $T^4$ is convex, so Newton iterates
started above the solution approach it from above and do not overshoot below
absolute zero. In a transient step Newton starts each time step from the
previous time level $T^n$.

## Surface-to-surface radiation (ADR 0022)

A `surface_to_surface` condition makes its boundaries grey, diffuse, opaque
surfaces of an **enclosure** that exchange radiation with each other through a
transparent, non-participating gap (vacuum, or a gas that is not meshed). For
surface $i$ of an enclosure, with emissivity $\varepsilon_i$, view factors
$F_{ij}$ and, if it is open, an ambient factor $F_{i,amb} = 1 - \sum_j F_{ij}$
towards a black ambient at $T_{amb,i}$, the net-radiation (radiosity) method
gives the irradiation $G_i$ and the radiosity $J_i$ (W/m²):

$$
G_i = \sum_j F_{ij} J_j + F_{i,amb} \sigma T_{amb,i}^4, \qquad
J_i = E_i + (1 - \varepsilon_i) G_i, \qquad
E_i = \frac{1}{A_i} \int_{\Gamma_i} \varepsilon_i \sigma T^4 \, ds .
$$

Eliminating $J$: $(I - F R)\, G = F E + F_{amb}\, \sigma T_{amb}^4$ with
$R = \mathrm{diag}(1 - \varepsilon)$, a small dense system. Each point of the
surface then loses

$$
q(\mathbf{x}) = \varepsilon_i \sigma T(\mathbf{x})^4 - \varepsilon_i G_i
\qquad \text{(W/m², positive leaving the solid)},
$$

so emission stays local (a hot spot radiates more) and only the irradiation is
uniform on a patch. The weak form gets

$$
N_{s2s}(T; v) = \sum_i \int_{\Gamma_i} \varepsilon_i \left(\sigma T^4 - G_i(T)\right) v \, ds ,
$$

whose second part is **non-local**: $G_i$ depends on the temperature of every
surface the patch sees. Because the balance is written with the patch means
$E_i$ of $\varepsilon \sigma T^4$ (not $\sigma \bar T^4$), the net radiation
$\sum_i A_i (E_i - \varepsilon_i G_i) = \sum_i A_i F_{i,amb} J_i$ vanishes in a
closed enclosure exactly, given reciprocity and summation of the view factors.

**Patches.** With `patches: boundaries` each named boundary is one patch, the
lumped enclosure of textbooks: exact when each surface is isothermal (or at a
fixed temperature), an approximation where the irradiation varies strongly along
a surface. With `patches: facets` (the default) each boundary facet is a patch, so
the irradiation varies along a surface as the mesh resolves it (piecewise
constant, one value per facet); `patches: {size: ...}` groups the facets of each
boundary into nearly flat patches of about that size (ADR 0022 PR 5). The
irradiation is then a piecewise constant (DG0) function on a sub-mesh of the
radiating facets, used in the boundary integrals of the temperature's mesh.

**View factors.** The facets of the radiating boundaries are oriented away from
the solid and gathered on every process; the view factors between them
(closed form or adaptive quadrature times a ray-cast visibility, Hottel's crossed
strings in 2D, revolution into 64 sectors on axisymmetric models; ADR 0022
PRs 1–2) are summed into patches. Each process computes the rows of its share of
the facets, so the cost is shared, and the result is the same, bit for bit, on
any number of processes. They are then made reciprocal, and the rows of closed
surfaces are rescaled to sum to one, after checking that they sum to at least
$1 - $ `closure_tolerance` (98 % by default): a closed surface that sees more of
the outside is an error, not something to rescale silently. The factors are
cached next to the results and reused when the geometry and the settings are the
same.

**Curved facets.** On second-order cells (`mesh.geometric_order: 2`) the facets are quadratic arcs
or triangles, and the exchange area $S_{ij} = \int_i F(x \to j)\,dA(x)$ is integrated over the
curved facet $i$ with its own normal and measure at every point. $F(x \to j)$ depends only on the
contour of what $x$ sees of $j$. In 2D it is half the difference of two sines, with the points of
tangency and the horizon found exactly. In 3D it is Lambert's formula along the curved edges;
a facet seen across its limb is cut into 16 flat triangles, of which those facing $x$ count. A
concave facet sees itself. The rays are tested against the arcs in 2D and against 16 flat triangles
per facet in 3D. Axisymmetric boundaries are revolved into 32 sectors that follow the circle.
Relative errors, nothing in between:

| View factor | Facets | Flat | Curved |
| --- | --- | --- | --- |
| Two equal cylinders, gap of 0.05 radius | 8, 16, 32 each | 3.7e-2, 8.4e-3, 2.4e-3 | 4.8e-4, 3.4e-5, 6.2e-7 |
| Half sphere to itself | 4, 16, 64, 256 | 1.5e-1, 8.6e-2, 2.4e-2, 6.3e-3 | 7.6e-2, 8.9e-3, 7.1e-4, 4.1e-5 |
| Coaxial cylinders, by revolution | 4 each | 2.4e-4 (64 sectors) | 1.0e-5 (32 sectors) |

What an obstacle hides is still estimated with `rays` rays per pair, and with
`patches: facets` the irradiation is still constant on each facet.

**Obstacles.** Where something can block the view, the exchange area of a pair of facets is
multiplied by the fraction of `rays` segments that nothing blocks, each weighted by
$\cos\theta_i \cos\theta_j / r^2$ (3D and axisymmetric) or $\cos\theta_i \cos\theta_j / r$ (planar
2D, infinite strips). The ends of the segments come from one low-discrepancy sequence over the
pair of facets, so the fraction tends to the exact one. Relative errors before any correction, flat
facets:

| View factor | `rays` 16 | 64 | 256 | 1024 |
| --- | --- | --- | --- | --- |
| Circle around another, to itself, 16 facets each | 2.3e-3 | 2.0e-3 | 2.1e-3 | 1.5e-4 |
| Two strips with a shield between them, 4 facets each | 5.4e-3 | 1.2e-3 | 1.8e-3 | 2.7e-5 |
| Two plates with a wall between them (3D) | 4.3e-3 | 3.4e-5 | 4.5e-4 | 2.8e-4 |

Up to version 1.4.0 these errors did not fall with `rays` (9.1e-2, 2.6e-2 and 8e-3 to 1e-2 in the
three cases).

**Newton's method.** The irradiation enters the residual through one constant
per patch (`NonlocalTerm`, a hook of the formulation contract). With
`irradiation: exact` (the default, ADR 0022 option C) the backend updates the
constants from the current iterate before **every** residual evaluation of
SNES (line search and convergence test included): the residual is the exact
discrete one, so the converged temperature is. The Jacobian is exact as well.
With $M = I - F\,\mathrm{diag}(1 - \varepsilon)$ the irradiation is
$G = M^{-1}(F E + F_{amb} e)$, and $E_j$ depends on the temperature through
$\int_{\Gamma_j} \varepsilon_j \sigma T^4 ds / A_j$, so

$$
J = J_\mathrm{local} + \sum_{i,j} \ell_i K_{ij} r_j^\mathsf{T}, \qquad
\ell_i(v) = \int_{\Gamma_i} \varepsilon_i v\, ds, \quad
r_j(v) = \int_{\Gamma_j} 4 \varepsilon_j \sigma T^3 v\, ds, \quad
K = -M^{-1} F\, \mathrm{diag}(1/A),
$$

with $J_\mathrm{local}$ UFL's derivative at fixed $G$ (which holds the local
$4 \varepsilon \sigma T^3$). The correction has rank at most the number of
patches $p$; it is applied as a matrix-free operator (a PETSc `python` matrix)
and never assembled, since it would couple every degree of freedom of a
radiating boundary with every other one. Each Newton step is solved with GMRES
preconditioned by $J_\mathrm{local}$; with its LU factorisation (the direct
solver) the preconditioned operator has at most $p + 1$ distinct eigenvalues,
so GMRES ends in at most $p + 1$ iterations. Newton's method converges
quadratically: on the heated rod in a cooled shell (P2), 9 and 11 iterations
($h = 0.1$, $0.05$) instead of 23 and 34 with the local Jacobian alone (option
B, the default until ADR 0022 PR 6), observed order 2.0 against 1.0; on the
three-surface duct, 3 instead of 8. With many patches (one per facet) the
correction is stored as two sparse matrices, $L$ of $\int \varepsilon v w\,ds$ and
$R$ of $\int 4 \varepsilon \sigma T^3 v w\,ds$ ($w$ the facet functions), and a map
$C = P K P^\mathsf{T}$ ($P$ the sum of facets into patches) applied without forming
it: $J = J_\mathrm{local} + L C R^\mathsf{T}$. $K$ is applied with
$H = M^{-1} F$, computed once, up to 4 000 patches, and by GMRES on $M$ above
(no second dense matrix).
With `irradiation: lagged` (option A) the constants are held during each
Newton solve and updated between solves until they change by less than the
study's relative tolerance.

**Transient steps.** The radiation term is part of the nonlinear terms $N$ of the
θ scheme, $\theta N(u^{n+1}) + (1 - \theta) N(u^n)$: $N(u^{n+1})$ uses the irradiation
updated from the iterate (as above) and $N(u^n)$ a copy of the irradiation computed
from $u^n$ at the start of the step, so both time levels are exact; the
non-local Jacobian is weighted by θ (ADR 0022 PR 7). A rod cooling by radiation
in a shell (Crank–Nicolson) follows the lumped ODE at order 1.98, with about
two Newton iterations per step. A lag of the irradiation over a time step would
lose stability and order, so `irradiation: lagged` is refused there.

**Heat flow.** `net_radiation` is $\int_{\Gamma_i} \varepsilon_i (\sigma T^4 - G_i)\, ds$;
`heat_flow` is, on every boundary, the consistent flow *conducted* out of the
solid. On a radiating surface that is not at a fixed temperature the two are
equal; on a surface at a fixed temperature `heat_flow` is the conducted flow
that the fixed temperature takes or supplies (zero on an isothermal body) and
`net_radiation` the radiation, reported separately (decision of 2026-12-09,
ADR 0022).

## Heat flow through a boundary

After each solve the module reports, for every named boundary $\Gamma_b$, the
heat flowing out of the domain,

$$
\dot Q_b = \int_{\Gamma_b} -k(T)\, \nabla T \cdot \mathbf{n} \, ds ,
$$

with the outward unit normal $\mathbf{n}$, so $\dot Q_b > 0$ when heat leaves.
It is in W in 3D and axisymmetric models (the measure carries $2 \pi r$), W/m
per unit depth in plane 2D and W/m² in 1D.

### Why not the gradient

Evaluating the integral above with the discrete field $T_h$ is simple, but its
gradient converges one order slower than $T_h$ ($O(h^p)$ for $P_p$ elements),
and nothing makes the flows of the boundaries add up to the sources: through a
fixed-temperature face of a wall with a source, P1 with 10 cells gives 10 %
less than the exact flow, and the energy balance misses by as much. For a
comparison with another code that is too coarse.

### The consistent (residual) flow

Write the residual of the solved weak form as

$$
R(T; v) = a(T, v) - L(v) + N(T; v)
$$

(in a transient step, the residual of the θ step below). Integrating the
conduction term by parts, for the exact solution and any $v \in H^1(\Omega)$,
not only those vanishing on $\Gamma_D$,

$$
R(T; v) = \int_{\partial\Omega} k \nabla T \cdot \mathbf{n}\, v \, ds
+ \sum_{\Gamma_h} \int_{\Gamma_h} h (T - T_\infty) v \, ds
- \sum_{\Gamma_q} \int_{\Gamma_q} q v \, ds
+ \sum_{\Gamma_r} \int_{\Gamma_r} \varepsilon\sigma (T^4 - T_{amb}^4) v \, ds .
$$

On the convection, flux and radiation boundaries the first term cancels the
prescribed one; what is left is the flow through $\Gamma_D$, weighted by $v$.
The discrete solution satisfies $R(T_h; \varphi_i) = 0$ for every shape
function $\varphi_i$ that vanishes on $\Gamma_D$, but not for those of the
fixed nodes: $-R(T_h; \varphi_i)$ is the heat that leaves through node $i$, the
**reaction**. The consistent flow of a boundary is therefore

$$
\dot Q_b = \underbrace{\sum_{\text{prescribed terms on } \Gamma_b} \int_{\Gamma_b}
\left(h (T_h - T_\infty) - q + \varepsilon\sigma (T_h^4 - T_{amb}^4)\right) ds}_{\text{prescribed flow}}
\; - \sum_{i \text{ fixed on } \Gamma_b} w_{ib} \, R(T_h; \varphi_i),
$$

the boundary terms of the residual tested with $v = 1$, plus the reactions of
its fixed nodes. Since the shape functions add up to one, the sum over all
boundaries is $-R_{cells}(T_h; 1) = \int_\Omega Q \, dx$ minus the stored heat:
**the energy balance closes to round-off** (to the solver tolerance with Newton
or an iterative solver), on any mesh. The flow through a fixed-temperature face
is also more accurate: it converges as the energy error squared, $O(h^{2p})$
for smooth solutions (superconvergence), instead of $O(h^p)$. With a uniform
source between two faces at the same temperature, P1 gives $QV/2$ through each
face exactly, on any mesh (the linear function $1 - x/L$ belongs to the P1 space).

The method is physics-agnostic (`omphys.infrastructure.fenicsx.reaction`): the
backend assembles the residual from the forms the module already gives ($a$,
$L$, $N$ and $m$), and heat only declares that `heat_flow` is the reaction of
the temperature (`BoundaryReaction`). The gradient flow stays available as
`HeatFenicsxFormulation.gradient_heat_flow`, for comparisons; it is not in the
manifest.

### Nodes shared by boundaries

A node on an edge or corner where two named boundaries meet belongs to both.
The rule:

1. **Prescribed flows go by facet.** The convection, flux and radiation
   integrals are taken over the facets of each boundary, so a convection face
   gets exactly $\int_{\Gamma_b} h (T_h - T_\infty)\, ds$ and an insulated face
   exactly zero, whatever nodes it shares.
2. **Reactions go to the fixed boundaries.** The reaction of a fixed node goes
   to the named boundaries containing it whose nodes are all fixed (the
   fixed-temperature boundaries). A node shared by two of them (a corner
   between two faces at different temperatures) gives each half
   ($w_{ib} = 1/2$). A node that is fixed by a boundary condition on no named
   boundary would give its reaction to the named boundaries containing it;
   one on none is left out (not possible with model files).

The total over all boundaries does not depend on this rule; the split at a
shared node is a convention, as in every code that reports reactions. Near a
corner between two fixed faces at different temperatures the flow is singular
anyway; compare such boundaries by their sum.

### Transient steps

In a transient step the residual is that of the last time step,

$$
R(T^{n+1}; v) = \frac{m(T^{n+1} - T^n, v)}{\Delta t}
+ \theta \left[ a(T^{n+1}, v) - L(v; t_{n+1}) + N(T^{n+1}; v) \right]
+ (1 - \theta) \left[ a(T^n, v) - L(v; t_n) + N(T^n; v) \right],
$$

so the flows satisfy, for that step and exactly,

$$
\frac{1}{\Delta t}\int_\Omega \rho c_p (T^{n+1} - T^n)\, dx
+ \sum_b \dot Q_b = \theta \int_\Omega Q(t_{n+1}) \, dx + (1 - \theta) \int_\Omega Q(t_n) \, dx .
$$

With backward Euler (θ = 1) $\dot Q_b$ is the flow at the final instant, with
the backward-difference storage term. With Crank–Nicolson it is the mean of the
flows at $t_n$ and $t_{n+1}$, a second-order value at the middle of the last
step; the manifest gives $t_n + \theta \Delta t$ as its `time` (the final time
with backward Euler, the middle of the last step with Crank–Nicolson). If the
last step is one of the backward Euler half-steps of the Crank–Nicolson
start-up (a span of one or two steps), θ = 1 there.

### Interfaces between regions

The flow leaving region $A$ through an interface $\Gamma_I$ (between $A$ and
$B$) is

$$
\dot Q_{A \to B} = -R_A(T_h; \chi_A \varphi_I),
$$

where $\chi_A$ is 1 on the cells of $A$, $\varphi_I$ the discrete function equal
to 1 at the nodes of $\Gamma_I$, and $R_A$ keeps the cell and outer-boundary
terms of the residual (not the `surface_heat_source` on $\Gamma_I$). It is the
same consistent flow as on outer boundaries, from one side: for the exact
solution it equals $\int_{\Gamma_I} -k \nabla T|_A \cdot \mathbf{n}_A \, dS$. The
manifest gives both sides; they add up to $-\int q_s \varphi_I \, dS$, which is
$-\int q_s \, dS$ unless nodes were left out. Nodes at fixed temperature are left
out of $\varphi_I$ (their residual is the reaction of the face that fixes them),
unless the whole interface is at fixed temperature.

## Assumptions and limitations

Confirmed by the code, as of this version:

- **Properties.** $\rho$ and $c_p$ are scalars; $k$ is a scalar or a [tensor](anisotropy.md). Each may be
  tabulated in temperature (with `extrapolation: constant`).
- **Fixed mesh with $\rho(T)$.** The model conserves $\int_\Omega H \, dx$ as
  defined above; thermal expansion of the body (mass conservation, a moving
  mesh) is not represented, the usual assumption for heat conduction in solids.
- **Data that vary (ADR 0015).** $q$, $h$, $T_\infty$, $\varepsilon$,
  $T_{amb}$ and $Q$ may be expressions or tables in space, time and $T$; the θ
  scheme evaluates them at $t_n$ and $t_{n+1}$, and those that depend on $T$
  (and an $h$ that depends on time) are solved with Newton's method. $T_D$ may
  vary in space and time and is interpolated into the finite element space (so
  it is imposed at the nodes); the initial temperature may vary in space.
- **Radiation.** `radiation`: each surface exchanges heat with a black
  enclosure at $T_{amb}$. `surface_to_surface`: grey, diffuse, opaque surfaces
  with a constant emissivity exchange heat through view factors, with uniform
  irradiation on each patch (a facet, a group of facets or a named boundary), in
  stationary and transient steps of a physics solved on its own. No
  participating medium, no spectral or
  specular surfaces.
- **No phase change with a moving front.** Latent heat goes into the heat capacity, smeared over a
  range of temperatures.
- **Adaptive time step by step doubling.** Three solves per attempt; the
  error allowed is `absolute_tolerance + tolerance * max T` (ADR 0023).
- **Physics on part of the regions.** `physics.heat.regions` solves heat on a
  sub-mesh of those regions (ADR 0025): cut faces are insulated, a one-sided
  interface is an outer face. Heat on every region may be coupled with a
  physics on part of them (Joule heating from currents in some regions only),
  and contact resistance works on a sub-domain (ADR 0025 PR 3); two physics on
  two different parts of the regions cannot read each other's field yet.
- **Crank–Nicolson and non-smooth initial data.** Crank–Nicolson does not damp
  high-frequency error components. When the initial value disagrees with a
  fixed boundary temperature (for example a body at 20 °C with a face held at
  100 °C), the jump is carried for many steps and the error decreases only
  slowly as $\Delta t$ is refined. Backward Euler, the default, damps it.
- **Output.** XDMF takes fields at the mesh nodes, so P2 and P3 results are
  interpolated to P1 there; they are also written without loss to a VTX
  (`.bp`) folder at their own degree.
- **Axisymmetry.** `space: 2d_axisymmetric` assumes that geometry, materials,
  conditions and sources do not depend on the angle; there is no swirl and no
  angular heat flux.
- **Boundary heat flow.** Exactly conservative only to the tolerance of the
  solver: with Newton's method or the iterative linear solver the residual of
  the free nodes is small but not zero, and the balance closes to that
  tolerance. With Crank–Nicolson the value is the mean over the last step,
  not the flow at the final instant.

## Verification

Integration tests in `modules/heat/tests/integration/` (they need the FEM
engine and also run under `mpirun -n 2`). Rates are least-squares slopes of
log(error) on three meshes or time steps. The numbers below are the measured
values recorded in the module README and the changelog; the tests assert the
expected rate within ±0.2 (space) or ±0.15 (time).

### Method of manufactured solutions in space

`test_heat_mms.py`: unit square, $k = 2$ W/(m·K), exact solution
$T = 300 + 50 \sin(\pi x)\sin(\pi y) + 30 x^2$ K, fixed temperature on three
sides and convection ($h = 10$ W/(m²·K), $T_\infty = 273.15$ K) on $x = 1$.
The forms are those of the formulation; the test only adds the manufactured
source and boundary data. Meshes with `max_size` 1/12, 1/24, 1/48. In the unit cube, with
$\sin(\pi x)\sin(\pi y)\cos(\pi z)$ and meshes of 1/4, 1/8 and 1/12, the rates are 2.03 and 2.97.

`test_heat_radiation.py::test_l2_convergence_rate_with_radiation`: same
problem with radiation ($\varepsilon = 0.8$, $T_{amb} = 273.15$ K) instead of
convection, solved by Newton from the formulation's guess (300 K) in at most 8
iterations.

| Case | P1 L2 rate (expected 2) | P2 L2 rate (expected 3) |
| --- | --- | --- |
| Convection | 2.09 | 3.10 |
| Radiation | 2.09 | 3.10 |

`test_heat_discretization.py`: the same exact solution with the temperature
fixed on all four sides and the source, both written as expressions in the
model file, and the degree chosen there (`discretization: {degree: p}`), so
the published formulation is used as `omphys run` uses it. Meshes with
`max_size` 1/8, 1/16, 1/32: L2 rates **P1 2.14, P2 3.16, P3 4.14** (expected 2,
3, 4). Through `omphys run`: a quadratic temperature in 2D is reproduced by P2
at every node of the `.bp` output to 1e-12 relative, and a cubic one by P3
(largest nodal error 3e-12 K), which P2 misses (4e-4 K on a 0.25 m mesh).

### Method of manufactured solutions in time

`test_heat_transient.py::test_time_convergence_rate`: bar $0 \le x \le 1$ m,
$k = \rho c_p = 1$, exact solution $T = 300 + 50 \sin(\pi x) \cos t$ K up to
$t = 1$ s, P2 elements on a fine mesh (`max_size` 5 mm) so the time error
dominates. The test drives the backend's `integrate` with the formulation's
forms plus the manufactured source.

| Scheme | Time steps (s) | Measured rate | Expected |
| --- | --- | --- | --- |
| Backward Euler | 0.1, 0.05, 0.025 | 1.01 | 1 |
| Crank–Nicolson | 0.2, 0.1, 0.05 | 2.00 | 2 |

### Closed-form solutions

| Test | Problem | Result |
| --- | --- | --- |
| `test_heat_end_to_end.py::test_temperature_and_convection` | Plane wall, $L = 10$ cm, $k = 14.9$ W/(m·K), 200 °C on one face, convection ($h = 50$, 20 °C) on the other, in 1D, 2D and 3D: $T(L) = T_\infty + q/h$, $q = (T_0 - T_\infty)/(L/k + 1/h)$ | Nodally exact (linear solution, P1): matches to relative $10^{-9}$ |
| `test_heat_end_to_end.py::test_heat_flux_and_convection` | 1D wall, inward flux 5000 W/m² and convection | Matches to relative $10^{-9}$ |
| `test_heat_end_to_end.py::test_heat_source_between_fixed_temperatures` | 1D wall, $Q = 10^5$ W/m³, both faces at 20 °C: $T_{max} = T_0 + Q L^2 / (8k)$ | Matches to relative $10^{-9}$ |
| `test_heat_radiation.py::test_wall_with_radiation_and_convection` | 1D wall, 800 K on one face, convection and radiation on the other; the face temperature solves $k (T_0 - T)/L = h (T - T_\infty) + \varepsilon\sigma(T^4 - T_{amb}^4)$ (bisection) | Matches to relative $10^{-9}$, in 1 to 10 Newton iterations |
| `test_heat_transient.py::test_slab_cooling_matches_fourier_series` | Slab 1 cm, $\alpha = 10^{-6}$ m²/s, from 400 K with both faces at 300 K; centre temperature at 10 s from the Fourier series $T_c = T_s + (T_i - T_s) \sum_{n \text{ odd}} \frac{4}{n\pi} \sin\frac{n\pi}{2} e^{-\alpha (n\pi/L)^2 t}$ | Backward Euler, $\Delta t = 0.02$ s: error 0.046 K (0.012 K with $\Delta t = 0.005$ s, first order) |
| `test_heat_radiation.py::test_lumped_radiative_cooling` | 1 cm wall, $k = 10^4$ W/(m·K) (Biot number about $10^{-4}$), radiating from 1000 K to $T_{amb} = 0$ K on one face: $T(t) = T_0 \left(1 + 3 \varepsilon \sigma T_0^3 t / (\rho c_p L)\right)^{-1/3}$ at 200 s | Crank–Nicolson, $\Delta t = 1$ s: error 0.012 K; backward Euler, $\Delta t = 0.1$ s: within the 1 K tolerance |

### Axisymmetric models

`test_heat_axisymmetric.py`, in (r, z):

- **MMS:** unit square, $k = 2$ W/(m·K), exact solution
  $T = 300 + \sin(\pi z)\,(50 \cos(\pi r / 2) + 30 r^2)$ K (zero radial
  derivative on the axis), fixed temperature on $z = 0, 1$, convection on
  $r = 1$, insulated axis; the source is the cylindrical operator applied to
  $T$. Weighted L2 rates measured: P1 2.09, P2 3.06.
- **Solid cylinder with a source:** $R = 2$ cm, $Q = 10^6$ W/m³, $k = 15$,
  convection $h = 50$ to 300 K: $T(r) = T_\infty + QR/(2h) + Q(R^2 - r^2)/(4k)$
  is quadratic, so P2 matches to relative $10^{-10}$.
- **Pipe wall:** $r_1 = 5$, $r_2 = 8$ cm, $k = 0.5$, 450 K inside, convection
  ($h = 20$, 290 K) outside: $T(r) = T_1 - (T_1 - T_\infty) \ln(r/r_1) /
  (\ln(r_2/r_1) + k/(h r_2))$. With a 1 mm mesh the outer temperature is off by
  9e-7 relative (P1) and 3e-9 (P2).
- **Cylinder heated through its side** (insulated ends, from a uniform 300 K,
  P2, backward Euler): after the start-up modes decay,
  $T = T_0 + 2qt/(\rho c_p R) + q r^2/(2kR) - qR/(4k)$. Minimum and maximum
  match to relative $10^{-9}$; the rise $2q/(\rho c_p R)$ checks that the
  side's area and the volume are weighed consistently (plane 2D would give
  half).

### Tabulated conductivity

`test_heat_tabulated.py`:

- **Kirchhoff wall:** 1D wall, 5 cm, $k$ linear in $T$ from 10 W/(m·K) at
  250 K to 30 W/(m·K) at 600 K, 500 K on one face, convection ($h = 200$,
  300 K) on the other. The face temperature solves
  $\int_{T_s}^{T_1} k \, dT = h (T_s - T_\infty) L$: 438.5165 K, matched to
  relative $3 \times 10^{-13}$ in 4 Newton iterations (P1 is nodally exact
  here because $k(u_h)$ is linear on each element). A transient reaches the
  same value (relative $10^{-7}$).
- **MMS:** the convection MMS above with a five-point table of $k$ between 250
  and 450 K. L2 rates measured: P1 2.09, P2 2.91.

### Tabulated density and heat capacity

`test_heat_tabulated_capacity.py` (ADR 0024, section 6), measured serial:

| Case | Expected | Result |
| --- | --- | --- |
| T1: bar 1 m, P2, $T = 300 + 50 \sin(\pi x) \cos t$, $\rho$ 0.8 → 1.2 kg/m³ and $c_p$ 0.6 → 1.4 J/(kg·K) between 200 and 400 K | Order 1 (Euler), 2 (Crank–Nicolson) | Euler Δt = 0.1, 0.05, 0.025 s: 1.12e-1, 5.45e-2, 2.68e-2 (**1.03**); CN Δt = 0.2, 0.1, 0.05 s: 1.54e-2, 3.78e-3, 9.48e-4 (**2.01**) |
| T2: as T1, $\rho = 1$, five-point $c_p$ table whose points the solution crosses | Order 1 and 2 | Euler **1.04**; CN **2.01** |
| S: unit square, $c_p$ linear in $T$, $T = 300 + 50 \sin \pi x \sin \pi y + 20 t$ (CN is exact in time) | L2 order 2 (P1), 3 (P2) | h = 1/12, 1/24, 1/48: P1 **2.08**, P2 **3.10** |
| E: two regions ($\rho(T)$ in one, latent peak of 2e5 J/kg over 1 K in the other), insulated, source in one, P1 and P2, Euler and CN | $\int H(t_f) - \int H(0) = Q_0 \lvert A \rvert t_f$; $\int T$ not conserved; with a fixed face, the flows close the balance | Relative $< 5 \times 10^{-15}$; flows to relative $10^{-8}$ |
| A: lumped wall ($Bi = 10^{-8}$), $\rho$ 1000 → 900 kg/m³ and $c_p$ 500 → 1500 J/(kg·K) between 300 and 500 K, convection from 500 K | Closed form $t(T)$, $T(200 \text{ s}) = 318.5892$ K | Euler Δt = 2, 1, 0.5 s: +0.750, +0.375, +0.188 K (**1.00**); CN Δt = 8, 4, 2, 1 s: 4.27e-2, 1.04e-2, 2.58e-3, 6.41e-4 K (**2.02**) |
| P: as A with $\rho = 1000$ kg/m³ and the latent peak, from 450 K | $T(600 \text{ s}) = 302.7474$ K (quadrature) | Euler Δt = 20, 10, 5, 2.5 s: +1.17, +0.57, +0.28, +0.14 K (**1.03**); CN +0.021, +0.0056, +0.0016, +0.0005 K (**1.82**, Rannacher start-up included); about 3 Newton iterations per step. Adaptive CN, tol 1e-5: −0.007 K in 40 steps |

An apparent-capacity form, $C(T^{n+1})(T^{n+1} - T^n)$, misses the latent heat
of case P by about −2.4 K whatever the step (ADR 0024, prototype).
`test_heat_tabulated.py::test_tabulated_density_runs_in_a_transient_step`
checks that a transient model with $\rho(T)$ reaches the Kirchhoff steady
state.

### Interfaces (ADR 0020)

`modules/heat/tests/integration/test_heat_interfaces.py`, serial and with
`mpirun -n 2`:

| Case | Result |
| --- | --- |
| 1D wall, copper 10 mm + steel 20 mm, 400 K / 300 K, $q_s = 50$ kW/m² on the junction, both orders of `between` | Junction and 31 points match the piecewise-linear solution to 1e-8 K (P1 exact) |
| Same wall, junction held at 350 K | Each layer linear, to 1e-9 K |
| Two squares, $\int n^+ \cdot e_x \, dS$ | +1 with `[left, right]`, −1 reversed (1e-12); $\int 1^+ dS = 1$ m; first-region indicator restricted to `'+'` is 1 on every facet |
| Axisymmetric, interface at $r = 0.5$ m, 1 m high | $\int 1 \, dS = 2 \pi \cdot 0.5$ (1e-12) |
| MMS, $T = 300 + 10 \sin(\pi y)\, \varphi(x)$, kink at $x = 1$ m, $k = 1$ / 3 W/(m·K), $q_s = 25 \sin(\pi y)$ W/m² | L2 errors P1 8.30e-2, 2.06e-2, 5.13e-3: rate **2.00**; P2 1.74e-3, 2.22e-4, 2.49e-5: rate **3.16** (h = 1/8 to 1/32 m) |

### Newton's fallback (pseudo-transient continuation)

`test_heat_newton_continuation.py`: 2D plate 10 × 10 cm (2 cm mesh, P1), 300 K
on one side, radiation ($\varepsilon = 1$) from 2000 K on the other, $k$ linear
in $T$ from 1 W/(m·K) at 300 K to 1000 W/(m·K) at 1000 K, started from 10 K.
Newton's method with line search stagnates (it did before the fallback, with
every SNES line search tried); the continuation converges (47 pseudo-steps,
403 iterations in all) to the solution Newton finds from 600 K (relative
$10^{-9}$), which matches the 1D Kirchhoff solution
$\int_{300}^{T_s} k \, dT / L = \sigma (T_{amb}^4 - T_s^4)$, 653.830 K, to
relative $7 \times 10^{-5}$ (mesh). Crank–Nicolson from 10 K with steps of
$10^6$ s needs the fallback in its first step and reaches the same steady
state.

### Boundary heat flow

`test_heat_boundary_flow.py`, values from `boundary_quantities` (consistent
flow; "gradient" is `gradient_heat_flow`, reported by a test formulation for
comparison). All also pass under `mpirun -n 2`.

| Problem | Expected | Result |
| --- | --- | --- |
| Wall $L = 10$ cm, $k = 14.9$ W/(m·K), 473.15 K and 293.15 K on its faces, 1D, 2D and 3D (P1) | $\mp k \Delta T A / L$ on the hot and cold faces | Relative $10^{-14}$ |
| Same wall, 2D, convection ($h = 50$) on the cold face | $\mp (T_0 - T_\infty) A / (L/k + 1/h)$ | Relative $10^{-14}$ |
| Same wall, $Q = 10^5$ W/m³, both faces at 293.15 K, P2, 1D and 3D | $Q V / 2$ out of each face, sum $Q V$ | Relative $10^{-13}$ |
| Same wall, coarse P1 (1 cm cells; 2 cm in 3D), 1D, 2D and 3D | $Q V / 2$ out of each face, sum $Q V$ | Each face relative $\le 7 \times 10^{-14}$; gradient 10 % low in 1D (secant slope $Q(L-h)/2$), 8 % in 2D, 10 % in 3D |
| Plate 10 × 5 cm, P1 and P2: left 400 K, bottom 300 K (corner between two fixed faces), right convection ($h = 25$, 290 K), top heat flux 2000 W/m² in, $Q = 10^5$ W/m³ | Right: $\int h (T_h - T_\infty) ds$; top: $-2000 \times 0.1 = -200$ W/m; sum $QV = 500$ W/m | Absolute $< 10^{-12} \times$ the largest flow |
| Pipe wall, $r_1 = 5$, $r_2 = 8$ cm, $H = 1$ cm, $k = 0.5$, 450 K and 290 K (axisymmetric) | $2 \pi k \Delta T H / \ln(r_2/r_1) = 10.6947$ W | Mesh 2, 1, 0.5 mm, inner face: P1 6.3e-5, 1.7e-5, 4.0e-6 (**order 2.00**; gradient 1.6e-2, 8.5e-3, 4.2e-3, order 0.96); P2 3.1e-9, 2.1e-10, 1.2e-11 (**order 4.01**; gradient 1.7e-4, 4.8e-5, 1.2e-5, order 1.92) |
| Kirchhoff wall above, $k(T)$ | $\mp h (T_s - T_\infty) = \mp 27703.3$ W/m² | P1 and P2 (5 mm): relative $< 10^{-13}$ (gradient P1: 0.7 % and 0.9 %) |
| Plate 10 × 5 cm, left 400 K, right convection, top radiation (or not), source, from 300 K, 12 steps of 5 s, backward Euler and Crank–Nicolson | At every step (start-up half-steps included): stored heat rate + $\sum_b \dot Q_b = QV$ | Relative $\le 7 \times 10^{-14}$ (linear and Newton) |
| Wall between fixed temperatures, transient to 20 000 s ($\gg L^2/\alpha$), backward Euler and Crank–Nicolson | Steady value; `time` 20 000 s (Euler) or 19 750 s (middle of the last step, CN) | Relative $10^{-6}$ |

Interfaces (`test_heat_interfaces.py`, serial and `mpirun -n 2`): on the
copper/steel wall with $q_s = 50$ kW/m² at the junction, the flows leaving
copper and steel equal $-k_i (T_j - T_i)/L_i$ to $10^{-9}$, add up to $-q_s$,
and the outer flows add up to $q_s$, in both orders of `between`. On the 2D
MMS ($k = 1$ and 3) the flows leaving each side tend to $-20/\pi$ and
$-30/\pi$ W/m: errors at $h = 1/8$ and $1/16$ m, P1 0.27 and 0.069 (order
1.95), P2 $1.2 \times 10^{-3}$ and $6.4 \times 10^{-5}$ (order 4.2).

Elsewhere: the h(T) wall of `test_heat_expressions.py` gives the exact flows
to Newton's tolerance ($5 \times 10^{-10}$, also with $k(T)$, where the
gradient was 0.4 % off), the axisymmetric rod with a source in $r$ gives the
generated power through its surface to round-off (the P1 gradient was 2.5 %
low) and the `heated_plate` example gives back the prescribed 2000 W/m in and
out.

### Steady limit and restart

- `test_heat_transient.py::test_long_transient_reaches_the_steady_state`: the
  steel wall above, from 20 °C, integrated to 50 000 s with backward Euler,
  ends at the steady solution (relative $10^{-9}$).
- `test_heat_transient.py::test_transient_after_stationary_stays_steady`: a
  Crank–Nicolson step that starts from the stationary result stays there
  (relative $10^{-10}$), which checks the restart between steps.
- `test_heat_transient.py::test_transient_without_density_is_reported`: a
  transient model without `density` is rejected before solving.

### Decay rates with a velocity (ADR 0051)

`test_heat_carried_modes.py`, also under `mpirun -n 2`:

| Case | Reference | Measured |
| --- | --- | --- |
| bar, both ends fixed, $vL/\alpha = 10$, 3 modes | $\alpha (n\pi/L)^2 + v^2/(4\alpha)$ | rates 1.98–2.01 (P1), 3.99–4.00 (P2), with and without SUPG; 80 P2 cells: 4.3e-7 at most |
| disk in solid rotation, rim fixed, 6 modes | $\alpha (j_{m,s}/R)^2 \pm i m \Omega$ | P2 on curved cells: rates 3.95–4.00, 2.1e-5 at most |
| periodic ring, 5 modes | $\alpha k^2 \pm i k v$ | 50 P2 cells: 5.5e-6 at most |
| box, flow along one axis | repeated eigenvalues | every copy found |
| bar at $vL/\alpha$ = 20, 40, 80 | as the first | solver's error 2e-9, 4e-6, 4e-2; estimated 6e-8, 2e-4, above 1 (flagged) |

### Advection (ADR 0040)

`test_heat_advection.py`: MMS with a velocity in space (with and without SUPG,
moderate Péclet numbers) gives L2 rates 1.98–2.01 (P1) and 2.92–3.03 (P2) in 2D,
3D and axisymmetric; in time, backward Euler 0.98 and Crank-Nicolson 2.11. The
1D boundary layer between two fixed temperatures,
$T = (1 - e^{\mathrm{Pe}(x - 1)}) / (1 - e^{-\mathrm{Pe}})$, is exact at the nodes
with SUPG (4e-14 at Pe = 20, 1e-15 at Pe = 200 on 20 cells), within 1.2e-3 with
Galerkin on a fine mesh, and Galerkin oscillates at Pe = 200 on the coarse mesh. A
channel with a Poiseuille profile (plane and pipe, P1 and P2), a uniform source,
a fixed inlet temperature and a free outlet closes the energy balance
`heat_flow` + `enthalpy_flow` = generated heat to 1e-8 (to round-off). A velocity
in time through Newton's method equals the linear path to 1e-10. Without SUPG, a bar with
$k \propto T$, whose solution is known as $x(T)$, and one with $k$ and $u$ growing alike in
time give nodal rates of 2.00 (P1). A Crank-Nicolson
step with the SUPG mass keeps the rates in space (P1 1.99 and 2.02, P2 2.99 and
3.04, plane and axisymmetric). Against a rule of degree 30 for the SUPG terms, their
common quadrature degree changes the solution by less than 1e-3 of its
discretisation error, for a Poiseuille profile and a rotation whose source is an
expression of the model, at cell Péclet numbers from tens to hundreds.

## References

1. F. P. Incropera, D. P. DeWitt, T. L. Bergman, A. S. Lavine. *Fundamentals of
   Heat and Mass Transfer*, 6th ed. Wiley, 2007. (Conduction equation, boundary
   conditions, plane wall, lumped capacitance, Fourier series solutions,
   radiation exchange with large surroundings.)
2. M. G. Larson, F. Bengzon. *The Finite Element Method: Theory,
   Implementation, and Applications*. Springer, 2013.
3. A. Logg, K.-A. Mardal, G. N. Wells (eds.). *Automated Solution of
   Differential Equations by the Finite Element Method: The FEniCS Book*.
   Springer, 2012.
4. J. Crank, P. Nicolson. A practical method for numerical evaluation of
   solutions of partial differential equations of the heat-conduction type.
   *Proceedings of the Cambridge Philosophical Society* 43(1):50–67, 1947.
5. V. Thomée. *Galerkin Finite Element Methods for Parabolic Problems*, 2nd ed.
   Springer, 2006. (Time discretisation and non-smooth initial data.)
6. P. J. Roache. Code verification by the method of manufactured solutions.
   *Journal of Fluids Engineering* 124(1):4–10, 2002.
7. G. F. Carey, S. S. Chow, M. K. Seager. Approximate boundary-flux
   calculations. *Computer Methods in Applied Mechanics and Engineering*
   50(2):107–120, 1985. (Consistent boundary flux and its superconvergence.)
8. P. M. Gresho, R. L. Lee, R. L. Sani, M. K. Maslanik, B. J. Eaton. The
   consistent Galerkin FEM for computing derived boundary quantities in
   thermal and/or fluids problems. *International Journal for Numerical
   Methods in Fluids* 7(4):371–394, 1987.
9. T. J. R. Hughes, G. Engel, L. Mazzei, M. G. Larson. The continuous Galerkin
   method is locally conservative. *Journal of Computational Physics*
   163(2):467–488, 2000.
10. A. N. Brooks, T. J. R. Hughes. Streamline upwind/Petrov-Galerkin formulations
    for convection dominated flows with particular emphasis on the incompressible
    Navier-Stokes equations. *Computer Methods in Applied Mechanics and
    Engineering* 32(1–3):199–259, 1982.
11. J. Donea, A. Huerta. *Finite Element Methods for Flow Problems*. Wiley, 2003.
    (Chapters 2 and 5: SUPG for steady and transient convection-diffusion, the
    optimal parameter.)
