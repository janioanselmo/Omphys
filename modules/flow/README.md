# omphys-flow

Physics module of [Omphys](https://github.com/janioanselmo/Omphys): **laminar incompressible
flow** of a Newtonian fluid. Type `PHYSICS`; depends on no module. Decision: ADR 0033.

**Limits:** laminar flow only, without a turbulence model; in 3D the memory of the direct solver
bounds the size of the mesh, except for a flow on its own, which may use the iterative one; no events or state variables in a step that solves the flow
alone.

Status: `laminar_flow`, fields `velocity` (m/s) and `pressure` (Pa), stationary and transient (backward Euler, BDF2), plane 2D,
3D and `2d_axisymmetric` without swirl. Navier-Stokes by default; `options: {inertia:
false}` for Stokes flow. Taylor-Hood elements: `discretization: {degree: 2}` (velocity P2,
pressure P1; the default) or 3.

- Material: `dynamic_viscosity` (Pa·s), `density` (kg/m³).
- Conditions: `wall`, `inlet_velocity`, `outlet`, `pressure`, `symmetry`, `slip`,
  `pressure_point`.
- Sources: `body_force`, `gravity`.
- Boundary quantities: `volumetric_flow` and `force_<axis>`.
- Carries heat and species: the `advection` source of `heat_transfer` and
  `species_transport` reads `velocity_x`, `velocity_y`, ... (ADR 0063).
- Reads what it carries: `body_force` (buoyancy of the temperature, of a concentration or of both)
  and `dynamic_viscosity` may depend on the temperature or a concentration, solved with the flow in the same stationary or transient step,
  segregated or monolithic.

- Periodic sides (`constraints:`, ADR 0052), by a translation or a rotation, for a flow solved on its
  own: a representative cell of a porous medium, a repeated section, a sector.

- Large 3D flows: `solver: {linear_solver: iterative}`, for a flow on its own (ADR 0077) or in a
  monolithic group with heat and species (ADR 0080).

Not yet (each refused by `omphys validate`, with what to do instead): the iterative solver in the
segregated loop or with periodic sides, periodic sides in a coupled group, events, state variables, co-simulation and eigenvalue steps.

## Install

```console
$ pip install omphys-flow
$ omphys modules
```

Solving needs the FEM engine (FEniCSx): on Linux from conda-forge, on Windows in WSL or Docker
([Use Omphys on Windows](https://janioanselmo.github.io/Omphys/how-to/use-on-windows.html)). The
engine image and the installers of the same version hold this module. Problems:
<https://github.com/janioanselmo/Omphys/issues>.

## Layout (ADR 0008)

| Item | Where |
| --- | --- |
| Manifest | `src/omphys_flow/manifest.py` |
| Declarative physics description (domain) | `src/omphys_flow/domain/laminar_flow.py` |
| Weak form (FEniCSx) | `src/omphys_flow/infrastructure/fenicsx/formulation.py` |
| Solution of several fields together (core) | `core/src/omphys/infrastructure/fenicsx/fields.py` |
| Theory page | `docs/theory/laminar-flow.md` (main docs) |
| Examples | `examples/flow/lid_driven_cavity/`, `heated_pipe/`, `heated_cavity/` |
| Tests | `tests/` (unit), `tests/integration/` (FEM) |

The measured verification is in the
[theory page](https://github.com/janioanselmo/Omphys/blob/main/docs/theory/laminar-flow.md#verification).
