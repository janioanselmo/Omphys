"""Domain of the species module: the declarative ``SPECIES_TRANSPORT`` physics interface.

Pure Python: never imports the FEM engine. The weak form lives in
``omphys_species.infrastructure.fenicsx``.
"""

from omphys_species.domain.species_transport import SPECIES_TRANSPORT

__all__ = ["SPECIES_TRANSPORT"]
