"""Steps shared by the Gmsh meshers: mesh settings, MPI-safe building and conversion to dolfinx.

Gmsh, dolfinx and mpi4py are imported inside the functions (infrastructure rule).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.geometry import CellShape
from omphys.domain.model import SimulationModel


def check_mesh_settings(model: SimulationModel) -> None:
    """Raise unless the mesh settings are supported (simplex cells, geometric order 1).

    Raises
    ------
    SimulationError
        For hypercube cells or curved (order 2) geometry.
    """
    if model.mesh.cell_shape is not CellShape.SIMPLEX:
        msg = "only simplex cells are supported for now"
        raise SimulationError(msg)
    if model.mesh.geometric_order != 1:
        msg = "only geometric_order 1 is supported for now"
        raise SimulationError(msg)


def apply_mesh_settings(gmsh: Any, model: SimulationModel) -> None:
    """Pass ``mesh.max_size`` and ``mesh.min_size`` (in m) to Gmsh.

    OpenCASCADE points (primitives and imported CAD files) carry no mesh size,
    so Gmsh gives each one a default of a tenth of the model's bounding-box
    diagonal and, with ``Mesh.MeshSizeFromPoints`` on, never meshes coarser
    than that: a ``max_size`` above it had no effect. When ``max_size`` is
    given, the point sizes are switched off, so the target size is
    ``max_size`` everywhere. Without it Gmsh's default (a tenth of the
    diagonal) stays, and ``min_size`` raises any size below it. Meshes finer
    than the default are unchanged by this.
    """
    if model.mesh.max_size is not None:
        gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", model.mesh.max_size.meters)
    if model.mesh.min_size is not None:
        gmsh.option.setNumber("Mesh.CharacteristicLengthMin", model.mesh.min_size.meters)


def on_root[T](comm: Any, build: Callable[[], T]) -> T | None:
    """Run ``build`` on rank 0 and share its outcome, so that every process fails together.

    Returns
    -------
    T or None
        The result on rank 0 (broadcast to every rank); ``None`` if it returned ``None``.

    Raises
    ------
    SimulationError
        On every rank, if ``build`` raised it on rank 0.
    """
    result: T | None = None
    message: str | None = None
    if comm.rank == 0:
        try:
            result = build()
        except SimulationError as error:
            message = str(error)
    message = comm.bcast(message, root=0)
    if message is not None:
        raise SimulationError(message)
    shared: T | None = comm.bcast(result, root=0)
    return shared


def to_dolfinx(
    gmsh: Any,
    comm: Any,
    dimension: int,
    region_tags: Mapping[str, int],
    boundary_tags: Mapping[str, int],
    report: Mapping[str, Any] | None = None,
) -> MeshedGeometry:
    """Distribute the Gmsh mesh of rank 0 as a dolfinx mesh with its tags."""
    from dolfinx.io import gmsh as gmshio

    data = gmshio.model_to_mesh(gmsh.model, comm, 0, gdim=dimension)
    topology = data.mesh.topology
    topology.create_entities(0)
    return MeshedGeometry(
        handle=data,
        region_tags=dict(region_tags),
        boundary_tags=dict(boundary_tags),
        cells=topology.index_map(dimension).size_global,
        vertices=topology.index_map(0).size_global,
        report=dict(report or {}),
    )
