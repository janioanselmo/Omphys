"""FEniCSx formulation of heat transfer.

Translates the declarative ``HEAT_TRANSFER`` description into UFL weak forms.
dolfinx/ufl are imported inside the functions that need them, so the module
installs and its unit tests run without the FEM engine.
"""

from omphys_heat.infrastructure.fenicsx.formulation import HEAT_FENICSX, HeatFenicsxFormulation

__all__ = ["HEAT_FENICSX", "HeatFenicsxFormulation"]
