"""Manifest of the chemistry module, published through an entry point.

It names no coupling yet: the module gives a command that writes sources for the model
file; the coupling ``reactions`` is the second slice of ADR 0064.
"""

from omphys.domain.modules.manifest import ModuleKind, ModuleManifest

MANIFEST = ModuleManifest(
    name="chemistry",
    version="1.1.0",
    kind=ModuleKind.COUPLING,
    core_compatibility=">=1.1,<2",
    summary="Reaction mechanisms written as species and heat sources (command only)",
)
