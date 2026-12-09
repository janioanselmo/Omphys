# Electric currents

Module `omphys-electric`, physics type `electric_currents` (ADR 0018). This page
states the equations the module solves, how they are discretised, what has been
done to verify them, and walks through a first model. Everything here follows
the code:

- declarative interface (unknown, conditions, property, units):
  `modules/electric/src/omphys_electric/domain/electric_currents.py`;
- weak form (FEniCSx): `modules/electric/src/omphys_electric/infrastructure/fenicsx/formulation.py`;
- transient steps (quasi-static): `core/src/omphys/infrastructure/fenicsx/transient.py`.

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
| (none) | natural | insulation, $\mathbf{J} \cdot \mathbf{n} = 0$ |

`electric_potential` and `ground` may also be placed on an interface between
regions (a thin electrode). A model needs at least one fixed potential for the
problem to have a unique solution.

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

## Time: quasi-static

The physics has no time derivative: charge relaxation in a conductor
($\varepsilon / \sigma$, about $10^{-19}$ s in copper) is far faster than any
thermal or mechanical time scale. In a transient step (for instance one shared
with heat transfer) it is solved as a stationary problem at each instant of the
span, the first included, with the potentials and currents of that instant. It
needs no initial value; the scheme and `adaptive` of the step do not apply to
it. Displacement currents and induction are neglected (DC, or AC well below the
frequencies where they matter).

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
- **Quasi-static** (`test_electric_quasi_static.py`): a terminal ramped in time,
  followed exactly at every written instant, the first included, with backward
  Euler and Crank-Nicolson alike.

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

- J. D. Jackson, *Classical Electrodynamics*, 3rd ed., Wiley, 1999, §5.1 and
  §7.5 (Ohm's law, charge relaxation in conductors).
- W. M. Haynes (ed.), *CRC Handbook of Chemistry and Physics*, 97th ed., CRC
  Press, 2016 (resistivity of copper).
