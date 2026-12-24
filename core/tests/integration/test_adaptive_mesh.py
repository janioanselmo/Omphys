"""Names, sizes and quality of refined meshes (ADR 0062): a wrong region is worse than an error.

Meshes are refined several times around a point that lies on an interface, and
each region, boundary and interface is compared with the entities found again
from their coordinates. Serial and ``mpirun -n 2``, where the partition must cut
the refined part too.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.geometry import Boundary, Geometry, MeshSize, MeshSpec, Region, Space
from omphys.domain.model import SimulationModel
from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx.adaptive import (
    _check_measures,
    _measures,
    mark_cells,
    refine_mesh,
    refined_quality,
)
from omphys.infrastructure.gmsh.mesher import GmshMesher

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("gmsh")

I = Identifier  # noqa: E741
ROUNDS = 6


def _two_blocks(dimension: int, size: float) -> MeshedGeometry:
    """Blocks ``a`` (x < 0.5) and ``b`` of the unit square or cube, joined at x = 0.5."""
    space, kind = {2: (Space.PLANE, "rectangle"), 3: (Space.SOLID, "box")}[dimension]
    lengths = ["0.5 m"] + ["1 m"] * (dimension - 1)
    ends = "z" if dimension == 3 else "y"
    source = {
        "shapes": {
            "one": {"primitive": kind, "size": lengths},
            "two": {
                "primitive": kind,
                "size": lengths,
                "origin": ["0.5 m"] + ["0 m"] * (dimension - 1),
            },
        },
        "regions": {"a": "one", "b": "two"},
        "boundaries": {
            "left": "one.xmin",
            "right": "two.xmax",
            "low": [f"one.{ends}min", f"two.{ends}min"],
        },
    }
    geometry = Geometry(
        space,
        (Region(I("a")), Region(I("b"))),
        (
            Boundary(I("left")),
            Boundary(I("right")),
            Boundary(I("low")),
            Boundary(I("joint"), sides=(I("a"), I("b"))),
        ),
    )
    model = SimulationModel.geometry_only(
        I("blocks"), geometry, MeshSpec(max_size=MeshSize.parse(f"{size} m"))
    )
    return GmshMesher().mesh(model, source, Path())


def _near(meshed: MeshedGeometry, point: Any, count: int) -> Any:
    """Mark about ``count`` cells of the whole mesh, the nearest to ``point``."""
    import numpy as np

    mesh = meshed.handle.mesh
    owned = mesh.topology.index_map(mesh.topology.dim).size_local
    centres = mesh.geometry.x[mesh.geometry.dofmaps[0][:owned]].mean(axis=1)
    distance = np.linalg.norm(centres - point, axis=1)
    everyone = np.sort(np.concatenate(mesh.comm.allgather(distance)))
    return np.flatnonzero(distance <= everyone[count - 1]).astype(np.int32)


@pytest.fixture(params=[2, 3], ids=["2d", "3d"])
def refined(request: pytest.FixtureRequest) -> tuple[MeshedGeometry, MeshedGeometry]:
    first = _two_blocks(request.param, {2: 0.2, 3: 0.4}[request.param])
    point = [0.5, 0.5, 0.0]
    last = first
    for _ in range(ROUNDS):
        last = refine_mesh(last, _near(last, point, 8))
    return first, last


def test_every_name_is_where_it_was(refined: tuple[MeshedGeometry, MeshedGeometry]) -> None:
    import numpy as np
    from dolfinx import mesh as dmesh

    first, last = refined
    assert last.cells > first.cells
    data = last.handle
    mesh, topology = data.mesh, data.mesh.topology
    tdim = topology.dim
    cell_map, facet_map = topology.index_map(tdim), topology.index_map(tdim - 1)
    cells = np.arange(cell_map.size_local + cell_map.num_ghosts, dtype=np.int32)
    centres = dmesh.compute_midpoints(mesh, tdim, cells)
    expected = np.where(centres[:, 0] < 0.5, last.region_tags["a"], last.region_tags["b"])
    assert np.array_equal(data.cell_tags.indices, cells)  # the ghosts too
    assert np.array_equal(data.cell_tags.values, expected)

    facets = np.arange(facet_map.size_local + facet_map.num_ghosts, dtype=np.int32)
    corners = mesh.geometry.x[dmesh.entities_to_geometry(mesh, tdim - 1, facets)]
    wanted = np.zeros(len(facets), dtype=np.int32)
    for name, axis, value in (("left", 0, 0.0), ("right", 0, 1.0), ("low", tdim - 1, 0.0)):
        wanted[np.all(np.abs(corners[:, :, axis] - value) < 1e-12, axis=1)] = last.boundary_tags[
            name
        ]
    wanted[np.all(np.abs(corners[:, :, 0] - 0.5) < 1e-12, axis=1)] = last.interface_tags["joint"]
    found = np.zeros_like(wanted)
    found[data.facet_tags.indices] = data.facet_tags.values
    assert np.array_equal(found, wanted)


def test_the_sizes_are_kept(refined: tuple[MeshedGeometry, MeshedGeometry]) -> None:
    first, last = refined
    sizes = _measures(last)
    assert sizes == pytest.approx(
        {"a": 0.5, "b": 0.5, "left": 1.0, "right": 1.0, "low": 1.0, "joint": 1.0}, rel=1e-12
    )
    _check_measures(_measures(first), sizes)
    with pytest.raises(SimulationError, match="does not keep the size of joint"):
        _check_measures({**sizes, "joint": 1.001}, sizes)


def test_the_ghost_layer_is_kept(refined: tuple[MeshedGeometry, MeshedGeometry]) -> None:
    """Both cells of a facet between two regions are on each process that has the facet."""
    import numpy as np
    from dolfinx.mesh import exterior_facet_indices

    topology = refined[1].handle.mesh.topology
    tdim = topology.dim
    owned = topology.index_map(tdim - 1).size_local
    single = np.diff(topology.connectivity(tdim - 1, tdim).offsets)[:owned] == 1
    assert np.array_equal(np.flatnonzero(single), np.sort(exterior_facet_indices(topology)))


@pytest.mark.parametrize("dimension", [2, 3])
def test_the_quality_is_that_of_gmsh(dimension: int) -> None:
    """Our measures of the first mesh, against those Gmsh gave when it built it."""
    meshed = _two_blocks(dimension, 0.3)
    ours, theirs = refined_quality(meshed), meshed.quality
    for key in ("elements", "below_threshold", "inverted"):
        assert ours[key] == theirs[key]
    for measure in ("sicn", "gamma"):
        assert ours[measure] == pytest.approx(theirs[measure], rel=1e-6)
        for region in ("a", "b"):
            assert ours["regions"][region][measure] == pytest.approx(
                theirs["regions"][region][measure], rel=1e-6
            )
    assert [w["region"] for w in ours["worst"]] and ours["worst"][0]["sicn"] == pytest.approx(
        theirs["worst"][0]["sicn"], rel=1e-6
    )


def test_marking_takes_the_fewest_cells_that_hold_the_fraction() -> None:
    import numpy as np
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    every = np.array([4.0, 1.0, 3.0, 0.5, 0.5, 1.0])
    mine = np.arange(len(every)) % comm.size == comm.rank

    def marked(fraction: float) -> set[int]:
        local = np.flatnonzero(mine)[mark_cells(every[mine], fraction, comm)]
        return {int(i) for part in comm.allgather(local) for i in part}

    assert marked(0.4) == {0}
    assert marked(0.7) == {0, 2}
    assert marked(0.75) == {0, 1, 2, 5}  # a tie: both or none
    assert marked(1.0) == set(range(6))


def test_uniform_when_every_cell_is_marked() -> None:
    import numpy as np

    first = _two_blocks(2, 0.4)
    owned = first.handle.mesh.topology.index_map(2).size_local
    last = refine_mesh(first, np.arange(owned, dtype=np.int32))
    assert last.cells == 4 * first.cells
    assert replace(last, handle=None).region_tags == first.region_tags


def test_curved_sides_are_counted() -> None:
    """A spline that is a straight line is not curved."""
    import gmsh

    from omphys.infrastructure.gmsh.curved import curved_sides

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        occ.addRectangle(0, 0, 0, 1, 2)
        occ.addDisk(5, 0, 0, 1, 1)
        occ.addBSpline([occ.addPoint(x, 9, 0) for x in range(5)])
        occ.addBSpline([occ.addPoint(x, 12 + x % 2, 0) for x in range(5)])
        occ.synchronize()
        assert curved_sides(gmsh, 2) == 2  # the circle and the wavy spline
        gmsh.clear()
        gmsh.model.occ.addBox(0, 0, 0, 1, 1, 1)
        gmsh.model.occ.addCylinder(5, 0, 0, 0, 0, 1, 1)
        gmsh.model.occ.synchronize()
        assert curved_sides(gmsh, 3) == 1
    finally:
        gmsh.finalize()
