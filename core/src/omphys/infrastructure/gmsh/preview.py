"""``GeometryPreviewer`` adapter: the solver's named Gmsh geometry, tessellated without dolfinx.

The geometry is built by the same plan as for a run
(:class:`~omphys.infrastructure.gmsh.common.GmshPlan`), so the regions, the
outer boundaries and the restricted interfaces are the same physical groups;
only the mesh stops at the surfaces (3D) or the regions (1D, 2D), and nothing
is handed to dolfinx (ADR 0036 §6). An interface without a selector takes, as
in the solver, every facet between its two regions: here the faces (2D:
edges; 1D: points) of the geometry next to one entity of each region.

A mesh file (``source.mesh``) is already meshed: its outer facets and the
facets between regions are found from the cells, as the solver finds them.

For shapes combined by booleans the preview also lists the sides that hold each face
(ADR 0066), those that no boundary names included. A shape that no region uses is shown too,
without a region: it is built in a Gmsh model of its own, so it changes nothing in the others.

Gmsh is imported inside the functions (infrastructure rule); neither MPI nor
dolfinx is needed.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from itertools import combinations
from pathlib import Path
from typing import Any

from omphys.application.ports.preview import NO_TAG, GeometryPreview
from omphys.application.ports.simulation import SimulationError
from omphys.domain.geometry import MeshLevel, MeshSpec
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.common import GmshPlan, build_mesh, model_tags
from omphys.infrastructure.gmsh.estimate import estimate_cells, estimate_facets
from omphys.infrastructure.gmsh.mesher import builder_for
from omphys.infrastructure.gmsh.meshfile import GmshMeshFileReader
from omphys.infrastructure.gmsh.quality import mesh_quality
from omphys.infrastructure.gmsh.session import start_gmsh
from omphys.infrastructure.gmsh.stl import GmshStlMesher

_NODES = {15: (1, 1), 1: (2, 2), 2: (3, 3), 4: (4, 4), 8: (3, 2), 9: (6, 3), 11: (10, 4)}
"""Nodes and vertices of Gmsh's simplex element types: point, line, triangle and tetrahedron,
then the second-order line, triangle and tetrahedron (their vertices come first)."""

MOST_FACETS = 300_000
"""Most triangles that the shape is drawn with, estimated before they are made."""

_Cell = tuple[tuple[int, ...], int, int, int, int, int]
"""Gmsh node tags, entity dimension, entity tag, region, boundary and interface tags."""


def gmsh_missing(error: ImportError | OSError) -> SimulationError:
    """Turn a failed import of Gmsh (or of a system library it loads) into a message."""
    name = (error.name if isinstance(error, ImportError) else None) or str(error)
    return SimulationError(
        f"the geometry preview needs Gmsh ({name} is not installed); "
        'install it with `pip install "gmsh<5"` or conda (environment.yml)'
    )


class GmshPreviewer:
    """Build a model's geometry as the solver does and tessellate it with its names."""

    def preview(
        self,
        model: SimulationModel,
        source: Mapping[str, Any] | None,
        base_dir: Path,
        *,
        full_mesh: bool = False,
    ) -> GeometryPreview:
        """Tessellate the geometry of ``source`` with the solver's names.

        With ``full_mesh`` the cells are those that a run would have (in 3D, their facets on the
        faces), and the report has their number and quality.

        Raises
        ------
        SimulationError
            If the source is invalid or cannot be built (the same messages as
            a run), or Gmsh is missing.
        """
        builder = builder_for(source)
        plan = builder.plan(model, source, base_dir)
        try:
            import gmsh
        except (ImportError, OSError) as error:  # OSError: the wheel misses a system library
            raise gmsh_missing(error) from error
        start_gmsh(gmsh)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            if full_mesh:
                report = _full_mesh(gmsh, model, plan)
            else:
                light = SimulationModel.geometry_only(
                    model.name, model.geometry, MeshSpec(level=MeshLevel.COARSE)
                )
                report = _tessellate(
                    gmsh,
                    model,
                    plan,
                    lambda: builder.plan(light, source, base_dir),
                    again=isinstance(builder, GmshStlMesher),
                )
            if isinstance(builder, GmshMeshFileReader):
                cells = _mesh_cells(gmsh, model, plan)
            else:
                cells = _geometry_cells(gmsh, model, plan)
            return _preview(gmsh, model, plan, cells, report)
        finally:
            gmsh.finalize()


def _full_mesh(gmsh: Any, model: SimulationModel, plan: GmshPlan) -> dict[str, Any]:
    """Mesh the geometry as a run does; return its report with ``mesh``: the cells and quality."""
    try:
        report = build_mesh(gmsh, plan, model)
    except SimulationError:
        raise
    except Exception as error:
        msg = f"Gmsh failed: {error}"
        raise SimulationError(msg) from error
    region_tags, _, _ = model_tags(model)
    regions = _groups(gmsh, plan.dimension, region_tags.values())
    cells = sum(
        len(tags)
        for tag in regions
        for tags in gmsh.model.mesh.getElements(plan.dimension, tag)[1]
    )
    quality = mesh_quality(gmsh, plan.dimension, region_tags, scale=plan.scale)
    return {**report, "mesh": {"cells": cells, "quality": quality}}


def _tessellate(
    gmsh: Any,
    model: SimulationModel,
    plan: GmshPlan,
    light: Callable[[], GmshPlan],
    *,
    again: bool,
) -> dict[str, Any]:
    """Mesh the faces (1D, 2D: the regions) and return the report of the source.

    With the sizes of the model where they are given by hand, once the cells are estimated: a
    size typed in the wrong unit would fill the memory. Above :data:`MOST_FACETS`, as with a
    level, the ``light`` plan draws the shape. The report has ``estimated_cells``, about how
    many cells a run would have. ``again`` builds the geometry anew to mesh it, which an STL
    file needs for its own messages.
    """
    top = min(plan.dimension, 2)
    level = model.mesh.level is not None
    if plan.ready_made:
        return plan.build(gmsh, top)
    if level and not model.mesh.refinements:
        return light().build(gmsh, top)
    drawn = light() if level else plan
    report = drawn.build(gmsh, 0)
    cells = estimate_cells(gmsh, model)
    if not level and estimate_facets(gmsh, model) > MOST_FACETS:
        drawn, again = light(), True
    if again or level:
        gmsh.clear()
        report = drawn.build(gmsh, top)
    else:
        gmsh.model.mesh.generate(top)
    return {**report, "estimated_cells": cells}


def _groups(gmsh: Any, dim: int, tags: Iterable[int]) -> dict[int, int]:
    """Physical tag of each entity of dimension ``dim`` in a group whose tag is in ``tags``."""
    wanted = set(tags)
    owner: dict[int, int] = {}
    for group_dim, tag in gmsh.model.getPhysicalGroups(dim):
        if group_dim == dim and tag in wanted:
            for entity in gmsh.model.getEntitiesForPhysicalGroup(dim, tag):
                owner[int(entity)] = int(tag)
    return owner


def _pairs(model: SimulationModel, restricted: Iterable[str]) -> dict[frozenset[int], int]:
    """Tag of each interface without a selector, by the tags of its two regions."""
    region_tags, _, interface_tags = model_tags(model)
    skip = set(restricted)
    pairs: dict[frozenset[int], int] = {}
    for name, tag in interface_tags.items():
        if name in skip:
            continue
        first, second = model.geometry.boundary(name).sides or ("", "")
        pairs[frozenset((region_tags[str(first)], region_tags[str(second)]))] = tag
    return pairs


def _elements(gmsh: Any, dim: int, tag: int) -> list[tuple[int, ...]]:
    """Node tags of the vertices of the simplices of an entity (second-order ones too)."""
    found: list[tuple[int, ...]] = []
    types, _, nodes = gmsh.model.mesh.getElements(dim, tag)
    for kind, flat in zip(types, nodes, strict=True):
        if int(kind) not in _NODES:
            continue
        size, vertices = _NODES[int(kind)]
        values = [int(n) for n in flat]
        found.extend(tuple(values[i : i + vertices]) for i in range(0, len(values), size))
    return found


def _geometry_cells(gmsh: Any, model: SimulationModel, plan: GmshPlan) -> list[_Cell]:
    """Cells of a built geometry, on its entities: the regions (1D, 2D) and their facets."""
    tdim = plan.dimension
    region_tags, boundary_tags, interface_tags = model_tags(model)
    region_of = _groups(gmsh, tdim, region_tags.values())
    boundary_of = _groups(gmsh, tdim - 1, boundary_tags.values())
    interface_of = _groups(gmsh, tdim - 1, interface_tags.values())
    pairs = _pairs(model, plan.selectors)
    cells: list[_Cell] = []
    if tdim <= 2:
        for _, tag in gmsh.model.getEntities(tdim):
            region = region_of.get(int(tag), NO_TAG)
            for nodes in _elements(gmsh, tdim, tag):
                cells.append((nodes, tdim, int(tag), region, NO_TAG, NO_TAG))
    for _, tag in gmsh.model.getEntities(tdim - 1):
        entity = int(tag)
        up = gmsh.model.getAdjacencies(tdim - 1, entity)[0]
        regions = {region_of[int(u)] for u in up if int(u) in region_of}
        if not regions:
            continue  # a face of no region (e.g. inside a solid that no region takes)
        interface = interface_of.get(entity, NO_TAG)
        if interface == NO_TAG and len(up) == 2:
            interface = pairs.get(frozenset(regions), NO_TAG)
        boundary = boundary_of.get(entity, NO_TAG)
        if len(up) == 2 and len(regions) == 1 and boundary == interface == NO_TAG:
            continue  # between two entities of one region: inside it, as for the solver
        for nodes in _elements(gmsh, tdim - 1, entity):
            cells.append((nodes, tdim - 1, entity, min(regions), boundary, interface))
    return cells


def _mesh_cells(gmsh: Any, model: SimulationModel, plan: GmshPlan) -> list[_Cell]:
    """Cells of a mesh file: its regions' cells (1D, 2D), outer facets and facets between regions.

    A facet is outer when one cell has it, and between regions when its two
    cells are in different regions; the boundary and interface groups name
    the facets that are elements of their entities.
    """
    tdim = plan.dimension
    region_tags, boundary_tags, interface_tags = model_tags(model)
    region_of = _groups(gmsh, tdim, region_tags.values())
    named: dict[tuple[int, ...], tuple[int, int]] = {}
    for kind_tags in (boundary_tags, interface_tags):
        for entity, tag in _groups(gmsh, tdim - 1, kind_tags.values()).items():
            for nodes in _elements(gmsh, tdim - 1, entity):
                named[tuple(sorted(nodes))] = (entity, tag)
    boundary_values = set(boundary_tags.values())
    pairs = _pairs(model, plan.selectors)
    cells: list[_Cell] = []
    sides: dict[tuple[int, ...], list[int]] = {}
    for entity, region in region_of.items():
        for nodes in _elements(gmsh, tdim, entity):
            if tdim <= 2:
                cells.append((nodes, tdim, entity, region, NO_TAG, NO_TAG))
            for facet in combinations(sorted(nodes), tdim):
                sides.setdefault(facet, []).append(region)
    for facet, regions in sides.items():
        entity, tag = named.get(facet, (NO_TAG, NO_TAG))
        outer = len(regions) == 1
        if not outer and regions[0] == regions[1] and tag == NO_TAG:
            continue  # inside a region
        boundary = tag if tag in boundary_values else NO_TAG
        interface = tag if tag != NO_TAG and tag not in boundary_values else NO_TAG
        if interface == NO_TAG and not outer:
            interface = pairs.get(frozenset(regions), NO_TAG)
        cells.append((facet, tdim - 1, entity, min(regions), boundary, interface))
    return cells


def _vertices(gmsh: Any, scale: float) -> dict[int, tuple[float, float, float]]:
    """Coordinates of the nodes of the current model, in m, by tag."""
    tags, coordinates, _ = gmsh.model.mesh.getNodes()
    flat = [float(c) * scale for c in coordinates]
    return {int(t): (flat[3 * i], flat[3 * i + 1], flat[3 * i + 2]) for i, t in enumerate(tags)}


def _add_unused(
    gmsh: Any,
    plan: GmshPlan,
    cells: list[_Cell],
    vertices: dict[int, tuple[float, float, float]],
) -> dict[str, tuple[int, ...]]:
    """Append to ``cells`` and ``vertices`` each shape that no region uses; return its entities.

    Each one is built and meshed in a model of its own. Its nodes and its entities are
    numbered after those already there.
    """
    top = min(plan.dimension, 2)
    current = str(gmsh.model.getCurrent())
    entities: dict[str, tuple[int, ...]] = {}
    last = max((c[2] for c in cells if c[1] == top), default=0)
    for name, add in plan.unused.items():
        gmsh.model.add(f"{current} (unused {name})")
        add(gmsh)
        gmsh.model.occ.synchronize()
        gmsh.model.mesh.generate(top)
        after = max(vertices, default=0)
        own = _vertices(gmsh, plan.scale)
        vertices.update({after + tag: point for tag, point in own.items()})
        tags = []
        for _, tag in gmsh.model.getEntities(top):
            last += 1
            tags.append(last)
            for nodes in _elements(gmsh, top, tag):
                moved = tuple(after + n for n in nodes)
                cells.append((moved, top, last, NO_TAG, NO_TAG, NO_TAG))
        entities[name] = tuple(tags)
        gmsh.model.remove()
        gmsh.model.setCurrent(current)
    return entities


def _preview(
    gmsh: Any,
    model: SimulationModel,
    plan: GmshPlan,
    cells: list[_Cell],
    report: Mapping[str, Any],
) -> GeometryPreview:
    """Gather the points of the cells, numbered from 0, and the cell data."""
    faces = plan.faces(gmsh) if plan.faces is not None else ()
    vertices = _vertices(gmsh, plan.scale)
    unused = _add_unused(gmsh, plan, cells, vertices)
    index: dict[int, int] = {}
    points: list[tuple[float, float, float]] = []
    connectivity: list[tuple[int, ...]] = []
    for nodes, *_ in cells:
        local = []
        for node in nodes:
            if node not in index:
                index[node] = len(points)
                points.append(vertices[node])
            local.append(index[node])
        connectivity.append(tuple(local))
    region_tags, boundary_tags, interface_tags = model_tags(model)
    return GeometryPreview(
        dimension=plan.dimension,
        points=tuple(points),
        cells=tuple(connectivity),
        cell_dimension=tuple(c[1] for c in cells),
        entity=tuple(c[2] for c in cells),
        region=tuple(c[3] for c in cells),
        boundary=tuple(c[4] for c in cells),
        interface=tuple(c[5] for c in cells),
        region_tags=region_tags,
        boundary_tags=boundary_tags,
        interface_tags=interface_tags,
        report=dict(report),
        faces=faces,
        unused=unused,
    )
