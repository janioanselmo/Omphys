# Omphys

<img src="gui/src/omphys_gui/icons/omphys.svg" alt="Omphys icon: an O crossed by a wave" width="96" align="right">

**Open, modular multiphysics simulation for STEM.**

[Leia em português](README.pt-BR.md)

![status](https://img.shields.io/badge/status-1.0%20beta-blue)
[![PyPI](https://img.shields.io/pypi/v/omphys)](https://pypi.org/project/omphys/)
![python](https://img.shields.io/badge/python-3.12%2B-blue)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25076339.svg)](https://doi.org/10.5281/zenodo.25076339)
![license](https://img.shields.io/badge/license-BSD--3--Clause-green)
![CI](https://github.com/janioanselmo/Omphys/actions/workflows/ci.yml/badge.svg)

Omphys lets students and researchers in any STEM field set up, run and verify
multiphysics simulations by **describing the problem in a YAML file**, without
writing weak forms, with reproducible and traceable results.

It is built on proven open-source tools ([FEniCSx](https://fenicsproject.org/),
[Gmsh](https://gmsh.info/), [FreeCAD](https://www.freecad.org/), PETSc) and grows
**module by module**: each field enters as a package that plugs into a
physics-agnostic core.

> **Status: in beta, with stable releases since 1.0.0 (13 December 2026).** The core, the model file
> (`schema_version: 1`), the Gmsh and FEniCSx adapters and every module below run end to
> end, are verified (manufactured and analytical solutions) and agree with an independent
> reference solution in the validation cases. From 1.0 on, the model file and the public API change only in a backward-compatible
> way within 1.x (Semantic Versioning). The paper is out as a
> [preprint](https://doi.org/10.5281/zenodo.25166745). Still to come: conda-forge packages and the JOSS submission.

## Why Omphys: what it adds

Omphys is **equation-based, verified and reproducible multiphysics simulation, in the
open**. In approach it is closer to commercial multiphysics suites (physics chosen in a model
description, equations you can type yourself, couplings between them) than to a fixed set
of solvers;
in licence and transparency it is open source on top of FEniCSx. What it adds:

- **Your own PDE in the model file.** The `pde` physics takes a scalar equation in
  *coefficient form* or *general form* (flux, source, storage), written as expressions with
  units, unit-checked against the field and translated to UFL by the module. A restricted
  weak form is planned ([ADR 0026](docs/adr/0026-generic-pde.md)), not yet available.
  See the [`pde` reference](docs/reference/pde.md).
- **Bioheat transfer** (`omphys-bio`): Pennes' equation with Arrhenius thermal damage,
  the lesion volume (damaged volume) reported per run, and SAR as a source, given or
  derived from Joule heating ([theory](docs/theory/bioheat.md)).
- **Species transport with reactions:** several diluted species, first-order, power-law
  and Michaelis–Menten kinetics with an Arrhenius factor, SUPG stabilisation
  ([theory](docs/theory/species-transport.md)).
- **Built-in verification.** Every physics ships method-of-manufactured-solutions
  convergence rates and analytical cases, run in CI and documented in the
  [theory pages](docs/theory/index.md); `omphys verify` runs the same convergence study on
  an equation you wrote ([how-to](docs/how-to/verify-your-own-equation.md)); heat-transfer
  cases are cross-compared with an independent reference solution in [`benchmarks/validation`](benchmarks/validation/README.md).
- **Reproducible runs.** Each `omphys run` writes a `manifest.json` with the SHA-256 of
  the model (and of the CAD file), the Omphys, Python and platform versions, the mesh
  (cells, vertices), each physics' element degree and parameters in SI units (and, for `pde`, the
  equation), and the field summaries with their units.
- **Explicit units, checked early.** Every value carries a unit; `omphys validate` checks
  dimensions (also inside expressions) without the FEM engine, also on Windows, and
  reports each problem with file, line, field and column.
- **Independent of any GUI.** A command line (`validate`, `run`, `sweep`, `verify`,
  `mesh`), a Python API, parameter sweeps, MPI (`mpirun -n 4 omphys run ...`), higher-order
  Lagrange elements (up to degree 3 where the physics offers it) and adaptive time stepping. FreeCAD is optional: an add-on
  workbench drives Omphys from FreeCAD, but nothing in the core needs it.
- **New physics as packages.** Each physics or coupling is a separately installable
  Python package found through entry points, under the same verification rules
  ([create a module](docs/how-to/create-a-module.md)).

Where Omphys overlaps with what already exists, it says so. Heat transfer, solid
mechanics, electric fields and thermo-mechanical couplings are also available in
FreeCAD's FEM workbench through Elmer and CalculiX, which are mature and broader in
several respects. For those problems Omphys's contribution is the verification, the run
manifest and the use from scripts, the CLI or Python without a GUI.

| | Omphys | FreeCAD FEM + Elmer / CalculiX |
| --- | --- | --- |
| Licence | Open source (BSD-3-Clause) | Open source (LGPL / GPL) |
| Problem described in | A YAML text file, run from the CLI or the Python API | A FreeCAD document, built in the GUI or by Python script |
| Heat transfer, solid mechanics, thermo-mechanical coupling | Yes | Yes |
| Equations typed by the user | Coefficient and general form; weak form planned | No (built-in equations) |

## Architecture at a glance

```mermaid
flowchart LR
    subgraph interfaces["interfaces/"]
        CLI["CLI"]
        API["Python API"]
        WB["FreeCAD workbench"]
    end
    subgraph application["application/"]
        UC["use cases"]
        P["ports"]
    end
    subgraph domain["domain/ (pure Python)"]
        M["SimulationModel + 8 bounded contexts"]
    end
    subgraph infrastructure["infrastructure/"]
        FX["FEniCSx + PETSc"]
        G["Gmsh / CAD files"]
        FC["FreeCAD (optional)"]
        IO["YAML / XDMF"]
    end
    interfaces --> application --> domain
    infrastructure -. implements .-> P
```

| Level | What it is | Examples |
| --- | --- | --- |
| **Core** (`core/`) | Geometry, mesh, materials, studies, solvers, results, verification, module registry. Knows no physics. | `omphys` |
| **Physics modules** | One generic field equation with its boundary conditions | heat, electric, solid, species, coefficient-form PDE |
| **Coupling modules** | Terms that link physics | Joule heating, thermal expansion |
| **Application modules** | Physics, materials and examples of one field | biomedical, electronics, geosciences |

Domain-Driven Design with hexagonal architecture; the dependency rules are
**enforced in CI** by [import-linter](https://import-linter.readthedocs.io/).
Full design: [`docs/explanation/architecture.md`](docs/explanation/architecture.md)
and the [ADRs](docs/adr/).

## Install

Each part is its own package on PyPI, all released together with one version:

| Package | What it adds |
| --- | --- |
| [`omphys`](https://pypi.org/project/omphys/) | Core: model file, CLI (`omphys`), Gmsh and FEniCSx adapters |
| [`omphys-heat`](https://pypi.org/project/omphys-heat/) | Heat transfer |
| [`omphys-electric`](https://pypi.org/project/omphys-electric/) | Electric currents in conductors |
| [`omphys-solid`](https://pypi.org/project/omphys-solid/) | Solid mechanics (linear elasticity) |
| [`omphys-species`](https://pypi.org/project/omphys-species/) | Transport of a diluted species |
| [`omphys-multiphysics`](https://pypi.org/project/omphys-multiphysics/) | Couplings (Joule heating) |
| [`omphys-bio`](https://pypi.org/project/omphys-bio/) | Biomedical: Pennes bioheat, Arrhenius thermal damage (from 1.0.0) |
| [`omphys-pde`](https://pypi.org/project/omphys-pde/) | Your own equation, in coefficient form |
| [`omphys-flow`](https://pypi.org/project/omphys-flow/) | Laminar flow, stationary and transient (from 1.1.0) |
| [`omphys-battery`](https://pypi.org/project/omphys-battery/) | Lithium-ion cells that heat a thermal model, a preview (from 1.3.0) |
| [`omphys-chemistry`](https://pypi.org/project/omphys-chemistry/) | Reactions of a published mechanism, a preview (from 1.3.0) |
| [`omphys-cosim`](https://pypi.org/project/omphys-cosim/) | Co-simulation with other programs, a preview (from 1.3.0) |

```bash
pip install omphys-heat          # brings the core; or: uv add omphys-heat
omphys modules
```

`omphys validate` works with that alone; `omphys run` also needs the FEM stack (dolfinx,
PETSc, MPI, Gmsh) from conda-forge or Docker, as below. On Windows, use WSL2 or Docker.
On Linux, `Omphys-<version>-Linux-x86_64.sh` from a release installs everything in one step
([how-to](https://janioanselmo.github.io/Omphys/how-to/install-on-linux.html)).

## Getting started (development)

Requirements: Python ≥ 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/janioanselmo/Omphys.git
cd Omphys
uv sync                       # core + official modules + dev tools
uv run omphys --version
uv run omphys modules         # lists installed modules, their physics and couplings, and checks them
uv run pytest                 # unit tests (no FEM engine needed)
```

The FEM stack (dolfinx, PETSc, MPI, Gmsh) is installed through conda-forge or Docker:

```bash
conda-lock install -n omphys conda-lock.yml && conda activate omphys   # exact versions (or: conda env create -f environment.yml)
# or
docker run --rm -it -v "$PWD":/work ghcr.io/janioanselmo/omphys omphys modules   # (or build it: docker build -f docker/Dockerfile -t omphys .)
```

On Windows, use WSL2 or Docker.

## What a model looks like

A model file describes geometry, materials, physics and studies, with explicit
units; `omphys validate` checks it anywhere and `omphys run` solves it
(`examples/thermal/layered_plate`):

```yaml
schema_version: 1
name: layered_plate
geometry:
  space: 3d
  regions: [plate, insulation]
  boundaries: [heated, cooled]
  source:
    cad: layers.step              # millimetres in the file; converted to metres
    regions: {plate: AluminiumPlate, insulation: Insulation}   # CAD solid names
    boundaries:                   # STEP faces have no names: select by position
      heated: {plane: {z: 0 m}}
      cooled: {plane: {z: 25 mm}}
mesh: {max_size: 10 mm}
materials:
  aluminium: {regions: plate, properties: {thermal_conductivity: 237 W/(m*K)}}
  insulation: {regions: insulation, properties: {thermal_conductivity: 0.04 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: heat_flux, boundaries: heated, heat_flux: 200 W/m^2}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient: 10 W/(m^2*K)
        external_temperature: 20 degC
studies:
  steady: {steps: [{type: stationary}]}
```

```bash
uv run omphys validate examples/thermal/layered_plate/model.yaml   # anywhere, also Windows
omphys run examples/thermal/layered_plate/model.yaml               # needs the FEM engine
```

`omphys run` writes the fields (XDMF, for ParaView) and a `manifest.json` with
the inputs' hashes, versions, mesh, CAD mapping and field summaries.

### What runs today

- **Geometry:** Gmsh primitives (1D, 2D, 2D axisymmetric, 3D), CAD files
  (STEP, IGES, BREP; regions from solid names, boundaries by plane or box) and
  ready-made meshes with named groups (Gmsh `.msh`, Abaqus `.inp`, Nastran `.bdf`, VTK `.vtk` and `.vtu`, XDMF `.xdmf`).
- **Heat transfer:** conduction with fixed temperature, heat flux, convection,
  radiation (Newton) and volumetric sources; thermal conductivity constant or
  tabulated in temperature; stationary and transient studies (backward Euler,
  Crank–Nicolson); serial or MPI (`mpirun -n 2 omphys run ...`).
- **Verification:** MMS convergence rates and analytical solutions for every
  feature, run in CI ([theory and results](docs/theory/heat-transfer.md)).

## Repository layout

```text
core/                 omphys: physics-agnostic core (DDD layers)
modules/<name>/       omphys-<name>: one package per module
integrations/         FreeCAD workbench (phase 4)
data/materials/       material library, one YAML per material, with references
benchmarks/           cross-comparison and validation cases
examples/             models by field
docs/                 Sphinx + MyST, Diátaxis structure, ADRs
```

## Roadmap

| Phase | Scope | Quality gate |
| --- | --- | --- |
| 0 | Repository, CI, architecture rules, ADRs | CI green, layer rules enforced ✅ |
| 1 | Core domain, YAML, Gmsh, heat module, CLI, XDMF | MMS + analytical + matches an independent reference case |
| 2 | Electric, solid, multiphysics modules; MPI; FreeCAD `.FCStd` reader | A published validation case reproduced |
| 3 | Biomedical module, species transport, coefficient-form PDE, sweeps | Real thesis simulations run on omphys |
| 4 | v1.0: full docs, FreeCAD workbench, DOI, paper | 1.0.0 released on 13/12/2026 with DOI ✅; preprint on Zenodo ✅; conda-forge packages in review; JOSS submission around June 2027, after six months of public history |
| 5 | Graphical interface on the same API | — |

## Contributing

Contributions are welcome, especially new modules with verification cases.
Read [CONTRIBUTING.md](CONTRIBUTING.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md).

## Citing

See [CITATION.cff](CITATION.cff). Each release is archived on Zenodo with a DOI: all versions
at [10.5281/zenodo.25076339](https://doi.org/10.5281/zenodo.25076339); 0.1.0 at
[10.5281/zenodo.25076340](https://doi.org/10.5281/zenodo.25076340); 1.0.0 at
[10.5281/zenodo.25162688](https://doi.org/10.5281/zenodo.25162688); 1.0.1 at
[10.5281/zenodo.25163993](https://doi.org/10.5281/zenodo.25163993); 1.1.0 at
[10.5281/zenodo.25605316](https://doi.org/10.5281/zenodo.25605316); 1.2.0 at
[10.5281/zenodo.25628430](https://doi.org/10.5281/zenodo.25628430); 1.3.0 at
[10.5281/zenodo.25696286](https://doi.org/10.5281/zenodo.25696286); 1.3.1 at
[10.5281/zenodo.25698943](https://doi.org/10.5281/zenodo.25698943); 1.4.0 at
[10.5281/zenodo.25706718](https://doi.org/10.5281/zenodo.25706718); 1.5.0 at
[10.5281/zenodo.25737915](https://doi.org/10.5281/zenodo.25737915).

## License

[BSD-3-Clause](LICENSE).

omphys's own code is BSD-3-Clause. It uses FEniCSx (LGPL-3.0), Gmsh
(GPL-2.0-or-later) and, optionally, FreeCAD (LGPL-2.0-or-later), which users
install separately. A distributed bundle that includes Gmsh, such as the Docker
image, falls under the GPL as a whole. See [ADR 0007](docs/adr/0007-license.md).
