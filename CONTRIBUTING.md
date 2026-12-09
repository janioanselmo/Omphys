# Contributing to omphys

Thank you for helping. This guide covers the development setup, the rules every
change follows and how to propose a new module or material.

## Setup

```bash
uv sync                                                     # packages + dev tools
uv run pre-commit install --hook-type pre-commit --hook-type commit-msg
```

For anything that touches the FEM engine, use the conda environment
(`environment.yml`) or the Docker image (`docker/Dockerfile`, built from `conda-lock.yml`).

## Before opening a pull request

```bash
uv run ruff check . && uv run ruff format --check .   # PEP 8
uv run mypy                                           # strict typing
uv run lint-imports                                   # DDD layer rules
uv run pytest                                         # tests
```

The pre-commit hooks run the same checks.

## Rules

| Topic | Rule |
| --- | --- |
| Architecture | Dependencies point inwards: `interfaces → infrastructure → application → domain`. The domain never imports dolfinx, ufl, petsc4py, gmsh, FreeCAD, YAML/Pydantic or the CLI. The core never imports a module. |
| Style | PEP 8 through Ruff, 99-column lines. |
| Docstrings | PEP 257, NumPy style. Physical parameters state their unit: `thermal_conductivity : float` → "W/(m·K)". |
| Names | Code in English. Descriptive physical names (`thermal_conductivity`, never `k`); short math symbols only inside `formulations`, with the equation cited. |
| Types | Type hints on all public code; mypy strict must pass. |
| Value objects | `@dataclass(frozen=True, slots=True)`; entities validate their invariants in the constructor. |
| Tests | Every change comes with tests. Unit tests must not need the FEM engine; tests that do are marked `@pytest.mark.integration`. |
| Commits | [Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`. |
| Decisions | A structural decision gets an ADR in `docs/adr/` (copy `template.md`). |

## Proposing a new module

Open a "New module proposal" issue first. A module is accepted when it ships
(ADR 0008):

1. a manifest (`ModuleManifest`) published in the `omphys.modules` entry-point group;
2. a declarative physics description in `domain/` and a formulation for at least
   one engine in `infrastructure/<engine>/`;
3. verification benchmarks: a manufactured solution with the expected convergence
   rate and at least one analytical solution, running in CI;
4. a theory page, a tutorial and examples.

Start from `modules/heat/` and follow
[`docs/how-to/create-a-module.md`](docs/how-to/create-a-module.md).

## Adding a material

Every property needs a unit, a validity range and a citable reference. Copy
`data/materials/_template.yaml`.
