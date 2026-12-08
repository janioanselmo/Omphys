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
$\rho$ and $c_p$ must be constant for now (the mass form is bilinear).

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
| `convection` | Robin | $k \nabla T \cdot \mathbf{n} = h (T_\infty - T)$ on $\Gamma_h$ | `heat_transfer_coefficient` $h \ge 0$ (W/(m²·K)), `external_temperature` $T_\infty$ (K) |
| `radiation` | Robin, nonlinear | $k \nabla T \cdot \mathbf{n} = \varepsilon \sigma (T_{amb}^4 - T^4)$ on $\Gamma_r$ | `emissivity` $0 \le \varepsilon \le 1$ (–), `ambient_temperature` $T_{amb}$ (K) |
| (none) | natural | $k \nabla T \cdot \mathbf{n} = 0$ | – |

Sign convention: $q$ is the heat flux **entering** the body (W/m²); a negative
value removes heat. With $-k\nabla T$ the conductive heat flux vector, the
inward flux through the surface is $k \nabla T \cdot \mathbf{n}$, which is what
every row of the table prescribes.
$\sigma = 5.670374419 \times 10^{-8}$ W/(m²·K⁴) is the Stefan–Boltzmann
constant (exact in the 2019 SI).

### Volumetric source

A `heat_source` adds $Q$ (W/m³), constant, on the regions it names (all the
regions of the physics when none are named).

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
or conjugate gradients with algebraic multigrid (GAMG) for `iterative`.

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
$t_0 < t_1 < \dots < t_M = t_f$ with a fixed step $\Delta t$ (`span.step`); the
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

The initial value $T^0$ is, in order of preference, the result of an earlier
step of the same study for this physics, or the uniform `initial` temperature
of the physics. Model validation requires one of the two for a transient step.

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
$10^{-8}$), `absolute_tolerance` (default $10^{-10}$) and `max_iterations`
(default 25); the linear systems inside Newton use the same `linear_solver`.
A run that does not converge stops with an error that suggests a smaller time
step, a closer initial value or more iterations. `manifest.json` records the
total number of Newton iterations (`engine.newton_iterations`).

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

## Heat flow through a boundary

After each solve (at the final time of a transient step) the module reports,
for every named boundary $\Gamma_i$, the heat flowing out of the domain:

$$
\dot Q_i = \int_{\Gamma_i} -k(T_h)\, \nabla T_h \cdot \mathbf{n} \, ds
$$

with the outward unit normal $\mathbf{n}$, so $\dot Q_i > 0$ when heat leaves.
It is in W in 3D and axisymmetric models (the measure carries $2 \pi r$), W/m
per unit depth in plane 2D and W/m² in 1D. In a steady state, with every outer
face either in a named boundary or insulated, the energy balance is
$\sum_i \dot Q_i = \int_\Omega Q \, dx$.

$\dot Q_i$ uses the gradient of the discrete field, which converges one order
slower than the field: $O(h^p)$ for $P_p$ elements. The balance therefore holds
up to that error, not to round-off. A variationally consistent flux (the
residual of the weak form tested with the boundary's shape functions) would be
exactly conservative; it is not implemented.

## Assumptions and limitations

Confirmed by the code, as of this version:

- **Isotropic properties.** $k$, $\rho$ and $c_p$ are scalars. $k$ may be
  tabulated in temperature; $\rho$ and $c_p$ must be constant in each region
  (a table is refused with an error).
- **Data that vary (ADR 0015).** $q$, $h$, $T_\infty$, $\varepsilon$,
  $T_{amb}$ and $Q$ may be expressions or tables in space, time and $T$; the θ
  scheme evaluates them at $t_n$ and $t_{n+1}$, and those that depend on $T$
  (and an $h$ that depends on time) are solved with Newton's method. $T_D$ may
  vary in space and time and is interpolated into the finite element space (so
  it is imposed at the nodes); the initial temperature may vary in space.
- **Radiation to the surroundings only.** Each radiating surface exchanges heat
  with a black enclosure at $T_{amb}$: gray, diffuse surface with a constant
  emissivity, no view factors, no surface-to-surface exchange, no
  participating medium.
- **Pure conduction in a solid.** No advection by a moving medium, no phase
  change, no contact resistance between regions.
- **Fixed time step.** No adaptive time stepping.
- **Physics on the whole domain.** The FEniCSx backend rejects a physics
  restricted to part of the geometry.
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
source and boundary data. Meshes with `max_size` 1/12, 1/24, 1/48.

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

### Boundary heat flow

`test_heat_boundary_flow.py`, values from `boundary_quantities`:

| Problem | Expected | Result |
| --- | --- | --- |
| Wall $L = 10$ cm, $k = 14.9$ W/(m·K), 473.15 K and 293.15 K on its faces, 1D, 2D and 3D (P1) | $\mp k \Delta T A / L$ on the hot and cold faces | Relative $10^{-14}$ (linear field) |
| Same wall, 2D, convection ($h = 50$) on the cold face | $\mp (T_0 - T_\infty) A / (L/k + 1/h)$ | Relative $10^{-14}$ |
| Same wall, $Q = 10^5$ W/m³, both faces at 293.15 K, 1D and 3D | $Q V / 2$ out of each face, sum $Q V$ | P2: relative $3 \times 10^{-13}$; P1 (10 cells): each face $Q (L - h)/2$, 10 % low, as the secant slope predicts |
| Pipe wall, $r_1 = 5$, $r_2 = 8$ cm, $H = 1$ cm, $k = 0.5$, 450 K and 290 K (axisymmetric) | $2 \pi k \Delta T H / \ln(r_2/r_1) = 10.6947$ W | Mesh 2, 1, 0.5 mm: P1 inner face 1.6e-2, 8.5e-3, 4.2e-3 (order 1); P2 1.7e-4, 4.8e-5, 1.2e-5 (order 2) |
| Kirchhoff wall above, $k(T)$ | $\mp h (T_s - T_\infty) = \mp 27703.3$ W/m² | P1 (5 mm): 0.7 % (hot), 0.9 % (cooled); P2: $5 \times 10^{-5}$, $8 \times 10^{-5}$ |
| Wall between fixed temperatures, transient to 20 000 s ($\gg L^2/\alpha$) | Steady value at the final time | Relative $10^{-6}$ |

### Steady limit and restart

- `test_heat_transient.py::test_long_transient_reaches_the_steady_state`: the
  steel wall above, from 20 °C, integrated to 50 000 s with backward Euler,
  ends at the steady solution (relative $10^{-9}$).
- `test_heat_transient.py::test_transient_after_stationary_stays_steady`: a
  Crank–Nicolson step that starts from the stationary result stays there
  (relative $10^{-10}$), which checks the restart between steps.
- `test_heat_transient.py::test_transient_without_density_is_reported`: a
  transient model without `density` is rejected before solving.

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
