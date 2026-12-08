# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Monorepo skeleton: `core/` (package `omphys`) and `modules/heat/` (package `omphys-heat`).
- DDD/hexagonal layers with architecture rules enforced by import-linter.
- Module system: `ModuleManifest`, `ModuleRegistry`, discovery through the
  `omphys.modules` entry-point group, `omphys modules` command.
- Tooling: uv workspace, Ruff (PEP 8), mypy strict, pytest, pre-commit, GitHub Actions.
- Documentation skeleton (Sphinx + MyST, Diátaxis), architecture document and ADRs 0001–0009.
- `Quantity` value object: explicit units parsed with pint and stored in SI, with
  absolute/difference temperatures and dimension checks (ADR 0005, ADR 0010).
- `Identifier` value object for naming model entities.
- `UnitError` domain error.
- Geometry context: `Space` (1D, 2D, 2D axisymmetric, 3D), `Region`, `Boundary`,
  `RegionTag`, `BoundaryTag`, `Geometry` (unique names and tags, lookups with
  helpful errors), `MeshSize`, `MeshSpec` and `CellShape`.
- Materials context: `Reference` (citation, DOI or URL), `ValidityRange`,
  `ConstantModel`, `TabulatedModel` (linear interpolation, constant or error
  extrapolation), `Property`, `MaterialId`, `Material` (with overrides, RF-09) and
  `MaterialLibrary` (suggests close ids).
- `UnknownEntityError` moved to the shared kernel (still exported by `domain.geometry`).
- Physics context: `PhysicsInterface` (declarative description published by a module),
  `PhysicsSetup` (validated against the interface), `FieldVariable`, `InitialCondition`,
  `BoundaryConditionKind`, `BoundaryConditionType`, `BoundaryCondition`, `SourceType`,
  `Source`, `ParameterSpec` and `Parameters`.
- Study context: `TimeSpan`, `TimeScheme`, `LinearSolver`, `SolverSettings`,
  `CouplingStrategy`, `Stationary`, `Transient` and `Study`.
- `SimulationModel` aggregate root with `MaterialAssignment`; it reports every
  cross-reference problem at once in a `ModelValidationError`.
- Model file format `schema_version: 1` (Pydantic v2) and its conversion to the
  domain, with every problem located by file, line and field.
- `omphys validate` and `omphys schema` commands; `validate()` and `model_schema()` in the API.
- Ports `DocumentReader`, `PhysicsCatalog` and `MaterialRepository`; adapters
  `YamlDocumentReader` (safe, line numbers, rejects repeated keys),
  `YamlMaterialLibrary` (enforces RNF-04) and `EntryPointPhysicsCatalog`.
- ADR 0012: physics interfaces are published in the `omphys.physics` entry-point group.
- `omphys-heat`: declarative `HEAT_TRANSFER` physics interface.
- Example `examples/thermal/copper_slab`.
- `scripts/setup-wsl.sh`: FEM environment (FEniCSx, PETSc, MPI, Gmsh) in WSL2/Linux without sudo;
  how-to "Use Omphys on Windows (WSL2)".
- FEM stack integration tests, run by a new CI job (serial and `mpirun -n 2`).
- ADR 0011: the project is named Omphys (packages stay `omphys`).

### Changed

- The pint import-linter contract forbids only direct imports, so every context can use `Quantity`.
- ADRs 0001–0011 accepted (0007: BSD-3-Clause).
- Repository renamed to `janioanselmo/Omphys`.
