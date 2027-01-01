"""Manifest of the heat transfer module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="heat",
    version="1.6.3",
    kind=ModuleKind.PHYSICS,
    core_compatibility=">=1.6.3,<2",
    summary="Heat transfer: conduction, convection, surface radiation",
    physics=("heat_transfer",),
    benchmarks="omphys_heat:benchmarks/benchmarks.yaml",
    locales="omphys_heat:locales",
)
