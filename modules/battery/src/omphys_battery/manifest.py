"""Manifest of the battery module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="battery",
    version="1.6.1",
    kind=ModuleKind.APPLICATION,
    core_compatibility=">=1.6.1,<2",
    summary=(
        "Lithium-ion cells: the heat of an electrochemical model in a region of a thermal model"
    ),
    depends_on=("heat",),
    locales="omphys_battery:locales",
)
