# A PDE written in the model file (coefficient, general and weak forms)

Module `omphys-pde`, physics type `pde` (ADR 0026). This page states the
equation, its weak form, the assumptions and the verification.

- configuration and units (pure Python): `modules/pde/src/omphys_pde/domain/coefficient_form.py`;
- weak form (FEniCSx): `modules/pde/src/omphys_pde/infrastructure/fenicsx/formulation.py`;
- the core's part (a physics configured by the model): `omphys.domain.physics.configurable`.

## Strong form

For one scalar field $u$ with unit $[u]$, in the regions of the physics,

$$
d_a \frac{\partial u}{\partial t} + \nabla\cdot\Gamma + \beta\cdot\nabla u + a u = f,
\qquad \Gamma = -c\nabla u - \alpha u + \gamma ,
$$

with every term in the unit $[f]$ of the equation (the coefficient form,
without the second-order term $e_a\,\partial^2 u/\partial t^2$; in eigenfrequency
steps, $\mathbf{K}\phi = \omega^2 \mathbf{M}\phi$ with $M_{ij} = \int e_a \phi_i \phi_j$, and with
damping $(\lambda^2 \mathbf{M} + \lambda \mathbf{C} + \mathbf{K})\,u = 0$ with
$C_{ij} = \int d_a \phi_i \phi_j$). $c$ is a scalar or a matrix; $\alpha$, $\beta$, $\gamma$
are vectors. Units: $[d_a] = [f]\,\mathrm{s}/[u]$, $[c] = [f]\,\mathrm{m}^2/[u]$,
$[\alpha] = [\beta] = [f]\,\mathrm{m}/[u]$, $[\gamma] = [f]\,\mathrm{m}$,
$[a] = [f]/[u]$.

Boundary conditions: $u = r$ (`dirichlet`) and
$-\mathbf{n}\cdot\Gamma = g - q u$ (`flux`, $\mathbf{n}$ the outward normal, so
$g$ is an inward flux); elsewhere $\Gamma\cdot\mathbf{n} = 0$.

### General form

With `form: general` the model writes $\Gamma$ and $F$ as expressions of
$x$, $t$, $u$ and $\nabla u$ (`diff`), and may add a stored quantity $S(u)$:

$$
d_a \frac{\partial u}{\partial t} + \frac{\partial S(u)}{\partial t}
+ \nabla\cdot\Gamma = F ,
$$

with $[\Gamma] = [f]\,\mathrm{m}$, $[F] = [f]$, $[S] = [f]\,\mathrm{s}$
(the general form, without $e_a$, plus the conservative time
term of ADR 0024). The same boundary conditions hold with the written
$\Gamma$.

### Weak form written by the model

With `form: weak` the model writes the integrands $W$ (domain) and $W_b$
(boundary, `weak_contribution`) in the standard weak-form sign convention
(contributions sum to zero), with $v$ written `test(u)`:

$$
\int_\Omega W(u, v)\,dx + \sum \int_{\Gamma_b} W_b(u, v)\,ds = 0
\quad \text{for every } v ,
$$

and the time terms $d_a$, $S$ of the general form. Omphys solves the residual
$R(u; v) = \int d_a \partial_t u\, v + \int \partial_t S(u)\, v - \int W -
\sum \int W_b$ (plus the `flux` conditions). The checker proves that $W$ is
linear in $v$ (each additive term holds $v$ once, never inside a function,
power, denominator or condition) and that its unit is $[f][u]$ ($[f]\,\mathrm{m}\,[u]$
on a boundary). There is no strong form, so no sign convention for boundary
flows is guaranteed by construction: `flow` is still the consistent reaction
of the residual, and it is the outward flow of Γ when the weak form is the
integration by parts of $\nabla\cdot\Gamma$.

## Weak form

Multiplying by $v$ (zero where $u$ is fixed) and integrating $\nabla\cdot\Gamma$ by parts:

$$
\int_\Omega d_a \partial_t u\, v
+ \int_\Omega (c\nabla u + \alpha u)\cdot\nabla v + (\beta\cdot\nabla u + a u)\, v
+ \sum \int_{\Gamma_\text{flux}} q u v
= \int_\Omega \gamma\cdot\nabla v + f v + \sum \int_{\Gamma_\text{flux}} g v .
$$

The terms are split into the bilinear form $a$, the linear form $L$ and the
mass $m = \int d_a u v$; a term whose coefficient depends on $u$ itself (or,
in $a$, on time) goes to the nonlinear residual $N(u; v)$ solved by Newton's
method with the Jacobian from UFL. On `2d_axisymmetric` models the measures
carry $2\pi r$, so the same integrals give the physical divergence in
cylindrical coordinates (unlike codes where the user multiplies the
integrands by $r$). The consistent boundary flow (`flow`) is taken from the
residual of the weak form.

In the general form the residual is

$$
R(u; v) = \int_\Omega \Big(d_a \partial_t u + \partial_t S(u)\Big) v
- \int_\Omega \Gamma\cdot\nabla v + F v
- \sum \int_{\Gamma_\text{flux}} (g - q u) v ;
$$

$\int \Gamma\cdot\nabla v$ and $\int F v$ go to $L$ when they do not read
$u$ and to $N$ otherwise. With a storage, a transient step of the θ scheme
solves

$$
\int_\Omega \frac{\hat S(u^{n+1}) - \hat S(u^n)}{\Delta t} v
+ \theta\, \mathcal{R}(u^{n+1}) + (1 - \theta)\, \mathcal{R}(u^n) = 0 ,
\qquad \hat S(u) = d_a u + S(u),
$$

with $\mathcal{R}$ the spatial part of the residual: the difference of the
stored quantity is not θ-weighted, so it is conserved exactly from step to
step (ADR 0024), and Crank–Nicolson stays second order.

With $e_a$ (`mass`) the equation is of second order in time,

$$
\int_\Omega e_a \partial_{tt} u\, v + \int_\Omega d_a \partial_t u\, v + a(u, v)
+ N(u; v) = L(v),
$$

and a transient step solves it by the generalized-$\alpha$ method of the solids
([solid mechanics](solid-mechanics.md), ADR 0028): the spatial terms and the damping at
$t_{n+1-\alpha_f}$, the inertia at $t_{n+1-\alpha_m}$, second order for every $\rho_\infty$.
Multiplying by $\partial_t u$ gives the balance the manifest lists, for a symmetric $a$ that does
not depend on time:

$$
\frac{d}{dt}\Big(\tfrac12 \int_\Omega e_a (\partial_t u)^2 + \tfrac12 a(u, u)\Big)
+ \int_\Omega d_a (\partial_t u)^2 = L(\partial_t u) ,
$$

which the scheme keeps to round-off with $\rho_\infty = 1$. Its `flow` is the residual the step
made zero, inertia and damping included, at $t_{n+1-\alpha_f}$.

## Assumptions and limits

- One scalar field per physics; systems are several `pde` physics coupled
  through their expressions, which may read the other fields and their
  gradients (ADR 0018; ADR 0026, item 7). No off-diagonal time terms.
- No stabilisation: a cell Péclet number $|\beta| h / (2c)$ above 1 gives
  oscillations; `omphys run` notes the largest one when it exceeds 1.
- `damping` and `mass` may vary in space only. `mass` is refused with `storage`, and
  in a transient step where a region has none.
- `storage` may vary in space and with the physics' own field only (not in
  time, not with `diff`, not with other physics' fields).

## Verification

- **Damped modes** (`test_pde_damped_modes.py`, ADR 0051): an oscillator,
  $e_a\lambda^2 + d_a\lambda + a = 0$, to 1e-9; a bar with uniform damping, below and above the
  critical one, at rate 2 (P1) and 4 (P2); damping, or mass, on one half of the bar, against
  $k_1\coth(k_1/2) + k_2\coth(k_2/2) = 0$, $k^2 = (e_a\lambda^2 + d_a\lambda)/c$; a growing mode;
  a free bar, square and cube, the slowest modes and those around a frequency, with uniform
  damping (two and three copies of a mode) and with one half damped,
  $k_1\tanh(k_1/2) + k_2\tanh(k_2/2) = 0$, $k^2 = \lambda^2 + d\lambda + (m\pi)^2$;
  the solver itself against a dense one (`test_eigen_quadratic.py`). About a stationary solution: a uniform state,
  $\lambda^2 + d\lambda + (n\pi)^2 + s'(u_0) = 0$, stable and unstable, and one that varies, against finite differences.
- **Second-order modes** (`test_pde_wave_modes.py`, ADR 0051), serial and `mpirun -n 2`:
  membrane $\omega = \pi \sqrt{(m^2 + n^2)\,c / e_a}$ on the unit square, $\omega^2$ at rate 2
  (P1) and 4 (P2) with the repeated pair; a string of two densities,
  $\omega = 2 \arctan \sqrt 2$; the general form about a stationary solution; convection
  refused.

- **Second order in time** (`test_pde_inertia.py`, ADR 0028), serial and `mpirun -n 2`: the
  wave, telegraph and Klein–Gordon equations (and both terms together) against the closed form
  of a mode on a line and a square; manufactured solutions in time (rate 2) and space (P1, P2)
  with convection, boundary absorption, a cubic term and an axisymmetric body; the energy
  balance to round-off; two densities, a periodic travelling wave, Rayleigh damping, the general
  and the weak form, adaptive steps; plane elasticity as two coupled equations against
  `solid_mechanics`, to $5 \times 10^{-11}$.

Tests in `modules/pde/tests/integration/`, serial and `mpirun -n 2`:

- **Manufactured solutions** (`test_pde_mms.py`): the source and the boundary
  flux that make $u_m$ exact are built in UFL from the *strong* operator (not
  from the weak form), with the coefficients of the model file: a full
  non-symmetric diffusion matrix, $\alpha$, $\beta(x)$, $a$, $\gamma(y)$ and
  $f$ in plane 2D (P1, P2, P3); $c = 1 + u^2$, $a = 2 + u$, $q = 1 + u^2$
  (Newton) in plane 2D (P1, P2); a diagonal matrix in 3D (P1, P2); and the
  cylindrical case (P1, P2). Expected L2 rates $p + 1$. In time, with $d_a = 2$
  and convection: backward Euler rate 1, Crank–Nicolson rate 2.
- **Equivalence** (`test_pde_equivalence.py`): the heat equation written as a
  `pde` against `heat_transfer` (stationary P1 and P2, transient
  Crank–Nicolson P2), and advection–diffusion–reaction against
  `species_transport` (outflow as $q = \mathbf{u}\cdot\mathbf{n}$), and the
  $\sigma$ problem (electrode, ground, fed face, current source) against
  `electric_currents` (plane P1 and P2, axisymmetric P2): the same probe values
  to round-off and the same boundary flows (`flow` = `current`).
- **Sub-domain** (`test_pde_subdomain.py`, ADR 0025): the equation on the
  middle of three layers equals the same equation on a model of that layer
  alone (same nodes): flows to round-off, probes to $3 \times 10^{-16}$, no
  value in the other layers.
- **Closed forms**: $-c u'' + a u = 0$ against $\cosh(x/\ell)/\cosh(L/\ell)$
  (and its boundary flow $-c\tanh(L/\ell)/\ell$); the boundary layer
  $(e^{\mathrm{Pe}\,x} - 1)/(e^{\mathrm{Pe}} - 1)$.
- **Validation** (`test_pde_configure.py`): every rule, at its line and key.
- **Derivatives in coefficients** (`test_pde_mms.py`, `gradient_2d`): $c = 1 +
  0.5\,u_x^2 + 0.1\,u_y^2$ written with `diff`, the source built from the
  same $c$ in UFL: P1 1.93, P2 3.07 (unequal weights, so swapped derivatives
  would show).
- **`omphys verify`** (`test_pde_verify.py`): the command on linear (all
  coefficients), gradient-dependent and axisymmetric models gives L2/H1 rates
  2.15/1.08 (P1), 3.26/2.13 (P2), 3.25/2.13 (P2, `diff`), 3.12/2.09
  (axisymmetric P2) on three meshes; a weak form with a convection term
  altered gives an L2 rate of −0.19 and fails. With `--per-term` each term is
  verified with the diffusion beside it: every term 3.26/2.13 (P2) on the
  example, and a convection term of the wrong sign fails in the `convection`
  run only (L2 rate 0.00). The term runs hold the `flux` boundaries at the
  manufactured solution, and each `flux` condition gets a run of its own with
  the diffusion: 3.26/2.13 (P2) on the example, 2.16/1.08 (P1) on the linear
  model; a weak form that counts `g` twice fails the whole equation (L2 rate
  −0.06) and the condition's run only (L2 rate −0.06), every term passing at
  2.13–2.14 (P1).

- **General form** (`test_pde_general_form.py`, serial and `mpirun -n 2`):
  a regularised p-Laplacian ($p = 3$),
  $\Gamma = -(1 + x + \sqrt{1 + |\nabla u|^2})\nabla u$, $F = 1 - u^3$,
  Dirichlet and `flux` with absorption, source and boundary flux from the
  strong operator $\nabla\cdot\Gamma(u_m) - F(u_m)$: L2 rates 1.97 (P1),
  3.07 (P2). A storage $S = (2 + x)u$ with
  $\Gamma = -(1 + u^2/2)\nabla u$ and $u_m$ linear in $t$ (integrated
  exactly in time, so the error is spatial): 2.00 (P1), 3.08 (P2). A
  nonlinear storage $S = (2 + x)u + 0.1u^2$ with a conservative convection in
  $\Gamma$ and $F = -u/2$, P2 on 200 cells: backward Euler 0.98,
  Crank–Nicolson 2.02. Closed form through `omphys run`: $c\,u_t = D u_{xx}$
  written as `storage: c*u`, `flux: -D diff(u, x)`, $u(x, 0) = \sin(\pi x)$
  decays as $e^{-t/\tau}$ with $\tau = cL^2/(D\pi^2)$; $c = 1$: measured
  $\tau$ 1.013253 s against 1.013212 s; $c = 4$: 4.052858 s against
  4.052847 s, the probe within $5\times10^{-5}$ of the closed form; the
  manifest records `storage` with its SI unit and `term: storage`.
- **Systems** (`test_pde_system.py`, serial and `mpirun -n 2`): two `pde`
  physics reading each other's field and gradient,
  $-\nabla\cdot((1 + w^2)\nabla u) + \nabla w\cdot\nabla u + u = f_u$ and
  $\nabla\cdot(-\nabla w + \tfrac12\nabla u) + (1 + u^2)w = f_w$, with
  $u_m = \sin\pi X \sin\pi Y$, $w_m = X e^Y$ and the sources written by hand
  from the strong form; RMS of the pointwise errors on a 20 × 20 grid: P1
  1.98 ($u$) / 2.01 ($w$), P2 3.02 / 3.28, segregated and monolithic alike.
  A concentration drifting along the gradient of a `heat_transfer`
  temperature (Soret equilibrium) against $c_0 e^{-(D_T/D)(T - T_0)}$: 4e-10
  relative; Joule heating written into a `pde` heat equation against the
  parabola $\sigma E^2 x(L - x)/(2k)$: 7e-12 of its peak.

- **Weak form** (`test_pde_weak_form.py`, serial and `mpirun -n 2`): the
  nonlinear $-\int (1 + u^2)\nabla u\cdot\nabla v - \int (u^3 + u_x) v$ with a
  `weak_contribution` $(g - q u) v$ on one side, the source and the boundary
  data built in UFL from the strong operator $-\nabla\cdot((1 + u^2)\nabla u)
  + u^3 + u_x$: L2 rates 2.00 (P1), 3.08 (P2). `omphys verify` (residual MMS)
  on the same model: 2.17/1.08 (P1), 3.26/2.13 (P2). Equivalence through
  `omphys run`: the heat problem with a convection term in coefficient form
  and in weak form (stationary P1, P2; Crank–Nicolson P2) agree on the probes
  to $1.6\times10^{-14}$ relative and on the boundary flows to $5\times10^{-12}$;
  a nonlinear diffusion with a field-dependent source in general form and in
  weak form, to $3\times10^{-16}$; on an axisymmetric model (the weak form
  written without a factor $r$), to $3\times10^{-15}$.

## References

- ADR 0026 (`docs/adr/0026-generic-pde.md`).
