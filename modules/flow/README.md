# omphys-flow

Physics module: **laminar incompressible flow** of a Newtonian fluid. Type `PHYSICS`;
depends on no module. Decision: ADR 0033.

Status: `laminar_flow`, fields `velocity` (m/s) and `pressure` (Pa), stationary and transient (backward Euler, BDF2), plane 2D,
3D and `2d_axisymmetric` without swirl. Navier-Stokes by default; `options: {inertia:
false}` for Stokes flow. Taylor-Hood elements: `discretization: {degree: 2}` (velocity P2,
pressure P1; the default) or 3.

- Material: `dynamic_viscosity` (Pa·s), `density` (kg/m³).
- Conditions: `wall`, `inlet_velocity`, `outlet`, `pressure`, `symmetry`, `slip`,
  `pressure_point`.
- Sources: `body_force`, `gravity`.
- Boundary quantities: `volumetric_flow` and `force_<axis>`.

Not yet (each refused with a message): coupling with heat or species,
iterative solvers, periodic conditions.

The module is not published on PyPI yet: install it from the repository (`uv sync`, or
`pip install -e modules/flow`).

## Layout (ADR 0008)

| Item | Where |
| --- | --- |
| Manifest | `src/omphys_flow/manifest.py` |
| Declarative physics description (domain) | `src/omphys_flow/domain/laminar_flow.py` |
| Weak form (FEniCSx) | `src/omphys_flow/infrastructure/fenicsx/formulation.py` |
| Solution of several fields together (core) | `core/src/omphys/infrastructure/fenicsx/fields.py` |
| Theory page | `docs/theory/laminar-flow.md` (main docs) |
| Example | `examples/flow/lid_driven_cavity/` |
| Tests | `tests/` (unit), `tests/integration/` (FEM) |

The measured verification is in the
[theory page](https://github.com/janioanselmo/Omphys/blob/main/docs/theory/laminar-flow.md#verification).
