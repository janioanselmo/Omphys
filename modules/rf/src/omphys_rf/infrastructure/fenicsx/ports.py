r"""Ports of a rectangular guide in its TE10 mode, and the S-parameters (ADR 0072).

On a port the field is the TE10 mode, of width :math:`a` and height :math:`b`,

.. math::

    \mathbf{e} = \sqrt{\frac{2}{ab}} \sin\frac{\pi \xi}{a} \, \hat{\mathbf{v}}, \qquad
    \beta = \sqrt{k_0^2 \varepsilon' \mu_r - (\pi / a)^2},

coming in with the amplitude :math:`A` and going out with any other. For it
:math:`\mathbf{n} \times \mu_r^{-1} \nabla \times \mathbf{E} = j \beta \mu_r^{-1}
(\mathbf{E}_t - 2 A \mathbf{e})`, which adds to the weak form

.. math::

    \frac{j \beta}{\mu_r} \int \mathbf{E}_t \cdot \mathbf{v}_t \, ds
    = \frac{2 j \beta}{\mu_r} A \int \mathbf{e} \cdot \mathbf{v} \, ds .

The port also absorbs what is not TE10, as if it had the impedance of TE10: exactly the power
:math:`\frac{\beta}{2 \omega \mu_0 \mu_r} \int |\mathbf{E}_t - (\int \mathbf{E} \cdot
\mathbf{e}) \, \mathbf{e}|^2 ds`, which is reported, since the S-parameters are wrong by as much.

The rectangle, its sides and its normal are read from the faces of the mesh, and a face that is
not the whole section of a guide is refused. dolfinx is imported in the functions.
"""

from __future__ import annotations

import cmath
import math
from collections import Counter
from dataclasses import dataclass
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import PhysicsSetup
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys.infrastructure.fenicsx.complex_forms import ComplexPair
from omphys.infrastructure.fenicsx.context import StateQuantity
from omphys_rf.domain.constants import MU_0, surface_resistance
from omphys_rf.domain.electromagnetic_waves import names_followed, ports_of, walls_of
from omphys_rf.infrastructure.fenicsx.medium import Medium, cell_values

FLAT = 1e-6
"""Tolerance of the shape of a port, relative to its size."""
UNIFORM = 1e-9
"""Relative variation of a material that still counts as uniform."""
OTHER_MODES = 5e-3
"""Part of the incident power in other modes, at the ports, above which the run warns.

Measured on 2026-12-28 with an iris in a WR-90 guide at 10 GHz, moving the ports from 20 mm to
2 mm from it: for parts from 8e-4 to 0.17, S11 and S21 changed by 0.6 to 0.8 of the part.
"""
WALLS = 2e-3
"""Reflection of a port, from the losses of the walls around it, above which the run warns."""


@dataclass(frozen=True, slots=True)
class Rectangle:
    """A rectangle in space: a corner (m), unit vectors and lengths (m) of its sides.

    ``along`` is that of the longer side, of length ``width``; ``across`` that of the shorter,
    of length ``height``.
    """

    corner: Any
    along: Any
    across: Any
    width: float
    height: float


@dataclass(frozen=True, slots=True)
class Port:
    """A port and its mode.

    ``beta`` is the propagation constant (rad/m), ``permeability`` the relative one and
    ``amplitude`` that of the incident mode (V), zero on a port that only absorbs.
    """

    name: Identifier
    number: int
    shape: Rectangle
    beta: float
    permeability: float
    amplitude: float

    @property
    def admittance(self) -> float:
        """``beta / mu_r`` (rad/m), to which the power of a unit amplitude is proportional."""
        return self.beta / self.permeability

    def mode(self, context: FenicsxContext) -> Any:
        """Return the electric field of the mode, in 1/m, of unit norm on the section."""
        import ufl

        shape = self.shape
        corner, along = _constant(context, shape.corner), _constant(context, shape.along)
        across = _constant(context, shape.across * math.sqrt(2 / shape.width / shape.height))
        place = ufl.dot(ufl.SpatialCoordinate(context.mesh) - corner, along)
        return ufl.sin(math.pi / _constant(context, shape.width) * place) * across


def _constant(context: FenicsxContext, value: Any) -> Any:
    """Return a constant of the mesh, so that a sweep compiles the forms once."""
    import numpy as np
    from dolfinx import default_scalar_type, fem

    return fem.Constant(context.mesh, np.asarray(value, dtype=default_scalar_type))


def read_ports(context: FenicsxContext, setup: PhysicsSetup, medium: Medium) -> list[Port]:
    """Return the ports, from the mesh and the materials; leave a note on each.

    Raises
    ------
    SimulationError
        For a face that is not the section of a guide, a material that is not uniform and
        without losses there, or a frequency below the cut-off of TE10.
    """
    declared = ports_of(setup)
    if not declared:
        return []
    materials = [cell_values(context, e) for e in (medium.permeability, *_parts(medium))]
    walls = _edges(context, _conductors(setup))
    lossy = [
        (
            surface_resistance(medium.omega, wall.conductivity, wall.permeability),
            _edges(context, [wall.name]),
        )
        for wall in walls_of(setup)
    ]
    for _, edges in lossy:
        walls.update(edges)
    ports = []
    for given in declared:
        where = f"port {given.name}"
        try:
            shape = _rectangle(context, given.name, walls)
            _constant_beside(context, setup, given.name)
            permeability, k_squared, loss = _uniform(context, given.name, materials)
        except ValueError as error:
            raise SimulationError(f"physics {setup.label}: {where}: {error}") from error
        if loss > 0:
            raise SimulationError(
                f"physics {setup.label}: {where}: the material has losses there, and the mode of "
                "a port is that of a guide without them; put a length without losses at the port"
            )
        cut_off = math.pi / shape.width
        k = math.sqrt(k_squared)
        hertz = medium.omega / (2 * math.pi) / k  # frequency per rad/m in the material
        size = f"{shape.width * 1e3:.6g} mm x {shape.height * 1e3:.6g} mm"
        if k <= cut_off:
            raise SimulationError(
                f"physics {setup.label}: {where}: {k * hertz / 1e9:.6g} GHz is not above the "
                f"cut-off of TE10, {cut_off * hertz / 1e9:.6g} GHz, in its section of {size}: "
                "nothing propagates in the guide"
            )
        beta = math.sqrt(k_squared - cut_off**2)
        power = 0.0 if given.power is None else given.power
        amplitude = math.sqrt(2 * medium.omega * MU_0 * permeability * power / beta)
        ports.append(Port(given.name, given.number, shape, beta, permeability, amplitude))
        note = (
            f"physics {setup.label}: {where} ({given.number}): TE10 in {size}, cut-off "
            f"{cut_off * hertz / 1e9:.6g} GHz, beta {beta:.6g} rad/m, electric field along "
            f"({', '.join(f'{c:.4g}' for c in shape.across + 0.0)})"
        )
        second = min(2 * cut_off, math.pi / shape.height)
        if k > second:
            note += (
                f"; a second mode propagates above {second * hertz / 1e9:.6g} GHz, and the port "
                "partly reflects it"
            )
        rim = _rim(context, given.name)
        resistance = max((r for r, edges in lossy if rim & set(edges)), default=0.0)
        impedance = medium.omega * MU_0 * permeability / k
        mismatch = attenuation(shape, resistance, k, beta, impedance) / (math.sqrt(2) * beta)
        if mismatch > WALLS:
            note += (
                "; the mode is that of a guide without losses, and with those of the walls "
                f"around it the port may reflect up to {mismatch:.2g} of the amplitude"
            )
        context.notes.append(note)
    return ports


def attenuation(
    shape: Rectangle, resistance: float, k: float, beta: float, impedance: float
) -> float:
    """Return the attenuation of TE10 by walls of a surface resistance (ohm), in Np/m.

    To first order in the resistance; ``impedance`` (ohm) is that of the medium.
    """
    a, b = shape.width, shape.height
    return resistance * (2 * b * math.pi**2 + a**3 * k**2) / (a**3 * b * beta * k * impedance)


def _rim(context: FenicsxContext, name: Identifier) -> set[tuple[int, int]]:
    """Return the mesh edges around a face."""
    return {edge for edge, facets in _edges(context, [name]).items() if facets == 1}


def _parts(medium: Medium) -> tuple[Any, Any]:
    real, loss = medium.k_squared
    return real, loss


def _conductors(setup: PhysicsSetup) -> list[Identifier]:
    return [
        name
        for condition in setup.boundary_conditions
        if str(condition.type) == "perfect_electric_conductor"
        for name in condition.boundaries
    ]


def _owned_facets(context: FenicsxContext, boundaries: list[Identifier]) -> Any:
    """Facets of some boundaries owned by the process: every facet, once over the processes."""
    import numpy as np

    if not boundaries:
        return np.empty(0, dtype=np.int32)
    facets = np.unique(context.boundary_facets(boundaries))
    return facets[facets < context.mesh.topology.index_map(2).size_local]


def _edges(context: FenicsxContext, boundaries: list[Identifier]) -> Counter[tuple[int, int]]:
    """Edges of the facets of some boundaries over every process: how many facets have each.

    An edge is the pair of the global numbers of its vertices.
    """
    topology = context.mesh.topology
    for d, e in ((2, 1), (1, 0)):
        topology.create_connectivity(d, e)
    sides, ends = topology.connectivity(2, 1), topology.connectivity(1, 0)
    vertices = topology.index_map(0)
    found: Counter[tuple[int, int]] = Counter()
    for facet in _owned_facets(context, boundaries):
        for edge in sides.links(facet):
            a, b = sorted(int(v) for v in vertices.local_to_global(ends.links(edge)))
            found[a, b] += 1
    total: Counter[tuple[int, int]] = Counter()
    for part in context.mesh.comm.allgather(found):
        total.update(part)
    return total


def _rectangle(
    context: FenicsxContext, name: Identifier, walls: Counter[tuple[int, int]]
) -> Rectangle:
    """Return the rectangle a boundary is.

    Raises
    ------
    ValueError
        With the reason, if it is not the whole section of a guide with a dominant mode.
    """
    import numpy as np
    from dolfinx import fem, mesh
    from mpi4py import MPI

    comm = context.mesh.comm
    facets = _owned_facets(context, [name])
    context.mesh.topology.create_connectivity(2, 0)
    vertices = mesh.compute_incident_entities(context.mesh.topology, facets, 2, 0)
    context.mesh.topology.create_connectivity(0, 3)
    nodes = mesh.entities_to_geometry(context.mesh, 0, vertices).reshape(-1)
    points = np.concatenate(comm.allgather(context.mesh.geometry.x[nodes]))
    area = comm.allreduce(
        fem.assemble_scalar(context.form(_constant(context, 1.0) * context.ds([name]))),
        op=MPI.SUM,
    )
    center = points.mean(axis=0)
    size = float(np.linalg.norm(points - center, axis=1).max())
    _, _, axes = np.linalg.svd(points - center, full_matrices=False)
    if abs((points - center) @ axes[2]).max() > FLAT * size:
        raise ValueError("the face is not flat")

    flat = (points - center) @ axes[:2].T
    best = min(
        (_box(flat, direction) for direction in _hull_directions(flat)),
        key=lambda box: box[1][0] * box[1][1],
    )
    turn, lengths, low = best
    if abs(lengths[0] * lengths[1] - area) > FLAT * area:
        raise ValueError(
            f"the face is not one rectangle (its area is {area:.6g} m^2, that of the smallest "
            f"rectangle around it {lengths[0] * lengths[1]:.6g} m^2); only rectangular guides "
            "have ports"
        )
    long = int(lengths[1] > lengths[0])
    width, height = float(lengths[long]), float(lengths[1 - long])
    if width - height <= FLAT * width:
        raise ValueError(
            "the section is square, where TE10 and TE01 are one mode in two directions; only "
            "sections with a longer side have ports"
        )
    rim = _rim(context, name)
    if bare := len(rim - set(walls)):
        raise ValueError(
            f"{bare} of the {len(rim)} mesh edges around the face touch no "
            "perfect_electric_conductor or surface_impedance; a port is the whole section "
            "of a guide with metal on its four sides, so a symmetry plane cannot cut it"
        )
    sides = turn @ axes[:2]
    return Rectangle(center + low @ sides, sides[long], _pointing(sides[1 - long]), width, height)


def _hull_directions(points: Any) -> Any:
    """Return unit vectors of the sides of the convex hull of points of a plane."""
    import numpy as np

    ordered = [tuple(p) for p in np.unique(points, axis=0)]

    def half(sequence: Any) -> list[tuple[float, float]]:
        chain: list[tuple[float, float]] = []
        for x, y in sequence:
            while len(chain) > 1:
                (ax, ay), (bx, by) = chain[-2:]
                if (bx - ax) * (y - ay) - (by - ay) * (x - ax) > 0:
                    break
                chain.pop()
            chain.append((x, y))
        return chain

    hull = np.array(half(ordered)[:-1] + half(reversed(ordered)))
    steps = np.diff(hull, axis=0)
    lengths = np.linalg.norm(steps, axis=1)
    kept = lengths > FLAT * lengths.max()
    return steps[kept] / lengths[kept, None]


def _box(points: Any, direction: Any) -> tuple[Any, Any, Any]:
    """Return the axes, the lengths and the low corner of the box around points of a plane."""
    import numpy as np

    turn = np.array([direction, [-direction[1], direction[0]]])
    placed = points @ turn.T
    low = placed.min(axis=0)
    return turn, placed.max(axis=0) - low, low


def _cells_behind(context: FenicsxContext, name: Identifier) -> Any:
    """Return the cells of this process behind a face."""
    from dolfinx import mesh

    topology = context.mesh.topology
    topology.create_connectivity(2, 3)
    return mesh.compute_incident_entities(topology, _owned_facets(context, [name]), 2, 3)


def _constant_beside(context: FenicsxContext, setup: PhysicsSetup, name: Identifier) -> None:
    """Refuse a material that follows a field behind a face, collectively.

    Raises
    ------
    ValueError
        If a property there reads a field.
    """
    import numpy as np

    cells = _cells_behind(context, name)
    for region, names in names_followed(context.model, setup).items():
        behind = int(np.isin(cells, context.region_cells(region)).sum())
        if context.mesh.comm.allreduce(behind):
            raise ValueError(
                f"the material of region {region}, behind it, reads {', '.join(sorted(names))}, "
                "and the mode of a port is computed once, from a constant material; put a length "
                "of guide with a constant one at the port. Only the mesh tells which regions a "
                "port touches, so the validation cannot say it"
            )


def _uniform(context: FenicsxContext, name: Identifier, materials: list[Any]) -> list[float]:
    """Return the material values of the cells behind a face, the same in all of them.

    Raises
    ------
    ValueError
        If one of them varies along the face.
    """
    import numpy as np

    cells = _cells_behind(context, name)
    local = np.array([values[cells] for values in materials])
    gathered = np.concatenate(context.mesh.comm.allgather(local), axis=1)
    low, high = gathered.min(axis=1), gathered.max(axis=1)
    if (high - low > UNIFORM * np.abs(high)).any():
        raise ValueError(
            "the material is not the same over the face, and the mode of a port is that of a "
            "guide with one material"
        )
    return [float(value) for value in high]


def _pointing(axis: Any) -> Any:
    """Point a direction to the positive side of its largest component.

    Of components of the same size, the first in the order x, y, z counts.
    """
    import numpy as np

    size = np.abs(axis)
    first = int(np.flatnonzero(size > size.max() - FLAT)[0])
    return axis if axis[first] > 0 else -axis


def port_forms(
    context: FenicsxContext, ports: list[Port], u: Any, v: Any
) -> tuple[ComplexPair, ComplexPair]:
    """Return what the ports add to the bilinear and to the linear form.

    Parameters
    ----------
    context : FenicsxContext
        The context of the physics.
    ports : list of Port
        From :func:`read_ports`.
    u : Any or None
        Trial function; ``None`` where only the linear form is wanted.
    v : Any
        Test function.
    """
    import ufl

    normal = ufl.FacetNormal(context.mesh)
    left, right = ComplexPair(), ComplexPair()
    for port in ports:
        ds = context.ds([port.name])
        if u is not None:
            tangential = ufl.inner(ufl.cross(normal, u), ufl.cross(normal, v))
            left += ComplexPair(None, _constant(context, port.admittance) * tangential * ds)
        elif port.amplitude:
            drive = _constant(context, 2 * port.admittance * port.amplitude)
            right += ComplexPair(None, drive * ufl.inner(port.mode(context), v) * ds)
    return left, right


def port_quantities(
    context: FenicsxContext, setup: PhysicsSetup, ports: list[Port], real: Any, imag: Any
) -> list[StateQuantity]:
    """Return the S-parameters of the excited port and the power of the other modes.

    ``s_<i><j>_real``, ``_imag``, ``_modulus``, ``_db`` and ``_phase`` (rad): the wave going out
    of port ``i`` over the one coming in at port ``j``, both at the faces of the ports and of
    amplitudes whose square is the power. ``port_<i>_other_modes``: the power that port ``i``
    absorbs in other modes, over the incident one.
    """
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    excited = next((port for port in ports if port.amplitude), None)
    if excited is None:
        return []
    normal = ufl.FacetNormal(context.mesh)

    def integral(expression: Any, port: Port) -> float:
        form = context.form(expression * context.ds([port.name]))
        return float(context.mesh.comm.allreduce(fem.assemble_scalar(form), op=MPI.SUM))

    found: list[StateQuantity] = []
    spilled = 0.0
    for port in ports:
        mode = port.mode(context)
        amplitude = complex(*(integral(ufl.inner(part, mode), port) for part in (real, imag)))
        ratio = math.sqrt(port.admittance / excited.admittance) / excited.amplitude
        s = amplitude * ratio - (1 if port is excited else 0)
        rest = 0.0
        for part, size in ((real, amplitude.real), (imag, amplitude.imag)):
            other = ufl.cross(normal, part - _constant(context, size) * mode)
            rest += integral(ufl.inner(other, other), port) * ratio**2
        spilled += rest
        label = f"s_{port.number}{excited.number}"
        size = abs(s)
        values = [("real", "1", s.real), ("imag", "1", s.imag), ("modulus", "1", size)]
        if size > 0:
            values += [("db", "dB", 20 * math.log10(size)), ("phase", "rad", cmath.phase(s))]
        found += [StateQuantity(f"{label}_{what}", None, unit, v) for what, unit, v in values]
        found.append(StateQuantity(f"port_{port.number}_other_modes", None, "1", rest))
    if spilled > OTHER_MODES:
        context.notes.append(
            f"physics {setup.label}: {spilled:.2g} of the incident power reaches the ports in "
            f"modes other than TE10, more than {OTHER_MODES:g}: the S-parameters are wrong by "
            "about as much; move the ports away from the discontinuities, or check whether a "
            "second mode propagates"
        )
    return found
