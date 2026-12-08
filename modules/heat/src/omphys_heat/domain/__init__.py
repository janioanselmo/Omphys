"""Domain of the heat module: the declarative ``HEAT_TRANSFER`` physics interface.

Pure Python: never imports the FEM engine. The weak form lives in
``omphys_heat.infrastructure.fenicsx``.
"""

from omphys_heat.domain.heat_transfer import HEAT_TRANSFER

__all__ = ["HEAT_TRANSFER"]
