"""Manifest of the PDE module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="pde",
    version="1.3.1",
    kind=ModuleKind.PHYSICS,
    core_compatibility=">=1.3.1,<2",
    summary="A scalar PDE written in the model file, in coefficient or general form (ADR 0026)",
    physics=("pde",),
    benchmarks="omphys_pde:benchmarks/benchmarks.yaml",
    locales="omphys_pde:locales",
)
