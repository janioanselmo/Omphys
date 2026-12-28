"""FEniCSx weak form of electromagnetic waves, published in the ``omphys.fenicsx`` group."""

from omphys_rf.infrastructure.fenicsx.formulation import (
    WAVES_FENICSX,
    WavesFenicsxFormulation,
)

__all__ = ["WAVES_FENICSX", "WavesFenicsxFormulation"]
