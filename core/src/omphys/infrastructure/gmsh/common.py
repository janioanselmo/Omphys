"""Steps shared by the Gmsh meshers: mesh settings, MPI-safe building and conversion to dolfinx.

Each source builds its geometry through a :class:`GmshPlan`: the same named
Gmsh model (physical groups for regions, boundaries and restricted
interfaces) feeds the solver (:func:`mesh_plan`, with dolfinx) and the
geometry preview (``omphys.infrastructure.gmsh.preview``, Gmsh only).

Interfaces between regions (ADR 0020) are found here, after distribution,
from the cell tags: the same code for every geometry source.

Gmsh, dolfinx, numpy and mpi4py are imported inside the functions
(infrastructure rule).
"""

from __future__ import annotations

import gc
import os
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any

from omphys.application.ports.documents import Location
from omphys.application.ports.preview import FaceSides
from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.application.use_cases.geometry_extent import Extent
from omphys.domain.geometry import CellShape
from omphys.domain.model import SimulationModel
from omphys.infrastructure.engine import engine_missing, start_engine
from omphys.infrastructure.gmsh.curved import curved_sides, raise_order
from omphys.infrastructure.gmsh.estimate import tell_cells
from omphys.infrastructure.gmsh.following import curved_shape
from omphys.infrastructure.gmsh.levels import level_sizes
from omphys.infrastructure.gmsh.locations import SOURCE
from omphys.infrastructure.gmsh.quality import safe_mesh_quality
from omphys.infrastructure.gmsh.refinement import apply_refinements
from omphys.infrastructure.gmsh.session import start_gmsh

CURVED_FACET_QUADRATURE = 6
"""Degree of the quadrature that measures curved facets (their area element is a root)."""

GEOMETRIC_ORDER: Location = ("mesh", "geometric_order")
"""Key path of the order of the cells' geometry."""


class MissingFileError(SimulationError):
    """The file of ``geometry.source`` is not there (yet): a script may still write it.

    Raised once the rest of the source was checked. The run stops; the validation does not
    count it as a problem of the model.
    """


@dataclass(frozen=True, slots=True)
class GmshPlan:
    """How to build a model's named geometry in Gmsh, checked and ready to run.

    Parameters
    ----------
    dimension : int
        Dimension of the regions (1, 2 or 3).
    build : callable
        ``build(gmsh, generate)``, called once Gmsh is initialised (on rank 0
        under MPI): adds the model, its entities and the physical groups of
        the regions, the outer boundaries and the restricted interfaces (the
        tags of :func:`model_tags`), applies the mesh settings and generates
        the mesh up to dimension ``generate`` (a mesh file is read as it is).
        Returns the report of how the source was mapped (RF-31).
    selectors : Mapping of str to Any, optional
        Selector of each restricted interface (``geometry.source.interfaces``),
        for the report.
    scale : float, optional
        Factor that takes the coordinates of the built mesh to metres (a mesh
        file in millimetres); 1 for sources built in metres.
    ready_made : bool, optional
        Whether ``build`` reads a mesh instead of generating one; its cells keep
        the order they have in the file.
    faces : callable, optional
        ``faces(gmsh)``, called after ``build``: the sides of shapes that hold each face of
        the geometry, for the preview. Only shapes combined by booleans have it.
    unused : Mapping of str to callable, optional
        ``add(gmsh)`` of each shape that no region uses, by name: adds it to the current
        model and returns its entities. ``build`` leaves them out; the preview shows them.
    extent : Extent, optional
        Where the geometry lies, when it is known without building it.
    """

    dimension: int
    build: Callable[[Any, int], dict[str, Any]]
    selectors: Mapping[str, Any] = field(default_factory=dict)
    scale: float = 1.0
    ready_made: bool = False
    faces: Callable[[Any], tuple[FaceSides, ...]] | None = None
    unused: Mapping[str, Callable[[Any], Any]] = field(default_factory=dict)
    extent: Extent | None = None


def build_mesh(gmsh: Any, plan: GmshPlan, model: SimulationModel) -> dict[str, Any]:
    """Build the plan and mesh it fully, with curved cells for ``mesh.geometric_order: 2``.

    With ``mesh.adaptive`` the cells are straight here, and
    :func:`~omphys.infrastructure.fenicsx.curved_sides.curve_cells` curves them.
    ``mesh.optimize`` acts on the straight cells, before their order is raised.
    The preview does not come here: it tessellates the geometry with straight
    cells whatever the order.

    Returns
    -------
    dict
        The report of the plan; on second-order meshes with ``geometric_order``
        and ``repaired_cells`` (:mod:`~omphys.infrastructure.gmsh.curved`).

    Raises
    ------
    SimulationError
        If the plan cannot be built or the curved cells are folded over.
    """
    report = plan.build(gmsh, plan.dimension)
    entities = [] if plan.ready_made else gmsh.model.getEntities(plan.dimension)
    if empty := [tag for _, tag in entities if not _has_cells(gmsh, plan.dimension, tag)]:
        # Seen in a sphere of 1000 km, with a warning of Gmsh only.
        msg = f"Gmsh made no cells in {len(empty)} of the {len(entities)} parts of the geometry"
        raise SimulationError(msg, SOURCE)
    if optimizable(plan) and model.mesh.optimize:
        optimize_cells(gmsh)
    if model.mesh.adaptive is not None and (curved := curved_sides(gmsh, plan.dimension)):
        report = {**report, "curved_sides": curved}  # ADR 0062
    if plan.ready_made or model.mesh.geometric_order == 1:
        return report
    if model.mesh.adaptive is not None:  # refined straight, and curved for each solution
        return {**report, "geometric_order": 2} if curved_sides(gmsh, plan.dimension) else report
    region_tags, _, _ = model_tags(model)
    repaired = raise_order(gmsh, plan.dimension, region_tags.values(), GEOMETRIC_ORDER)
    return {**report, "geometric_order": 2, "repaired_cells": repaired}


def _has_cells(gmsh: Any, dimension: int, tag: int) -> bool:
    return len(gmsh.model.mesh.getElementTypes(dimension, tag)) > 0


def optimizable(plan: GmshPlan) -> bool:
    """Whether ``mesh.optimize`` applies: to tetrahedra that Gmsh makes, not to those of a file."""
    return plan.dimension == 3 and not plan.ready_made


def optimize_cells(gmsh: Any) -> None:
    """Improve the worst tetrahedra with the Netgen optimiser that comes in Gmsh.

    It works on each volume and keeps its surface mesh, so the boundaries, the
    interfaces and the pairs of periodic sides do not change.

    Raises
    ------
    SimulationError
        If this Gmsh was built without Netgen.
    """
    require_netgen(gmsh)
    gmsh.model.mesh.optimize("Netgen")


def require_netgen(gmsh: Any) -> None:
    """Raise :class:`SimulationError` if this Gmsh was built without the Netgen optimiser."""
    if "Netgen" not in gmsh.option.getString("General.BuildOptions").split():
        msg = "this Gmsh was built without the Netgen optimiser: leave mesh.optimize out"
        raise SimulationError(msg, ("mesh", "optimize"))


def mesh_plan(plan: GmshPlan, model: SimulationModel) -> MeshedGeometry:
    """Build the plan on rank 0, mesh it fully and distribute it as a dolfinx mesh.

    The interfaces are not tagged yet (:func:`tag_interfaces`), and the
    coordinates are not scaled by ``plan.scale``. The cells' quality (RF-04) is
    measured on rank 0, before distribution.

    Raises
    ------
    SimulationError
        On every process, if the plan cannot be built, or if the engine is missing.
    """
    try:
        import gmsh
        from mpi4py import MPI

        start_engine()
    except (ImportError, OSError) as error:  # OSError: the wheel misses a system library
        raise engine_missing(error) from error

    comm = MPI.COMM_WORLD
    region_tags, boundary_tags, _ = model_tags(model)
    start_gmsh(gmsh)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        report = on_root(comm, lambda: build_mesh(gmsh, plan, model))
        quality = on_root(
            comm,
            lambda: safe_mesh_quality(
                gmsh,
                plan.dimension,
                region_tags,
                scale=plan.scale,
                optimized=model.mesh.optimize if optimizable(plan) else None,
            ),
        )
        meshed = to_dolfinx(gmsh, comm, plan.dimension, region_tags, boundary_tags, report)
        shape = (
            curved_shape(gmsh, comm, plan, meshed.handle.mesh)
            if model.mesh.adaptive is not None  # ADR 0062
            else None
        )
        return replace(meshed, quality=quality or {}, shape=shape)
    finally:
        gmsh.finalize()


def check_mesh_settings(model: SimulationModel) -> None:
    """Raise unless the mesh settings are supported.

    Raises
    ------
    SimulationError
        For hypercube cells.
    """
    if model.mesh.cell_shape is not CellShape.SIMPLEX:
        msg = "only simplex cells are supported for now"
        raise SimulationError(msg, ("mesh", "cell_shape"))


def apply_mesh_settings(gmsh: Any, model: SimulationModel, generate: int = 3) -> dict[str, Any]:
    """Pass ``mesh.max_size``, ``mesh.min_size`` (in m) and ``mesh.refinements`` to Gmsh.

    OpenCASCADE points (primitives and imported CAD files) carry no mesh size,
    so Gmsh gives each one a default of a tenth of the model's bounding-box
    diagonal and, with ``Mesh.MeshSizeFromPoints`` on, never meshes coarser
    than that: a ``max_size`` above it had no effect. When ``max_size`` is
    given, the point sizes are switched off, so the target size is
    ``max_size`` everywhere. Without it Gmsh's default (a tenth of the
    diagonal) stays, and ``min_size`` raises any size below it. Meshes finer
    than the default are unchanged by this.

    ``mesh.level`` (:mod:`~omphys.infrastructure.gmsh.levels`, ADR 0075) takes the place of
    both sizes; ``generate`` is the dimension the mesh will go up to.

    The refinements (:mod:`~omphys.infrastructure.gmsh.refinement`) need the
    physical groups of the regions and boundaries.

    Returns
    -------
    dict
        What to add to the source's report: ``level`` and ``refinements``, or nothing.

    Raises
    ------
    SimulationError
        If a refinement does not fit the geometry.
    """
    if model.mesh.max_size is not None:
        gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", model.mesh.max_size.meters)
    if model.mesh.min_size is not None:
        gmsh.option.setNumber("Mesh.CharacteristicLengthMin", model.mesh.min_size.meters)
    level = level_sizes(gmsh, model, generate)
    refined = apply_refinements(gmsh, model, level)
    tell_cells(gmsh, model)
    return {
        **({"level": level.report} if level is not None else {}),
        **({"refinements": refined} if refined else {}),
    }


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
    failure: tuple[str, Location] | None = None
    if comm.rank == 0:
        try:
            result = build()
        except SimulationError as error:
            failure = (str(error), error.location)
        except Exception as error:  # noqa: BLE001 - Gmsh raises plain Exception
            # Shared too: raised on rank 0 alone, it left the other ranks waiting
            # in the broadcast below for ever.
            failure = (f"Gmsh failed: {error}", ())
    failure = comm.bcast(failure, root=0)
    if failure is not None:
        raise SimulationError(*failure)
    shared: T | None = comm.bcast(result, root=0)
    return shared


def outer_boundary_names(model: SimulationModel) -> list[str]:
    """Names of the outer boundaries, in declaration order (interfaces left out)."""
    return [str(b.name) for b in model.geometry.boundaries if not b.is_interface]


def model_tags(model: SimulationModel) -> tuple[dict[str, int], dict[str, int], dict[str, int]]:
    """Physical tags of the regions, the outer boundaries and the interfaces of a model.

    Regions are numbered from 1, outer boundaries from 1 and interfaces after
    the outer boundaries (they share the facet tags).
    """
    geometry = model.geometry
    regions = {str(name): index for index, name in enumerate(geometry.region_names, start=1)}
    outer = outer_boundary_names(model)
    boundaries = {name: index for index, name in enumerate(outer, start=1)}
    interfaces = {
        str(name): index
        for index, name in enumerate(geometry.interface_names, start=len(outer) + 1)
    }
    return regions, boundaries, interfaces


_meshed = False
"""Whether this process has already made a dolfinx mesh (see :func:`free_earlier_meshes`)."""


def free_earlier_meshes() -> None:
    """Collect Python's cyclic garbage before a new mesh, at a point every process reaches.

    dolfinx and UFL objects of an earlier run in the same Python process (a sweep,
    a notebook, the tests) sit in reference cycles and hold its mesh, and with it
    several MPI communicators (7 to 28 per run, measured on the examples). MPICH
    has 2048 and reuses one only once every process has freed it; the collector
    runs at different moments on each. With none left dolfinx aborts in
    ``create_mesh`` or raises ``cannot create std::vector larger than max_size()``
    in ``locate_dofs_topological``. The first mesh of a process skips it (about
    0.2 s of CPU with the engine loaded).
    """
    global _meshed
    if _meshed:
        gc.collect()
    _meshed = True


SCOTCH_THREADS = "SCOTCH_PTHREAD_NUMBER"
"""Variable that tells SCOTCH how many threads to use in each process."""


def cell_partitioner() -> Any:
    """Partitioner of the cells of every distributed mesh: SCOTCH, with shared-facet ghosts.

    dolfinx takes ParMETIS first. On that path dolfinx 0.11 never completes the sends of
    ``compute_graph_edges_pcx``, and each mesh loses one MPI communicator on process 0
    (measured with MPICH 5): after about 2000 meshes in one Python process none is left, and
    dolfinx aborts. ParMETIS itself loses none; dolfinx 0.12 completes the sends
    (FEniCS/dolfinx#4328). SCOTCH does not take that path. A dolfinx built without SCOTCH
    keeps its own default.
    """
    from dolfinx import graph
    from dolfinx.mesh import GhostMode, create_cell_partitioner

    scotch = getattr(graph, "partitioner_scotch", None)
    if scotch is None:
        return create_cell_partitioner(GhostMode.shared_facet, 2)
    return create_cell_partitioner(scotch(), GhostMode.shared_facet, 2)


SMALL_SHAPE = 1e-5
"""Length of a shape, in m, below which OpenCASCADE may fail or lose it: it works to 1e-7 m."""


@contextmanager
def small_shapes_told(smallest: float) -> Iterator[None]:
    """Say that a shape is too small for OpenCASCADE, when the geometry cannot be built.

    Parameters
    ----------
    smallest : float
        The smallest length of the shapes, in m.

    Raises
    ------
    SimulationError
        In place of the error, if ``smallest`` is below :data:`SMALL_SHAPE`.
    """
    try:
        yield
    except Exception as error:
        if smallest >= SMALL_SHAPE:
            raise
        what, where = f"Gmsh failed: {error}", SOURCE
        if isinstance(error, SimulationError):
            what, where = str(error), error.location
        msg = (
            f"{what}; the smallest length of the shapes is {smallest:.3g} m, and shapes below "
            "about 1e-5 m may fail, because the CAD kernel takes points 1e-7 m apart as one: "
            "mesh the geometry elsewhere, in a larger unit, and give the file with its unit"
        )
        raise SimulationError(msg, where) from error


@contextmanager
def scaled_import(gmsh: Any, scale: float) -> Iterator[None]:
    """Import shapes at a scale, and only here: Gmsh keeps its options after it is finalized.

    The import applies a similarity, which keeps planes and cylinders what they are. Scaling
    the solids afterwards makes splines of them, whose volumes and areas Gmsh gives with errors
    of up to 1e-2.
    """
    gmsh.option.setNumber("Geometry.OCCScaling", scale)
    try:
        yield
    finally:
        gmsh.option.setNumber("Geometry.OCCScaling", 1.0)


@contextmanager
def single_threaded_scotch() -> Iterator[None]:
    """Partition with one SCOTCH thread per process, unless the user set :data:`SCOTCH_THREADS`.

    By default SCOTCH 7 starts one thread per processor in every MPI process: the partition
    then changes from one run to the next, and small meshes take many times longer. SCOTCH
    reads the variable at each partition; ``threadpoolctl`` does not reach its threads.
    """
    if SCOTCH_THREADS in os.environ:
        yield
        return
    os.environ[SCOTCH_THREADS] = "1"
    try:
        yield
    finally:
        os.environ.pop(SCOTCH_THREADS, None)


def to_dolfinx(
    gmsh: Any,
    comm: Any,
    dimension: int,
    region_tags: Mapping[str, int],
    boundary_tags: Mapping[str, int],
    report: Mapping[str, Any] | None = None,
) -> MeshedGeometry:
    """Distribute the Gmsh mesh of rank 0 as a dolfinx mesh with its tags.

    Cells are ghosted across shared facets (``GhostMode.shared_facet``, for
    every model: ADR 0020, answer 8), so that each facet between two
    processes has both of its cells on each of them; integrals over internal
    faces need it, and without it they lose those facets silently. The
    partitioner is :func:`cell_partitioner`.
    """
    free_earlier_meshes()
    from dolfinx.io import gmsh as gmshio

    partitioner = cell_partitioner() if comm.size > 1 else None
    with single_threaded_scotch():
        data = gmshio.model_to_mesh(gmsh.model, comm, 0, gdim=dimension, partitioner=partitioner)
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


def tag_interfaces(
    meshed: MeshedGeometry,
    model: SimulationModel,
    interface_tags: Mapping[str, int],
    selectors: Mapping[str, Any] | None = None,
) -> MeshedGeometry:
    """Tag the facets of each interface, on every process (ADR 0020).

    An interface takes the facets shared by a cell of each of its two regions.
    One named in ``selectors`` (``geometry.source.interfaces``) takes only
    those of them that the source marked with the interface's tag; a marked
    facet must still lie between the two regions. The facet tags are rebuilt
    with the outer boundaries and the interfaces, and the report gains
    ``interfaces``: regions, selector, facets and area (length in 2D).

    Parameters
    ----------
    meshed : MeshedGeometry
        The distributed mesh, in metres, with cell tags and facet tags.
    model : SimulationModel
        The model, for the two regions of each interface.
    interface_tags : Mapping of str to int
        Tag of each interface, as from :func:`model_tags`.
    selectors : Mapping of str to Any, optional
        Selector of each restricted interface, for the report.

    Returns
    -------
    MeshedGeometry
        The mesh with the new facet tags and ``interface_tags``.

    Raises
    ------
    SimulationError
        On every process, if an interface has no facet, a selected facet is
        not between its two regions, a facet is in two interfaces, or a facet
        between two cells has only one of them on its process.
    """
    if not interface_tags:
        return meshed
    import numpy as np
    from dolfinx.mesh import entities_to_geometry, exterior_facet_indices, meshtags
    from mpi4py import MPI

    selectors = selectors or {}
    data = meshed.handle
    mesh = data.mesh
    comm = mesh.comm
    topology = mesh.topology
    tdim = topology.dim
    topology.create_connectivity(tdim - 1, tdim)
    facet_map = topology.index_map(tdim - 1)
    owned = facet_map.size_local
    cell_map = topology.index_map(tdim)
    region = np.full(cell_map.size_local + cell_map.num_ghosts, -1, dtype=np.int64)
    region[data.cell_tags.indices] = data.cell_tags.values
    f2c = topology.connectivity(tdim - 1, tdim)
    offsets, links = f2c.offsets, f2c.array
    counts = np.diff(offsets)
    inner = np.flatnonzero(counts == 2).astype(np.int32)
    first_cell = region[links[offsets[inner]]]
    second_cell = region[links[offsets[inner] + 1]]
    problems: list[tuple[str, Location]] = []

    lonely = np.setdiff1d(np.flatnonzero(counts[:owned] == 1), exterior_facet_indices(topology))
    if lonely.size:
        msg = (
            f"{lonely.size} facet(s) between two cells have only one of them on process "
            f"{comm.rank}; the mesh must be ghosted across shared facets"
        )
        problems.append((msg, ()))
    if data.facet_tags is None:
        empty = np.zeros(0, dtype=np.int32)
        data = data._replace(facet_tags=meshtags(mesh, tdim - 1, empty, empty))
    region_tags = meshed.region_tags
    taken = np.zeros(owned + facet_map.num_ghosts, dtype=np.int64)
    chosen: dict[str, Any] = {}
    report: dict[str, Any] = {}
    for name, tag in interface_tags.items():
        first, second = model.geometry.boundary(name).sides or ("", "")
        where: Location = (
            (*SOURCE, "interfaces", name)
            if name in selectors
            else ("geometry", "interfaces", name)
        )
        a, b = region_tags[str(first)], region_tags[str(second)]
        between = inner[
            ((first_cell == a) & (second_cell == b)) | ((first_cell == b) & (second_cell == a))
        ]
        if name in selectors:
            marked = data.facet_tags.find(tag)
            stray = np.setdiff1d(marked[marked < owned], between)
            stray_count = comm.allreduce(int(stray.size), op=MPI.SUM)
            if stray_count:
                msg = (
                    f"interface {name}: {stray_count} facet(s) selected by "
                    f"geometry.source.interfaces.{name} are not between {first} and {second}"
                )
                problems.append((msg, where))
            facets = np.intersect1d(between, marked)
        else:
            facets = between
        mine = facets[facets < owned]
        count = comm.allreduce(int(mine.size), op=MPI.SUM)
        if not count:
            why = (
                "the selection in geometry.source.interfaces takes none"
                if name in selectors
                else "they share no facet"
            )
            msg = f"interface {name}: no facet between {first} and {second}; {why}"
            problems.append((msg, where))
        both = np.flatnonzero(taken[facets])
        clash = comm.allreduce(int(np.count_nonzero(facets[both] < owned)), op=MPI.SUM)
        if clash:
            others = sorted({_name_of(interface_tags, int(t)) for t in taken[facets[both]]})
            msg = (
                f"interface {name} shares {clash} facet(s) with interface(s) "
                f"{', '.join(others) or 'on another process'}; their selections must not overlap"
            )
            problems.append((msg, where))
        taken[facets] = tag
        chosen[name] = facets
        entry: dict[str, Any] = {"between": [str(first), str(second)]}
        if name in selectors:
            entry["selector"] = selectors[name]
        entry["facets"] = count
        if tdim > 1:
            key = "area_m2" if tdim == 3 else "length_m"
            entry[key] = comm.allreduce(_measure(mesh, tdim - 1, mine, entities_to_geometry))
        report[name] = entry

    everyone = [p for local in comm.allgather(problems) for p in local]
    if everyone:
        places = {place for _, place in everyone}
        raise SimulationError(
            "; ".join(dict.fromkeys(message for message, _ in everyone)),
            places.pop() if len(places) == 1 else (),
        )

    outer_values = np.array(list(meshed.boundary_tags.values()), dtype=np.int32)
    keep = np.isin(data.facet_tags.values, outer_values)
    indices = [data.facet_tags.indices[keep], *chosen.values()]
    values = [
        data.facet_tags.values[keep],
        *(np.full(len(f), interface_tags[n], dtype=np.int32) for n, f in chosen.items()),
    ]
    all_indices = np.concatenate(indices).astype(np.int32)
    all_values = np.concatenate(values).astype(np.int32)
    order = np.argsort(all_indices, kind="stable")
    tags = meshtags(mesh, tdim - 1, all_indices[order], all_values[order])
    return replace(
        meshed,
        handle=data._replace(facet_tags=tags),
        interface_tags=dict(interface_tags),
        report={**meshed.report, "interfaces": report},
    )


def _name_of(tags: Mapping[str, int], tag: int) -> str:
    return next((name for name, value in tags.items() if value == tag), str(tag))


def _measure(mesh: Any, dim: int, facets: Any, entities_to_geometry: Any) -> float:
    """Total length (``dim`` 1) or area (``dim`` 2) of interior facets, in m or m².

    Of this process' ``facets``; every process must call it.
    """
    import numpy as np

    if mesh.geometry.cmaps[0].degree > 1:
        return _curved_measure(mesh, facets)
    if not len(facets):
        return 0.0
    nodes = entities_to_geometry(mesh, dim, facets)
    points = mesh.geometry.x[nodes]
    if dim == 1:
        return float(np.linalg.norm(points[:, 1] - points[:, 0], axis=1).sum())
    cross = np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0])
    return float(0.5 * np.linalg.norm(cross, axis=1).sum())


def _curved_measure(mesh: Any, facets: Any) -> float:
    """Return this process' part of the area (length in 2D) of curved interior facets.

    Collective: the form is compiled on every process.
    """
    import numpy as np
    import ufl
    from dolfinx import default_scalar_type, fem

    entities = fem.compute_integration_domains(
        fem.IntegralType.interior_facet, mesh.topology, np.asarray(facets, dtype=np.int32)
    )
    metadata = {"quadrature_degree": CURVED_FACET_QUADRATURE}
    measure = ufl.Measure("dS", domain=mesh, subdomain_data=[(1, entities)], metadata=metadata)
    one = fem.Constant(mesh, default_scalar_type(1.0))
    return float(np.real(fem.assemble_scalar(fem.form(one("+") * measure(1)))))
