"""Manifest of the biomedical module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="bio",
    version="1.6.2",
    kind=ModuleKind.APPLICATION,
    core_compatibility=">=1.6.2,<2",
    summary=(
        "Biomedical engineering: Pennes bioheat transfer (perfusion, metabolic heat), "
        "Arrhenius thermal damage, specific absorption rate"
    ),
    physics=("bioheat",),
    depends_on=("heat",),
    locales="omphys_bio:locales",
)
