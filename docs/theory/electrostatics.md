# Electrostatics

Module `omphys-electric`, physics type `electrostatics` (ADR 0049, RF-14). This
page states the equations the physics solves, how they are discretised, how
floating conductors are solved, what has been verified and how to write a first
model. Everything here follows the code:

- declarative interface (unknown, conditions, property, units):
  `modules/electric/src/omphys_electric/domain/electrostatics.py`;
- weak form, floating conductors and outputs (FEniCSx):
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
another physics' field, e.g. the temperature) or an expression (ADR 0045) of the
coordinates, the time, the fields and their gradients. One that reads the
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

Values may vary in space and time (ADR 0015); `charge` is a constant (C; per
metre of depth on plane 2D models, per square metre in 1D, like the reported
charge).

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
potential (`electric_potential` or `ground`) elsewhere, is solved in stationary
steps only, and is refused with a permittivity or a space charge that reads the
potential (ADR 0049, open question 2).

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

## Relation to electric currents and electroquasistatics

Electrostatics is the limit of electroquasistatics (`electric_currents` with
`formulation: electroquasistatic`, ADR 0044) **without conduction**. In a
medium with any conductivity the steady state is the conduction solution,
whatever the permittivity: two layers in series under a voltage $U$ end up
dividing it by their resistances. Electrostatics gives the *instantaneous*
(capacitive) division right after the voltage step, by the permittivities,
which is the first state of an electroquasistatic transient. The two physics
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

## A first model

A parallel-plate capacitor with a PTFE dielectric:

```yaml
schema_version: 1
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

From ADR 0049, for later pull requests: the Maxwell capacitance matrix on request
(`capacitance: {terminals: [...]}`), the `thin_dielectric_layer` contact
condition, the EQS consistency check, Maxwell stress forces and open domains (open
questions 5 and 6). An anisotropic `relative_permittivity` (`principal` values with
an `orientation`, or a `tensor`, ADR 0048) is available: see
[Model an anisotropic material](../how-to/model-an-anisotropic-material.md).
