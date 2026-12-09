"""Declarative descriptions of the couplings (pure Python, no FEM engine)."""

from omphys_multiphysics.domain.joule_heating import JOULE_HEATING
from omphys_multiphysics.domain.thermal_expansion import THERMAL_EXPANSION

__all__ = ["JOULE_HEATING", "THERMAL_EXPANSION"]
