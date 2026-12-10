"""FEniCSx formulation of Pennes bioheat transfer.

dolfinx/ufl are imported inside the methods that need them, so the module
installs and its unit tests run without the FEM engine.
"""

from omphys_bio.infrastructure.fenicsx.formulation import (
    BIOHEAT_FENICSX,
    BioheatFenicsxFormulation,
)

__all__ = ["BIOHEAT_FENICSX", "BioheatFenicsxFormulation"]
