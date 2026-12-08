# omphys

**Open, modular multiphysics simulation for STEM.**

[Leia em português](README.pt-BR.md)

![status](https://img.shields.io/badge/status-pre--alpha-orange)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
![license](https://img.shields.io/badge/license-BSD--3--Clause-green)
![CI](https://github.com/janioanselmo/Omphys/actions/workflows/ci.yml/badge.svg)

> `omphys` is a provisional name. See [CLAUDE.md](CLAUDE.md#nome-provisório).

omphys lets students and researchers in any STEM field set up, run and verify
multiphysics simulations by **describing the problem in a YAML file**, without
writing weak forms, with reproducible and traceable results.

It is built on proven open-source tools ([FEniCSx](https://fenicsproject.org/),
[Gmsh](https://gmsh.info/), [FreeCAD](https://www.freecad.org/), PETSc) and grows
**module by module**: each field enters as a package that plugs into a
physics-agnostic core.

> **Status: pre-alpha (phase 0).** The architecture, tooling and module system
> are in place; the first physics (heat transfer) is being implemented. Nothing
> here is ready for research use yet.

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

## Getting started (development)

Requirements: Python ≥ 3.11 and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/janioanselmo/Omphys.git
cd omphys
uv sync                       # core + official modules + dev tools
uv run omphys --version
uv run omphys modules         # lists installed modules and checks them
uv run pytest                 # unit tests (no FEM engine needed)
```

The FEM stack (dolfinx, PETSc, MPI, Gmsh) is installed through conda-forge or Docker:

```bash
conda env create -f environment.yml && conda activate omphys
# or
docker build -f docker/Dockerfile -t omphys . && docker run --rm -it omphys omphys modules
```

On Windows, use WSL2 or Docker.

## What a model will look like

Proposed format (phase 1; subject to change):

```yaml
schema_version: 1
name: heated-plate
geometry:
  source: gmsh
  file: plate.step            # STEP/IGES/BREP/STL, or a FreeCAD .FCStd (phase 2)
materials:
  plate: {library: metals/aluminium, region: plate}
physics:
  heat:
    type: heat_transfer
    boundaries:
      heater: {heat_flux: 5 kW/m^2}
      edges:  {convection: {h: 10 W/(m^2*K), ambient: 25 degC}}
studies:
  - type: stationary
outputs:
  fields: [temperature]
  derived: [max_temperature]
```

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

See [CITATION.cff](CITATION.cff). A DOI will be issued through Zenodo at the first release.

## License

[BSD-3-Clause](LICENSE).

omphys's own code is BSD-3-Clause. It uses FEniCSx (LGPL-3.0), Gmsh
(GPL-2.0-or-later) and, optionally, FreeCAD (LGPL-2.0-or-later), which users
install separately. A distributed bundle that includes Gmsh, such as the Docker
image, falls under the GPL as a whole. See [ADR 0007](docs/adr/0007-license.md).
