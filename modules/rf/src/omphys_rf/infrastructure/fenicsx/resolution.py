r"""The wavelength against the cells and against the model, in the run's notes (ADR 0072).

The wavelength is that of the material, :math:`\lambda = 2 \pi / \mathrm{Re}\, k`,
:math:`k = k_0 \sqrt{\mu_r \varepsilon_c}`; in a good conductor it is :math:`2 \pi` skin depths,
so the same number tells whether the decay is resolved. dolfinx is imported in the function.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from omphys.domain.physics import PhysicsSetup
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys_rf.infrastructure.fenicsx.medium import cell_values

CELLS_PER_WAVELENGTH = {1: 22.0, 2: 3.3}
"""By degree, the cells per wavelength that gave a plane wave to 5 % in L2.

Measured on 2026-12-28 in unstructured tetrahedra, over one and three wavelengths, without
losses, with a loss tangent of 1 and in a good conductor. The cell is its longest edge, its mean
weighted by volume. Degree 1: 5.9 % with 17.8 and 5.1 % with 21.7 (without losses, one
wavelength); degree 2: 6.7 % with 2.9, 3.9 % with 3.3 and at most 4.5 % with 3.4.
"""

SMALLEST_MODEL = 1e-4
r"""Size of the model over the longest wavelength in it, under which the run warns.

Only :math:`k^2 \mathbf{E}` holds the part of the field that is a gradient, against a curl of
order one, so rounding errors grow as the square of the wavelength over the model. Measured on
2026-12-28 in 19 cases of current, mesh, degree and materials: at most 4e-5 of the field at 1e-4,
5e-3 at 1e-5, 4 % at 3e-6 and twice the field at 1e-6. They are much the same for a model of 1 mm
and of 10 m, and what counts is the whole model, not the region with the longest wavelength.
"""


@dataclass(frozen=True, slots=True)
class Resolution:
    """Cells per wavelength in a region, and the wavelength in it, in m."""

    cells: float
    region: str
    wavelength: float


def resolution(context: FenicsxContext, k_squared: Any) -> Resolution:
    """Return the region with the fewest cells per wavelength (:func:`resolutions`)."""
    return min(resolutions(context, k_squared), key=lambda r: (r.cells, r.region))


def resolutions(context: FenicsxContext, k_squared: Any) -> list[Resolution]:
    """Return the cells per wavelength of every region. Collective.

    Parameters
    ----------
    context : FenicsxContext
        The context of the physics.
    k_squared : tuple of UFL expressions
        Real part of ``k^2`` and minus its imaginary part, both in 1/m^2.
    """
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    mesh = context.mesh
    real, loss = k_squared
    k_cells = cell_values(context, ufl.sqrt((ufl.sqrt(real**2 + loss**2) + real) / 2))
    h_cells = cell_values(context, context.cell_diameter)
    space = fem.functionspace(mesh, ("DG", 0))
    volumes = fem.assemble_vector(context.form(ufl.TestFunction(space) * context.dx())).array
    owned = mesh.topology.index_map(mesh.topology.dim).size_local
    found = []
    for name in context.regions():
        cells = context.cell_tags.find(context.region_tag(name))
        cells = cells[cells < owned]
        volume, waves, length = mesh.comm.allreduce(
            np.array(
                [
                    volumes[cells].sum(),
                    volumes[cells] @ (h_cells[cells] * k_cells[cells]) / (2 * math.pi),
                    volumes[cells] @ (2 * math.pi / k_cells[cells]),
                ]
            ),
            op=MPI.SUM,
        )
        found.append(Resolution(float(volume / waves), str(name), float(length / volume)))
    return found


def resolution_notes(context: FenicsxContext, setup: PhysicsSetup, k_squared: Any) -> list[str]:
    """Return the notes of a wave with ``k_squared``: the mesh, and a model too small for it."""
    regions = resolutions(context, k_squared)
    return [_mesh_note(context, setup, regions), *_size_notes(context, setup, regions)]


def _size_notes(
    context: FenicsxContext, setup: PhysicsSetup, regions: list[Resolution]
) -> list[str]:
    """Return a note if the model is under ``SMALLEST_MODEL`` of the longest wavelength."""
    longest = max(regions, key=lambda r: r.wavelength)
    size = _diagonal(context)
    if size >= SMALLEST_MODEL * longest.wavelength:
        return []
    return [
        f"physics {setup.label}: the model is too small for the wave: its diagonal, {size:.3g} m, "
        f"is {size / longest.wavelength:.1e} of the wavelength in region {longest.region} "
        f"({longest.wavelength:.3g} m in its material). Under {SMALLEST_MODEL:.0e} rounding "
        "errors grow as the square of the wavelength: they reach some percent of the field near "
        "3e-06 and its whole size near 1e-06. Use electrostatics or electric_currents, of "
        "omphys-electric"
    ]


def _diagonal(context: FenicsxContext) -> float:
    """Return the diagonal of the box around the mesh of the physics, in m. Collective."""
    import numpy as np
    from mpi4py import MPI

    mesh = context.mesh
    points = mesh.geometry.x
    # largest of the coordinates and of their negatives; a process without cells has no points
    ends = np.concatenate(
        [points.max(axis=0, initial=-np.inf), -points.min(axis=0, initial=np.inf)]
    )
    mesh.comm.Allreduce(MPI.IN_PLACE, ends, op=MPI.MAX)
    return float(np.linalg.norm(ends[:3] + ends[3:]))


def _mesh_note(context: FenicsxContext, setup: PhysicsSetup, regions: list[Resolution]) -> str:
    """Return the note of the region with the fewest cells per wavelength."""
    worst = min(regions, key=lambda r: (r.cells, r.region))
    cells_per_wave = worst.cells
    note = (
        f"physics {setup.label}: {cells_per_wave:.3g} cells per wavelength in region "
        f"{worst.region} ({worst.wavelength:.3g} m in its material), elements of degree "
        f"{context.degree}"
    )
    enough = CELLS_PER_WAVELENGTH[context.degree]
    if cells_per_wave >= enough:
        return note
    return (
        f"{note}: the mesh is too coarse for the wave; with fewer than {enough:g} the field of a "
        "plane wave has an error above 5 %: reduce mesh.max_size"
        + (", or use degree 2" if context.degree == 1 else "")
    )
