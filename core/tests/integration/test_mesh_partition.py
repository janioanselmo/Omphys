"""How a mesh is split between the processes: SCOTCH, one thread, shared-facet ghosts.

With ParMETIS, which it takes first, dolfinx 0.11 loses one MPI communicator of process 0 per
mesh, and SCOTCH with its default threads gives another partition each time. Both show only with
``mpirun -n 2``; in one process there is nothing to split.
"""

from __future__ import annotations

from typing import Any

import pytest

from omphys.infrastructure.gmsh.common import cell_partitioner, to_dolfinx

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("gmsh")

REPEATS = 10
ENOUGH = 5000
"""More communicators than MPICH has (2048); an MPI that gives this many has no such limit."""


@pytest.fixture
def comm() -> Any:
    from mpi4py import MPI

    if MPI.COMM_WORLD.size == 1:
        pytest.skip("needs mpirun -n 2")
    return MPI.COMM_WORLD


def _square(comm: Any) -> Any:
    """Distribute a Gmsh mesh of the unit square, as every geometry source does."""
    import gmsh

    if comm.rank == 0:
        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
        surface = gmsh.model.occ.addRectangle(0, 0, 0, 1, 1)
        gmsh.model.occ.synchronize()
        gmsh.model.addPhysicalGroup(2, [surface], 1, name="body")
        gmsh.option.setNumber("Mesh.MeshSizeMax", 0.1)
        gmsh.model.mesh.generate(2)
    try:
        return to_dolfinx(gmsh, comm, 2, {"body": 1}, {}).handle.mesh
    finally:
        if comm.rank == 0:
            gmsh.finalize()


def _free_communicators() -> int:
    """How many communicators this process can still make (local: no other process waits)."""
    from mpi4py import MPI

    held = []
    try:
        while len(held) < ENOUGH:
            held.append(MPI.COMM_SELF.Dup())
    except MPI.Exception:
        pass
    for one in held:
        one.Free()
    return len(held)


def _own_cells(mesh: Any) -> tuple[int, ...]:
    """The cells of this process, by their number in the Gmsh mesh."""
    owned = mesh.topology.index_map(2).size_local
    return tuple(sorted(mesh.topology.original_cell_index[:owned].tolist()))


def test_meshes_keep_the_communicators_and_the_partition(comm: Any) -> None:
    first = _own_cells(_square(comm))
    before = _free_communicators()
    again = [_own_cells(_square(comm)) for _ in range(REPEATS)]
    lost = before - _free_communicators()
    if all(comm.allgather(before == ENOUGH)):
        pytest.skip("this MPI does not limit the communicators")
    assert comm.allgather(lost) == [0] * comm.size
    assert all(comm.allgather(all(one == first for one in again)))


@pytest.mark.parametrize("scotch", [True, False], ids=["scotch", "without-scotch"])
def test_facets_between_processes_have_both_cells(
    comm: Any, monkeypatch: pytest.MonkeyPatch, scotch: bool
) -> None:
    """Also on a dolfinx built without SCOTCH, which keeps its own partitioner."""
    from dolfinx import graph
    from dolfinx.mesh import exterior_facet_indices

    if not scotch:
        monkeypatch.delattr(graph, "partitioner_scotch", raising=False)
    assert callable(cell_partitioner())
    topology = _square(comm).topology
    cells, owned = topology.index_map(2).size_global, topology.index_map(2).size_local
    assert all(abs(n - cells / comm.size) < 0.1 * cells for n in comm.allgather(owned))
    topology.create_connectivity(1, 2)
    around = topology.connectivity(1, 2)
    outer = set(exterior_facet_indices(topology).tolist())
    mine = range(topology.index_map(1).size_local)
    inner = [around.links(facet) for facet in mine if facet not in outer]
    assert all(comm.allgather(all(len(pair) == 2 for pair in inner)))
    assert comm.allreduce(sum(int(max(pair) >= owned) for pair in inner)) > 0
