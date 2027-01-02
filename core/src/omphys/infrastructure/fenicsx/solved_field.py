"""What a run keeps of each solved field for the rules about its result (ADR 0086).

:class:`SeenValues` follows the range of a field at every instant that is written: a minimum and
a maximum over its nodal values and one reduction, which cost nothing beside writing them.
:class:`Measures` are averages over the body (:class:`~omphys.domain.physics.FieldMeasures`),
worked out with numpy from the corners of the cells, with no form to compile, and only if a rule
asks. :func:`result_notes` calls the rules of a physics.

dolfinx is imported inside the functions.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, Any

from omphys.domain.geometry import Space
from omphys.domain.physics import CoarseCells, PhysicsSetup, SolvedField
from omphys.domain.study import Step
from omphys.infrastructure.fenicsx.velocity_measures import cell_divergences, crossing

if TYPE_CHECKING:
    from omphys.application.ports import MeshedGeometry
    from omphys.domain.model import SimulationModel


class SeenValues:
    """The range of a field over the instants written, and its functions at the last one."""

    def __init__(self) -> None:
        self.functions: list[Any] = []
        """The field at the last instant: one function, or one for each part of a broken field."""
        self.parents: list[Any] = [None]
        """For each function, the parent of each of its cells in the whole mesh, or ``None``."""
        self.low = math.inf
        self.high = -math.inf
        self.spread = 0.0
        self.start: tuple[float, float] | None = None

    def add(self, functions: Sequence[Any]) -> None:
        """Take the values of an instant. Collective."""
        import numpy as np
        from mpi4py import MPI

        self.functions = list(functions)
        size = functions[0].function_space.dofmap.index_map_bs
        found = np.full(2 * size, -np.inf)  # the largest of -u and of u, by component
        for function in functions:
            dofmap = function.function_space.dofmap
            values = function.x.array[: dofmap.index_map.size_local * size].reshape(-1, size)
            if len(values):
                found[:size] = np.maximum(found[:size], -values.real.min(axis=0))
                found[size:] = np.maximum(found[size:], values.real.max(axis=0))
        functions[0].function_space.mesh.comm.Allreduce(MPI.IN_PLACE, found, op=MPI.MAX)
        low, high = float(-found[:size].max()), float(found[size:].max())
        self.low, self.high = min(self.low, low), max(self.high, high)
        self.spread = max(self.spread, float((found[:size] + found[size:]).max()))
        if self.start is None:
            self.start = low, high


class Measures:
    """Averages of a field and the size of its body (``FieldMeasures``).

    Every method is collective, and works out its numbers once.

    Parameters
    ----------
    seen : SeenValues
        The field.
    meshed : MeshedGeometry
        The mesh the physics was solved on, with its tags.
    axisymmetric : bool
        Whether the volumes and areas are those of a body of revolution.
    regions : sequence of str
        The regions of the physics.
    """

    def __init__(
        self,
        seen: SeenValues,
        meshed: MeshedGeometry,
        axisymmetric: bool,
        regions: Sequence[str],
    ) -> None:
        self._seen = seen
        self._meshed = meshed
        self._mesh = meshed.handle.mesh
        self._axisymmetric = axisymmetric
        self._regions = tuple(regions)
        self._areas: dict[str | None, float] = {}

    def length(self) -> float:
        """Longest side of the box that holds the body, in m."""
        import numpy as np
        from mpi4py import MPI

        x = self._mesh.geometry.x
        ends = np.full(6, -np.inf)
        if len(x):
            ends[:3], ends[3:] = -x.min(axis=0), x.max(axis=0)
        self._mesh.comm.Allreduce(MPI.IN_PLACE, ends, op=MPI.MAX)
        return float((ends[:3] + ends[3:]).max())

    def volume(self) -> float:
        """Volume of the body, in m^3 (m^2 in a plane model, m in 1D)."""
        return self._sum(sum(float(part.volumes.sum()) for part in self._parts))

    def area(self, boundary: str | None = None) -> float:
        """Area of a boundary or interface around the field, or of all its surface, in m^2."""
        if boundary not in self._areas:
            self._areas[boundary] = self._sum(self._local_area(boundary))
        return self._areas[boundary]

    def mean_magnitude(self) -> float:
        """Mean over the volume of the magnitude of the field, in its SI unit."""
        import numpy as np

        total = sum(
            float(part.volumes @ np.linalg.norm(part.values, axis=1)) for part in self._parts
        )
        volume = self.volume()
        return self._sum(total) / volume if volume > 0 else 0.0

    def strains(self) -> Mapping[str, float]:
        """Root mean square of the symmetric gradient of a vector field, by region."""
        import numpy as np
        from mpi4py import MPI

        tags = [self._meshed.region_tags[name] for name in self._regions]
        found = np.zeros((2, len(tags)))
        for part in self._parts:
            size = part.gradients.shape[2]
            if part.gradients.shape[1] != size:  # not a vector of the space
                return {}
            strain = (part.gradients + part.gradients.transpose(0, 2, 1)) / 2
            squares = part.volumes * (strain**2).sum(axis=(1, 2))
            for column, tag in enumerate(tags):
                inside = part.tags == tag
                found[:, column] += squares[inside].sum(), part.volumes[inside].sum()
        self._mesh.comm.Allreduce(MPI.IN_PLACE, found, op=MPI.SUM)
        return {
            name: math.sqrt(square / volume)
            for name, square, volume in zip(self._regions, *found.tolist(), strict=True)
            if volume > 0
        }

    def crossing(self, boundary: str) -> tuple[float, float]:
        """Return what a velocity carries in and out through an outer boundary (the protocol)."""
        import numpy as np
        from mpi4py import MPI

        found = np.zeros(2)
        tags = {**self._meshed.boundary_tags, **self._meshed.interface_tags}
        if boundary in tags and self._seen.parents == [None]:
            facets = self._meshed.handle.facet_tags.find(tags[boundary])
            found[:] = crossing(self._seen.functions[0], facets, self._axisymmetric)
        self._mesh.comm.Allreduce(MPI.IN_PLACE, found, op=MPI.SUM)
        return float(found[0]), float(found[1])

    def coarse_cells(self, diffusivity: float, limit: float) -> CoarseCells | None:
        """Cells where a velocity that should have no divergence has too much (the protocol)."""
        import numpy as np
        from mpi4py import MPI

        comm, dim = self._mesh.comm, self._mesh.geometry.dim
        parts = [
            cell_divergences(function, tags, self._axisymmetric)
            for function, tags in zip(self._seen.functions, self._tags, strict=True)
        ]
        volumes, sizes, squares, divergences, tags = (
            np.concatenate(column) for column in list(zip(*parts, strict=True))[:5]
        )
        middles = np.concatenate([part[5] for part in parts])
        volume = self._sum(volumes.sum())
        speed = math.sqrt(self._sum(volumes @ squares) / volume) if volume > 0 else 0.0
        if speed == 0.0:
            return None
        carried = np.sqrt(np.sqrt(squares) * sizes / diffusivity)
        coarse = sizes * np.sqrt(divergences) * carried > limit * speed
        weights = volumes * coarse
        numbers = [self._meshed.region_tags[name] for name in self._regions]
        found = np.array(
            [
                weights.sum(),
                weights @ sizes,
                *(weights @ middles),
                *(weights[tags == number].sum() for number in numbers),
            ]
        )
        comm.Allreduce(MPI.IN_PLACE, found, op=MPI.SUM)
        total = float(found[0])
        if total <= 0:
            return None
        centre, by_region = found[2 : 2 + dim] / total, found[2 + dim :]
        nearest: tuple[float, tuple[float, ...]] = (math.inf, ())
        if coarse.any():
            distances = np.linalg.norm(middles[coarse] - centre, axis=1)
            index = int(distances.argmin())
            nearest = float(distances[index]), tuple(middles[coarse][index].tolist())
        place = min(comm.allgather(nearest))[1]
        region = self._regions[int(by_region.argmax())]
        return CoarseCells(total / volume, region, place, float(found[1]) / total)

    @cached_property
    def _tags(self) -> list[Any]:
        """The region tag of each cell of each function, ghosts included."""
        import numpy as np

        tags = self._meshed.handle.cell_tags
        cells = self._mesh.topology.index_map(self._mesh.topology.dim)
        regions = np.full(cells.size_local + cells.num_ghosts, -1, dtype=np.int64)
        regions[tags.indices] = tags.values
        return [regions if parents is None else regions[parents] for parents in self._seen.parents]

    @cached_property
    def _parts(self) -> list[_Part]:
        """The field at the middle of the cells of this process, for each of its functions."""
        return [
            _at_middles(function, tags, self._weights)
            for function, tags in zip(self._seen.functions, self._tags, strict=True)
        ]

    def _weights(self, points: Any) -> Any:
        """Return what the size of a cell or facet with its middle at ``points`` is times."""
        import numpy as np

        return 2 * np.pi * points[:, 0] if self._axisymmetric else np.ones(len(points))

    def _local_area(self, boundary: str | None) -> float:
        """Return the area of the facets of this process on an outer boundary."""
        import numpy as np
        from dolfinx import mesh as dmesh

        topology = self._mesh.topology
        dim = topology.dim - 1
        topology.create_connectivity(dim, dim + 1)
        facets = dmesh.exterior_facet_indices(topology)
        if boundary is not None:
            tags = {**self._meshed.boundary_tags, **self._meshed.interface_tags}
            if boundary not in tags:  # none of it on the mesh of this physics
                return 0.0
            facets = np.intersect1d(facets, self._meshed.handle.facet_tags.find(tags[boundary]))
        if not len(facets):
            return 0.0
        topology.create_connectivity(dim + 1, dim)
        nodes = dmesh.entities_to_geometry(self._mesh, dim, facets.astype(np.int32))
        corners = self._mesh.geometry.x[nodes]
        if dim == 0:
            sizes = np.ones(len(corners))
        elif dim == 1:
            sizes = np.linalg.norm(corners[:, 1] - corners[:, 0], axis=1)
        else:  # half the product of the diagonals; of a triangle, of two of its sides
            four = corners.shape[1] == 4
            one = corners[:, 3] - corners[:, 0] if four else corners[:, 1] - corners[:, 0]
            other = corners[:, 2] - corners[:, 1] if four else corners[:, 2] - corners[:, 0]
            sizes = np.linalg.norm(np.cross(one, other), axis=1) / 2
        return float(sizes @ self._weights(corners.mean(axis=1)))

    def _sum(self, value: float) -> float:
        """Add a number of each process."""
        return float(self._mesh.comm.allreduce(value))


@dataclass(frozen=True, slots=True)
class _Part:
    """A function at the middle of the cells that this process owns."""

    values: Any
    """The field, by cell and component."""
    gradients: Any
    """Its derivatives, by cell, component and coordinate."""
    volumes: Any
    """The volume of each cell."""
    tags: Any
    """The region tag of each cell."""


def _at_middles(function: Any, tags: Any, weights: Callable[[Any], Any]) -> _Part:
    """Evaluate a Lagrange function at the middle of its cells, taken as straight."""
    import basix
    import numpy as np

    space = function.function_space
    mesh, dofmap = space.mesh, space.dofmap
    dim = mesh.topology.dim
    owned = mesh.topology.index_map(dim).size_local
    kind = mesh.basix_cell()
    middle = basix.geometry(kind).mean(axis=0, keepdims=True)
    linear = basix.create_element(basix.ElementFamily.P, kind, 1)
    shapes = linear.tabulate(1, middle)[:, 0, :, 0]
    corners = mesh.geometry.x[mesh.geometry.dofmaps[0][:owned, : shapes.shape[1]]]
    jacobian = np.einsum("cni,jn->cij", corners[:, :, : mesh.geometry.dim], shapes[1:])
    points = np.einsum("cni,n->ci", corners, shapes[0])
    size = float(basix.cell.volume(kind)) if owned else 0.0
    volumes = size * np.abs(np.linalg.det(jacobian)) * weights(points)
    basis = space.ufl_element().basix_element.tabulate(1, middle)[:, 0, :, 0]
    block = dofmap.index_map_bs
    nodal = function.x.array.real.reshape(-1, block)[dofmap.list[:owned]]
    values = np.einsum("cnk,n->ck", nodal, basis[0])
    slopes = np.einsum("cnk,jn->ckj", nodal, basis[1:])
    gradients = np.einsum("ckj,cji->cki", slopes, np.linalg.inv(jacobian))
    return _Part(values, gradients, volumes, tags[:owned])


def result_notes(
    model: SimulationModel,
    meshed: MeshedGeometry,
    setup: PhysicsSetup,
    step: Step,
    name: str,
    seen: SeenValues,
) -> list[str]:
    """Return what the rules of a physics say of a field it solved, with its label. Collective."""
    rules = setup.interface.result_rules
    if not rules or seen.start is None:
        return []
    axisymmetric = model.geometry.space is Space.AXISYMMETRIC
    measures = Measures(seen, meshed, axisymmetric, [str(r) for r in model.regions_of(setup)])
    solved = SolvedField(name, seen.low, seen.high, seen.spread, seen.start, measures)
    return [
        f"physics {setup.label}: {text}"
        for rule in rules
        for text in rule(model, setup, step, solved)
    ]
