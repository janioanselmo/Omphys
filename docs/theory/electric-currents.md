# Electric currents

Module `omphys-electric`, physics type `electric_currents` (ADR 0018). This page
states the equations the module solves, how they are discretised, what has been
done to verify them, and walks through a first model. Everything here follows
the code:

- declarative interface (unknown, conditions, property, units):
  `modules/electric/src/omphys_electric/domain/electric_currents.py`;
- weak form (FEniCSx): `modules/electric/src/omphys_electric/infrastructure/fenicsx/formulation.py`;
- transient steps (quasi-static, or integrated in time with the electroquasistatic
  formulation): `core/src/omphys/infrastructure/fenicsx/transient.py`.

## Strong form

Conduction of a direct (or slowly varying) current in a conductor
$\Omega \subset \mathbb{R}^d$, $d = 1, 2, 3$, with outward unit normal
$\mathbf{n}$. Ohm's law gives the current density from the electric potential
$V$, $\mathbf{J} = -\sigma \nabla V$, and charge conservation without
accumulation gives

$$
\nabla \cdot \mathbf{J} = -\nabla \cdot (\sigma \nabla V) = Q_j
\quad \text{in } \Omega .
$$

| Symbol | Meaning | SI unit | Model file name |
| --- | --- | --- | --- |
| $V$ | electric potential (the unknown) | V | `electric_potential` (field variable) |
| $\sigma$ | electrical conductivity | S/m | `electrical_conductivity` (material, $\sigma \ge 0$) |
| $Q_j$ | current injected per unit volume | A/m³ | `current_source` (source `current_source`) |
| $J_n$ | inward normal current density | A/m² | `current_density` (condition `normal_current_density`) |

All values are converted to SI at the boundary of the domain layer (ADR 0005),
so `10 mV` or `5.96e7 S/m` may be written as they are. The conductivity may be
constant per region or a table in the potential, $\sigma(V)$; one that depends on
the temperature needs the coupling of ADR 0018 (Joule heating, a later module).

### Boundary conditions

| Type | Kind | Meaning |
| --- | --- | --- |
| `electric_potential` | Dirichlet | $V = V_0$ (an electrode); may vary in space and time |
| `ground` | Dirichlet | $V = 0$ |
| `normal_current_density` | Neumann | $-\mathbf{J} \cdot \mathbf{n} = J_n$, positive into the body |
| `total_current` | Neumann | $J_n = I / A$, with $A$ the area of the boundaries given, together; $V$ may vary over them |
| (none) | natural | insulation, $\mathbf{J} \cdot \mathbf{n} = 0$ |
| `electrical_contact` | contact (interface) | $J_n = (V_a - V_b)/R_c$, the potential jumps |
| `thin_resistive_layer` | contact (interface) | the same with $R_c = d/\sigma_l$ |

`electric_potential` and `ground` may also be placed on an interface between
regions (a thin electrode); the two contact conditions go only on interfaces
(see [Contact resistance](#contact-resistance)). A model needs at least one fixed
potential for the problem to have a unique solution.

## Weak form

Find $V$, equal to the prescribed values on the Dirichlet boundaries, such that
for every test function $v$ vanishing there

$$
\int_\Omega \sigma \nabla V \cdot \nabla v \, dx
= \int_\Omega Q_j v \, dx + \sum_{\text{current}} \int_\Gamma J_n v \, ds .
$$

$V$ is approximated by continuous Lagrange elements of degree 1, 2 or 3
(`discretization: {degree: 2}`, ADR 0017). On `2d_axisymmetric` models the
coordinates are $(r, z)$ and every integral carries the weight $2 \pi r$, which
is all the scalar operator needs. With $\sigma(V)$ the conduction term is
written as a residual and solved with Newton's method, starting from the mean of
the fixed potentials.

### Boundary current

After solving, the current through each named boundary,

$$
I = \int_\Gamma \mathbf{J} \cdot \mathbf{n} \, ds ,
$$

positive when current leaves the body, is written to `manifest.json` as
`current`: in A in 3D and axisymmetric models, A/m (per metre of depth) in plane
2D and A/m² in 1D. It is the *consistent* current, obtained from the residual of
the weak form, not from the gradient of the discrete field: the currents of all
boundaries add up to the injected current exactly, and through an electrode they
converge faster than the gradient.

### Current density field

The current density

$$
\mathbf{J} = -\sigma \nabla V \quad (\text{A/m}^2)
$$

is written after the solve as the derived field `current_density`: a vector with
one component per coordinate ($(J_x, J_y, J_z)$, $(J_r, J_z)$ on axisymmetric
models), a scalar $J_x$ in 1D. It is the $L^2$ projection of $-\sigma \nabla V_h$
onto *discontinuous* Lagrange elements of one degree less than the potential's
(DG0 for P1, DG1 for P2), the space the gradient of the discrete potential lives
in: with a conductivity constant in each cell the projection changes nothing,
so the field is $-\sigma \nabla V_h$ itself, cell by cell. It keeps what a
continuous field would smear: the jump of the tangential current between
materials of different conductivity (the normal current is continuous, the
tangential one jumps with $\sigma$) and the field on both sides of a contact. With
$\sigma(V)$ or $\sigma(T)$ the conductivity of the solution is used. It converges
in $L^2$ with order $p$ for P$p$ (one less than the potential).

Files: `<stem>_current_density`, in the model's output formats. XDMF holds a
discontinuous field only as cell values: DG0 is written as it is, a higher degree
at each cell's midpoint, and then the field also goes, at its own degree, to the
lossless `<stem>_current_density.bp` folder (with XDMF). VTK (for FreeCAD) gets it
as a discontinuous field of the mesh's degree, each cell with its own nodal values,
as point data. Its range is in the run report and `manifest.json`. The current
through a boundary is `current` (consistent), not an integral of this field.

### Electric field (ADR 0040)

The electric field $\mathbf{E} = -\nabla V$ and its norm $|\mathbf{E}|$ (V/m) are
written next to it as `electric_field` and `electric_field_norm`, in the same
discontinuous space: $\mathbf{E}$ is $-\nabla V_h$ exactly, and $|\mathbf{E}|$ is
interpolated from it (constant per cell for P1, exact at the nodes of DG$(p-1)$
above). Both are sampled on the probes (`<stem>_electric_field_norm_probes.csv`)
and, with `output.region_aggregates`, the norm's minimum, maximum and mean per
region go to the manifest. `test_electric_field_output.py` checks two layers in
series (1D, P1 and P2: $E_i = j/\sigma_i$ to 1e-9 in the field, the probes and the
aggregates) and the radius-weighted mean of $|\mathbf{E}|$ between coaxial
cylinders, $2U/((r_1 + r_2)\ln(r_2/r_1))$, to 5e-8.

## Contact resistance

Two conductors pressed, bolted or clamped together touch only at asperities, and
an oxide film may cover them: the joint adds a resistance that the bulk
conductivities do not give. On an interface $\Gamma$ between a first region $a$
and a second $b$ (`between: [a, b]`, ADR 0020) the condition `electrical_contact`
models it as a jump of the potential proportional to the current crossing it:

$$
-\sigma_a \nabla V_a \cdot \mathbf{n} = -\sigma_b \nabla V_b \cdot \mathbf{n}
= J_n = \frac{V_a - V_b}{R_c} \quad \text{on } \Gamma ,
$$

with $\mathbf{n}$ the normal from $a$ into $b$, $J_n$ the current density from $a$
into $b$ and $R_c$ the contact resistance per unit area, in Ω·m² (`ohm*m^2`;
`0.1 ohm*cm^2` is $10^{-5}$ Ω·m²). A joint of area $A$ has the resistance $R_c / A$.
Charge is conserved across the joint (the current density is continuous); only
the potential jumps. `thin_resistive_layer` is the same condition for a thin layer
of thickness $d$ and conductivity $\sigma_l$ (an oxide, a coating, a conductive
glue), $R_c = d / \sigma_l$: the layer is not meshed and the current along it is
neglected (a thin *conductive* layer that carries current along the interface is a
different model, not available yet). $R_c$, $d$ and $\sigma_l$ may vary in space
and time, not with the potential.

**Discretisation** (ADR 0020, J2). The regions are grouped into continuity groups
(regions joined through faces without a contact condition); each group gets its own
potential, on its part of the mesh, and the groups are coupled through the contact
interfaces by

$$
\int_\Gamma g_c \, (V_a - V_b)(v_a - v_b) \, dS , \qquad g_c = \frac{1}{R_c}
\ \text{or} \ \frac{\sigma_l}{d}
$$

in one system: the term is the weak form of the condition above, added to the
weak form of each conductor. It is the same machinery as the thermal contact
resistance of heat transfer ([theory](heat-transfer.md)), so continuity groups,
the rules (one contact condition per interface, no fixed potential on it, regions
not joined elsewhere) and the output (one XDMF file per group, one VTK file with
the jump) are the same. A conductivity tabulated in the potential is solved by
Newton's method on the coupled system. Keep $R_c$ above about
$10^{-6} h / \sigma$ ($h$ the element size at the interface): below it the matrix is
ill-conditioned and the contact is perfect anyway (the bound measured for heat,
[model file reference](../reference/model-physics.md#contact-resistance)).

**Current and power through the contact.** The current crossing the contact is
reported as `current` on the interface, once per side (`from`/`to`, opposite
values), taken from the residual of each side: it equals the current through the
electrodes to round-off. The power the contact dissipates,

$$
P_c = \int_\Gamma \frac{(V_a - V_b)^2}{R_c} \, dS = \int_\Gamma R_c J_n^2 \, dS ,
$$

is reported as `contact_power` (W in 3D and axisymmetric models, W/m in plane 2D,
W/m² in 1D).

**In time.** In a transient step the coupled system is solved at each instant with the
data of that instant ([quasi-static](#time-quasi-static)), so in a series
$J(t) = U(t) / (L_1/\sigma_1 + R_c(t) + L_2/\sigma_2)$. The matrix is factorised once, unless
$R_c$ varies in time or $\sigma$ depends on the potential (Newton's method).

**Not yet.** A contact in a monolithic group, which is refused with a message. With
`joule_heating`, $P_c$ is a heat source of the heat physics on the same interface
([Joule heating](multiphysics.md#joule-heating)).

## Time: quasi-static

By default the physics has no time derivative: charge relaxation in a conductor
($\varepsilon / \sigma$, about $10^{-19}$ s in copper) is far faster than any
thermal or mechanical time scale. In a transient step (for instance one shared
with heat transfer) it is solved as a stationary problem at each instant of the
span, the first included, with the potentials and currents of that instant. It
needs no initial value; the scheme and `adaptive` of the step do not apply to
it. Displacement currents and induction are neglected (DC, or AC well below the
frequencies where they matter).

## Time: electroquasistatic (ADR 0044)

A thin dielectric layer (a cell membrane, an oxide, a coating) charges with a
time constant of its own, which a pulse may not outlast. The option
`formulation: electroquasistatic` keeps the displacement current
$\partial \mathbf{D} / \partial t$, $\mathbf{D} = -\varepsilon \nabla V$, and still
neglects induction:

$$
-\nabla \cdot (\sigma \nabla V)
- \nabla \cdot \left(\varepsilon \nabla \frac{\partial V}{\partial t}\right) = Q_j,
\qquad \varepsilon = \varepsilon_0 \varepsilon_r .
$$

| Symbol | Meaning | SI unit | Model file name |
| --- | --- | --- | --- |
| $\varepsilon_r$ | relative permittivity | 1 | `relative_permittivity` (material, $> 0$; needed by transient steps of this formulation) |
| $\varepsilon_0$ | electric constant, 8.8541878188e-12 | F/m | (CODATA 2022) |

The weak form adds the mass $m(V, v) = \int_\Omega \varepsilon \nabla V \cdot \nabla v \, dx$
to $m(\partial_t V, v) + a(V, v) = L(v)$, which the step integrates like any
first-order physics: backward Euler or Crank-Nicolson (with its backward Euler
start-up), fixed or adaptive steps (ADR 0023). $\varepsilon_r$ may be constant per
region or a table in a field; a table in the potential itself goes through the
stored quantity $\int \varepsilon(V) \nabla V \cdot \nabla v \, dx$ and Newton's
method (ADR 0024).

```yaml
materials:
  membrane: {regions: membrane, properties: {electrical_conductivity: 1e-7 S/m, relative_permittivity: 5}}
physics:
  electric:
    type: electric_currents
    options: {formulation: electroquasistatic}
    boundary_conditions:
      - type: electric_potential
        boundaries: top
        electric_potential: {expression: "40[V]*min(t/10[ns], 1)"}
      - {type: ground, boundaries: bottom}
    initial: {electric_potential: 0 V}
```

- **Initial value.** Needed, like any first-order field (`0 V`: uncharged), or the
  result of a previous step; a stationary step before the transient gives the
  steady state (conduction only). A voltage applied at the first instant that
  differs from the initial potential is a step: the first time step gives the
  capacitive division, $\nabla \cdot (\varepsilon \nabla V) = 0$, and the system
  relaxes from there.
- **Conditions** may depend on time. `normal_current_density` is then the inward
  *total* current density, $(\sigma \nabla V + \varepsilon \nabla \partial_t V) \cdot \mathbf{n}$;
  no condition means no total current. The contact conditions are refused with this
  formulation for now: mesh the layer as a region.
- **Outputs.** The `current` through a boundary is the total one (conduction plus
  displacement, from the residual of the last step, at $t_n + \theta \Delta t$).
  `current_density` stays the conduction current; after a transient step the derived
  fields add `displacement_current_density`, $-\varepsilon \nabla \partial_t V$ with
  the rate of the last step, and `total_current_density`.
- **Joule heating** (`joule_heating`) stays $\sigma |\nabla V|^2$: only the conduction
  current dissipates.
- **Stationary steps** solve the conduction problem (the steady state).

## Metal inside an insulator

A piece of metal that touches no electrode takes its potential from the small currents of the
insulator around it. With a contrast of conductivities above about 1e10 the round-off of the matrix
loses them, so Omphys measures the level of such a region after the solution and, in a linear
problem, corrects it; a note of the run says by how much. A problem solved with Newton's method, and
a coupled group, is checked only: a note says by how much the level is off, and the run stops if
that is 1 % of the range or more. The same holds for temperatures, concentrations and permittivities
([ADR 0089](../adr/0089-level-of-a-region-in-far-weaker-surroundings.md)).

Where the run stops, give the metal a lower conductivity. A value 1e5 times that of the insulator
makes its potential uniform to about 1e-6 of the applied voltage.

## Verification

The tests are in `modules/electric/tests/integration/`; all of them also run
with `mpirun -n 2`.

- **Manufactured solutions** (`test_electric_mms.py`), with a fixed potential and
  an inward current density, L2 rate against the mesh size:

  | Model | P1 | P2 | P3 |
  | --- | --- | --- | --- |
  | plane 2D | 2.00 | 3.02 | 3.99 |
  | 3D | 2.00 | 2.94 | |
  | 2d_axisymmetric | 2.00 | 2.98 | |

- **Closed-form solutions** (`test_electric_analytic.py`), through `omphys run`:
  - bar with a voltage between its ends, 1D, 2D and 3D: the current equals
    $U \sigma A / L$ ($R = L / (\sigma A)$) to $10^{-14}$;
  - bar fed with a current density: $J A$ out of the grounded end, $J L / \sigma$ at
    the fed end;
  - two layers in series: $j = U / (L_1/\sigma_1 + L_2/\sigma_2)$ and the junction
    potential, exact;
  - uniform current source between two grounded ends: $Q L / 2$ out of each end,
    exact, and $Q L^2 / (8 \sigma)$ in the middle (P2);
  - coaxial cylinders (axisymmetric), $V(r) = V_1 \ln(r_2/r) / \ln(r_2/r_1)$ and
    $I = 2 \pi \sigma H V_1 / \ln(r_2/r_1)$: relative error of the current
    $1.8 \times 10^{-4}$ (P1) and $4 \times 10^{-8}$ (P2) with a 0.1 mm mesh;
  - $\sigma(V)$ linear (Kirchhoff transform): $j = \frac{1}{L} \int_0^U \sigma \, dV$,
    exact to $10^{-9}$ with P1 and P2.
- **Contact resistance** (`test_electric_contact.py`), through `omphys run`:
  - two conductors in series in 1D (5000 and 1000 S/m over 10 and 20 mm,
    $R_c = 10^{-5}$ Ω·m², 1 V): $J = U / (L_1/\sigma_1 + R_c + L_2/\sigma_2)$, the
    potential at the probes to $10^{-15}$ V (P1 and P2), the jump $J R_c$, the
    currents through the electrodes and through the contact (both sides) to
    $10^{-13}$ relative, $P_c = J^2 R_c$ to $10^{-14}$; the same with
    `thin_resistive_layer` (10 µm at 1 S/m) and with `between` in either order;
  - the same series with $\sigma(V)$ linear from 1000 to 3000 S/m over 0–1 V
    (Newton's method on the coupled system): the current from the Kirchhoff
    transform on each side, $\Phi(U) - \Phi(V_1) = J L_1$, $V_1 - V_2 = J R_c$,
    $\Phi(V_2) = J L_2$, to $10^{-9}$ (P1 and P2);
  - two conductors in series in 2D (1 m × 1 m each, 2 and 1 S/m, $R_c$ = 0.5 Ω·m²,
    insulated above and below): $I = U / (L_1/(\sigma_1 A) + R_c/A + L_2/(\sigma_2 A))$
    per metre of depth, the same on every cut (electrodes and contact) to $10^{-14}$;
  - two copper bars from a STEP file in 3D (`examples/electric/busbar_joint`):
    186.72 A, $P_c$ = 0.6973 W, to $10^{-13}$;
  - manufactured solution with a jump (squares of $\sigma$ = 1 and 3 S/m,
    $R_c$ = 0.5 Ω·m², $V_a - V_b = R_c J_n$ on $x$ = 1 m), L2 error and rate
    ($h$ = 1/8, 1/16, 1/32 m):

    | | L2 errors | rates | current through the contact | $P_c$ |
    | --- | --- | --- | --- | --- |
    | P1 | 1.39e-1, 3.39e-2, 8.44e-3 | 2.03, 2.00 | order 2.3–2.5 | order 2.3–2.6 |
    | P2 | 2.79e-3, 3.54e-4, 4.10e-5 | 2.98, 3.11 | order 3.9–4.5 | order 4.0–4.3 |
    | P3 | 4.87e-5, 3.15e-6, 1.85e-7 | 3.95, 4.09 | order 4.9 | order 5.6 |

    (the current converges to $-20/\pi$ A/m, the power to 25 W/m);
  - transient steps, a terminal ramped from 0.2 to 1 V in the 1D and 2D series: the currents
    on every cut and $P_c$ at every output instant, the first included, to $10^{-13}$
    relative, with $R_c$ constant or growing in time; with $\sigma(V)$, to $10^{-12}$.
- **Quasi-static** (`test_electric_quasi_static.py`): a terminal ramped in time,
  followed exactly at every written instant, the first included, with backward
  Euler and Crank-Nicolson alike.
- **Electroquasistatic** (ADR 0044):
  - manufactured solutions (`test_electric_eqs_mms.py`): in space,
    $V = (1 + t) f(\mathbf{x})$, L2 rates P1 2.00 and P2 3.01 (plane 2D), 2.00 and
    2.98 (axisymmetric); in time, $V = 50 \sin(\pi x) \cos t$ (1D, P2), backward
    Euler 0.98 and Crank-Nicolson 2.08;
  - two lossy layers in series under a step voltage (`test_electric_eqs_capacitor.py`):
    $E_1$ relaxes from the capacitive division $\varepsilon_2 U / (\varepsilon_1 d_2 + \varepsilon_2 d_1)$
    to the resistive one $\sigma_2 U / (\sigma_1 d_2 + \sigma_2 d_1)$ with
    $\tau = (\varepsilon_1 d_2 + \varepsilon_2 d_1)/(\sigma_1 d_2 + \sigma_2 d_1)$;
    P1 is exact in space, the interface potential converges at 0.99 (backward Euler)
    and 2.00 (Crank-Nicolson), the terminal current matches
    $\sigma_1 E_1 + \varepsilon_1 \dot E_1$ to $3.5 \times 10^{-4}$ and is the same at both
    ends, adaptive steps stay within $3 \times 10^{-4}$ V of 10 V;
  - Schwan's single-shell cell in a step field (`test_electric_eqs_schwan.py`,
    axisymmetric, P2, membrane 50 nm on a 9 µm cell, $\tau$ = 19.9 ns): the
    transmembrane voltage at the pole against the exact electroquasistatic solution
    of concentric spheres (Laplace domain, Talbot inversion) to $3.4 \times 10^{-4}$ V
    of 1.35 V, and Schwan's
    $\Delta V = \tfrac{3}{2} E R \cos\theta (1 - e^{-t/\tau})$,
    $\tau = R C_m (\sigma_i + 2\sigma_e)/(2\sigma_i\sigma_e)$, within 2 % from $t \ge \tau$
    (before, the electrolytes' own capacitance shows); the quasi-static solve is at the
    steady value at once, 4 times the electroquasistatic one at $\tau/4$;
  - with Joule heating (`modules/multiphysics/.../test_joule_electroquasistatic.py`):
    the Joule power is that of the conduction current of the relaxing capacitor,
    segregated and monolithic.

## Tutorial: a copper busbar

The example `examples/electric/busbar/model.yaml` is a copper bar
100 mm × 10 mm × 5 mm with 10 mV between its ends:

```yaml
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: terminal, electric_potential: 10 mV}
      - {type: ground, boundaries: ground_end}
```

The four lateral faces have no condition, so they are insulated. Check and run
it:

```bash
uv run omphys validate examples/electric/busbar/model.yaml
omphys run examples/electric/busbar/model.yaml   # needs the FEM engine (WSL2, conda or Docker)
```

`omphys run` prints the current through each electrode:

```text
electric.current through terminal: -298 A
electric.current through ground_end: 298 A
```

which is Ohm's law, $I = U / R$ with
$R = L / (\sigma A) = 0.1 / (5.96 \times 10^7 \times 5 \times 10^{-5}) = 33.56\ \mu\Omega$.
The probe line along the axis (`steady_electric_probes.csv`) shows the potential falling
linearly from 10 mV to 0, and the XDMF file opens in ParaView.

To drive the bar with a current instead, replace the fixed potential by a
current density over the terminal face (298 A over 50 mm² is 5.96 MA/m²):

```yaml
      - {type: normal_current_density, boundaries: terminal, current_density: 5.96e6 A/m^2}
```

## References

- H. P. Schwan, "Electrical properties of tissue and cell suspensions", *Advances in
  Biological and Medical Physics* 5 (1957) 147-209 (induced transmembrane voltage).
- T. Kotnik, D. Miklavčič, T. Slivnik, "Time course of transmembrane voltage induced
  by time-varying electric fields", *Bioelectrochemistry and Bioenergetics* 45 (1998)
  3-16.
- J. Abate, P. P. Valkó, "Multi-precision Laplace transform inversion", *Int. J.
  Numer. Meth. Eng.* 60 (2004) 979-993 (fixed Talbot method).

- J. D. Jackson, *Classical Electrodynamics*, 3rd ed., Wiley, 1999, §5.1 and
  §7.5 (Ohm's law, charge relaxation in conductors).
- W. M. Haynes (ed.), *CRC Handbook of Chemistry and Physics*, 97th ed., CRC
  Press, 2016 (resistivity of copper).
