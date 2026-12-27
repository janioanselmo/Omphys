"""Coupling context: how physics are linked (ADR 0018).

A coupling module publishes a :class:`CouplingInterface` (its roles, bound by
the fields they solve, the roles it writes into and the fields it reads); a
model binds the roles to physics labels in a :class:`CouplingSetup`. The
dependences between the physics of a study step (coupling terms, material
tables and expressions that read the field of another physics) form a graph
whose strongly connected components are the coupled groups
(:func:`coupled_groups`). Concrete couplings (Joule heating, ...) live in
coupling modules (``omphys-multiphysics``), never here.
"""

from omphys.domain.coupling.graph import coupled_groups
from omphys.domain.coupling.interface import (
    CouplingData,
    CouplingDataFile,
    CouplingInterface,
    CouplingModelRule,
    CouplingRole,
    CouplingRule,
    CouplingSetup,
    RecordedData,
    RoleField,
    RoleSlot,
)

__all__ = [
    "CouplingData",
    "CouplingDataFile",
    "CouplingInterface",
    "CouplingModelRule",
    "CouplingRole",
    "CouplingRule",
    "CouplingSetup",
    "RecordedData",
    "RoleField",
    "RoleSlot",
    "coupled_groups",
]
