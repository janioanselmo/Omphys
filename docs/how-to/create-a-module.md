# Create a module

A module is a separate Python package that registers itself with the core
through an entry point (ADR 0008). `modules/heat/` is the reference.

## 1. Choose the kind

| Kind | Provides | May depend on |
| --- | --- | --- |
| `PHYSICS` | One field equation | nothing |
| `COUPLING` | Terms linking physics | physics modules |
| `APPLICATION` | A field's physics, materials, examples | physics and coupling modules |

## 2. Copy the layout

```text
modules/<name>/
├── pyproject.toml
├── README.md
├── src/omphys_<name>/
│   ├── __init__.py
│   ├── manifest.py
│   ├── domain/                 # declarative physics, pure Python
│   └── infrastructure/
│       └── fenicsx/            # weak forms (UFL), lazy imports
├── benchmarks/                 # MMS + analytical solutions
├── docs/                       # theory page + tutorial
└── tests/
```

## 3. Write the manifest

```python
from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="electric",
    version="0.1.0",
    kind=ModuleKind.PHYSICS,
    core_compatibility=">=0.1,<0.2",
    summary="Electric currents and electrostatics",
    physics=("electric_currents", "electrostatics"),
)
```

## 4. Publish the entry point

```toml
[project.entry-points."omphys.modules"]
electric = "omphys_electric.manifest:MANIFEST"
```

## 5. Register it in the workspace

Add the folder to `[tool.uv.workspace] members`, the package to
`[tool.uv.sources]` and to the root `dependencies`, the `src` path to Ruff and
mypy, the package to `[tool.importlinter] root_packages`, and copy the
"Heat module layers" contract. Then:

```bash
uv sync
uv run omphys modules        # the new module must appear with "ok"
uv run lint-imports
```

## 6. Verify before merging

- Manufactured solution with the expected convergence rate (P1 and P2).
- At least one analytical solution.
- Theory page with strong form, weak form, assumptions and references.
