# omphys-multiphysics

[![PyPI](https://img.shields.io/pypi/v/omphys-multiphysics)](https://pypi.org/project/omphys-multiphysics/)

Install: `pip install omphys-multiphysics` (it brings `omphys`, `omphys-heat` and
`omphys-electric`); the FEM stack that `omphys run` needs (dolfinx, PETSc, MPI,
Gmsh) comes from conda-forge, see the [Omphys README](https://github.com/janioanselmo/Omphys#readme).

Coupling module (`ModuleKind.COUPLING`, ADR 0018): terms that link physics
modules, so that physics modules never depend on each other. Depends on
`omphys-heat` and `omphys-electric` (in the manifest); its code imports neither:
roles bind to physics by the fields they solve.

Status (ADR 0018, implementation plan item 2): `joule_heating`, roles `electric`
(`electric_potential`, reads `electrical_conductivity`) and `heat`
(`temperature`), writes σ|∇V|² into the heat equation and reports `joule_power`
per region. σ(T) needs no coupling: a table of `electrical_conductivity` in
`temperature` makes the two physics one coupled group, solved segregated by the
core. Monolithic strategy: item 3.

| Coupling | From → to | Status |
| --- | --- | --- |
| Joule heating | electric → heat | done (segregated) |
| Thermal expansion | heat → solid | planned |
| Thermal damage (Arrhenius) | heat → material state | planned |

## Layout (ADR 0008)

| Item | Where |
| --- | --- |
| Manifest | `src/omphys_multiphysics/manifest.py` |
| Coupling interface (domain) | `src/omphys_multiphysics/domain/joule_heating.py` |
| Terms (FEniCSx) | `src/omphys_multiphysics/infrastructure/fenicsx/joule.py` |
| Theory page | `docs/theory/multiphysics.md` (main docs) |
| Example | `examples/multiphysics/joule_wire/` |
| Tests | `tests/` (unit), `tests/integration/` (FEM: wire, Kohlrausch, coupled MMS) |
| Entry points | `pyproject.toml`: `omphys.modules`, `omphys.couplings`, `omphys.fenicsx.couplings` |
