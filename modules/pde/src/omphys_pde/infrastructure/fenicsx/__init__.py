"""FEniCSx formulation of the coefficient-form PDE.

dolfinx/ufl are imported inside the functions that need them, so the module
installs and its unit tests run without the FEM engine.
"""

from omphys_pde.infrastructure.fenicsx.formulation import PDE_FENICSX, PdeFenicsxFormulation

__all__ = ["PDE_FENICSX", "PdeFenicsxFormulation"]
