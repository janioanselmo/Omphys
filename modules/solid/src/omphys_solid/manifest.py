"""Manifest of the solid mechanics module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="solid",
    version="0.1.0",
    kind=ModuleKind.PHYSICS,
    core_compatibility=">=0.1,<0.2",
    summary="Solid mechanics: linear elasticity and hyperelasticity, static, dynamic, modes",
    physics=("solid_mechanics", "solid_mechanics_plane_stress"),
)
