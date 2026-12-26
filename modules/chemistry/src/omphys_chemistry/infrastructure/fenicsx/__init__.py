"""FEniCSx terms of the chemistry coupling (dolfinx is imported inside the methods)."""

from omphys_chemistry.infrastructure.fenicsx.reactions import (
    REACTIONS_FENICSX,
    ReactionsFenicsx,
)

__all__ = ["REACTIONS_FENICSX", "ReactionsFenicsx"]
