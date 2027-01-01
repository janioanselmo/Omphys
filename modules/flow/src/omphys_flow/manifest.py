"""Manifest of the flow module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="flow",
    version="1.6.2",
    kind=ModuleKind.PHYSICS,
    core_compatibility=">=1.6.2,<2",
    summary="Laminar incompressible flow: Stokes and Navier-Stokes",
    physics=("laminar_flow",),
    locales="omphys_flow:locales",
)
