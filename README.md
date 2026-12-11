# Omphys

**Open, modular multiphysics simulation for STEM.**

[Leia em português](README.pt-BR.md)

![status](https://img.shields.io/badge/status-pre--alpha-orange)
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

> **Status: pre-alpha (phase 1).** The core, the model file, the Gmsh and
> FEniCSx adapters and the first physics (heat transfer) run end to end and are
> verified; the cross-comparison with a COMSOL case is pending. Nothing here is
> ready for research use yet.

## Why

Commercial multiphysics suites are powerful but expensive, closed and hard to
reproduce. Open FEM libraries are excellent but demand that every user writes
weak forms. omphys sits in between: a declarative model file on top of a
modern FEM engine, with **mandatory verification for every module**.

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
docker run --rm -it -v "$PWD":/work ghcr.io/janioanselmo/omphys omphys modules   # from 0.1.0 on (or build it: docker build -f docker/Dockerfile -t omphys .)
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
  ready-made Gmsh meshes (`.msh`, physical groups).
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
| 1 | Core domain, YAML, Gmsh, heat module, CLI, XDMF | MMS + analytical + matches a COMSOL reference case |
| 2 | Electric, solid, multiphysics modules; MPI; FreeCAD `.FCStd` reader | A published validation case reproduced |
| 3 | Biomedical module, species transport, coefficient-form PDE, sweeps | Real thesis simulations run on omphys |
| 4 | v1.0: full docs, FreeCAD workbench, DOI, JOSS/SoftwareX paper | Paper submitted |
| 5 | Graphical interface on the same API | — |

## Contributing

Contributions are welcome, especially new modules with verification cases.
Read [CONTRIBUTING.md](CONTRIBUTING.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md).

## Citing

See [CITATION.cff](CITATION.cff). Each release is archived on Zenodo with a DOI: all versions
at [10.5281/zenodo.25076339](https://doi.org/10.5281/zenodo.25076339); 0.1.0 at
[10.5281/zenodo.25076340](https://doi.org/10.5281/zenodo.25076340).

## License

[BSD-3-Clause](LICENSE).

omphys's own code is BSD-3-Clause. It uses FEniCSx (LGPL-3.0), Gmsh
(GPL-2.0-or-later) and, optionally, FreeCAD (LGPL-2.0-or-later), which users
install separately. A distributed bundle that includes Gmsh, such as the Docker
image, falls under the GPL as a whole. See [ADR 0007](docs/adr/0007-license.md).
