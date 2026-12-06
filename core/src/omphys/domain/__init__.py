"""Domain layer: entities, value objects, invariants and domain events.

Rules (enforced by import-linter, see ``pyproject.toml``):

- pure Python, no I/O;
- never imports the FEM engine (dolfinx, ufl, petsc4py), Gmsh, FreeCAD,
  YAML/Pydantic or the CLI;
- never imports ``application``, ``infrastructure`` or ``interfaces``.

Bounded contexts live in the sub-packages: ``geometry``, ``materials``,
``physics``, ``coupling``, ``study``, ``results``, ``verification`` and
``modules``. Shared building blocks live in ``shared``.
"""
