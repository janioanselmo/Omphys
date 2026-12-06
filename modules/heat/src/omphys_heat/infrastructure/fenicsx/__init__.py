"""FEniCSx formulation of heat transfer (phase 1).

Translates the declarative ``HeatTransfer`` description into UFL weak forms.
dolfinx/ufl are imported inside the functions that need them, so the module
installs and its unit tests run without the FEM engine.
"""
