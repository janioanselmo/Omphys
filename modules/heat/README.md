# omphys-heat

Physics module: **heat transfer** (conduction, convection and surface radiation,
volumetric sources). Phase 1 of the roadmap; this is the reference module the
other modules copy.

Status: skeleton. The manifest is registered; the physics is not implemented yet.

## What a module must contain (ADR 0008)

| Item | Where |
| --- | --- |
| Manifest (name, version, kind, core compatibility, what it offers) | `src/omphys_heat/manifest.py` |
| Declarative physics description (domain) | `src/omphys_heat/domain/` |
| Weak form for at least one engine | `src/omphys_heat/infrastructure/fenicsx/` |
| Verification benchmarks (MMS + at least one analytical solution) | `benchmarks/` |
| Theory page and tutorial | `docs/` |
| Tests | `tests/` |
| Entry point | `pyproject.toml`, group `omphys.modules` |

## Planned verification

- Method of manufactured solutions in 2D and 3D, P1 and P2, expected L2 rates 2 and 3.
- 1D steady conduction in a slab with Dirichlet/Robin ends (analytical).
- Transient 1D conduction in a semi-infinite solid (error-function solution).
