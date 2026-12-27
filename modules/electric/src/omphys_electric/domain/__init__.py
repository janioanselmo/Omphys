"""Domain of the electric module: the ``ELECTRIC_CURRENTS`` and ``ELECTROSTATICS`` physics.

Pure Python: never imports the FEM engine. The weak forms live in
``omphys_electric.infrastructure.fenicsx``.
"""

from omphys_electric.domain.electric_currents import (
    ELECTRIC_CURRENTS,
    FORMULATION,
    electroquasistatic,
)
from omphys_electric.domain.electrostatics import (
    ELECTROSTATICS,
    floating_conductors,
    terminals,
)
from omphys_electric.domain.force_permittivity import reports_forces

__all__ = [
    "ELECTRIC_CURRENTS",
    "ELECTROSTATICS",
    "FORMULATION",
    "electroquasistatic",
    "floating_conductors",
    "reports_forces",
    "terminals",
]
