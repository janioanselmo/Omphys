"""Surface-to-surface radiation: view factors and the radiosity balance (ADR 0022).

Pure numpy, no FEM engine: the package installs and is tested without dolfinx. The heat
formulation (``omphys_heat.infrastructure.fenicsx.enclosure``) uses it for the
enclosures of ``surface_to_surface`` conditions.

Typical use::

    mesh = SurfaceMesh.from_facets(vertices, triangles, patches)  # metres
    raw = compute_view_factors(mesh, ViewFactorSettings(method="auto"))
    vf = correct_view_factors(raw, closed=True)  # reciprocity and summation
    vf.factors  # F_ab, dimensionless; vf.ambient_factors for open patches
    g = irradiation(vf.factors, vf.ambient_factors, eps, emitted, ambient_power)
"""

from omphys_heat.infrastructure.radiation.cache import (
    cache_file_name,
    load_view_factors,
    save_view_factors,
)
from omphys_heat.infrastructure.radiation.correction import (
    CorrectedViewFactors,
    OpenEnclosureError,
    correct_view_factors,
)
from omphys_heat.infrastructure.radiation.patches import agglomerate
from omphys_heat.infrastructure.radiation.radiosity import (
    RadiositySolver,
    irradiation,
    radiosity,
)
from omphys_heat.infrastructure.radiation.surfaces import RevolvedSurface, SurfaceMesh, revolve
from omphys_heat.infrastructure.radiation.view_factors import (
    AXISYMMETRIC_SECTORS,
    CURVED_SECTORS,
    METHODS,
    Communicator,
    ViewFactors,
    ViewFactorSettings,
    compute_axisymmetric_view_factors,
    compute_view_factors,
    view_factor_key,
)

__all__ = [
    "AXISYMMETRIC_SECTORS",
    "CURVED_SECTORS",
    "METHODS",
    "Communicator",
    "CorrectedViewFactors",
    "OpenEnclosureError",
    "RadiositySolver",
    "RevolvedSurface",
    "SurfaceMesh",
    "ViewFactorSettings",
    "ViewFactors",
    "agglomerate",
    "cache_file_name",
    "compute_axisymmetric_view_factors",
    "compute_view_factors",
    "correct_view_factors",
    "irradiation",
    "load_view_factors",
    "radiosity",
    "revolve",
    "save_view_factors",
    "view_factor_key",
]
