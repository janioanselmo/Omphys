# omphys-multiphysics

[![PyPI](https://img.shields.io/pypi/v/omphys-multiphysics)](https://pypi.org/project/omphys-multiphysics/)

Install: `pip install omphys-multiphysics` (it brings `omphys`, `omphys-heat` and
`omphys-electric`); the FEM stack that `omphys run` needs (dolfinx, PETSc, MPI,
Gmsh) comes from conda-forge, see the [Omphys README](https://github.com/janioanselmo/Omphys#readme).

Coupling module (`ModuleKind.COUPLING`, ADR 0018): terms that link physics
modules, so that physics modules never depend on each other. Depends on
`omphys-heat`, `omphys-electric` and `omphys-solid` (in the manifest); its code imports neither:
roles bind to physics by the fields they solve.

Status (ADR 0018, implementation plan item 2): `joule_heating`, roles `electric`
(`electric_potential`, reads `electrical_conductivity`) and `heat`
(`temperature`), writes σ|∇V|² into the heat equation and reports `joule_power`
per region. σ(T) needs no coupling: a table of `electrical_conductivity` in
`temperature` makes the two physics one coupled group, solved segregated by the
core. Monolithic strategy: item 3 (done). `thermal_expansion` (2026-12-09), roles
`heat` (`temperature`) and `solid` (`displacement`, reads
`thermal_expansion_coefficient`), parameter `reference_temperature`: the thermal
strain α(T − T_ref)**I** in the solid, through the solid's eigenstrain extension
point (no import of `omphys-solid`). Either field may jump on an interface (`thermal_contact`,
`elastic_interface`, ADR 0020): each side expands with its own temperature.

| Coupling | From → to | Status |
| --- | --- | --- |
| Joule heating | electric → heat | done (segregated and monolithic) |
| Electromagnetic heating (ADR 0072) | wave → heat | done; needs `electromagnetic_waves` of `omphys-rf`, in development and in no release yet |
| Thermal expansion | heat → solid | done (segregated and monolithic) |
| Thermal damage (Arrhenius) | heat → material state | planned |

## Layout (ADR 0008)

| Item | Where |
| --- | --- |
| Manifest | `src/omphys_multiphysics/manifest.py` |
| Coupling interface (domain) | `src/omphys_multiphysics/domain/joule_heating.py`, `electromagnetic_heating.py`, `thermal_expansion.py` |
| Terms (FEniCSx) | `src/omphys_multiphysics/infrastructure/fenicsx/joule.py`, `electromagnetic.py`, `thermal.py` |
| Theory page | `docs/theory/multiphysics.md` (main docs) |
| Examples | `examples/multiphysics/joule_wire/`, `examples/multiphysics/thermal_stress_pipe/` |
| Tests | `tests/` (unit), `tests/integration/` (FEM: wire, Kohlrausch, coupled MMS, thermal stress) |
| Entry points | `pyproject.toml`: `omphys.modules`, `omphys.couplings`, `omphys.fenicsx.couplings` |
