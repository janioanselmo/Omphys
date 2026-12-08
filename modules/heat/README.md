# omphys-heat

Physics module: **heat transfer** (conduction, convection and surface radiation,
volumetric sources). Phase 1 of the roadmap; this is the reference module the
other modules copy.

Status: conduction, fixed temperature, heat flux, convection, surface radiation
(Newton) and volumetric sources, in stationary and transient (backward Euler,
Crank-Nicolson) studies, with FEniCSx (`omphys_heat.infrastructure.fenicsx`).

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

- MMS in 2D, P1 and P2: L2 rates 2.09 and 3.10, with convection and with radiation.
- MMS in time: backward Euler 1.01, Crank-Nicolson 2.00.
- Closed-form solutions: steady walls in 1D, 2D and 3D (temperature, flux,
  convection, source); 1D wall with radiation and convection; Fourier series of
  a cooling slab; lumped radiative cooling; steady limit of a long transient.
- Boundary heat flow (`heat_flow` in the manifest): walls with fixed
  temperatures or convection exact to 1e-14; source wall energy balance exact
  with P2; pipe wall converges at order 1 (P1) and 2 (P2), relative error
  4e-3 and 1e-5 with a 0.5 mm mesh.
