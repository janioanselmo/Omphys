"""Manifest of the heat transfer module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="heat",
    version="0.0.1",
    kind=ModuleKind.PHYSICS,
    core_compatibility=">=0.0.1,<0.1",
    summary="Heat transfer: conduction, convection, surface radiation",
    physics=("heat_transfer",),
)
