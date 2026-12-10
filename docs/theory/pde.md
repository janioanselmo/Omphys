# A PDE written in the model file (coefficient form)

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

with every term in the unit $[f]$ of the equation (COMSOL's coefficient form,
*Reference Manual* 6.4, eq. 16-2, without the second-order term $e_a$, which
is not solved yet). $c$ is a scalar or a matrix; $\alpha$, $\beta$, $\gamma$
are vectors. Units: $[d_a] = [f]\,\mathrm{s}/[u]$, $[c] = [f]\,\mathrm{m}^2/[u]$,
$[\alpha] = [\beta] = [f]\,\mathrm{m}/[u]$, $[\gamma] = [f]\,\mathrm{m}$,
$[a] = [f]/[u]$.

Boundary conditions: $u = r$ (`dirichlet`) and
$-\mathbf{n}\cdot\Gamma = g - q u$ (`flux`, $\mathbf{n}$ the outward normal, so
$g$ is an inward flux); elsewhere $\Gamma\cdot\mathbf{n} = 0$.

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
cylindrical coordinates (unlike COMSOL's PDE interfaces, where the user
multiplies by $r$). The consistent boundary flow (`flow`) is taken from the
residual of the weak form.

## Assumptions and limits

- One scalar field per physics; systems are several `pde` physics coupled
  through their expressions (ADR 0018), not yet tested here.
- No stabilisation: a cell Péclet number $|\beta| h / (2c)$ above 1 gives
  oscillations; `omphys run` notes the largest one when it exceeds 1.
- `damping` may vary in space only; `mass` is refused in transient steps.

## Verification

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

## References

- COMSOL Multiphysics 6.4, *Reference Manual*, chapter 16, "Equation-Based
  Modeling" (the coefficient form and its units).
- ADR 0026 (`docs/adr/0026-generic-pde.md`).
