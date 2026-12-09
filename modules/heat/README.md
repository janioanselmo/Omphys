# omphys-heat

[![PyPI](https://img.shields.io/pypi/v/omphys-heat)](https://pypi.org/project/omphys-heat/)

Install: `pip install omphys-heat` (it brings the core, `omphys`); the FEM
stack that `omphys run` needs (dolfinx, PETSc, MPI, Gmsh) comes from conda-forge, see
the [Omphys README](https://github.com/janioanselmo/Omphys#readme).

Physics module: **heat transfer** (conduction, convection and surface radiation,
volumetric sources). Phase 1 of the roadmap; this is the reference module the
other modules copy.

Status: conduction, fixed temperature, heat flux, convection, surface radiation
(Newton) and volumetric sources, in stationary and transient (backward Euler,
Crank-Nicolson) studies, with FEniCSx (`omphys_heat.infrastructure.fenicsx`).
Heat flux, convection, radiation and sources may be expressions or tables in
space, time and temperature, fixed temperatures in space and time, and the
initial temperature in space (ADR 0015). The model file chooses Lagrange P1 (default),
P2 or P3 elements (`discretization: {degree: 2}`, ADR 0017). On interfaces between
regions (ADR 0020): a surface heat source, a fixed temperature and, in stationary linear
studies, a thermal contact resistance (`thermal_contact`; the temperature jumps).

## What a module must contain (ADR 0008)

| Item | Where |
| --- | --- |
| Manifest (name, version, kind, core compatibility, what it offers) | `src/omphys_heat/manifest.py` |
| Declarative physics description (domain) | `src/omphys_heat/domain/` |
| Weak form for at least one engine | `src/omphys_heat/infrastructure/fenicsx/` |
| Verification benchmarks (MMS + at least one analytical solution) | `benchmarks/` |
| Theory page and tutorial | main docs: `docs/theory/heat-transfer.md`, `docs/tutorials/first-heat-simulation.md` |
| Tests | `tests/` |
| Entry point | `pyproject.toml`, group `omphys.modules` |

## Verification (`tests/integration/`)

- Thermal contact (`test_heat_contact.py`): 1D wall with `R_c`, jump `q R_c` and flows to
  2e-14 (P1, P2); MMS with a jump, L2 rates P1 2.00 and P2 3.11; a meshed thin layer
  `k = d/R_c` converges to the jump solution at order 2; serial and `mpirun -n 2`.
- MMS in 2D, P1 and P2: L2 rates 2.09 and 3.10, with convection and with radiation.
- Element degree from the model file (`test_heat_discretization.py`): MMS in 2D with the
  data and the degree written in the model file, L2 rates P1 2.14, P2 3.16, P3 4.14;
  through `omphys run`, a quadratic temperature reproduced by P2 and a cubic one by P3 at
  every node of the `.bp` output (P2 misses the cubic by 4e-4 K).
- MMS in time: backward Euler 1.01, Crank-Nicolson 2.00.
- Closed-form solutions: steady walls in 1D, 2D and 3D (temperature, flux,
  convection, source); 1D wall with radiation and convection; Fourier series of
  a cooling slab; lumped radiative cooling; steady limit of a long transient.
- Boundary heat flow (`heat_flow` in the manifest), the consistent (residual,
  "reaction") flow, exactly conservative: walls with fixed temperatures or
  convection exact to 1e-14; source wall Q V / 2 per face to 7e-14 with P2 and
  with coarse P1 in 1D, 2D and 3D (the flow from the gradient was 8 % to 10 %
  low); a plate with a corner between two fixed faces, convection and a heat
  flux: the convection face equals the integral of h (T - T_inf), the flux face
  the prescribed flux and the sum the source power, to 1e-12; pipe wall
  converges at order 2.00 (P1) and 4.01 (P2), relative error 4e-6 and 1e-11
  with a 0.5 mm mesh (the gradient: order 1 and 2, 4e-3 and 1e-5); k(T)
  Kirchhoff wall exact (1e-13); stored heat plus flows equal the source at
  every time step to 7e-14, backward Euler and Crank-Nicolson, with and
  without radiation.
- Expressions and tables (`test_heat_expressions.py`), all data from model files:
  MMS in 2D with source, heat fluxes and convection temperatures as expressions in
  x and y, L2 rates P1 2.06, P2 3.08; MMS in time with a source in x and t and a
  heat flux in t, backward Euler 0.98, Crank-Nicolson 2.10 (linear path) and 2.01
  (Newton path, with a convection coefficient h(t)); 1D wall with h(T) linear in T
  against the balance, rel 2e-12 with k constant and 9e-11 with k(T), 3 Newton
  iterations, heat flows exact to the Newton tolerance (5e-10), also with k(T);
  time tables (linear and previous) equal to the equivalent expressions, and t of a
  stationary step at the end of the previous step; axisymmetric rod with a source
  in r (centre rel 6e-5, its power through the surface to round-off); example
  `heated_plate` (0.0025 K, heat flow exact).
- Fixed temperatures and initial values that vary (`test_heat_dirichlet.py`): MMS in
  2D with the temperature fixed to an expression in x and y, L2 rates P1 2.08, P2 3.09
  (linear and Newton paths); MMS in time with the temperature fixed to an expression in
  x and t at both ends, backward Euler 0.98, Crank-Nicolson 2.00 (linear and Newton
  paths); decay of an initial profile sin(pi x / L) between faces at 300 K, centre
  within 0.003 K of exp(-alpha (pi/L)^2 t) and face heat flows within 1 %; a stationary
  step after a ramp takes the face temperature at the end of the ramp; example
  `ramped_wall` against its series solution (1e-7 K).
