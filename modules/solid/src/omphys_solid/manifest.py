"""Manifest of the solid mechanics module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="solid",
    version="1.7.0",
    kind=ModuleKind.PHYSICS,
    core_compatibility=">=1.7,<2",
    summary="Solid mechanics: linear elasticity and hyperelasticity, static, dynamic, modes",
    physics=("solid_mechanics", "solid_mechanics_plane_stress"),
    schema_version=2,
    locales="omphys_solid:locales",
)
