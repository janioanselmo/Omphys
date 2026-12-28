"""FEniCSx weak form of electromagnetic waves, published in the ``omphys.fenicsx`` group."""

from omphys_rf.infrastructure.fenicsx.cavity import CAVITY_FENICSX, CavityFenicsxFormulation
from omphys_rf.infrastructure.fenicsx.formulation import (
    WAVES_FENICSX,
    WavesFenicsxFormulation,
)

__all__ = [
    "CAVITY_FENICSX",
    "WAVES_FENICSX",
    "CavityFenicsxFormulation",
    "WavesFenicsxFormulation",
]
