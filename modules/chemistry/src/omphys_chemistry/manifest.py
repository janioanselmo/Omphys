"""Manifest of the chemistry module, published through an entry point (ADR 0064)."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="chemistry",
    version="1.6.1",
    kind=ModuleKind.COUPLING,
    core_compatibility=">=1.6.1,<2",
    summary="Reactions of a published mechanism among diluted species, with their heat",
    couplings=("reactions",),
    depends_on=("species", "heat"),
    locales="omphys_chemistry:locales",
)
