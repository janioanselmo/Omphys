"""Domain of the electric module: the declarative ``ELECTRIC_CURRENTS`` physics interface.

Pure Python: never imports the FEM engine. The weak form lives in
``omphys_electric.infrastructure.fenicsx``.
"""

from omphys_electric.domain.electric_currents import (
    ELECTRIC_CURRENTS,
    FORMULATION,
    electroquasistatic,
)

__all__ = ["ELECTRIC_CURRENTS", "FORMULATION", "electroquasistatic"]
