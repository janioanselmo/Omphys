# Architecture document (v0.1)

*Open source multiphysics simulator for STEM. Author: Jânio Anselmo. Version of 2026-12-06;
translated to English and brought up to date with the repository on 2026-12-09.*
*Living document: structural changes go in as ADRs in `docs/adr/`.*

## Summary

The project is an open source multiphysics simulator for any STEM field: a
generic core on top of an existing finite element engine (FEniCSx), to which
physics, coupling and application modules are added to cover diverse fields
(thermal, electrical, mechanical, chemical, biomedical and others). It is
organized with DDD and a hexagonal architecture, Python code following PEP 8 and
documentation in the Diátaxis format.

Complete requirements cannot be settled all at once in scientific software; they
mature with the first real cases. That is why this document is living and every
structural decision becomes an ADR.

**Name:** "OpenSim" is already an established biomechanics software (Stanford) and
"MPhys" is already a multiphysics library of the OpenMDAO ecosystem. The final name is
**Omphys** (ADR 0011, 2026-12-08); the Python packages remain `omphys`.

## Vision and scope

Let students and researchers in any STEM field build, run and validate
multiphysics simulations by describing the problem in a configuration file,
without writing weak forms, with reproducible and traceable results. Coverage
grows through modules: each new field comes in as a package that registers
itself with the core, without changing it.

**Target audience**

- Students and researchers in engineering (electrical, mechanical, chemical, civil,
  biomedical), physics, geosciences and related fields who today depend on a commercial license.
- Developers of numerical methods and research groups who want to publish
  a module for their field on a common base.
- Teachers who need reproducible teaching cases.

**Package levels**

| Level | What it is | Examples |
| --- | --- | --- |
| Core | Geometry, mesh, materials, studies, solvers, results, verification, module registry. Knows no specific physics | `omphys` |
| Physics modules | One generic field equation, with its boundary conditions | Heat transfer, electric currents, solid mechanics, species transport, coefficient-form PDE |
| Coupling modules | Terms that link physics | Joule heating, thermal expansion, thermal damage |
| Application modules | Physics, couplings, materials and examples of one field | Biomedical (bioheat, electroporation), electronics (PCB heating, piezoelectricity), geosciences (porous media) |

**v1.0 coverage**

- Physics: heat transfer, electric currents and electrostatics, solid
  mechanics (linear elastic and hyperelastic), species transport and coefficient-form
  PDE (equivalent to COMSOL's "Coefficient Form PDE").
- Couplings: Joule heating, thermal expansion, properties dependent on temperature or field.
- First application module: biomedical, where real cases and comparison data already exist.

**After v1.0** (according to demand and contributors): laminar flow,
magnetostatics and eddy currents, acoustics, piezoelectricity, electrochemistry
and porous media.

**Out of scope**

- Matching COMSOL or ANSYS in breadth: coverage grows module by module, each with its own verification.
- An own parametric CAD: geometry comes from Gmsh, CAD files or FreeCAD.
- Turbulent and high-performance CFD: whoever needs it couples with OpenFOAM via preCICE.
- An own graphical interface before v1.0 (the FreeCAD workbench fills that role before then).
- Native Windows support: the official path is WSL2 or Docker.

## Functional requirements

Priority: M = must, S = should, C = could (if time allows).

| ID | Context | Requirement | Prio. | Phase |
| --- | --- | --- | --- | --- |
| RF-01 | Geometry | Generate primitive geometries (box, cylinder, sphere, union and subtraction) via Gmsh, in 1D, 2D, 2D axisymmetric and 3D | M | 1 |
| RF-02 | Geometry | Import meshes (.msh, .xdmf) and CAD geometries in STEP, IGES, BREP and STL (OpenCASCADE, through Gmsh) | M | 1 |
| RF-03 | Geometry | Name regions and boundaries by physical tags, used throughout the model | M | 1 |
| RF-04 | Geometry | Mesh quality report | S | 2 |
| RF-05 | Geometry | Local refinement by region or distance to an entity | S | 2 |
| RF-06 | Geometry | Import meshes generated from images (CT, MRI, micro-CT) by an external tool | C | 4 |
| RF-07 | Materials | Versioned material library organized by field, each property with unit and reference | M | 1 |
| RF-08 | Materials | Constant, tabulated, anisotropic or variable-dependent properties (T, \|E\|, strain) | M | 2 |
| RF-09 | Materials | Assign materials to regions and override properties in the model | M | 1 |
| RF-10 | Modules | Register modules as plugins (entry points) | M | 1 |
| RF-11 | Modules | Each module declares variables, parameters, boundary conditions, couplings and benchmarks | M | 1 |
| RF-12 | Modules | `omphys modules` lists installed modules, versions and problems | S | 2 (done in phase 0) |
| RF-13 | Physics | Heat transfer (conduction, convection, surface radiation, sources) | M | 1 |
| RF-14 | Physics | Electric currents and electrostatics | M | 2 |
| RF-15 | Physics | Solid mechanics: linear elastic and hyperelastic | M | 2 |
| RF-16 | Physics | Species transport (diffusion, convection, reaction) | M | 3 |
| RF-17 | Physics | Coefficient-form PDE defined in the YAML | M | 3 |
| RF-18 | Physics | Boundary conditions: Dirichlet, Neumann, Robin, periodic, contact between regions | M | 1 |
| RF-19 | Coupling | Joule heating, thermal expansion, properties dependent on another field | M | 2 |
| RF-20 | Application | Biomedical module: Pennes bioheat, Arrhenius damage, electroporation, tissues | M | 3 |
| RF-21 | Study | Stationary, transient (fixed and adaptive step) and eigenvalue | M | 1 |
| RF-22 | Study | Parametric sweep | S | 3 |
| RF-23 | Study | Monolithic and segregated coupling | M | 2 |
| RF-24 | Execution | Serial and parallel (MPI) with the same file | M | 2 |
| RF-25 | Results | Export fields in XDMF/VTX for ParaView | M | 1 |
| RF-26 | Results | Probes and derived quantities (integrals, maxima, fluxes, energies) | M | 2 |
| RF-27 | Results | Plots and automatic report per run | S | 3 |
| RF-28 | Interfaces | CLI: `validate`, `run`, `report`, `bench` | M | 1 |
| RF-29 | Interfaces | Public, stable Python API | M | 1 |
| RF-30 | Interfaces | Graphical interface on the same API | C | 5 |
| RF-31 | Geometry | Preserve CAD solid and face names as regions and boundaries, with a mapping report | M | 2 |
| RF-32 | Geometry | Optional FreeCAD adapter: read `.FCStd` with labels and groups | S | 2 |
| RF-33 | Geometry | FreeCAD spreadsheet parameters as sweep parameters | C | 3 |
| RF-34 | Interfaces | FreeCAD workbench: select faces, assign materials and conditions, export YAML and run | S | 4 |

## Non-functional requirements

| ID | Attribute | Verifiable requirement |
| --- | --- | --- |
| RNF-01 | Correctness | Every physics has an MMS test with its convergence rate checked in CI |
| RNF-02 | Reproducibility | Each run writes a manifest: model hash, versions, commit, mesh, date, number of MPI processes |
| RNF-03 | Units | Every quantity comes in with an explicit unit (pint); conversion to SI at the domain boundary |
| RNF-04 | Traceability | Every material property has a source and a validity range |
| RNF-05 | Extensibility | A new module comes in as a plugin in its own package; the core imports no module |
| RNF-06 | Domain isolation | `domain/` imports no engine, mesher, CAD or I/O; checked by import-linter |
| RNF-07 | Performance | Thermo-electric case with ~1 million elements in < 10 min with 8 processes (initial target) |
| RNF-08 | Portability | Linux and macOS via conda-forge; Windows via WSL2; official Docker image |
| RNF-09 | Quality | Ruff without warnings, strict mypy, coverage ≥ 85% in domain and application |
| RNF-10 | Stability | SemVer; `schema_version` in the YAML with automatic migration |
| RNF-11 | Useful errors | A configuration error points to file, line, field and a suggestion |
| RNF-12 | License and citation | Permissive license, `CITATION.cff`, DOI per release |

## Architecture decisions

Summary; details in `docs/adr/`.

| ADR | Decision |
| --- | --- |
| 0001 | Python ≥ 3.11 (≥ 3.12 since ADR 0016); C++ only if a measured bottleneck requires it |
| 0002 | FEM engine: FEniCSx, behind the `SolverBackend` port |
| 0003 | Mesh and geometry: Gmsh |
| 0004 | Model in YAML validated by Pydantic v2 |
| 0005 | Units with pint, SI at the boundary |
| 0006 | DDD + hexagonal architecture |
| 0007 | BSD-3-Clause license (accepted by the author on 2026-12-08) |
| 0008 | Generic core + modules as plugins with mandatory verification |
| 0009 | `GeometrySource` port with Gmsh, CAD file and FreeCAD adapters; FreeCAD workbench as the first GUI |
| 0010 | pint allowed in the domain, only in the shared kernel (`domain/shared`) |
| 0011 | Project name: Omphys (packages `omphys`) |
| 0012 | Modules publish physics interfaces through the `omphys.physics` entry points |
| 0013 | Modules publish FEniCSx formulations through `omphys.fenicsx`, built from a `FenicsxContext` |
| 0014 | CAD sources map solids by name and faces by position, with a mapping report |
| 0015 | Values that vary in space and time are unit-checked expressions and tables, parsed in the domain and translated to UFL |
| 0016 | Dependency, toolchain, security and release policy |
| 0017 | The model file chooses the finite-element degree per physics (`discretization`) |
| 0018 | Physics are coupled through shared fields and coupling terms, solved segregated or monolithic by the core |
| 0019 | Probes are declared at the top level of the model and sampled on every solved field |
| 0020 | Conditions on internal faces are declared as oriented interfaces between two regions |
| 0021 | FreeCAD integration: a solver in the FEM workbench first, an own workbench later (amends 0009) |
| 0022 | Surface-to-surface radiation by the net-radiation method on facet patches |
| 0023 | Adaptive time stepping by step doubling, with the span as output grid |
| 0024 | Density and heat capacity tabulated in temperature enter the θ scheme in enthalpy form |
| 0025 | A physics may be active on part of the regions, solved on a sub-mesh |
| 0026 | A user-written PDE (`omphys-pde`) in coefficient or general form, unit-checked |
| 0027 | Extension points of the physics interface |
| 0028 | Second-order time steps (generalized-α) and eigenvalue studies (SLEPc shift-and-invert) |
| 0029 | Newton's method has no absolute tolerance by default |
| 0030 | One-step installation for v1.0 (WSL distribution on Windows, conda installer on Linux and macOS) |
| 0031 | Parametric sweeps: model parameters as `$name`, a `sweep` block, one run per point |

ADRs 0012–0031 were added to this table on 2026-12-09; the full list, with each status, is in
the [ADR index](../adr/index.md).

**Tension between DDD and FEM:** a weak form is written in the engine's language
(UFL) and cannot live in the pure domain. The domain describes the physics
declaratively (equation, coefficients, boundaries, units) and each module brings,
for each supported engine, the formulation that translates this description into weak
forms. Changing engines means rewriting the formulations, not the model.

## Domain model (DDD)

The aggregate root is `SimulationModel`: it brings together geometry, material
assignment, physics, couplings and studies, and is only valid if all
references between them resolve.

### Bounded contexts

Names as in the code on 2026-12-09.

| Context | Responsibility | Entities and aggregates | Value objects |
| --- | --- | --- | --- |
| Geometry | Shape, named regions and boundaries | `Geometry`, `Region`, `Boundary`, `MeshSpec` | `RegionTag`, `BoundaryTag`, `MeshSize` |
| Materials | Materials from any field and their properties | `Material`, `MaterialLibrary` | `Property`, `PropertyModel`, `Reference` |
| Physics | Field equation abstractions | `PhysicsInterface` (declarative description published by modules), `PhysicsSetup` (the physics configured in the model) | `BoundaryCondition`, `Source`, `FieldVariable`, `InitialCondition`, `ParameterSpec`, `Parameters` |
| Coupling | Coupling abstractions | `CouplingInterface` (published by `COUPLING` modules), `CouplingSetup` (the coupling configured in the model) | `CouplingRole`, `RoleField` |
| Expressions | Values that vary in space, time or a solved field (ADR 0015) | `Expression`, `Table` | `Checked`, `Scope`, `Dependence` |
| Study | What to solve and how to advance in time | `Study`, `Step` (`Stationary`, `Transient`, `Eigenvalue`, `Eigenfrequency`) | `TimeSpan`, `TimeScheme`, `AdaptiveStepping`, `SolverSettings`, `CouplingStrategy`, `CouplingSettings` |
| Sweep | Model parameters and parametric sweeps (RF-22, ADR 0031) | `Sweep` | `ModelParameter`, `SweepAxis`, `SweepPoint`, `Combination` |
| Results | What to measure and export | `PointProbe`, `LineProbe` | `OutputSettings`, `OutputFormat` |
| Verification | Prove that the code is right | `ManufacturedSolution` | `ConvergenceLevel` |
| Modules | Discover, register and check modules | `ModuleRegistry` | `ModuleManifest`, `ModuleKind` |

The shared context (`shared/`) holds `Quantity`, identifiers, errors and events.

### Layers

Dependencies point inward; the infrastructure implements the application's ports.

```mermaid
flowchart LR
    subgraph interfaces["interfaces/"]
        CLI["CLI (Typer)"]
        API["Python API"]
    end
    subgraph application["application/"]
        UC["use cases"]
        P["ports: GeometryMesher, SolverBackend, EigenSolver,<br/>DocumentReader, PhysicsCatalog, CouplingCatalog,<br/>MaterialRepository, ManifestWriter"]
    end
    subgraph domain["domain/ (pure Python)"]
        D["SimulationModel + contexts"]
    end
    subgraph infrastructure["infrastructure/"]
        FX["FEniCSx + PETSc"]
        GM["Gmsh / CAD files"]
        FC["FreeCAD (optional)"]
        IO["YAML / XDMF / VTK"]
    end
    interfaces --> application --> domain
    interfaces --> infrastructure
    infrastructure -. implements .-> P
```

- **domain/**: entities, value objects, invariants and events. No I/O, no engine.
- **application/**: use cases and ports (`typing.Protocol`).
- **infrastructure/**: adapters; heavy libraries imported lazily.
- **interfaces/**: CLI and public API; composition root.

### Modules (plugins)

Each module is its own package (`omphys-heat`, `omphys-solid`, `omphys-bio`, …)
with the same layers, registered by an entry point in the `omphys.modules` group. A
module only enters the official repository if it brings:

1. a manifest: name, version, kind, compatibility with the core and what it offers;
2. a declarative description of each physics (domain) and a formulation for at least one engine;
3. verification benchmarks (MMS and at least one analytical solution) in CI;
4. a theory page, a tutorial and examples.

Dependency rule between kinds: physics depends on no module;
coupling depends only on physics; application depends on physics or coupling. The
biomedical module reuses `HeatTransfer` instead of reimplementing the heat equation.

## Folder structure

```text
omphys/
├── pyproject.toml            # uv workspace + Ruff, mypy, pytest, import-linter
├── environment.yml           # conda-forge with dolfinx, gmsh, petsc, mpi
├── CLAUDE.md                 # guide for Claude Code
├── core/                     # omphys package (core)
│   ├── src/omphys/{domain,application,infrastructure,interfaces}
│   └── tests/{unit,integration,regression}
├── modules/
│   ├── heat/                 # omphys-heat (reference)
│   ├── electric/  solid/  species/  pde/
│   ├── multiphysics/         # couplings between physics
│   └── bio/                  # biomedical application
├── integrations/freecad_workbench/
├── data/materials/
├── examples/
├── benchmarks/{verification,validation}
├── docs/{tutorials,how-to,reference,explanation,theory,adr}
├── docker/                # engine image (conda-lock.yml + wheels) and WSL distribution (ADR 0030)
└── .github/{workflows,ISSUE_TEMPLATE}
```

### Example YAML model (`schema_version: 1`)

The format is described in [Model file](../reference/model-file.md) and is validated by
`omphys validate`. Intended example for phase 3, with the `heat`, `electric`,
`multiphysics` and `bio` modules. As of 2026-12-09 the `joule_heating` coupling and the
`electric_currents` physics exist (written below in their current syntax); `bioheat`,
`thermal_damage` (module `bio`) and derived outputs such as the lesion volume are still planned:

```yaml
schema_version: 1
name: rf-ablation-liver
geometry:
  space: 3d
  source: {cad: geometry/liver_electrode.step}
  regions: [tissue, electrode]
  boundaries: [active_tip, ground_plate]
materials:
  liver: {library: bio/liver, regions: tissue}
  electrode: {library: metals/stainless_steel_304, regions: electrode}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: active_tip, electric_potential: 20 V}
      - {type: ground, boundaries: ground_plate}
  heat:
    type: bioheat                  # planned (module bio)
    initial: {temperature: 37 degC}
couplings:
  joule:
    type: joule_heating
    physics: {electric: electric, heat: heat}
  damage:                          # planned (module bio)
    type: thermal_damage
    physics: {heat: heat}
    model: arrhenius
studies:
  main:
    coupling_strategy: segregated
    steps:
      - {type: transient, span: {end: 600 s, step: 1 s}}
outputs:                           # planned: derived quantities
  fields: [temperature, electric_potential, damage]
  derived: [lesion_volume, max_temperature]
```

## Code standards

| Topic | Standard | Tool |
| --- | --- | --- |
| Style | PEP 8, 99 columns | Ruff |
| Docstrings | PEP 257, NumPy style, with units | Ruff (D) |
| Typing | Type hints on all public code; strict | mypy |
| Architecture | Layer and module rules | import-linter |
| Tests | pytest; unit tests without the FEM engine; `-m integration` for the rest | pytest, pytest-cov |
| Commits | Conventional Commits | pre-commit |
| Versions | SemVer, CHANGELOG | Keep a Changelog |
| Dependencies | Weekly updates | Dependabot |

Naming conventions: `snake_case` for functions and modules, `PascalCase` for
classes; descriptive physical names (`thermal_conductivity`, never `k`) and
short symbols only in the formulations; use cases as verbs (`run_study`),
ports as roles (`SolverBackend`), adapters named after the technology
(`FenicsxSolverBackend`); immutable value objects.

## Documentation

Sphinx + MyST, published on GitHub Pages (workflow `docs.yml`), organized in
Diátaxis: tutorials, how-to guides, reference and explanation, plus the theory
manual (strong equation, weak form, assumptions, limits and references of each physics).

## Verification and validation

| Level | Question | Method | Where it runs |
| --- | --- | --- | --- |
| Code verification | Does it converge at the theoretical rate? | MMS: L2 and H1 error on 3 to 4 meshes, rates p+1 and p | CI on every PR |
| Solution verification | Does it match analytical solutions? | 1D conduction, Euler-Bernoulli beam, coaxial cylinders, 1D Pennes (bio) | CI on every PR |
| Cross-comparison | Does it match another software? | Same case in COMSOL and in omphys, difference documented | At each release |
| Validation | Does it represent the experiment? | Published cases, with the source cited | Weekly workflow |

## Roadmap

```mermaid
flowchart TB
    F0["Phase 0 · Foundation<br/>repository, CI, layer rules, ADRs"] -->|"CI green and rules enforced ✅"| F1
    F1["Phase 1 · Core + heat module<br/>domain, YAML, Gmsh, heat, CLI, XDMF"] -->|"MMS + analytical + COMSOL case ✅"| F2
    F2["Phase 2 · Electric, mechanical, multiphysics<br/>MPI, probes, reading .FCStd"] -->|"published validation case"| F3
    F3["Phase 3 · Biomedical, transport, generic PDE<br/>sweeps, reports"] -->|"thesis simulations running"| F4
    F4["Phase 4 · v1.0<br/>docs, FreeCAD workbench, DOI, paper"] -->|"paper submitted"| F5
    F5["Phase 5 · Graphical interface"]
```

### Status as of 2026-12-09

The phases overlap: parts of phases 2 and 3 were done before phase 2's gate. Details in the
[CHANGELOG](https://github.com/janioanselmo/Omphys/blob/main/CHANGELOG.md).

| Phase | Status | Present in the repository | Not yet |
| --- | --- | --- | --- |
| 0 | Done | Monorepo, CI, Ruff, mypy strict, import-linter, pre-commit, Sphinx docs, module system and `omphys modules` | — |
| 1 | Done (2026-12-08) | Domain, YAML (`schema_version: 1`), Gmsh primitives and CAD import, `omphys-heat` (stationary, transient, radiation) with MMS and analytical solutions, `omphys run`, XDMF and the run manifest; COMSOL cross-comparison in `benchmarks/validation/heat_plate_comsol` | — |
| 2 | In progress | `omphys-electric` (`electric_currents`), `omphys-solid` (linear elastic, plane stress), `omphys-multiphysics` (`joule_heating`, `thermal_expansion`; segregated and monolithic, ADR 0018), MPI (tests serial and `mpirun -n 2`), probes (ADR 0019), CAD name mapping (RF-31), properties tabulated in temperature, physics on part of the regions (ADR 0025) | Hyperelasticity (RF-15), electrostatics (RF-14), anisotropic properties (RF-08), mesh quality report (RF-04), local refinement (RF-05), `.FCStd` reader (RF-32; low priority since ADR 0021) |
| 3 | In progress | `omphys-species` (RF-16), `omphys-pde` with coefficient and general form (RF-17, ADR 0026) and `omphys verify`, parametric sweeps (RF-22, ADR 0031), eigenvalue and second-order time steps (ADR 0028) | Biomedical module `omphys-bio` (RF-20; plan only), plots and reports (RF-27), FreeCAD spreadsheet parameters (RF-33) |
| 4 | Started | First release 0.1.0 being prepared (release workflow, Zenodo metadata), FreeCAD FEM-workbench solver add-on in development (ADR 0021, `integrations/freecad_workbench`), one-step installer (ADR 0030; Windows script), paper draft in `paper/` | Release published with DOI, paper submitted |
| 5 | Not started | — | Graphical interface |

The CLI of RF-28 has, as of 2026-12-09, `validate`, `run`, `sweep`, `verify`, `cad`, `schema`,
`modules` and `engine-file` ([command line reference](../reference/cli.md)); `report` and
`bench` do not exist yet.

## Pending decisions

| Decision | Recommendation | Status as of 2026-12-09 |
| --- | --- | --- |
| Repository account | GitHub organization from the start | The repository is public under the author's account, `janioanselmo/Omphys` |
| Documentation language | English in the public docs; Portuguese tutorials later | Decided (Jânio, 2026-12-09): English in the public docs |
| Mesh from images | External tool (3D Slicer, ITK) with an importer | Open |
| Module repository | Monorepo until v1.0 | In place: all modules live in `modules/` |
| FreeCAD integration | In steps: STEP with names (phase 1), `.FCStd` (phase 2), workbench (phase 4) | Amended by ADR 0021 (Jânio, 2026-12-08): a solver in FreeCAD's FEM workbench first, an own workbench later and only if needed; the `.FCStd` reader drops to low priority |
