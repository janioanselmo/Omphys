"""Manifest of the solid mechanics module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="solid",
    version="0.0.1",
    kind=ModuleKind.PHYSICS,
    core_compatibility=">=0.0.1,<0.1",
    summary="Solid mechanics: linear elasticity, stationary",
    physics=("solid_mechanics", "solid_mechanics_plane_stress"),
)
