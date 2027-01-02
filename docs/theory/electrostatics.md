# Electrostatics

Module `omphys-electric`, physics type `electrostatics` (ADR 0049, RF-14). This
page states the equations the physics solves, how they are discretised, how
floating conductors are solved, what has been verified and how to write a first
model. Everything here follows the code:

- declarative interface (unknown, conditions, property, units):
  `modules/electric/src/omphys_electric/domain/electrostatics.py`;
- weak form, floating conductors, capacitance matrix and outputs (FEniCSx):
  `modules/electric/src/omphys_electric/infrastructure/fenicsx/electrostatics.py`.

## Strong form

Gauss's law in a perfect dielectric $\Omega \subset \mathbb{R}^d$, $d = 1, 2, 3$,
with outward unit normal $\mathbf{n}$, the electric field
$\mathbf{E} = -\nabla V$ and the electric displacement
$\mathbf{D} = \varepsilon_0 \varepsilon_r \mathbf{E}$:

$$
\nabla \cdot \mathbf{D} = -\nabla \cdot (\varepsilon_0 \varepsilon_r \nabla V) = \rho_v
\quad \text{in } \Omega .
$$

| Symbol | Meaning | SI unit | Model file name |
| --- | --- | --- | --- |
| $V$ | electric potential (the unknown) | V | `electric_potential` (field variable) |
| $\varepsilon_0$ | electric constant, 8.8541878188e-12 (CODATA 2022) | F/m | fixed |
| $\varepsilon_r$ | relative permittivity | 1 | `relative_permittivity` (material, required, $> 0$) |
| $\rho_v$ | space charge density | C/m³ | source `space_charge_density` |
| $\rho_s$ | surface charge density | C/m² | condition `surface_charge_density` |
| $Q$ | charge of a floating conductor | C | condition `floating_potential`, `charge` |

The permittivity may be constant per region, a table (of the potential or of
another physics' field, e.g. the temperature), an expression (ADR 0045) of the
coordinates, the time, the fields and their gradients, or a tensor (ADR 0048). One that reads the
potential or the time makes the problem go through Newton's method (it is then
in the residual); so does a space charge density that reads the potential.

### Boundary conditions

| Type | Kind | Data | Meaning |
| --- | --- | --- | --- |
| `electric_potential` | Dirichlet, outer or interface | `electric_potential` (V) | an electrode |
| `ground` | Dirichlet, outer or interface | none | $V = 0$ |
| `zero_charge` | natural, outer | none | $\mathbf{n} \cdot \mathbf{D} = 0$, also the default |
| `surface_charge_density` | Neumann, outer or interface | `surface_charge_density` (C/m²) | outer: $-\mathbf{n} \cdot \mathbf{D} = \rho_s$; interface: $\mathbf{n}_1 \cdot (\mathbf{D}_2 - \mathbf{D}_1) = \rho_s$ |
| `floating_potential` | non-local, outer | `charge` (C, 0 by default) | a conductor at an unknown constant potential carrying $Q$ |
| `thin_dielectric_layer` | contact, interface | `thickness` $d$ (m), `relative_permittivity` $\varepsilon_l$ | an unmeshed layer: $D_n = \varepsilon_0 \varepsilon_l (V_1 - V_2)/d$, the potential jumps |

`electric_potential`, `ground` and `floating_potential` also take an optional
`terminal` name, for the [capacitance matrix](#capacitance-matrix).

Values may vary in space and time (ADR 0015); `charge` may vary in time only: it is the
total of the conductor (C; per metre of depth on plane 2D models, per square metre in 1D,
like the reported charge).

**Conductors are left out.** The usual region set of the physics holds the
dielectrics only (`physics.<label>.regions`, ADR 0025): a metal region is left
out of the physics (or of the mesh), and its surface is a boundary of the
dielectric with a potential or a floating condition. Meshing a conductor as a
region of very high $\varepsilon_r$ works approximately but is ill-conditioned,
and the charge is then spread through the region instead of sitting on its
surface.

## Weak form

For every test function $v$ that vanishes where the potential is fixed:

$$
\int_\Omega \varepsilon_0 \varepsilon_r \nabla V \cdot \nabla v \, dx
= \int_\Omega \rho_v v \, dx
+ \sum_{\text{outer}} \int_\Gamma \rho_s v \, ds
+ \sum_{\text{interface}} \int_\Gamma \rho_s v \, dS .
$$

Integrating the left side by parts leaves
$\int_{\partial\Omega} (\varepsilon \nabla V \cdot \mathbf{n}) v \, ds$ with
$\varepsilon \nabla V \cdot \mathbf{n} = -\mathbf{D} \cdot \mathbf{n}$, which
gives the signs of the table above. On an interface the potential is continuous
(one Lagrange space over all regions), so the surface charge enters once and
the normal displacement jumps by $\rho_s$. On `2d_axisymmetric` models the
measures carry the weight $2 \pi r$. Lagrange elements of degree 1, 2 or 3
(`discretization: {degree: 2}`, ADR 0017).

## Thin dielectric layers

An oxide, a coating or an air gap much thinner than the bodies around it need not be
meshed. `thin_dielectric_layer` on the interface between a first region (1) and a second
(2) breaks the potential there: one potential per side (ADR 0020), coupled by

$$
\int_\Gamma c_l \, (V_1 - V_2)(v_1 - v_2) \, dS , \qquad
c_l = \frac{\varepsilon_0 \varepsilon_l}{d} ,
$$

so that $\mathbf{n}_1 \cdot \mathbf{D} = c_l (V_1 - V_2)$ on both sides. It is the
series capacitance of the layer; the field *along* the layer is left out, an error of
order $d^2$ in the energy against the same layer meshed.

```yaml
    boundary_conditions:
      - {type: thin_dielectric_layer, boundaries: film, thickness: 100 nm,
         relative_permittivity: 3.9}
```

The `charge` through the interface is reported from each side, and `layer_energy` is the
energy stored in the layer, $\tfrac12 \int c_l (V_1 - V_2)^2 dS$ (J; J/m on plane 2D
models, J/m² in 1D). It is **not** in `electric_energy`, which integrates the meshed
regions: the total energy is the sum of the two.

In a transient step the problem is solved at each instant of the span, the first included,
with the potentials, $d$ and $\varepsilon_l$ of that instant: a series of capacitors holds
$Q(t) = U(t) / (d_1/\varepsilon_1 + d(t)/(\varepsilon_0 \varepsilon_l(t)) + d_2/\varepsilon_2)$
per unit area.

With [floating conductors](#floating-conductors) or a [capacitance matrix](#capacitance-matrix),
the superposition runs on the potentials of every side together, and the charge of a conductor
that touches several sides is the sum over them. Both use one matrix per step, so in a
transient step they are refused with a layer that varies in time.

A surface charge on the layer's own interface is refused (which side holds it is ambiguous):
in that case mesh the layer.

## Floating conductors

A floating conductor is a set of boundaries at one unknown constant potential
$V_f$ whose total charge $\oint -\mathbf{n} \cdot \mathbf{D} \, ds$ is given.
For a permittivity that does not read the potential the problem is linear, and
with $n$ floating conductors

$$
V = V_0 + \sum_{k=1}^{n} V_{f,k} \, \varphi_k ,
$$

where $V_0$ solves the model with every floating conductor at 0 V and
$\varphi_k$ solves it with conductor $k$ at 1 V and the other floating
conductors, the fixed boundaries and the charges at zero. The consistent charges
(below) are linear in the unknowns, $Q_k = Q_{0,k} + \sum_j C_{kj} V_{f,j}$,
so $C V_f = Q - Q_0$ gives the potentials: $n + 1$ solves with one matrix and one
LU factorisation, exact and the same on every MPI process. The physics is then
solved with each floating conductor at its potential, which is $V$ above, and the
reported `charge` of the conductor equals $Q$ to the solver's tolerance. Each
$V_f$ is written to the run's notes. A floating conductor needs a fixed
potential (`electric_potential` or `ground`) elsewhere, and is refused with a
permittivity that reads the potential, the time, a state variable or a global variable, and
with a space charge that reads the potential (ADR 0049, open question 2). Periodic sides are
refused too: the superposition does not see them.

**In a transient step** the physics has no time derivative: each instant of the span, the
first included, is a stationary problem with the potentials, the charges $\rho_v$, $\rho_s$
and the $Q(t)$ of that instant. In a perfect dielectric no current flows, so there is no
storage term to add to the condition: the given $Q(t)$ is the whole balance of the conductor,
and a current $I(t)$ into it enters as its integral, $Q(t) = Q(0) + \int_0^t I \, dt'$, written
by the user. (Where the medium conducts, the balance has the conduction and the displacement
current, and the physics is [electroquasistatics](electric-currents.md), which has no floating
condition.) The time scheme and the adaptive steps do not apply, and there is no error in time.

The matrix $C$ does not change during the step, and $Q_0(t)$ needs no solve. With $A$ the
symmetric matrix of the problem before the conditions are applied and $\psi_k$ the solution
with conductor $k$ at 1 V, the other held boundaries at 0 V and no charges,

$$
Q_{0,k}(t) = \psi_k \cdot (A V_0 - L(t)) = (A \psi_k) \cdot g(t) - \psi_k \cdot L(t) ,
$$

because $A \psi_k$ is zero at the free nodes and $V_0$ is the given $g(t)$ at the held ones
(Green's reciprocity, on the discrete problem). An instant costs one load vector more than
without floating conductors. Where a conductor shares a node with another held boundary,
$\psi_k$ has there the part of the node's charge that is reported for the conductor. The
run's notes give $V_f$ and $Q$ at the start and at the end of the step; a probe on the surface
of the conductor gives $V_f$ at every instant, and `output.boundary_series` the charge.

A space charge may not read a state variable of the physics in a transient step, since it may
be solved together with the potential. A permittivity or a thin layer that varies in time needs
one stationary step per instant.

The superposition is solved before the fields of its own step. A permittivity or a space
charge that reads the field of another physics (a temperature) needs that physics in an
earlier step of the study; in the same step, segregated or monolithic, `omphys validate`
refuses it at the value that reads the field. The same holds for the permittivity of a [capacitance matrix](#capacitance-matrix).

## Outputs

- **`charge`** on every named boundary (C; C/m on plane 2D models; C/m² in 1D):
  the consistent charge, the residual of the weak form tested with the
  boundary's shape functions, $Q = -\int_\Gamma \mathbf{D} \cdot \mathbf{n} \, ds$
  with $\mathbf{n}$ the outward normal of the dielectric. On an electrode it is
  the charge on the electrode, positive when $\mathbf{D}$ leaves it into the
  dielectric; on a boundary with a surface charge it is the charge given there.
  The charges of all boundaries add up to $-\int \rho_v \, dx$ (Gauss) exactly,
  and the capacitance of two electrodes is $C = Q / U$.
- **Derived fields**, written next to the potential: `electric_field`
  $\mathbf{E}$ and `electric_field_norm` $|\mathbf{E}|$ (V/m),
  `electric_displacement` $\mathbf{D}$ (C/m²), in discontinuous Lagrange elements
  of one degree less than the potential (exact for $\mathbf{E}$, and for
  $\mathbf{D}$ with a permittivity constant in each cell), and
  `electric_energy_density` $w = \tfrac12 \mathbf{E} \cdot \mathbf{D}$ (J/m³).
- **`electric_energy`** $W = \tfrac12 \int \mathbf{E} \cdot \mathbf{D} \, dx$ per
  region and in total (J; J/m on plane 2D models), a region quantity of the run.
  With a permittivity that reads the field this is the stored energy only for a
  linear medium (ADR 0049, open question 3).

## Capacitance matrix

Name the **terminals** on the conditions with a fixed or floating potential,
with the optional parameter `terminal`; the boundaries of every condition that
gives the same name form one terminal:

```yaml
    boundary_conditions:
      - {type: electric_potential, boundaries: wire_1, electric_potential: 1 V, terminal: w1}
      - {type: ground, boundaries: wire_2, terminal: w2}
      - {type: ground, boundaries: box}                 # a grounded shield, not a terminal
```

The run then also reports the **Maxwell capacitance matrix** of the terminals,

$$
C_{ij} = Q_i \quad \text{with } V_j = 1\ \mathrm{V}, \ V_k = 0 \ (k \neq j),
$$

the consistent charge on terminal $i$ (as `charge` above) when terminal $j$ is at
1 V and every other terminal at 0 V. In those solves:

- the space and surface charges are left out (capacitance is a property of the
  geometry and the dielectrics);
- the fixed potentials that are not terminals are at 0 V (grounded shields stay
  grounded): the row sums $\sum_j C_{ij}$ are the capacitances of each terminal to
  them, and vanish when the terminals enclose the field (e.g. the outer conductor
  is a terminal);
- a floating conductor that is not a terminal stays floating and uncharged: its
  potential is eliminated, $C = M_{TT} - M_{TF} M_{FF}^{-1} M_{FT}$, with $M$ the
  matrix over the terminals $T$ and those conductors $F$.

The $n$ terminals (plus the floating conductors that are not terminals) take one
solve each with the **same** matrix and LU factorisation as the floating
conductors, before the model itself is solved, whose results do not change. The
consistent charges make the discrete matrix symmetric,
$C_{ij} = a(\varphi_j, \varphi_i) = C_{ji}$, to round-off.

**Units:** F (3D and axisymmetric, the full revolution), F/m on plane 2D models
(per metre of depth), F/m² in 1D (per square metre).

**Outputs:** `<study>_<physics>_capacitance_matrix.csv` (first column the row
terminal, one column per terminal, `w1 [F/m]`, ...) and, in `manifest.json`, an
entry of `engine.matrices` with the study, step, physics, `name:
capacitance_matrix`, `unit`, `rows`, `columns`, `values` (rows of $C_{ij}$), the
terminals and their boundaries, `symmetry_error`
($\max |C_{ij} - C_{ji}| / \max C_{ii}$), `mutual_capacitance` ($-C_{ij}$ off the
diagonal), `ground_capacitance` (the row sums), the number of `solves` and, for
two terminals, `two_terminal_capacitance`
$(C_{11} C_{22} - C_{12}^2) / (C_{11} + C_{22} + 2 C_{12})$, the capacitance seen
between them with every other conductor as it is (equal to $-C_{12}$ when nothing
else is grounded). One line of the run's notes gives the terminals and the
symmetry error.

A terminal goes on outer boundaries of the physics' regions (the surface of a
conductor left out of them, ADR 0025), and needs a permittivity that does not
read the potential or the time (the problem must be linear).

## Force on conductors

With `options: {maxwell_force: conductors}` the run also reports the electrostatic force on
every outer boundary with a fixed or floating potential: `maxwell_force_x`, `_y`, `_z`
(N; N/m on plane 2D models, N/m² in 1D; on axisymmetric models only `_z`, since the radial
forces cancel). It is the flux of the Maxwell stress into the conductor,

$$
\mathbf{F} = \oint_S \mathbf{T} \, \mathbf{n}_c \, dS , \qquad
T_{ij} = E_i D_j - \tfrac12 (\mathbf{E} \cdot \mathbf{D}) \, \delta_{ij} ,
$$

with $\mathbf{n}_c$ out of the conductor, but it is **not computed on the surface**: there
the discrete field is least accurate, and at an edge it is singular. With $\gamma = 1$ on
the conductor, 0 on the others and on the interfaces between regions, and harmonic in
between (one P1 solve per boundary, one factorisation), the divergence theorem gives

$$
F_i = - \int_\Omega T_{ij} \, \partial_j \gamma \, dx
      - \int_\Omega \gamma \, \rho_v E_i \, dx
      + \int_\Omega \tfrac12 \gamma \, \mathbf{E} \cdot (\partial_i \varepsilon) \mathbf{E} \, dx
      - \int_{\Gamma_n} \tfrac12 (\mathbf{E} \cdot \mathbf{D}) \, \gamma \, n_i \, ds ,
$$

$\Gamma_n$ the boundaries without charge. This is the derivative of the energy when the
conductor moves (virtual work).

**Permittivity that varies.** The term in $\partial_i \varepsilon$ takes away the force that
the field exerts *inside* a graded dielectric, so the result is the force on the conductor
alone, $D^2 / (2 \varepsilon)$ per unit area with $\varepsilon$ at its surface. The
permittivity may be an expression of the coordinates or the time, a table or an expression in
the field of another physics (a temperature), and a tensor, also with local axes that
turn in space. It is refused, with a message, when it

- reads the potential or its gradient: a nonlinear dielectric has another stress, with
  $\int \mathbf{D} \cdot d\mathbf{E}$ in place of $\tfrac12 \mathbf{E} \cdot \mathbf{D}$;
- reads a state variable or the gradient of a field;
- has an `if` decided by a coordinate or a field, which may jump inside a region: write a
  continuous change with `min` and `max`, and a jump as two regions.

**Accuracy.** Measured on a plate with four sharp corners in a grounded box, against the
derivative of the energy with respect to its position (P1 meshes of 0.8, 0.4 and 0.2 mm, a
plate of 4 mm x 1 mm):

| | 0.8 mm | 0.4 mm | 0.2 mm |
| --- | --- | --- | --- |
| `maxwell_force_y` | 2.6 % | 1.0 % | 0.35 % |
| the stress integrated on the surface | 8.4 % | 22 % | 18 % |

With P3 on 0.1 mm the difference is 0.05 %. Where a conductor meets the interface
between two dielectrics at an edge, $\gamma$ falls from 1 to 0 in one cell and convergence
is slower: refine there.

**Reading it.** A conductor given by several boundaries is the sum of theirs (nodes they
share are split equally); a conductor cut by a symmetry plane gets the force on the half that is modelled.

## Force on dielectric bodies

Name the bodies under the physics, each one a region or a group of regions:

```yaml
physics:
  es:
    type: electrostatics
    bodies: {particle: [core, coat], rod: rod}
```

The run reports `maxwell_force_x`, `_y`, `_z` of each body (same units as above; only `_z` on
axisymmetric models) among the `region_quantities`, with the name of the body as the region, at
the end of the step. There is no total over the bodies. The force is the flux of the Maxwell
stress **just outside** the surface of the body, computed as for a conductor, with
$\gamma = 1$ on the whole body and the integrals over the regions $\Omega_o$ around it:

$$
F_i = - \int_{\Omega_o} T_{ij} \, \partial_j \gamma \, dx
      - \int_{\Omega_o} \gamma \, \rho_v E_i \, dx
      + \int_{\Omega_o} \tfrac12 \gamma \, \mathbf{E} \cdot (\partial_i \varepsilon) \mathbf{E} \, dx
      - \int_{\Gamma_n} \tfrac12 (\mathbf{E} \cdot \mathbf{D}) \, \gamma \, n_i \, ds .
$$

It holds everything inside the body: the polarisation, its free charge and a thin layer on its
surface. A body cut by a symmetry plane gets the force on the part that is modelled, with the
stress inside it on the cut.

- **In a liquid.** The field also sets up a pressure in the liquid around a body. For an
  incompressible liquid at rest, the Maxwell stress **includes that pressure**: the force
  reported is the total one, electric and from the pressure, and the pressure must not be added
  again (for example from a flow computed with the electric force on the liquid).
- **A body that touches an electrode.** The force along the contact is well defined. The one
  across it is not: how the two share it depends on the gap that is left between them. That
  component is not reported, and a line of the run's notes says so; leave a gap to have it. On
  a contact that is oblique or curved this holds for every axis it faces.
- **A body that touches an outer boundary with a surface charge** has no component reported.
- **Two bodies that touch** each get the stress of the other at the shared surface: name the
  pair as a third body to have the force on it.
- The permittivity follows the rules above, in every region.
- Where a body meets an electrode at an edge, $\gamma$ falls from 1 to 0 in one cell: refine
  there.

## Relation to electric currents and electroquasistatics

Electrostatics is the limit of electroquasistatics (`electric_currents` with
`formulation: electroquasistatic`, ADR 0044) **without conduction**. In a
medium with any conductivity the steady state is the conduction solution,
whatever the permittivity: two layers in series under a voltage $U$ end up
dividing it by their resistances. Electrostatics gives the *instantaneous*
(capacitive) division right after the voltage step, by the permittivities,
which is the first state of an electroquasistatic transient. One backward-Euler step
from $V = 0$ with $\sigma = 0$ is exactly the electrostatic problem, and with a small
$\sigma$ it differs by $O(\sigma \Delta t / \varepsilon)$. The two physics
read the same `relative_permittivity` and the same field name
(`electric_potential`), so a model that holds both on overlapping regions
renames one (`field`, ADR 0035).

## Verification

`modules/electric/tests/integration/test_electrostatics_mms.py` and
`test_electrostatics_analytic.py`, serial and under `mpirun -n 2`:

- **MMS** with $\varepsilon_r = 2 + x/(1\,\mathrm{m})$ (an expression), a
  manufactured space charge and a surface charge on one side: L2 rates of $V$
  against $h$: plane 2D P1 2.00, P2 3.02, P3 3.99; 3D P1 2.01, P2
  2.95; axisymmetric P1 2.00, P2 2.98. `electric_field`
  against $-\nabla V$: rates p (2D 0.99, 2.01, 2.99; 3D 0.94, 1.93;
  axisymmetric 1.00, 1.99).
- **MMS with a full permittivity tensor** in 3D, every off-diagonal entry
  (`test_electric_anisotropic.py`), rates between the two finest of three meshes: $V$ in L2
  P1 2.43, P2 3.28; in H1 1.09, 2.13; `electric_displacement` 1.10, 2.15.
- **Parallel plates** in 1D, 2D and 3D, P1 and P2: the charge
  $\varepsilon_0 \varepsilon_r A U / d$, the energy $\tfrac12 Q U$, $|\mathbf{E}|$
  and $w$ to round-off (relative errors below 1e-10).
- **Two layers in series** (1D): interface potential, series capacitance,
  continuous $\mathbf{D}$ and the energy of each layer, exact; a surface charge
  on the interface between grounded ends: interface potential
  $\rho_s / (C_1 + C_2)$, the two plates sharing $-\rho_s$, the jump of $D$ equal
  to $\rho_s$.
- **Uniform space charge** between grounded plates: $\rho L / 2$ on each plate
  and the peak $\rho L^2 / (8 \varepsilon)$ (P2 exact).
- **Coaxial cylinders** (axisymmetric, 0.25 mm mesh): charge against
  $2 \pi \varepsilon H U / \ln(b/a)$, relative error 1.2e-3 (P1), 1.8e-6 (P2);
  energy and $V(r)$ at a probe.
- **Concentric spheres** (axisymmetric Gmsh mesh, P2): charge against
  $4 \pi \varepsilon a b U / (b - a)$, relative error 3.4e-4 (the polygonal
  approximation of the spheres).
- **Floating conductors**: an uncharged and a charged floating plate between two
  electrodes (1D, the plate left out of the physics' regions), $V_f$ against the
  series capacitances to 1e-15 and the charge of each face exact; a floating
  inner sphere with charge $Q$ inside a grounded one, $V_f = Q / C$ to 3.4e-4
  and its reported charge $Q$ to 1e-9.
- **Floating conductors in a transient step** (`test_electrostatics_floating_transient.py`,
  serial and `mpirun -n 2`): a plate between two dielectrics in series (1D, P1 and P2, with
  and without a thin layer), with $U(t)$, $\rho_v(t)$ and $Q(t)$ as an expression or a table:
  $V_f$, the charge of the plate and the sum of all charges to 2e-14 at every instant;
  constant data give the stationary step; two conductors in 2D with data that vary in space
  and time, to 5e-15 of stationary steps with the data of each instant; a sphere (axisymmetric, P2) to
  4.2e-4, the error of its polygon; a plate in 3D. In a coupled step whose heat source reads the
  potential (`modules/multiphysics`), segregated and monolithic, to 1e-14. In a co-simulation
  (`core/tests/integration/test_cosimulation_loopback.py`), with the electrode's potential or a
  surface charge read from outside, windows solved once or three times: the run with the same
  data in the model, to 1e-11.
- **Forces with a floating conductor and full tensors, at each instant**
  (`test_electrostatics_floating_forces.py`): a charged plate in a stack of layers whose $D$ is
  not along $E$, with $U(t)$ and $Q(t)$: the charges, the force on each conductor at every
  instant and that on a layer named as a body, to 7e-15.
- **Contacts off the axes** (`test_electrostatics_oblique_contact.py`), a thin dielectric layer
  and the electrical contact of `electric_currents`: an oblique plane in 2D and 3D, with a field
  along it too, to 4e-15; a cylinder and a sphere, 3e-3 and 5e-3 with straight P2 cells of
  0.25 m on a radius of 2 m ($h^2$), 6e-5 and 2e-4 with curved cells of 0.5 m.
- **Force with `mesh.adaptive`** (`test_electrostatics_force_adaptive.py`): a dielectric rod near a
  line charge, against the images: from 29 % to 0.6 % (P1) and from 9.7 % to 0.4 % (P2), with the
  opposite force on the box around it.

- **Thin dielectric layer** (`test_electrostatics_layer.py`): 1D series capacitor with a
  50 µm layer, P1 and P2, both orders of `between`: charge, jump of the potential,
  energy of each region and of the layer to 1e-9 or better, and the same with the layer
  meshed; MMS with a jump of the potential (2D), L2 rates P1 2.03, P2 2.98; a potential
  that varies along the interface, energy with the layer meshed against the thin one:
  relative difference 1.2e-4, 3.3e-5, 8.4e-6 for $d$ = 0.2, 0.1, 0.05 m between unit
  squares (rate 1.97); concentric spheres with a layer (axisymmetric, P2), charge to
  2.9e-4.
  In a transient step, the 1D series with the potential ramped, constant $d$ and
  $\varepsilon_l$ or both varying in time: charge on every cut and layer energy at every
  output instant to 1e-12; plates in 2D and 3D, to 2e-14; a potential that varies along the
  layer (2D, P2), to 3e-14 of stationary steps with the data of each instant. A floating plate between a dielectric with a layer and one without
  (1D, P1 and P2): $V_f$ to 1e-14, the capacitance matrix of the three conductors to 1e-13 of
  its largest entry, symmetric, rows adding up to zero; plates that touch both sides of a layer
  (2D), to 1e-14; a charged floating sphere inside a grounded one (axisymmetric, P2),
  $V_f = Q / C$ to 2.9e-4.

- **Force on conductors** (`test_electrostatics_force.py`): parallel plates in 1D, 2D and
  3D, $\tfrac12 \varepsilon A U^2 / d^2$ to 1e-10; two dielectrics in series (each plate
  its own $D^2 / 2\varepsilon$) and a space charge between plates, to 1e-9; eccentric
  cylinders (P2), $\tfrac12 U^2 \, dC/de$ to 1.8e-2, 4.9e-3, 1.3e-3 on 0.4, 0.2, 0.1 mm (the
  circles are polygons; the surface integral gives 1.1e-1, 4.3e-2, 1.7e-2), with opposite
  forces on the two; the half of a coaxial line, normal to the symmetry plane, 4.8e-4; and
  the plate with sharp corners above.

- **Force next to a varying permittivity** (`test_electrostatics_force_graded.py`): plates
  with $\varepsilon_r = 1 + 3x/d$ across the gap (1D), the two different forces with rates
  1.94 (P1) and 3.86 (P2), and the same through a table in the temperature; graded along the
  plates (2D, 3D) to 1e-9; half of a coaxial line with $\varepsilon_r = c/r$, 3.7e-4, and of a
  spherical capacitor with $\varepsilon_r = c/r^2$ (axisymmetric), 1.1e-3 (0.1 mm, P2); a wire
  off the centre of a shell with a permittivity tensor that varies, against the derivative of
  the energy: 1.5e-2, 2.9e-3, 2.4e-4 on 0.4, 0.2, 0.1 mm (constant principal values on
  turning axes: 1.7e-2, 3.2e-3, 3.2e-4).

- **Electroquasistatics without conduction** (`test_electrostatics_eqs_limit.py`): a coated
  wire off the centre of a shell (plane 2D, P2), one backward-Euler step with
  $\sigma = 0$: potential to 4e-16 of $U$ and charge to 2e-15; with a small $\sigma$ the
  difference halves with it.

- **Capacitance matrix**
  (`modules/electric/tests/integration/test_electrostatics_capacitance.py`, serial
  and `mpirun -n 2`), symmetry error below 1e-12 in every case:
  parallel plates in 1D, 2D and 3D (P1), $\varepsilon A / d$ to 1e-15; three
  dielectric layers in series (1D, P2), one terminal against an unnamed ground and
  both plates as terminals, series capacitance to 1e-13; plane 2D coaxial annulus
  (P2), $2 \pi \varepsilon / \ln(b/a)$ F/m to 9.2e-3 on a 0.4 mm mesh and 2.4e-3
  on 0.2 mm (rate 1.9: the circles are polygons); axisymmetric coaxial section
  (P2) to 1.8e-6; concentric spheres (axisymmetric, P2), $4 \pi \varepsilon a b
  / (b - a)$ to 3.4e-4; three concentric conductors (a metal shell left out of the
  physics), the tridiagonal closed form to 4.8e-4 with $C_{13} = 0$ exactly
  (shielding) and rows adding up to zero, and with the shell floating (not a
  terminal) the series capacitance to 4.2e-4; two equal wires in a grounded box
  (plane 2D), $C_{11} = C_{22}$ to 3e-7 (mirror symmetry, up to the mesh), and with
  the box as a third terminal the rows add up to zero and the wires' block is
  unchanged.

## A first model

A parallel-plate capacitor with a PTFE dielectric:

```yaml
schema_version: 2
name: capacitor
geometry:
  space: 2d
  regions: [ptfe]
  boundaries: [top_plate, bottom_plate]
  source:
    primitive: rectangle
    size: [2 cm, 1 mm]
    sides: {bottom_plate: ymin, top_plate: ymax}
mesh: {max_size: 0.1 mm}
materials:
  ptfe: {regions: ptfe, properties: {relative_permittivity: 2.1}}
physics:
  es:
    type: electrostatics
    boundary_conditions:
      - {type: electric_potential, boundaries: top_plate, electric_potential: 1 kV}
      - {type: ground, boundaries: bottom_plate}
studies:
  main: {steps: [{type: stationary}]}
```

`omphys run` reports the `charge` on each plate (C/m, per metre of depth),
`electric_energy` and the fields `electric_field`, `electric_displacement` and
`electric_energy_density`. The capacitance per metre of depth is the charge of the
top plate divided by 1 kV: $\varepsilon_0 \cdot 2.1 \cdot 0.02 / 0.001$ =
3.72e-10 F/m, since the sides without a condition have no normal displacement.

## Not yet

From ADR 0049, for later pull requests: a coupling of the forces to
the solid module (open question 5), open domains (open question 6), and floating conductors
with a permittivity or a thin layer that varies in time (open question 2). An anisotropic `relative_permittivity` (`principal` values with
an `orientation`, or a `tensor`, ADR 0048) is available: see
[Model an anisotropic material](../how-to/model-an-anisotropic-material.md).
