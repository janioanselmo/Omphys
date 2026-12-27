# omphys-electric

[![PyPI](https://img.shields.io/pypi/v/omphys-electric)](https://pypi.org/project/omphys-electric/)

Install: `pip install omphys-electric` (it brings the core, `omphys`); the FEM
stack that `omphys run` needs (dolfinx, PETSc, MPI, Gmsh) comes from conda-forge, see
the [Omphys README](https://github.com/janioanselmo/Omphys#readme).

Physics module: **electric currents** in conductors (ADR 0018, implementation
plan item 1) and **electrostatics** in dielectrics (ADR 0049). Type `PHYSICS`;
depends on no module.

Status: `electric_currents`, field `electric_potential` (V), material property
`electrical_conductivity` (S/m, constant or tabulated in the potential),
conditions `electric_potential` and `ground` (also on interfaces),
`normal_current_density` and natural insulation, source `current_source` (A/m³),
boundary quantity `current` (A, the consistent current, positive leaving),
derived field `current_density` (A/m², the vector J = −σ∇V in discontinuous
Lagrange of one degree less than the potential; written to `<stem>_current_density`).
Contact resistance on interfaces (ADR 0020, PR 8): `electrical_contact`
(`contact_resistance`, Ω·m²) and `thin_resistive_layer` (`thickness`,
`electrical_conductivity`), the potential jumping by `R_c J_n`; the current through
the contact and `contact_power` (W) on it; stationary steps, not coupled yet.
Stationary, and quasi-static in transient steps: no time derivative, solved at
each instant, no initial value. With `options: {formulation: electroquasistatic}`
(ADR 0044) the displacement current is added (material property
`relative_permittivity`, dimensionless; an initial potential), integrated in time
by the step's scheme; the `current` is then the total one, and the derived fields
add `displacement_current_density` and `total_current_density`. Plane 1D/2D/3D and `2d_axisymmetric`; Lagrange
P1 (default), P2 or P3 (`discretization: {degree: 2}`, ADR 0017). Values of the
conditions and sources may be expressions or tables in space and time (ADR 0015).

σ(T) (a table in `temperature`) and Joule heating come with `omphys-multiphysics`
(ADR 0018, item 2). Not yet: floating potential / current-driven terminal in
`electric_currents`.

`electrostatics` (ADR 0049, RF-14): −∇·(ε₀ε_r∇V) = ρ_v, field `electric_potential`
(renamable, ADR 0035), material property `relative_permittivity` (required;
constant, table, expression, ADR 0045, or tensor, ADR 0048; one that reads the potential or the time
goes to Newton's residual), source `space_charge_density` (C/m³), conditions
`electric_potential`, `ground`, `zero_charge` (the default), `surface_charge_density`
(C/m², on outer boundaries or interfaces) and `floating_potential` (a conductor at
an unknown constant potential with a given `charge`, 0 C by default; solved by
superposition with one LU factorisation, linear permittivity; in transient steps at each
instant, with a charge that may vary in time), and
`thin_dielectric_layer` on interfaces (`thickness`, `relative_permittivity`: the potential
jumps, D_n = ε₀ε_l (V₁ − V₂)/d; its energy is `layer_energy`).
Outputs: the consistent `charge` on every boundary (C, C/m, C/m²), derived fields
`electric_field`, `electric_field_norm`, `electric_displacement`,
`electric_energy_density`, region quantity `electric_energy` (½∫E·D), and the
Maxwell capacitance matrix of the terminals named on the conditions (`terminal:
<name>`; `<stem>_capacitance_matrix.csv` and `engine.matrices` in the manifest).
With `options: {maxwell_force: conductors}`, also the electrostatic force on each conductor
(`maxwell_force_x`, `_y`, `_z`, N), from a volume integral of the Maxwell stress; the
permittivity may vary in space (not with the potential). With `bodies: {particle: [core,
coat]}`, the force on each of these groups of dielectric regions, as region quantities; in an
incompressible liquid it includes the pressure the field sets up around the body. Not yet:
open domains. Theory: `docs/theory/electrostatics.md`.

## Layout (ADR 0008)

| Item | Where |
| --- | --- |
| Manifest | `src/omphys_electric/manifest.py` |
| Declarative physics description (domain) | `src/omphys_electric/domain/electric_currents.py`, `electrostatics.py` |
| Weak form (FEniCSx) | `src/omphys_electric/infrastructure/fenicsx/formulation.py`, `electrostatics.py`, `maxwell_force.py` |
| Theory page and tutorial | `docs/theory/electric-currents.md`, `docs/theory/electrostatics.md` (main docs) |
| Examples | `examples/electric/busbar/`, `busbar_joint/`, `capacitor_fringing/` |
| Tests | `tests/` (unit), `tests/integration/` (FEM) |
| Entry points | `pyproject.toml`: `omphys.modules`, `omphys.physics`, `omphys.fenicsx` |

## Verification (`tests/integration/`, serial and `mpirun -n 2`)

- MMS, L2 rates against h: plane 2D P1 2.00, P2 3.02, P3 3.99; 3D P1 2.00, P2 2.94;
  axisymmetric P1 2.00, P2 2.98. `current_density` against −σ∇V: plane 2D P1 0.99,
  P2 2.01, P3 2.99; 3D P1 0.94, P2 1.93; axisymmetric P1 1.00, P2 1.99.
- Bar R = L/(σA) in 1D, 2D and 3D through the boundary `current` (relative error
  below 1e-14), and its `current_density` field σU/L (relative error below 1e-13
  with P1 and P2, cross components below 1e-13 of it); bar fed with a current
  density; two layers in series; uniform source between grounded
  ends (Q L / 2 per end, exact); coaxial cylinders, axisymmetric (current error
  1.8e-4 P1, 4e-8 P2, 0.1 mm mesh); σ(V) Kirchhoff bar (1e-9, also its
  `current_density`).
- `current_density` with a contact and between materials: uniform J through the 1D
  series with a contact (1e-13); 2D series with and without a contact, (I/A, 0) in
  every cell of the VTK file (1e-12); conductors side by side carrying current
  along y keep their own σ_i U/H up to the interface (the tangential jump);
  MMS with a contact, L2 rates P1 1.03, P2 1.97.
- Quasi-static: a ramped terminal followed exactly at every instant, backward
  Euler and Crank-Nicolson alike.
