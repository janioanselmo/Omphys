# Omphys FEM solver for FreeCAD (add-on, in development)

A FreeCAD add-on that makes Omphys a **solver of the FEM workbench**, next to
CalculiX, Elmer, Mystran and Z88 (ADR 0021, option C; amends ADR 0009 item 3
and RF-34). The user builds the analysis with FEM's own objects (materials,
thermal, mechanical and electric constraints, a Gmsh mesh object), adds an
*Omphys* solver and runs it
from the usual solver task panel: **Check → Prepare → Solve → Results**.
Two objects of its own bring the physics FreeCAD's solvers lack (ADR 0039):
*Omphys physics* (Pennes **bioheat** with Arrhenius damage, a user-written
**PDE**) and *Omphys boundary condition*; the solver's `ExtraYaml` is the
escape hatch for the rest.

- **FreeCAD 26.3 or later**; installed with the **Addon Manager**; BSD-3-Clause.
- **A translator only.** The add-on never imports `omphys` (FreeCAD's Python
  is older than Omphys's; an import-linter contract enforces it). It writes
  `model.yaml`, runs Omphys as a separate program and loads the results.
  Every run leaves `model.yaml` in the working folder, so the model can be
  edited and run by hand with `omphys run`.
- **Omphys runs outside FreeCAD:** natively (Linux, macOS: the conda
  environment's `omphys`), in **WSL2** (the default on Windows, set up with
  `scripts/setup-wsl.sh`) or in **Docker** (`docker/Dockerfile`).

Owner's guide: [Use Omphys from FreeCAD](../../docs/how-to/use-omphys-in-freecad.md).

## Status

| Piece | State |
| --- | --- |
| Translator FEM → `model.yaml`: heat (ADR 0021 table), **solid mechanics, electric currents and their couplings** (`thermal_expansion`, `joule_heating`; 09/12/2026) | done, unit tests with fake FEM objects; output checked by `omphys validate` |
| Solver object `Fem::SolverOmphys` and the four machine tasks | done; run headless in real FreeCADs (`tests/freecad_smoke.py`, 09/12/2026): **1.1.4** on Windows (engine in WSL2) and **26.3.0** from conda-forge on Linux; **with the GUI** (`tests/freecad_gui_smoke.py`, 10/12/2026: *Run solver* and the task panel) in 1.1.4 on Windows, after fixing a freeze at the Results step; **26.3 with its GUI by hand: to test (author)** |
| Command builder (native, WSL2, Docker) | done, tested; the **docker mode** runs for real in the `FreeCAD` workflow (Linux, 28/12/2026) with the published engine image: `freecad_smoke.py` cases in a real FreeCAD 26.3 from a folder with spaces and accents, and `runner/tests/test_docker.py` (closed form, owner of the files, 2 MPI processes, *Abort*); Docker Desktop on Windows and macOS: not tested |
| Running the engine (`_runner/process.py`, a copy of `omphys-runner`, ADR 0036 §5, 11/12/2026): output streamed line by line, *Abort*, exit code, timeout | done, tested with fake and real processes; run end to end from Windows through WSL2 |
| Gmsh mesh (`shape.brep` + `mesh.geo` → `mesh.msh`, one physical group per material and constraint, settings of the user's Gmsh mesh object) | done; meshed by the **engine's** Gmsh (WSL2, Docker or native) |
| Results in FreeCAD: each `results/<stem>.pvd`, copied in mm to `results/freecad/`, into a `Fem::FemPostPipeline`; the manifest as a text document | done; loaded in FreeCAD 1.1.4 and 26.3.0 headless, and in 1.1.4 with its GUI (`freecad_gui_smoke.py`; the objects are made in the GUI thread); how it looks: to test (author) |
| One analytic case per constraint (temperature, heat flux and its sign, convection, radiation, body heat source in both modes) | done, `tests/test_analytic_cases.py` (integration) |
| Analytic cases of the solid and the couplings: bar pulled by a `ConstraintForce` and pushed by a `ConstraintPressure`, self weight, free thermal expansion, Joule-heated bar | done, `tests/test_analytic_cases.py` (integration, 09/12/2026): displacement to 4.5e-19 m, von Mises to 1.6e-14 (relative), reactions and current to 1e-6; Joule temperature to 4.3e-12 K, potential to 3.4e-15 V; also in a real FreeCAD 1.1.4 headless (`freecad_smoke.py`: cases `heat`, `solid`, `joule`); the author ran `1.CaixaCalor`, `2.BarraSolido` and `3.BarraJoule` with the GUI (10/12/2026) |
| Thermal stress (heat + solid + `thermal_expansion`): bar heated by 100 K and held in x at both ends, σ_xx = −E α ΔT = −240 MPa; current injected by a `ConstraintCurrentDensity` (*Normal*) and the `current_density` field (J = −σ∇V) back in FreeCAD | done (10/12/2026): `tests/test_analytic_cases.py` (u below 1e-19 m, von Mises below 1e-14 relative, reactions ±96 kN to 1e-6; V below 1e-14 V, J = (1e7, 0, 0) A/m² to 2e-14 relative, 4000 A), `freecad_smoke.py` cases `thermal_stress` and `current` in a real FreeCAD 1.1.4 headless, and `freecad_gui_smoke.py` with `OMPHYS_GUI_SMOKE_CASES=heat,thermal_stress,current` in FreeCAD 1.1.4 with its GUI (both paths; every pipeline coloured by its own field, `current_density` included); **by hand in the GUI: to test (author)** |
| *Omphys physics* `bioheat` and `pde`, *Omphys boundary condition*, solver `ExtraYaml`, the engine asked for the module physics at Check (ADR 0039, 11/12/2026) | done: properties generated from the modules (`physics_catalog.json`, `scripts/freecad_catalog.py`, a test keeps it current); unit tests (`test_omphys_objects.py`, the YAML validated by Omphys); analytic cases through the add-on (`test_analytic_cases.py`: Pennes slab to 2e-5 K, lesion volume of a uniformly heated bar exact, a PDE quadratic in both forms to 1e-6 K) and in a real FreeCAD 1.1.4 headless (`freecad_smoke.py` cases `bioheat`, `pde`); **with the GUI by hand: to test (author)**. Bioheat needs Omphys 1.0.0 or later as the engine |
| Preferences page (runner mode, WSL distribution, Docker image) | later; read from FreeCAD parameters today |
| Engine file (`engine.json`, written by the installers and `omphys engine-file write`; ADR 0030) and *Check Omphys engine* (`omphys --version`, `omphys modules`, version match) | done, unit tests; the GUI dialog: to test (author) |
| CI job with a headless FreeCAD (`FreeCADCmd`) | done: workflow `FreeCAD` (`.github/workflows/freecad.yml`), conda-forge `freecad=26.3` cached, runs `tests/freecad_smoke.py`, then `tests/freecad_gui_smoke.py` in FreeCAD with its GUI under `xvfb`; then the docker mode with the last release's image; weekly, by hand and on PRs touching the add-on; not a required check |

## Mapping

The physics come from the constraints of the analysis: thermal constraints
give heat transfer, mechanical ones solid mechanics, electric ones electric
currents; an analysis with none of them is a heat transfer analysis, as
before. The solver's `Physics` property can force one physics instead, and
its `Coupling` property couples the physics that meet (see Couplings).

### Common

| FEM object | Omphys model |
| --- | --- |
| analysis | one model file; `name` from its label |
| mesh object (its `Shape`) | `geometry.source: {mesh: mesh.msh, unit: mm, regions, boundaries}`, `space: 3d` |
| `MaterialCommon` | `materials.<Name>` (inline properties of the physics solved, units as text) and region `<Name>`; a material without `References` takes the remaining solids |
| Omphys solver: `AnalysisType` (Stationary, Transient, Eigenfrequency), `EndTime`, `TimeStep`, `TimeScheme`, `OutputEvery`, `ElementDegree`, `EigenmodesCount` | `studies.main.steps`, `physics.<label>.discretization.degree` (every physics) |
| Omphys solver: `Physics` (`auto`, `heat`, `solid`, `electric`) | `auto`: the physics of the constraints; otherwise that physics only, the other constraints ignored with a warning |
| Omphys solver: `Coupling` (`auto`, `none`), `CouplingStrategy` (`segregated`, `monolithic`) | `couplings:` and `studies.main.coupling_strategy` (only when there is a coupling) |
| Omphys solver: `MaterialModel`, `Formulation`, `StressField`, `PressureDirection` | `physics.solid.options` (see Solid mechanics) |
| Omphys solver: `ExtraYaml` (lines of YAML) | laid over the model: mappings merge, other values replace, `null` removes; checked by `omphys validate` in Prepare; Check lists the keys it set |
| (always) | `output: {formats: [xdmf, vtk]}`: VTK for FreeCAD, XDMF for ParaView |
| other constraints (contact, tie, spring, plane rotation, centrifugal, flow, magnetic...) | warning, ignored (as Elmer's writer does) |
| solvers, **equations** (Elmer's `Equation` objects: Omphys does not use them), results, post-processing | skipped |

### Heat transfer (`heat_transfer`, label `heat`)

| FEM object | Omphys model |
| --- | --- |
| material card | `ThermalConductivity` → `thermal_conductivity` (required), `Density` → `density`, `SpecificHeat` → `heat_capacity` (both required in a transient) |
| `ConstraintTemperature` (temperature) | `{type: temperature}`, in K |
| `ConstraintTemperature` (concentrated flux, W) | not supported: warning |
| `ConstraintHeatflux` `Flux` | `{type: heat_flux}`, **same sign** (see below) |
| `ConstraintHeatflux` `Convection` | `{type: convection, heat_transfer_coefficient, external_temperature}` |
| `ConstraintHeatflux` `Radiation` | `{type: radiation, emissivity, ambient_temperature}`; cavity radiation: warning |
| `ConstraintInitialTemperature` (`InitialTemperature`; `initialTemperature` in FreeCAD 1.x) | `physics.heat.initial.temperature` (one value for the whole model); without heat transfer: warning |
| `ConstraintBodyHeatSource` *Dissipation Rate* | `{type: heat_source, power_density = rate × density}`, one per material |
| `ConstraintBodyHeatSource` *Total Power* | `power_density = P / volume` of the referenced solids (or the whole shape) |
| amplitude (`EnableAmplitude`, `AmplitudeValues`) | `{table: {time, value}}` in a transient analysis (heat flux, temperature, body heat, displacement, force, pressure), the end values held outside the rows; ignored with a warning in the other analyses, and on convection and radiation |

### Solid mechanics (`solid_mechanics`, label `solid`)

| FEM object | Omphys model |
| --- | --- |
| material card | `YoungsModulus` → `youngs_modulus`, `PoissonRatio` → `poissons_ratio` (both required), `Density` → `density` (required with self weight or Eigenfrequency) |
| `ConstraintFixed` | `{type: fixed}` |
| `ConstraintDisplacement` | `{type: prescribed_displacement, displacement_x/y/z}`: only the components that are not *free*; all free: warning; a formula: error; rotations (beams, shells) and `useFlowSurfaceForce`: warning |
| `ConstraintForce` | `{type: traction, traction_x/y/z}` = `Force` / total area of its faces, along `DirectionVector` (which already holds `Reversed`; by default the outward normal), as CalculiX spreads it; on edges or vertices: error |
| `ConstraintPressure` | `{type: pressure}`, **same sign**: positive pushes on the face (CalculiX `*DLOAD P`, Elmer `Normal Force = -p`); `Reversed` flips it |
| `ConstraintSelfWeight` | `sources: [{type: gravity, acceleration_x/y/z}]` = `GravityAcceleration` × `GravityDirection` (normalised), with the material's density |
| solver `MaterialModel` (`linear_elastic`, `saint_venant_kirchhoff`, `neo_hookean`, `incompressible_neo_hookean`) | `options.material_model`, written when not the default. The hyperelastic models take the same two card properties. `incompressible_neo_hookean` needs `Formulation` `mixed` (Check says so) |
| solver `Formulation` (`displacement`, `mixed`) | `options.formulation`, written when not the default; `mixed` solves the pressure too, for a Poisson's ratio up to 0.5, and needs `ElementDegree` 2 (Check says so) |
| solver `StressField` (`continuous`, `discontinuous`) | `options.stress_field`, written when not the default; `discontinuous` keeps the stress jump between two materials |
| solver `PressureDirection` (`automatic`, `fixed`, `follows_surface`) | `options.pressure_direction`, written when not the default: what a pressure does as the surface turns, in buckling steps and prestressed modes |
| `AnalysisType` Eigenfrequency | `{type: eigenfrequency, modes: EigenmodesCount}`; the solid only (other constraints: warning) |
| `ElementDegree` | 1 or 2 (P2 avoids the shear locking of P1 in bending); 3: error |
| no fixed or prescribed displacement | warning: a free body (rigid-body motion) |

Results: the pipeline `SolverOmphys_main_solid` (the vector field
`displacement`, in m; *Warp by vector* shows the deformed shape) and
`SolverOmphys_main_solid_von_mises_stress` (Pa). `SolverOmphys_Output` lists
the reaction `reaction_force_x/y/z` (N) through every boundary, the force the
surroundings exert on the body, and, for Eigenfrequency, the frequency of each
mode (the pipeline has one frame per mode, time = mode number).

### Electric currents (`electric_currents`, label `electric`)

| FEM object | Omphys model |
| --- | --- |
| material card | `ElectricalConductivity` → `electrical_conductivity` (required; Omphys solves currents in conductors, not electrostatics) |
| `ConstraintElectrostaticPotential` (FreeCAD 1.x; `ConstraintElectromagnetic` in 26.3), Dirichlet, `PotentialEnabled` | `{type: electric_potential}`, in V; at least one is needed |
| the same, Neumann (`ElectricFluxDensity`), or `PotentialEnabled` off | warning, ignored (electrostatics) |
| the same with `ElectricInfinity`/`FarField`, `PotentialConstant`, `CapacitanceBodyEnabled`, `ElectricForcecalculation` or `EnableAV` | warning, that option ignored |
| `ConstraintCurrentDensity` mode *Normal* | `{type: normal_current_density}` from `NormalCurrentDensity_re`, positive **into** the body (as Elmer's `Current Density`; checked in FreeCAD 1.1.4, 10/12/2026: 1e7 A/m² on one end of the bar and 0 V on the other give +1 V at the inlet); imaginary part: warning |
| `ConstraintCurrentDensity` mode *Custom* (a vector) | warning, ignored: it is the source current density of FreeCAD's magnetodynamic solvers; a DC conduction boundary needs the normal component, which the *Normal* mode gives |

Results: the pipelines `SolverOmphys_main_electric` (`electric_potential`,
V) and `SolverOmphys_main_electric_current_density` (`current_density`, the
vector J = −σ∇V in A/m², discontinuous: one degree less than the potential,
constant per cell with `ElementDegree` 1; colour by its magnitude or a
component, or add a *Glyph* filter for arrows). `SolverOmphys_Output` lists
the `current` (A) through every boundary, **positive leaving** the body, and
the range of `current_density`; integrate the current through a face from the
summary, not from the field.

### Couplings

| Physics in the analysis (`Coupling: auto`) | Omphys model |
| --- | --- |
| heat + solid | `couplings.expansion: {type: thermal_expansion, physics: {heat: heat, solid: solid}, reference_temperature}`; `ThermalExpansionCoefficient` → `thermal_expansion_coefficient` (required); the reference (stress-free) temperature is the `ConstraintInitialTemperature`, as for CalculiX (required) |
| heat + electric | `couplings.joule: {type: joule_heating, physics: {electric: electric, heat: heat}}` |
| heat + solid + electric | both |
| `Coupling: none` | the physics are solved one after the other, without coupling |
| `CouplingStrategy` | `studies.main.coupling_strategy`: `segregated` (default, a fixed point) or `monolithic` (Newton on the whole group), ADR 0018 |

### Omphys physics objects (ADR 0039)

Each property is one setting the module declares (`omphys_freecad/physics_catalog.json`,
written by `scripts/freecad_catalog.py` from `api.model_schema(modules=True)` and the
`pde` coefficient tables). A value is text: a number and its unit, `[a, b, c]` for a
vector, or an expression with units in brackets (`1e5[W/m^3]*x`); empty is not written.
*Check* runs `omphys modules` when the model uses one of them and fails if the engine
lacks it.

| FEM object | Omphys model |
| --- | --- |
| *Omphys physics* `bioheat` (`Fem::OmphysPhysics`) | the heat physics becomes `physics.bioheat: {type: bioheat}` (every thermal constraint applies to it; the couplings take it as their heat physics); `References` (solids) → `regions` (whole materials) |
| its *Parameters* `BloodDensity`, `BloodHeatCapacity`, `ArterialTemperature` | `physics.bioheat.parameters` (required) |
| its *Options* `ThermalDamage`, `DamageField` | `physics.bioheat.options` (written when not the default) |
| its *Tissue* `BloodPerfusionRate` (required), `MetabolicHeat`, `DamageFrequencyFactor`, `DamageActivationEnergy` | `materials.<name>.properties` of every material in the physics, unless the material card has the key (`blood_perfusion_rate` or `BloodPerfusionRate`) |
| its *Sources* `SpecificAbsorptionRate` (W/kg) | `sources: [{type: specific_absorption_rate}]` on its regions; the materials need a density |
| *Omphys physics* `pde` | `physics.<label>: {type: pde, equation: {form, field, unit, source_unit, coefficients}}`; `InitialValue` → `initial.<field>`; a `pde` alone needs no FEM material (one region `domain` takes every solid) |
| its *Coefficients* (`Mass`, `Damping`, `Diffusion`, `ConservativeConvection`, `ConservativeSource`, `Convection`, `Absorption`, `Source`; general form: `Flux`, `Storage`) | `equation.coefficients` of the chosen `Form`; a coefficient of the other form: warning, ignored |
| its `Weak` (`Form: weak`) | `equation.weak` (an expression, or a list of them); weak boundary terms through `ExtraYaml` |
| *Omphys boundary condition* (`Fem::OmphysBoundary`) `Kind: dirichlet` | `{type: dirichlet, <field>: Value}` on its faces |
| the same, `Kind: flux` | `{type: flux, flux: Value, absorption: Absorption}` (−n·Γ = g − q u, g inward) |
| its `Physics` (a link) | the `pde` it belongs to; empty: the only one (several: error) |

Results: `SolverOmphys_main_bioheat` (temperature), `SolverOmphys_main_bioheat_thermal_damage`
(Ω, with `ThermalDamage: arrhenius`), `SolverOmphys_main_<label>` (a PDE's field);
`SolverOmphys_Output` lists the *Region quantities*, the **lesion volume** (Ω ≥ 1) per
material and in total at the last instant.

In a transient analysis the solid and the electric currents are
quasi-static: solved at each instant with the temperature of that instant.
A face should belong to one constraint only (Check warns): put the electric
potential and the temperature, or a support and a temperature, on different
faces.

Problems that make the model impossible (no mesh, no material, a solid with
two materials or none, a transient analysis without initial temperature,
density or specific heat, a material without the properties of its physics,
a force on an edge, electric currents without a potential...) are **errors**:
Check fails and lists them. Check also names the physics and couplings it
found (`Omphys physics: heat (heat_transfer), solid (solid_mechanics);
couplings: thermal_expansion`).

**Physical group names.** Each region and boundary is a Gmsh physical group
named after the FEM object's internal `Name` (`MaterialSolid`,
`ConstraintHeatflux001`), made a valid Omphys name by
`omphys_freecad.naming.group_name`. The model file and the mesh writer both
use that function.

**Sign of the heat flux (verified, 09/12/2026).** FreeCAD hands the same
`DistributedHeatFlux` (`DFlux` in FreeCAD 1.x) to CalculiX (`*DFLUX`) and Elmer
(`Heat Flux`), where a positive value is heat entering the body; Omphys's
`heat_flux` is inward positive too, so the value is copied unchanged. The
analytic case `test_heat_flux_into_the_body_is_positive` (5000 W/m² into the end
of a bar held at 300 K at the other end gives 310 K, not 290 K) and the smoke
test in FreeCAD 1.1.4 (a real `ConstraintHeatflux`, 400 → 410 K) confirm it.
The manifest's `heat_flow`, on the other hand, is **outward** positive; the
Results panel and `SolverOmphys_Output` say so in a line under the flows.

## How a run goes

| Task | What it does |
| --- | --- |
| Check | translates the analysis; warnings and errors in the task panel |
| Prepare | writes `model.yaml`; exports the mesh object's shape as `shape.brep` (at its global placement) and writes `mesh.geo` (one physical group per region and boundary, FreeCAD's `SolidN`/`FaceN` numbers, the settings of the Gmsh mesh object: sizes, 2D/3D algorithms, optimisers); runs the engine's `gmsh mesh.geo -parse_and_exit` → `mesh.msh` (format 4.1, first order); runs `omphys validate model.yaml` |
| Solve | runs `omphys run model.yaml -o results --progress jsonl` (an old `manifest.json` is removed first); the events become lines in the task panel and a bar in FreeCAD's status bar (`progress.py`). An engine that refuses `--progress` is run again without it |
| Results | copies each `results/<stem>.pvd` with its `.pvtu`/`.vtu` files to `results/freecad/`, coordinates × 1000 (Omphys writes m, FreeCAD draws mm), and loads it into a `Fem::FemPostPipeline` named `<solver>_<stem>` (a transient one at its last instant, with the colour scale of that instant; field shown: its own, `temperature`, `displacement`, `von_mises_stress`, `electric_potential`, `current_density`); writes the manifest summary (field ranges, heat flows, reactions, currents and their signs, natural frequencies, probes, warnings) into the text document `<solver>_Output`. A new run reuses both, unless FEM's *Keep results on rerun* is set |

Every external program goes through `process.run_process`: its output streams
to the task panel line by line (`PYTHONUNBUFFERED=1`), *Abort* terminates it
(then kills it after 5 s), and the `Timeout` preference (seconds, 0 = none)
bounds it. Ending `wsl.exe` ends the Linux processes it started, `mpirun` and its
ranks included (measured; `runner/tests/test_integration.py` with `OMPHYS_TEST_WSL`);
with Docker, each run gets a unique `--name` and *Abort* or the timeout runs
`docker stop` (then `docker rm -f` if the container is still there).
FreeCAD's `PYTHONHOME`/`PYTHONPATH` are not passed to the engine.

## Preferences

FreeCAD parameters under `BaseApp/Preferences/Mod/Omphys` (Tools → Edit
parameters), all strings; empty keeps the default: `Mode` (`native`, `wsl`,
`docker`), `Executable` (`omphys`), `Gmsh` (`gmsh`, in the same environment),
`WslDistribution`, `Micromamba`, `MicromambaRoot`, `Environment`,
`DockerImage`, `DockerUser` (empty: the current user's `uid:gid` on Linux and
macOS, nothing on Windows; `none`: the image's user; else passed to
`docker run --user`), `Timeout` (s, `0` = none).

## Layout

```text
integrations/freecad_workbench/
├── LICENSE               # BSD-3-Clause
├── InitGui.py            # registers the "Solver Omphys" command (FEM Solve toolbar/menu)
├── pyproject.toml        # workspace member for the repository's tools only; never published
├── omphys_freecad/
│   ├── translator.py     # FEM objects -> model dict, physical groups, warnings, errors
│   ├── objects.py        # Omphys physics and boundary condition objects (ADR 0039)
│   ├── catalog.py        # reads physics_catalog.json (generated by scripts/freecad_catalog.py)
│   ├── extra_yaml.py     # the solver's ExtraYaml: parse and merge
│   ├── object_commands.py  # GUI commands that add the Omphys objects
│   ├── naming.py         # region/boundary/physical group names
│   ├── values.py         # FreeCAD quantities -> numbers and text with units
│   ├── yamlio.py         # YAML writer with the standard library only
│   ├── runner.py         # FreeCAD preferences + engine file -> RunnerConfig
│   ├── _runner/          # copy of omphys-runner (scripts/vendor_runner.py; do not edit):
│   │                     #   engine commands (native, WSL2, Docker), engine file, process
│   │                     #   (stream, abort, timeout, exit code), progress events and their sum
│   ├── progress.py       # the solve's progress: lines in the log, a bar in the status bar
│   ├── meshing.py        # shape.brep + mesh.geo with the physical groups
│   ├── results.py        # .pvd/.vtu (to mm) and manifest.json, without FreeCAD
│   ├── solver.py         # Fem::SolverOmphys (Proxy, ViewProxy, create)
│   ├── tasks.py          # Check, Prepare, Solve, Results (femsolver.run)
│   ├── gui_thread.py     # post work to FreeCAD's GUI thread (Results' objects)
│   ├── commands.py       # GUI command and FEM workbench manipulator
│   └── icons/            # copy of the Omphys icon (scripts/make_icons.py)
└── tests/                # fake FEM objects; run with the repository's pytest
    ├── test_translator_physics.py  # solid, electric, couplings, the solver's choices
    ├── test_analytic_cases.py  # integration: one closed form per constraint, real runs
    ├── test_omphys_objects.py  # bioheat, pde, ExtraYaml, the engine's modules (ADR 0039)
    ├── freecad_smoke.py        # FreeCADCmd: heat, solid, hyperelastic, incompressible, mixed_elastic,
    │                           #   saint_venant_kirchhoff, ramp, joule, thermal_stress, current, bioheat, pde
    └── freecad_gui_smoke.py    # FreeCAD's GUI: Run solver and the task panel (heat by default)
```

## Development

The add-on is a member of the uv workspace only so that Ruff, mypy,
import-linter and pytest cover it; it runs on FreeCAD's Python and has no
dependencies. From the repository root:

```bash
uv run pytest integrations/freecad_workbench/tests
uv run lint-imports      # includes "The FreeCAD add-on ... never imports Omphys"
```

The *Omphys physics* properties and the solver's `MaterialModel`, `Formulation` and
`StressField` (choices, defaults, tooltips) come from `omphys_freecad/physics_catalog.json`;
after a module changes what it declares, regenerate it (a test fails until then):

```bash
uv run python scripts/freecad_catalog.py
```

The analytic cases run Omphys for real (marked `integration`): natively when
`omphys` and `gmsh` are on the `PATH` (the FEM CI job), or from Windows through
WSL2:

```powershell
$env:OMPHYS_TEST_WSL = "Ubuntu-26.04"
uv run pytest -m integration integrations/freecad_workbench/tests/test_analytic_cases.py
```

The smoke test runs the add-on inside a real FreeCAD without its GUI (FEM's
solver machine, as the task panel does) and checks the pipeline it loads:

```powershell
& "C:\Program Files\FreeCAD 26.3\bin\freecadcmd.exe" integrations\freecad_workbench\tests\freecad_smoke.py
```

With the engine in Docker (Linux, image already pulled):

```bash
export OMPHYS_SMOKE_MODE=docker OMPHYS_SMOKE_DOCKER_IMAGE=ghcr.io/janioanselmo/omphys:latest
freecadcmd integrations/freecad_workbench/tests/freecad_smoke.py heat solid bioheat
OMPHYS_TEST_DOCKER=ghcr.io/janioanselmo/omphys:latest uv run pytest -m integration runner/tests/test_docker.py
```

The GUI smoke test opens FreeCAD **with its GUI** and runs the heat case the two
ways a user does: FEM's *Run solver* (`machine.start()` then `machine.join()`
on the GUI thread) and the solver task panel (*Write*, then *Run*). It writes
`PASS` or `FAIL` and the details to `omphys_gui_smoke.txt` in the temporary
folder (or `OMPHYS_GUI_SMOKE_RESULT`) and closes FreeCAD. A frozen FreeCAD can
stop its own watchdog, so run it under `timeout`; a missing file is a failure.
From Git Bash (a separate `FREECAD_USER_HOME` keeps your FreeCAD settings
untouched):

```bash
export FREECAD_USER_HOME="$TEMP/fc_gui_smoke" OMPHYS_SMOKE_MODE=wsl OMPHYS_SMOKE_WSL=Ubuntu-26.04
mkdir -p "$FREECAD_USER_HOME"
timeout 300 "/c/Program Files/FreeCAD 1.1/bin/freecad.exe" \
    integrations/freecad_workbench/tests/freecad_gui_smoke.py
cat "$TEMP/omphys_gui_smoke.txt"        # PASS (or FAIL), then a timed log
```

On Linux without a display: `timeout 300 xvfb-run -a freecad
integrations/freecad_workbench/tests/freecad_gui_smoke.py` (the `FreeCAD` CI
job does this). `OMPHYS_GUI_SMOKE_PATHS=runsolver` (or `taskpanel`) runs one path;
`OMPHYS_GUI_SMOKE_CASES=heat,thermal_stress,current` runs those cases of
`freecad_smoke.py` on each path (heat only by default; raise
`OMPHYS_GUI_SMOKE_TIMEOUT`, 240 s, for several: the six runs took about 2.5 min
in FreeCAD 1.1.4 on Windows, 10/12/2026).

The Addon Manager metadata is `package.xml` at the **repository root**, whose
`<subdirectory>` points to this folder (the Addon Manager reads only the root of
a repository). It names the branch `stable`, which holds the last final version.

To try it in FreeCAD before it is in the Addon Manager, link or copy this
folder into FreeCAD's `Mod` folder (`Mod/OmphysFem`) and restart FreeCAD.
