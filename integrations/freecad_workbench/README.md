# Omphys FEM solver for FreeCAD (add-on, in development)

A FreeCAD add-on that makes Omphys a **solver of the FEM workbench**, next to
CalculiX, Elmer, Mystran and Z88 (ADR 0021, option C; amends ADR 0009 item 3
and RF-34). The user builds the analysis with FEM's own objects (materials,
thermal constraints, a Gmsh mesh object), adds an *Omphys* solver and runs it
from the usual solver task panel: **Check → Prepare → Solve → Results**.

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
| Translator FEM → `model.yaml` (heat; ADR 0021 table) | done, unit tests with fake FEM objects; output checked by `omphys validate` |
| Solver object `Fem::SolverOmphys` and the four machine tasks | done, tested without FreeCAD; not yet run inside FreeCAD |
| Command builder (native, WSL2, Docker) | done, tested |
| Gmsh mesh export (`mesh.msh`, one physical group per material and constraint) | **next PR**; Prepare stops and lists the groups it needs |
| Results in FreeCAD (`.pvd` into a `Fem::FemPostPipeline`, manifest as text) | waits for Omphys's VTK/PVD output (core) |
| Preferences page (runner mode, WSL distribution, Docker image) | later; read from FreeCAD parameters today |
| CI job with a headless FreeCAD (`FreeCADCmd`) | later |

## Mapping (heat transfer)

| FEM object | Omphys model |
| --- | --- |
| analysis | one model file; `name` from its label |
| mesh object (its `Shape`) | `geometry.source: {mesh: mesh.msh, unit: mm, regions, boundaries}`, `space: 3d` |
| `MaterialCommon` | `materials.<Name>` (inline `thermal_conductivity`, `density`, `heat_capacity`, units as text) and region `<Name>`; a material without `References` takes the remaining solids |
| `ConstraintTemperature` (temperature) | `{type: temperature}`, in K |
| `ConstraintTemperature` (concentrated flux, W) | not supported: warning |
| `ConstraintHeatflux` `Flux` | `{type: heat_flux}`, **same sign** (see below) |
| `ConstraintHeatflux` `Convection` | `{type: convection, heat_transfer_coefficient, external_temperature}` |
| `ConstraintHeatflux` `Radiation` | `{type: radiation, emissivity, ambient_temperature}`; cavity radiation: warning |
| `ConstraintInitialTemperature` | `physics.heat.initial.temperature` (one value for the whole model) |
| `ConstraintBodyHeatSource` *Dissipation Rate* | `{type: heat_source, power_density = rate × density}`, one per material |
| `ConstraintBodyHeatSource` *Total Power* | `power_density = P / volume` of the referenced solids (or the whole shape) |
| amplitude (`EnableAmplitude`, `AmplitudeValues`) | `{table: {time, value}}` in a transient analysis (heat flux, temperature, body heat); ignored with a warning otherwise |
| Omphys solver: `AnalysisType`, `EndTime`, `TimeStep`, `TimeScheme`, `OutputEvery`, `ElementDegree` | `studies.main.steps`, `physics.heat.discretization.degree` |
| other constraints (mechanical, electromagnetic, flow) | warning, ignored (as Elmer's writer does) |
| solvers, equations, results, post-processing | skipped |

Problems that make the model impossible (no mesh, no material, a solid with
two materials or none, a transient analysis without initial temperature,
density or specific heat...) are **errors**: Check fails and lists them.

**Physical group names.** Each region and boundary is a Gmsh physical group
named after the FEM object's internal `Name` (`MaterialSolid`,
`ConstraintHeatflux001`), made a valid Omphys name by
`omphys_freecad.naming.group_name`. The model file and the mesh writer both
use that function.

**Sign of the heat flux (to verify).** FreeCAD hands the same
`DistributedHeatFlux` to CalculiX (`*DFLUX`) and Elmer (`Heat Flux`), where a
positive value is heat entering the body; Omphys's `heat_flux` is inward
positive too, so the value is copied unchanged. ADR 0021 asks for an analytic
case per constraint run through FreeCAD to confirm it.

## Layout

```text
integrations/freecad_workbench/
├── LICENSE               # BSD-3-Clause
├── InitGui.py            # registers the "Solver Omphys" command (FEM Solve toolbar/menu)
├── pyproject.toml        # workspace member for the repository's tools only; never published
├── omphys_freecad/
│   ├── translator.py     # FEM objects -> model dict, physical groups, warnings, errors
│   ├── naming.py         # region/boundary/physical group names
│   ├── values.py         # FreeCAD quantities -> numbers and text with units
│   ├── yamlio.py         # YAML writer with the standard library only
│   ├── runner.py         # omphys command: native, WSL2, Docker
│   ├── solver.py         # Fem::SolverOmphys (Proxy, ViewProxy, create)
│   ├── tasks.py          # Check, Prepare, Solve, Results (femsolver.run)
│   └── commands.py       # GUI command and FEM workbench manipulator
└── tests/                # fake FEM objects; run with the repository's pytest
```

## Development

The add-on is a member of the uv workspace only so that Ruff, mypy,
import-linter and pytest cover it; it runs on FreeCAD's Python and has no
dependencies. From the repository root:

```bash
uv run pytest integrations/freecad_workbench/tests
uv run lint-imports      # includes "The FreeCAD add-on ... never imports Omphys"
```

The Addon Manager metadata is `package.xml` at the **repository root**, whose
`<subdirectory>` points to this folder (the Addon Manager reads only the root of
a repository).

To try it in FreeCAD before it is in the Addon Manager, link or copy this
folder into FreeCAD's `Mod` folder (`Mod/OmphysFem`) and restart FreeCAD.
