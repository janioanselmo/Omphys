# ADR 0021: FreeCAD integration: a solver in the FEM workbench first, an own workbench later

- **Status:** Accepted (Jânio, 2026-12-08), with the answers to the questions below
- **Date:** 2026-12-08

## Context

ADR 0009 (accepted) plans FreeCAD in steps: STEP with names (phase 1, done),
reading `.FCStd` (phase 2, RF-32), Spreadsheet parameters for sweeps (phase 3,
RF-33) and, in phase 4, **an Omphys workbench** that selects faces, assigns
materials and conditions, exports the YAML and runs it (RF-34,
`integrations/freecad_workbench/README.md`). The critique of 2026-12-08 left an
open question in `CLAUDE.md`: *should Omphys rather be a solver inside the
FreeCAD FEM workbench than a workbench of its own?* This ADR studies that
question. It decides nothing yet; it proposes.

The question matters now because the heat module is complete enough
(stationary, transient, radiation, k(T), expressions and tables, P1–P3, CAD,
`.msh` with physical groups, consistent boundary heat flow) to be useful to a
FreeCAD user, and because the FEM workbench has changed a lot in the last two
releases.

### FreeCAD today

- **Current release: FreeCAD 26.3** (3 December 2026), the first on the new
  calendar scheme with three releases a year; 26.3 follows 1.1, and the next
  is 27.1 ([release 26.3](https://github.com/FreeCAD/FreeCAD/releases/tag/26.3)).
  Earlier: 1.0.0 (19 Nov 2024), 1.1.0 (25 Mar 2026), 1.1.4 (28 Sep 2026)
  ([releases](https://github.com/FreeCAD/FreeCAD/releases)). FEM in 26.3:
  automatic hexahedral meshing through Gmsh, and the refactored CalculiX solver
  becomes the default. Addons can use the toponaming API introduced in 1.0.
- **FEM in 1.0** ([FEM improvements for 1.0](https://www.freecad.org/news/major-fem-workbench-improvements-for-freecad-1-0/)):
  Netgen reworked (runs on Linux), radiation heat flux in thermomechanical
  analyses, volumetric heat source with CalculiX, heat flux in the outputs,
  2D and axisymmetric CalculiX analyses, suppressible analysis features.
- **FEM in 1.1** ([What's new in FEM for 1.1](https://www.freecad.org/news/what-is-new-in-fem-for-freecad-1-1/)):
  Elmer solver object and task panel reworked like CalculiX's; Elmer
  `EquationStaticCurrent` (DC current flow; with the heat equation it models
  **Joule heating**, with an analytically verified example); electric charge
  density load; current density with *Custom*/*Normal* modes; electrostatics
  in CalculiX; cavity radiation and thermal contact in CalculiX; initial
  temperature by region; amplitudes (time tables) for most loads; results as
  **one VTK pipeline with several frames**; calculator and glyph filters; data
  extraction (line plot, histogram, table); `Fem.frdToVTK`; Netgen local
  refinement and second order.
- **Python.** The 1.0 and 1.1 Windows builds are tagged `py311` (Python 3.11,
  conda-based bundle) ([SourceForge 1.1.0](https://sourceforge.net/projects/free-cad/files/1.1.0));
  the 26.3 asset names no longer carry the tag, so its Python version is
  *to be measured*. Omphys requires Python ≥ 3.12 (ADR 0016).

### How a solver plugs into the FEM workbench (source: tag 26.3)

All FEM files are `SPDX-License-Identifier: LGPL-2.1-or-later`.

1. **The analysis container** (`Fem::FemAnalysis`) groups a mesh, materials,
   constraints, one or more solver objects and the result objects.
2. **Two solver frameworks coexist:**
   - The **"machine" framework**
     ([`femsolver/solverbase.py`](https://github.com/FreeCAD/FreeCAD/blob/26.3/src/Mod/Fem/femsolver/solverbase.py),
     [`femsolver/run.py`](https://github.com/FreeCAD/FreeCAD/blob/26.3/src/Mod/Fem/femsolver/run.py)):
     a solver is a `Fem::FemSolverObjectPython` whose `Proxy` subclasses
     `solverbase.Proxy` and implements `createMachine(obj, directory,
     testmode)`, returning a `run.Machine` with four tasks, **Check →
     Prepare → Solve → Results**, run in a thread with status lines streamed
     to the task panel. Working directory: temporary, beside the `.FCStd`, or
     custom. Mystran still uses it: its `Solve` task runs the binary with
     `subprocess.Popen` and its `Results` task imports the output
     ([`femsolver/mystran/tasks.py`](https://github.com/FreeCAD/FreeCAD/blob/26.3/src/Mod/Fem/femsolver/mystran/tasks.py)).
     `run.run_fem_solver` sends **every solver type it does not know** to
     this path (`getMachine` → `Proxy.createMachine`), so an add-on can
     define a solver without changing FreeCAD.
   - The **"tools" framework** (new, 2026,
     [`femtools/objecttools.py`](https://github.com/FreeCAD/FreeCAD/blob/26.3/src/Mod/Fem/femtools/objecttools.py)):
     an abstract `ObjectTools` with `prepare()`, `compute()` and
     `update_properties()`, running the external program in a Qt `QProcess`
     (non-blocking, `finished` signal). Elmer, CalculiX and Z88 use it
     (`ElmerTools`, `CalculiXTools`, `Z88Tools`); `run.py` dispatches to them
     **by hard-coded type** (`Fem::SolverElmer`, `Fem::SolverCalculiX`,
     `Fem::SolverZ88`), so an add-on cannot join this path without an upstream
     change. The legacy `Fem::SolverCcxTools` keeps its own path.
3. **Elmer is the closest model** for Omphys
   ([`femsolver/elmer/elmertools.py`](https://github.com/FreeCAD/FreeCAD/blob/26.3/src/Mod/Fem/femsolver/elmer/elmertools.py),
   [`femobjects/solver_elmer.py`](https://github.com/FreeCAD/FreeCAD/blob/26.3/src/Mod/Fem/femobjects/solver_elmer.py)):
   a multiphysics solver with *equation* objects (heat, elasticity,
   electrostatic, static current, flow…) under the solver object; `prepare()`
   writes the `.sif` input and the mesh (`mesh.unv` → `ElmerGrid`), `compute()`
   launches `ElmerSolver` (or `MPIElmer -n N`) as an external binary found by
   `settings.get_binary`, and `update_properties()` loads the `.vtu`/`.pvtu`
   (`.pvd` when transient) into a `Fem::FemPostPipeline`, plus the scalar
   `.dat` output as a text document.
4. **"The experimental FEniCS one" is not a solver.** FreeCAD has no FEniCS
   solver object. What exists is mesh exchange
   ([`feminout/writeFenicsXDMF.py`, `readFenicsXDMF.py`, `importFenicsMesh.py`](https://github.com/FreeCAD/FreeCAD/tree/26.3/src/Mod/Fem/feminout))
   and helpers for **legacy DOLFIN** (`fenics.DirichletBC`, XDMF cell and
   facet functions) in
   [`femsolver/fenics/fenics_tools.py`](https://github.com/FreeCAD/FreeCAD/blob/26.3/src/Mod/Fem/femsolver/fenics/fenics_tools.py)
   (2017). Nothing targets dolfinx. The FEniCS integration tracked since 2017
   stopped at mesh import/export ([tracker 3038](https://tracker.freecad.org/view.php?id=3038)).
   The slot "a modern FEniCSx solver in FreeCAD" is therefore free.
5. **Objects a solver consumes:**
   - **Materials:** `material_common.py` (`Fem::MaterialCommon`): a material
     card (`Material` map: `ThermalConductivity`, `Density`, `SpecificHeat`,
     `ElectricalConductivity`…, values as strings with units) and `References`
     (the solids or faces it applies to).
   - **Mesh:** `Fem::FemMeshGmsh` and `Fem::FemMeshNetgen` with mesh regions,
     boundary layers and **mesh groups** (`femobjects/mesh_group.py`). The Gmsh tool
     ([`femmesh/gmshtools.py`](https://github.com/FreeCAD/FreeCAD/blob/26.3/src/Mod/Fem/femmesh/gmshtools.py))
     writes the shape as BREP and a `.geo` with physical groups (one per face
     and solid, plus mesh groups), and lets Gmsh save `.unv` or `.vtk`; there
     is no user option for `.msh`.
   - **Thermal constraints:** `ConstraintTemperature` (temperature or
     concentrated heat flux), `ConstraintHeatflux` (type `Flux`, `Convection`
     or `Radiation`, with `DistributedHeatFlux`, `FilmCoef`, `AmbientTemp`,
     `Emissivity`, and cavity radiation)
     ([`FemConstraintHeatflux.cpp`](https://github.com/FreeCAD/FreeCAD/blob/26.3/src/Mod/Fem/App/FemConstraintHeatflux.cpp)),
     `ConstraintInitialTemperature`, `ConstraintBodyHeatSource` (mode
     *Dissipation Rate* in W/kg or *Total Power* in W)
     ([`constraint_bodyheatsource.py`](https://github.com/FreeCAD/FreeCAD/blob/26.3/src/Mod/Fem/femobjects/constraint_bodyheatsource.py)).
     Temperature, heat flux and body heat source have optional **amplitudes**
     (`EnableAmplitude`, `AmplitudeValues`, a time table).
   - **Electromagnetic constraints:** `ConstraintCurrentDensity` (*Custom*
     vector or *Normal*, real and imaginary parts),
     `ConstraintElectromagnetic` (potential with Dirichlet or Neumann
     electric flux density, far field, vector potential, magnetic flux
     density; it migrates the old electrostatic potential properties)
     ([`constraint_electromagnetic.py`](https://github.com/FreeCAD/FreeCAD/blob/26.3/src/Mod/Fem/femobjects/constraint_electromagnetic.py)),
     `ConstraintElectricChargeDensity`, `ConstraintMagnetization`,
     `ConstantVacuumPermittivity`.
   - **Mechanical and flow constraints:** fixed, displacement, force,
     pressure, self weight, centrifugal, contact, tie, rigid body, spring,
     flow velocity, initial pressure… (no Omphys physics yet).
6. **Results come back as VTK.** `Fem::FemPostPipeline` reads `vtk`, `vtp`,
   `vts`, `vtr`, `vti`, `vtu`, `pvtu`, `vtm` and **`pvd`** (time series:
   one frame per `DataSet`, with its time value); **not XDMF**
   ([`FemPostPipeline.cpp`](https://github.com/FreeCAD/FreeCAD/blob/26.3/src/Mod/Fem/App/FemPostPipeline.cpp)).
   Filters (clip, cut, warp, calculator, glyph, data along line) and the 1.1
   data-extraction plots then work on Omphys results for free.

### A precedent for the own-workbench route

**CfdOF** ([repository](https://github.com/jaheyns/CfdOF)), LGPL-3.0, is a
separate workbench for OpenFOAM: own physics, materials, boundary and solver
objects; OpenFOAM is not bundled; on Windows it uses the BlueCFD or MinGW
ports **or WSL**, or a Docker/Podman container; a dependency checker installs
the external pieces; results go to ParaView. It shows that a solver with
non-Python dependencies can live as a FreeCAD add-on, and that WSL is an
accepted way to reach a Linux solver from Windows.

### Forces

- The core knows no physics, and modules are discovered by entry points
  (ADR 0008, 0012): a GUI should not hard-code the heat physics.
- The YAML file is the contract (ADR 0004); `omphys validate` works without
  the FEM engine; the run writes a manifest.
- dolfinx comes only from conda-forge (or Docker), Linux and macOS; on Windows
  the engine runs in WSL2 (`scripts/setup-wsl.sh`). FreeCAD bundles its own
  Python (3.11 in 1.x), older than Omphys's minimum.
- One developer. FreeCAD now ships three releases a year.

## Options

### A. Omphys as a solver inside the FEM workbench

An add-on (Addon Manager) adds a `Fem::SolverOmphys` object
(`Fem::FemSolverObjectPython`, `Proxy` from `solverbase.Proxy`) to the FEM
toolbar, with the machine framework:

- **Check:** the usual FEM checks, then `omphys validate model.yaml` in the
  engine environment (fast, no FEM engine needed; errors come back with line
  and field).
- **Prepare:** walk the analysis; write the mesh and `model.yaml`; no
  `import omphys` inside FreeCAD (Python versions differ). YAML is a superset
  of JSON, so the writer can emit the model with the standard library alone.
- **Solve:** run `omphys run model.yaml -o results` as a subprocess (Linux,
  macOS: the conda environment's `omphys`; Windows: `wsl.exe -d <distro> --
  micromamba run -n omphys omphys run …` with paths translated to `/mnt/…`),
  streaming its output to the task panel, like Elmer and Mystran.
- **Results:** load `results/*.pvd` into a `Fem::FemPostPipeline` (several
  frames for transients) and show the manifest (fluxes such as
  `heat.heat_flow`, Newton iterations, mesh report) as a text document.

What the adapter gains from FreeCAD: geometry, selection of faces and
solids, material cards, constraint objects with their task panels, symbols in
the 3D view, Gmsh/Netgen meshing UI, post-processing and plots, all
maintained by others. Faces are referenced by FreeCAD's own sub-element names
(`Face3`), resolved again at every export, so name preservation (the hard part
of ADR 0009) becomes FreeCAD's problem.

What it costs: Omphys's model must be squeezed into objects designed for
CalculiX and Elmer. Expressions in space, time and field (ADR 0015), tables
with units, `varies_in`, element degree (ADR 0017), several studies with
several steps, probes, and above all **new physics and couplings from modules**
have no place in the FEM objects; they would have to be properties of the
solver object (or equation objects, as Elmer does) that the adapter itself
defines. And FEM changes fast: the framework Elmer used two releases ago is
already "legacy".

### B. Omphys's own workbench (ADR 0009, phase 4)

A workbench with its own objects, generated from the physics catalogue: one
object type per physics, boundary-condition and source *types* read from each
`PhysicsInterface` (`ParameterSpec` with unit and limits), expression fields,
studies and steps, and the same subprocess runner. Results as in A (VTK
pipeline) or in ParaView.

It represents the whole Omphys model faithfully and follows new modules
without GUI code, but everything FEM already gives (constraint task panels,
symbols, selection widgets, mesh UI, result handling) must be rebuilt and
maintained, and FreeCAD users must learn a second set of tools for the same
job. It is the large effort ADR 0009 placed at the end of the roadmap.

### C. Both: a thin FEM solver adapter first, the own workbench later

Start with A, limited to what maps cleanly (heat transfer now, electric
currents and Joule heating when ADR 0018 is implemented). The adapter is a
**translator**: FEM objects → Omphys YAML, Omphys results → FEM pipeline. Keep
the YAML as the only contract, so the user can always "export the model" and
continue by hand. Build B later, only for what the FEM objects cannot express,
reusing A's runner, mesh export and result loader.

## Mapping FEM objects to the Omphys model (heat, today)

| FEM object (26.3) | Omphys YAML | Notes |
| --- | --- | --- |
| `Fem::FemAnalysis` | one model file | `name` from the analysis label |
| Solid shape + `FemMeshGmsh` / `FemMeshNetgen` | `geometry.source.mesh` (`.msh` with physical groups, `unit: mm`) and `mesh` | Omphys reads `.msh` with named groups since PR #14. FreeCAD's Gmsh tool saves `.unv`/`.vtk` only; the adapter would run Gmsh itself (BREP + groups named after the materials and constraints, `.msh` v4) or Omphys would gain a reader for FreeCAD's mesh (a question below). FreeCAD lengths are in mm. |
| `MaterialCommon` (`References` → solids) | `materials.<name>: {regions, properties}` | `ThermalConductivity` → `thermal_conductivity`, `Density` → `density`, `SpecificHeat` → `heat_capacity`; units are passed as text and checked by pint. Omphys library materials (`library:`) have no FEM counterpart. |
| `ConstraintTemperature` (temperature) | `{type: temperature, boundaries, temperature}` | |
| `ConstraintTemperature` (concentrated heat flux, W) | none | point/edge loads are not in Omphys |
| `ConstraintHeatflux`, type `Flux` | `{type: heat_flux, heat_flux}` | sign convention (*to verify* with a test: Omphys is inward positive) |
| `ConstraintHeatflux`, type `Convection` | `{type: convection, heat_transfer_coefficient: FilmCoef, external_temperature: AmbientTemp}` | |
| `ConstraintHeatflux`, type `Radiation` | `{type: radiation, emissivity, ambient_temperature: AmbientTemp}` | cavity (surface-to-surface) radiation: not supported |
| `ConstraintInitialTemperature` | `physics.heat.initial.temperature` | per region (1.1) only as a space expression or not at all |
| `ConstraintBodyHeatSource`, *Dissipation Rate* (W/kg) | `sources: [{type: heat_source, power_density}]` | `power_density = rate × density` (W/m³), computed by the adapter |
| `ConstraintBodyHeatSource`, *Total Power* (W) | same | `power_density = P / volume` of the referenced solids |
| Amplitude tables (`AmplitudeValues`) | `{expression: ...}` or `{table: ...}` (ADR 0015) | value × amplitude(t), linear interpolation |
| Solver object properties (steady/transient, time step, end time, scheme, degree) | `studies` and `physics.heat.discretization` | properties of `Fem::SolverOmphys` itself |
| `ConstraintCurrentDensity`, `ConstraintElectromagnetic` (potential), `ConstraintElectricChargeDensity` | future `electric_currents` physics (ADR 0018) | Joule heating is the shared first target of Elmer (1.1) and Omphys |
| Mechanical, flow, magnetic constraints | none yet | ignored with a warning, as Elmer's writer does |
| Result pipeline | `<stem>.pvd` + `.vtu` | **new output**: dolfinx `VTKFile`, P1; the manifest as text |

## Assessment

| Criterion | A. FEM solver | B. Own workbench | C. Both, A first |
| --- | --- | --- | --- |
| Effort to the first useful GUI | small (translator, runner, loader) | large | small, then grows on demand |
| Fidelity to the Omphys model | partial (FEM vocabulary) | full | partial now, full later |
| New modules and couplings | adapter code per physics | automatic from the catalogue | per physics now, automatic later |
| User reach | high: FEM users find it next to CalculiX and Elmer | lower: new workbench to discover | high |
| Maintenance | follows FEM's internal API (changed in 2026) | follows FreeCAD's public API only | both, but A stays thin |
| Upstreaming | plausible (same pattern as Elmer/Mystran) | unlikely (add-on, like CfdOF) | A could go upstream, B stays add-on |

- **Python and dependencies.** The adapter must run on FreeCAD's Python (3.11
  in 1.x) and must not import `omphys` (≥ 3.12) or dolfinx. A subprocess with
  the YAML in and VTK plus the manifest out is the only sound design, and the
  one FEM already uses for every solver. Paths of the engine (conda
  environment, WSL distribution, or Docker image) go in the add-on's
  preferences, with a "check" button that runs `omphys --version`.
- **Windows.** dolfinx is not on native Windows; the adapter would call WSL2.
  It works (CfdOF offers the same route), but it needs WSL, an Ubuntu
  distribution and `scripts/setup-wsl.sh`; the first-run experience is worse
  than Elmer's bundled binary. Docker is the alternative. This is the same in
  A, B and C.
- **Maintenance.** In A the risky part is FEM's internal API: constraint
  property names (renamed between releases, with migrations on load, as in
  `constraint_electromagnetic.py`), the machine
  framework (now legacy for the big solvers), result handling. With three
  FreeCAD releases a year, the adapter needs a CI job with a headless FreeCAD
  (`FreeCADCmd` from the AppImage) that writes the YAML for a test analysis
  and compares it with a stored file. B depends only on FreeCAD's public
  document API, but has far more code.
- **Licences.** Omphys is BSD-3-Clause, FreeCAD is LGPL-2.1-or-later. The
  solver runs in a separate process, so there is no linking question. An
  add-on importing FreeCAD's Python modules may be BSD-3-Clause (CfdOF is
  LGPL-3.0, other add-ons use other licences). Code upstreamed into FreeCAD
  must be under a licence compatible with LGPL-2+
  ([CONTRIBUTING](https://github.com/FreeCAD/FreeCAD/blob/main/CONTRIBUTING.md));
  BSD-3-Clause is, and new FEM files carry the LGPL-2.1-or-later header.
  FreeCAD's contribution rules also ask PRs not to add dependencies and to
  follow its AI policy (contributors must fully understand their code, and
  all communication is by people): relevant if the adapter is upstreamed.
- **Upstreaming.** An external solver binary is FEM's normal pattern (Elmer,
  CalculiX, Z88, Mystran are all separate programs found by
  `settings.get_binary`), so an "Omphys" solver in FEM would not add a build
  dependency. It would join the hard-coded tools framework and ship with
  every FreeCAD. It needs discussion with the FEM maintainers first, and a
  stable Omphys release on conda-forge.

## Decision

**Option C.** Phase 2–3: a thin add-on that makes Omphys a solver of the FEM
workbench (machine framework, no upstream change needed), mapping heat
transfer as in the table above and, after ADR 0018, electric currents and
Joule heating; YAML in, `.pvd` plus manifest out, run as a subprocess (conda,
WSL2 or Docker). The adapter is a translator only: it never imports `omphys`,
and every run leaves the `model.yaml` next to the results. Phase 4: decide on
the own workbench (ADR 0009, RF-34) from what users actually miss, reusing
the adapter's runner, mesh export and result loader. Propose upstreaming to
the FEM maintainers once the add-on has been used on real cases.

This amends ADR 0009 item 3 and RF-34 (the first GUI comes earlier, through
FEM) and leaves items 1–2 (Gmsh, CAD files, `.FCStd`) unchanged.

## Alternatives considered

- **A only.** Fastest and widest reach, but caps Omphys at FEM's vocabulary
  forever; expressions, multi-step studies and new modules would have
  nowhere to go.
- **B only (current plan).** Faithful, but the largest effort, at the end of
  the roadmap, and it duplicates what FEM already gives FreeCAD users.
- **No FreeCAD GUI; ParaView and YAML only.** Keeps the project small, but
  ADR 0009 chose FreeCAD as the first GUI for good reasons (free, scriptable,
  known in academia).
- **Join the tools framework now (upstream PR first).** Better integration
  (QProcess, refactored task panel), but blocks on FreeCAD's review and
  release cycle before anyone can use it.

## Consequences

- Omphys gains a **VTK/PVD output** (dolfinx `VTKFile`, P1, time series), next
  to XDMF and VTX, because the FEM pipeline cannot read XDMF. *Implemented
  (2026-12-08):* the model chooses it with `output: {formats: [xdmf, vtk]}`
  (default `[xdmf]`); each field gets `<stem>.pvd`, which lists per instant a
  `<stem>NNNNNN.pvtu` (written in serial too) with one `<stem>_p<rank>_NNNNNN.vtu`
  piece per MPI process, the field named as in XDMF and the times in s; every
  file goes to `files` in `manifest.json`. The FEM add-on loads the `.pvd`.
- A new package, `integrations/freecad_fem/` (or the existing
  `integrations/freecad_workbench/` renamed), outside the uv workspace (it
  runs on FreeCAD's Python), with its own tests against a headless FreeCAD
  in CI and a documented FreeCAD version range.
- Mesh: either the adapter runs Gmsh itself to write `.msh` with physical
  groups, or Omphys learns another mesh format; the `.msh` path already
  exists and is verified.
- Mapping gaps must be reported, not hidden: unsupported constraints become
  warnings in the Check step, and the manifest records the FreeCAD version
  and the adapter version.
- The engine still needs conda, WSL2 or Docker; the add-on's preferences
  and a how-to must cover all three.
- The heat flux sign and unit conventions of each FEM constraint need a
  verification test (one analytic case per constraint, run through FreeCAD).

## Answers to the questions left open

Jânio (2026-12-08) accepted the recommendations given with the questions:

1. Option C, with the amendment to ADR 0009: FEM solver first, own workbench later and only if needed.
2. When: phase 2, heat only, after the internal faces (ADR 0020); Joule heating when ADR 0018 lands.
3. FreeCAD 26.3 and later only.
4. Mesh: the add-on runs Gmsh itself and writes `.msh` with physical groups, with the
   parameters of the user's Gmsh mesh object; reading FreeCAD's `.unv`/`.vtk` later, if needed.
5. Windows: WSL2 by default, Docker documented as the alternative.
6. Licence of the add-on: BSD-3-Clause.
7. Upstreaming: not now; decide after use on real cases.
8. Distribution: Addon Manager only, for now.
9. The `.FCStd` reader of ADR 0009 item 3 drops to low priority: FreeCAD users reach Omphys
   through the solver; reading `.FCStd` from `omphys run` waits for a user who asks for it.

The questions as they were proposed:

1. Accept option C, and with it the amendment to ADR 0009 (FEM solver first,
   own workbench later and only if needed)?
2. When: right after the reference-solution benchmark (end of phase 1), in phase 2 next to
   the `.FCStd` reader, or after the electrothermal coupling (ADR 0018), so
   that the first FreeCAD demo is Joule heating, where Elmer is the
   comparison?
3. Which FreeCAD versions to support: only 26.3 and later (three releases a
   year), or also 1.1?
4. Mesh: should the adapter run Gmsh itself and write `.msh` with physical
   groups (uses what Omphys already reads, but ignores the user's FEM mesh
   object), or should Omphys read FreeCAD's mesh (e.g. the `.vtk`/`.unv` its
   Gmsh and Netgen tools produce, with groups), so the mesh the user sees is
   the mesh that is solved?
5. Windows: is WSL2 acceptable as the default engine for FreeCAD users on
   Windows, or should Docker (or a remote/HPC runner) be offered first?
6. Licence of the add-on: BSD-3-Clause like Omphys, or LGPL-2.1-or-later from
   the start to ease upstreaming?
7. Upstreaming: is the goal to propose Omphys to the FreeCAD FEM maintainers
   (forum discussion first), knowing their AI policy requires the contributor
   to answer for every line?
8. Distribution: FreeCAD Addon Manager only, or also a conda package
   (`omphys-freecad`) for users who run FreeCAD from conda-forge in the same
   environment as dolfinx (Linux and macOS), where the adapter could call the
   engine without WSL?

## Implementation notes

**Author's answers (Jânio, 2026-12-08): "Aceito as sugestões das perguntas do
#57 e do #58".** (1) The Addon Manager reads `package.xml` at the repository
root, whose `<subdirectory>` is `integrations/freecad_workbench` (no mirror
repository). (2) The maintainer address stays the GitHub noreply one. (3) A face
in two boundary constraints is only warned about. (4) A heat source on part of a
material stays an error (groups per solid if the case appears). (5) The add-on
is a uv workspace member (below), which replaces "outside the uv workspace"
above. From the VTK PR (#58): (6) the lossless `.bp` folder of high-order
fields is written only with XDMF, so `formats: vtk` alone writes VTK alone;
(7) loading the `.pvd` in a real FreeCAD is to be tested with the add-on.

**First PR (2026-12-08): translator, solver skeleton, runner.** Choices made
there, open to the author's review:

- **Package.** The existing `integrations/freecad_workbench/` keeps its name
  and holds the add-on (`package.xml`, BSD-3-Clause `LICENSE`, `InitGui.py`,
  package `omphys_freecad`). It **is** a uv workspace member, against the
  "outside the uv workspace" line above, but only so that Ruff, mypy,
  import-linter and pytest cover it: it has no dependencies, requires Python
  3.11 (FreeCAD 1.x), is linted with `target-version = "py311"`, is marked
  `Private :: Do Not Upload` and is not built by `release.yml`. Users still
  install it with the Addon Manager and it runs on FreeCAD's Python.
- **Import rule.** import-linter contract "The FreeCAD add-on is a translator:
  it never imports Omphys" (`omphys`, `omphys_heat`, `yaml`, `pydantic`,
  `pint`, `typer`), and the reverse one. The add-on writes YAML with the
  standard library. Its *tests* do import Omphys: the translator's output is
  checked by `omphys.interfaces.api.validate`.
- **Mesh groups.** One Gmsh physical group per material (dimension 3, a
  region) and per supported boundary constraint (dimension 2, a boundary),
  named after the FEM object's internal `Name` made a valid Omphys name
  (`omphys_freecad.naming.group_name`); `geometry.source` maps each region and
  boundary to its group explicitly, `unit: mm`. A material without
  `References` takes the remaining solids. The Gmsh export itself is the next
  PR.
- **Units.** Card values (`"237 W/m/K"`) are passed as text; FreeCAD
  quantities are read with `getValueAs` in the unit FreeCAD documents (K,
  W/m^2, W/(m^2*K), W/kg, W, s). *Dissipation Rate* × density is computed for
  the usual density units and kept as a compound unit for pint otherwise
  (`W/kg*(lb/ft^3)`); *Total Power* is divided by the solids' volume in mm³.
- **Heat flux sign.** Copied unchanged (FreeCAD, CalculiX, Elmer and Omphys
  all count heat entering the body as positive); still to verify with an
  analytic case run through FreeCAD.
- **Machine tasks.** Check translates and reports warnings and errors.
  Prepare writes `model.yaml`, then (once the mesh exists) runs
  `omphys validate`; validation moved there from Check because the file
  does not exist before Prepare. Solve runs `omphys run model.yaml -o
  results`. Results only points at the results folder until Omphys writes
  `.pvd`. The runner settings are FreeCAD parameters
  (`BaseApp/Preferences/Mod/Omphys`); a preferences page comes later.
- **Versions.** The FreeCAD and add-on versions are written in the model
  `description` until the manifest records them.

**Second PR (2026-12-09): run, mesh, results, analytic cases.** Choices made
there, open to the author's review:

- **Running the engine.** `omphys_freecad.process.run_process` starts every
  external program (Gmsh, `omphys validate`, `omphys run`): output streamed line
  by line to the task panel (`PYTHONUNBUFFERED=1`), *Abort* through the task's
  `signalAbort` (terminate, then kill after 5 s), a `Timeout` preference
  (seconds, 0 = none), the exit code reported. FreeCAD's `PYTHONHOME` and
  `PYTHONPATH` are not passed on. Measured: ending `wsl.exe` ends the Linux
  processes it started; with Docker, *Abort* ends the client, not necessarily
  the container (not handled yet).
- **Mesh (answer 4).** Prepare exports the mesh object's shape as BREP (at its
  global placement, as FEM's `gmshtools` does) and writes `mesh.geo`: FreeCAD's
  `SolidN`/`FaceN` numbers as Gmsh entity tags (the convention `gmshtools`
  relies on), one physical group per region and boundary, and the Gmsh mesh
  object's sizes, 2D/3D algorithms and optimisers; first order only (the
  solver's `ElementDegree` raises the degree). Mesh regions, boundary layers
  and recombination are warned about and not carried over. **Gmsh runs in the
  engine's environment** (WSL2, Docker or native; preference `Gmsh`), not
  FreeCAD's: one installation to keep, and the Gmsh that writes the mesh is the
  one Omphys reads it with.
- **Results.** The translator always asks for `output: {formats: [xdmf, vtk]}`.
  Omphys writes metres and FreeCAD draws millimetres, and a pipeline has no
  scale (its `Placement` only moves), so Results copies each `<stem>.pvd` with
  its `.pvtu`/`.vtu` files to `results/freecad/` with the coordinates × 1000
  (dolfinx writes ASCII VTK; field values untouched) and loads that copy into a
  `Fem::FemPostPipeline` `<solver>_<stem>`; the manifest summary (field ranges,
  boundary and interface heat flows, probes, warnings) goes into an
  `App::TextDocument` `<solver>_Output`. A new run reuses both unless FEM's
  *Keep results on rerun* is set, as Elmer does. The Results task runs in the
  machine's thread, as Mystran's does; whether the GUI accepts that is part of
  the author's test.
- **FreeCAD 1.x names.** Measured in FreeCAD 1.1.4: the heat flux type is
  `DFlux` (property `DFlux`), where 26.3 has `Flux` (`DistributedHeatFlux`); the
  translator accepts both, which costs one line and lets the add-on be tried in
  1.1. The supported range stays 26.3 and later (answer 3).
- **Analytic cases (Consequences).** `tests/test_analytic_cases.py` (marked
  `integration`) runs the add-on's own tasks on a 100 × 20 × 20 mm bar built
  from fake FEM objects and compares the temperature read back from
  `results/freecad/` with the closed form at every node: imposed temperatures,
  heat flux (sign: 5000 W/m² in gives 310 K, not 290 K), convection, radiation,
  body heat source (*Total Power* and *Dissipation Rate*, P2), and a transient
  that reaches the steady state (every frame comes back). Largest nodal errors
  (2026-12-09, through WSL2 and natively): 6e-13 to 5e-12 K for the linear and
  quadratic cases, 6e-8 K for radiation (Newton tolerance), 3e-9 K for the
  transient; heat flows within 1e-6. Run natively where `omphys` and `gmsh` are
  on the `PATH` (the FEM CI job) or from Windows with
  `OMPHYS_TEST_WSL=<distribution>`; skipped under `mpirun`.
- **A real FreeCAD.** `tests/freecad_smoke.py`, run with `FreeCADCmd`, builds a
  Part box, a FEM analysis with real FEM objects (`ObjectsFem`), a Gmsh mesh
  object and the Omphys solver, runs FEM's solver machine (Check → Results) and
  checks the pipeline. On 2026-12-09 it passed (400 to 410 K, bounds 0 to
  100 mm, `SMOKE OK`) in **FreeCAD 1.1.4 on Windows with the engine in WSL2**
  and in **FreeCAD 26.3.0 from conda-forge on Linux (WSL2), headless, with the
  engine native** (`freecadcmd`, Python 3.14). FreeCAD 26.3 with its GUI
  remains the author's test.
- **Headless FreeCAD in CI (proposed here, added in the next PR).** conda-forge has
  `freecad=26.3` for linux-64. Measured on 2026-12-09: creating the environment
  took 454 s and 4.4 GB; the smoke test then took 21 s with the engine from the
  `omphys` environment on the `PATH` (`OMPHYS_SMOKE_MODE=native`). That works,
  but it is too heavy for every PR. Proposal: a separate workflow run weekly
  and on changes under `integrations/freecad_workbench/`, with a cached
  `freecad=26.3` environment next to the locked `omphys` one, running
  `freecadcmd integrations/freecad_workbench/tests/freecad_smoke.py`. It is not
  required for merging. Left for the author's decision.

**Follow-up PR (2026-12-09): the author's answers to the second PR.** Jânio
(2026-12-09) accepted the three suggestions:

- **CI with a headless FreeCAD.** Workflow `FreeCAD` (`.github/workflows/freecad.yml`):
  the locked `omphys` environment plus a cached conda-forge `freecad=26.3`
  environment, running `tests/freecad_smoke.py` with `FreeCADCmd` (engine
  native). Weekly, on manual dispatch and on PRs that touch the add-on; not a
  required check.
- **Sign of `heat_flow`.** The Results panel and the `<solver>_Output` document
  add a line under the boundary quantities: `heat_flow` is positive when heat
  leaves the body, the opposite of FreeCAD's heat flux constraint.
- **Docker.** Each `docker run` gets a unique `--name omphys-<12 hex>`; *Abort*
  or the timeout runs `docker stop`, then `docker rm -f` if `docker inspect`
  still finds the container, before the client is ended.

**The branch of the add-on (2027-01-01).** Decision (Jânio, 2027-01-01): the add-on follows a branch
that moves only with a published final version, and no longer `main`: during the candidates of 2.0, `main` would give the add-on of a
candidate to who has the engine of 1.x.

- The branch is `stable`, and `package.xml` names it; `release.py check` refuses another. It started at v1.6.3.
- The author moves it by hand, as the last step of [a release](../how-to/make-a-release.md#releasing), to the commit
  of the tag. It is a fast-forward, so it never goes back. A job of the workflow was left out: the
  publication itself is a command of the author (ADR 0074), and a job would need a token that writes to
  the repository.
- The `package.xml` of v1.6.3, where the branch starts, still names `main`; the next final version corrects it.
- FreeCAD's index (`Data/Index.json` in `FreeCAD/Addons`) has a branch for each add-on, `git_ref`. Omphys is not
  there yet (2027-01-01); it is to be listed with `stable`.

Editorial note (2026-12-12): product names of commercial reference codes were removed; the decision is unchanged.
