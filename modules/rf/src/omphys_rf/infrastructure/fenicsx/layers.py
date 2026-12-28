r"""Matched layers: regions where the coordinates are stretched, so that a wave dies (ADR 0072).

In a layer that begins at the plane :math:`x = x_0` and is :math:`L` thick,

.. math::

    s_x = 1 - j \kappa \left( \frac{x - x_0}{L} \right)^2, \qquad
    \kappa = \frac{3 \ln (1 / R)}{2 k L},

and likewise in the other directions. Maxwell's equations in the stretched coordinates are those
of a medium with the diagonal tensors :math:`\varepsilon \Lambda` and :math:`\mu \Lambda`,
:math:`\Lambda_x = s_y s_z / s_x` and so on. The medium of the layer is that beside it, and at
the plane :math:`s_x = 1`, so nothing is reflected there, at any angle. What reaches the end of
the layer comes back through it, :math:`R^{\cos \theta}` of the amplitude, and the mesh adds its
own.

Where a layer lies tells its directions: outside the box, along the axes, of the other regions.
Outside it in two or three directions it is a corner. dolfinx is imported in the functions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import PhysicsSetup
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys.infrastructure.fenicsx.complex_forms import ComplexPair
from omphys_rf.domain.electromagnetic_waves import AXES, layers_of
from omphys_rf.infrastructure.fenicsx.medium import Medium, cell_values

ALIGNED = 1e-6
"""Tolerance of the planes where layers begin, relative to the size of the model."""
UNIFORM = 1e-6
"""Relative jump of the medium along a stretched direction that is refused."""
CELLS_ACROSS = 2.0
"""Cells across a layer below which the run says that the mesh sets the reflection."""


@dataclass(frozen=True, slots=True)
class Layers:
    """The matched layers of a model.

    Parameters
    ----------
    regions : tuple of Identifier
        The regions they are.
    stretch : tuple of ComplexPair
        ``s`` of each axis, 1 outside the layers.
    """

    regions: tuple[Identifier, ...]
    stretch: tuple[ComplexPair, ...]

    def scale(self, axis: int) -> tuple[ComplexPair, ComplexPair]:
        """Return the diagonal term of ``Lambda`` for an axis, and one over it."""
        own = self.stretch[axis]
        both = self.stretch[(axis + 1) % 3] * self.stretch[(axis + 2) % 3]
        return both * own.reciprocal(), own * both.reciprocal()

    def measure(self, context: FenicsxContext) -> Any:
        """Return the measure over the layers.

        The degree is given, since that estimated from the quotients would be very high.
        """
        return context.dx(self.regions)(metadata={"quadrature_degree": 2 * context.degree + 2})

    def integrand(self, medium: Medium, u: Any, v: Any) -> ComplexPair:
        """Return the integrand of the bilinear form in the layers."""
        import ufl

        curl_u, curl_v = ufl.curl(u), ufl.curl(v)
        storage = ComplexPair(medium.storage, None if medium.loss is None else -medium.loss)
        total = ComplexPair()
        for i in range(3):
            scale, inverse = self.scale(i)
            total += inverse * (curl_u[i] * curl_v[i] / medium.permeability)
            total += -(scale * storage) * (u[i] * v[i])
        return total

    def absorbed(self, context: FenicsxContext, medium: Medium, real: Any, imag: Any) -> Any:
        """Return the mean power taken per unit volume, in W/m^3: zero outside the layers.

        ``Im(a(E, E*)) / (2 omega mu_0)``, from the equation times the conjugate field; its mean
        in each cell, integrated as the weak form is, so that the powers add up.
        """
        import ufl
        from dolfinx import fem

        space = fem.functionspace(context.mesh, ("DG", 0))
        test = ufl.TestFunction(space)
        parts = [self.integrand(medium, part, part).imag for part in (real, imag)]
        taken = (parts[0] + parts[1]) / (2 * medium.omega_mu) * test * self.measure(context)
        found = fem.Function(space)
        volumes = fem.assemble_vector(context.form(test * context.dx())).array
        power = fem.assemble_vector(context.form(taken)).array
        owned = space.dofmap.index_map.size_local
        found.x.array[:owned] = power[:owned] / volumes[:owned]
        found.x.scatter_forward()
        return found


def read_layers(context: FenicsxContext, setup: PhysicsSetup, medium: Medium) -> Layers | None:
    """Return the matched layers, from the regions and the mesh; ``None`` without any.

    Raises
    ------
    SimulationError
        For a layer that is not outside the box of the other regions, layers of different
        thickness beyond one face, or a medium that changes along a stretched direction.
    """
    import numpy as np
    import ufl
    from dolfinx import default_scalar_type, fem

    declared = layers_of(setup)
    if not declared:
        return None
    regions = tuple(declared)
    outside, low, high = _directions(context, setup, regions)
    size = float((high - low).max())
    _check_medium(context, setup, medium, outside.any(axis=1))
    _check_faces(context, setup)

    corners = _corners(context)
    k_cells = cell_values(context, _wave_number(medium))
    h_cells = cell_values(context, context.cell_diameter)
    kappa, thick = np.zeros((2, 3)), np.ones((2, 3))
    for side, axis in np.ndindex(2, 3):
        depths = {}
        for region in regions:
            cells = context.region_cells(region)
            cells = cells[outside[cells, side, axis]]
            if context.mesh.comm.allreduce(len(cells)):
                near, far = _box(context, corners[cells])
                depths[region] = float((low - near, far - high)[side][axis])
        if not depths:
            continue
        face = f"{AXES[axis]} = {(low, high)[side][axis]:.4g} m"
        depth = max(depths.values())
        if depth - min(depths.values()) > ALIGNED * size:
            said = ", ".join(f"{region} {own:.4g} m" for region, own in depths.items())
            raise SimulationError(
                f"physics {setup.label}: the matched layers beyond {face} have different "
                f"thicknesses: {said}"
            )
        here = outside[:, side, axis]
        k = _least(context, k_cells[here])
        reflection = min(declared[region] for region in depths)
        kappa[side, axis] = -3 * math.log(reflection) / (2 * k * depth)
        thick[side, axis] = depth
        across = depth / _mean(context, h_cells[here])
        note = (
            f"physics {setup.label}: matched layer beyond {face} "
            f"({', '.join(map(str, depths))}): {depth:.4g} m thick, {across:.2g} cells, "
            f"reflection {reflection:.2g} at a right angle; the fields in it are not physical"
        )
        if across < CELLS_ACROSS:
            note += (
                f"; with fewer than {CELLS_ACROSS:g} cells across, the mesh reflects more than "
                "that: make the layer thicker, or its cells smaller"
            )
        if note not in context.notes:
            context.notes.append(note)

    def constant(value: float) -> Any:
        return fem.Constant(context.mesh, default_scalar_type(value))

    place = ufl.SpatialCoordinate(context.mesh)
    stretch = []
    for axis in range(3):
        lost = None
        for side in range(2):
            if not kappa[side, axis]:
                continue
            start = constant((low, high)[side][axis])
            beyond = start - place[axis] if side == 0 else place[axis] - start
            part = (ufl.max_value(beyond, 0) / constant(thick[side, axis])) ** 2
            part = constant(kappa[side, axis]) * part
            lost = part if lost is None else lost + part
        stretch.append(ComplexPair(1.0, None if lost is None else -lost))
    return Layers(regions, tuple(stretch))


def inside_layers(context: FenicsxContext, setup: PhysicsSetup) -> Any:
    """Return 1 in the cells of the matched layers and 0 in the others; ``None`` without any."""
    from dolfinx import fem

    if not (regions := layers_of(setup)):
        return None
    inside = fem.Function(fem.functionspace(context.mesh, ("DG", 0)))
    for region in regions:
        inside.x.array[context.region_cells(region)] = 1.0
    return inside


def on_a_layer(context: FenicsxContext, setup: PhysicsSetup, name: Identifier) -> bool:
    """Whether some of the faces of a boundary are of a matched layer."""
    import numpy as np
    from dolfinx import mesh

    if not (regions := layers_of(setup)):
        return False
    topology = context.mesh.topology
    topology.create_connectivity(2, 3)
    facets = np.unique(context.boundary_facets([name]))
    cells = mesh.compute_incident_entities(topology, facets, 2, 3)
    layer = np.concatenate([context.region_cells(region) for region in regions])
    return bool(context.mesh.comm.allreduce(int(np.isin(cells, layer).sum())))


def _directions(
    context: FenicsxContext, setup: PhysicsSetup, regions: tuple[Identifier, ...]
) -> tuple[Any, Any, Any]:
    """Return where each cell of a layer lies, and the box of the other regions (m).

    The first is an array of flags by cell, side (below, above) and axis.
    """
    import numpy as np

    corners = _corners(context)
    layer = np.concatenate([context.region_cells(region) for region in regions])
    others = np.setdiff1d(np.arange(len(corners)), layer)
    low, high = _box(context, corners[others])
    if not np.isfinite(low).all():
        raise SimulationError(
            f"physics {setup.label}: every region is a matched layer; none is left for the wave"
        )
    slack = ALIGNED * float((high - low).max())
    outside = np.stack(
        [(corners <= low + slack).all(axis=1), (corners >= high - slack).all(axis=1)], axis=1
    )
    outside[others] = False
    for region in regions:
        beside = ~outside[context.region_cells(region)].any(axis=(1, 2))
        if context.mesh.comm.allreduce(int(beside.sum())):
            ends = " to ".join(f"({', '.join(f'{c:.4g}' for c in p)})" for p in (low, high))
            raise SimulationError(
                f"physics {setup.label}: the matched layer {region} is not all beyond the box "
                f"that holds the other regions, {ends} m: a layer goes outside it, with its "
                "faces along the axes"
            )
    return outside, low, high


def _check_faces(context: FenicsxContext, setup: PhysicsSetup) -> None:
    """Refuse on the faces of a layer what is written for a medium that is not stretched."""
    for condition in setup.boundary_conditions:
        kind = str(condition.type)
        if kind not in ("port", "surface_impedance"):
            continue
        for name in condition.boundaries:
            if on_a_layer(context, setup, name):
                raise SimulationError(
                    f"physics {setup.label}: boundary {name} has a {kind} on a matched layer; "
                    "the faces of a layer take perfect_electric_conductor, "
                    "perfect_magnetic_conductor or absorbing"
                )


def _check_medium(
    context: FenicsxContext, setup: PhysicsSetup, medium: Medium, stretched: Any
) -> None:
    """Refuse a medium that changes along a direction in which a layer stretches it."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    mesh = context.mesh
    space = fem.functionspace(mesh, ("DG", 0))

    def cellwise(values: Any) -> Any:
        found = fem.Function(space)
        found.x.array[:] = values
        return found

    # a region that follows a field has no value yet, and may give no number: never like the layer
    real, loss = (np.nan_to_num(cell_values(context, p), posinf=0) for p in medium.k_squared)
    square, permeability = np.hypot(real, loss), cell_values(context, medium.permeability)
    fields = []
    for values, size in ((real, square), (loss, square), (permeability, permeability)):
        largest = mesh.comm.allreduce(float(size.max(initial=0)), op=MPI.MAX)
        fields.append(cellwise(values / largest))
    normal = ufl.FacetNormal(mesh)("+")
    flags = [cellwise(stretched[:, axis].astype(float)) for axis in range(3)]
    crossed = sum(normal[i] ** 2 * ufl.max_value(flags[i]("+"), flags[i]("-")) for i in range(3))
    faces = ufl.Measure("dS", domain=mesh, metadata={"quadrature_degree": 0})
    jumps = sum((f("+") - f("-")) ** 2 for f in fields)
    total, area = (
        mesh.comm.allreduce(float(fem.assemble_scalar(context.form(form * faces))), op=MPI.SUM)
        for form in (jumps * crossed, crossed)
    )
    if total > UNIFORM**2 * area:
        raise SimulationError(
            f"physics {setup.label}: the medium of a matched layer changes along the direction in "
            "which the layer absorbs, and would reflect the wave: give the layer the material of "
            "the region beside it, the same through its thickness"
        )


def _wave_number(medium: Medium) -> Any:
    """Return the real part of ``k``, in 1/m."""
    import ufl

    real, loss = medium.k_squared
    return ufl.sqrt((ufl.sqrt(real**2 + loss**2) + real) / 2)


def _corners(context: FenicsxContext) -> Any:
    """Return the coordinates (m) of the nodes of each cell: cell, node, axis."""
    geometry = context.mesh.geometry
    return geometry.x[geometry.dofmaps[0]]


def _box(context: FenicsxContext, corners: Any) -> tuple[Any, Any]:
    """Return the lowest and highest coordinates of some cells, over every process."""
    import numpy as np
    from mpi4py import MPI

    points = corners.reshape(-1, 3)
    low, high = np.empty(3), np.empty(3)
    context.mesh.comm.Allreduce(points.min(axis=0, initial=np.inf), low, op=MPI.MIN)
    context.mesh.comm.Allreduce(points.max(axis=0, initial=-np.inf), high, op=MPI.MAX)
    return low, high


def _least(context: FenicsxContext, values: Any) -> float:
    import numpy as np
    from mpi4py import MPI

    return float(context.mesh.comm.allreduce(float(values.min(initial=np.inf)), op=MPI.MIN))


def _mean(context: FenicsxContext, values: Any) -> float:
    comm = context.mesh.comm
    return float(comm.allreduce(float(values.sum())) / comm.allreduce(len(values)))
