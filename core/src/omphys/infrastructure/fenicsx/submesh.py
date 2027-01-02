"""A physics on part of the regions: the sub-mesh of those regions and its checks (ADR 0025).

A physics whose ``regions`` leave some region out is solved on a sub-mesh of
its regions (option S3). :class:`SubMeshView` builds it with
``dolfinx.mesh.create_submesh`` from the **owned and ghost** cells of the
regions (a sub-mesh of the owned cells alone has no ghost layer, and an
interior-facet integral on it fails under MPI), carries the cell and facet
tags over with ``dolfinx.mesh.transfer_meshtags_to_submesh`` (the regions,
outer boundaries and interfaces keep their numbers) and offers it as a
:class:`~omphys.application.ports.simulation.MeshedGeometry` whose handle
holds the sub-mesh and its tags. A
:class:`~omphys.infrastructure.fenicsx.context.FenicsxContext` built on it is
an ordinary context: the formulation builds its spaces, measures and
conditions on the sub-mesh and never learns that it is one.

The view also measures, on the parent mesh and on every process with global
sums, what the physics' boundary is made of:

- the **cut**: interior faces of the model between a cell of the regions and a
  cell outside, not in a declared interface. They are exterior faces of the
  sub-mesh without a tag, so the formulation gives them its natural condition
  (zero normal flux); their area is reported (ADR 0025, answer 2);
- each **one-sided interface** (one side in the regions) and its area: an
  outer face for the physics (answer 4);
- for each outer boundary, the part of its area on the regions: a condition
  may name a boundary only if all of it touches them (answer 3, rule V1).

dolfinx, ufl, numpy and mpi4py are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.model import FaceRole, SimulationModel
from omphys.domain.physics import PhysicsSetup
from omphys.domain.shared import Identifier

__all__ = ["SubMeshData", "SubMeshView", "check_condition_boundaries", "format_area"]

#: Relative area below which a boundary counts as entirely on (or off) the regions.
AREA_TOLERANCE = 1e-9

#: Unit of an "area" in 1D, where faces are points and the area counts them.
FACE_COUNT_UNIT = "faces"


def format_area(value: float, unit: str) -> str:
    """Write an area with its unit, or a face count in 1D.

    Parameters
    ----------
    value : float
        The area (m^2 or m per metre of depth), or the number of faces in 1D.
    unit : str
        Its unit; :data:`FACE_COUNT_UNIT` for a count.

    Returns
    -------
    str
        ``"0.25 m^2"``, or ``"1 face"`` / ``"0 faces"`` for a count.
    """
    if unit == FACE_COUNT_UNIT:
        count = round(value)
        return f"{count} face" if count == 1 else f"{count} faces"
    return f"{value:.6g} {unit}"


@dataclass(slots=True)
class SubMeshData:
    """What a :class:`~omphys.infrastructure.fenicsx.context.FenicsxContext` reads of a mesh.

    The same three attributes as dolfinx's ``MeshData``, plus the view they come from.

    Parameters
    ----------
    mesh : dolfinx.mesh.Mesh
        The sub-mesh.
    cell_tags, facet_tags : dolfinx.mesh.MeshTags
        The parent's tags carried over to the sub-mesh.
    view : SubMeshView
        The view, for the backend (outputs, probes, reports).
    """

    mesh: Any
    cell_tags: Any
    facet_tags: Any
    view: SubMeshView


class SubMeshView:
    """The sub-mesh of some regions of a parent mesh, with its tags and boundary measures.

    Collective: every MPI process must build it. Build one per distinct set of
    regions and run (two physics on the same regions share it, and so do the
    steps of a study, whose fields then live on the same mesh).

    Parameters
    ----------
    model : SimulationModel
        The validated model.
    parent : MeshedGeometry
        The whole mesh; its handle is a dolfinx ``MeshData``.
    regions : sequence of Identifier
        The regions, in the model's order; not every region of the model.

    Raises
    ------
    SimulationError
        If the regions have no cell.
    """

    def __init__(
        self, model: SimulationModel, parent: MeshedGeometry, regions: Sequence[Identifier]
    ) -> None:
        import numpy as np
        from dolfinx import mesh as dmesh
        from mpi4py import MPI

        self.model = model
        self.parent = parent
        self.regions = tuple(regions)
        data = parent.handle
        mesh = data.mesh
        topology = mesh.topology
        tdim = topology.dim
        topology.create_connectivity(tdim, tdim - 1)
        topology.create_connectivity(tdim - 1, tdim)
        topology.create_connectivity(tdim - 1, 0)
        tags = [int(parent.region_tags[str(r)]) for r in self.regions]
        cell_map = topology.index_map(tdim)
        local = cell_map.size_local + cell_map.num_ghosts
        inside = np.zeros(local, dtype=bool)
        inside[data.cell_tags.indices[np.isin(data.cell_tags.values, tags)]] = True
        self.inside = inside
        """Whether each local parent cell (owned and ghost) is in the regions."""
        self.cells = int(mesh.comm.allreduce(int(inside[: cell_map.size_local].sum()), MPI.SUM))
        """Cells of the regions, over every process."""
        if self.cells == 0:
            msg = f"regions {', '.join(map(str, self.regions))} have no cell in the mesh"
            raise SimulationError(msg)
        entities = np.flatnonzero(inside).astype(np.int32)  # owned and ghost (MPI, ADR 0025)
        submesh, cell_to_parent, vertex_to_parent, _ = dmesh.create_submesh(mesh, tdim, entities)
        sub = submesh.topology
        sub.create_connectivity(tdim, tdim - 1)
        sub.create_connectivity(tdim - 1, tdim)
        self.submesh = submesh
        self.cell_map = cell_to_parent
        """dolfinx ``EntityMap`` from the sub-mesh cells to the parent's."""
        self.vertex_map = vertex_to_parent
        """dolfinx ``EntityMap`` from the sub-mesh vertices to the parent's."""
        sub_cells = sub.index_map(tdim).size_local + sub.index_map(tdim).num_ghosts
        self.parent_cells = np.asarray(
            cell_to_parent.sub_topology_to_topology(np.arange(sub_cells, dtype=np.int32), False),
            dtype=np.int32,
        )
        """The parent cell of each local sub-mesh cell (owned and ghost)."""
        cell_tags = dmesh.transfer_meshtags_to_submesh(
            data.cell_tags, submesh, vertex_to_parent, cell_to_parent
        )
        facet_tags = dmesh.transfer_meshtags_to_submesh(
            data.facet_tags, submesh, vertex_to_parent, cell_to_parent
        )
        vertices = submesh.topology.index_map(0).size_global
        self.meshed = MeshedGeometry(
            SubMeshData(submesh, cell_tags, facet_tags, self),
            parent.region_tags,
            parent.boundary_tags,
            self.cells,
            int(vertices),
            parent.report,
            parent.interface_tags,
            parent.base_dir,
        )
        """The sub-mesh as a meshed geometry: a context built on it formulates there."""
        self.cut_area = self._cut_area()
        """Area of the cut: faces between the regions and the others in no declared interface."""
        self.one_sided: dict[str, tuple[str, float]] = {}
        """Each interface with one side in the regions: that side and the interface's area."""
        for name in model.geometry.interface_names:
            sides = model.geometry.boundary(name).sides
            assert sides is not None
            inner = [s for s in sides if s in self.regions]
            if len(inner) == 1 and str(name) in parent.interface_tags:
                self.one_sided[str(name)] = (str(inner[0]), self._interface_area(name))
        self.outer: dict[str, tuple[float, float]] = {}
        """Each outer boundary: its area on the regions and its whole area."""
        for name in model.geometry.boundary_names:
            if str(name) in parent.boundary_tags:
                self.outer[str(name)] = self._outer_areas(name)

    # ------------------------------------------------------------------ queries

    @property
    def axisymmetric(self) -> bool:
        """Whether areas carry the weight ``2 pi r`` (2D axisymmetric models)."""
        from omphys.domain.geometry import Space

        return self.model.geometry.space is Space.AXISYMMETRIC

    def touches(self, name: Identifier | str) -> bool:
        """Whether an outer boundary has some of its area on the regions."""
        on, _ = self.outer.get(str(name), (0.0, 0.0))
        return on > 0.0

    def outer_faces(self) -> tuple[Identifier, ...]:
        """Outer faces of the physics, in model order: outer boundaries, one-sided interfaces.

        The boundaries a formulation's reports (``heat_flow``) cover on the sub-mesh.
        """
        found = [b for b in self.model.geometry.boundary_names if self.touches(b)]
        found.extend(Identifier(name) for name in self.one_sided)
        return tuple(found)

    def report(self, setup: PhysicsSetup, unknowns: int, unit: str) -> dict[str, Any]:
        """Manifest entry of a physics solved on this view (ADR 0025, section 4).

        Parameters
        ----------
        setup : PhysicsSetup
            The physics.
        unknowns : int
            Its degrees of freedom (all processes).
        unit : str
            Unit of the areas (``m^2``, ``m`` per metre of depth in 2D, ``faces`` in
            1D, where an "area" is a count of point faces).
        """
        return {
            "physics": str(setup.label),
            "regions": [str(r) for r in self.regions],
            "cells": self.cells,
            "unknowns": unknowns,
            "cut_area": self.cut_area,
            "area_unit": unit,
            "one_sided_interfaces": {
                name: {"side": side, "area": area} for name, (side, area) in self.one_sided.items()
            },
        }

    def summary(self, setup: PhysicsSetup, unit: str) -> str:
        """One line for ``omphys run``: the regions, the cells and the cut area."""
        regions = ", ".join(map(str, self.regions))
        text = (
            f"physics {setup.label} on regions {regions} only ({self.cells} cells); cut faces "
            f"{format_area(self.cut_area, unit)}, insulated"
        )
        if self.one_sided:
            text += "; one-sided interfaces " + ", ".join(
                f"{name} {format_area(area, unit)} (side {side})"
                for name, (side, area) in self.one_sided.items()
            )
        return text

    # ------------------------------------------------------------------ measures

    def _weight(self) -> Any:
        """``2 pi r`` on axisymmetric models, else 1, as a UFL expression on the parent."""
        import math

        import ufl

        if not self.axisymmetric:
            return 1.0
        return 2 * math.pi * ufl.SpatialCoordinate(self.parent.handle.mesh)[0]

    def _cut_area(self) -> float:
        """Area of interior faces between the regions and the others, off declared interfaces."""
        import numpy as np
        from dolfinx import fem

        data = self.parent.handle
        topology = data.mesh.topology
        tdim = topology.dim
        facet_map = topology.index_map(tdim - 1)
        connectivity = topology.connectivity(tdim - 1, tdim)
        offsets = np.asarray(connectivity.offsets)
        owned = np.arange(facet_map.size_local, dtype=np.int32)
        interior = owned[np.diff(offsets)[: facet_map.size_local] == 2]
        links = np.asarray(connectivity.array)
        first = self.inside[links[offsets[interior]]]
        second = self.inside[links[offsets[interior] + 1]]
        cut = interior[first != second]
        declared = [
            data.facet_tags.find(int(tag)) for tag in self.parent.interface_tags.values()
        ] or [np.array([], dtype=np.int32)]
        cut = np.setdiff1d(cut, np.concatenate(declared)).astype(np.int32)
        entities = fem.compute_integration_domains(fem.IntegralType.interior_facet, topology, cut)
        return self._integrate("dS", [(1, entities)])

    def _interface_area(self, name: Identifier) -> float:
        """Area of an interface (its owned facets, summed over the processes)."""
        from dolfinx import fem

        data = self.parent.handle
        facets = data.facet_tags.find(int(self.parent.interface_tags[str(name)]))
        topology = data.mesh.topology
        entities = fem.compute_integration_domains(
            fem.IntegralType.interior_facet, topology, facets
        )
        return self._integrate("dS", [(1, entities)])

    def _outer_areas(self, name: Identifier) -> tuple[float, float]:
        """Area of an outer boundary on the regions, and its whole area (unweighted)."""
        import numpy as np
        from dolfinx import fem

        data = self.parent.handle
        topology = data.mesh.topology
        facets = data.facet_tags.find(int(self.parent.boundary_tags[str(name)]))
        entities = fem.compute_integration_domains(
            fem.IntegralType.exterior_facet, topology, facets
        )
        pairs = np.asarray(entities, dtype=np.int32).reshape(-1, 2)
        on = pairs[self.inside[pairs[:, 0]]]
        off = pairs[~self.inside[pairs[:, 0]]]
        data_ = [(1, on.ravel().copy()), (2, off.ravel().copy())]
        inside = self._integrate("ds", data_, ids=(1,), weighted=False)
        outside = self._integrate("ds", data_, ids=(2,), weighted=False)
        return inside, inside + outside

    def _integrate(
        self,
        kind: str,
        data: list[tuple[int, Any]],
        ids: tuple[int, ...] = (1,),
        *,
        weighted: bool = True,
    ) -> float:
        """``∫ 1`` (weighted by ``2 pi r`` if asked and axisymmetric) over facets, globally."""
        import ufl
        from dolfinx import default_scalar_type, fem
        from mpi4py import MPI

        mesh = self.parent.handle.mesh
        measure = ufl.Measure(kind, domain=mesh, subdomain_data=data)(ids)
        one = fem.Constant(mesh, default_scalar_type(1.0))
        weight = self._weight() if weighted else 1.0
        integrand = one * weight
        if kind == "dS":
            integrand = one("+") * (weight("+") if not isinstance(weight, float) else weight)
        local = fem.assemble_scalar(fem.form(integrand * measure))
        return float(mesh.comm.allreduce(float(local), op=MPI.SUM))


def check_condition_boundaries(
    model: SimulationModel, setup: PhysicsSetup, view: SubMeshView
) -> None:
    """Check that the outer boundaries conditions and integrals name lie on its regions (V1).

    Answer 3 of ADR 0025: a boundary only part of which touches the regions is
    an error, with the fraction found (the user restricts it with a selector or
    splits it). Interfaces are checked by the model (rule 1). Every process
    takes the same decision (the areas are global sums).

    Raises
    ------
    SimulationError
        For the first boundary off, or partly off, the regions.
    """
    regions = ", ".join(map(str, view.regions))
    problems = []
    integrals = [i for i in model.boundary_integrals_of(setup) if i.side is None]
    for name in _named([*setup.boundary_conditions, *integrals]):
        if model.face_role(setup, name) is not FaceRole.OUTER or str(name) not in view.outer:
            continue
        on, whole = view.outer[str(name)]
        if whole <= 0.0 or on >= whole * (1 - AREA_TOLERANCE):
            continue
        if on <= whole * AREA_TOLERANCE:
            problems.append(f"boundary {name} does not touch its regions ({regions})")
            continue
        problems.append(
            f"boundary {name} touches its regions ({regions}) on only {100 * on / whole:.4g} % "
            "of its area; a condition or an integral applies to a whole boundary: restrict it "
            "with a selector in geometry.source or split it"
        )
    if problems:
        msg = f"physics {setup.label}: " + "; ".join(problems)
        raise SimulationError(msg)


def _named(conditions: Iterable[Any]) -> list[Identifier]:
    """Boundaries named by some conditions, in order, without repeats."""
    names: list[Identifier] = []
    for condition in conditions:
        names.extend(b for b in condition.boundaries if b not in names)
    return names
