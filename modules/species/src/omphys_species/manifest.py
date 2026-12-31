"""Manifest of the species module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="species",
    version="1.6.2",
    kind=ModuleKind.PHYSICS,
    core_compatibility=">=1.6.2,<2",
    summary="Transport of a diluted species: diffusion, advection and first-order reaction",
    physics=("species_transport",),
    locales="omphys_species:locales",
)
