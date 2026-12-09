"""Manifest of the species module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="species",
    version="0.0.1",
    kind=ModuleKind.PHYSICS,
    core_compatibility=">=0.0.1,<0.1",
    summary="Transport of a diluted species: diffusion, advection and first-order reaction",
    physics=("species_transport",),
)
