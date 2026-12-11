"""Manifest of the biomedical module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="bio",
    version="0.1.0",
    kind=ModuleKind.APPLICATION,
    core_compatibility=">=0.1,<0.2",
    summary=(
        "Biomedical engineering: Pennes bioheat transfer (perfusion, metabolic heat), "
        "Arrhenius thermal damage, specific absorption rate"
    ),
    physics=("bioheat",),
    depends_on=("heat",),
)
