"""Manifest of the co-simulation module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="cosim",
    version="1.6.2",
    kind=ModuleKind.COUPLING,
    core_compatibility=">=1.6.2,<2",
    summary="Co-simulation with other programs through preCICE",
    locales="omphys_cosim:locales",
)
