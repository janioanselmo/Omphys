# omphys (core)

[![PyPI](https://img.shields.io/pypi/v/omphys)](https://pypi.org/project/omphys/)
[![Python](https://img.shields.io/pypi/pyversions/omphys)](https://pypi.org/project/omphys/)
[![License](https://img.shields.io/badge/license-BSD--3--Clause-green)](https://github.com/janioanselmo/Omphys/blob/main/LICENSE)

Physics-agnostic core of **Omphys**, open and modular multiphysics simulation for
STEM: geometry, mesh, materials, studies, solvers, results, verification and the
module registry. The problem is described in a YAML model file; the core checks it,
meshes it with Gmsh and solves it with FEniCSx.

It does not implement any physics. Install a module to get one:

| Package | What it adds |
| --- | --- |
| [`omphys-heat`](https://pypi.org/project/omphys-heat/) | Heat transfer |
| [`omphys-electric`](https://pypi.org/project/omphys-electric/) | Electric currents in conductors |
| [`omphys-solid`](https://pypi.org/project/omphys-solid/) | Solid mechanics (linear elasticity) |
| [`omphys-species`](https://pypi.org/project/omphys-species/) | Transport of a diluted species |
| [`omphys-multiphysics`](https://pypi.org/project/omphys-multiphysics/) | Couplings (Joule heating) |
| [`omphys-bio`](https://pypi.org/project/omphys-bio/) | Biomedical: Pennes bioheat, Arrhenius thermal damage (from 1.0.0) |
| [`omphys-pde`](https://pypi.org/project/omphys-pde/) | Your own equation, in coefficient form |
| [`omphys-flow`](https://pypi.org/project/omphys-flow/) | Laminar flow, a preview (from 1.1.0) |
| [`omphys-battery`](https://pypi.org/project/omphys-battery/) | Lithium-ion cells that heat a thermal model, a preview (from the first release after 1.2.0) |
| [`omphys-chemistry`](https://pypi.org/project/omphys-chemistry/) | Reactions of a published mechanism, a preview (from the first release after 1.2.0) |
| [`omphys-cosim`](https://pypi.org/project/omphys-cosim/) | Co-simulation with other programs, a preview (from the first release after 1.2.0) |

## Install

```bash
pip install omphys omphys-heat     # or: uv add omphys omphys-heat
omphys modules                     # lists the installed modules and checks them
omphys validate model.yaml         # checks a model file (no FEM engine needed)
```

`omphys run` also needs the FEM stack (dolfinx, PETSc, MPI, Gmsh), which comes from
conda-forge, not from PyPI; on Windows, use WSL2 or Docker. See the
[installation and first-run guide](https://janioanselmo.github.io/Omphys/) and the
[repository README](https://github.com/janioanselmo/Omphys#readme).

Design: [architecture](https://github.com/janioanselmo/Omphys/blob/main/docs/explanation/architecture.md)
and [ADRs](https://github.com/janioanselmo/Omphys/tree/main/docs/adr). License:
BSD-3-Clause.
