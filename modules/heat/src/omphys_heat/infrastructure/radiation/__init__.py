"""Surface-to-surface radiation: view factors between patches (ADR 0022, PRs 1 and 2).

Pure numpy, no FEM engine: the package installs and is tested without dolfinx. Numpy is
imported at module level here; nothing else in ``omphys_heat`` imports this package yet
(the wiring into the heat formulation is ADR 0022's PR 4).

Typical use::

    mesh = SurfaceMesh.from_facets(vertices, triangles, patches)  # metres
    raw = compute_view_factors(mesh, ViewFactorSettings(method="auto"))
    vf = correct_view_factors(raw, closed=True)  # reciprocity and summation
    vf.factors  # F_ab, dimensionless; vf.ambient_factors for open patches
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
from omphys_heat.infrastructure.radiation.surfaces import RevolvedSurface, SurfaceMesh, revolve
from omphys_heat.infrastructure.radiation.view_factors import (
    METHODS,
    ViewFactors,
    ViewFactorSettings,
    compute_axisymmetric_view_factors,
    compute_view_factors,
)

__all__ = [
    "METHODS",
    "CorrectedViewFactors",
    "OpenEnclosureError",
    "RevolvedSurface",
    "SurfaceMesh",
    "ViewFactorSettings",
    "ViewFactors",
    "cache_file_name",
    "compute_axisymmetric_view_factors",
    "compute_view_factors",
    "correct_view_factors",
    "load_view_factors",
    "revolve",
    "save_view_factors",
]
