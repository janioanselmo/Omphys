"""Manifest of the multiphysics coupling module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="multiphysics",
    version="1.6.2",
    kind=ModuleKind.COUPLING,
    core_compatibility=">=1.6.2,<2",
    summary="Couplings between physics: Joule heating, electromagnetic heating, thermal expansion",
    couplings=("electromagnetic_heating", "joule_heating", "thermal_expansion"),
    # omphys-rf, whose wave electromagnetic_heating reads, is not released: not a dependency.
    depends_on=("electric", "heat", "solid"),
    locales="omphys_multiphysics:locales",
)
