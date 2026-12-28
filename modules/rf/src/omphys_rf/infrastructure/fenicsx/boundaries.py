r"""Absorbing boundaries and walls of a real metal (ADR 0072).

Both give the wave a surface impedance :math:`Z`,

.. math::

    \mathbf{n} \times \mu_r^{-1} \nabla \times \mathbf{E} = \frac{j \omega \mu_0}{Z} \mathbf{E}_t,

which adds :math:`g \int \mathbf{E}_t \cdot \mathbf{v}_t \, ds`, :math:`g = j \omega \mu_0 / Z`,
to the weak form and takes the power :math:`\frac12 \mathrm{Re}(1/Z) \int |\mathbf{E}_t|^2 ds`.

- ``absorbing``: the impedance of the medium, :math:`g = j k / \mu_r`. A plane wave at the angle
  :math:`\theta` from the normal comes back with
  :math:`(1 - \cos \theta) / (1 + \cos \theta)` of its amplitude.
- ``surface_impedance``: that of a good conductor,
  :math:`Z = (1 + j) \sqrt{\omega \mu / 2 \sigma}`.

dolfinx is imported in the functions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from omphys.domain.physics import PhysicsSetup
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys.infrastructure.fenicsx.complex_forms import ComplexPair
from omphys_rf.domain.constants import skin_depth, surface_resistance
from omphys_rf.domain.electromagnetic_waves import walls_of
from omphys_rf.infrastructure.fenicsx.medium import Medium

REFLECTED = 0.01
"""Part of the power sent back by an absorbing boundary above which the run says so."""
CURVED = 0.05
"""Skin depth over the size of the cells of a wall above which the run says so.

A mesh does not follow a radius much smaller than its cells, so a depth far below the cells is
far below the radius too.
"""


@dataclass(frozen=True, slots=True)
class Sheet:
    """A boundary with an impedance.

    Parameters
    ----------
    name : Identifier
        The boundary.
    g_real, g_imag : Any
        Parts of ``g = j omega mu_0 / Z``, in 1/m; ``g_real`` is ``None`` if it is zero.
    metal : bool
        Whether it is a wall, and not an absorbing boundary.
    """

    name: Identifier
    g_real: Any | None
    g_imag: Any
    metal: bool

    def taken(self, medium: Medium, normal: Any, real: Any, imag: Any) -> Any:
        """Return the mean power that crosses the boundary, in W/m^2.

        ``normal`` is that of the mesh the power is integrated on.
        """
        return self.g_imag / (2 * medium.omega_mu) * _tangential(normal, real, imag)


def _tangential(normal: Any, *parts: Any) -> Any:
    """Square of the tangential part of a complex field."""
    import ufl

    crossed = [ufl.cross(normal, part) for part in parts]
    return sum(ufl.inner(c, c) for c in crossed)


def wave_number(medium: Medium) -> tuple[Any, Any | None]:
    """Return the real part of ``k`` and minus its imaginary one (``None`` without losses)."""
    import ufl

    square, loss = medium.k_squared
    if medium.loss is None:
        return ufl.sqrt(square), None
    real = ufl.sqrt((ufl.sqrt(square**2 + loss**2) + square) / 2)
    return real, loss / (2 * real)


def read_sheets(context: FenicsxContext, setup: PhysicsSetup, medium: Medium) -> list[Sheet]:
    """Return the absorbing boundaries and the walls of a real metal."""
    from dolfinx import default_scalar_type, fem

    found = []
    absorbing = [
        name
        for condition in setup.boundary_conditions
        if str(condition.type) == "absorbing"
        for name in condition.boundaries
    ]
    if absorbing:
        real, lost = wave_number(medium)
        decay = None if lost is None else lost / medium.permeability
        found += [Sheet(name, decay, real / medium.permeability, False) for name in absorbing]
    for wall in walls_of(setup):
        resistance = surface_resistance(medium.omega, wall.conductivity, wall.permeability)
        g = fem.Constant(context.mesh, default_scalar_type(1.0))
        g.value = float(medium.omega_mu.value) / (2 * resistance)
        found.append(Sheet(wall.name, g, g, True))
    return found


def sheet_forms(context: FenicsxContext, sheets: list[Sheet], u: Any, v: Any) -> ComplexPair:
    """Return what the boundaries add to the bilinear form."""
    import ufl

    normal = ufl.FacetNormal(context.mesh)
    total = ComplexPair()
    for sheet in sheets:
        both = ufl.inner(ufl.cross(normal, u), ufl.cross(normal, v))
        ds = context.ds([sheet.name])
        total += ComplexPair(
            None if sheet.g_real is None else sheet.g_real * both * ds,
            sheet.g_imag * both * ds,
        )
    return total


def wall_notes(context: FenicsxContext, setup: PhysicsSetup, omega: float) -> list[str]:
    """Say the skin depth in each wall at ``omega``, and when the cells do not show it is small.

    ``omega`` is in 1/s.
    """
    import numpy as np
    from dolfinx import mesh
    from mpi4py import MPI

    notes = []
    topology = context.mesh.topology
    for wall in walls_of(setup):
        depth = skin_depth(omega, wall.conductivity, wall.permeability)
        topology.create_connectivity(2, 3)
        facets = np.unique(context.boundary_facets([wall.name]))
        cells = mesh.compute_incident_entities(topology, facets, 2, 3)
        size = context.mesh.comm.allreduce(
            float(context.mesh.h(3, cells).min(initial=np.inf)), op=MPI.MIN
        )
        resistance = surface_resistance(omega, wall.conductivity, wall.permeability)
        note = (
            f"physics {setup.label}: wall {wall.name}: skin depth {depth:.3g} m, surface "
            f"resistance {resistance:.3g} ohm"
        )
        if depth > CURVED * size:
            note += (
                f"; the smallest cell there has {size:.3g} m, less than {1 / CURVED:g} skin "
                "depths: the impedance is that of a flat and thick wall, so check that the "
                "radii of curvature and the thickness are many skin depths"
            )
        notes.append(note)
    return notes


def absorbing_notes(
    context: FenicsxContext,
    setup: PhysicsSetup,
    medium: Medium,
    sheets: list[Sheet],
    real: Any,
    imag: Any,
) -> list[str]:
    r"""Say where an absorbing boundary sends back a part of the wave.

    With the wave that the boundary itself reflects, a plane wave at the angle :math:`\theta`
    has :math:`|E_n|^2 + |k^{-1} (\nabla \times \mathbf{E})_n|^2 = \sin^2 \theta \,
    |\mathbf{E}_t|^2` there, in either polarisation. The ratio of the integrals is therefore an
    estimate of the angle, and means nothing near a source or an edge, where it may exceed 1.
    """
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    normal = ufl.FacetNormal(context.mesh)
    square, loss = medium.k_squared
    size = square if medium.loss is None else ufl.sqrt(square**2 + loss**2)
    across = sum(
        ufl.dot(part, normal) ** 2 + ufl.dot(ufl.curl(part), normal) ** 2 / size
        for part in (real, imag)
    )

    def integral(expression: Any, name: Identifier) -> float:
        form = context.form(expression * context.ds([name]))
        return float(context.mesh.comm.allreduce(fem.assemble_scalar(form), op=MPI.SUM))

    notes = []
    for sheet in sheets:
        if sheet.metal:
            continue
        along = integral(_tangential(normal, real, imag), sheet.name)
        if along <= 0:
            continue
        ratio = integral(across, sheet.name) / along
        where = f"physics {setup.label}: absorbing boundary {sheet.name}"
        if ratio >= 1:
            notes.append(
                f"{where}: the field there is not that of a wave that leaves (a source, an edge "
                "or a guide below its cut-off is near), and a first-order boundary may send much "
                "of it back; move it away"
            )
            continue
        cosine = math.sqrt(1 - ratio)
        back = ((1 - cosine) / (1 + cosine)) ** 2
        if back > REFLECTED:
            notes.append(
                f"{where}: the wave arrives at about {math.degrees(math.acos(cosine)):.0f} "
                f"degrees from the normal (an estimate, as for one plane wave), where a "
                f"first-order boundary sends back {100 * back:.2g} % of the power; turn it to "
                "face the wave, or move it away"
            )
    return notes
