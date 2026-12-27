"""``mesh.optimize``: better tetrahedra inside, and the same surfaces around them.

The nodes on every boundary, interface and periodic side are those of the mesh without it, on
straight and curved cells, for shapes and an STL file; the sizes of a refinement are kept, and
``mesh.adaptive`` goes on from the optimised mesh. Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

from itertools import product
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.geometry import (
    AdaptiveRefinement,
    Boundary,
    Geometry,
    MeshBox,
    MeshRefinement,
    MeshSize,
    MeshSpec,
    Region,
    Space,
)
from omphys.domain.model import SimulationModel
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx.adaptive import refine_mesh
from omphys.infrastructure.fenicsx.curved_sides import follow_sides
from omphys.infrastructure.gmsh.common import optimize_cells
from omphys.infrastructure.gmsh.mesher import GmshMesher

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("gmsh")

PLATE: dict[str, Any] = {
    "shapes": {
        "low": {"primitive": "box", "size": ["100 mm", "100 mm", "5 mm"]},
        "high": {
            "primitive": "box",
            "size": ["100 mm", "100 mm", "20 mm"],
            "origin": ["0 mm", "0 mm", "5 mm"],
        },
    },
    "regions": {"inner": "low", "outer": "high"},
    "boundaries": {"skin": "high.zmax"},
}
"""A thin plate under a thicker one: some flat cells in the plate without ``optimize``."""

BALLS: dict[str, Any] = {
    "shapes": {
        "large": {"primitive": "sphere", "radius": "1 m"},
        "small": {"primitive": "sphere", "radius": "0.5 m"},
    },
    "regions": {"inner": "small", "outer": {"difference": ["large", "small"]}},
    "boundaries": {"skin": "large.outer"},
}


def _mesh(source: dict[str, Any], folder: Path = Path(), **settings: Any) -> MeshedGeometry:
    regions = tuple(source.get("regions", {"body": None}))
    names = [Boundary(Identifier("skin"))]
    if len(regions) == 2:
        names.append(Boundary(Identifier("joint"), sides=tuple(map(Identifier, regions))))
    geometry = Geometry(Space.SOLID, tuple(Region(Identifier(r)) for r in regions), tuple(names))
    model = SimulationModel.geometry_only(Identifier("part"), geometry, MeshSpec(**settings))
    return GmshMesher().mesh(model, source, folder)


def _facets(mesh: MeshedGeometry, tag: int) -> set[tuple[tuple[float, ...], ...]]:
    """Coordinates of the nodes of each facet with a tag, from every process."""
    from dolfinx.mesh import entities_to_geometry

    grid, tags = mesh.handle.mesh, mesh.handle.facet_tags
    grid.topology.create_connectivity(2, 3)
    grid.topology.create_connectivity(3, 2)
    nodes = entities_to_geometry(grid, 2, tags.find(tag))
    here = {tuple(sorted(tuple(x.round(12) + 0.0) for x in grid.geometry.x[f])) for f in nodes}
    return set().union(*grid.comm.allgather(here))


def _all_facets(mesh: MeshedGeometry) -> dict[str, set[tuple[tuple[float, ...], ...]]]:
    tags = {**mesh.boundary_tags, **mesh.interface_tags}
    return {name: _facets(mesh, tag) for name, tag in tags.items()}


@pytest.mark.parametrize(
    ("source", "size", "order"),
    [(PLATE, "10 mm", 1), (BALLS, "0.3 m", 1), (BALLS, "0.3 m", 2)],
)
def test_the_cells_improve_and_the_surfaces_stay(
    source: dict[str, Any], size: str, order: int
) -> None:
    settings = {"max_size": MeshSize.parse(size), "geometric_order": order}
    plain = _mesh(source, **settings)
    better = _mesh(source, **settings, optimize=True)
    again = _mesh(source, **settings, optimize=True)
    assert _all_facets(better) == _all_facets(plain)
    assert set(_all_facets(better)) == {"skin", "joint"}
    assert better.quality["sicn"]["p1"] > plain.quality["sicn"]["p1"]
    if order == 1:  # the bulge of a curved side limits the worst cell on order 2
        assert better.quality["sicn"]["min"] > plain.quality["sicn"]["min"]
    assert better.quality["inverted"] == 0
    assert (plain.quality["optimized"], better.quality["optimized"]) == (False, True)
    assert again.quality == better.quality  # the same mesh every time


def test_the_flat_cell_of_a_thin_plate_goes_away() -> None:
    size = MeshSize.parse("10 mm")
    assert _mesh(PLATE, max_size=size).quality["below_threshold"] > 0
    assert _mesh(PLATE, max_size=size, optimize=True).quality["below_threshold"] == 0


def test_the_size_of_a_refinement_is_kept() -> None:
    """In a zone inside the solid, which no surface tells the optimiser about."""
    import numpy as np
    from dolfinx.mesh import compute_midpoints
    from mpi4py import MPI

    def corner(value: str) -> tuple[Quantity, ...]:
        return (Quantity.parse(value),) * 3

    zone = MeshRefinement(
        Identifier("core"),
        MeshSize.parse("0.5 m"),
        box=MeshBox(corner("8 m"), corner("12 m")),
    )
    source = {"primitive": "box", "size": ["20 m"] * 3, "sides": {"skin": "zmin"}}
    inside = []
    for optimize in (False, True):
        mesh = _mesh(
            source, max_size=MeshSize.parse("4 m"), refinements=(zone,), optimize=optimize
        ).handle.mesh
        cells = np.arange(mesh.topology.index_map(3).size_local, dtype=np.int32)
        middle = compute_midpoints(mesh, 3, cells)
        here = int(np.all((middle > 8) & (middle < 12), axis=1).sum())
        inside.append(mesh.comm.allreduce(here, op=MPI.SUM))
    assert inside[0] > 1000
    assert inside[1] == pytest.approx(inside[0], rel=0.3)


def _cube_stl(path: Path) -> None:
    corners = list(product((0, 1), repeat=3))
    lines = ["solid cube"]
    for axis, side in product(range(3), (0, 1)):
        a, b, c, d = (p for p in corners if p[axis] == side)
        for triangle in ((a, b, d), (a, d, c)):
            points = triangle if (side == 1) == (axis != 1) else triangle[::-1]
            lines += ["facet normal 0 0 0", "outer loop"]
            lines += [f"vertex {x} {y} {z}" for x, y, z in points]
            lines += ["endloop", "endfacet"]
    path.write_text("\n".join([*lines, "endsolid cube"]), encoding="ascii")


def test_an_stl_surface(tmp_path: Path) -> None:
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    folder = Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))
    if comm.rank == 0:
        _cube_stl(folder / "cube.stl")
    comm.barrier()
    source = {"cad": "cube.stl", "unit": "m", "boundaries": {"skin": {"plane": {"z": "0 m"}}}}
    size = MeshSize.parse("0.15 m")
    plain, better = (_mesh(source, folder, max_size=size, optimize=o) for o in (False, True))
    assert _all_facets(better) == _all_facets(plain)
    assert better.quality["sicn"]["p1"] > plain.quality["sicn"]["p1"]


def test_an_adaptive_mesh_goes_on_from_it() -> None:
    """The first mesh still knows the curved side under each facet (ADR 0062)."""
    import numpy as np

    first = _mesh(
        BALLS,
        max_size=MeshSize.parse("0.35 m"),
        adaptive=AdaptiveRefinement(0.1),
        optimize=True,
    )
    with first.shape.projector(first.handle.mesh.comm) as projector:
        grid = first.handle.mesh
        cells = np.arange(grid.topology.index_map(3).size_local, dtype=np.int32)
        mesh = refine_mesh(first, cells)
        _, left = follow_sides(mesh, projector)
    assert mesh.cells > 4 * first.cells
    assert left == 0
    for name, radius in (("skin", 1.0), ("joint", 0.5)):
        nodes = [x for facet in _all_facets(mesh)[name] for x in facet]
        assert np.linalg.norm(nodes, axis=1) == pytest.approx(radius, abs=1e-9)


def test_a_gmsh_without_the_optimiser_is_refused() -> None:
    class Option:
        def getString(self, name: str) -> str:  # noqa: N802 - Gmsh's name
            return "64Bit OpenCASCADE"

    class Gmsh:
        option = Option()

    with pytest.raises(SimulationError, match="without the Netgen optimiser") as caught:
        optimize_cells(Gmsh())
    assert caught.value.location == ("mesh", "optimize")
