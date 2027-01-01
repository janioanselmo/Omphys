"""Manifest of the RF module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="rf",
    version="1.3.1",
    kind=ModuleKind.PHYSICS,
    core_compatibility=">=1.6.2,<2",
    summary="Time-harmonic electromagnetic waves and the modes of cavities",
    physics=("electromagnetic_waves", "cavity_modes"),
    locales="omphys_rf:locales",
)
