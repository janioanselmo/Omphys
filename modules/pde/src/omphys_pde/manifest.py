"""Manifest of the PDE module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="pde",
    version="0.0.1",
    kind=ModuleKind.PHYSICS,
    core_compatibility=">=0.0.1,<0.1",
    summary="A scalar PDE written in the model file, in coefficient form (ADR 0026)",
    physics=("pde",),
)
