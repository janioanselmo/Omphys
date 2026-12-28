# Transport of a diluted species

Module `omphys-species`, physics type `species_transport`. This page states the
equations the module solves, how they are discretised (including the SUPG
stabilisation), what has been done to verify them, and walks through a first
model. Everything here follows the code:

- declarative interface (unknown, conditions, sources, property, units):
  `modules/species/src/omphys_species/domain/species_transport.py`;
- weak form (FEniCSx): `modules/species/src/omphys_species/infrastructure/fenicsx/formulation.py`;
- time integration (θ scheme, adaptive step, ADR 0023): `core/src/omphys/infrastructure/fenicsx/transient.py`.

Each setup of the physics is **one** species, diluted in a medium whose velocity
is given; a model holds several species as several setups, coupled by reactions
([Several species](#several-species), ADR 0035). The coupling with a computed
flow comes later.

## Strong form

Conservation of the moles of a species of molar concentration $c$ in a domain
$\Omega \subset \mathbb{R}^d$, $d = 1, 2, 3$, with outward unit normal
$\mathbf{n}$. The total molar flux is the diffusive flux (Fick's law) plus the
advective flux, $\mathbf{N} = -D \nabla c + \mathbf{u} c$, and

$$
\frac{\partial c}{\partial t} + \nabla \cdot (-D \nabla c + \mathbf{u} c) + k c = R
\quad \text{in } \Omega .
$$

| Symbol | Meaning | SI unit | Model file name |
| --- | --- | --- | --- |
| $c$ | molar concentration (the unknown) | mol/m³ | `concentration` (field variable) |
| $D$ | diffusivity (or an effective dispersion coefficient) | m²/s | `diffusivity` (material, $D \ge 0$; or source `diffusion`); 0 only in a transient step, see [No diffusion](#no-diffusion) |
| $\mathbf{u}$ | velocity of the medium, given | m/s | `velocity_x`, `velocity_y`, `velocity_z` (`velocity_r`, `velocity_z` axisymmetric) of the source `advection` |
| $k$ | first-order rate constant | 1/s | `rate_constant` (source `reaction`, $k \ge 0$) |
| $R$ | production per unit volume | mol/(m³·s) | `production_rate` (source `species_source`) |
| $r(c)$ | nonlinear consumption | mol/(m³·s) | sources `power_law_reaction`, `michaelis_menten` (below) |
| $N_0$ | inward normal molar flux | mol/(m²·s) | `molar_flux` (condition `molar_flux`) |
| $k_m$, $c_\infty$ | mass transfer coefficient, outer concentration | m/s, mol/m³ | condition `mass_transfer` |

All values are converted to SI at the boundary of the domain layer (ADR 0005).
The velocity, the rate constant, the production and every boundary value may be
expressions or tables in space and time (ADR 0015); none may depend on the
concentration, so the problem is linear, except the diffusivity (next section). For a divergence-free velocity the
advective term is the familiar $\mathbf{u} \cdot \nabla c$; the conservative form
is kept because it is the balance of moles for any given velocity and it makes
the boundary flows exact (below).

The velocity, the reaction and the production are *sources* of the model file:
each may name the regions where it acts (all of them by default). A physics takes
at most one `advection` source, and a velocity component along a coordinate the
model's space does not have (`velocity_z` in 2D) is refused when the model runs.

### Nonlinear kinetics

Two sources add a consumption $r(c)$, in mol/(m³·s), to the left-hand side of
the balance, $\partial_t c + \nabla \cdot \mathbf{N} + k c + r(c) = R$:

| Source | $r(c)$ | Parameters |
| --- | --- | --- |
| `power_law_reaction` | $k \, c_{ref} \, (c / c_{ref})^n$ | `rate_constant` $k$ (1/s, space and time), `order` $n \ge 0$ (constant), `reference_concentration` $c_{ref}$ (mol/m³, default 1 mol/m³) |
| `michaelis_menten` | $V_{max} \, c / (K_M + c)$ | `maximum_rate` $V_{max}$ (mol/(m³·s), space and time), `michaelis_constant` $K_M$ (mol/m³, $> 0$) |

The power law is written with a reference concentration so that $k$ has one
unit (1/s) whatever the order: with the default $c_{ref} = 1$ mol/m³, $k$ is
numerically the usual $k_n$ in SI units, (m³/mol)$^{n-1}$/s. Order 1 is the
linear `reaction`; order 0 is a constant consumption. Orders between 0 and 1
have an infinite slope at $c = 0$, where Newton's method may stall.

Both may follow **Arrhenius' law**: with `activation_energy` $E_a$ (J/mol),
`reference_temperature` $T_{ref}$ (K) and `temperature` $T$ (K), the rate
constant (or $V_{max}$) is multiplied by
$\exp(-E_a / R \, (1/T - 1/T_{ref}))$, $R = 8.314462618$ J/(mol·K). The three
come together (the model reports a partial set). $T$ may be a constant, an
expression in space and time, or the temperature field of a heat transfer
physics of the same model, `temperature: {expression: temperature}`, read like
any other physics' field (ADR 0018): solved in an earlier step, or iterated in
a coupled group. No coupling type is needed.

$r$ is evaluated at $c^+ = \max(c, 0)$: a numerical undershoot below zero does
not react (and a fractional power stays real). The term
$\int_\Omega r(c) \, v \, dx$ is a residual solved by Newton's method, its
Jacobian derived by UFL; with SUPG, $r(c)$ is part of the strong residual. These
kinetics are of one species; reactions between species come with several
species (`SPECIES_MULTIPLE`).

### Exchange with an immobile form

The source `immobile_exchange` (ADR 0061) holds part of the species at every point, in traps or
sorption sites of capacity $n$ (mol/m³). With $c_t$ the immobile concentration, per m³ of medium
like $c$,

$$
\frac{\partial c}{\partial t} + \nabla \cdot \mathbf{N} = -r, \qquad
\frac{\partial c_t}{\partial t} = r = k \, c^+ (n - c_t) - p \, c_t,
$$

$k$ the capture constant (m³/(mol·s)) and $p$ the release constant (1/s). $c_t$ is a state
variable (ADR 0042): in each step it is eliminated at every quadrature point by the time scheme of
the step, so the species' equation reads, for the θ scheme,

$$
c_t^{n+1} = \frac{c_t^n + \Delta t \, [(1 - \theta) \, r^n + \theta \, k c^+ n]}
{1 + \Delta t \, \theta \, (k c^+ + p)}
$$

and the only global unknown is $c$. Several sources are several such $c_t$.

- **Steady state:** $r = 0$ and $c_t = k c^+ n / (k c^+ + p)$, Langmuir's isotherm with
  $K = k / p$. The source has no term in a stationary step.
- **Fast exchange:** $c_t$ follows $c$ and the storage becomes
  $\left(1 + \dfrac{k p n}{(k c + p)^2}\right) \partial_t c$. Where few places are taken
  ($k c \ll p$) this is diffusion with $D_{\mathrm{eff}} = D / (1 + k n / p)$.
- **Conservation:** $\int (c + c_t)$ changes only by the flow through the boundaries, to the
  solver's tolerance. $c_t$ is kept at the nodes $\mathbf{x}_i$ of its element, so the exchange is
  integrated there, $\int r v \, dx \approx \sum_K \sum_i m_i^K r(\mathbf{x}_i) v(\mathbf{x}_i)$ with
  $m_i^K = \int_K \phi_i \, dx$ ($2 \pi r \, dx$ if axisymmetric): with P1, a lumped mass matrix.
  With other points each step would take (exact − interpolated) $c_t / \Delta t$ from the
  species, also at a steady state. On tetrahedra with P2 some $m_i$ are negative and the usual
  points are used: prefer P1 there.

How to use it: [Hold a species in traps or sorption sites](../how-to/hold-a-species-in-traps-or-sorption-sites.md).

### Variable diffusivity

The diffusivity may depend on the position, the concentration and the fields of
other physics:

- the material property `diffusivity` is a constant per region, or a table
  (ADR 0015) in `concentration` or in a field of another physics, such as
  `temperature`;
- the source `diffusion` gives it as an expression or table in space, the
  concentration or another physics' field, and replaces the material value in
  its regions (the material must still define `diffusivity`, which the source
  overrides). It may not vary in time.

```yaml
sources:
  - type: diffusion
    diffusivity: {expression: "1e-9[m^2/s]*(1 + 0.5[m^3/mol]*concentration)"}
```

A diffusivity in **another physics' field**, $D(T)$, is read through the fields
the backend hands the formulation (ADR 0018): the result of a heat transfer
physics solved in an earlier step, or its latest iterate in a coupled group. The
species problem stays linear in $c$.

A diffusivity in **the concentration**, $D(c)$, makes the problem nonlinear: the
diffusion term $\int_\Omega D(c) \nabla c \cdot \nabla v \, dx$ is a residual and
the backend solves with Newton's method, its Jacobian derived exactly by UFL
(the same path as the heat conductivity $k(T)$). Newton starts from the mean of
the constant concentrations given in the conditions. With SUPG the diffusive part
of the strong residual, $-\nabla \cdot (D(c) \nabla c)$, is in the residual too,
and the parameter $\tau$ takes $D$ at that starting concentration (a fixed value
per cell): $\tau$ only scales the added term, so the method stays consistent, and
the stabilised mass of a transient step stays constant.

In 1D the Kirchhoff transform $\phi(c) = \int_0^c D(s) \, ds$ turns steady
diffusion without sources into $\phi'' = 0$: $\phi$ is linear between two fixed
concentrations and the flux is $(\phi(c_0) - \phi(c_L)) / L$. P1 elements are
exact at the nodes when $D$ is linear in $c$ (the test below).

### Boundary conditions

| Type | Kind | Meaning |
| --- | --- | --- |
| `concentration` | Dirichlet | $c = c_0$; may vary in space, time and the fields of other physics; also on interfaces |
| `molar_flux` | Neumann | $-\mathbf{N} \cdot \mathbf{n} = N_0$, positive into the body; may vary in space, time, $c$ and the fields of other physics |
| `mass_transfer` | Robin | $-\mathbf{N} \cdot \mathbf{n} = k_m (c_\infty - c)$ |
| `outflow` | Robin | $-D \nabla c \cdot \mathbf{n} = 0$: the species leaves with the flow, $\mathbf{N} \cdot \mathbf{n} = (\mathbf{u} \cdot \mathbf{n}) c$ |
| `partition` | contact | $c_a = K c_b$, or $N = k (c_a - K c_b)$, with a continuous flux, on an interface |
| (none) | natural | impermeable, $\mathbf{N} \cdot \mathbf{n} = 0$ |

Where the velocity is tangent to the boundary (a wall), "impermeable" is the
usual zero diffusive flux. An *outlet* of the flow must have `outflow`: left
without a condition it would hold the species back (zero total flux). An inlet
takes either a fixed concentration or the inflow $N_0 = (-\mathbf{u} \cdot
\mathbf{n}) c_{in}$ as a `molar_flux` (the Danckwerts condition). This
conservative form (total flux on the boundary, exact `molar_flow`) is kept
(Jânio, 2026-12-09).

**Values that read fields.** A gas that dissolves as atoms, such as hydrogen in a metal, is in
equilibrium with the surface at Sieverts' law $c = K_s(T) \sqrt{p}$, and leaves it by
recombination at $K_r(T) \, c^2$:

```yaml
boundary_conditions:
  - type: concentration
    boundaries: fed
    concentration: {expression: "1.5[mol/m^3/Pa^0.5]*exp(-1200[K]/temperature)*sqrt(1e5[Pa])"}
  - type: molar_flux
    boundaries: free
    molar_flux: {expression: "-3e-4[m^4/mol/s]*exp(-900[K]/temperature)*concentration^2"}
```

- A `concentration` may read the fields of other physics, not the species' own. It is evaluated
  at the nodes before each solve of the species: once if the temperature was solved in an earlier
  step, or in every sweep of a coupled group. A coupled group whose fixed value reads a field of
  the group needs `coupling_strategy: segregated` (the default); the monolithic strategy refuses
  it. On an interface inside the physics, the field read must be continuous there: a
  temperature that a `thermal_contact` breaks on that face is refused.
- A `molar_flux` that reads the species' own concentration is a residual,
  $-\int_\Gamma N_0(c) \, v \, ds$, solved by Newton's method. Dissociation and recombination
  together are one flux, $N_0 = K_d \, p - K_r c^2$. The value is taken as written, also where a
  numerical undershoot makes $c$ negative.
- Where no condition or initial value gives a concentration to start from, Newton's method starts
  from 1 mol/m³: $c^2$ has no slope at zero.

### Partition between two materials

A species that dissolves differently in two materials has two concentrations on their interface.
At equilibrium their ratio is the partition coefficient, $K = c_a / c_b = S_a / S_b$ with $S$ the
solubilities (both Sieverts, or both Henry), and the flux is continuous. `partition` breaks $c$
along the interface ([ADR 0070](../adr/0070-solubility-jump-between-materials.md)); the first region
of `between` is $a$:

```yaml
boundary_conditions:
  - type: partition
    boundaries: joint          # an interface, {between: [coating, steel]}
    partition_coefficient: {expression: "0.05*exp(2500[K]/temperature)"}   # c_coating / c_steel
    # transfer_coefficient: 1e-6 m/s    # a slow surface: N = k (c_a - K c_b)
```

- Without `transfer_coefficient` the sides are at equilibrium, imposed by a coefficient $10^6$
  times what the cells beside the interface conduct: $c_a - K c_b$ is left near $10^{-6} h / L$ of
  the difference that drives the flux. With it, $N = k (c_a - K c_b)$, from $a$ into $b$.
- Both may vary in space and time and read a temperature that is continuous there, solved in the
  same step; not the concentration. Sieverts beside Henry, $c_a^2 \propto c_b$, is not linear and is not
  available.
- Not together with `immobile_exchange` in the same physics yet.
- $K \ne 1$ makes the matrix nonsymmetric: keep the direct solver (the default); `iterative` uses
  conjugate gradients.
- A region behind a `partition` may have a diffusivity of zero in a transient step: nothing
  enters it.

### No diffusion

A diffusivity of zero is accepted where every step that solves the species is transient and no
region diffuses. Each point then keeps its own balance, $\partial_t c = R - k c - r(c)$, and with a flow the
equation is pure transport (with SUPG, $\tau \to s h_e / (2 |\mathbf{u}|)$). A stationary step
refuses it: with neither diffusion nor storage nothing determines $c$, and the matrix is singular.

Zero in some regions only is refused too, unless a `partition` breaks the concentration. $c$ is continuous between regions, so it would enter the
still region by a row of cells, and the consistent mass matrix then makes the next nodes alternate:
at a face held at 1 mol/m³, −0.27, 0.072, −0.019 mol/m³, on any mesh. Leave out of the physics
(`regions:`) a material the species does not enter, and use `immobile_exchange` for what is held in
place beside a mobile form.

### Several species

Species $A_1, \dots, A_n$ diluted in the same medium each solve the equation above
with their own diffusivity, conditions and sources; they interact only through
the reactions, whose rates enter the production $R_i$ of each species:

$$
\frac{\partial c_i}{\partial t} + \nabla \cdot (-D_i \nabla c_i + \mathbf{u} c_i)
+ k_i c_i = R_i(c_1, \dots, c_n), \qquad i = 1, \dots, n.
$$

A model writes one `species_transport` setup per species, each naming its
concentration with `field` (ADR 0035; without it every setup would solve a field
called `concentration`, which no expression could tell apart). A reaction
$A \to B$ of rate $k c_A$ is written twice, as the balance of each species
demands: on A as a `reaction` of rate constant $k$ (or any consumption), on B as
a `species_source` whose `production_rate` reads A's field:

```yaml
physics:
  a:
    type: species_transport
    field: c_a
    sources: [{type: reaction, rate_constant: 4e-3 1/s}]
  b:
    type: species_transport
    field: c_b
    sources:
      - {type: diffusion, diffusivity: 5e-10 m^2/s}       # B's diffusivity
      - {type: species_source, production_rate: {expression: "4e-3[1/s]*c_a"}}
```

The `production_rate` may read any field of the other physics (other species,
a temperature) and the species' own concentration. A production in other fields
only is a known right-hand side for this species, $\int_\Omega R \, v \, dx$,
evaluated with the other concentrations the backend hands the formulation
(ADR 0018): the latest result of the species solved before it, or the latest
iterate of a group of species that read each other. A production in the
species' own concentration (an autocatalytic or reversible term written on one
side) goes to the nonlinear terms, $-\int_\Omega R(c_i, \dots) \, v \, dx$, and
is solved with Newton's method (exact UFL Jacobian), with SUPG like the other
sources.

The core orders the solves (ADR 0018): for $A \to B \to C$ each species reads
only the one before, so A, B and C are solved once each, in that order; a
reversible reaction $A \rightleftharpoons B$ makes A and B a coupled group, solved
segregated (each in turn until they agree, `coupling:` settings) or monolithic
(one Newton's method on both). In a transient step the group is solved at every
instant, and the θ scheme weights the production read from A at $t_n$ and
$t_{n+1}$ like B's own terms, so Crank-Nicolson stays second order in B (the batch
test below).

The material's `diffusivity` serves the species that give none; a species with
another diffusivity gives it with a `diffusion` source (a constant, or an
expression in space, its own concentration or other fields).

## Weak form

Find $c$, equal to the prescribed values on the Dirichlet boundaries, such that
for every test function $v$ vanishing there

$$
\int_\Omega \left( \frac{\partial c}{\partial t} v + D \nabla c \cdot \nabla v
- c \, \mathbf{u} \cdot \nabla v + k c v \right) dx
+ \sum_{\text{transfer}} \int_\Gamma k_m c v \, ds
+ \sum_{\text{outflow}} \int_\Gamma (\mathbf{u} \cdot \mathbf{n}) c v \, ds
= \int_\Omega R v \, dx + \sum_{\text{flux}} \int_\Gamma N_0 v \, ds
+ \sum_{\text{transfer}} \int_\Gamma k_m c_\infty v \, ds .
$$

The advective term is integrated by parts, so the natural condition is a zero
total flux. $c$ is approximated by continuous Lagrange elements of degree 1 or 2
(`discretization: {degree: 2}`, ADR 0017). On `2d_axisymmetric` models the
coordinates are $(r, z)$ and every integral carries the weight $2 \pi r$; with
that weight the same integrals are the weak form in cylindrical coordinates.

Terms whose coefficient depends on time (a velocity $\mathbf{u}(t)$, $k(t)$ or
$k_m(t)$) multiply the unknown, and the backend assembles the bilinear form once:
those terms are written as a residual and solved with Newton's method, which
converges in one iteration because they are linear.

### Stabilisation (SUPG)

The ratio of advection to diffusion over a cell is the cell Péclet number
$\mathrm{Pe} = |\mathbf{u}| h_e / (2 D)$, with $h_e = h / p$ the cell diameter
over the element degree. Above about 1 the Galerkin solution oscillates near
layers (the test above shows values 67 % above the data at $\mathrm{Pe} = 5$).
The advection source therefore applies, by default, the
streamline-upwind Petrov-Galerkin method (Brooks and Hughes, 1982): the test
function of every cell term becomes $v + \tau \, \mathbf{u} \cdot \nabla v$
against the strong residual

$$
r(c) = \frac{\partial c}{\partial t} + \mathbf{u} \cdot \nabla c
+ (\nabla \cdot \mathbf{u}) c - \nabla \cdot (D \nabla c) + k c - R ,
$$

so the method stays consistent (the exact solution satisfies it) and only adds
diffusion along the streamlines. When the velocity is that of a `laminar_flow` physics, read
component by component, the term $(\nabla \cdot \mathbf{u}) c$ is left out: it is zero for
the exact velocity, and with the discrete one it would make a uniform concentration vary
([conservation](laminar-flow.md#heat-and-species-carried-by-the-flow), ADR 0063). The parameter is the optimal one of the 1D
problem,

$$
\tau = s \, \frac{h_e}{2 |\mathbf{u}|}
\left( \coth \mathrm{Pe} - \frac{1}{\mathrm{Pe}} \right) ,
$$

which tends to $s h_e^2 / (12 D)$ as $\mathrm{Pe} \to 0$: the added term fades where
diffusion dominates, so SUPG may stay on everywhere. With P1 elements in 1D and
$s = 1$ the stationary solution is exact at the nodes for any Péclet number.
The factor $s$ is `streamline_stabilization` on the advection source: 1 by
default (decision, Jânio, 2026-12-09), $s = 0$ switches SUPG off, and values up
to 2 are accepted for tuning.
On axisymmetric models the divergences of $\mathbf{u}$ and $D \nabla c$ in $r(c)$
are the cylindrical ones. $\tau$ does not depend on the time step, and the
stabilised mass term $\int_\Omega c \, \tau \, \mathbf{u} \cdot \nabla v \, dx$
needs a velocity constant in time. Hence the rule in a transient step whose
velocity depends on time: SUPG is off by default there ($s = 0$), and an
explicit $s > 0$ is refused with an error.

*Quadrature.* With the stabilisation all the volume terms, those tested with $v$
included, share one quadrature degree, so that the parts of $r(c)$ cancel at the
same points and a stiff reaction is sampled as finely in both: the largest degree
UFL estimates for them without $\tau$, plus the largest degree of $\mathbf{u}$ and $D$
plus 2 (plus 0 where both are constant on each cell). Productions, reactions, tables and expressions
count their full degree. For a Poiseuille profile it is 8 with P1 and 10 with P2,
where UFL's own estimate, which adds up every square root, quotient and hyperbolic
tangent of $\tau$, gives 18 and 20. Curved cells add the degree of their Jacobian
determinant, and the field of another physics (the temperature in a rate, another
species) counts with the degree of its own `discretization`. A
`discretization.quadrature_degree` in the model sets the degree of every term. Heat
transfer uses the same rule ([Heat transfer](heat-transfer.md) explains it).

### Boundary molar flow

After solving, the molar flow through each named boundary,

$$
\dot n = \int_\Gamma \mathbf{N} \cdot \mathbf{n} \, ds
= \int_\Gamma (-D \nabla c + \mathbf{u} c) \cdot \mathbf{n} \, ds ,
$$

positive when the species leaves, is written to `manifest.json` and printed by
`omphys run` as `molar_flow`: in mol/s in 3D and axisymmetric models, mol/(m·s)
(per metre of depth) in plane 2D and mol/(m²·s) in 1D. It is the *consistent*
flow, obtained from the residual of the weak form, not from the gradient of the
discrete field: it includes the advective part, and the flows of all boundaries
add up to the production minus the consumption and the storage exactly, also
with SUPG (its terms vanish when tested with 1).

## Time

A transient step adds $\int_\Omega \partial_t c \, v \, dx$ and needs an initial
concentration (`initial: {concentration: ...}`, which may vary in space). The
backend uses the θ scheme, backward Euler or Crank-Nicolson (with backward
Euler start-up steps), with a fixed or adaptive step (ADR 0023), exactly as for
heat transfer. No material property is needed besides the diffusivity (the
storage coefficient is 1: a porous medium with porosity comes later).

## Verification

The tests are in `modules/species/tests/integration/`; all of them also run with
`mpirun -n 2`.

- **Manufactured solutions** (`test_species_mms.py`): diffusion, advection by a
  velocity with nonzero divergence (an expression in 2D and axisymmetric) and a
  reaction, with a fixed concentration and an inward molar flux. L2 rate against
  the mesh size:

  | Model | P1 ($s = 0$) | P1 + SUPG (default) | P2 ($s = 0$) | P2 + SUPG (default) |
  | --- | --- | --- | --- | --- |
  | plane 2D | 2.01 | 2.00 | 3.02 | 3.02 |
  | 3D | 2.04 | 1.94 | 2.95 | 2.94 |
  | 2d_axisymmetric | 2.01 | 2.01 | 2.98 | 2.98 |

  In time (1D, P2, $c = 1 + \sin(\pi x) \cos t$, cell Péclet number 1.25):
  backward Euler 0.98 and Crank-Nicolson 2.05, with and without SUPG (so the
  stabilised mass is consistent).
- **Closed-form solutions** (`test_species_analytic.py`), through `omphys run`:
  - diffusion into a semi-infinite medium from a fixed concentration,
    $c = c_0 \operatorname{erfc}(x / 2\sqrt{D t})$: relative error at the probes
    below $10^{-3}$ with backward Euler (0.01 s steps) and below
    $5 \times 10^{-5}$ with adaptive Crank-Nicolson; inflow
    $c_0 \sqrt{D / \pi t}$ to $4 \times 10^{-4}$ (backward Euler, at the final
    instant) and $3 \times 10^{-6}$ (Crank-Nicolson, at the middle of the last step);
  - steady diffusion-reaction in a slab, $c = c_0 \cosh(m (L - x)) / \cosh(m L)$
    with $m = \sqrt{k / D}$: concentrations and inflow $D c_0 m \tanh(m L)$ to
    $4 \times 10^{-5}$ (P1) and $10^{-9}$ (P2);
  - steady advection-diffusion between two fixed concentrations,
    $c = (e^{\mathrm{Pe}} - e^{\mathrm{Pe}\,x/L}) / (e^{\mathrm{Pe}} - 1)$: Galerkin
    at $\mathrm{Pe} = 20$ (cell Péclet number 0.1), nodal error $1.2 \times 10^{-3}$;
    SUPG ($s = 1$ given or by default) at $\mathrm{Pe} = 20$ and $\mathrm{Pe} = 200$
    (cell Péclet number 5), nodal error $10^{-15}$, where Galerkin
    (`streamline_stabilization: 0`) overshoots by 67 % at $\mathrm{Pe} = 200$;
  - advection with an outflow and a reaction (Danckwerts), steady and with
    coefficients that depend on time (Newton's method, transient to steady state,
    where SUPG is off by default): $c(L)$ and both flows to $10^{-9}$ (P2);
  - mass transfer through a slab in 1D, 2D and 3D,
    $N = (c_0 - c_\infty) / (L / D + 1 / k_m)$, exact, in mol/(m²·s), mol/(m·s)
    and mol/s; slab fed with a molar flux; uniform production between two faces
    at zero concentration ($R L / 2$ per face and $R L^2 / 8 D$, exact with P2);
  - radial diffusion through a cylindrical shell (axisymmetric),
    $\dot n = 2 \pi D H c_1 / \ln(r_2 / r_1)$: relative error $1.8 \times 10^{-4}$
    (P1) and $4 \times 10^{-8}$ (P2).
- **Exchange with an immobile form** (`test_species_immobile_exchange.py`): closed box against
  the closed form of $c_t(t)$, orders 0.99 (backward Euler) and 1.94 (Crank-Nicolson), with
  $c + c_t$ constant to $10^{-9}$, and to $10^{-8}$ (round-off) at $k \Delta t = 4 \times 10^{7}$ m³/mol; manufactured
  solution with $k(x, t)$, orders 2.00 (P1), 3.00 (P2), 0.98 and 1.91 in time; a box with a
  gradient on ten cells keeps its matter to $10^{-9}$ over 50 steps; the steady flow through full
  sites is $D c_0 / L$ to $10^{-12}$; with fast exchange a cosine decays at
  $D \pi^2 / (1 + k n / p)$ to $3.3 \times 10^{-6}$; carried by a solved flow in
  `modules/flow/tests/integration/test_flow_solutal.py`, and solved with a flow that it drives in
  `test_flow_species_group.py`. Comparison with an open reference code:
  `benchmarks/validation/hydrogen_permeation_reference`.
- **Variable diffusivity** (`test_species_variable_diffusivity.py`):
  - Kirchhoff transform in 1D, $D = D_0 (1 + b c)$ between $c_0 = 2$ and
    $c_L = 0.5$ mol/m³, as an expression and as a material table: P1 nodal
    error $2 \times 10^{-11}$, flows to $5 \times 10^{-9}$ (Newton's
    tolerance); a long transient reaches it to $3 \times 10^{-11}$;
  - $D(T)$ from a heat transfer physics solved in a first step (a linear
    temperature, $D$ linear in $T$), as a material table in `temperature` and as
    an expression of `temperature`:
    $c = c_0 - (c_0 - c_L) \ln(1 + 2 x / L) / \ln 3$, P2, nodal error and flow
    to $4 \times 10^{-9}$;
  - manufactured solution in plane 2D with $D = D_0 (1 + b c^2)$, advection and a
    reaction (Newton's method): L2 rates P1 2.00 (2.00 with SUPG), P2
    3.02 (3.02 with SUPG).
- **Boundary values that read fields, and no diffusion** (`test_species_field_conditions.py`):
  - recombination $K_r c^2$ at the far face of a slab, $D (c_0 - c_L) / L = K_r c_L^2$, and on both
    faces of a slab with a uniform production ($R L / 2$ each, no fixed value anywhere):
    concentrations and flows to $10^{-9}$;
  - Sieverts' law at a temperature the heat equation gives, in the same step or an earlier one, with
    the species in one of two layers, and with a thermal contact on its face: flow to $10^{-9}$;
  - manufactured solutions in plane 2D: with $K_r c^2$ on a side, rates 2.09 (P1) and 2.79 (P2);
    with $c = a T^3$ fixed on every side, 1.97 and 2.80 (errors at 122 probes);
  - a fixed $c = a T(t)$, exact in time with backward Euler and Crank-Nicolson;
  - $D = 0$: each point decays as $e^{-k t}$; a hill carried by a flow over half the domain, largest
    error below 2 %.
- **Partition** (`test_species_partition.py`): permeation through two layers,
  $N = (c_1 - K c_2) / (L_a / D_a + K L_b / D_b + 1/k)$, for $K$ from $10^{-4}$ to $10^4$, P1 and P2,
  at equilibrium and with a finite $k$, with $K(T)$ at a computed temperature and with $D(c)$ in one
  layer; a manufactured solution in plane 2D with $K = 0.1$ and diffusivities 100 times apart; a
  closed box that keeps its amount and ends at $c_a = K c_b$, with both schemes.
- **Nonlinear kinetics** (`test_species_kinetics.py`):
  - batch reactor (a closed bar with a uniform start), Crank-Nicolson, 0.002 s
    steps: second order $c = c_0 / (1 + k c_0 t)$, relative error $9 \times 10^{-7}$;
    Michaelis-Menten $K_M \ln(c_0 / c) + c_0 - c = V_{max} t$, $2 \times 10^{-7}$; first
    order with Arrhenius' law at a constant temperature, $3 \times 10^{-6}$, and at the
    temperature of a heat transfer physics solved in a first step, the same;
  - steady Michaelis-Menten slab (fixed concentration, impermeable end),
    against a finite difference reference extrapolated to $O(h^4)$: P2,
    $3 \times 10^{-9}$ (Thiele modulus 5); inflow against the first integral
    $D c'(0) = \sqrt{2 D V_{max} [c_0 - c_L - K_M \ln((K_M + c_0)/(K_M + c_L))]}$,
    $2 \times 10^{-11}$;
  - manufactured solution in plane 2D with a second-order and a
    Michaelis-Menten consumption and advection: L2 rates P1 2.02 (1.99 with
    SUPG), P2 3.02 (3.02 with SUPG).
- **Several species** (`test_species_multiple.py`), through `omphys run`, each
  species with its own `field`:
  - manufactured solution of a reversible pair $A \rightleftharpoons B$ (a two-way
    coupled group, segregated to a tolerance of $10^{-11}$) on the unit square,
    $a = \sin \pi x \sin \pi y$, $b = 16 x (1-x) y (1-y)$, different diffusivities;
    RMS error over a 7 × 7 grid of probes, rates between the two finest meshes
    (unstructured, so the rate between the coarser pair varies): P1 2.22 (A) and
    2.08 (B), P2 2.90 and 2.87;
  - steady consecutive reaction $A \to B \to$ in a slab (A fixed at the surface,
    B swept away there, both impermeable at the centre), against
    $c_A = c_0 \cosh(m_1 (L-x)) / \cosh(m_1 L)$ and
    $c_B = \alpha [\cosh(m_1 (L-x)) - \cosh(m_1 L) \cosh(m_2 (L-x)) / \cosh(m_2 L)]$,
    $m_i = \sqrt{k_i / D_i}$, $\alpha = k_1 c_0 / (\cosh(m_1 L)(k_2 - D_B m_1^2))$:
    P2, concentrations and both surface flows to $3 \times 10^{-10}$; the same with A's
    consumption written as a production in its own concentration (Newton's method);
  - batch $A \to B \to$ (uniform, transient, Crank-Nicolson),
    $c_B = c_0 k_1 / (k_2 - k_1) (e^{-k_1 t} - e^{-k_2 t})$: errors at $t$ = 1 s
    $1.1 \times 10^{-4}$ (A) and $3.4 \times 10^{-5}$ (B) with 0.025 s steps, order
    2.00 to 2.06 in both.
- **Decay rates with a flow** (`test_species_carried_modes.py`, ADR 0051; first 3 modes):
  - wash-out of a bar with $c = 0$ at the inlet, an outflow and a first-order reaction at
    $vL/D = 10$, $\lambda = D (\mu/L)^2 + v^2/(4D) + k$ with
    $\tan\mu = -2D\mu/(vL)$: rates 2.00 (P1) and 3.99–4.00 (P2), $1.2 \times 10^{-7}$ at
    most with 80 P2 cells;
  - a cylinder drawn out along its axis (axisymmetric, $\mathbf{u} = (-qr/2, qz)$), against
    the two 1D problems it separates into: rates 3.83–3.99 (P2), $4.6 \times 10^{-6}$ at most.
- **Examples** (`test_species_example.py`): the reactive channel below against its
  plug-flow solution, and `examples/species/consecutive_reactions` (the slab
  above with a catalyst's values) against its closed form.

## Tutorial: a reactive channel

The example `examples/species/reactive_channel/model.yaml` is a channel 1 m
long and 10 cm high. A species enters at 1 mol/m³, is carried by a uniform flow
at 1 mm/s, disperses ($D = 10^{-6}$ m²/s) and decays ($k = 10^{-3}$ 1/s):

```yaml
physics:
  species:
    type: species_transport
    boundary_conditions:
      - {type: concentration, boundaries: inlet, concentration: 1 mol/m^3}
      - {type: outflow, boundaries: outlet}
    sources:
      - {type: advection, velocity_x: 1 mm/s}
      - {type: reaction, rate_constant: 1e-3 1/s}
```

The walls have no condition, so they are impermeable. On the 1 cm mesh the cell
Péclet number is $10^{-3} \times 0.01 / (2 \times 10^{-6}) = 2.5$: SUPG, on by
default, keeps the solution free of oscillations.
Check and run it:

```bash
uv run omphys validate examples/species/reactive_channel/model.yaml
omphys run examples/species/reactive_channel/model.yaml   # needs the FEM engine (WSL2, conda or Docker)
```

`omphys run` prints

```text
species.concentration: 0.368605 to 1 mol/m**3
species.molar_flow through inlet: -0.0001001 mol/(m*s)
species.molar_flow through outlet: 3.68612e-05 mol/(m*s)
```

With a uniform flow the concentration only varies along the channel and solves
$D c'' - u c' - k c = 0$ with $c(0) = 1$ and $c'(L) = 0$; its decaying root is
$\lambda = (u - \sqrt{u^2 + 4 k D}) / (2 D) = -0.99900$ 1/m (the plug-flow value
$-k/u = -1$, nudged by dispersion), so $c(L) = 0.36861$ mol/m³ and the outlet
carries $u \, c(L) \, H = 3.6861 \times 10^{-5}$ mol/(m·s), as computed. The
difference between inlet and outlet, $6.32 \times 10^{-5}$ mol/(m·s), is what
the reaction consumes. To see the transient filling of the channel, make the
step `{type: transient, span: {end: 2000 s, step: 20 s}}` and add
`initial: {concentration: 0 mol/m^3}` to the physics.

## References

- R. B. Bird, W. E. Stewart and E. N. Lightfoot, *Transport Phenomena*, 2nd ed.,
  Wiley, 2002, chapters 17-19 (Fick's law, diffusion with reaction, the slab and
  the semi-infinite medium).
- J. Crank, *The Mathematics of Diffusion*, 2nd ed., Oxford University Press,
  1975, §2.3 (error-function solution).
- R. A. Causey, "Hydrogen isotope retention and recycling in fusion reactor plasma-facing
  components", *Journal of Nuclear Materials* 300 (2002) 91-117 (Sieverts' law, recombination).
- A. N. Brooks and T. J. R. Hughes, "Streamline upwind/Petrov-Galerkin
  formulations for convection dominated flows with particular emphasis on the
  incompressible Navier-Stokes equations", *Computer Methods in Applied
  Mechanics and Engineering* 32 (1982) 199-259.
- P. V. Danckwerts, "Continuous flow systems: distribution of residence times",
  *Chemical Engineering Science* 2 (1953) 1-13 (outlet condition).
