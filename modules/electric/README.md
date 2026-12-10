# omphys-electric

[![PyPI](https://img.shields.io/pypi/v/omphys-electric)](https://pypi.org/project/omphys-electric/)

Install: `pip install omphys-electric` (it brings the core, `omphys`); the FEM
stack that `omphys run` needs (dolfinx, PETSc, MPI, Gmsh) comes from conda-forge, see
the [Omphys README](https://github.com/janioanselmo/Omphys#readme).

Physics module: **electric currents** in conductors (ADR 0018, implementation
plan item 1). Type `PHYSICS`; depends on no module.

Status: `electric_currents`, field `electric_potential` (V), material property
`electrical_conductivity` (S/m, constant or tabulated in the potential),
conditions `electric_potential` and `ground` (also on interfaces),
`normal_current_density` and natural insulation, source `current_source` (A/m³),
boundary quantity `current` (A, the consistent current, positive leaving).
Contact resistance on interfaces (ADR 0020, PR 8): `electrical_contact`
(`contact_resistance`, Ω·m²) and `thin_resistive_layer` (`thickness`,
`electrical_conductivity`), the potential jumping by `R_c J_n`; the current through
the contact and `contact_power` (W) on it; stationary steps, not coupled yet.
Stationary, and quasi-static in transient steps: no time derivative, solved at
each instant, no initial value. Plane 1D/2D/3D and `2d_axisymmetric`; Lagrange
P1 (default), P2 or P3 (`discretization: {degree: 2}`, ADR 0017). Values of the
conditions and sources may be expressions or tables in space and time (ADR 0015).

σ(T) (a table in `temperature`) and Joule heating come with `omphys-multiphysics`
(ADR 0018, item 2). Not yet: floating potential / current-driven terminal,
electrostatics.

## Layout (ADR 0008)

| Item | Where |
| --- | --- |
| Manifest | `src/omphys_electric/manifest.py` |
| Declarative physics description (domain) | `src/omphys_electric/domain/electric_currents.py` |
| Weak form (FEniCSx) | `src/omphys_electric/infrastructure/fenicsx/formulation.py` |
| Theory page and tutorial | `docs/theory/electric-currents.md` (main docs) |
| Example | `examples/electric/busbar/` |
| Tests | `tests/` (unit), `tests/integration/` (FEM) |
| Entry points | `pyproject.toml`: `omphys.modules`, `omphys.physics`, `omphys.fenicsx` |

## Verification (`tests/integration/`, serial and `mpirun -n 2`)

- MMS, L2 rates against h: plane 2D P1 2.00, P2 3.02, P3 3.99; 3D P1 2.00, P2 2.94;
  axisymmetric P1 2.00, P2 2.98.
- Bar R = L/(σA) in 1D, 2D and 3D through the boundary `current` (relative error below 1e-14); bar fed
  with a current density; two layers in series; uniform source between grounded
  ends (Q L / 2 per end, exact); coaxial cylinders, axisymmetric (current error
  1.8e-4 P1, 4e-8 P2, 0.1 mm mesh); σ(V) Kirchhoff bar (1e-9).
- Quasi-static: a ramped terminal followed exactly at every instant, backward
  Euler and Crank-Nicolson alike.
