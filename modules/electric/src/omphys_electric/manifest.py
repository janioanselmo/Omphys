"""Manifest of the electric module, published through an entry point."""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="electric",
    version="0.1.0",
    kind=ModuleKind.PHYSICS,
    core_compatibility=">=0.1,<0.2",
    summary=(
        "Electric currents in conductors (stationary, quasi-static, electroquasistatic) "
        "and electrostatics in dielectrics"
    ),
    physics=("electric_currents", "electrostatics"),
)
