"""Manifest of the flow module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="flow",
    version="1.0.1",
    kind=ModuleKind.PHYSICS,
    core_compatibility=">=1.0,<2",
    summary="Laminar incompressible flow: Stokes and Navier-Stokes, stationary",
    physics=("laminar_flow",),
)
