r"""How well the mesh resolves the wave: cells per wavelength, in the run's notes (ADR 0072).

The wavelength is that of the material, :math:`\lambda = 2 \pi / \mathrm{Re}\, k`,
:math:`k = k_0 \sqrt{\mu_r \varepsilon_c}`; in a good conductor it is :math:`2 \pi` skin depths,
so the same number tells whether the decay is resolved. dolfinx is imported in the function.
"""

from __future__ import annotations

import math
from typing import Any

from omphys.domain.physics import PhysicsSetup
from omphys.infrastructure.fenicsx import FenicsxContext

CELLS_PER_WAVELENGTH = {1: 22.0, 2: 3.3}
"""By degree, the cells per wavelength that gave a plane wave to 5 % in L2.

Measured on 2026-12-28 in unstructured tetrahedra, over one and three wavelengths, without
losses, with a loss tangent of 1 and in a good conductor. The cell is its longest edge, its mean
weighted by volume. Degree 1: 5.9 % with 17.8 and 5.1 % with 21.7 (without losses, one
wavelength); degree 2: 6.7 % with 2.9, 3.9 % with 3.3 and at most 4.5 % with 3.4.
"""


def resolution_note(context: FenicsxContext, setup: PhysicsSetup, k_squared: Any) -> str:
    """Return the note on the region with the fewest cells per wavelength.

    Parameters
    ----------
    context : FenicsxContext
        The context of the physics.
    setup : PhysicsSetup
        The physics.
    k_squared : tuple of UFL expressions
        Real part of ``k^2`` and minus its imaginary part, both in 1/m^2.
    """
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    mesh = context.mesh
    space = fem.functionspace(mesh, ("DG", 0))
    real, loss = k_squared
    k = ufl.sqrt((ufl.sqrt(real**2 + loss**2) + real) / 2)

    def by_cell(expression: Any) -> Any:
        values = fem.Function(space)
        values.interpolate(fem.Expression(expression, space.element.interpolation_points))
        return values.x.array

    k_cells, h_cells = by_cell(k), by_cell(context.cell_diameter)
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
        found.append((float(volume / waves), str(name), float(length / volume)))
    cells_per_wave, region, wavelength = min(found)
    note = (
        f"physics {setup.label}: {cells_per_wave:.3g} cells per wavelength in region {region} "
        f"({wavelength:.3g} m in its material), elements of degree {context.degree}"
    )
    enough = CELLS_PER_WAVELENGTH[context.degree]
    if cells_per_wave >= enough:
        return note
    return (
        f"{note}: the mesh is too coarse for the wave; with fewer than {enough:g} the field of a "
        "plane wave has an error above 5 %: reduce mesh.max_size"
        + (", or use degree 2" if context.degree == 1 else "")
    )
