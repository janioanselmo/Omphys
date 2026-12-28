"""Manifest of the multiphysics coupling module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="multiphysics",
    version="1.3.1",
    kind=ModuleKind.COUPLING,
    core_compatibility=">=1.3.1,<2",
    summary="Couplings between physics: Joule heating, thermal expansion",
    couplings=("joule_heating", "thermal_expansion"),
    depends_on=("electric", "heat", "solid"),
    locales="omphys_multiphysics:locales",
)
